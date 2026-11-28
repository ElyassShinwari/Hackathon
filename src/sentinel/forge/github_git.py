# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""The https push with a token (P3-04a; 03 §9; REG T-05, T-10; 15 L-H19).

All git work, including the descriptor and the environment, is `HostGit.push_with_askpass` in
`sentinel.hostgit` (14 L196: one hardened runner). This module only binds that operation to the
one token and to our own `askpass.sh`, which holds no secret. Use a `HostGit` instance dedicated
to the GitHub push, so no other git call shares its short window with the descriptor.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import SecretStr

from sentinel.hostgit import HostGit, HostGitError

ASKPASS_HELPER = Path(__file__).with_name("askpass.sh")


class TokenPusher:
    """What the GitHub forge calls to push: binds a `HostGit` to the one token."""

    def __init__(self, git: HostGit, token: SecretStr | None) -> None:
        self._git = git
        self._token = token

    def push_https(self, git_dir: Path, remote_url: str, oid: str, dst_ref: str) -> None:
        if self._token is None:
            raise HostGitError("no token for the push")
        self._git.push_with_askpass(
            git_dir,
            remote_url,
            oid,
            dst_ref,
            secret=self._token.get_secret_value(),
            helper=ASKPASS_HELPER,
        )
