"""Names nobody may take for a new public address.

One list for every site on the box: /opt/shared/reserved-names.json on the
server (mounted at /shared), edited in the LOCAL project. Re-read when the
file changes, so a new word needs no redeploy. With no file (tests, laptops)
nothing extra is blocked.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Optional

logger = logging.getLogger(__name__)
_cache: dict = {"mtime": None, "names": frozenset(), "rules": None}


def _load() -> Optional[dict]:
    path = os.environ.get("RESERVED_NAMES_FILE", "/shared/reserved-names.json")
    try:
        mtime = os.stat(path).st_mtime
        if mtime != _cache["mtime"]:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            names = frozenset(n for group in data["all_domains"].values() for n in group)
            _cache.update(mtime=mtime, names=names, rules=data["rules"])
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError):
        logger.warning("Reserved names: can't read %s", path)  # keeps the last good list
    return _cache if _cache["rules"] else None


def is_reserved(name: str) -> bool:
    """True when the name is on the list, or contains a protected word."""
    data = _load()
    n = name.strip().lower()
    return bool(data) and (n in data["names"] or any(w in n for w in data["rules"]["must_not_contain"]))


def name_problem(name: str) -> Optional[str]:
    """For a name someone typed: why it can't be used, or None."""
    data = _load()
    if not data:
        return None
    if is_reserved(name):
        return "That address is reserved. Please pick another."
    if not re.fullmatch(data["rules"]["allowed_pattern"], name.strip().lower()):
        return "Use 3 to 50 lowercase letters, numbers or hyphens, starting and ending with a letter or number."
    return None


def unreserved(name: str, suffix: str) -> str:
    """For a name the app makes: the same name, or a free variation when it's reserved."""
    if not is_reserved(name):
        return name
    n = name.lower()
    for w in _cache["rules"]["must_not_contain"]:
        n = n.replace(w, "")
    n = re.sub(r"-{2,}", "-", n).strip("-")
    if not n:
        return suffix
    return f"{n}-{suffix}" if is_reserved(n) or len(n) < 3 else n
