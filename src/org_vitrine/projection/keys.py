"""One-way keys: public item keys for URLs and matching keys for archive parents.

Backend ids are hashes of the outline path, which includes private ancestor titles, so a page
never contains one. A public key is an HMAC of the file and the id under the server secret: it
cannot be computed, or checked by guessing, without the secret.
"""

from __future__ import annotations

import hashlib
import hmac


class Keyer:
    def __init__(self, secret: str) -> None:
        self._secret = secret.encode()

    def _mac(self, domain: str, *parts: str) -> str:
        message = "\x00".join((domain, *parts)).encode()
        return hmac.new(self._secret, message, hashlib.sha256).hexdigest()[:16]

    def item_key(self, file: str, backend_id: str) -> str:
        """The opaque key used in page addresses and forms."""
        return self._mac("item", file, backend_id)

    def match_key(self, outline_path: str) -> str:
        """One-way key of an outline path (titles joined with ``/``), for archive matching."""
        return self._mac("match", outline_path)
