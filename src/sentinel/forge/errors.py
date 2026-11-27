# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Elyass Shinwari and Ruthler Louis
"""Errors of the forge. Messages never carry the runner's stderr, a path argument or a token."""

from __future__ import annotations


class ForgeError(Exception):
    """Base class. A forge error means no effect happened, or (ForgeLedgerFailed after the
    effect) that the ledger holds an INTENT for the reconciler to report."""


class ForgeRefused(ForgeError):
    """The request is refused before any effect (tree mismatch, bad evidence, bad target)."""


class ForgeKilled(ForgeError):
    """The kill flag or the cancellation token was set; no effect (03 §3.2 Races; T-23)."""


class ForgeLedgerFailed(ForgeError):
    """A ledger event was not persisted. Before the effect: the action does not run (fail
    closed). After the effect: the INTENT stays for the reconciler (D12)."""


class ForgeFailed(ForgeError):
    """The external action failed (the runner refused or failed). The ledger holds a FAILED
    entry."""


class ForgeUnsupported(ForgeError):
    """The operation has no hardened implementation yet (see the P2-09 report)."""


class ForgeInDoubt(ForgeError):
    """The effect may or may not have happened and could not be checked. The ledger keeps the
    INTENT, which the reconciler reports as IN_DOUBT (D12). Never retry as if nothing happened."""
