"""Who sees which comments (advisor-comments spec, "Who sees which comments is set by
configuration"), and the permanent ledger that attributes a comment to its author."""

from pathlib import Path

import pytest

from org_vitrine.auth.permissions import Role, User
from org_vitrine.comments.audience import visible_comments
from org_vitrine.projection.model import PublicComment
from org_vitrine.store.db import Database
from org_vitrine.store.ledger import CommentLedger

OWNER = User("owner@example.org", "Owner", Role.OWNER)
PAT = User("pat@example.org", "Pat Example", Role.COMMENTER)
SAM = User("sam@example.org", "Sam Example", Role.COMMENTER)
VIEWER = User("vera@example.org", "Vera", Role.VIEWER)


def comment(cid: str, author: str) -> PublicComment:
    return PublicComment(cid, author, "commenter", None, ("text",))


COMMENTS = (comment("c-00000001", "Pat Example"), comment("c-00000002", "Sam Example"))
AUTHORS = {"c-00000001": PAT.email, "c-00000002": SAM.email}


def ids(found: tuple[PublicComment, ...]) -> list[str]:
    return [c.comment_id for c in found]


def see(user: User, *, viewer_sees: bool = True, scope: str = "shared") -> list[str]:
    return ids(
        visible_comments(
            user, COMMENTS, viewer_sees_comments=viewer_sees, scope=scope, authors=AUTHORS
        )
    )


def test_a_shared_thread_shows_everyone_every_comment() -> None:
    for user in (PAT, SAM, VIEWER, OWNER):
        assert see(user) == ["c-00000001", "c-00000002"]


def test_with_own_scope_each_commenter_sees_only_their_own() -> None:
    assert see(PAT, scope="own") == ["c-00000001"]
    assert see(SAM, scope="own") == ["c-00000002"]


def test_the_owner_always_sees_every_comment() -> None:
    assert see(OWNER, scope="own", viewer_sees=False) == ["c-00000001", "c-00000002"]


def test_viewers_who_may_not_read_comments_see_none() -> None:
    assert see(VIEWER, viewer_sees=False) == []
    assert see(PAT, viewer_sees=False) == ["c-00000001", "c-00000002"]  # the setting is for viewers


def test_a_viewer_has_no_comments_of_their_own_in_own_scope() -> None:
    assert see(VIEWER, scope="own") == []


def test_a_comment_missing_from_the_ledger_is_hidden_in_own_scope() -> None:
    found = visible_comments(
        PAT,
        COMMENTS,
        viewer_sees_comments=True,
        scope="own",
        authors={"c-00000002": SAM.email},
    )
    assert found == ()  # written elsewhere (for example in Emacs by someone else): not theirs


def test_attribution_is_by_email_so_a_rename_changes_nothing() -> None:
    renamed = User(PAT.email, "Patricia Renamed", Role.COMMENTER)
    assert see(renamed, scope="own") == ["c-00000001"]


def test_an_unknown_scope_is_treated_as_the_stricter_one() -> None:
    assert see(PAT, scope="whatever") == ["c-00000001"]


# ---- the ledger --------------------------------------------------------------------------------


@pytest.fixture
def ledger(tmp_path: Path) -> CommentLedger:
    return CommentLedger(Database(tmp_path / "v.db"))


def test_the_ledger_records_and_returns_authors(ledger: CommentLedger) -> None:
    ledger.record("c-00000001", PAT.email, "item1", now=100)
    ledger.record("c-00000002", SAM.email, "item1", now=101)
    assert ledger.authors(["c-00000001", "c-00000002", "c-0000000f"]) == AUTHORS


def test_the_ledger_never_changes_an_author_once_recorded(ledger: CommentLedger) -> None:
    ledger.record("c-00000001", PAT.email, "item1", now=100)
    ledger.record("c-00000001", SAM.email, "item2", now=200)
    assert ledger.authors(["c-00000001"]) == {"c-00000001": PAT.email}


def test_the_ledger_has_no_way_to_delete(ledger: CommentLedger) -> None:
    assert not [m for m in dir(ledger) if m.startswith(("delete", "remove", "forget"))]


def test_an_empty_lookup_is_empty(ledger: CommentLedger) -> None:
    assert ledger.authors([]) == {}
