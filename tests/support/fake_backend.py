"""An in-process fake of the claude-files-org backend, for tests that cannot use the real one.

This encodes the **assumed** contract from design.md (decisions 6, 9, 11 and assumptions 1-12),
not the verified one. The real backend is the authority; the spike (task group 2) and the
integration job replace the trust placed in this fake. Keep it small and boring.

It simulates: the org file parse (headings, states, tags, planning lines, drawers), the item
ids and revisions, ``org_add_note``, a git remote with a local clone (pull, commit, push) and
injectable failures, the Host and bearer checks, and the shared rate limit.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, Request, Response

DEFAULT_KEYWORDS = ["TODO", "NEXT", "WAIT", "|", "DONE", "CANCELLED"]
TOOL_SCHEMAS: dict[str, list[str]] = {
    "org_list_items": [
        "deadline_from",
        "deadline_to",
        "file",
        "limit",
        "overdue",
        "scheduled_from",
        "scheduled_to",
        "state",
        "tags",
        "text",
    ],
    "org_get_item": ["file", "id"],
    "org_add_note": ["dry_run", "file", "id", "note", "rev"],
    "git_pull": ["strategy"],
    "git_commit": ["message", "paths"],
    "git_push": [],
    "git_status": ["fetch", "limit"],
    "get_folder_info": [],
}
WRITE_TOOLS = {"org_add_note", "git_pull", "git_commit", "git_push"}
_HEADING = re.compile(r"^(\*+)\s+(.*)$")
_PLANNING = re.compile(r"^\s*(?:(SCHEDULED|DEADLINE|CLOSED):\s*[<\[][^>\]]*[>\]]\s*)+$")
_STAMP = re.compile(
    r"(SCHEDULED|DEADLINE|CLOSED):\s*[<\[](\d{4}-\d{2}-\d{2})(?: [A-Za-z]+)?(?: (\d{2}:\d{2}))?"
)


class ToolFailure(Exception):
    def __init__(self, code: str, text: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.text = text or f"{code}: simulated"


@dataclass
class Section:
    level: int
    state: str | None
    title: str
    tags: tuple[str, ...]
    start: int
    end: int
    path: tuple[str, ...]  # ancestor titles, excluding this item
    inherited: tuple[str, ...]
    planning: dict[str, str]
    properties: dict[str, str]
    notes: list[tuple[str, str]]
    body: str
    text: str
    uid: str = ""

    @property
    def full_path(self) -> tuple[str, ...]:
        return (*self.path, self.title)


def _sha(text: str, n: int = 10) -> str:
    return hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()[:n]


def parse_org(text: str, keywords: list[str]) -> tuple[list[Section], tuple[str, ...]]:
    lines = text.split("\n")
    kw = {k for k in keywords if k != "|"}
    filetags: tuple[str, ...] = ()
    for ln in lines:
        m = re.match(r"^#\+FILETAGS:\s*(.*)$", ln)
        if m:
            filetags = tuple(t for t in m.group(1).strip().strip(":").split(":") if t)
    heads: list[tuple[int, int, str]] = []
    for i, ln in enumerate(lines):
        m = _HEADING.match(ln)
        if m:
            heads.append((i, len(m.group(1)), m.group(2)))
    sections: list[Section] = []
    stack: list[Section] = []
    seen: dict[str, int] = {}
    for n, (i, level, rest) in enumerate(heads):
        end = heads[n + 1][0] if n + 1 < len(heads) else len(lines)
        tags: tuple[str, ...] = ()
        m = re.search(r"\s+(:[\w@#%:]+:)\s*$", rest)
        if m:
            tags = tuple(t for t in m.group(1).strip(":").split(":") if t)
            rest = rest[: m.start()]
        state = None
        words = rest.split(" ", 1)
        if words[0] in kw:
            state = words[0]
            rest = words[1] if len(words) > 1 else ""
        while stack and stack[-1].level >= level:
            stack.pop()
        path = tuple(s.title for s in stack)
        inherited = tuple(dict.fromkeys([*filetags, *(t for s in stack for t in s.tags)]))
        sec_lines = lines[i:end]
        planning: dict[str, str] = {}
        props: dict[str, str] = {}
        notes: list[tuple[str, str]] = []
        body: list[str] = []
        drawer: str | None = None
        cur: tuple[str, list[str]] | None = None
        for ln in sec_lines[1:]:
            s = ln.strip()
            if drawer is None and _PLANNING.match(ln):
                for kind, date, time in _STAMP.findall(ln):
                    planning[kind.lower()] = f"{date} {time}" if time else date
                continue
            if s in (":PROPERTIES:", ":LOGBOOK:"):
                drawer = s
                continue
            if s == ":END:" and drawer:
                if cur:
                    notes.append((cur[0], "\n".join(cur[1])))
                    cur = None
                drawer = None
                continue
            if drawer == ":PROPERTIES:":
                pm = re.match(r"^:([^:]+):\s*(.*)$", s)
                if pm:
                    props[pm.group(1).upper()] = pm.group(2)
            elif drawer == ":LOGBOOK:":
                nm = re.match(r"^- Note taken on \[([^\]]*)\]\s*\\\\\s*$", ln)
                if nm:
                    if cur:
                        notes.append((cur[0], "\n".join(cur[1])))
                    cur = (nm.group(1), [])
                elif ln.startswith("- "):
                    if cur:
                        notes.append((cur[0], "\n".join(cur[1])))
                        cur = None
                elif cur is not None:
                    cur[1].append(ln[2:] if ln.startswith("  ") else ln)
            else:
                body.append(ln)
        key = "/".join((*path, rest.strip()))
        count = seen.get(key, 0)
        seen[key] = count + 1
        uid = "o_" + _sha(key + (f"#{count}" if count else ""))
        sec = Section(
            level, state, rest.strip(), tags, i, end, path, inherited, planning, props, notes,
            "\n".join(body).strip(), "\n".join(sec_lines), uid,
        )  # fmt: skip
        sections.append(sec)
        stack.append(sec)
    return sections, filetags


def insert_note(text: str, keywords: list[str], uid: str, note: str, now: str) -> str:
    sections, _ = parse_org(text, keywords)
    sec = next(s for s in sections if s.uid == uid)
    lines = text.split("\n")
    entry = [f"- Note taken on [{now}] \\\\", *("  " + ln for ln in note.split("\n"))]
    block = lines[sec.start + 1 : sec.end]
    at = None
    for idx, ln in enumerate(block):
        if ln.strip() == ":LOGBOOK:":
            at = sec.start + 1 + idx + 1
            lines[at:at] = entry
            return "\n".join(lines)
    pos = sec.start + 1
    for idx, ln in enumerate(block):
        if _PLANNING.match(ln) and idx == pos - sec.start - 1:
            pos += 1
    if len(lines) > pos and lines[pos].strip() == ":PROPERTIES:":
        while lines[pos].strip() != ":END:":
            pos += 1
        pos += 1
    lines[pos:pos] = [":LOGBOOK:", *entry, ":END:"]
    return "\n".join(lines)


@dataclass
class FakeBackend:
    files: dict[str, str]
    ro_token: str = "ro-token-" + "r" * 24
    rw_token: str = "rw-token-" + "w" * 24
    keywords: list[str] = field(default_factory=lambda: list(DEFAULT_KEYWORDS))
    timezone: str = "Etc/UTC"
    allowed_tags: list[str] = field(
        default_factory=lambda: ["advisor", "noadvisor", "research", "partner"]
    )
    today: str = "2026-03-15"
    now: str = "2026-03-15 Sun 10:00"
    public_hostname: str | None = None
    rate_limit: int = 600
    write_boundary: str = "kernel"

    def __post_init__(self) -> None:
        self.remote = dict(self.files)
        self.remote_version = 0
        self.base_version = 0
        self.base = dict(self.files)
        self.local = dict(self.files)
        self.dirty: dict[str, list[tuple[tuple[str, ...], str]]] = {}
        self.unpushed: list[dict[str, Any]] = []
        self.calls: list[tuple[str, dict[str, Any], str]] = []
        self.commits: list[dict[str, Any]] = []
        self.failures: dict[str, list[str]] = {}
        self.outside_scope_pending = False
        self.request_times: list[float] = []
        self.clock: Callable[[], float] = lambda: 0.0
        self.http_calls = 0
        self.app = FastAPI()
        self.app.post("/mcp")(self._mcp)

    # ---- test hooks ----------------------------------------------------------------------

    def laptop_edit(self, file: str, new_text: str) -> None:
        """The owner pushes a change from the laptop."""
        self.remote[file] = new_text
        self.remote_version += 1

    def fail_next(self, tool: str, code: str, times: int = 1) -> None:
        self.failures.setdefault(tool, []).extend([code] * times)

    def host_pull(self) -> None:
        """A host-side pull in the strict layout: the clone catches up."""
        self.outside_scope_pending = False
        self.local = dict(self.remote)
        self.base = dict(self.remote)
        self.base_version = self.remote_version

    def reset_clone(self) -> None:
        """The operator resets the service's clone to the remote (unpushed work is lost)."""
        self.host_pull()
        self.dirty.clear()
        self.unpushed.clear()

    def edit_local_in_place(self, file: str, new_text: str) -> None:
        """Someone edited the org file inside the clone by hand."""
        self.local[file] = new_text
        self.dirty.setdefault(file, [])

    def tool_calls(self, name: str) -> list[dict[str, Any]]:
        return [a for n, a, _k in self.calls if n == name]

    # ---- ASGI endpoint ---------------------------------------------------------------------

    async def _mcp(self, request: Request) -> Response:
        self.http_calls += 1
        now = self.clock()
        self.request_times = [t for t in self.request_times if t > now - 60]
        self.request_times.append(now)
        if len(self.request_times) > self.rate_limit:
            return Response("rate limited", status_code=429, headers={"Retry-After": "3"})
        if self.public_hostname and request.headers.get("host") != self.public_hostname:
            return Response("misdirected", status_code=421)
        auth = request.headers.get("authorization", "")
        kind = {f"Bearer {self.ro_token}": "ro", f"Bearer {self.rw_token}": "rw"}.get(auth)
        if kind is None:
            return Response("unauthorized", status_code=401)
        body = json.loads(await request.body())
        method = body.get("method")
        if method == "tools/list":
            tools = [
                {"name": n, "inputSchema": {"properties": {p: {} for p in props}}}
                for n, props in TOOL_SCHEMAS.items()
            ]
            return self._ok(body, {"tools": tools})
        if method != "tools/call":
            return self._ok(body, {})
        name = body["params"]["name"]
        args = body["params"].get("arguments", {})
        self.calls.append((name, args, kind))
        if name in WRITE_TOOLS and kind != "rw":
            return Response("forbidden", status_code=403)
        injected = self.failures.get(name)
        if injected:
            code = injected.pop(0)
            if code.startswith("http_"):
                return Response("boom", status_code=int(code[5:]))
            return self._err(body, code, f"{code}: simulated")
        try:
            handler = getattr(self, f"tool_{name}")
            payload = handler(**args)
        except ToolFailure as exc:
            return self._err(body, exc.code, exc.text)
        return self._ok(body, {"content": [{"type": "text", "text": json.dumps(payload)}]})

    @staticmethod
    def _ok(body: dict[str, Any], result: dict[str, Any]) -> Response:
        return Response(
            json.dumps({"jsonrpc": "2.0", "id": body.get("id"), "result": result}),
            media_type="application/json",
        )

    def _err(self, body: dict[str, Any], code: str, text: str) -> Response:
        return self._ok(body, {"isError": True, "content": [{"type": "text", "text": text}]})

    # ---- tools -----------------------------------------------------------------------------

    def _parse(self, file: str | None) -> tuple[str, list[Section]]:
        name = file or next(iter(self.files))
        if name not in self.local:
            raise ToolFailure("not_found", "not_found: no such file")
        return name, parse_org(self.local[name], self.keywords)[0]

    def _item_dict(self, s: Section, file: str, detail: bool = False) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": s.uid,
            "rev": _sha(s.text),
            "level": s.level,
            "title": s.title,
            "state": s.state,
            "tags": list(s.tags),
            "inherited_tags": list(s.inherited),
            "path": list(s.path),
            "line": s.start + 1,
            "cookie": "[0/0]",
            "child_count": 0,
            "scheduled": s.planning.get("scheduled"),
            "deadline": s.planning.get("deadline"),
            "closed": s.planning.get("closed"),
            "effort": s.properties.get("EFFORT"),
            "properties": dict(s.properties),
            "file": file,
        }
        if detail:
            d["body"] = s.body
            d["logbook"] = [{"kind": "note", "timestamp": ts, "text": tx} for ts, tx in s.notes]
        return d

    def tool_org_list_items(
        self,
        state: Any = None,
        tags: Any = None,
        file: str | None = None,
        limit: int | None = None,
        **_ignored: Any,
    ) -> dict[str, Any]:
        name, sections = self._parse(file)
        want = [tags] if isinstance(tags, str) else list(tags or [])
        bar = self.keywords.index("|") if "|" in self.keywords else len(self.keywords)
        closed = set(self.keywords[bar + 1 :])
        out = []
        for s in sections:
            if want and not all(t in (*s.tags, *s.inherited) for t in want):
                continue
            is_closed = s.state in closed
            st = state or "open"
            if st == "open" and (is_closed or s.state is None):
                continue
            if st == "closed" and not is_closed:
                continue
            if isinstance(st, list) and s.state not in st:
                continue
            out.append(self._item_dict(s, name))
        total = len(out)
        return {
            "items": out[:limit] if limit else out,
            "total": total,
            "today": self.today,
            "settings": {
                "tags": list(self.allowed_tags),
                "todo_keywords": list(self.keywords),
                "timezone": self.timezone,
                "files": list(self.files),
                "archive_dir": "archive",
            },
        }

    def tool_org_get_item(self, id: str, file: str | None = None) -> dict[str, Any]:
        name, sections = self._parse(file)
        for s in sections:
            if s.uid == id:
                return self._item_dict(s, name, detail=True)
        raise ToolFailure("not_found", "not_found: no such item")

    def tool_org_add_note(
        self, id: str, rev: str, note: str, file: str | None = None, dry_run: bool = False
    ) -> dict[str, Any]:
        name, sections = self._parse(file)
        sec = next((s for s in sections if s.uid == id), None)
        if sec is None:
            raise ToolFailure("not_found", "not_found: no such item")
        if _sha(sec.text) != rev:
            state = self._item_dict(sec, name)
            raise ToolFailure("stale", json.dumps({"error": "stale", "state": state}))
        if any(ln.strip() == ":END:" for ln in note.split("\n")):
            raise ToolFailure("unsafe_structure", "unsafe_structure: a note line closes a drawer")
        if dry_run:
            return {"file": name, "dry_run": True}
        self.local[name] = insert_note(self.local[name], self.keywords, id, note, self.now)
        self.dirty.setdefault(name, []).append((sec.full_path, note))
        new = next(s for s in parse_org(self.local[name], self.keywords)[0] if s.uid == id)
        return {"file": name, "id": id, "rev": _sha(new.text)}

    def tool_get_folder_info(self) -> dict[str, Any]:
        return {"writes_allowed": True, "write_boundary": self.write_boundary, "scope": "org"}

    def tool_git_status(self, fetch: bool = False, limit: int = 500) -> dict[str, Any]:
        changes = [{"path": f"org/{f}", "in_scope": True} for f in self.dirty]
        return {
            "branch": "main",
            "ahead": len(self.unpushed),
            "behind": 1 if self.remote_version > self.base_version else 0,
            "changes": changes,
        }

    def head(self) -> str:
        """A stand-in commit id that changes whenever the clone moves."""
        return f"{self.base_version:07x}{len(self.unpushed):02x}"

    def tool_git_pull(self, strategy: str = "ff-only") -> dict[str, Any]:
        return {**self._git_pull(strategy), "head": self.head()}

    def _git_pull(self, strategy: str) -> dict[str, Any]:
        if self.remote_version == self.base_version:
            return {"status": "up_to_date"}
        if self.outside_scope_pending:
            raise ToolFailure("outside_scope", "outside_scope: paths outside the folder changed")
        if self.dirty:
            raise ToolFailure("dirty_worktree", "dirty_worktree: uncommitted changes")
        if self.unpushed:
            if strategy != "rebase":
                raise ToolFailure("diverged", "diverged: unpushed commits")
            fresh = dict(self.remote)
            for commit in self.unpushed:
                for file, path, note in commit["notes"]:
                    old = parse_org(self.base[file], self.keywords)[0]
                    new = parse_org(fresh[file], self.keywords)[0]
                    a = next((s for s in old if s.full_path == path), None)
                    b = next((s for s in new if s.full_path == path), None)
                    if b is None or (a is not None and a.text != b.text):
                        raise ToolFailure("conflict", "conflict: both sides changed")
                    fresh[file] = insert_note(fresh[file], self.keywords, b.uid, note, self.now)
            self.local = fresh
            self.base = dict(self.remote)
            self.base_version = self.remote_version
            return {"status": "rebased"}
        self.local = dict(self.remote)
        self.base = dict(self.remote)
        self.base_version = self.remote_version
        return {"status": "fast_forward"}

    def tool_git_commit(self, message: str, paths: list[str] | None = None) -> dict[str, Any]:
        files = [f for f in self.dirty if paths is None or f in paths]
        if not files:
            raise ToolFailure("nothing_to_commit", "nothing_to_commit: clean")
        notes = [(f, p, n) for f in files for p, n in self.dirty[f]]
        commit = {"message": message, "files": files, "paths": paths, "notes": notes}
        self.commits.append(commit)
        self.unpushed.append(commit)
        for f in files:
            del self.dirty[f]
        return {"committed": files}

    def tool_git_push(self) -> dict[str, Any]:
        if self.remote_version != self.base_version:
            raise ToolFailure("non_fast_forward", "non_fast_forward: remote has new commits")
        if not self.unpushed:
            return {"status": "up_to_date"}
        self.remote = dict(self.local)
        self.remote_version += 1
        self.base_version = self.remote_version
        self.base = dict(self.local)
        self.unpushed.clear()
        return {"status": "pushed"}
