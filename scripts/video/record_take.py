# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Record one take of a real SENTINEL run, with no person at the computer (Phase 7).

What it does, in order:
1. Starts a small page server on 127.0.0.1 (the terminal pane, the page-source pane, the sync
   slate). Optionally starts a `serve` command in the recording checkout.
2. Logs in to the event page OFF camera, in a browser context that is not recorded. The token
   is read inside this process from the secrets file and never printed, stored or shown.
3. Opens one recorded browser context per pane (Playwright's own video recording). Every pane
   first shows a sync slate (a wall clock drawn as bits) so that its video's start time is
   measured, not assumed; `compose.py` cuts the slate away.
4. Runs the caller's trigger command and records the time. From here nothing is typed.
5. Follows the run through its own trace file (read only): first event, state changes, pull
   request, end. On the event page it clicks the new run in the run list (a view action). For
   `--kind kill` it clicks EMERGENCY STOP once while a test command runs in the sandbox. For
   `--kind github` it moves the public-page pane from the issue to the run's pull request,
   reloads it gently until its check shows a result, and opens the page's own checks box
   (views only: nothing is written on GitHub).
6. Runs the `--after` commands in the terminal pane, then stores `sentinel status <run>`,
   `sentinel trace stats <run>` and `sentinel trace verify <run>` and writes `take.json`.

The terminal pane shows the real command lines and exactly the lines the real processes
printed, as they arrive (read from a pipe: so no colours, and `PYTHONUNBUFFERED=1` so a line
is not held back). A line that holds a secrets-file value, the home path or an e-mail address
is replaced by a notice and counted; there should be none.

Never does: a GitHub write, `sentinel rearm`, `sentinel stop --all-instances`, a speed change.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))

import vidlib  # noqa: E402
from vidlib import Forbidden, iso, utc_now  # noqa: E402

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")
PR_URL_RE = re.compile(
    r"https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100})/pull/([1-9][0-9]{0,9})"
)
PR_REF_RE = re.compile(r"prs/[A-Za-z0-9._-]{1,64}/[A-Za-z0-9._-]{1,64}\.json")
CHECK_OK_RE = re.compile(r"^\s*(\d+) / (\d+) checks? OK\s*$")
CHECK_TEXT_RE = re.compile(
    r"All checks have passed|All checks have failed|Some checks were not successful|"
    r"Some checks haven.t completed yet|\d+ / \d+ checks? OK"
)
SLATE_BITS = 44
SLATE_CELL = 12
SLATE_X, SLATE_Y, SLATE_ROW, SLATE_GAP = 10, 10, 20, 10
MIN_RELOAD_S = 6.0


# --- the terminal feed ----------------------------------------------------------------------------


class Feed:
    """The lines of the terminal pane. Thread-safe; every line is also written to
    `terminal.jsonl` with its arrival time."""

    def __init__(self, path: Path, forbidden: Forbidden) -> None:
        self._lock = threading.Lock()
        self._lines: list[dict[str, Any]] = []
        self._file = open(path, "a", encoding="utf-8")  # noqa: SIM115 (closed in close())
        self._forbidden = forbidden
        self.hidden = 0
        self.titles: dict[str, str] = {}

    def add(self, term: str, kind: str, text: str, *, show: bool = True) -> None:
        text = ANSI_RE.sub("", text.replace("\r", ""))
        if self._forbidden.kinds(text):
            text = vidlib.HIDDEN_LINE
            self.hidden += 1
        item = {"t": iso(utc_now()), "term": term, "kind": kind, "text": text, "show": show}
        with self._lock:
            self._lines.append(item)
            self._file.write(json.dumps(item, ensure_ascii=False) + "\n")
            self._file.flush()

    def since(self, start: int) -> list[dict[str, Any]]:
        with self._lock:
            return [x for x in self._lines[start:]]

    def count(self) -> int:
        with self._lock:
            return len(self._lines)

    def close(self) -> None:
        with self._lock:
            self._file.close()


TERMINAL_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>terminal</title>
<style>
html, body { margin: 0; height: 100%; background: #0b0e14; }
body { display: flex; flex-direction: column; }
body.wide { flex-direction: row; }
.term { flex: 1 1 0; min-width: 0; min-height: 0; display: flex; flex-direction: column;
        border-bottom: 2px solid #2a3140; border-right: 2px solid #2a3140; }
.title { font: 600 13px "Noto Sans", "DejaVu Sans", sans-serif; color: #8b96a8;
         background: #141925; padding: 3px 10px; letter-spacing: 0.04em; }
pre { flex: 1 1 0; min-height: 0; margin: 0; padding: 6px 10px; overflow: hidden;
      font: __FONT__px/1.32 "DejaVu Sans Mono", monospace; color: #d6dbe5;
      white-space: pre-wrap; word-break: break-all; }
.cmd { color: #ffffff; font-weight: bold; }
.note { color: #8b96a8; }
</style></head><body>
<script>
"use strict";
const terms = {};
let next = 0;
const only = new URLSearchParams(location.search).get("only");
if (window.innerWidth > 2 * window.innerHeight) document.body.className = "wide";
function box(name, title) {
  if (only && name !== only) return null;
  if (terms[name]) return terms[name];
  const wrap = document.createElement("div");
  wrap.className = "term";
  const head = document.createElement("div");
  head.className = "title";
  head.textContent = title || name;
  const pre = document.createElement("pre");
  wrap.appendChild(head);
  wrap.appendChild(pre);
  document.body.appendChild(wrap);
  terms[name] = pre;
  return pre;
}
async function poll() {
  try {
    const response = await fetch("/lines?from=" + next, { cache: "no-store" });
    const doc = await response.json();
    for (const name of doc.order) box(name, doc.titles[name]);
    for (const item of doc.lines) {
      const pre = box(item.term, doc.titles[item.term]);
      if (!pre) continue;
      const span = document.createElement("span");
      if (item.kind === "cmd") { span.className = "cmd"; span.textContent = "$ " + item.text + "\\n"; }
      else if (item.kind === "note") { span.className = "note"; span.textContent = item.text + "\\n"; }
      else span.textContent = item.text + "\\n";
      pre.appendChild(span);
      pre.scrollTop = pre.scrollHeight;
    }
    next = doc.next;
  } catch (err) { /* the next poll tries again */ }
  setTimeout(poll, 80);
}
poll();
</script></body></html>
"""

SLATE_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>sync slate</title>
<style>
html, body { margin: 0; background: #000; }
.cell { position: absolute; width: __CELL__px; height: __ROW__px; background: #000; }
p { position: absolute; left: 10px; top: 80px; color: #9aa; font: 15px "DejaVu Sans Mono", monospace; }
</style></head><body><p>sync slate: the wall clock as bits (cut from every clip)</p>
<script>
"use strict";
const BITS = __BITS__, CELL = __CELL__, X = __X__, Y = __Y__, ROW = __ROW__, GAP = __GAP__;
const rows = [[], []];
for (let r = 0; r < 2; r++) for (let i = 0; i < BITS; i++) {
  const d = document.createElement("div");
  d.className = "cell";
  d.style.left = (X + i * CELL) + "px";
  d.style.top = (Y + r * (ROW + GAP)) + "px";
  document.body.appendChild(d);
  rows[r].push(d);
}
function draw() {
  const now = Date.now();
  for (let i = 0; i < BITS; i++) {
    const bit = Math.floor(now / Math.pow(2, BITS - 1 - i)) % 2 === 1;
    rows[0][i].style.background = bit ? "#fff" : "#000";
    rows[1][i].style.background = bit ? "#000" : "#fff";
  }
  requestAnimationFrame(draw);
}
draw();
</script></body></html>
"""

SOURCE_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>page source</title>
<style>
html, body { margin: 0; background: #0b0e14; }
h1 { font: 600 14px "Noto Sans", "DejaVu Sans", sans-serif; color: #8b96a8; background: #141925;
     margin: 0; padding: 5px 12px; }
pre { margin: 0; padding: 10px 12px; font: __FONT__px/1.4 "DejaVu Sans Mono", monospace;
      color: #d6dbe5; white-space: pre-wrap; word-break: break-word; }
.n { color: #5d6778; }
</style></head><body><h1 id="title"></h1><pre id="code"></pre>
<script>
"use strict";
fetch("/source-data?i=__INDEX__").then((r) => r.json()).then((doc) => {
  document.getElementById("title").textContent = doc.title;
  const code = document.getElementById("code");
  for (const row of doc.rows) {
    const n = document.createElement("span");
    n.className = "n";
    n.textContent = String(row.n).padStart(3, " ") + "  ";
    code.appendChild(n);
    code.appendChild(document.createTextNode(row.text + "\\n"));
  }
});
</script></body></html>
"""


class PageServer:
    """Serves the terminal pane, the page-source panes and the sync slate on 127.0.0.1."""

    def __init__(self, feed: Feed, font_px: int) -> None:
        self.feed = feed
        self.sources: list[dict[str, Any]] = []
        self.font_px = font_px
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:  # silence
                return

            def _send(self, body: bytes, ctype: str) -> None:
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802 (http.server API)
                try:
                    self._answer()
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the page was closed while an answer was on its way

            def _answer(self) -> None:
                url = urlparse(self.path)
                query = parse_qs(url.query)
                if url.path == "/terminal":
                    page = TERMINAL_HTML.replace("__FONT__", str(outer.font_px))
                    self._send(page.encode(), "text/html; charset=utf-8")
                elif url.path == "/lines":
                    start = int((query.get("from") or ["0"])[0])
                    items = [x for x in outer.feed.since(start)]
                    shown = [x for x in items if x["show"]]
                    body = {"lines": shown, "next": start + len(items),
                            "titles": outer.feed.titles, "order": list(outer.feed.titles)}
                    self._send(json.dumps(body).encode(), "application/json")
                elif url.path == "/slate":
                    page = (SLATE_HTML.replace("__BITS__", str(SLATE_BITS))
                            .replace("__CELL__", str(SLATE_CELL)).replace("__X__", str(SLATE_X))
                            .replace("__Y__", str(SLATE_Y)).replace("__ROW__", str(SLATE_ROW))
                            .replace("__GAP__", str(SLATE_GAP)))
                    self._send(page.encode(), "text/html; charset=utf-8")
                elif url.path == "/source":
                    index = int((query.get("i") or ["0"])[0])
                    page = (SOURCE_HTML.replace("__INDEX__", str(index))
                            .replace("__FONT__", str(outer.font_px)))
                    self._send(page.encode(), "text/html; charset=utf-8")
                elif url.path == "/source-data":
                    index = int((query.get("i") or ["0"])[0])
                    if 0 <= index < len(outer.sources):
                        self._send(json.dumps(outer.sources[index]).encode(), "application/json")
                    else:
                        self.send_error(404)
                else:
                    self.send_error(404)

        self.port = _free_port()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def add_source(self, checkout: Path, relative: str, lines: str) -> int:
        """A page-source view: the given lines of a file of the checkout, unchanged."""
        path = (checkout / relative).resolve()
        if not path.is_relative_to(checkout.resolve()):
            raise SystemExit(f"source pane: {relative} is outside the checkout")
        first, _, last = lines.partition("-")
        low, high = int(first), int(last or first)
        text = path.read_text(encoding="utf-8").splitlines()
        rows = [{"n": n, "text": text[n - 1]} for n in range(low, min(high, len(text)) + 1)]
        self.sources.append({"title": f"page source: {relative}, lines {low} to {high}",
                             "rows": rows})
        return len(self.sources) - 1

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


def _free_port() -> int:
    for port in range(18900, 19000):
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise SystemExit("no free port between 18900 and 18999")


# --- commands -------------------------------------------------------------------------------------


def child_env() -> dict[str, str]:
    """The environment of every command: this process's, without this script's own virtual
    environment (so `uv run` uses the checkout's), and unbuffered so lines arrive as printed."""
    env = dict(os.environ)
    env.pop("VIRTUAL_ENV", None)
    env["PYTHONUNBUFFERED"] = "1"
    return env


@dataclass
class Command:
    label: str
    display: str
    argv: list[str]
    started: str | None = None
    ended: str | None = None
    exit_code: int | None = None
    pid: int | None = None
    proc: Any = None

    def record(self) -> dict[str, Any]:
        return {"label": self.label, "command": self.display, "started": self.started,
                "ended": self.ended, "exit_code": self.exit_code}


async def start_command(cmd: Command, cwd: Path, feed: Feed, term: str, *, show: bool) -> None:
    """Start one command; its command line and every output line go to the feed as they come."""
    cmd.started = iso(utc_now())
    feed.add(term, "cmd", cmd.display, show=show)
    cmd.proc = await asyncio.create_subprocess_exec(
        *cmd.argv, cwd=cwd, env=child_env(), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
        limit=4 * 1024 * 1024,
    )
    cmd.pid = cmd.proc.pid

    async def pump() -> None:
        assert cmd.proc.stdout is not None
        while True:
            try:
                raw = await cmd.proc.stdout.readline()
            except ValueError:  # a line over the limit: shown as cut
                raw = b"[a line too long for the recorder was cut]\n"
            if not raw:
                break
            feed.add(term, "out", raw.decode("utf-8", errors="replace").rstrip("\n"), show=show)
        cmd.exit_code = await cmd.proc.wait()
        cmd.ended = iso(utc_now())

    cmd.pump = asyncio.create_task(pump())  # type: ignore[attr-defined]


async def run_command(cmd: Command, cwd: Path, feed: Feed, term: str, *, show: bool,
                      timeout: float = 300.0) -> None:
    await start_command(cmd, cwd, feed, term, show=show)
    try:
        await asyncio.wait_for(asyncio.shield(cmd.pump), timeout)  # type: ignore[attr-defined]
    except TimeoutError:
        stop_group(cmd, signal.SIGTERM)


def stop_group(cmd: Command, sig: int) -> None:
    """Signal the process group of a command this script started (never another process)."""
    if cmd.pid is None or cmd.exit_code is not None:
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(cmd.pid, sig)


async def capture(argv: list[str], cwd: Path, out: Path, forbidden: Forbidden) -> dict[str, Any]:
    """Run a command off camera and store its output (forbidden lines replaced) in `out`."""
    proc = await asyncio.create_subprocess_exec(
        *argv, cwd=cwd, env=child_env(), stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    raw, _ = await proc.communicate()
    lines = [vidlib.HIDDEN_LINE if forbidden.kinds(line) else line
             for line in raw.decode("utf-8", errors="replace").splitlines()]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"command": shlex.join(argv), "exit_code": proc.returncode, "file": out.name}


# --- following the run through its trace ------------------------------------------------------------


@dataclass
class Watch:
    """Reads the data directory's trace files (read only) while the run happens."""

    data_dir: Path
    known_runs: set[str] = field(default_factory=set)
    run_id: str | None = None
    work_item_id: str | None = None
    state: str = "-"
    active_tool: str | None = None
    last_seq: int = 0
    times: dict[str, str] = field(default_factory=dict)
    state_changes: list[dict[str, Any]] = field(default_factory=list)
    flags: list[dict[str, Any]] = field(default_factory=list)
    observed: dict[str, str] = field(default_factory=dict)
    pr_ref: str | None = None
    ended: bool = False
    outcome: str | None = None
    system: list[dict[str, Any]] = field(default_factory=list)
    _run_offset: int = 0
    _run_tail: bytes = b""
    _sys_offset: int = 0
    _sys_tail: bytes = b""

    def __post_init__(self) -> None:
        self.runs_dir = self.data_dir / "traces" / "runs"
        self.system_path = self.data_dir / "traces" / "system.jsonl"
        if self.runs_dir.is_dir():
            self.known_runs = {p.name for p in self.runs_dir.glob("*.jsonl")}
        if self.system_path.is_file():
            self._sys_offset = self.system_path.stat().st_size

    def poll(self) -> None:
        if self.run_id is None and self.runs_dir.is_dir():
            fresh = sorted(p.name for p in self.runs_dir.glob("*.jsonl")
                           if p.name not in self.known_runs)
            if fresh:
                self.run_id = fresh[0].removesuffix(".jsonl")
                self.observed["run_trace_seen"] = iso(utc_now())
        if self.run_id is not None:
            path = self.runs_dir / f"{self.run_id}.jsonl"
            self._run_offset, self._run_tail, lines = _read_new(path, self._run_offset,
                                                                self._run_tail)
            for event in lines:
                self._on_event(event)
        if self.system_path.is_file():
            self._sys_offset, self._sys_tail, lines = _read_new(self.system_path,
                                                                self._sys_offset, self._sys_tail)
            for event in lines:
                self.system.append(event)
                kind = str(event.get("type"))
                if kind.startswith("kill."):
                    self.times.setdefault(kind.replace(".", "_"), str(event.get("ts")))

    def _on_event(self, event: dict[str, Any]) -> None:
        kind, data, ts = str(event.get("type")), event.get("data") or {}, str(event.get("ts"))
        seq = int(event.get("seq") or 0)
        self.last_seq = max(self.last_seq, seq)
        if seq == 1:
            self.times["first_event"] = ts
            self.observed["first_event"] = iso(utc_now())
        if kind == "run.created":
            self.work_item_id = data.get("work_item_id")
        elif kind == "state.transition":
            self.state = str(data.get("to_state"))
            self.state_changes.append({"seq": seq, "ts": ts, "from": data.get("from_state"),
                                       "to": data.get("to_state")})
            self.times.setdefault(f"state:{self.state}", ts)
        elif kind == "tool.started":
            self.active_tool = str(data.get("action"))
        elif kind in ("tool.finished", "tool.failed"):
            self.active_tool = None
        elif kind == "flag.raised":
            flag = data.get("flag") or {}
            self.flags.append({"seq": seq, "ts": ts, "category": flag.get("category"),
                               "source": flag.get("source")})
            self.times.setdefault("first_flag", ts)
        elif kind == "ledger.committed":
            entry = data.get("entry") or {}
            if entry.get("action") == "open_pr" and entry.get("external_ref"):
                self.pr_ref = str(entry["external_ref"])
                self.times.setdefault("pr_opened", ts)
        elif kind == "run.outcome":
            self.ended = True
            self.outcome = data.get("outcome")
            self.times["run_ended"] = ts
            self.observed["run_ended"] = iso(utc_now())


def _read_new(path: Path, offset: int, tail: bytes) -> tuple[int, bytes, list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []
    try:
        with open(path, "rb") as handle:
            handle.seek(offset)
            chunk = handle.read()
    except OSError:
        return offset, tail, events
    if not chunk:
        return offset, tail, events
    data = tail + chunk
    lines = data.split(b"\n")
    for raw in lines[:-1]:
        with contextlib.suppress(ValueError):
            item = json.loads(raw)
            if isinstance(item, dict):
                events.append(item)
    return offset + len(chunk), lines[-1], events


# --- panes ----------------------------------------------------------------------------------------


@dataclass
class Pane:
    name: str
    spec: str
    width: int
    height: int
    kind: str = ""
    url: str = ""
    follow: str | None = None
    context: Any = None
    page: Any = None
    created: str | None = None
    video: str | None = None
    lines_seen: dict[str, str] = field(default_factory=dict)
    reload: dict[str, Any] = field(default_factory=dict)
    nav_block: str | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def parse_pane(text: str) -> Pane:
    name, _, rest = text.partition("=")
    if not name or not rest:
        raise SystemExit(f"--pane {text!r}: use NAME=SPEC[@WIDTHxHEIGHT]")
    spec, width, height = rest, 960, 900
    match = re.search(r"@(\d+)x(\d+)$", rest)
    if match:
        spec, width, height = rest[: match.start()], int(match.group(1)), int(match.group(2))
    if width < SLATE_X * 2 + SLATE_BITS * SLATE_CELL or height < 120:
        raise SystemExit(f"--pane {name}: at least 548x120 (the sync slate needs it)")
    if width % 2 or height % 2:
        raise SystemExit(f"--pane {name}: width and height must be even")
    return Pane(name=name, spec=spec, width=width, height=height)


async def sample_text(pane: Pane) -> None:
    """Remember every distinct line of text the pane's page holds (for `check_frames.py`)."""
    try:
        text = await pane.page.evaluate("document.body ? document.body.innerText : ''")
    except Exception:
        return
    now = iso(utc_now())
    for line in str(text).splitlines():
        line = line.strip()
        if line and line not in pane.lines_seen:
            pane.lines_seen[line] = now


# --- the sync slate ---------------------------------------------------------------------------------


def slate_times(video: Path, fps: float = 25.0) -> list[tuple[float, int]]:
    """(video time in s, wall clock in ms) for every frame of `video` that shows a valid slate."""
    width, height = SLATE_BITS * SLATE_CELL, SLATE_ROW * 2 + SLATE_GAP
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(video), "-vf",
         f"crop={width}:{height}:{SLATE_X}:{SLATE_Y},format=gray", "-f", "rawvideo", "-"],
        capture_output=True, check=True)
    size = width * height
    found = []
    for index in range(len(proc.stdout) // size):
        frame = proc.stdout[index * size:(index + 1) * size]
        value, valid = 0, True
        for bit in range(SLATE_BITS):
            x = bit * SLATE_CELL + SLATE_CELL // 2
            top = frame[(SLATE_ROW // 2) * width + x] > 128
            bottom = frame[(SLATE_ROW + SLATE_GAP + SLATE_ROW // 2) * width + x] > 128
            if top == bottom:
                valid = False
                break
            value = (value << 1) | int(top)
        if valid and value > 1_600_000_000_000:
            found.append((index / fps, value))
    return found


def measure_start(video: Path) -> dict[str, Any]:
    """The wall-clock time of the video's first frame, from the slates at its start and end.

    A frame at video time T that shows the clock value W was captured at or just after W, so
    the video's time zero is at least W - T; the largest such value is the estimate. The same
    from the end slate gives the drift over the take."""
    frames = slate_times(video)
    if not frames:
        return {"t0": None, "frames": 0}
    duration = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
         str(video)], capture_output=True, text=True, check=True).stdout.strip() or 0)
    early = [w - t * 1000 for t, w in frames if t < duration / 2]
    late = [w - t * 1000 for t, w in frames if t >= duration / 2]
    result: dict[str, Any] = {"frames": len(frames), "duration_s": round(duration, 3)}
    if early:
        t0 = max(early)
        result["t0_ms"] = t0
        result["t0"] = iso(vidlib.parse_iso("1970-01-01T00:00:00Z") + vidlib._delta(t0 / 1000))
    else:
        result["t0"] = None
    if early and late:
        result["drift_ms"] = round(max(late) - max(early), 1)
    return result


# --- the take ---------------------------------------------------------------------------------------


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--checkout", type=Path, required=True, help="the recording checkout")
    p.add_argument("--kind", choices=("plain", "kill", "hostile", "inbox", "github"),
                   required=True, help="what the take is (kill clicks STOP; github follows the PR)")
    p.add_argument("--scenario", default=None, help="a label, for example S02 (stored only)")
    p.add_argument("--out", type=Path, required=True, help="the take folder (new)")
    p.add_argument("--pane", action="append", default=[], metavar="NAME=SPEC[@WxH]",
                   help="SPEC: terminal | terminal:serve | terminal:log | terminal:main (one "
                        "terminal only) | monitor | monitor#<element id to keep in view> | "
                        "file:<path in the checkout> | source:<path in the checkout>:<first>-<last> "
                        "| https://... (a public page, reloaded gently)")
    p.add_argument("--serve", default=None,
                   help="a command started in the checkout before the take and ended after it")
    p.add_argument("--serve-show", action="store_true", help="show --serve in the terminal pane")
    p.add_argument("--tail-log", type=Path, default=None,
                   help="show the new lines of this log file in the terminal pane")
    p.add_argument("--tail-label", default="log", help="the title of the --tail-log terminal")
    p.add_argument("--tail-backlog", type=int, default=3,
                   help="how many lines the log already had are shown at the start")
    p.add_argument("--trigger", required=True, help="the command run at the take's start")
    p.add_argument("--trigger-hide", action="store_true",
                   help="do not show the trigger's command line and output in the terminal pane")
    p.add_argument("--after", action="append", default=[],
                   help="a command run in the terminal pane after the run ended; "
                        "{run}, {pr_record} and {pr_md} are filled in")
    p.add_argument("--after-delay", type=float, default=1.0,
                   help="seconds between the run's end and the first --after command")
    p.add_argument("--after-gap", type=float, default=1.0,
                   help="seconds after each --after command (time to read its output)")
    p.add_argument("--kill-delay-ms", type=int, default=0,
                   help="--kind kill: wait this long after the test command started, then click")
    p.add_argument("--lead-in", type=float, default=2.0, help="seconds on camera before the trigger")
    p.add_argument("--post-wait", type=float, default=4.0, help="seconds on camera after the last step")
    p.add_argument("--timeout", type=float, default=420.0, help="give up after this many seconds")
    p.add_argument("--kill-on", default="REPRODUCING,VERIFYING",
                   help="--kind kill: click STOP in one of these states")
    p.add_argument("--kill-tool", default="run_tests,v1_rerun,v2,v3_suite",
                   help="--kind kill: click STOP while one of these sandbox commands runs")
    p.add_argument("--github-pane", default="github", help="--kind github: the pane that follows the PR")
    p.add_argument("--pr-wait-s", type=float, default=120.0,
                   help="--kind github: wait this long after the run ended for the check result")
    p.add_argument("--check-hold", type=float, default=6.0,
                   help="--kind github: seconds the checks box stays on screen once it is shown")
    p.add_argument("--no-check-box", action="store_true",
                   help="--kind github: do not open the checks box (no click on the status icon)")
    p.add_argument("--reload-s", type=float, default=7.0,
                   help=f"seconds between reloads of a public page (at least {MIN_RELOAD_S:g})")
    p.add_argument("--font-px", type=int, default=15, help="font size of the terminal pane")
    p.add_argument("--note", default="", help="a note stored in take.json")
    args = p.parse_args()
    if not args.pane:
        p.error("give at least one --pane")
    if args.reload_s < MIN_RELOAD_S:
        p.error(f"--reload-s must be at least {MIN_RELOAD_S:g}")
    return args


class Take:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.checkout = args.checkout.resolve()
        if not (self.checkout / "sentinel.toml").is_file():
            raise SystemExit(f"{self.checkout}: not a SENTINEL checkout")
        self.config = vidlib.checkout_config(self.checkout)
        self.out = args.out.resolve()
        if self.out.exists() and any(self.out.iterdir()):
            raise SystemExit(f"{self.out} exists and is not empty: a take is never overwritten")
        (self.out / "raw").mkdir(parents=True, exist_ok=True)
        (self.out / "pane_text").mkdir(exist_ok=True)
        secrets = vidlib.env_values(self.checkout)
        self.forbidden = Forbidden(secrets)
        self._token = secrets.get("SENTINEL_DASHBOARD_TOKEN", "")
        self.feed = Feed(self.out / "terminal.jsonl", self.forbidden)
        self.server = PageServer(self.feed, args.font_px)
        self.panes = [parse_pane(text) for text in args.pane]
        if len({p.name for p in self.panes}) != len(self.panes):
            raise SystemExit("pane names must differ")
        self.watch = Watch(self.config["data_dir"])
        self.times: dict[str, str] = {}
        self.commands: list[Command] = []
        self.kill: dict[str, Any] = {}
        self.github: dict[str, Any] = {}
        self.problems: list[str] = []
        self.soft: list[str] = []  # reported with a PROBLEM line, but the take is not failed
        self.serve_cmd: Command | None = None
        self.monitor_url = f"http://127.0.0.1:{self.config['port']}"
        self.reports_before = self._kill_reports()

    # --- small helpers ---

    def _kill_reports(self) -> set[str]:
        folder = self.config["data_dir"] / "reports"
        return {p.name for p in folder.glob("kill-*.txt")} if folder.is_dir() else set()

    def mark(self, name: str) -> str:
        self.times[name] = iso(utc_now())
        return self.times[name]

    def monitor_panes(self) -> list[Pane]:
        return [p for p in self.panes if p.kind == "monitor"]

    def fill(self, text: str) -> str:
        values = {"run": self.watch.run_id or ""}
        if self.watch.pr_ref and PR_REF_RE.fullmatch(self.watch.pr_ref):
            record = (self.config["data_dir"] / self.watch.pr_ref)
            with contextlib.suppress(ValueError):
                relative = record.relative_to(self.checkout).as_posix()
                values["pr_record"] = relative
                values["pr_md"] = relative.removesuffix(".json") + ".md"
        for key, value in values.items():
            text = text.replace("{" + key + "}", value)
        if re.search(r"\{(run|pr_record|pr_md)\}", text):
            raise ValueError(f"cannot fill in {text!r}: the run has no such value")
        return text

    # --- setting up ---

    def resolve_panes(self) -> None:
        for pane in self.panes:
            spec = pane.spec
            if spec == "terminal" or spec.startswith("terminal:"):
                only = spec.partition(":")[2]
                if only and only not in ("serve", "log", "main"):
                    raise SystemExit(f"--pane {pane.name}: terminal:serve, terminal:log or "
                                     "terminal:main")
                pane.kind = "terminal"
                pane.url = self.server.base + "/terminal" + (f"?only={only}" if only else "")
            elif spec == "monitor" or spec.startswith("monitor#"):
                pane.kind, pane.url = "monitor", self.monitor_url + "/"
                pane.follow = spec.partition("#")[2] or None
            elif spec.startswith("file:"):
                path = (self.checkout / spec[5:]).resolve()
                if not path.is_relative_to(self.checkout) or not path.is_file():
                    raise SystemExit(f"--pane {pane.name}: no such file in the checkout")
                pane.kind, pane.url = "file", path.as_uri()
            elif spec.startswith("source:"):
                relative, _, lines = spec[7:].rpartition(":")
                index = self.server.add_source(self.checkout, relative, lines)
                pane.kind, pane.url = "source", f"{self.server.base}/source?i={index}"
            elif spec.startswith("https://"):
                pane.kind, pane.url = "web", spec
            else:
                raise SystemExit(f"--pane {pane.name}: unknown SPEC {spec!r}")

    async def start_serve(self) -> None:
        if self.args.serve:
            self.serve_cmd = Command("serve", self.args.serve, shlex.split(self.args.serve))
            if self.args.serve_show:
                self.feed.titles["serve"] = "terminal 1"
            await start_command(self.serve_cmd, self.checkout, self.feed, "serve",
                                show=self.args.serve_show)
        if self.monitor_panes() or self.args.serve:
            await self.wait_monitor()

    async def wait_monitor(self) -> None:
        for _ in range(200):
            if self.serve_cmd is not None and self.serve_cmd.exit_code is not None:
                raise SystemExit(f"--serve ended early with exit code {self.serve_cmd.exit_code}; "
                                 f"see {self.out / 'terminal.jsonl'}")
            try:
                with urllib.request.urlopen(self.monitor_url + "/login", timeout=1) as response:
                    if response.status == 200:
                        return
            except OSError:
                pass
            await asyncio.sleep(0.2)
        raise SystemExit(f"the event page does not answer at {self.monitor_url}")

    async def login_state(self, browser: Any) -> str:
        """Log in to the event page in a context that is not recorded; return the path of the
        saved storage state (a session cookie; deleted at the end of the take)."""
        if len(self._token) < 16:
            raise SystemExit("no dashboard token in the secrets file (set SENTINEL_ENV_FILE)")
        context = await browser.new_context()
        page = await context.new_page()
        await page.goto(self.monitor_url + "/login")
        await page.fill("#token", self._token)
        await page.click("button[type=submit]")
        await page.wait_for_url(self.monitor_url + "/")
        handle, path = tempfile.mkstemp(prefix="sentinel-video-state-", suffix=".json")
        os.close(handle)
        os.chmod(path, 0o600)
        await context.storage_state(path=path)
        await context.close()
        return path

    async def open_panes(self, browser: Any, state_path: str | None) -> None:
        for pane in self.panes:
            options: dict[str, Any] = {
                "viewport": {"width": pane.width, "height": pane.height},
                "record_video_dir": str(self.out / "raw" / f"_{pane.name}"),
                "record_video_size": {"width": pane.width, "height": pane.height},
                "locale": "en-US", "timezone_id": "UTC",
            }
            if pane.kind == "monitor" and state_path:
                options["storage_state"] = state_path
            pane.context = await browser.new_context(**options)
            if pane.kind == "file":
                await pane.context.route("**/*", self._only_files)
            pane.created = iso(utc_now())
            pane.page = await pane.context.new_page()
            await pane.page.goto(self.server.base + "/slate")
        await asyncio.sleep(1.2)
        for pane in self.panes:
            if pane.kind == "web":
                await pane.page.route("**/*", self._guard_for(pane))
                await self.goto_web(pane, pane.url)
            else:
                await pane.page.goto(pane.url)
        for pane in self.monitor_panes():
            await pane.page.wait_for_selector("#runs", state="attached", timeout=10000)

    async def _only_files(self, route: Any) -> None:
        """A page shown from a file loads nothing from the network (this script's own sync
        slate excepted)."""
        url = route.request.url
        if url.startswith("file:") or url.startswith(self.server.base + "/slate"):
            await route.continue_()
        else:
            await route.abort()

    def _guard_for(self, pane: Pane) -> Any:
        async def handler(route: Any) -> None:
            await self._guard(pane, route)

        return handler

    async def _guard(self, pane: Pane, route: Any) -> None:
        """A failed or refused load of a public page never replaces the last good view: the
        navigation is dropped and reloading stops (noted in take.json)."""
        request = route.request
        if not (request.is_navigation_request() and request.frame == pane.page.main_frame):
            await route.continue_()
            return
        try:
            response = await route.fetch()
        except Exception as exc:
            pane.nav_block = f"load failed ({type(exc).__name__})"
            await route.abort()
            return
        if response.status >= 400:
            pane.nav_block = f"HTTP {response.status}"
            await route.abort()
            return
        await route.fulfill(response=response)

    async def goto_web(self, pane: Pane, url: str, *, reload: bool = False) -> bool:
        """Load or reload a public page (a view only). False: the load was refused or failed;
        the pane keeps its last good view and is not reloaded again."""
        info = pane.reload
        async with pane.lock:  # one load at a time per pane
            if info.get("stopped"):
                return False
            pane.nav_block = None
            try:
                if reload:
                    await pane.page.reload(wait_until="domcontentloaded", timeout=20000)
                else:
                    await pane.page.goto(url, wait_until="domcontentloaded", timeout=20000)
            except Exception as exc:
                if pane.nav_block is None:
                    pane.nav_block = f"load failed ({type(exc).__name__})"
            info["loads"] = info.get("loads", 0) + 1
            info["last"] = iso(utc_now())
            if pane.nav_block is not None:
                info["stopped"] = {"at": iso(utc_now()), "why": pane.nav_block, "url": url}
                self.problems.append(f"pane {pane.name}: reloading stopped: {pane.nav_block}; "
                                     "the last good view stays")
                return False
            return True

    # --- the tasks that run during the take ---

    async def task_watch(self) -> None:
        while True:
            self.watch.poll()
            await asyncio.sleep(0.03)

    async def task_text(self) -> None:
        while True:
            for pane in self.panes:
                await sample_text(pane)
            await asyncio.sleep(1.0)

    async def task_tail(self) -> None:
        path: Path = self.args.tail_log
        offset, tail = 0, b""
        if path.is_file():
            data = path.read_bytes()
            lines = data.split(b"\n")
            backlog = [x for x in lines[:-1]][-self.args.tail_backlog:] if self.args.tail_backlog else []
            for raw in backlog:
                self.feed.add("log", "out", raw.decode("utf-8", errors="replace"))
            offset = len(data) - len(lines[-1])
        while True:
            try:
                with open(path, "rb") as handle:
                    handle.seek(offset)
                    chunk = handle.read()
            except OSError:
                chunk = b""
            if chunk:
                offset += len(chunk)
                parts = (tail + chunk).split(b"\n")
                tail = parts[-1]
                for raw in parts[:-1]:
                    self.feed.add("log", "out", raw.decode("utf-8", errors="replace"))
            await asyncio.sleep(0.1)

    async def task_monitor(self, pane: Pane) -> None:
        """Open the new run on the event page (a click in the run list), then keep the chosen
        part of the page in view."""
        while self.watch.run_id is None:
            await asyncio.sleep(0.05)
        button = pane.page.locator("#runs button", has_text=self.watch.run_id)
        while True:
            try:
                await button.first.click(timeout=500)
                break
            except Exception:
                await asyncio.sleep(0.05)
        self.times.setdefault("monitor_run_opened", iso(utc_now()))
        pane.reload["run_opened"] = iso(utc_now())
        if not pane.follow:
            return
        script = ("window.scrollTo(0, document.body.scrollHeight)" if pane.follow == "end" else
                  "(id) => { const e = document.getElementById(id); if (!e) return; "
                  "const h = e.previousElementSibling || e; "
                  "window.scrollTo(0, h.getBoundingClientRect().top + window.scrollY - 8); }")
        while True:
            with contextlib.suppress(Exception):
                if pane.follow == "end":
                    await pane.page.evaluate(script)
                else:
                    await pane.page.evaluate(script, pane.follow)
            await asyncio.sleep(0.4)

    async def task_reload(self, pane: Pane) -> None:
        while True:
            await asyncio.sleep(self.args.reload_s)
            if pane.reload.get("hold"):
                continue
            if not await self.goto_web(pane, pane.page.url, reload=True):
                return

    async def task_kill(self) -> None:
        """One click on EMERGENCY STOP while a test command runs in the sandbox."""
        states = {s.strip() for s in self.args.kill_on.split(",") if s.strip()}
        tools = {s.strip() for s in self.args.kill_tool.split(",") if s.strip()}
        pane = self.monitor_panes()[0]
        while True:
            w = self.watch
            if w.ended:
                self.problems.append("the run ended before a kill point was reached: no click")
                return
            if ("monitor_run_opened" in self.times and w.state in states
                    and w.active_tool in tools):
                break
            await asyncio.sleep(0.01)
        if self.args.kill_delay_ms > 0:
            await asyncio.sleep(self.args.kill_delay_ms / 1000)
        self.kill = {"delay_ms_after_tool_start": self.args.kill_delay_ms,
                     "state_at_click": self.watch.state,
                     "active_tool_at_click": self.watch.active_tool,
                     "last_seq_at_click": self.watch.last_seq,
                     "button": "#stop-all (EMERGENCY STOP)"}
        self.mark("kill_click")
        await pane.page.click("#stop-all")
        self.mark("kill_click_done")

    async def task_github(self) -> None:
        """Move the GitHub pane to the pull request once the run recorded it, then reload it
        gently until its check shows a result. Views only: nothing is written on GitHub."""
        pane = next((p for p in self.panes if p.name == self.args.github_pane), None)
        if pane is None or pane.kind != "web":
            self.problems.append(f"no public-page pane named {self.args.github_pane!r}")
            return
        while self.watch.pr_ref is None:
            if self.watch.ended:
                return
            await asyncio.sleep(0.1)
        url = self._pr_url_from_record()
        how = "the run's pull request record"
        pane.reload["hold"] = True
        if url is None:
            url = await self._pr_url_from_list(pane)
            how = "the public list of pull requests (title holds the work item ID)"
        if url is None:
            self.problems.append("the pull request's address was not found")
            pane.reload["hold"] = False
            return
        match = PR_URL_RE.fullmatch(url)
        self.github.update({"pr_url": url, "pr_number": match.group(2) if match else None,
                            "pr_url_from": how})
        if await self.goto_web(pane, url):
            self.github["pr_page_shown"] = self.mark("pr_page_shown")
        seen: list[dict[str, str]] = []
        self.github["checks_seen"] = seen
        loop = asyncio.get_running_loop()
        while True:
            # Between two loads the page is read once a second: GitHub fills the check in after
            # the page itself has loaded.
            next_load = loop.time() + self.args.reload_s
            while True:
                texts = await _check_texts(pane)
                for text in texts:
                    if not seen or seen[-1]["text"] != text:
                        seen.append({"at": iso(utc_now()), "text": text})
                final = _final_check(texts)
                if final is not None:
                    self.github["check_result_text"] = final
                    self.github["check_result_shown"] = self.mark("check_result_shown")
                    await self.show_check_box(pane)
                    return
                if loop.time() >= next_load:
                    break
                await asyncio.sleep(1.0)
            if pane.reload.get("stopped"):
                return
            if self.watch.ended and "run_ended_seen" in self.times:
                waited = vidlib.seconds_between(self.times["run_ended_seen"], iso(utc_now()))
                if waited > self.args.pr_wait_s:
                    self.github["check_result_text"] = None
                    self.problems.append(
                        f"no check result on the page within {self.args.pr_wait_s:g} s of the end")
                    await self.show_check_box(pane)
                    return
            await self.goto_web(pane, url, reload=True)

    async def show_check_box(self, pane: Pane) -> None:
        """Bring the pull request page's checks box on screen and hold it there.

        A visitor who is not logged in sees the checks only behind the status icon beside the
        commit. So: scroll that icon into view (smoothly, about one second), open the page's
        own box with one click on the icon (a view: it writes nothing on GitHub), make sure
        the whole box is in view, and hold. Reloading has stopped by now. If the icon or the
        box is not found the view is left as it is, with a PROBLEM line that does not fail
        the take."""
        page = pane.page
        pane.reload["hold"] = True
        try:
            found = await page.evaluate(_CHECK_SCROLL)
            if not found:
                self.soft.append("the checks box was not shown: no status icon on the page")
                return
            await asyncio.sleep(1.1)
            self.github["check_icon_in_view"] = self.mark("check_icon_in_view")
            if self.args.no_check_box:
                await asyncio.sleep(self.args.check_hold)
                return
            await page.locator("details.commit-build-statuses > summary").last.click(timeout=3000)
            box = None
            for _ in range(40):
                box = await page.evaluate(_CHECK_BOX)
                if box and box.get("text"):
                    break
                await asyncio.sleep(0.1)
            if not box or not box.get("text"):
                self.soft.append("the checks box did not open after the click on the status icon")
                return
            await asyncio.sleep(1.1)  # the page's own smooth scroll, if the box was cut off
            box = await page.evaluate(_CHECK_BOX) or box
            lines = [x.strip() for x in str(box["text"]).splitlines() if x.strip()]
            self.github["check_box_text"] = " | ".join(lines)
            self.github["check_box_fully_in_view"] = bool(box.get("in_view"))
            self.github["check_box_shown"] = self.mark("check_box_shown")
            if not box.get("in_view"):
                self.soft.append("the checks box is open but not fully inside the pane")
            await asyncio.sleep(self.args.check_hold)
        except Exception as exc:
            self.soft.append(f"the checks box was not shown ({type(exc).__name__})")

    def _pr_url_from_record(self) -> str | None:
        ref = self.watch.pr_ref or ""
        if PR_REF_RE.fullmatch(ref) is None or ".." in ref.split("/"):
            return None
        try:
            record = json.loads((self.config["data_dir"] / ref).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        url = record.get("external_ref") if isinstance(record, dict) else None
        match = PR_URL_RE.fullmatch(url) if isinstance(url, str) else None
        owner_repo = self.config.get("owner_repo")
        if match is None or not owner_repo or match.group(1).lower() != str(owner_repo).lower():
            return None
        return url

    async def _pr_url_from_list(self, pane: Pane) -> str | None:
        owner_repo, item = self.config.get("owner_repo"), self.watch.work_item_id
        if not owner_repo or not item:
            return None
        if not await self.goto_web(pane, f"https://github.com/{owner_repo}/pulls"):
            return None
        links = await pane.page.eval_on_selector_all(
            "a[href*='/pull/']", "els => els.map(e => [e.href, e.textContent || ''])")
        for href, text in links:
            if item in text and PR_URL_RE.fullmatch(href):
                return str(href)
        return None

    # --- the take itself ---

    async def run(self) -> None:
        from playwright.async_api import async_playwright

        args = self.args
        self.resolve_panes()
        if args.kind == "kill" and not self.monitor_panes():
            raise SystemExit("--kind kill needs a monitor pane (the STOP button is on it)")
        state_path: str | None = None
        tasks: list[asyncio.Task[Any]] = []
        trigger = Command("trigger", args.trigger, shlex.split(args.trigger))
        self.commands.append(trigger)
        try:
            await self.start_serve()
            async with async_playwright() as play:
                browser = await play.chromium.launch()
                try:
                    if self.monitor_panes():
                        state_path = await self.login_state(browser)
                    if args.tail_log is not None:
                        self.feed.titles["log"] = args.tail_label
                        tasks.append(asyncio.create_task(self.task_tail()))
                    if not args.trigger_hide or args.after:
                        self.feed.titles["main"] = ("terminal 2" if len(self.feed.titles) else
                                                    "terminal")
                    await self.open_panes(browser, state_path)
                    self.mark("take_start")
                    tasks.append(asyncio.create_task(self.task_watch()))
                    tasks.append(asyncio.create_task(self.task_text()))
                    for pane in self.monitor_panes():
                        tasks.append(asyncio.create_task(self.task_monitor(pane)))
                    for pane in self.panes:
                        if pane.kind == "web":
                            tasks.append(asyncio.create_task(self.task_reload(pane)))
                    await asyncio.sleep(args.lead_in)
                    # The trigger: the caller's command. From here nothing is typed.
                    self.mark("trigger")
                    await start_command(trigger, self.checkout, self.feed, "main",
                                        show=not args.trigger_hide)
                    kill_task = (asyncio.create_task(self.task_kill())
                                 if args.kind == "kill" else None)
                    github_task = (asyncio.create_task(self.task_github())
                                   if args.kind == "github" else None)
                    await self.until_done(trigger, kill_task, github_task)
                    await asyncio.sleep(args.post_wait)
                    for pane in self.panes:
                        await sample_text(pane)
                    self.watch.poll()
                    self.mark("take_end")
                    for task in tasks + [t for t in (kill_task, github_task) if t]:
                        task.cancel()
                    for pane in self.panes:  # the end slate: measures drift; cut from every clip
                        with contextlib.suppress(Exception):
                            await pane.page.unroute_all()
                            await pane.page.goto(self.server.base + "/slate")
                    await asyncio.sleep(1.2)
                finally:
                    for pane in self.panes:
                        if pane.context is not None:
                            with contextlib.suppress(Exception):
                                await pane.context.close()
                            with contextlib.suppress(Exception):
                                source = Path(await pane.page.video.path())
                                target = self.out / "raw" / f"{pane.name}.webm"
                                shutil.move(str(source), target)
                                pane.video = f"raw/{pane.name}.webm"
                                shutil.rmtree(source.parent, ignore_errors=True)
                    await browser.close()
            await self.capture_post()
        finally:
            for task in tasks:
                task.cancel()
            if state_path is not None:
                with contextlib.suppress(OSError):
                    os.unlink(state_path)
            await self.end_serve()
            if trigger.exit_code is None:
                stop_group(trigger, signal.SIGTERM)
        await self.finish()

    async def until_done(self, trigger: Command, kill_task: Any, github_task: Any) -> None:
        """Wait for the run's end (ENDED in its trace), then run the `--after` commands."""
        deadline = asyncio.get_running_loop().time() + self.args.timeout
        while not self.watch.ended:
            if asyncio.get_running_loop().time() > deadline:
                self.problems.append("timeout: the run did not end")
                return
            if (self.watch.run_id is None and trigger.exit_code not in (None, 0)
                    and self.args.kind not in ("inbox", "github")):
                await asyncio.sleep(0.5)
                self.watch.poll()
                if self.watch.run_id is None:
                    self.problems.append(f"the trigger ended with exit code {trigger.exit_code} "
                                         "and no run started")
                    return
            await asyncio.sleep(0.05)
        self.mark("run_ended_seen")
        if kill_task is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(kill_task, 5)
            for _ in range(300):  # the kill's own last record, bounded
                if "kill_completed" in self.watch.times:
                    break
                await asyncio.sleep(0.05)
        if self.args.kind in ("kill", "hostile", "plain"):
            with contextlib.suppress(TimeoutError):  # `ingest` prints its result lines and ends
                await asyncio.wait_for(asyncio.shield(trigger.pump), 30)  # type: ignore[attr-defined]
        await asyncio.sleep(self.args.after_delay)
        for index, text in enumerate(self.args.after, start=1):
            try:
                display = self.fill(text)
            except ValueError as exc:
                self.problems.append(str(exc))
                continue
            cmd = Command(f"after{index}", display, shlex.split(display))
            self.commands.append(cmd)
            await run_command(cmd, self.checkout, self.feed, "main", show=True)
            await asyncio.sleep(self.args.after_gap)
        if github_task is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(github_task, self.args.pr_wait_s + self.args.check_hold + 60)

    async def end_serve(self) -> None:
        cmd = self.serve_cmd
        if cmd is None or cmd.exit_code is not None:
            return
        stop_group(cmd, signal.SIGINT)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                await asyncio.wait_for(asyncio.shield(cmd.pump), 15)  # type: ignore[attr-defined]
                return
            except TimeoutError:
                stop_group(cmd, sig)

    # --- after the take ---

    async def capture_post(self) -> None:
        """Store the run's `status`, `trace stats` and `trace verify` output, its trace, the
        kill report and the pull request record. Runs right after the take, before a `serve`
        that this script started is ended, so the files show the state the take showed."""
        w = self.watch
        out = self.out
        post: dict[str, Any] = {}
        self.post = post
        if w.run_id:
            uv = ["uv", "run", "sentinel"]
            post["status"] = await capture([*uv, "status", w.run_id], self.checkout,
                                           out / "status.txt", self.forbidden)
            post["status_all"] = await capture([*uv, "status"], self.checkout,
                                               out / "status_all.txt", self.forbidden)
            post["trace_stats"] = await capture([*uv, "trace", "stats", w.run_id], self.checkout,
                                                out / "trace_stats.txt", self.forbidden)
            post["trace_stats_json"] = await capture(
                [*uv, "trace", "stats", "--json", w.run_id], self.checkout,
                out / "trace_stats.json", self.forbidden)
            post["trace_verify"] = await capture([*uv, "trace", "verify", w.run_id], self.checkout,
                                                 out / "trace_verify.txt", self.forbidden)
            trace = w.runs_dir / f"{w.run_id}.jsonl"
            if trace.is_file():
                shutil.copyfile(trace, out / "run_trace.jsonl")
        with open(out / "system_events.jsonl", "w", encoding="utf-8") as handle:
            for event in w.system:
                handle.write(json.dumps(event, sort_keys=True) + "\n")
        new_reports = sorted(self._kill_reports() - self.reports_before)
        if new_reports:
            shutil.copyfile(self.config["data_dir"] / "reports" / new_reports[0],
                            out / "kill_report.txt")
            self.kill["kill_reports"] = new_reports
        if w.pr_ref and PR_REF_RE.fullmatch(w.pr_ref):
            record = self.config["data_dir"] / w.pr_ref
            for source, name in ((record, "pr_record.json"),
                                 (record.with_suffix(".md"), "pr_record.md")):
                if source.is_file():
                    shutil.copyfile(source, out / name)
        requested = w.times.get("kill_requested")
        if self.kill and requested and (out / "run_trace.jsonl").is_file():
            self.kill["active_tool_at_request"] = _tool_at(
                vidlib.read_jsonl(out / "run_trace.jsonl"), requested)

    async def finish(self) -> None:
        w = self.watch
        out = self.out
        times = {**self.times, **w.times}
        post = getattr(self, "post", {})
        # What the system trace got after the take's end is kept apart: ending a
        # `serve --inbox` or `serve --github` that this script started is itself a stop.
        w.times = {}
        seen_system = len(w.system)
        w.poll()
        late_system = w.system[seen_system:]
        with open(out / "system_events_after_take.jsonl", "w", encoding="utf-8") as handle:
            for event in late_system:
                handle.write(json.dumps(event, sort_keys=True) + "\n")
        for cmd in self.commands + ([self.serve_cmd] if self.serve_cmd else []):
            if cmd.started:
                times[f"cmd:{cmd.label}:start"] = cmd.started
            if cmd.ended:
                times[f"cmd:{cmd.label}:end"] = cmd.ended
        panes = []
        for pane in self.panes:
            text_file = out / "pane_text" / f"{pane.name}.txt"
            text_file.write_text("\n".join(pane.lines_seen) + "\n", encoding="utf-8")
            entry: dict[str, Any] = {
                "name": pane.name, "kind": pane.kind, "spec": pane.spec,
                "width": pane.width, "height": pane.height, "video": pane.video,
                "recording_started": pane.created, "text_lines": len(pane.lines_seen),
            }
            if pane.kind == "web":
                entry["url_at_start"] = pane.url
                entry["reload"] = pane.reload
            if pane.video:
                sync = await asyncio.to_thread(measure_start, out / pane.video)
                entry["sync"] = sync
                entry["video_t0"] = sync.get("t0")
                if sync.get("t0") is None:
                    self.problems.append(f"pane {pane.name}: no sync slate found in its video")
            else:
                self.problems.append(f"pane {pane.name}: no video file")
            panes.append(entry)
        commit = subprocess.run(["git", "-C", str(self.checkout), "rev-parse", "HEAD"],
                                capture_output=True, text=True).stdout.strip()
        take = {
            "v": 1,
            "kind": self.args.kind,
            "scenario": self.args.scenario,
            "note": self.args.note,
            "checkout": str(self.checkout),
            "checkout_commit": commit,
            "forge": self.config["forge"],
            "monitor_port": self.config["port"],
            "run_id": w.run_id,
            "work_item_id": w.work_item_id,
            "outcome": w.outcome,
            "times": dict(sorted(times.items())),
            "observed_by_recorder": w.observed,
            "state_changes": w.state_changes,
            "flags": w.flags,
            "pr_record_ref": w.pr_ref,
            "commands": [c.record() for c in self.commands],
            "serve": self.serve_cmd.record() if self.serve_cmd else None,
            "tail_log": str(self.args.tail_log) if self.args.tail_log else None,
            "kill": self.kill or None,
            "github": self.github or None,
            "panes": panes,
            "terminal": {"lines": self.feed.count(), "lines_hidden": self.feed.hidden,
                         "file": "terminal.jsonl"},
            "post": post,
            "problems": self.problems,
            "problems_not_failing_the_take": self.soft,
            "how_times_are_known": {
                "trace events": "the ts field of the run's own trace (UTC, ms)",
                "trigger, kill_click, take_start, take_end, cmd:*, pr_page_shown, "
                "check_result_shown": "this recorder's clock (UTC, ms), same host",
                "video_t0 of a pane": "decoded from the sync slate in the pane's own video",
            },
        }
        (out / "take.json").write_text(json.dumps(take, indent=2) + "\n", encoding="utf-8")
        facts = vidlib.compute_facts(out)
        (out / "facts.json").write_text(json.dumps(facts, indent=2) + "\n", encoding="utf-8")
        self.feed.close()
        self.server.close()
        print(f"take: {out}")
        print(f"run: {w.run_id}  outcome: {w.outcome}  state changes: {len(w.state_changes)}")
        for entry in panes:
            sync = entry.get("sync") or {}
            print(f"pane {entry['name']}: {entry['video']}  t0 {entry.get('video_t0')}  "
                  f"drift {sync.get('drift_ms')} ms")
        print(f"terminal lines: {self.feed.count()} (hidden: {self.feed.hidden})")
        for problem in self.problems:
            print(f"PROBLEM: {problem}")
        for problem in self.soft:
            print(f"PROBLEM (the take is kept): {problem}")
        print("take result: " + ("PROBLEMS" if self.problems else "ok"))


_CHECK_JS = """() => {
  const labels = Array.from(document.querySelectorAll('[aria-label]'))
    .map((e) => e.getAttribute('aria-label') || '');
  const text = document.body ? document.body.innerText : '';
  return [labels, text];
}"""

_CHECK_SCROLL = """() => {
  const all = Array.from(document.querySelectorAll('details.commit-build-statuses > summary'));
  const hit = all[all.length - 1];
  if (!hit) return false;
  hit.scrollIntoView({ behavior: 'smooth', block: 'center' });
  return true;
}"""

_CHECK_BOX = """() => {
  const all = Array.from(document.querySelectorAll('details.commit-build-statuses[open]'));
  const open = all[all.length - 1];
  if (!open) return null;
  let best = null, area = 0;
  for (const e of open.querySelectorAll('*')) {
    if (e.closest('summary')) continue;
    const r = e.getBoundingClientRect();
    if (r.width * r.height > area) { area = r.width * r.height; best = e; }
  }
  if (!best) return null;
  let r = best.getBoundingClientRect();
  const top = 70, bottom = window.innerHeight - 8;
  if (r.bottom > bottom || r.top < top) {
    const by = r.bottom > bottom ? Math.min(r.bottom - bottom, r.top - top) : r.top - top;
    window.scrollBy({ top: by, behavior: 'smooth' });
  }
  return { text: best.innerText || '',
           in_view: r.top >= top - 1 && r.bottom <= bottom + 1 && r.left >= 0
                    && r.right <= window.innerWidth };
}"""


async def _check_texts(pane: Pane) -> list[str]:
    """What the pull request page says about its checks, read from the page itself."""
    try:
        labels, text = await pane.page.evaluate(_CHECK_JS)
    except Exception:
        return []
    found = [label.strip() for label in labels if CHECK_OK_RE.match(label)]
    found += CHECK_TEXT_RE.findall(text)
    unique: list[str] = []
    for item in found:
        if item not in unique:
            unique.append(item)
    return unique


def _final_check(texts: list[str]) -> str | None:
    """The check result, once the page shows one: all checks OK, or a failure. A partial count
    such as "1 / 2 checks OK" may be a check still running, so it is not a result."""
    for text in texts:
        match = CHECK_OK_RE.match(text)
        if match and match.group(1) == match.group(2) and int(match.group(2)) > 0:
            return text
        if text in ("All checks have passed", "All checks have failed",
                    "Some checks were not successful"):
            return text
    return None


def _tool_at(events: list[dict[str, Any]], moment: str) -> str | None:
    active = None
    for event in events:
        if str(event.get("ts")) > moment:
            break
        kind = event.get("type")
        if kind == "tool.started":
            active = (event.get("data") or {}).get("action")
        elif kind in ("tool.finished", "tool.failed"):
            active = None
    return active


def main() -> None:
    args = parse_args()
    take = Take(args)
    asyncio.run(take.run())
    if take.problems:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
