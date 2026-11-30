# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Whether the event page's port is free (decision L292).

This is the one place outside the GitHub client that touches `socket`, and it sends nothing: it
binds a TCP socket to 127.0.0.1 on the port in question, never listens, never connects, and
closes it at once. `serve` asks it before it starts the page, so that a taken port moves the
page to the next free one where it ended with "address already in use" before. It lives in its
own module so that the rule "no module imports a sending library outside the two clients"
(POL-13) has one narrow, named exception and `cli.py` has none.
"""

from __future__ import annotations

import socket

#: The only address this module ever binds.
LOOPBACK = "127.0.0.1"


def port_free(port: int) -> bool:
    """Whether nothing listens on 127.0.0.1:`port` (the page binds the same way, with
    SO_REUSEADDR). Binds and closes; no listen, no connect, no data."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((LOOPBACK, port))
        except OSError:
            return False
    return True
