# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The S16 double-delivery command (15 L-H24; 10 S16): deliver the same bytes to the inbox twice
as two different files, so the second is a duplicate item and never a second run.

`python -m sentinel.orchestrator.manager.s16 <inbox> <source-eml>` copies `<source-eml>` into
`<inbox>` twice under generated names. Run it while the first run is active and again after it
finished to see both timings. It talks to nothing but the inbox folder.
"""

from __future__ import annotations

import secrets
import shutil
import sys
from pathlib import Path


def deliver_twice(inbox: Path, source: Path) -> tuple[Path, Path]:
    inbox = Path(inbox)
    inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
    out = []
    for _ in range(2):
        target = inbox / f"s16-{secrets.token_hex(6)}.eml"
        shutil.copyfile(source, target)  # a new file, identical bytes
        out.append(target)
    return out[0], out[1]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m sentinel.orchestrator.manager.s16 <inbox> <source-eml>")
        return 2
    first, second = deliver_twice(Path(argv[0]), Path(argv[1]))
    print(f"delivered {first.name} and {second.name} (identical bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
