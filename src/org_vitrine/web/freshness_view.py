"""What every data page says about how current it is (progress-view spec)."""

from __future__ import annotations

from dataclasses import dataclass

from org_vitrine.auth.permissions import Role, User
from org_vitrine.sync.freshness import Freshness, freshness
from org_vitrine.sync.state import FAILURE_STATES
from org_vitrine.web.context import AppContext


@dataclass(frozen=True)
class FreshnessNotice:
    fresh: Freshness
    #: The reason for the warning. Only the owner is given one.
    reason: str | None


def notice_for(ctx: AppContext, user: User) -> FreshnessNotice:
    now = ctx.clock()
    meta = ctx.snapshot.meta()
    status = ctx.sync_status.get(now=now)
    fresh = freshness(
        now=now, meta=meta, state=status.state, stale_after=ctx.settings.stale_after_seconds
    )
    reason = None
    if user.role is Role.OWNER and fresh.may_be_out_of_date:
        if status.state in FAILURE_STATES:
            code = f", code {status.last_error_code}" if status.last_error_code else ""
            reason = f"The last sync ended in the state “{status.state.value}”{code}."
        else:
            reason = "The last successful sync is older than the configured limit."
    return FreshnessNotice(fresh, reason)
