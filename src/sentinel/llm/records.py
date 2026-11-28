# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Spend records shared across processes: two host-wide, one per data directory.

Sources: 14 L181 (host-wide UTC-day total, in the user's cache directory), L194 (lifetime total,
in the user's state directory; an unreadable record means no live call), L206 (4), 13 §2 L35,
L36; P2-12 reviewer 2 finding R2-01.

- The lifetime record lives in `$XDG_STATE_HOME/sentinel/` (`Settings.host_state_dir`), not the
  cache, so a cache clean-up cannot reset it. It holds settled spend plus open reservations and
  never resets.
- The host-day record lives in `$XDG_CACHE_HOME/sentinel/` (`Settings.host_cache_dir`) and holds
  settled spend plus open reservations per UTC day.
- The data-directory day record (`day_spend.json`, beside the SQLite database in
  `Settings.data_dir`) holds this data directory's settled spend plus open reservations per UTC
  day, so every process on the directory sees every other one's open reservations, and those of
  a process that died, under one lock (R2-01). SQLite's day total (L35) stays the durable floor.
- Each record is a small JSON file guarded by an exclusive `flock` on a sibling `.lock` file,
  written atomically (temporary file, fsync, rename). Reads fail closed: a missing record is
  empty, but a record that cannot be read, parsed or locked raises `HostRecordError`.
- Open reservations of a process that died stay in the record and keep counting: spend is
  over-counted, never under-counted (L206 (4)).
"""

from __future__ import annotations

import fcntl
import json
import os
import secrets
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Final

LIFETIME_RECORD_NAME: Final = "lifetime_spend.json"
HOST_DAY_RECORD_NAME: Final = "host_day_spend.json"
DATA_DAY_RECORD_NAME: Final = "day_spend.json"
RECORD_VERSION: Final = 1
LIFETIME_KIND: Final = "sentinel.lifetime_spend"
HOST_DAY_KIND: Final = "sentinel.host_day_spend"
DATA_DAY_KIND: Final = "sentinel.data_day_spend"
#: A record is a few KiB; anything larger is refused as unreadable.
MAX_RECORD_BYTES: Final = 1024 * 1024
#: Days without open reservations older than this are dropped from the host-day record.
HOST_DAY_KEEP_DAYS: Final = 8


class HostRecordError(Exception):
    """A host record cannot be locked, read, parsed or written. The reservation is refused
    (fail closed, 14 L194). The message names the file, never its contents."""


def _amount(value: Any, where: str) -> Decimal:
    if not isinstance(value, str):
        raise HostRecordError(f"{where}: an amount is a decimal string")
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise HostRecordError(f"{where}: not a decimal amount") from None
    if not amount.is_finite() or amount < 0:
        raise HostRecordError(f"{where}: an amount is finite and not negative")
    return amount


def _reservations(value: Any, where: str) -> dict[str, Decimal]:
    if not isinstance(value, dict):
        raise HostRecordError(f"{where}: reservations is an object")
    return {str(key): _amount(item, f"{where}.{key}") for key, item in value.items()}


def _owners(value: Any) -> dict[str, dict[str, Any]]:
    """Owners are advisory: anything malformed reads as "no owner" (never settled)."""
    if not isinstance(value, dict):
        return {}
    owners: dict[str, dict[str, Any]] = {}
    for key, item in value.items():
        if (isinstance(item, dict) and isinstance(item.get("run_id"), str)
                and isinstance(item.get("pid"), int) and isinstance(item.get("start"), str)):
            owners[str(key)] = {"run_id": item["run_id"], "pid": item["pid"],
                                "start": item["start"]}
    return owners


class LockedRecord:
    """One JSON record with an exclusive file lock (`flock`, so every process and thread that
    opens the lock file is serialised)."""

    def __init__(self, path: Path, *, kind: str, lock_timeout_s: float = 5.0) -> None:
        self.path = path
        self.kind = kind
        self.lock_path = path.with_name(path.name + ".lock")
        self._lock_timeout_s = lock_timeout_s

    @contextmanager
    def locked(self) -> Iterator[None]:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(
                self.lock_path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600
            )
        except OSError as exc:
            raise HostRecordError(
                f"{self.lock_path}: cannot open the lock ({exc.strerror})"
            ) from None
        try:
            deadline = time.monotonic() + self._lock_timeout_s
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise HostRecordError(
                            f"{self.lock_path}: lock not acquired in time"
                        ) from None
                    time.sleep(0.005)
                except OSError as exc:
                    raise HostRecordError(
                        f"{self.lock_path}: lock failed ({exc.strerror})"
                    ) from None
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def read(self) -> dict[str, Any] | None:
        """The record's JSON object, or None if it was never written. Call under `locked()`."""
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise HostRecordError(f"{self.path}: cannot be opened ({exc.strerror})") from None
        try:
            chunks = []
            size = 0
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_RECORD_BYTES:
                    raise HostRecordError(f"{self.path}: larger than {MAX_RECORD_BYTES} bytes")
                chunks.append(chunk)
        except OSError as exc:
            raise HostRecordError(f"{self.path}: cannot be read ({exc.strerror})") from None
        finally:
            os.close(fd)
        try:
            data = json.loads(b"".join(chunks).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HostRecordError(f"{self.path}: not valid JSON") from None
        if not isinstance(data, dict):
            raise HostRecordError(f"{self.path}: not a JSON object")
        if data.get("version") != RECORD_VERSION or data.get("kind") != self.kind:
            raise HostRecordError(f"{self.path}: unknown record kind or version")
        return data

    def write(self, data: dict[str, Any]) -> None:
        """Replace the record atomically. Call under `locked()`."""
        payload = json.dumps(
            {"version": RECORD_VERSION, "kind": self.kind, **data},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
        try:
            fd = os.open(
                tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600
            )
            try:
                view = memoryview(payload)
                while view:
                    view = view[os.write(fd, view) :]
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_CLOEXEC)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except OSError as exc:
            with suppress(OSError):
                os.unlink(tmp)  # a leftover temporary file is harmless; the record is unchanged
            raise HostRecordError(f"{self.path}: cannot be written ({exc.strerror})") from None


@dataclass
class SpendState:
    """Settled spend plus open reservations (reservation ID -> worst-case USD)."""

    settled: Decimal = Decimal("0")
    reservations: dict[str, Decimal] = field(default_factory=dict)
    #: Reservation ID -> {"run_id", "pid", "start"}: who holds it (16 L-I10; P4-05 H1). Written
    #: for the data directory's record only. An entry without an owner (a record written before
    #: this field) is never settled automatically.
    owners: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def total(self) -> Decimal:
        return self.settled + sum(self.reservations.values(), Decimal("0"))

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "settled_usd": str(self.settled),
            "reservations": {key: str(value) for key, value in sorted(self.reservations.items())},
        }
        owners = {k: v for k, v in sorted(self.owners.items()) if k in self.reservations}
        if owners:  # an older reader ignores the key; an older record simply has none
            out["owners"] = owners
        return out

    @classmethod
    def from_json(cls, value: Any, where: str) -> SpendState:
        if not isinstance(value, dict):
            raise HostRecordError(f"{where}: not an object")
        return cls(
            settled=_amount(value.get("settled_usd"), f"{where}.settled_usd"),
            reservations=_reservations(value.get("reservations", {}), f"{where}.reservations"),
            owners=_owners(value.get("owners", {})),
        )


class LifetimeRecord:
    """The host-wide lifetime total (14 L194): never resets."""

    def __init__(self, state_dir: Path, *, lock_timeout_s: float = 5.0) -> None:
        self.record = LockedRecord(
            state_dir / LIFETIME_RECORD_NAME, kind=LIFETIME_KIND, lock_timeout_s=lock_timeout_s
        )

    def load(self) -> SpendState:
        data = self.record.read()
        if data is None:
            return SpendState()
        return SpendState.from_json(data.get("lifetime"), f"{self.record.path}: lifetime")

    def store(self, state: SpendState) -> None:
        self.record.write({"lifetime": state.to_json()})


class DayRecord:
    """UTC-day totals: settled spend plus open reservations for each day, in one locked record."""

    def __init__(self, path: Path, *, kind: str, lock_timeout_s: float = 5.0) -> None:
        self.record = LockedRecord(path, kind=kind, lock_timeout_s=lock_timeout_s)

    def load(self) -> dict[date, SpendState]:
        data = self.record.read()
        if data is None:
            return {}
        days = data.get("days")
        if not isinstance(days, dict):
            raise HostRecordError(f"{self.record.path}: days is an object")
        loaded = {}
        for key, value in days.items():
            try:
                day = date.fromisoformat(key)
            except (TypeError, ValueError):
                raise HostRecordError(f"{self.record.path}: a day key is an ISO date") from None
            loaded[day] = SpendState.from_json(value, f"{self.record.path}: {key}")
        return loaded

    def store(self, days: dict[date, SpendState], today: date) -> None:
        oldest = today - timedelta(days=HOST_DAY_KEEP_DAYS)
        kept = {day: state for day, state in days.items() if day >= oldest or state.reservations}
        self.record.write({"days": {day.isoformat(): kept[day].to_json() for day in sorted(kept)}})


class HostDayRecord(DayRecord):
    """The host-wide UTC-day totals (14 L181)."""

    def __init__(self, cache_dir: Path, *, lock_timeout_s: float = 5.0) -> None:
        super().__init__(
            cache_dir / HOST_DAY_RECORD_NAME, kind=HOST_DAY_KIND, lock_timeout_s=lock_timeout_s
        )


class DataDirDayRecord(DayRecord):
    """This data directory's UTC-day totals (13 §2 L35; R2-01), beside its SQLite database.

    Every process on the data directory reserves into it under its lock, so the profile day
    cap counts every open reservation of every process, those of a crashed one included."""

    def __init__(self, data_dir: Path, *, lock_timeout_s: float = 5.0) -> None:
        super().__init__(
            data_dir / DATA_DAY_RECORD_NAME, kind=DATA_DAY_KIND, lock_timeout_s=lock_timeout_s
        )
