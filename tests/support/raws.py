"""Builders for backend items in unit tests of the projection."""

from org_vitrine.backend.models import RawItem

CLOSED = frozenset({"DONE", "CANCELLED"})
KNOWN = frozenset({"TODO", "NEXT", "WAIT", "DONE", "CANCELLED"})


def raw(
    title: str,
    *,
    id: str | None = None,
    level: int = 1,
    state: str | None = "TODO",
    tags: tuple[str, ...] = (),
    inherited: tuple[str, ...] = (),
    ancestors: tuple[str, ...] = (),
    scheduled: str | None = None,
    deadline: str | None = None,
    closed: str | None = None,
    effort: str | None = None,
    properties: dict[str, str] | None = None,
    created: str | None = None,
    rev: str = "r1",
) -> RawItem:
    return RawItem(
        id=id or "o_" + format(abs(hash(("/".join((*ancestors, title)), title))) % 16**10, "010x"),
        rev=rev,
        level=level,
        title=title,
        state=state,
        tags=tags,
        inherited_tags=inherited,
        ancestors=ancestors,
        scheduled=scheduled,
        deadline=deadline,
        closed=closed,
        effort=effort,
        properties=properties or {},
        created=created,
    )
