"""Which comments a person is shown (advisor-comments spec, "Who sees which comments").

The owner sees every comment. A viewer sees comments only when the deployment lets viewers read
them. With the ``own`` scope a non-owner sees only comments the ledger attributes to their email;
a comment the ledger does not know (written in Emacs, or by an agent) is not theirs and is hidden.
Anything other than ``shared`` is treated as ``own``, the stricter reading.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from org_vitrine.auth.permissions import Role, User
from org_vitrine.projection.model import PublicComment


def visible_comments(
    user: User,
    comments: Sequence[PublicComment],
    *,
    viewer_sees_comments: bool,
    scope: str,
    authors: Mapping[str, str],
) -> tuple[PublicComment, ...]:
    if user.role is Role.OWNER:
        return tuple(comments)
    if user.role is Role.VIEWER and not viewer_sees_comments:
        return ()
    if scope == "shared":
        return tuple(comments)
    return tuple(c for c in comments if authors.get(c.comment_id) == user.email)
