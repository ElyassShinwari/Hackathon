# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""BUD-01 (ledger part), the data-directory day, host-day and lifetime totals, and the persisted
budget stop (05 §5a; REG T-19; 13 §2 L33, L35, L36, L46; 14 L181, L194, L206 (4); P2-12
reviewer 2 R2-01: the profile day cap across processes, crashes and restarts).

Every test uses temporary state and cache directories (XDG paths from `load_settings` with a
test-owned environment) and never touches the user's real records.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from llm_fakes import CONFIG_FILE, MemoryStateStore, RecordingSink, make_ledger, make_settings

from sentinel.config import ConfigError, load_settings
from sentinel.domain.budget import BudgetRefusal, Reservation
from sentinel.domain.common import new_ulid
from sentinel.domain.events import EventType
from sentinel.domain.run import BudgetStop, BudgetStopCause
from sentinel.llm.budget import (
    SpendLedger,
    UnknownReservation,
    clear_budget_stop,
    read_lifetime_total,
)
from sentinel.llm.records import (
    DATA_DAY_RECORD_NAME,
    HOST_DAY_RECORD_NAME,
    LIFETIME_RECORD_NAME,
    HostRecordError,
)
from sentinel.wiring import open_state_store

D = Decimal
SONNET = "claude-sonnet-5-5"


def _ledger(tmp_path: Path, **overrides: object) -> tuple[SpendLedger, MemoryStateStore]:
    settings = make_settings(tmp_path)
    store = MemoryStateStore()
    return make_ledger(settings, store, **overrides), store


def _run(ledger: SpendLedger, run_usd: str = "2", day_usd: str = "40") -> str:
    run_id = new_ulid()
    ledger.register_run(run_id, run_usd=D(run_usd), day_usd=D(day_usd))
    return run_id


def test_settings_resolve_host_records_to_the_test_directories(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    assert settings.host_state_dir == tmp_path / "xdg-state" / "sentinel"
    assert settings.host_cache_dir == tmp_path / "xdg-cache" / "sentinel"
    ledger = make_ledger(settings)
    run_id = _run(ledger)
    reservation = ledger.reserve(run_id, "fixer", SONNET, 1, D("0.01"))
    assert isinstance(reservation, Reservation)
    assert (settings.host_state_dir / LIFETIME_RECORD_NAME).is_file()
    assert (settings.host_cache_dir / HOST_DAY_RECORD_NAME).is_file()


def test_bud01_concurrent_reservations_never_exceed_the_run_cap(tmp_path: Path) -> None:
    ledger, _ = _ledger(tmp_path)
    run_id = _run(ledger, run_usd="0.05", day_usd="10")
    barrier = threading.Barrier(20)
    results: list[Reservation | BudgetRefusal] = []
    lock = threading.Lock()

    def worker(attempt: int) -> None:
        barrier.wait()
        outcome = ledger.reserve(run_id, "fixer", SONNET, attempt, D("0.01"))
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker, args=(n + 1,)) for n in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    admitted = [r for r in results if isinstance(r, Reservation)]
    refused = [r for r in results if isinstance(r, BudgetRefusal)]
    assert len(admitted) == 5
    assert refused == [BudgetRefusal.RUN_USD] * 15
    assert ledger.run_reserved(run_id) == D("0.05")
    for reservation in admitted:
        assert ledger.settle(reservation, D("0.008")) == D("0.008")
    assert ledger.run_settled(run_id) == D("0.040")
    assert ledger.run_reserved(run_id) == 0
    assert ledger.lifetime_total() == D("0.040")


def test_settle_without_usage_counts_the_full_reservation(tmp_path: Path) -> None:
    ledger, store = _ledger(tmp_path)
    run_id = _run(ledger)
    reservation = ledger.reserve(run_id, "fixer", SONNET, 1, D("0.12"))
    assert isinstance(reservation, Reservation)
    assert ledger.settle(reservation, None) == D("0.12")
    today = reservation.created_at.date()
    assert store.read_day_spend(today).usd == D("0.12")
    assert ledger.day_settled(today) == D("0.12")
    assert ledger.lifetime_total() == D("0.12")
    with pytest.raises(UnknownReservation):
        ledger.settle(reservation, D("0.01"))  # never counted twice


def test_release_drops_an_unsent_reservation(tmp_path: Path) -> None:
    ledger, store = _ledger(tmp_path)
    run_id = _run(ledger)
    reservation = ledger.reserve(run_id, "fixer", SONNET, 1, D("0.50"))
    assert isinstance(reservation, Reservation)
    ledger.release(reservation)
    assert ledger.run_reserved(run_id) == 0
    assert ledger.lifetime_total() == 0
    assert store.read_day_spend(reservation.created_at.date()).usd == 0
    with pytest.raises(UnknownReservation):
        ledger.release(reservation)


def test_data_directory_day_cap_counts_settled_and_open(tmp_path: Path) -> None:
    ledger, store = _ledger(tmp_path)
    run_a = _run(ledger, run_usd="2", day_usd="1.00")
    run_b = _run(ledger, run_usd="2", day_usd="1.00")
    first = ledger.reserve(run_a, "fixer", SONNET, 1, D("0.60"))
    assert isinstance(first, Reservation)
    ledger.settle(first, D("0.60"))
    held = ledger.reserve(run_b, "fixer", SONNET, 1, D("0.30"))
    assert isinstance(held, Reservation)
    # 0.60 settled + 0.30 open + 0.20 > 1.00
    assert ledger.reserve(run_b, "fixer", SONNET, 2, D("0.20")) is BudgetRefusal.DAY
    record = ledger.take_refusal(run_b, 2)
    assert record is not None and record.refusal is BudgetRefusal.DAY
    assert record.requested_usd == D("0.20")
    assert ledger.take_refusal(run_b, 2) is None  # handed over once


def test_unregistered_run_and_unreadable_state_refuse(tmp_path: Path) -> None:
    ledger, store = _ledger(tmp_path)
    assert ledger.reserve(new_ulid(), "fixer", SONNET, 1, D("0.01")) is BudgetRefusal.RUN_USD
    run_id = _run(ledger)
    store.fail_reads = True
    # A raised read of the budget stop is treated as engaged (fail closed).
    assert ledger.reserve(run_id, "fixer", SONNET, 1, D("0.01")) is BudgetRefusal.BUDGET_STOP


def test_failed_day_write_still_counts_against_the_day(tmp_path: Path) -> None:
    ledger, store = _ledger(tmp_path)
    run_id = _run(ledger, run_usd="2", day_usd="1.00")
    reservation = ledger.reserve(run_id, "fixer", SONNET, 1, D("0.90"))
    assert isinstance(reservation, Reservation)
    store.fail_day_writes = True
    ledger.settle(reservation, D("0.90"))
    assert ledger.day_settled(reservation.created_at.date()) == D("0.90")
    assert ledger.reserve(run_id, "fixer", SONNET, 2, D("0.20")) is BudgetRefusal.DAY


def test_engaged_budget_stop_refuses_and_clear_never_raises_a_cap(tmp_path: Path) -> None:
    ledger, store = _ledger(tmp_path)
    run_id = _run(ledger)
    engaged_at = datetime(2026, 11, 27, 20, 0, tzinfo=UTC)
    store.engage_budget_stop(
        BudgetStop(engaged=True, cause=BudgetStopCause.CONSOLE_LIMIT_400, engaged_at=engaged_at)
    )
    assert ledger.reserve(run_id, "fixer", SONNET, 1, D("0.01")) is BudgetRefusal.BUDGET_STOP
    cleared = clear_budget_stop(store, expected_engaged_at=engaged_at)
    assert not cleared.engaged
    assert isinstance(ledger.reserve(run_id, "fixer", SONNET, 2, D("0.01")), Reservation)


def _config_with_lifetime(tmp_path: Path, value: str) -> Path:
    text = CONFIG_FILE.read_text(encoding="utf-8")
    assert "lifetime_usd = 120" in text
    path = tmp_path / "sentinel-test.toml"
    path.write_text(text.replace("lifetime_usd = 120", f"lifetime_usd = {value}"), encoding="utf-8")
    return path


def _settings_with_lifetime(tmp_path: Path, value: str):  # noqa: ANN202 - Settings
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    environ = {
        "HOME": str(home),
        "XDG_STATE_HOME": str(tmp_path / "xdg-state"),
        "XDG_CACHE_HOME": str(tmp_path / "xdg-cache"),
    }
    project = tmp_path / "project"
    project.mkdir(exist_ok=True)
    return load_settings(
        project, config_file=_config_with_lifetime(tmp_path, value), environ=environ
    )


@pytest.mark.parametrize("value", ["150", "120.01", "1000000000"])
def test_config_above_the_lifetime_cap_fails_to_load(tmp_path: Path, value: str) -> None:
    with pytest.raises(ConfigError, match="lifetime"):
        _settings_with_lifetime(tmp_path, value)


def test_ledger_refuses_a_cap_above_the_contract_constant(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    with pytest.raises(ValueError):
        make_ledger(settings, lifetime_cap_usd=D("120.01"))


def test_lifetime_crossing_refuses_sets_the_stop_and_survives_a_restart(tmp_path: Path) -> None:
    settings = _settings_with_lifetime(tmp_path, "1")
    assert settings.budget.lifetime_usd == D("1")
    store = MemoryStateStore()
    sink = RecordingSink()
    ledger = make_ledger(settings, store, sink)
    run_id = _run(ledger)
    reservation = ledger.reserve(run_id, "fixer", SONNET, 1, D("0.50"))
    assert isinstance(reservation, Reservation)
    ledger.settle(reservation, D("0.40"))
    del ledger

    # A new process: a fresh ledger and a fresh data directory read the same lifetime record.
    restarted_store = MemoryStateStore()
    restarted = make_ledger(settings, restarted_store, sink)
    assert restarted.lifetime_total() == D("0.40")
    run_id = _run(restarted)
    assert restarted.reserve(run_id, "fixer", SONNET, 1, D("0.70")) is BudgetRefusal.LIFETIME
    stop = restarted_store.read_budget_stop()
    assert stop is not None and stop.engaged and stop.cause is BudgetStopCause.LIFETIME_CAP
    assert [p.cause for p in sink.payloads(EventType.BUDGET_STOP)] == [BudgetStopCause.LIFETIME_CAP]
    # The stop now refuses even a call that would fit.
    assert restarted.reserve(run_id, "fixer", SONNET, 2, D("0.01")) is BudgetRefusal.BUDGET_STOP
    # Clearing the stop never raises the cap: the crossing call is refused again.
    clear_budget_stop(restarted_store, expected_engaged_at=stop.engaged_at)
    assert restarted.reserve(run_id, "fixer", SONNET, 3, D("0.70")) is BudgetRefusal.LIFETIME
    assert isinstance(restarted.reserve(run_id, "fixer", SONNET, 4, D("0.0")), BudgetRefusal)


def test_unreadable_lifetime_record_means_no_call(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    ledger = make_ledger(settings)
    run_id = _run(ledger)
    settings.host_state_dir.mkdir(parents=True, exist_ok=True)
    (settings.host_state_dir / LIFETIME_RECORD_NAME).write_text("{not json", encoding="utf-8")
    assert ledger.reserve(run_id, "fixer", SONNET, 1, D("0.01")) is BudgetRefusal.LIFETIME
    (settings.host_state_dir / LIFETIME_RECORD_NAME).write_text(
        json.dumps(
            {"version": 1, "kind": "sentinel.lifetime_spend", "lifetime": {"settled_usd": "-1"}}
        ),
        encoding="utf-8",
    )
    assert ledger.reserve(run_id, "fixer", SONNET, 2, D("0.01")) is BudgetRefusal.LIFETIME


def test_unreadable_host_day_record_refuses(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    ledger = make_ledger(settings)
    run_id = _run(ledger)
    settings.host_cache_dir.mkdir(parents=True, exist_ok=True)
    (settings.host_cache_dir / HOST_DAY_RECORD_NAME).write_text("[]", encoding="utf-8")
    assert ledger.reserve(run_id, "fixer", SONNET, 1, D("0.01")) is BudgetRefusal.HOST_DAY


def test_read_lifetime_total_for_doctor_is_read_only(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    assert read_lifetime_total(settings) == 0
    assert not settings.host_state_dir.exists()  # nothing created by a read
    ledger = make_ledger(settings)
    run_id = _run(ledger)
    held = ledger.reserve(run_id, "fixer", SONNET, 1, D("0.25"))
    assert isinstance(held, Reservation)
    assert read_lifetime_total(settings) == D("0.25")  # open reservations count
    ledger.settle(held, D("0.10"))
    assert read_lifetime_total(settings) == D("0.10")
    (settings.host_state_dir / LIFETIME_RECORD_NAME).write_text("garbage", encoding="utf-8")
    with pytest.raises(HostRecordError):
        read_lifetime_total(settings)


def test_ledger_with_the_p2_03_sqlite_state_store(tmp_path: Path) -> None:
    # The real StateStore (P2-03) behind the ledger: day spend and the budget stop persist.
    settings = make_settings(tmp_path)
    store = open_state_store(settings)
    ledger = make_ledger(settings, store)
    run_id = _run(ledger)
    held = ledger.reserve(run_id, "fixer", SONNET, 1, D("0.30"))
    assert isinstance(held, Reservation)
    ledger.settle(held, D("0.20"))
    reopened = open_state_store(settings)
    assert reopened.read_day_spend(held.created_at.date()).usd == D("0.20")
    ledger.engage_budget_stop(BudgetStopCause.SPEND_LIMIT_429, "provider spend limit: HTTP 429")
    stop = open_state_store(settings).read_budget_stop()
    assert stop is not None and stop.engaged and stop.cause is BudgetStopCause.SPEND_LIMIT_429
    assert ledger.reserve(run_id, "fixer", SONNET, 2, D("0.01")) is BudgetRefusal.BUDGET_STOP
    cleared = clear_budget_stop(reopened, expected_engaged_at=stop.engaged_at)
    assert not cleared.engaged
    assert isinstance(ledger.reserve(run_id, "fixer", SONNET, 3, D("0.01")), Reservation)


# --- Two processes on different data directories (14 L181, L194) -------------------------------

_CHILD = r"""
import json, os, sys, time
from decimal import Decimal
from pathlib import Path
from sentinel.config import load_settings
from sentinel.domain.budget import BudgetRefusal
from sentinel.domain.common import new_ulid
from sentinel.domain.run import DaySpend
from sentinel.llm.budget import SpendLedger

class Store:
    def __init__(self):
        self.days = {}
        self.stop = None
    def read_budget_stop(self):
        return self.stop
    def engage_budget_stop(self, stop):
        self.stop = stop
    def read_day_spend(self, day):
        return DaySpend(utc_day=day, usd=self.days.get(day, Decimal(0)))
    def add_day_spend(self, day, usd):
        self.days[day] = self.days.get(day, Decimal(0)) + usd
        return DaySpend(utc_day=day, usd=self.days[day])

project, config, start, count, amount = sys.argv[1:6]
settings = load_settings(Path(project), config_file=Path(config))
store = Store()
ledger = SpendLedger.from_settings(settings, state_store=store, sink=None)
run = new_ulid()
ledger.register_run(run, run_usd=Decimal(100), day_usd=Decimal(100))
deadline = time.monotonic() + 30
while not os.path.exists(start) and time.monotonic() < deadline:
    time.sleep(0.001)
results = []
for attempt in range(1, int(count) + 1):
    outcome = ledger.reserve(run, "fixer", "claude-sonnet-5-5", attempt, Decimal(amount))
    results.append(outcome.value if isinstance(outcome, BudgetRefusal) else "ok")
print(json.dumps({
    "results": results,
    "data_dir": str(settings.data_dir),
    "state_dir": str(settings.host_state_dir),
    "cache_dir": str(settings.host_cache_dir),
    "stop": None if store.stop is None else store.stop.cause.value,
}))
"""


def _race(tmp_path: Path, config: Path, count: int, amount: str) -> list[dict]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path / "home"),
        "XDG_STATE_HOME": str(tmp_path / "xdg-state"),
        "XDG_CACHE_HOME": str(tmp_path / "xdg-cache"),
    }
    (tmp_path / "home").mkdir(exist_ok=True)
    start = tmp_path / "start"
    children = []
    for name in ("a", "b"):
        project = tmp_path / f"project-{name}"
        project.mkdir()
        children.append(
            subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    _CHILD,
                    str(project),
                    str(config),
                    str(start),
                    str(count),
                    amount,
                ],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        )
    start.write_text("go", encoding="utf-8")
    outputs = []
    for child in children:
        out, err = child.communicate(timeout=60)
        assert child.returncode == 0, err
        outputs.append(json.loads(out))
    return outputs


def test_two_processes_on_different_data_directories_share_the_host_day_cap(tmp_path: Path) -> None:
    # The committed profiles give a host-day cap of $40 (the highest day cap, L181); each process
    # has its own data directory, so only the host-wide record can hold the two together.
    outputs = _race(tmp_path, CONFIG_FILE, count=3, amount="15")
    assert outputs[0]["data_dir"] != outputs[1]["data_dir"]
    assert outputs[0]["cache_dir"] == outputs[1]["cache_dir"]
    assert outputs[0]["cache_dir"].startswith(str(tmp_path))
    results = outputs[0]["results"] + outputs[1]["results"]
    assert results.count("ok") == 2  # 2 x $15 = $30 <= $40; a third would make $45
    assert results.count(BudgetRefusal.HOST_DAY.value) == 4


def test_two_processes_on_different_data_directories_share_the_lifetime_cap(tmp_path: Path) -> None:
    config = _config_with_lifetime(tmp_path, "1")
    outputs = _race(tmp_path, config, count=3, amount="0.30")
    assert outputs[0]["state_dir"] == outputs[1]["state_dir"]
    assert outputs[0]["state_dir"].startswith(str(tmp_path))
    results = outputs[0]["results"] + outputs[1]["results"]
    assert results.count("ok") == 3  # 3 x $0.30 = $0.90 <= $1; a fourth would cross it
    # The first crossing in a process refuses LIFETIME and sets that data directory's persisted
    # stop; its later calls are refused by the stop itself.
    refused = [r for r in results if r != "ok"]
    assert len(refused) == 3
    assert set(refused) <= {BudgetRefusal.LIFETIME.value, BudgetRefusal.BUDGET_STOP.value}
    assert BudgetRefusal.LIFETIME.value in refused
    for output in outputs:
        if "ok" not in output["results"][-1:]:
            first = next(r for r in output["results"] if r != "ok")
            assert first == BudgetRefusal.LIFETIME.value
    stopped = [
        output["stop"] for output in outputs if BudgetRefusal.LIFETIME.value in output["results"]
    ]
    assert stopped and all(cause == BudgetStopCause.LIFETIME_CAP.value for cause in stopped)
    record = json.loads((tmp_path / "xdg-state" / "sentinel" / LIFETIME_RECORD_NAME).read_text())
    assert sum(D(v) for v in record["lifetime"]["reservations"].values()) == D("0.90")


# --- R2-01: the profile day cap per data directory, across processes, crashes and restarts ------
#
# The `judge` profile caps a run at $1.50 and a day at $15. The host-day cap is the highest
# profile day cap ($40), so only the data-directory check holds `judge` to $15. Every ledger
# here runs on one data directory at a fixed UTC noon, so no test can straddle midnight.

NOON = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
JUDGE_RUN_USD = D("1.50")
JUDGE_DAY_USD = D("15")


def _noon() -> datetime:
    return NOON


def _judge_reserve(ledger: SpendLedger, amount: str) -> Reservation | BudgetRefusal:
    """One reservation in a fresh `judge` run (each run is capped at $1.50)."""
    run_id = new_ulid()
    ledger.register_run(run_id, run_usd=JUDGE_RUN_USD, day_usd=JUDGE_DAY_USD)
    return ledger.reserve(run_id, "fixer", SONNET, 1, D(amount))


def _billable_today(data_dir: Path) -> Decimal:
    """Settled plus open in the data directory's day record: what can be billed today."""
    record = json.loads((data_dir / DATA_DAY_RECORD_NAME).read_text(encoding="utf-8"))
    day = record["days"][NOON.date().isoformat()]
    return D(day["settled_usd"]) + sum((D(v) for v in day["reservations"].values()), D(0))


def test_judge_caps_are_the_ones_these_tests_assume(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    judge = settings.profile("judge")
    assert (judge.run_usd, judge.day_usd) == (JUDGE_RUN_USD, JUDGE_DAY_USD)
    assert settings.host_day_usd == D("40")  # so the host-day record cannot catch $15


def test_from_settings_keeps_the_day_record_in_the_data_directory(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    ledger = SpendLedger.from_settings(settings, state_store=MemoryStateStore(), sink=None)
    assert isinstance(_judge_reserve(ledger, "0.25"), Reservation)
    assert (settings.data_dir / DATA_DAY_RECORD_NAME).is_file()
    assert settings.data_dir.is_relative_to(tmp_path)


_SAME_DIR_CHILD = r"""
import json, os, signal, sys, time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from sentinel.config import load_settings
from sentinel.domain.budget import BudgetRefusal, Reservation
from sentinel.domain.common import new_ulid
from sentinel.llm.budget import SpendLedger
from sentinel.wiring import open_state_store

project, config, start, mode = sys.argv[1:5]
settings = load_settings(Path(project), config_file=Path(config))
judge = settings.profile("judge")
noon = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
ledger = SpendLedger(
    state_store=open_state_store(settings),  # the real P2-03 SQLite store of the data directory
    lifetime_cap_usd=settings.budget.lifetime_usd,
    host_day_cap_usd=settings.host_day_usd,
    host_state_dir=settings.host_state_dir,
    host_cache_dir=settings.host_cache_dir,
    data_dir=settings.data_dir,
    sink=None,
    clock=lambda: noon,
)

def reserve(amount):
    run = new_ulid()
    ledger.register_run(run, run_usd=judge.run_usd, day_usd=judge.day_usd)
    return ledger.reserve(run, "fixer", "claude-sonnet-5-5", 1, Decimal(amount))

if mode == "crash":
    for _ in range(9):
        held = reserve("1.50")
        assert isinstance(held, Reservation), held
        ledger.settle(held, Decimal("1.50"))
    held = reserve("1.40")  # the request is sent and billed, then the process dies
    assert isinstance(held, Reservation), held
    sys.stdout.write("reserved\n")
    sys.stdout.flush()
    os.kill(os.getpid(), signal.SIGKILL)  # no settle(), no clean-up, no atexit
deadline = time.monotonic() + 30
while not os.path.exists(start) and time.monotonic() < deadline:
    time.sleep(0.001)
results = []
for _ in range(10):
    outcome = reserve("1.40")  # held open: in flight
    results.append(outcome.value if isinstance(outcome, BudgetRefusal) else str(outcome.worst_case_usd))
print(json.dumps({"results": results, "data_dir": str(settings.data_dir)}))
"""


def _same_dir_child(tmp_path: Path, mode: str) -> tuple[list[str], dict[str, str]]:
    """The command and environment of a child process on the test's one data directory."""
    (tmp_path / "home").mkdir(exist_ok=True)
    (tmp_path / "project").mkdir(exist_ok=True)
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": str(tmp_path / "home"),
        "XDG_STATE_HOME": str(tmp_path / "xdg-state"),
        "XDG_CACHE_HOME": str(tmp_path / "xdg-cache"),
    }
    args = [str(tmp_path / "project"), str(CONFIG_FILE), str(tmp_path / "start"), mode]
    return [sys.executable, "-c", _SAME_DIR_CHILD, *args], env


def test_r2_01_crash_between_reserve_and_settle_keeps_the_judge_day_cap(tmp_path: Path) -> None:
    command, env = _same_dir_child(tmp_path, "crash")
    crashed = subprocess.run(command, env=env, capture_output=True, text=True, timeout=60)
    assert crashed.returncode == -signal.SIGKILL, crashed.stderr
    assert crashed.stdout == "reserved\n"

    # Process B: a restart on the same data directory, the same UTC day.
    settings = make_settings(tmp_path)
    store = open_state_store(settings)
    assert store.read_day_spend(NOON.date()).usd == D("13.50")  # the crashed 1.40 never settled
    restarted = make_ledger(settings, store, clock=_noon)
    # 13.50 settled + 1.40 left open by the crashed process + 1.40 = 16.30 (reviewer: granted).
    assert _judge_reserve(restarted, "1.40") is BudgetRefusal.DAY
    assert isinstance(_judge_reserve(restarted, "0.10"), Reservation)  # 15.00: exactly the cap
    assert _judge_reserve(restarted, "0.01") is BudgetRefusal.DAY
    assert _billable_today(settings.data_dir) == D("15.00") <= JUDGE_DAY_USD


def test_r2_01_two_processes_on_one_data_directory_keep_the_judge_day_cap(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    open_state_store(settings).read_day_spend(NOON.date())  # create the database up front
    command, env = _same_dir_child(tmp_path, "race")
    children = [
        subprocess.Popen(
            command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        for _ in range(2)
    ]
    (tmp_path / "start").write_text("go", encoding="utf-8")
    outputs = []
    for child in children:
        out, err = child.communicate(timeout=60)
        assert child.returncode == 0, err
        outputs.append(json.loads(out))
    assert outputs[0]["data_dir"] == outputs[1]["data_dir"] == str(settings.data_dir)
    results = outputs[0]["results"] + outputs[1]["results"]
    granted = [D(r) for r in results if r != BudgetRefusal.DAY.value]
    # Reviewer: 20 granted, $28.00. Now 10 x $1.40 = $14.00; an 11th would make $15.40.
    assert sum(granted, D(0)) <= D("15.00")
    assert len(granted) == 10 and sum(granted, D(0)) == D("14.00")
    assert results.count(BudgetRefusal.DAY.value) == 10
    assert _billable_today(settings.data_dir) == D("14.00")


def test_r2_01_two_ledgers_on_one_data_directory_with_threads(tmp_path: Path) -> None:
    # Two ledgers hold two processes' worth of in-memory state; only the record joins them.
    settings = make_settings(tmp_path)
    ledgers = [make_ledger(settings, open_state_store(settings), clock=_noon) for _ in range(2)]
    barrier = threading.Barrier(24)
    results: list[tuple[SpendLedger, Reservation | BudgetRefusal]] = []
    lock = threading.Lock()

    def worker(n: int) -> None:
        ledger = ledgers[n % 2]
        run_id = new_ulid()
        ledger.register_run(run_id, run_usd=JUDGE_RUN_USD, day_usd=JUDGE_DAY_USD)
        barrier.wait()
        outcome = ledger.reserve(run_id, "fixer", SONNET, 1, D("1.40"))
        with lock:
            results.append((ledger, outcome))

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(24)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    admitted = [(lg, r) for lg, r in results if isinstance(r, Reservation)]
    assert sum((r.worst_case_usd for _, r in admitted), D(0)) <= D("15.00")
    assert len(admitted) == 10
    assert [r for _, r in results if not isinstance(r, Reservation)] == [BudgetRefusal.DAY] * 14
    # Settled spend keeps counting in the other ledger too: nothing beyond the cap frees up.
    for ledger, reservation in admitted[:5]:
        ledger.settle(reservation, D("1.40"))
    assert _judge_reserve(ledgers[0], "1.40") is BudgetRefusal.DAY
    assert _judge_reserve(ledgers[1], "1.40") is BudgetRefusal.DAY
    assert _billable_today(settings.data_dir) == D("14.00")


def test_r2_01_a_failed_day_write_still_counts_after_a_restart(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    store = MemoryStateStore()  # stands in for the data directory's SQLite across the restart
    first = make_ledger(settings, store, clock=_noon)
    for n in range(10):
        held = _judge_reserve(first, "1.45")
        assert isinstance(held, Reservation), n
        store.fail_day_writes = n == 9  # e.g. "database is locked" on the last settle
        first.settle(held, D("1.45"))
    assert store.read_day_spend(NOON.date()).usd == D("13.05")  # SQLite missed 1.45
    del first  # a normal exit: the in-memory unsynced 1.45 is gone with the process
    store.fail_day_writes = False

    restarted = make_ledger(settings, store, clock=_noon)
    # 14.50 billed + 1.45 = 15.95 (reviewer: granted).
    assert _judge_reserve(restarted, "1.45") is BudgetRefusal.DAY
    assert isinstance(_judge_reserve(restarted, "0.50"), Reservation)  # 15.00: exactly the cap
    assert _judge_reserve(restarted, "0.01") is BudgetRefusal.DAY
    assert _billable_today(settings.data_dir) == D("15.00")


def test_day_spend_in_sqlite_before_the_record_existed_still_counts(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    store = open_state_store(settings)
    store.add_day_spend(NOON.date(), D("14.00"))  # settled before this record existed
    assert not (settings.data_dir / DATA_DAY_RECORD_NAME).exists()
    ledger = make_ledger(settings, store, clock=_noon)
    assert _judge_reserve(ledger, "1.40") is BudgetRefusal.DAY  # 14.00 + 1.40 > 15
    held = _judge_reserve(ledger, "1.00")
    assert isinstance(held, Reservation)
    ledger.settle(held, D("0.80"))
    assert _billable_today(settings.data_dir) == D("14.80")
    assert store.read_day_spend(NOON.date()).usd == D("14.80")
    # A deleted record loses no settled spend: SQLite stays the floor.
    (settings.data_dir / DATA_DAY_RECORD_NAME).unlink()
    restarted = make_ledger(settings, store, clock=_noon)
    assert _judge_reserve(restarted, "0.30") is BudgetRefusal.DAY  # 14.80 + 0.30 > 15
    assert isinstance(_judge_reserve(restarted, "0.20"), Reservation)


def test_unreadable_data_directory_day_record_refuses(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    ledger = make_ledger(settings, clock=_noon)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / DATA_DAY_RECORD_NAME).write_text("{not json", encoding="utf-8")
    run_id = _run(ledger)
    assert ledger.reserve(run_id, "fixer", SONNET, 1, D("0.01")) is BudgetRefusal.DAY
    record = ledger.take_refusal(run_id, 1)
    assert record is not None and record.detail == "day record unreadable"
    assert ledger.lifetime_total() == 0  # nothing was reserved anywhere
