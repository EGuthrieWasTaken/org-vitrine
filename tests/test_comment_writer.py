"""The write sequence (design.md decision 9; tasks 8.2 to 8.5) against the in-process fake.

These tests show the behavior against the *assumed* backend contract. The real backend, the real
laptop helper and the SSH remote are not available in this environment, so the integration
checks in the task's Verify line stay open (see implementation-notes.md).
"""

import difflib
from pathlib import Path

import pytest

from org_vitrine.auth.permissions import Role, User
from org_vitrine.backend import errors as e
from org_vitrine.comments.format import build_note
from org_vitrine.comments.service import CommentService
from org_vitrine.projection.visibility import VisibilityConfig
from org_vitrine.store.ledger import CommentLedger
from org_vitrine.store.outbox import Outbox, Status
from org_vitrine.sync.comment_writer import CommentWriter
from tests.support.fake_backend import FakeBackend
from tests.support.fixtures import TASK_FILE
from tests.support.raws import CLOSED, KNOWN
from tests.support.sync_rig import Rig
from tests.support.webrig import env

ORG = """#+TITLE: Writer fixture
#+TODO: TODO NEXT WAIT | DONE CANCELLED
* Project A :advisor:
:PROPERTIES:
:CREATED: [2026-01-05 Mon]
:END:
** TODO Task one
:PROPERTIES:
:CREATED: [2026-02-01 Sun]
:END:
** TODO Task two
:PROPERTIES:
:CREATED: [2026-02-02 Mon]
:END:
* Project B :advisor:
:PROPERTIES:
:CREATED: [2026-01-06 Tue]
:END:
* Private heading
"""
CAM = User("cam@example.org", "Cam Commenter", Role.COMMENTER)
CFG = VisibilityConfig("advisor", "noadvisor", (), CLOSED, KNOWN)


class SimulatedCrash(BaseException):  # not an Exception: no handler may swallow a kill
    pass


class Harness:
    def __init__(self, tmp_path: Path, org: str = ORG) -> None:
        from org_vitrine.settings import load_settings

        self.fake = FakeBackend({TASK_FILE: org})
        self.rig = Rig(self.fake, tmp_path)
        self.outbox = Outbox(self.rig.db)
        self.ledger = CommentLedger(self.rig.db)
        self.service = CommentService(
            settings=load_settings(env()),
            db=self.rig.db,
            snapshot=self.rig.store,
            outbox=self.outbox,
            ledger=self.ledger,
            clock=lambda: self.rig.now,
        )
        self.cw = self.new_writer()

    def new_writer(self, **kw: object) -> CommentWriter:
        return CommentWriter(
            reader=kw.get("reader", self.rig.reader),  # type: ignore[arg-type]
            writer=kw.get("writer", self.rig.writer),  # type: ignore[arg-type]
            outbox=kw.get("outbox", Outbox(self.rig.db)),  # type: ignore[arg-type]
            cfg=CFG,
            clock=lambda: self.rig.now,
        )

    async def read(self) -> None:
        await self.rig.cycle.run()

    def key(self, title: str) -> str:
        snap = self.rig.store.load()
        assert snap is not None
        return next(p.item.key for p in snap.items if p.item.title == title)

    def submit(self, title: str, text: str = "Please share the draft") -> str:
        return self.service.submit(CAM, self.key(title), text)

    @property
    def remote(self) -> str:
        return self.fake.remote[TASK_FILE]

    def status(self, comment_id: str) -> Status:
        job = Outbox(self.rig.db).get(comment_id)
        assert job is not None
        return job.status

    def code(self, comment_id: str) -> str | None:
        job = Outbox(self.rig.db).get(comment_id)
        assert job is not None
        return job.last_error_code

    async def settle(self) -> None:
        """One more pass as the worker makes it: write what is queued, read, reconcile."""
        await self.cw.drain()
        await self.read()
        self.cw.reconcile(self.rig.store.load())


@pytest.fixture
async def h(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    await harness.read()
    return harness


def note_lines(cid: str, text: str = "Please share the draft") -> list[str]:
    return build_note(cid, "Cam Commenter", "commenter", text).split("\n")


# ---- the happy path --------------------------------------------------------------------------


async def test_a_queued_comment_is_written_committed_and_pushed(h: Harness) -> None:
    before = h.remote.split("\n")
    cid = h.submit("Task one")
    assert await h.cw.drain() == 1
    assert h.status(cid) is Status.PUSHED
    after = h.remote.split("\n")
    assert [ln.strip() for ln in note_lines(cid)] == [
        ln.strip() for ln in after if ln.strip() in {x.strip() for x in note_lines(cid)}
    ]
    diff = list(difflib.unified_diff(before, after, lineterm="", n=0))[2:]
    added = [ln[1:] for ln in diff if ln.startswith("+")]
    removed = [ln for ln in diff if ln.startswith("-")]
    assert removed == []  # nothing of the owner's text was changed or removed
    # only the comment, the logbook line that introduces it, and the drawer around it
    assert sorted(ln.strip() for ln in added) == sorted(
        [
            ":LOGBOOK:",
            "- Note taken on [2026-03-15 Sun 10:00] \\\\",
            *[ln.strip() for ln in note_lines(cid)],
            ":END:",
        ]
    )
    (commit,) = h.fake.commits
    assert commit["paths"] == [TASK_FILE] and commit["message"] == f"Add advisor comment {cid}"
    assert h.fake.unpushed == []


async def test_the_commit_message_never_holds_comment_text_or_titles(h: Harness) -> None:
    h.submit("Task one", "A very specific sentence")
    await h.cw.drain()
    message = h.fake.commits[0]["message"]
    assert "specific" not in message and "Task one" not in message


async def test_the_next_read_confirms_it_and_shows_it_in_the_thread(h: Harness) -> None:
    cid = h.submit("Task one")
    await h.settle()
    assert h.status(cid) is Status.CONFIRMED
    snap = h.rig.store.load()
    assert snap is not None
    item = next(p.item for p in snap.items if p.item.title == "Task one")
    assert [c.comment_id for c in item.comments] == [cid]


async def test_comments_are_written_in_the_order_they_were_accepted(h: Harness) -> None:
    first, second = h.submit("Task one", "first"), h.submit("Task two", "second")
    assert await h.cw.drain() == 2
    assert [c["message"] for c in h.fake.commits] == [
        f"Add advisor comment {first}",
        f"Add advisor comment {second}",
    ]


async def test_an_empty_queue_makes_no_backend_calls(h: Harness) -> None:
    before = len(h.fake.calls)
    assert await h.cw.drain() == 0
    assert len(h.fake.calls) == before


async def test_no_write_tool_other_than_add_note_changes_task_data(h: Harness) -> None:
    h.submit("Task one")
    await h.cw.drain()
    names = {n for n, _a, _k in h.fake.calls}
    assert names <= {
        "org_list_items", "org_get_item", "org_add_note", "git_pull", "git_commit",
        "git_push", "git_status", "get_folder_info",
    }  # fmt: skip


async def test_a_second_drain_does_not_write_it_again(h: Harness) -> None:
    cid = h.submit("Task one")
    await h.cw.drain()
    await h.cw.drain()
    assert h.remote.count(cid) == 1


# ---- retries ---------------------------------------------------------------------------------


async def test_a_stale_revision_is_re_read_and_retried(h: Harness) -> None:
    cid = h.submit("Task one")
    h.fake.fail_next("org_add_note", "stale", times=3)
    await h.cw.drain()
    assert h.status(cid) is Status.PUSHED and h.remote.count(cid) == 1


async def test_a_persistently_stale_item_stays_queued_and_nothing_is_overwritten(
    h: Harness,
) -> None:
    cid = h.submit("Task one")
    h.fake.fail_next("org_add_note", "stale", times=4)
    await h.cw.drain()
    assert h.status(cid) is Status.QUEUED and h.code(cid) == "stale"
    assert h.remote.count(cid) == 0
    await h.cw.drain()  # the next cycle tries again
    assert h.status(cid) is Status.PUSHED and h.remote.count(cid) == 1


async def test_a_push_refused_because_the_remote_moved_pulls_and_pushes_again(h: Harness) -> None:
    cid = h.submit("Task one")
    h.fake.fail_next("git_push", "non_fast_forward", times=2)
    await h.cw.drain()
    assert h.status(cid) is Status.PUSHED and h.fake.unpushed == []
    assert len(h.fake.tool_calls("git_pull")) >= 3


async def test_a_push_that_keeps_failing_leaves_the_commit_and_retries_later(h: Harness) -> None:
    cid = h.submit("Task one")
    h.fake.fail_next("git_push", "stale_remote", times=4)
    await h.cw.drain()
    assert h.status(cid) is Status.QUEUED and h.code(cid) == "push_retry"
    assert len(h.fake.unpushed) == 1
    await h.cw.drain()
    assert h.status(cid) is Status.PUSHED and h.remote.count(cid) == 1


async def test_a_laptop_edit_between_pull_and_push_is_rebased_over(h: Harness) -> None:
    cid = h.submit("Task one")
    h.fake.fail_next("git_push", "network", times=1)
    with pytest.raises(e.TransientError):
        await h.cw.drain()
    assert h.status(cid) is Status.QUEUED
    h.fake.laptop_edit(
        TASK_FILE, h.fake.remote[TASK_FILE].replace("Private heading", "Private two")
    )
    await h.cw.drain()
    assert h.status(cid) is Status.PUSHED and h.remote.count(cid) == 1
    assert "Private two" in h.remote  # the owner's edit survived


# ---- failures that stop the whole cycle -------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "code", "error"),
    [
        ("git_pull", "conflict", e.ConflictError),
        ("git_pull", "outside_scope", e.OutsideScopeError),
        ("git_pull", "network", e.TransientError),
        ("git_push", "outside_scope_commits", e.OutsideScopeCommitsError),
        ("git_commit", "locked", e.GitBusyError),
        ("org_add_note", "auth_failed", e.AuthFailedError),
    ],
)
async def test_a_global_failure_keeps_the_comment_queued_and_is_reported(
    h: Harness, tool: str, code: str, error: type[Exception]
) -> None:
    cid = h.submit("Task one")
    h.fake.fail_next(tool, code)
    with pytest.raises(error):
        await h.cw.drain()
    assert h.status(cid) is Status.QUEUED and h.code(cid) == code
    await h.cw.drain()  # the problem passed
    assert h.status(cid) is Status.PUSHED and h.remote.count(cid) == 1


async def test_an_unexpected_change_in_the_clone_stops_everything_before_a_commit(
    h: Harness,
) -> None:
    cid = h.submit("Task one")
    h.fake.edit_local_in_place(TASK_FILE, h.fake.local[TASK_FILE] + "* Stray heading :advisor:\n")
    with pytest.raises(e.DirtyWorktreeError):
        await h.cw.drain()
    assert h.status(cid) is Status.QUEUED
    assert h.fake.commits == []  # never committed something it did not write


async def test_a_conflict_ends_when_the_owner_resets_the_clone(h: Harness) -> None:
    cid = h.submit("Task one")
    h.fake.fail_next("git_push", "network", times=1)
    with pytest.raises(e.TransientError):
        await h.cw.drain()  # an unpushed commit now exists locally
    edited = h.fake.remote[TASK_FILE].replace(
        "** TODO Task one", "** TODO Task one renamed by the owner"
    )
    h.fake.laptop_edit(TASK_FILE, edited)
    with pytest.raises(e.ConflictError):
        await h.cw.drain()  # rebase cannot replay the note on an item that no longer exists
    assert h.status(cid) is Status.QUEUED
    h.fake.reset_clone()
    await h.cw.drain()
    # the item was renamed, so the comment is held, not written to a guess
    assert h.status(cid) is Status.NEEDS_ATTENTION
    assert h.remote.count(cid) == 0


# ---- the id check and restart recovery --------------------------------------------------------


@pytest.mark.parametrize("crash_before", ["pull", "add_note", "commit", "push", "mark_pushed"])
@pytest.mark.parametrize("laptop_moves", [False, True])
async def test_a_kill_at_any_step_still_writes_the_comment_exactly_once(
    tmp_path: Path, crash_before: str, laptop_moves: bool
) -> None:
    h = Harness(tmp_path)
    await h.read()
    cid = h.submit("Task one")

    class CrashingWriter:
        def __init__(self, inner: object) -> None:
            self._inner = inner

        def __getattr__(self, name: str) -> object:
            real = getattr(self._inner, name)
            point = {
                "git_pull": "pull",
                "add_note": "add_note",
                "git_commit": "commit",
                "git_push": "push",
            }.get(name)
            if point != crash_before:
                return real

            async def crash(*a: object, **k: object) -> object:
                raise SimulatedCrash

            return crash

    class CrashingOutbox(Outbox):
        def transition(self, comment_id: str, to: Status, **kw: object) -> None:
            if crash_before == "mark_pushed" and to is Status.PUSHED:
                raise SimulatedCrash
            super().transition(comment_id, to, **kw)  # type: ignore[arg-type]

    dying = h.new_writer(writer=CrashingWriter(h.rig.writer), outbox=CrashingOutbox(h.rig.db))
    with pytest.raises(SimulatedCrash):
        await dying.drain()

    if laptop_moves:  # the owner pushed something while the service was down
        h.fake.laptop_edit(TASK_FILE, h.fake.remote[TASK_FILE].replace("Project B", "Project Bee"))

    restarted = h.new_writer(outbox=Outbox(h.rig.db))  # a new process, the same database
    await restarted.drain()
    await h.read()
    restarted.reconcile(h.rig.store.load())
    assert h.fake.remote[TASK_FILE].count(cid) == 1
    assert h.status(cid) is Status.CONFIRMED
    assert h.fake.unpushed == [] and not h.fake.dirty


async def test_a_note_already_in_the_file_is_never_written_twice(h: Harness) -> None:
    cid = h.submit("Task one")
    await h.cw.drain()
    job = Outbox(h.rig.db).get(cid)
    assert job is not None
    # the database lost its memory of the write (restored from an older backup)
    h.rig.db.execute("UPDATE outbox SET status = 'queued' WHERE comment_id = ?", (cid,))
    await h.cw.drain()
    assert h.remote.count(cid) == 1 and h.status(cid) is Status.PUSHED


async def test_a_pushed_comment_dropped_by_a_hand_merge_is_written_again(h: Harness) -> None:
    cid = h.submit("Task one")
    await h.settle()
    assert h.status(cid) is Status.CONFIRMED
    # a second comment, pushed but not yet seen by a read
    lost = h.submit("Task two", "this one will vanish")
    await h.cw.drain()
    assert h.status(lost) is Status.PUSHED
    h.rig.now += 5
    dropped = "\n".join(
        ln for ln in h.remote.split("\n") if lost not in ln and "this one will vanish" not in ln
    )
    h.fake.laptop_edit(TASK_FILE, dropped)
    h.fake.host_pull()
    await h.read()
    h.cw.reconcile(h.rig.store.load())
    assert h.status(lost) is Status.QUEUED and h.code(lost) == "missing_after_pull"
    assert h.status(cid) is Status.CONFIRMED
    await h.settle()
    assert h.status(lost) is Status.CONFIRMED and h.remote.count(lost) == 1


async def test_reconcile_does_nothing_while_the_first_read_is_incomplete(tmp_path: Path) -> None:
    h = Harness(tmp_path)
    h.rig.cycle._reads = 1  # type: ignore[attr-defined]
    await h.read()
    snap = h.rig.store.load()
    assert snap is not None and not snap.meta.complete
    cid_job = Outbox(h.rig.db)
    h.rig.db.execute(
        "INSERT INTO outbox (comment_id, status, item_key, author_email, payload, created_at, "
        "updated_at) VALUES ('c-0000000a', 'pushed', 'k', 'a@example.org', '{}', 1, 1)"
    )
    h.cw.reconcile(snap)
    job = cid_job.get("c-0000000a")
    assert job is not None and job.status is Status.PUSHED


# ---- who the comment is written to ------------------------------------------------------------


async def test_a_refiled_item_is_found_again_by_title_and_created(h: Harness) -> None:
    cid = h.submit("Task one")
    moved = h.remote.replace(
        "** TODO Task one\n:PROPERTIES:\n:CREATED: [2026-02-01 Sun]\n:END:\n", ""
    ).replace(
        "* Project B :advisor:\n:PROPERTIES:\n:CREATED: [2026-01-06 Tue]\n:END:\n",
        "* Project B :advisor:\n:PROPERTIES:\n:CREATED: [2026-01-06 Tue]\n:END:\n"
        "** TODO Task one\n:PROPERTIES:\n:CREATED: [2026-02-01 Sun]\n:END:\n",
    )
    h.fake.laptop_edit(TASK_FILE, moved)
    await h.cw.drain()
    assert h.status(cid) is Status.PUSHED
    section = h.remote.split("** TODO Task one")[1]
    assert cid in section.split("\n* ")[0]  # under Project B's Task one, once
    assert h.remote.count(cid) == 1


async def test_a_renamed_item_holds_the_comment_and_writes_nothing(h: Harness) -> None:
    cid = h.submit("Task one")
    h.fake.laptop_edit(TASK_FILE, h.remote.replace("Task one", "Task uno"))
    snapshot = h.remote
    await h.cw.drain()
    assert h.status(cid) is Status.NEEDS_ATTENTION and h.code(cid) == "target_unsure"
    assert h.remote == snapshot and h.fake.commits == []


async def test_two_matching_items_hold_the_comment(h: Harness) -> None:
    cid = h.submit("Task one")
    twin = "** TODO Task one\n:PROPERTIES:\n:CREATED: [2026-02-01 Sun]\n:END:\n"
    project_b = "* Project B :advisor:\n:PROPERTIES:\n:CREATED: [2026-01-06 Tue]\n:END:\n"
    edited = h.remote.replace("** TODO Task one\n", "** TODO Task one moved\n", 1)
    edited = edited.replace(project_b, project_b + twin, 1)
    edited = edited.replace(
        "* Private heading", "* Project C :advisor:\n" + twin + "* Private heading"
    )
    h.fake.laptop_edit(TASK_FILE, edited)
    await h.cw.drain()
    assert h.status(cid) is Status.NEEDS_ATTENTION and h.remote.count(cid) == 0


async def test_an_item_that_still_has_the_recorded_id_is_used_even_with_twins_elsewhere(
    h: Harness,
) -> None:
    cid = h.submit("Task one")
    twin = "** TODO Task one\n:PROPERTIES:\n:CREATED: [2026-02-01 Sun]\n:END:\n"
    project_b = "* Project B :advisor:\n:PROPERTIES:\n:CREATED: [2026-01-06 Tue]\n:END:\n"
    h.fake.laptop_edit(TASK_FILE, h.remote.replace(project_b, project_b + twin, 1))
    await h.cw.drain()
    assert h.status(cid) is Status.PUSHED and h.remote.count(cid) == 1


async def test_an_item_no_longer_shared_holds_the_comment(h: Harness) -> None:
    cid = h.submit("Task one")
    h.fake.laptop_edit(
        TASK_FILE, h.remote.replace("** TODO Task one", "** TODO Task one :noadvisor:")
    )
    await h.cw.drain()
    assert h.status(cid) is Status.NEEDS_ATTENTION and h.code(cid) == "target_unsure"
    assert h.remote.count(cid) == 0


async def test_the_owner_can_reattach_a_held_comment_to_another_item(h: Harness) -> None:
    cid = h.submit("Task one")
    h.fake.laptop_edit(TASK_FILE, h.remote.replace("Task one", "Task uno"))
    await h.cw.drain()
    assert h.status(cid) is Status.NEEDS_ATTENTION
    await h.read()
    key = h.key("Task uno")
    found = h.rig.store.find(key)
    assert found is not None
    _file, projected = found
    h.service.reattach(cid, key)
    await h.cw.drain()
    assert h.status(cid) is Status.PUSHED
    assert projected.item.title == "Task uno" and h.remote.count(cid) == 1


async def test_an_unsafe_note_is_rejected_by_the_backend_and_never_retried(h: Harness) -> None:
    cid = h.submit("Task one")
    h.fake.fail_next("org_add_note", "unsafe_structure")
    await h.cw.drain()
    assert h.status(cid) is Status.REJECTED and h.code(cid) == "unsafe_structure"
    await h.cw.drain()
    assert h.remote.count(cid) == 0
