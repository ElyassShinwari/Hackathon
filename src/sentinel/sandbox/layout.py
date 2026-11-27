# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Fixed sandbox layout values that P2-05a and P2-05b both build against (14 L188, L189 N9).

One writer: the lead (P2-02). Neither sandbox brief edits this file. These are fixed in code
and are not configurable (03 §8).
"""

from __future__ import annotations

from typing import Final

#: Non-root container user and group (`--user`; 03 §8; ESC-08).
CONTAINER_UID: Final = 10001
CONTAINER_GID: Final = 10001
CONTAINER_USER: Final = f"{CONTAINER_UID}:{CONTAINER_GID}"

#: HOME inside the container: a size-capped tmpfs, one of the two writable areas (04 §4.6).
CONTAINER_HOME: Final = "/home/sandbox"

#: Where the run's worktree is mounted, read-only (03 §8 Mounts; REG §7a M1).
WORKTREE_MOUNT: Final = "/work"

#: SENTINEL's fixed pytest configuration inside the image, passed with `-c` (04 §4.4; 03 §8).
PYTEST_CONFIG: Final = "/etc/sentinel/pytest.ini"

#: The other writable tmpfs (03 §8); pytest's `--basetemp` lives below it.
CONTAINER_TMP: Final = "/tmp"

#: Container labels (14 L139): every container carries both.
LABEL_RUN: Final = "sentinel.run"
LABEL_INSTANCE: Final = "sentinel.instance"

#: Data-directory-relative file holding the built image ID (14 L155).
IMAGE_ID_FILE: Final = "sandbox/image_id"
