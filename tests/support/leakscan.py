"""The leak scanner: finds canaries and raw backend ids in anything a non-owner could see.

Used by the leak crawl (tasks 4.5 and 7.4). It scans bodies, headers, cookies, URLs and
captured log text. A raw backend id is ``o_`` plus 10 hex characters.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

import httpx

from tests.support.fixtures import CANARIES

RAW_ID = re.compile(r"\bo_[0-9a-f]{10}\b")


def find_leaks(*texts: str, extra_strings: Iterable[str] = ()) -> list[str]:
    """Names of every canary, extra string or raw-id shape found in ``texts``."""
    haystack = "\n".join(texts)
    found = [f"canary:{place}" for place, c in CANARIES.items() if c.lower() in haystack.lower()]
    found += [f"string:{s}" for s in extra_strings if s and s in haystack]
    found += [f"raw-id:{m}" for m in RAW_ID.findall(haystack)]
    return found


def exchange_text(response: httpx.Response) -> str:
    """Everything a client sees of one exchange: URL, status, headers, cookies and body."""
    request = response.request
    parts = [str(request.url), str(response.status_code)]
    parts += [f"{k}: {v}" for k, v in request.headers.items()]
    parts += [f"{k}: {v}" for k, v in response.headers.items()]
    parts += [f"{c.name}={c.value}" for c in response.cookies.jar]
    parts.append(response.text)
    return "\n".join(parts)
