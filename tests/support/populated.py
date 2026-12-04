"""A web app whose snapshot was filled by a real read cycle over the in-process fake backend."""

from pathlib import Path

from org_vitrine.auth.permissions import Role
from tests.support.fake_backend import FakeBackend
from tests.support.fixtures import make_backend
from tests.support.sync_rig import Rig
from tests.support.webrig import OWNER, WebRig

VIEWER = "vera@example.org"
COMMENTER = "cam@example.org"


async def populated(
    tmp_path: Path, *, fake: FakeBackend | None = None, **settings: str
) -> tuple[WebRig, Rig]:
    """A WebRig with an owner, a viewer and a commenter, and its snapshot read from ``fake``."""
    web = WebRig(tmp_path, **settings)
    web.people.add(actor=OWNER, email=VIEWER, display_name="Vera Viewer", role=Role.VIEWER)
    web.people.add(actor=OWNER, email=COMMENTER, display_name="Cam Commenter", role=Role.COMMENTER)
    sync = Rig(fake or make_backend(), tmp_path, db=web.db)
    sync.now = web.clock.now - 120  # synced two minutes ago
    await sync.cycle.run()
    web.sync_status.record_success(now=sync.now, complete=True, next_attempt_at=sync.now + 60)
    return web, sync
