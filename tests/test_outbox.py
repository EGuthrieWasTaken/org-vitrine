"""The outbox as a typed job queue (task 8.2; advisor-comments spec, "never lost")."""

from pathlib import Path

import pytest

from org_vitrine.store.db import Database
from org_vitrine.store.outbox import IllegalTransition, JobType, Outbox, Status

TARGET = {"backend_id": "o_0123456789", "file": "inbox.org", "title": "Research", "created": None}


@pytest.fixture
def db(tmp_path: Path) -> Database:
    return Database(tmp_path / "v.db")


@pytest.fixture
def outbox(db: Database) -> Outbox:
    return Outbox(db)


def add(outbox: Outbox, n: int = 1, *, item: str = "item1", author: str = "pat@example.org") -> str:
    cid = f"c-{n:08x}"
    outbox.enqueue(
        comment_id=cid,
        item_key=item,
        author_email=author,
        payload={"text": f"text {n}", "author": "Pat", "role": "commenter", "target": TARGET},
        now=100 + n,
    )
    return cid


def test_an_accepted_comment_is_queued_with_its_full_text(outbox: Outbox) -> None:
    cid = add(outbox)
    job = outbox.get(cid)
    assert job is not None
    assert job.status is Status.QUEUED and job.job_type is JobType.COMMENT
    assert job.payload["text"] == "text 1" and job.attempts == 0


def test_a_comment_id_cannot_be_queued_twice(outbox: Outbox) -> None:
    add(outbox)
    with pytest.raises(ValueError, match="already"):
        add(outbox)


def test_jobs_are_claimed_oldest_first_and_marked_applying(outbox: Outbox) -> None:
    first, second = add(outbox, 1), add(outbox, 2)
    job = outbox.claim_next(now=200)
    assert job is not None and job.comment_id == first
    assert job.status is Status.APPLYING and job.attempts == 1
    nxt = outbox.claim_next(now=201)
    assert nxt is not None and nxt.comment_id == second
    assert outbox.claim_next(now=202) is None


def test_a_job_that_is_being_applied_is_not_claimed_again(outbox: Outbox) -> None:
    add(outbox)
    assert outbox.claim_next(now=200) is not None
    assert outbox.claim_next(now=201) is None


def test_restart_puts_applying_jobs_back_in_the_queue_keeping_the_attempt_count(
    db: Database,
) -> None:
    cid = add(Outbox(db))
    assert Outbox(db).claim_next(now=200) is not None
    restarted = Outbox(db)  # a new process over the same file
    assert restarted.recover(now=300) == 1
    job = restarted.get(cid)
    assert job is not None and job.status is Status.QUEUED and job.attempts == 1


def test_the_status_machine_allows_only_the_documented_moves(outbox: Outbox) -> None:
    cid = add(outbox)
    with pytest.raises(IllegalTransition):
        outbox.transition(cid, Status.PUSHED, now=1)  # queued -> pushed skips applying
    outbox.claim_next(now=200)
    outbox.transition(cid, Status.PUSHED, now=201)
    with pytest.raises(IllegalTransition):
        outbox.transition(cid, Status.NEEDS_ATTENTION, now=202)
    outbox.transition(cid, Status.CONFIRMED, now=203)
    for target in Status:
        with pytest.raises(IllegalTransition):
            outbox.transition(cid, target, now=204)  # confirmed is final


def test_a_pushed_comment_that_vanished_goes_back_to_the_queue(outbox: Outbox) -> None:
    cid = add(outbox)
    outbox.claim_next(now=200)
    outbox.transition(cid, Status.PUSHED, now=201)
    outbox.transition(cid, Status.QUEUED, now=300, code="missing_after_pull")
    job = outbox.get(cid)
    assert job is not None and job.last_error_code == "missing_after_pull"


def test_confirming_drops_the_comment_text_but_keeps_the_record(outbox: Outbox) -> None:
    cid = add(outbox)
    outbox.claim_next(now=200)
    outbox.transition(cid, Status.PUSHED, now=201)
    outbox.transition(cid, Status.CONFIRMED, now=202)
    job = outbox.get(cid)
    assert job is not None and "text" not in job.payload and job.confirmed_at == 202


def test_error_codes_are_short_fixed_words(outbox: Outbox) -> None:
    cid = add(outbox)
    outbox.claim_next(now=200)
    with pytest.raises(ValueError, match="code"):
        outbox.transition(cid, Status.QUEUED, now=201, code="Some backend text with a title")


def test_waiting_counts_what_has_not_been_written_yet(outbox: Outbox) -> None:
    a, b, c, d = (add(outbox, n) for n in (1, 2, 3, 4))
    outbox.claim_next(now=200)  # a applying
    outbox.claim_next(now=201)  # b applying
    outbox.transition(b, Status.PUSHED, now=202)
    outbox.claim_next(now=203)  # c applying
    outbox.transition(c, Status.NEEDS_ATTENTION, now=204, code="target_unsure")
    assert outbox.waiting_count() == 3  # a applying, c needs attention, d queued; b is pushed
    assert outbox.counts()[Status.PUSHED] == 1 and outbox.counts()[Status.QUEUED] == 1
    assert {a, d}.issubset({j.comment_id for j in outbox.open_jobs()})


def test_pending_comments_for_an_item_are_those_not_yet_confirmed(outbox: Outbox) -> None:
    a, b, other = add(outbox, 1), add(outbox, 2), add(outbox, 3, item="item2")
    outbox.claim_next(now=200)
    outbox.transition(a, Status.PUSHED, now=201)
    outbox.transition(a, Status.CONFIRMED, now=202)
    pending = outbox.pending_for_item("item1")
    assert [j.comment_id for j in pending] == [b]
    assert [j.comment_id for j in outbox.pending_for_item("item2")] == [other]


def test_the_oldest_waiting_comment_has_an_age(outbox: Outbox) -> None:
    assert outbox.oldest_waiting_age(now=500) is None
    add(outbox, 1)
    add(outbox, 2)
    assert outbox.oldest_waiting_age(now=500) == 500 - 101


def test_old_confirmed_rows_are_purged_and_nothing_else(outbox: Outbox) -> None:
    done, waiting = add(outbox, 1), add(outbox, 2)
    outbox.claim_next(now=200)
    outbox.transition(done, Status.PUSHED, now=201)
    outbox.transition(done, Status.CONFIRMED, now=202)
    assert outbox.purge_confirmed(now=202 + 99, retention_seconds=100) == 0
    assert outbox.purge_confirmed(now=202 + 100, retention_seconds=100) == 1
    assert outbox.get(done) is None and outbox.get(waiting) is not None


def test_reattach_queues_the_comment_for_the_chosen_item(outbox: Outbox) -> None:
    cid = add(outbox)
    outbox.claim_next(now=200)
    outbox.transition(cid, Status.NEEDS_ATTENTION, now=201, code="target_unsure")
    new = {**TARGET, "backend_id": "o_aaaaaaaaaa", "title": "Renamed"}
    outbox.reattach(cid, item_key="item9", target=new, now=300)
    job = outbox.get(cid)
    assert job is not None and job.status is Status.QUEUED and job.item_key == "item9"
    assert job.payload["target"]["backend_id"] == "o_aaaaaaaaaa"
    assert job.payload["text"] == "text 1" and job.last_error_code is None


def test_only_a_comment_needing_attention_can_be_reattached_or_dismissed(outbox: Outbox) -> None:
    cid = add(outbox)
    with pytest.raises(IllegalTransition):
        outbox.reattach(cid, item_key="x", target=TARGET, now=1)
    with pytest.raises(IllegalTransition):
        outbox.dismiss(cid, now=1)


def test_dismissing_ends_the_comment_without_writing_it(outbox: Outbox) -> None:
    cid = add(outbox)
    outbox.claim_next(now=200)
    outbox.transition(cid, Status.NEEDS_ATTENTION, now=201, code="target_unsure")
    outbox.dismiss(cid, now=300)
    job = outbox.get(cid)
    assert job is not None and job.status is Status.REJECTED and "text" not in job.payload


def test_the_per_user_counts_come_from_the_permanent_ledger(db: Database) -> None:
    from org_vitrine.store.ledger import CommentLedger

    ledger = CommentLedger(db)
    ledger.record("c-00000001", "pat@example.org", "k", now=1000)
    ledger.record("c-00000002", "pat@example.org", "k", now=4000)
    ledger.record("c-00000003", "sam@example.org", "k", now=4000)
    assert ledger.count_by_author("pat@example.org", since=3600) == 1
    assert ledger.count_by_author("pat@example.org", since=0) == 2
    assert ledger.count_by_author("sam@example.org", since=0) == 1
