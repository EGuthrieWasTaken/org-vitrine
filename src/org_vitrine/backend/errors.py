"""Typed errors for backend calls.

Backend text never reaches ``str(exc)``: error messages can carry item titles, paths or the
item's current state (the ``stale`` reply), and exception text ends up in logs. The raw detail
is kept on a private attribute for the few callers that need it, and is never forwarded to users.
"""

from __future__ import annotations

from typing import Any


class BackendError(Exception):
    """Any failure talking to the backend."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        self.code = code
        self._detail = detail
        super().__init__(f"backend error: {code}")

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.code!r})"


# --- Transport and protocol failures ---------------------------------------------------------


class TransportError(BackendError):
    """The call did not complete as a tool call."""


class TransientError(TransportError):
    """Worth retrying with backoff: network, timeout, server error, lock contention."""


class BackendTimeoutError(TransientError):
    """The call timed out."""


class RateLimitedError(TransportError):
    """HTTP 429 from the backend's shared rate limit."""

    def __init__(self, retry_after: float | None = None) -> None:
        super().__init__("rate_limited")
        self.retry_after = retry_after


class AuthFailedError(TransportError):
    """The bearer token or the deploy key was refused. Do not retry."""


class HostRejectedError(TransportError):
    """HTTP 421: the Host header does not match the backend's public hostname. Configuration."""


class ProtocolError(TransportError):
    """The reply was not a well-formed JSON-RPC tool result."""


#: The code left in the sync state when the startup check fails. The pages withhold data on it.
CONTRACT_MISMATCH = "contract_mismatch"


class ContractMismatchError(BackendError):
    """The backend does not look like the settings say it should (startup contract check).

    A configuration problem: reading from a backend whose tags, keywords or timezone differ from
    what the service assumes could show the wrong items.
    """


# --- Tool errors (the call worked, the tool refused) ------------------------------------------


class ToolError(BackendError):
    """A tool returned an error result with a code."""


class StaleError(ToolError):
    """The item changed since it was read. ``state`` is the backend's view; never forward it."""

    def __init__(self, code: str = "stale", detail: str | None = None, state: Any = None) -> None:
        super().__init__(code, detail)
        self.state = state


class NotFoundError(ToolError):
    """The item does not exist (renamed or refiled)."""


class UnsafeStructureError(ToolError):
    """The backend refused text that would break the org structure."""


class GitError(ToolError):
    """A git tool refused."""


class DivergedError(GitError):
    """An unpushed commit exists that the remote lacks (pull with ff-only)."""


class ConflictError(GitError):
    """A pull would conflict. The tree is untouched."""


class OutsideScopeError(GitError):
    """A pull would change files outside the backend's folder."""


class NonFastForwardError(GitError):
    """A push was refused because the remote has commits the clone lacks."""


class StaleRemoteError(GitError):
    """A push was refused because the remote moved."""


class OutsideScopeCommitsError(GitError):
    """A commit to be pushed touches files outside the backend's folder."""


class DirtyWorktreeError(GitError):
    """Uncommitted changes would be overwritten."""


class GitBusyError(GitError, TransientError):
    """Another git process holds the lock: locked, git_busy, uploads_in_flight."""


class NothingToCommitError(GitError):
    """Nothing to commit."""


class TooManyChangesError(GitError):
    """More files changed than the commit limit allows."""


# Codes the backend uses, mapped to the exception that represents them.
_BY_CODE: dict[str, type[BackendError]] = {
    "stale": StaleError,
    "not_found": NotFoundError,
    "unsafe_structure": UnsafeStructureError,
    "diverged": DivergedError,
    "conflict": ConflictError,
    "outside_scope": OutsideScopeError,
    "non_fast_forward": NonFastForwardError,
    "stale_remote": StaleRemoteError,
    "outside_scope_commits": OutsideScopeCommitsError,
    "dirty_worktree": DirtyWorktreeError,
    "locked": GitBusyError,
    "git_busy": GitBusyError,
    "uploads_in_flight": GitBusyError,
    "nothing_to_commit": NothingToCommitError,
    "too_many_changes": TooManyChangesError,
    "auth_failed": AuthFailedError,
    CONTRACT_MISMATCH: ContractMismatchError,
    "network": TransientError,
    "timeout": TransientError,
}


def from_code(code: str, detail: str | None = None, state: Any = None) -> BackendError:
    """Build the exception for a backend error code. Unknown codes become a plain ToolError."""
    cls = _BY_CODE.get(code, ToolError)
    if cls is StaleError:
        return StaleError(code, detail, state)
    if cls is RateLimitedError:  # pragma: no cover - 429 is an HTTP status, not a tool code
        return RateLimitedError()
    return cls(code, detail)
