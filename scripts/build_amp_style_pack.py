#!/usr/bin/env python3
"""Build the AMP style pack that DISPATCH's AMP Magazine generator ships with.

Reads the AMP archive and Paul's brain files in PKS-GROW-OS and writes
``src/weeklyamp/content/amp_style_pack.json``:

* ``sections``   - the current Magazine lineup, with two recent full
                   examples of each section (structure reference only)
* ``ps_voice``   - P.S. from PS pieces the AMP map credits to Paul himself,
                   the voice reference for every section
* ``partners``   - the "In partnership with ..." blocks, latest wording of
                   each partner, shipped verbatim (no AI touches them)
* ``covered``    - Greatest artists, Recommends subjects, Feature titles,
                   P.S. titles and opening-quote speakers already used, so
                   2027 issues don't repeat them
* ``voice``      - brain/04-voice.md, verbatim
* ``stories``    - the confirmed-stories part of brain/05-stories.md
* ``last_issue_number`` - for numbering the next issue

The pack lives inside the package (not data/) because .dockerignore drops
data/, scripts/ and *.md, so the archive itself never reaches prod.

Re-run after the weekly AMP sync to keep ``covered`` current:

    python3 scripts/build_amp_style_pack.py [--grow-os ~/Documents/Projects/PKS-GROW-OS]
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "src" / "weeklyamp" / "content" / "amp_style_pack.json"
DEFAULT_GROW_OS = Path.home() / "Documents" / "Projects" / "PKS-GROW-OS"

# Section keys in issue order, and the header patterns that find them.
# Each pattern matches the bullet header line in both the "In This Issue"
# table of contents and the body; the body copy is the *second* match.
SECTION_PATTERNS: list[tuple[str, str]] = [
    ("recommends", r"TrueFans Recommends|^\W*RECOMMENDS\b"),
    ("your_biz", r"Your BIZ|the BIZ\b"),
    ("partner", r"in partnership with"),
    # Early issues drop "of All Time" ("the Greatest Singer Songwriters— Laura Nyro").
    ("greatest", r"Greatest (?:Music Artists?|Singer[- ]Songwriters?|Songwriters?|Singers?|Bands?)\b(?: of All Time)?"),
    ("feature", r"TrueFans Feature|Feature Article"),
    ("ps", r"P\.?S\.? from PK?S"),
]

SECTION_NAMES = {
    "recommends": "TrueFans Recommends",
    "your_biz": "Your BIZ",
    "partner": "In Partnership with",
    "greatest": "Greatest Music Artists of All Time",
    "feature": "TrueFans Feature",
    "ps": "P.S. from PS",
}

EXAMPLES_PER_SECTION = 2
MAX_EXAMPLE_WORDS = 1600
PS_VOICE_PIECES = 5


def _strip_front_matter(text: str) -> tuple[dict, str]:
    meta: dict = {}
    if text.startswith("---"):
        end = text.find("\n---", 3)
        for line in text[3:end].splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip().strip('"')
        text = text[end + 4:]
    return meta, text


def _is_header_line(line: str) -> bool:
    # Body headers are sometimes markdown headings: "#### **• The Greatest...".
    # Missing those dropped Leonard Cohen, Tom Waits, Ozzy Osbourne and others
    # from the covered list, so the generator could have profiled them again.
    s = line.strip().lstrip("#").strip()
    return s.startswith(("**•", "*•", "***•", "**•", "• ")) or s.lower().startswith("*•*")


def _header_title(line: str) -> str:
    """'**• Your BIZ —** ***Your Most...***' -> 'Your Most...'"""
    clean = re.sub(r"[*_]", "", line).strip().lstrip("#").strip().lstrip("•").strip()
    # Em dash only: en dashes sit inside year ranges ("1943–2026") and
    # hyphens inside names, and headers vary between "Time— X" and "Time — X".
    parts = re.split(r"\s*—\s*", clean, maxsplit=1)
    title = parts[1] if len(parts) > 1 else parts[0]
    return title.split(" | ")[0].strip().rstrip("|").strip()


def _trim_partner(text: str, limit: int = 450) -> str:
    """A partner block is header, a quote mark, then plain paragraphs.

    Where the next section's header wasn't found, the split runs on into
    the rest of the issue; the next bold-italic standfirst ends the block.
    """
    lines = text.splitlines()
    for i, ln in enumerate(lines[2:], start=2):
        if ln.strip().startswith("***") or _is_header_line(ln):
            lines = lines[:i]
            break
    return _truncate_words("\n".join(lines).strip(), limit)


def _standfirst_start(lines: list[str], header_idx: int) -> int:
    """Walk back from a section header over its bold-italic standfirst."""
    i = header_idx - 1
    start = header_idx
    while i >= 0:
        s = lines[i].strip()
        if not s or s.startswith("***") or s in ("❝",) or set(s) <= set("*_ "):
            if s.startswith("***"):
                start = i
            i -= 1
            continue
        break
    return start


def split_sections(body: str) -> dict[str, dict]:
    """Return {key: {"title", "text"}} for one magazine issue."""
    lines = body.splitlines()
    hits: dict[str, int] = {}
    for key, pattern in SECTION_PATTERNS:
        rx = re.compile(pattern, re.I)
        found = [i for i, ln in enumerate(lines) if _is_header_line(ln) and rx.search(ln)]
        if len(found) >= 2:
            hits[key] = found[1]
        elif len(found) == 1 and key == "partner":
            hits[key] = found[0]
    ordered = sorted(hits.items(), key=lambda kv: kv[1])
    out: dict[str, dict] = {}
    for n, (key, idx) in enumerate(ordered):
        start = _standfirst_start(lines, idx)
        if n + 1 < len(ordered):
            end = _standfirst_start(lines, ordered[n + 1][1])
        else:
            end = len(lines)
            for j in range(idx, len(lines)):
                if lines[j].startswith("Thanks for reading"):
                    end = j
                    break
        text = "\n".join(lines[start:end]).strip()
        text = re.sub(r"!\[\]\([^)]*\)\n?", "", text)          # images
        text = re.sub(r"\?utm_source=chatgpt\.com", "", text)
        out[key] = {"title": _header_title(lines[idx]), "text": text}
    return out


def opening_quote(body: str) -> dict:
    m = re.search(r"\n\*\*\*[\"“](.+?)[\"”]\*\*\*\s*\n[—-]\s*(.+)", body)
    if not m:
        return {}
    return {"text": m.group(1).strip(), "speaker": m.group(2).strip()}


def _truncate_words(text: str, limit: int) -> str:
    words = text.split()
    if len(words) <= limit:
        return text
    return " ".join(words[:limit]) + " [...]"


def load_paul_ps_ids(amp_map: Path) -> list[str]:
    """Issue ids of P.S. pieces the AMP map credits to Paul (not Paul?)."""
    ids = []
    for line in amp_map.read_text().splitlines():
        if not line.startswith("| 20"):
            continue
        cols = [c.strip() for c in line.strip("|").split("|")]
        if len(cols) < 9:
            continue
        piece_id, _title, section, author = cols[0], cols[1], cols[2], cols[3]
        evergreen = cols[8]
        if author == "Paul" and re.search(r"P\.?S\.? from", section, re.I) and evergreen in ("4", "5"):
            ids.append(piece_id.split("#")[0])
    return ids


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--grow-os", type=Path, default=DEFAULT_GROW_OS)
    args = ap.parse_args()

    archive = args.grow_os / "brain" / "archive" / "amp"
    issues = sorted(p for p in archive.glob("*-magazine-*.md"))
    if not issues:
        raise SystemExit(f"No magazine issues under {archive}")

    covered = {k: [] for k in ("greatest", "recommends", "feature", "your_biz", "ps", "quote_speakers")}
    greatest_dated: list[dict] = []  # {date, title}: lets DISPATCH add issues newer than its reviewed list
    examples: dict[str, list[dict]] = {k: [] for k in SECTION_NAMES}
    partners: dict[str, dict] = {}
    parsed: dict[str, dict] = {}
    last_number = 0

    for path in issues:
        meta, body = _strip_front_matter(path.read_text())
        num = re.search(r"(?:issue|magazine)[- ](\d+)\s*$", meta.get("title", ""), re.I)
        if num:
            last_number = max(last_number, int(num.group(1)))
        sections = split_sections(body)
        parsed[path.stem] = sections
        # The covered lists take every header sighting, table of contents
        # included: an issue whose body header didn't parse still covered
        # its subject.
        for key, pattern in SECTION_PATTERNS:
            if key in covered and key not in sections:
                rx = re.compile(pattern, re.I)
                for ln in body.splitlines():
                    if _is_header_line(ln) and rx.search(ln):
                        t = _header_title(ln)
                        if t and not rx.search(t):
                            covered[key].append(t)
                            if key == "greatest":
                                greatest_dated.append({"date": meta.get("date", ""), "title": t})
                        break
        for key, sec in sections.items():
            if key in covered and sec["title"]:
                covered[key].append(sec["title"])
                if key == "greatest":
                    greatest_dated.append({"date": meta.get("date", ""), "title": sec["title"]})
            if key == "partner":
                name = re.sub(r"(?i).*in partnership with\s*", "", sec["title"]).strip(" *.—-")
                trimmed = _trim_partner(sec["text"])
                # Blocks that open with a bold-italic paragraph get cut to a
                # stub by the trim; keep the last full wording instead.
                if name and len(trimmed.split()) >= 60:
                    partners[name.lower()] = {
                        "name": name,
                        "last_used": meta.get("date", ""),
                        "text": trimmed,
                    }
        q = opening_quote(body)
        if q.get("speaker"):
            covered["quote_speakers"].append(q["speaker"])

    # Two most recent complete examples of each section, newest first.
    for stem in sorted(parsed, reverse=True):
        for key, sec in parsed[stem].items():
            if key == "partner" or len(examples[key]) >= EXAMPLES_PER_SECTION:
                continue
            if len(sec["text"].split()) < 250:
                continue
            examples[key].append({
                "issue": stem,
                "title": sec["title"],
                "text": _truncate_words(sec["text"], MAX_EXAMPLE_WORDS),
            })

    # Paul's own P.S. pieces, most recent first, as the voice reference.
    ps_voice = []
    amp_map = args.grow_os / "library" / "amp-map.md"
    paul_ids = load_paul_ps_ids(amp_map) if amp_map.exists() else []
    for stem in sorted(set(paul_ids), reverse=True):
        sec = parsed.get(stem, {}).get("ps")
        if sec and len(sec["text"].split()) >= 200:
            ps_voice.append({"issue": stem, "title": sec["title"],
                             "text": _truncate_words(sec["text"], 1100)})
        if len(ps_voice) >= PS_VOICE_PIECES:
            break

    brain = args.grow_os / "brain"
    voice = (brain / "04-voice.md").read_text()
    stories_raw = (brain / "05-stories.md").read_text()
    m = re.search(r"## Confirmed stories.*?(?=\n## The Long Way Home)", stories_raw, re.S)
    stories = m.group(0).strip() if m else ""

    def dedupe(seq: list[str]) -> list[str]:
        seen, out = set(), []
        for s in seq:
            k = s.lower().strip()
            if k and k not in seen:
                seen.add(k)
                out.append(s.strip())
        return out

    pack = {
        "built_from": str(archive),
        "issue_count": len(issues),
        "last_issue_number": last_number,
        "section_order": list(SECTION_NAMES),
        "section_names": SECTION_NAMES,
        "sections": examples,
        "ps_voice": ps_voice,
        "partners": sorted(partners.values(), key=lambda p: p["last_used"], reverse=True),
        "covered": {k: dedupe(v) for k, v in covered.items()},
        "greatest_dated": greatest_dated,
        "voice": voice,
        "stories": stories,
    }
    OUT.write_text(json.dumps(pack, indent=1, ensure_ascii=False))
    print(f"Wrote {OUT.relative_to(ROOT)}: {OUT.stat().st_size // 1024} KB, "
          f"{len(issues)} issues, last #{last_number}, "
          f"{len(pack['partners'])} partners, {len(ps_voice)} P.S. voice pieces, "
          + ", ".join(f"{k}={len(v)}" for k, v in pack["covered"].items()))


if __name__ == "__main__":
    main()
