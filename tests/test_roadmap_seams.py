"""The seams that later changes plug into (task 10.3; design.md decision 14; docs/roadmap.md).

* A second kind of job can be queued and processed without touching the comment path.
* The item model reserves an attachments namespace that renders nothing.
* Roles are a table, and every action goes through one ``can`` function, so a permission list can
  replace the three fixed roles.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from org_vitrine.auth import permissions
from org_vitrine.auth.permissions import Action, Role, User, can
from org_vitrine.store.outbox import JobType, Outbox, Status
from org_vitrine.sync.step import SyncStep
from tests.support.comment_rig import Harness

OTHER = "second-kind"


class OtherRunner:
    """A runner for a job type that does not exist in the product yet. It claims only its own."""

    job_type = OTHER

    def __init__(self, outbox: Outbox, clock: Callable[[], float]) -> None:
        self.outbox = outbox
        self.clock = clock
        self.seen: list[str] = []

    async def drain(self) -> int:
        done = 0
        for job in self.outbox.with_status(Status.QUEUED, job_type=OTHER):
            claimed = self.outbox.claim(job.comment_id, now=self.clock())
            assert claimed is not None and claimed.job_type == OTHER
            self.seen.append(job.comment_id)
            self.outbox.transition(job.comment_id, Status.PUSHED, now=self.clock())
            self.outbox.transition(job.comment_id, Status.CONFIRMED, now=self.clock())
            done += 1
        return done


@pytest.fixture
async def h(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    await harness.read()
    return harness


def other_job(h: Harness, name: str = "other-1", item_key: str = "") -> str:
    h.outbox.enqueue(
        comment_id=name,
        item_key=item_key or h.key("Task one"),
        author_email="advisor@example.org",
        payload={"anything": "the second kind needs"},
        now=h.rig.now,
        job_type=OTHER,
    )
    return name


def step_with(h: Harness, *runners: OtherRunner) -> SyncStep:
    return SyncStep(
        comments=h.cw,
        runners=runners,
        cycle=h.rig.cycle,
        outbox=h.outbox,
        snapshot=h.rig.store,
        clock=lambda: h.rig.now,
    )


# ---- the typed worker queue ----


async def test_a_second_job_type_is_queued_and_processed_beside_a_comment(h: Harness) -> None:
    comment = h.submit("Task one")
    job = other_job(h)
    runner = OtherRunner(h.outbox, lambda: h.rig.now)
    await step_with(h, runner)()
    assert runner.seen == [job]
    assert h.outbox.get(job) is not None and h.status(job) in {Status.CONFIRMED}
    assert h.status(comment) is Status.CONFIRMED
    (commit,) = h.fake.commits
    assert commit["message"] == f"Add advisor comment {comment}", "one comment, one commit"


async def test_the_comment_path_never_touches_a_job_of_another_type(h: Harness) -> None:
    comment = h.submit("Task one")
    job = other_job(h)
    await step_with(h)()  # no runner for the second type is registered
    assert h.status(comment) is Status.CONFIRMED
    stored = h.outbox.get(job)
    assert stored is not None
    assert stored.status is Status.QUEUED and stored.attempts == 0
    assert h.fake.tool_calls("org_add_note") and len(h.fake.commits) == 1


async def test_a_job_of_another_type_does_not_show_up_as_a_comment(h: Harness) -> None:
    key = h.key("Task one")
    other_job(h, item_key=key)
    assert h.outbox.pending_for_item(key) == []
    assert h.outbox.waiting_count() == 0, "it must not eat the comment limit"
    assert h.outbox.with_status(Status.QUEUED) == []
    assert [j.comment_id for j in h.outbox.with_status(Status.QUEUED, job_type=OTHER)] == [
        "other-1"
    ]
    assert h.outbox.waiting_count(job_type=None) == 1


async def test_the_status_counts_still_cover_every_type(h: Harness) -> None:
    other_job(h)
    assert h.outbox.counts()[Status.QUEUED] == 1


async def test_a_comment_job_is_still_a_comment_by_default(h: Harness) -> None:
    cid = h.submit("Task one")
    stored = h.outbox.get(cid)
    assert stored is not None and stored.job_type == JobType.COMMENT
    assert [j.comment_id for j in h.outbox.pending_for_item(h.key("Task one"))] == [cid]


async def test_a_failing_second_runner_does_not_stop_the_comment_or_the_read(h: Harness) -> None:
    comment = h.submit("Task one")

    class Broken(OtherRunner):
        async def drain(self) -> int:
            raise RuntimeError("the second kind of job is broken")

    with pytest.raises(RuntimeError):
        await step_with(h, Broken(h.outbox, lambda: h.rig.now))()
    assert h.status(comment) is Status.CONFIRMED, "the comment was written and confirmed anyway"


# ---- the attachments namespace ----


def test_items_reserve_an_empty_attachments_namespace_that_nothing_renders() -> None:
    from dataclasses import fields

    from org_vitrine.projection.model import PublicItem

    names = {f.name: f for f in fields(PublicItem)}
    assert "attachments" in names
    root = Path(__file__).resolve().parent.parent / "src" / "org_vitrine"
    rendered = "".join(p.read_text() for p in (root / "templates").glob("*.html"))
    assert "attachments" not in rendered, "no template shows attachments yet"


# ---- the permission-list-ready role table ----


def test_a_permission_list_can_replace_the_fixed_roles_without_touching_a_caller(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    viewer = User("v@example.org", "Vic Viewer", Role.VIEWER)
    assert not can(viewer, Action.COMMENT, any_item=True)
    table = {**permissions._PERMISSIONS, Role.VIEWER: permissions._PERMISSIONS[Role.COMMENTER]}
    monkeypatch.setattr(permissions, "_PERMISSIONS", table)
    assert can(viewer, Action.COMMENT, any_item=True), "one table decides; callers are unchanged"


def test_roles_are_rows_keyed_by_email() -> None:
    from org_vitrine.store.migrations import MIGRATIONS

    schema = " ".join(str(m) for m in MIGRATIONS).lower()
    assert "email" in schema and "role" in schema
