# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""P3-INTr H1 (04 §7 OS-signal channel; KS-I1): in `serve --inbox`, SENTINEL's kill path owns
SIGINT and SIGTERM while the event page runs. With a real uvicorn server and one event stream
held open, a SIGINT engages the kill at once (gate closed, the run's token cancelled) within
the latency bound, the gate then refuses the next action (so no push or PR follows), and the
page is asked to exit without waiting for the stream. No network beyond 127.0.0.1."""

from __future__ import annotations

import asyncio
import os
import signal
import socket
import threading
import time

import httpx
import uvicorn
from test_killswitch import Harness, gate_step2

from sentinel import cli
from sentinel.domain.policy import Decision

#: 04 §7: the gate closes within 100 ms of the request; the existing tests add 100 ms for load.
GATE_BOUND_S = 0.1 + 0.1


async def _endless_stream(scope, receive, send) -> None:  # noqa: ANN001
    if scope["type"] != "http":
        return
    await send({"type": "http.response.start", "status": 200,
                "headers": [(b"content-type", b"text/event-stream")]})
    while True:  # never ends by itself, like a dashboard watching a live run
        await send({"type": "http.response.body", "body": b"data: tick\n\n", "more_body": True})
        await asyncio.sleep(0.05)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_sigint_with_an_open_stream_engages_the_kill_at_once(tmp_path) -> None:
    h = Harness(tmp_path)
    h.register()
    h.switch.start()
    before = signal.getsignal(signal.SIGINT)
    h.switch.install_signal_handlers()  # what `arm()` does, in the main thread
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(_endless_stream, host="127.0.0.1", port=port,
                                           log_level="warning", lifespan="off"))
    marks: dict[str, float] = {}

    def client_then_signal() -> None:
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.01)
        with httpx.Client(timeout=10, trust_env=False) as client, client.stream(
                "GET", f"http://127.0.0.1:{port}/events") as stream:
            chunks = stream.iter_bytes()
            next(chunks)  # the stream is open and held
            marks["signal"] = time.monotonic()
            os.kill(os.getpid(), signal.SIGINT)
            while not h.token.is_cancelled() and time.monotonic() - marks["signal"] < 5:
                time.sleep(0.002)
            marks["cancelled"] = time.monotonic()
            marks["stream_open"] = float(not stream.is_closed)

    helper = threading.Thread(target=client_then_signal, daemon=True)
    helper.start()
    try:
        code = cli.run_under_kill_switch(server, h.switch)
    finally:
        h.switch.restore_signal_handlers()
        h.switch.shutdown()
    helper.join(10)
    assert signal.getsignal(signal.SIGINT) == before
    assert code == 128 + signal.SIGINT  # kill path, then exit (04 §7)
    assert marks["stream_open"] == 1.0  # the stream was still held when the kill engaged
    assert marks["cancelled"] - marks["signal"] <= GATE_BOUND_S, marks
    assert h.switch.flag.is_engaged() and h.token.is_cancelled()
    decision = gate_step2(h.switch.flag, h.token, h.run_id)  # the next action: refused
    assert decision is not None and decision.decision is Decision.DENY
    assert decision.deciding_rule_ids == {"POL-18"}
    assert server.should_exit and server.force_exit
    outcome = h.switch.outcome
    assert outcome is not None and outcome.request.channel.value == "sigint"


def test_a_kill_from_another_channel_leaves_the_page_up_until_it_is_stopped(tmp_path) -> None:
    """A STOP-file kill runs the kill path once (KS-I5) but keeps the page: the dispatcher admits
    nothing. A later SIGINT then only stops the page (no second kill path)."""
    h = Harness(tmp_path)
    h.switch.start()
    before = signal.getsignal(signal.SIGINT)
    before_term = signal.getsignal(signal.SIGTERM)
    h.switch.install_signal_handlers()

    class _Server:
        should_exit = force_exit = False

        def run(self) -> None:
            while not self.should_exit:
                time.sleep(0.02)

    server = _Server()

    def stop_file_then_signal() -> None:
        h.stop_file.write_text("")
        h.switch.wait_done(10)
        time.sleep(0.3)
        assert not server.should_exit  # the page is still up after the STOP-file kill
        os.kill(os.getpid(), signal.SIGINT)

    helper = threading.Thread(target=stop_file_then_signal, daemon=True)
    helper.start()
    try:
        code = cli.run_under_kill_switch(server, h.switch)
    finally:
        signal.signal(signal.SIGINT, before)
        signal.signal(signal.SIGTERM, before_term)
        h.switch.shutdown()
    helper.join(10)
    assert code is None and server.should_exit
    outcome = h.switch.outcome
    assert outcome is not None and outcome.request.channel.value == "stop_file"
