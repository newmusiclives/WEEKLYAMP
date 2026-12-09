"""The CSP has no 'unsafe-inline' for scripts, so inline <script> blocks and
on*="..." handlers in templates silently never run. Behaviour belongs in
/static/*.js (see the data- attribute handlers in app.js and site.js).
"""

from __future__ import annotations

import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "templates" / "web"
_INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>", re.I)
_HANDLER = re.compile(r"\son(click|change|submit|input|load|keyup|keydown|focus|blur)\s*=", re.I)


def test_no_inline_scripts_or_handlers_in_web_templates():
    bad = []
    for path in WEB.rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        for rx, what in ((_INLINE_SCRIPT, "inline <script>"), (_HANDLER, "inline on* handler")):
            for m in rx.finditer(text):
                if 'type="application/ld+json"' in m.group(0):
                    continue   # structured data, not script
                line = text.count("\n", 0, m.start()) + 1
                bad.append(f"{path.relative_to(WEB)}:{line} {what}")
    assert not bad, "CSP blocks these:\n" + "\n".join(bad)
