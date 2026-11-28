# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Phase two of the two-phase intake API, and the shared text entry point (brief G item 4;
15 L-G1, L-G12, L-G26, L-G28, L-G33).

    received = receive_path(path, settings)            # intake/receive.py: no parsing yet
    item = normalise(received, repo_id=..., settings=settings)

`normalise` never raises for a bad input: every failure is a parse warning and the returned
`WorkItem` has zero or few segments. It runs the parse child, validates the child's answer as
untrusted (kinds, caps, texts; IDs, ranges and the canonical text are recomputed here, never
taken from the child), stores the canonical normalised text beside the raw file (mode 0600,
create-exclusive; never a blob, event or export), then redacts the segment texts, subject and
sender with the P2-06c redactor (ranges are taken before redaction; redaction sets no taint).
The ID is a fresh ULID; the repository is the caller's trusted binding.

Hidden segments are flagged here (04 §4.5 (a)): one `Flag` per hidden segment, category
`hidden_content` (`invisible_unicode` for decoded tag characters), source `detector_span`, the
nearest value of the closed `FlagSource` list (a `parser` source is requested from the lead).
"""

from __future__ import annotations

import base64
import binascii
import dataclasses
import hashlib
import re
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from sentinel.domain.common import new_ulid, utc_now
from sentinel.domain.grammars import TOKEN_RE, matches
from sentinel.domain.workitem import (
    UNSUPPORTED_FORMAT_WARNING,
    Attachment,
    CanonicalTextRef,
    Channel,
    CharRange,
    DetectorKind,
    DetectorStatus,
    Flag,
    FlagCategory,
    FlagLocation,
    FlagLocationKind,
    FlagSource,
    GithubItemMeta,
    InjectionSignal,
    ParseWarning,
    Segment,
    SegmentKind,
    WorkItem,
)
from sentinel.intake.builder import assign_ids, canonical_and_ranges
from sentinel.intake.limits import IntakeLimits
from sentinel.intake.receive import (
    Received,
    clean_name,
    idempotency_key_for,
    read_stored,
    receive_bytes,
    receive_path,
)
from sentinel.intake.runner import run_child
from sentinel.intake.text import IngestRefused, _store
from sentinel.killswitch.children import ProcessGroupRegistry, parse_children
from sentinel.killswitch.stop_request import KillEngaged
from sentinel.policy.detectors import flags_from_signals, unscanned_warnings
from sentinel.policy.entropy import ENTROPY_FLAG_RULE
from sentinel.policy.redactor import MAX_INPUT_CHARS

__all__ = ["ingest_path", "normalise", "normalise_text"]

_KINDS = {k.value for k in SegmentKind}
_FLAG_NUMBER = re.compile(r"F([1-9][0-9]{0,5})")


class _ItemRedaction:
    """The item's text redaction (P4-INT J; 16 L-I31; P4-01 call site 9): every text field the
    item keeps (segment texts, subject, sender, file and attachment names) goes through the
    redactor's untrusted pass, `redact_untrusted` (registered values, provider patterns AND the
    entropy detector), and the entropy-only hits are counted. Each hit masks its span; the item
    then gets ONE run-level flag (`_entropy_run_flag`), never a segment flag, so no segment is
    marked, hidden from a role or counted for D14 (a). A redactor without `redact_untrusted` (a
    test double) gets its plain `redact`: the exact values and provider patterns, as before."""

    def __init__(self, redactor: Any) -> None:
        self._redactor = redactor
        untrusted = getattr(redactor, "redact_untrusted", None)
        self._untrusted = untrusted if callable(untrusted) else None
        self.entropy_hits = 0

    def __call__(self, value: str) -> str:
        if self._untrusted is None:
            return str(self._redactor.redact(value).text)
        result = self._untrusted(value)
        hits = getattr(getattr(result, "facts", None), "entropy_hits", 0)
        if isinstance(hits, int) and not isinstance(hits, bool) and hits > 0:
            self.entropy_hits += hits
        return str(result.text)


def _entropy_run_flag(flags: list[Flag]) -> Flag:
    """The one run-level flag of an item with entropy-only hits (16 L-I31; 15 L-F27): category
    `entropy_secret`, source `entropy_redaction`, located at the run (rule `POL-10`, the secret
    scan the detector serves). Its ID continues after the item's highest `F<n>`."""
    number = max(
        (int(m.group(1)) for flag in flags if (m := _FLAG_NUMBER.fullmatch(flag.id))), default=0
    )
    return Flag(
        id=f"F{number + 1}",
        category=FlagCategory.ENTROPY_SECRET,
        location=FlagLocation(kind=FlagLocationKind.RUN, ref=ENTROPY_FLAG_RULE),
        source=FlagSource.ENTROPY_REDACTION,
    )


_LOCATION = re.compile(r"[a-z_]{1,30}|attachment\[[0-9]{1,3}\]|page [0-9]{1,4}")
_DETAIL_BAD = re.compile(r"[^a-z0-9=+,._: \-\[\]/]")
_MAX_LABEL_EXTRA = 40  # "Subject: " style prefix on a meta segment
_MAGIC_MISMATCH = (
    (b"%PDF", Channel.PDF),
    (b"PK\x03\x04", None),
)


def _warning(code: str, location: str = "body", detail: str = "") -> ParseWarning:
    return ParseWarning(code=code, location=location[:64] or "body", detail=detail[:500])


def _mismatch(head: bytes, channel: Channel) -> bool:
    for magic, owner in _MAGIC_MISMATCH:
        if head.startswith(magic) and channel is not owner:
            return True
    return channel is Channel.PDF and not head.startswith(b"%PDF")


def _store_canonical(settings: Any, content_hash: str, canonical: str) -> CanonicalTextRef:
    data = canonical.encode("utf-8")
    digest = hashlib.sha256(data).hexdigest()
    path = _store(
        Path(settings.data_dir) / "raw", f"{content_hash}.{digest[:16]}.canonical.txt", data
    )
    return CanonicalTextRef(path=str(path), sha256=digest, length_chars=len(canonical))


def _empty_item(
    received: Received,
    warnings: list[ParseWarning],
    *,
    repo_id: str,
    settings: Any,
    github: GithubItemMeta | None,
    idempotency_key: str | None,
    truncated: bool = False,
) -> WorkItem:
    ref = _store_canonical(settings, received.content_hash, "")
    return WorkItem(
        id=new_ulid(),
        channel=received.channel,
        source_ref=received.source_name,
        received_at=utc_now(),
        content_hash=received.content_hash,
        idempotency_key=idempotency_key or received.idempotency_key,
        canonical_text=ref,
        segments=(),
        parse_warnings=tuple(warnings),
        detectors=DetectorStatus.NOT_BUILT,
        repo_id=repo_id,
        raw_path=received.raw_path or f"rejected:{received.reject_code}",
        github=github,
        truncated=truncated,
    )


def _check_segments(raw: Any, limits: IntakeLimits) -> list[dict[str, Any]] | None:
    """Validate the child's segment list; None when it is not acceptable."""
    if not isinstance(raw, list) or len(raw) > limits.max_segments + limits.max_hidden_segments + 8:
        return None
    seen_hidden = False
    out: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            return None
        kind, text, location = entry.get("kind"), entry.get("text"), entry.get("location")
        if kind not in _KINDS or not isinstance(text, str) or not isinstance(location, str):
            return None
        cap = limits.max_segment_chars + (
            limits.max_meta_chars + _MAX_LABEL_EXTRA if kind == "meta" else 0
        )
        if not text or len(text) > cap:
            return None
        if kind == "hidden":
            seen_hidden = True
        elif seen_hidden:  # the fixed order puts every hidden segment last
            return None
        category = entry.get("category")
        out.append(
            {
                "kind": kind,
                "text": text,
                "location": location[:64] or "body",
                "category": category if category in ("hidden_content", "invisible_unicode") else "",
            }
        )
    return out


def _check_warnings(raw: Any, limits: IntakeLimits) -> list[ParseWarning]:
    out: list[ParseWarning] = []
    if not isinstance(raw, list):
        return [_warning("child_output_invalid")]
    for entry in raw[: limits.max_warnings + 1]:
        if not isinstance(entry, dict):
            continue
        code, location, detail = entry.get("code"), entry.get("location"), entry.get("detail", "")
        if not isinstance(code, str) or not matches(TOKEN_RE, code):
            code = "child_output_invalid"
        # The child is untrusted: a location must have a known shape and a detail may hold
        # only the characters our own facts use, so no input text can ride in either.
        loc = location if isinstance(location, str) and _LOCATION.fullmatch(location) else "body"
        text = _DETAIL_BAD.sub("?", detail) if isinstance(detail, str) else ""
        out.append(_warning(code, loc, text))
    return out


def _attachments(
    raw: Any, settings: Any, limits: IntakeLimits, red: _ItemRedaction
) -> tuple[Attachment, ...]:
    if not isinstance(raw, list):
        return ()
    out: list[Attachment] = []
    directory = Path(settings.data_dir) / "raw" / "attachments"
    for entry in raw[: limits.max_mime_parts]:
        if not isinstance(entry, dict):
            continue
        data = None
        encoded = entry.get("data_b64")
        if isinstance(encoded, str) and len(encoded) <= limits.max_attachment_bytes * 2:
            try:
                data = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError):
                data = None
        digest = hashlib.sha256(data).hexdigest() if data is not None else entry.get("content_hash")
        if not isinstance(digest, str) or len(digest) != 64:
            continue
        if data is not None:
            try:
                _store(directory, digest, data)
            except (IngestRefused, OSError):
                pass
        name = entry.get("original_name")
        media = entry.get("media_type")
        try:
            out.append(
                Attachment(
                    content_hash=digest,
                    stored_name=digest,
                    original_name=(
                        red(clean_name(name))[:255] if isinstance(name, str) else None
                    ),
                    media_type=red(media[:127]) if isinstance(media, str) else None,
                    size_bytes=int(entry.get("size_bytes", 0)),
                )
            )
        except (ValidationError, TypeError, ValueError):
            continue
    return tuple(out)


def _build(
    received: Received,
    answer: dict[str, Any],
    base_warnings: list[ParseWarning],
    *,
    repo_id: str,
    settings: Any,
    limits: IntakeLimits,
    red: _ItemRedaction,
    github: GithubItemMeta | None,
    idempotency_key: str | None,
) -> WorkItem | None:
    rows = _check_segments(answer.get("segments"), limits)
    if rows is None:
        return None
    warnings = base_warnings + _check_warnings(answer.get("warnings"), limits)
    ids = assign_ids([r["kind"] for r in rows])
    canonical, ranges = canonical_and_ranges([r["text"] for r in rows])
    ref = _store_canonical(settings, received.content_hash, canonical)

    flags: list[Flag] = []
    segments: list[Segment] = []
    for sid, row, (start, end) in zip(ids, rows, ranges, strict=True):
        flag_ids: tuple[str, ...] = ()
        if row["kind"] == "hidden":
            flag_id = f"F{len(flags) + 1}"
            category = (
                FlagCategory.INVISIBLE_UNICODE
                if row["category"] == "invisible_unicode"
                else FlagCategory.HIDDEN_CONTENT
            )
            flags.append(
                Flag(
                    id=flag_id,
                    category=category,
                    location=FlagLocation(kind=FlagLocationKind.SEGMENT, ref=sid),
                    source=FlagSource.PARSER,
                )
            )
            flag_ids = (flag_id,)
        segments.append(
            Segment(
                id=sid,
                kind=SegmentKind(row["kind"]),
                location=row["location"],
                range=CharRange(start=start, end=end),
                text=red(row["text"]),
                flags=flag_ids,
            )
        )

    signals: list[InjectionSignal] = []
    ran = bool(answer.get("detectors_ran"))
    by_id = {s.id: s for s in segments}
    dropped = False
    if ran and isinstance(answer.get("signals"), list):
        for sig in answer["signals"][:2000]:
            try:
                segment = by_id[sig["segment_id"]]
                if not (
                    segment.range.start <= int(sig["start"]) <= int(sig["end"]) <= ref.length_chars
                ):
                    dropped = True
                    continue
                signals.append(
                    InjectionSignal(
                        kind=DetectorKind(sig["kind"]),
                        segment_id=segment.id,
                        span=CharRange(start=int(sig["start"]), end=int(sig["end"])),
                    )
                )
            except (KeyError, TypeError, ValueError, ValidationError):
                dropped = True
                warnings.append(_warning("child_output_invalid", "body", "signal"))

    # --- P3-02 step 2 wiring (15 L-F30 as extended by the lead; P3-02r H3; L-G36) ---
    # Every signal becomes a segment flag (category = kind, one per segment and category) and
    # every over-cap segment a `detector_unscanned` warning. The item says `detectors: ran`
    # only when that succeeded and no signal was lost, never while a hit is dropped.
    unscanned: tuple[ParseWarning, ...] = ()
    if ran:
        try:
            wired_segments, wired_flags = flags_from_signals(segments, signals, flags)
            unscanned = unscanned_warnings(wired_segments, signals)
            segments, flags = list(wired_segments), list(wired_flags)
        except Exception:  # noqa: BLE001 (the hook's output could not be applied: say so)
            ran = False
            warnings.append(_warning("detector_wiring_failed", "body", ""))
        if dropped:
            ran = False
    # --- end of the P3-02 step 2 wiring ---

    def _red(value: Any, limit: int) -> str | None:
        if not isinstance(value, str) or not value:
            return None
        return red(value)[:limit] or None

    claimed_sender = _red(answer.get("claimed_sender"), 512)
    subject = _red(answer.get("subject"), 1024)
    attachments = _attachments(answer.get("attachments"), settings, limits, red)
    if red.entropy_hits:
        # P4-INT J (16 L-I31): the spans are masked above; the item gets one run-level flag.
        flags.append(_entropy_run_flag(flags))

    return WorkItem(
        id=new_ulid(),
        channel=received.channel,
        source_ref=received.source_name,
        received_at=utc_now(),
        content_hash=received.content_hash,
        idempotency_key=idempotency_key or received.idempotency_key,
        claimed_sender=claimed_sender,
        subject=subject,
        canonical_text=ref,
        segments=tuple(segments),
        attachments=attachments,
        parse_warnings=tuple(warnings[: limits.max_warnings + 2]) + unscanned,
        injection_signals=tuple(signals),
        flags=tuple(flags),
        truncated=bool(answer.get("truncated")),
        detectors=DetectorStatus.RAN if ran else DetectorStatus.NOT_BUILT,
        repo_id=repo_id,
        raw_path=received.raw_path or "",
        github=github,
    )


def normalise(
    received: Received,
    *,
    repo_id: str,
    settings: Any,
    title: str | None = None,
    github: GithubItemMeta | None = None,
    idempotency_key: str | None = None,
    redactor: Any = None,
    limits: IntakeLimits | None = None,
    registry: ProcessGroupRegistry | None = None,
) -> WorkItem:
    """Run the parse child over a received input and return a complete `WorkItem`."""
    from sentinel.policy.redactor import Redactor  # noqa: PLC0415 (heavy import, only here)

    limits = limits or IntakeLimits.from_settings(settings)
    redactor = redactor or Redactor.from_settings(settings)
    # P4-INT J: every text the item keeps, through the untrusted pass (entropy included).
    red = _ItemRedaction(redactor)
    # The file name is input text too (09 §2): redacted before it is stored on the item.
    received = dataclasses.replace(
        received, source_name=red(received.source_name)[:255] or "input"
    )
    common: dict[str, Any] = {
        "repo_id": repo_id,
        "settings": settings,
        "github": github,
        "idempotency_key": idempotency_key,
    }
    if received.reject_code is not None:
        reasons = [_warning(received.reject_code)]
        if received.channel is Channel.UNSUPPORTED:  # the contract requires this warning
            reasons.append(_warning(UNSUPPORTED_FORMAT_WARNING))
        return _empty_item(received, reasons, **common)
    if received.unsupported:
        return _empty_item(received, [_warning(UNSUPPORTED_FORMAT_WARNING)], **common)
    try:
        payload = read_stored(received, limits)
    except (IngestRefused, OSError):
        return _empty_item(received, [_warning("rejected_unreadable")], **common)

    warnings: list[ParseWarning] = []
    if _mismatch(payload[:8], received.channel) and received.channel is not Channel.GITHUB_ISSUE:
        warnings.append(_warning("format_mismatch"))
    # Redact the bytes before any cut: no segment boundary can split a secret (R2-09; the
    # per-segment redaction below stays as the second layer). PDFs are binary and skipped.
    if received.channel is not Channel.PDF and len(payload) <= MAX_INPUT_CHARS:
        payload = redactor.redact_bytes(payload)[0]
        limits = dataclasses.replace(limits, max_raw_bytes=limits.max_raw_bytes + 65_536)
    request = {"channel": received.channel.value, "variant": received.variant, "title": title}
    outcome = run_child(request, payload, limits, registry=registry)
    if (registry or parse_children()).closed:
        raise KillEngaged("the kill switch is engaged; intake stopped")  # not a parse failure
    # A timeout, crash or invalid answer is never a silent empty item: the warning names the
    # cause and the item is marked truncated (nothing of the input was kept).
    if outcome.result is None:
        return _empty_item(
            received,
            [*warnings, _warning(outcome.failure or "child_failure")],
            truncated=True,
            **common,
        )
    item = _build(received, outcome.result, warnings, red=red, limits=limits, **common)
    if item is None:
        return _empty_item(
            received, [*warnings, _warning("child_output_invalid")], truncated=True, **common
        )
    return item


def ingest_path(path: Path | str, *, repo_id: str, settings: Any, **kwargs: Any) -> WorkItem:
    """Receive and normalise one file (the whole of both phases; no dedupe in between)."""
    return normalise(receive_path(path, settings), repo_id=repo_id, settings=settings, **kwargs)


def normalise_text(
    text: str,
    channel: Channel,
    *,
    repo_id: str,
    settings: Any,
    title: str | None = None,
    source_ref: str = "text",
    github: GithubItemMeta | None = None,
    idempotency_key: str | None = None,
    **kwargs: Any,
) -> WorkItem:
    """Text that arrives already decoded (a GitHub issue title and body, `ingest` text): the
    same child, caps, timeout, detector hook, segmenter and hidden rules as `.md` (L-G26). The
    `title` becomes a `meta` segment, like an email subject. The key defaults to SHA-256 over
    the encoded text plus the channel; GitHub callers pass the L-G1 key."""
    data = text.encode("utf-8", errors="replace")
    received = receive_bytes(data, settings, name=source_ref, channel=channel)
    received = Received(
        channel,
        "",
        received.source_name,
        received.content_hash,
        idempotency_key_for(data, channel),
        received.size_bytes,
        received.raw_path,
        received.reject_code,
        False,
    )
    return normalise(
        received,
        repo_id=repo_id,
        settings=settings,
        title=title,
        github=github,
        idempotency_key=idempotency_key,
        **kwargs,
    )
