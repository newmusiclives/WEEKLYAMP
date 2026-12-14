"""Accuracy guardrails: every section is checked against its sources before
it can be approved, assembled or sent.

Paul, 2026-12-13: "the key to this working well will be the guardrails we
build into it so that all content is checked and cross checked so that it's
high accuracy and doesn't create anything that can't be verified."

How it works, per draft:

1. **Source pack.** The material the writer was given (research items with
   their text, the editor's notes, fetched reference pages, the locale or
   artist fact sheet) is saved in ``draft_sources`` when the draft is made.
   Nothing else counts as a source.
2. **Automatic tests** (no AI): a weekday must match its date, a date must
   exist, an event-style date must not have passed, every quote must appear
   word for word in a source, and every price, amount and percentage must
   appear in a source.
3. **Independent cross-check:** a second model that did not write the draft
   lists every checkable claim and marks it supported, unsupported or
   contradicted. A "supported" verdict only stands if the evidence it quotes
   is really in the source text; otherwise it is downgraded.
4. **Hard stop:** any failed, unsupported or contradicted claim blocks the
   section until it is removed from the text (re-check) or a person confirms
   it and says how. A draft edited after its check is unchecked again. If the
   check can't run, the section is blocked: the gate fails closed.
5. **Gaps:** claims removed with "Remove unverified claims" are recorded and
   printed in the issue's "What we couldn't verify" box.
6. **Pre-send re-check:** just before sending, the source pages are fetched
   again and every section is re-checked against today's date and the fresh
   text, so a sold-out or cancelled show, or a date that has passed, stops
   the send.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Iterable, Optional

logger = logging.getLogger(__name__)

# Verdicts that block approval until a person deals with them.
BLOCKING = {"fail", "unsupported", "contradicted"}

MAX_SOURCE_CHARS = 8000        # per source, sent to the checker
MAX_PACK_CHARS = 60000         # whole pack, sent to the checker


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

@dataclass
class SourceDoc:
    title: str
    url: str
    text: str
    kind: str = "research"     # research | notes | reference | factsheet | business


@dataclass
class ClaimResult:
    claim: str
    kind: str                  # date | weekday | past_event | quote | amount | percent | name | event | number | other | system
    verdict: str               # pass | fail | supported | unsupported | contradicted
    method: str                # rule | crosscheck
    detail: str = ""
    source_url: str = ""
    evidence: str = ""

    @property
    def blocking(self) -> bool:
        return self.verdict in BLOCKING


@dataclass
class CheckOutcome:
    draft_id: int
    run_id: int
    status: str                # passed | blocked
    claims: list[ClaimResult] = field(default_factory=list)

    @property
    def blockers(self) -> list[ClaimResult]:
        return [c for c in self.claims if c.blocking]


# ---------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------

def strip_html(text: str) -> str:
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", text or "", flags=re.S | re.I)
    text = re.sub(r"<br\s*/?>|</p>|</li>|</h\d>|</blockquote>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    for a, b in (("&nbsp;", " "), ("&amp;", "&"), ("&ldquo;", '"'), ("&rdquo;", '"'),
                 ("&lsquo;", "'"), ("&rsquo;", "'"), ("&mdash;", "-"), ("&ndash;", "-"),
                 ("&quot;", '"'), ("&#39;", "'"), ("&middot;", " ")):
        text = text.replace(a, b)
    return text


def norm(text: str) -> str:
    """Normalise for word-for-word matching: case, quotes, dashes, spacing."""
    t = unicodedata.normalize("NFKC", strip_html(text)).lower()
    t = t.translate(str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                                   "–": "-", "—": "-", "…": "..."}))
    t = re.sub(r"[^\w$%.,'\- ]+", " ", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def content_hash(content: str) -> str:
    return hashlib.sha256((content or "").encode("utf-8")).hexdigest()[:16]


def _in_sources(needle: str, sources: Iterable[SourceDoc]) -> Optional[SourceDoc]:
    n = norm(needle).strip(" .,'\"-")
    if not n:
        return None
    for s in sources:
        if n in norm(s.text):
            return s
    return None


def _number_in_sources(number: str, sources: Iterable[SourceDoc]) -> Optional[SourceDoc]:
    """A figure must appear as a whole number: 45 doesn't match 4445 or 45.5."""
    variants = {number, number.replace(",", "")}
    for s in sources:
        text = s.text or ""
        for v in variants:
            if re.search(rf"(?<![\d.,]){re.escape(v)}(?![\d]|[.,]\d)", text):
                return s
    return None


# ---------------------------------------------------------------------------
# 2. Automatic tests
# ---------------------------------------------------------------------------

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
_WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
_WD = r"(?P<wd>mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?"
_MON = r"(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_DAY = r"(?P<day>\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(?:,?\s+(?P<year>\d{4}))?"
_WD_DATE_RE = re.compile(rf"\b{_WD},?\s+{_MON}\s+{_DAY}\b{_YEAR}", re.I)
_DATE_RE = re.compile(rf"\b{_MON}\s+{_DAY}\b{_YEAR}", re.I)
_TIME_RE = re.compile(r"\b\d{1,2}(?::\d{2})?\s?(?:am|pm|a\.m\.|p\.m\.)", re.I)
_FUTURE_CUES = re.compile(
    r"\b(will|tickets?|doors|on sale|join|come|book now|rsvp|upcoming|this week|next week|tonight|"
    r"tomorrow|coming up|sold out|waiting list)\b", re.I)
_QUOTE_RE = re.compile(r"[\"“]([^\"“”]{20,400})[\"”]")
_MONEY_RE = re.compile(r"\$\s?\d+(?:,\d{3})*(?:\.\d+)?(?:\s?(?:million|billion|thousand|k|m|bn)\b)?", re.I)
_PERCENT_RE = re.compile(r"\b\d+(?:\.\d+)?\s?(?:%|percent\b)", re.I)


def _resolve_year(month: int, day: int, year: Optional[str], ref: date) -> Optional[date]:
    if year:
        try:
            return date(int(year), month, day)
        except ValueError:
            return None
    best = None
    for y in (ref.year - 1, ref.year, ref.year + 1):
        try:
            d = date(y, month, day)
        except ValueError:
            continue
        if best is None or abs((d - ref).days) < abs((best - ref).days):
            best = d
    return best


def _sentences(plain: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", plain)
    return [p.strip() for p in parts if p.strip()]


def rule_checks(content: str, sources: list[SourceDoc], ref: Optional[date] = None) -> list[ClaimResult]:
    """Deterministic checks. Every result here is certain, not a judgement."""
    ref = ref or date.today()
    plain = strip_html(content)
    out: list[ClaimResult] = []
    seen: set[tuple[str, str]] = set()

    def add(c: ClaimResult) -> None:
        key = (c.kind, c.claim)
        if key not in seen:
            seen.add(key)
            out.append(c)

    for sentence in _sentences(plain):
        # Weekday + date must agree, and the date must exist.
        wd_spans = []
        for m in _WD_DATE_RE.finditer(sentence):
            wd_spans.append(m.span())
            mon = _MONTHS[m.group("mon")[:3].lower()]
            day = int(m.group("day"))
            d = _resolve_year(mon, day, m.group("year"), ref)
            text = m.group(0)
            if d is None:
                add(ClaimResult(text, "date", "fail", "rule", "This date doesn't exist."))
                continue
            want = _WEEKDAYS[m.group("wd")[:3].lower()]
            if d.weekday() != want:
                add(ClaimResult(text, "weekday", "fail", "rule",
                                f"{d.strftime('%B')} {d.day}, {d.year} is a {d.strftime('%A')}, "
                                f"not a {list(_WEEKDAYS)[want].title()}day."))
                continue
            add(ClaimResult(text, "weekday", "pass", "rule", f"Weekday matches ({d.isoformat()})."))
            if d < ref and (_FUTURE_CUES.search(sentence) or _TIME_RE.search(sentence)):
                add(ClaimResult(sentence[:300], "past_event", "fail", "rule",
                                f"Presented as an upcoming event, but {d.isoformat()} has passed."))

        # Bare dates: must exist; with a time or future cue they must not have passed.
        for m in _DATE_RE.finditer(sentence):
            if any(a <= m.start() < b for a, b in wd_spans):
                continue
            mon = _MONTHS[m.group("mon")[:3].lower()]
            day = int(m.group("day"))
            d = _resolve_year(mon, day, m.group("year"), ref)
            if d is None:
                add(ClaimResult(m.group(0), "date", "fail", "rule", "This date doesn't exist."))
                continue
            if d < ref and (_FUTURE_CUES.search(sentence)
                            or (_TIME_RE.search(sentence) and not m.group("year"))):
                add(ClaimResult(sentence[:300], "past_event", "fail", "rule",
                                f"Presented as an upcoming event, but {d.isoformat()} has passed."))

    # Quotes must appear word for word in a source.
    for m in _QUOTE_RE.finditer(plain):
        q = m.group(1).strip()
        if len(q.split()) < 4:
            continue
        hit = _in_sources(q, sources)
        if hit:
            add(ClaimResult(f"“{q}”", "quote", "pass", "rule", "Found word for word.",
                            source_url=hit.url))
        else:
            add(ClaimResult(f"“{q}”", "quote", "fail", "rule",
                            "This quote isn't word for word in any source."))

    # Prices, amounts and percentages must appear in a source.
    for rx, kind in ((_MONEY_RE, "amount"), (_PERCENT_RE, "percent")):
        for m in rx.finditer(plain):
            raw = m.group(0)
            number = re.search(r"\d+(?:,\d{3})*(?:\.\d+)?", raw).group(0)
            hit = _number_in_sources(number, sources)
            if hit:
                add(ClaimResult(raw, kind, "pass", "rule", "Figure found in a source.", source_url=hit.url))
            else:
                add(ClaimResult(raw, kind, "fail", "rule", "This figure isn't in any source."))
    return out


# ---------------------------------------------------------------------------
# 3. Independent cross-check
# ---------------------------------------------------------------------------

CHECKER_SYSTEM = (
    "You are the fact-checker for TrueFans DISPATCH, a newsletter. You did not write the "
    "draft you are given and you have no stake in it. Your only job is to find every claim "
    "that a reader could check, and say whether the SOURCES support it. You know nothing "
    "except what the sources say: your own memory is not a source, even when you are sure. "
    "Reply with JSON only."
)

CHECKER_PROMPT = """SOURCES
{sources}

DRAFT
{draft}

List every checkable factual claim in the DRAFT: names of people, places, businesses and
works; who did or said what; dates, weekdays and times; prices, amounts and other numbers;
quotes; events and their details; descriptions of what a place or business is or does.
Skip opinions, advice, and general statements that don't claim a specific fact.

For each claim give:
- "claim": the claim, short, in the draft's words
- "kind": one of name, date, number, quote, event, other
- "verdict": "supported" if a source states it; "contradicted" if a source says otherwise;
  "unsupported" if no source states it (even if you believe it is true)
- "source": the source id, like "S2" (empty if unsupported)
- "evidence": the exact words from that source that support or contradict it, copied
  character for character (empty if unsupported)
- "note": one short sentence when the verdict isn't "supported"

Reply with only this JSON: {{"claims": [ ... ]}}"""


def _format_pack(sources: list[SourceDoc]) -> str:
    parts, total = [], 0
    for i, s in enumerate(sources, 1):
        body = (s.text or "")[:MAX_SOURCE_CHARS]
        if total + len(body) > MAX_PACK_CHARS:
            body = body[: max(0, MAX_PACK_CHARS - total)]
        total += len(body)
        parts.append(f"[S{i}] {s.title} {('(' + s.url + ')') if s.url else ''}\n{body}")
    return "\n\n".join(parts) if parts else "(no sources were provided)"


def _parse_json(text: str) -> Optional[dict]:
    if not text:
        return None
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except (ValueError, TypeError):
        return None


def crosscheck(content: str, sources: list[SourceDoc], config) -> list[ClaimResult]:
    """Ask a second model, independent of the writer, to check every claim."""
    from weeklyamp.content.generator import generate_draft_with_usage

    fc = getattr(config, "factcheck", None)
    model = (getattr(fc, "model", "") or "").strip() or config.ai.model
    prompt = CHECKER_PROMPT.format(sources=_format_pack(sources), draft=strip_html(content)[:20000])
    text, _model, _tokens = generate_draft_with_usage(
        prompt, config, max_tokens_override=getattr(fc, "max_tokens", 6000),
        system_prompt=CHECKER_SYSTEM, model_override=model,
    )
    data = _parse_json(text)
    if not data or not isinstance(data.get("claims"), list):
        return [ClaimResult("Independent check", "system", "fail", "crosscheck",
                            "The independent check didn't run or gave no readable answer, so "
                            "nothing in this section has been cross-checked. Re-check it.")]

    out: list[ClaimResult] = []
    for item in data["claims"]:
        if not isinstance(item, dict) or not item.get("claim"):
            continue
        verdict = str(item.get("verdict", "unsupported")).lower().strip()
        if verdict not in ("supported", "unsupported", "contradicted"):
            verdict = "unsupported"
        evidence = str(item.get("evidence", "") or "")
        sid = str(item.get("source", "") or "").strip().upper().lstrip("S")
        src = sources[int(sid) - 1] if sid.isdigit() and 0 < int(sid) <= len(sources) else None
        detail = str(item.get("note", "") or "")
        # Trust, but verify the checker: its evidence must really be in the source.
        if verdict in ("supported", "contradicted"):
            found = None
            if evidence.strip():
                found = _in_sources(evidence, [src] if src else sources) or _in_sources(evidence, sources)
            if not found:
                verdict = "unsupported"
                detail = "The checker's evidence isn't in the sources, so this counts as unverified."
            else:
                src = found
        out.append(ClaimResult(
            claim=str(item["claim"])[:500], kind=str(item.get("kind", "other"))[:20],
            verdict=verdict, method="crosscheck", detail=detail[:500],
            source_url=(src.url if src else ""), evidence=evidence[:500],
        ))
    if not out and strip_html(content).strip():
        # A non-empty section with no claims at all is suspicious; say so but don't block.
        out.append(ClaimResult("No checkable claims found", "system", "supported", "crosscheck",
                               "The checker found nothing to check in this section."))
    return out


# ---------------------------------------------------------------------------
# Source packs
# ---------------------------------------------------------------------------

def save_source_pack(repo, draft_id: int, sources: list[SourceDoc]) -> None:
    conn = repo._conn()
    for s in sources:
        conn.execute(
            "INSERT INTO draft_sources (draft_id, title, url, kind, source_text) VALUES (?, ?, ?, ?, ?)",
            (draft_id, s.title[:300], s.url[:1000], s.kind, s.text or ""),
        )
    conn.commit()
    conn.close()


def get_source_pack(repo, draft_id: int) -> list[SourceDoc]:
    conn = repo._conn()
    rows = conn.execute(
        "SELECT title, url, kind, source_text FROM draft_sources WHERE draft_id = ? ORDER BY id",
        (draft_id,),
    ).fetchall()
    conn.close()
    return [SourceDoc(r["title"], r["url"], r["source_text"], r["kind"]) for r in rows]


def cite_sources(repo, draft_id: int) -> list[dict]:
    """The sources to print under a section: the ones the writer was given."""
    return [{"title": s.title or s.url, "url": s.url, "author": ""}
            for s in get_source_pack(repo, draft_id) if s.url]


def pack_from_items(items: Iterable[dict], notes: str = "", ref_urls: str = "") -> list[SourceDoc]:
    """Build a source pack from research rows, editor notes and reference URLs."""
    pack = [SourceDoc(i.get("title") or i.get("url", ""), i.get("url", "") or "",
                      (i.get("full_text") or i.get("summary") or "")[:6000], "research")
            for i in items or []]
    for url in [u.strip() for u in (ref_urls or "").split("\n") if u.strip()]:
        try:
            f = fetch_reference(url)
        except Exception:
            f = None
        if f is not None:
            pack.append(f)
    if (notes or "").strip():
        pack.append(SourceDoc("Editor's notes for this section", "", notes, "notes"))
    return pack


ACCURACY_RULE = (
    "\n\nACCURACY RULE: use only facts that appear in the reference material above. "
    "Every name, date, weekday, time, price, number and quote must come from it, and "
    "quotes must be word for word. If something you'd like to say isn't there, leave "
    "it out. Every section is fact-checked against this material before it can be "
    "published, and anything not in it will be removed."
)


def check_new_draft(repo, config, draft_id: int, sources: list[SourceDoc], *,
                    author: str = "") -> Optional[CheckOutcome]:
    """Save a new draft's sources and fact-check it. Never raises: a failed
    check leaves the draft unchecked, and the gate blocks unchecked drafts."""
    try:
        save_source_pack(repo, draft_id, sources)
        return run_factcheck(repo, config, draft_id, trigger="draft", author=author)
    except Exception:
        logger.exception("fact-check of new draft %s failed", draft_id)
        return None


def fetch_reference(url: str) -> Optional[SourceDoc]:
    from weeklyamp.research.scraper import scrape_article_content

    art = scrape_article_content(url)
    if not art:
        return None
    text = art.full_text or art.summary or ""
    if not text.strip():
        return None
    return SourceDoc(art.title or url, url, text, "reference")


# ---------------------------------------------------------------------------
# Runs, the gate, sign-off
# ---------------------------------------------------------------------------

def _get_draft(repo, draft_id: int) -> Optional[dict]:
    conn = repo._conn()
    row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def run_factcheck(repo, config, draft_id: int, *, ref: Optional[date] = None,
                  sources: Optional[list[SourceDoc]] = None, use_ai: Optional[bool] = None,
                  trigger: str = "draft", author: str = "") -> CheckOutcome:
    """Check one draft and store the result. Returns the outcome.

    ``author`` marks content a named person wrote and signs (a guest column,
    an artist's submission, an editor's article): it is their own account,
    so the automatic tests run (dates, weekdays, past events) but there is
    no source pack to cross-check against.
    """
    draft = _get_draft(repo, draft_id)
    if not draft:
        raise ValueError(f"Draft {draft_id} not found")
    content = draft.get("content") or ""
    if sources is None:
        sources = get_source_pack(repo, draft_id)
    fc = getattr(config, "factcheck", None)
    if use_ai is None:
        use_ai = bool(getattr(fc, "ai_check", True))

    if not author:
        # A re-check of a signed piece stays a re-check of a signed piece.
        conn = repo._conn()
        row = conn.execute(
            "SELECT trigger FROM factcheck_runs WHERE draft_id = ? AND trigger LIKE 'author:%' "
            "ORDER BY id DESC LIMIT 1", (draft_id,),
        ).fetchone()
        conn.close()
        if row:
            author = row["trigger"].split(":", 1)[1]
    claims = rule_checks(content, sources, ref) if not author else \
        [c for c in rule_checks(content, sources, ref) if c.kind in ("date", "weekday", "past_event")]
    if author:
        claims.append(ClaimResult(f"Written by {author}", "system", "pass", "rule",
                                  "Their own signed account. Dates and events were checked; "
                                  "other facts are theirs."))
    elif use_ai:
        try:
            claims += crosscheck(content, sources, config)
        except Exception as exc:  # fail closed
            logger.exception("crosscheck failed for draft %s", draft_id)
            claims.append(ClaimResult("Independent check", "system", "fail", "crosscheck",
                                      f"The independent check failed ({exc.__class__.__name__}). Re-check it."))
    else:
        claims.append(ClaimResult("Independent check", "system", "fail", "crosscheck",
                                  "The independent check is switched off, so this section hasn't been "
                                  "cross-checked. A person must confirm it."))

    # Carry forward a person's earlier sign-off on the same claim text.
    confirmed = _confirmed_claims(repo, draft_id)
    status = "passed"
    conn = repo._conn()
    cur = conn.execute(
        "INSERT INTO factcheck_runs (draft_id, content_hash, status, trigger, source_count) "
        "VALUES (?, ?, ?, ?, ?)",
        (draft_id, content_hash(content), "passed", (f"author:{author}" if author else trigger)[:200],
         len(sources)),
    )
    run_id = cur.lastrowid
    for c in claims:
        resolved = 1 if (c.blocking and (c.kind, c.claim) in confirmed) else 0
        res_by, res_note = confirmed.get((c.kind, c.claim), ("", "")) if resolved else ("", "")
        if c.blocking and not resolved:
            status = "blocked"
        conn.execute(
            "INSERT INTO claim_checks (run_id, draft_id, claim, kind, verdict, method, detail, "
            "source_url, evidence, resolved, resolution, resolved_by, resolution_note) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, draft_id, c.claim, c.kind, c.verdict, c.method, c.detail, c.source_url,
             c.evidence, resolved, "confirmed" if resolved else "", res_by, res_note),
        )
    conn.execute("UPDATE factcheck_runs SET status = ? WHERE id = ?", (status, run_id))
    conn.commit()
    conn.close()
    return CheckOutcome(draft_id, run_id, status, claims)


def _confirmed_claims(repo, draft_id: int) -> dict:
    conn = repo._conn()
    rows = conn.execute(
        "SELECT kind, claim, resolved_by, resolution_note FROM claim_checks "
        "WHERE draft_id = ? AND resolution = 'confirmed'", (draft_id,),
    ).fetchall()
    conn.close()
    return {(r["kind"], r["claim"]): (r["resolved_by"], r["resolution_note"]) for r in rows}


def latest_run(repo, draft_id: int) -> Optional[dict]:
    conn = repo._conn()
    row = conn.execute(
        "SELECT * FROM factcheck_runs WHERE draft_id = ? ORDER BY id DESC LIMIT 1", (draft_id,),
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def claims_for_run(repo, run_id: int) -> list[dict]:
    conn = repo._conn()
    rows = conn.execute("SELECT * FROM claim_checks WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def report_for_draft(repo, draft: Optional[dict]) -> dict:
    """Everything the review card needs to show the claim report."""
    if not draft:
        return {"state": "none", "claims": [], "blockers": [], "stale": False}
    run = latest_run(repo, draft["id"])
    if not run:
        return {"state": "unchecked", "claims": [], "blockers": [], "stale": False, "run": None}
    claims = claims_for_run(repo, run["id"])
    stale = run["content_hash"] != content_hash(draft.get("content") or "")
    blockers = [c for c in claims if c["verdict"] in BLOCKING and not c["resolved"]]
    state = "stale" if stale else ("blocked" if blockers else "passed")
    return {"state": state, "claims": claims, "blockers": blockers, "stale": stale, "run": run}


def draft_gate(repo, draft: dict) -> list[str]:
    """Reasons this draft can't be approved or sent. Empty list = clear."""
    rep = report_for_draft(repo, draft)
    slug = draft.get("section_slug", "")
    if rep["state"] == "unchecked":
        return [f"{slug}: hasn't been fact-checked yet."]
    if rep["state"] == "stale":
        return [f"{slug}: edited since its fact-check. Re-check it."]
    return [f"{slug}: {c['claim'][:120]} ({c['detail'] or c['verdict']})" for c in rep["blockers"]]


def enforcing(config) -> bool:
    return bool(getattr(getattr(config, "factcheck", None), "enforce", True))


def issue_gate(repo, issue_id: int, config=None) -> list[str]:
    """Reasons this issue can't be assembled or sent. Empty list = clear."""
    if config is not None and not enforcing(config):
        return []
    reasons: list[str] = []
    for d in repo.get_drafts_for_issue(issue_id):
        if d.get("status") == "rejected":
            continue
        reasons += draft_gate(repo, d)
    return reasons


def resolve_claim(repo, claim_id: int, *, by: str, note: str) -> dict:
    """A person confirms a flagged claim and says how they verified it."""
    note = (note or "").strip()
    if len(note) < 8:
        raise ValueError("Say how you verified it (a source, a call, a document).")
    conn = repo._conn()
    row = conn.execute("SELECT * FROM claim_checks WHERE id = ?", (claim_id,)).fetchone()
    if not row:
        conn.close()
        raise ValueError("Claim not found")
    conn.execute(
        "UPDATE claim_checks SET resolved = 1, resolution = 'confirmed', resolved_by = ?, "
        "resolution_note = ?, resolved_at = CURRENT_TIMESTAMP WHERE id = ?",
        (by, note[:1000], claim_id),
    )
    run_id = row["run_id"]
    left = conn.execute(
        "SELECT COUNT(*) AS n FROM claim_checks WHERE run_id = ? AND resolved = 0 "
        "AND verdict IN ('fail', 'unsupported', 'contradicted')", (run_id,),
    ).fetchone()["n"]
    if not left:
        conn.execute("UPDATE factcheck_runs SET status = 'passed' WHERE id = ?", (run_id,))
    conn.commit()
    conn.close()
    return dict(row)


# ---------------------------------------------------------------------------
# 5. Remove unverified claims, and record them as gaps
# ---------------------------------------------------------------------------

REMOVE_PROMPT = """Below is a newsletter section and a list of claims in it that could not be
verified. Rewrite the section so that none of those claims remain. Remove the sentence or
the part of it that makes each claim; don't replace it with anything new, don't add any new
facts, names, dates or numbers, and change nothing else. Keep the same HTML formatting.
Return only the rewritten section.

CLAIMS TO REMOVE
{claims}

SECTION
{content}"""


def remove_unverified(repo, config, draft_id: int) -> CheckOutcome:
    from weeklyamp.content.generator import generate_draft_with_usage

    draft = _get_draft(repo, draft_id)
    rep = report_for_draft(repo, draft)
    blockers = [c for c in rep["blockers"] if c["kind"] != "system"]
    if not blockers:
        return run_factcheck(repo, config, draft_id, trigger="remove")
    listing = "\n".join(f"- {c['claim']}" for c in blockers)
    new, _m, _t = generate_draft_with_usage(
        REMOVE_PROMPT.format(claims=listing, content=draft["content"]), config,
        max_tokens_override=4000,
    )
    if not (new or "").strip():
        raise RuntimeError("The rewrite returned nothing; the draft was left as it was.")
    repo.update_draft_content(draft_id, new)
    conn = repo._conn()
    for c in blockers:
        conn.execute(
            "INSERT INTO verification_gaps (issue_id, draft_id, section_slug, claim, reason) "
            "VALUES (?, ?, ?, ?, ?)",
            (draft["issue_id"], draft_id, draft["section_slug"], c["claim"],
             c["detail"] or "Not in our sources."),
        )
    conn.commit()
    conn.close()
    return run_factcheck(repo, config, draft_id, trigger="remove")


def gaps_for_issue(repo, issue_id: int) -> list[dict]:
    conn = repo._conn()
    rows = conn.execute(
        "SELECT * FROM verification_gaps WHERE issue_id = ? ORDER BY id", (issue_id,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def gaps_html(gaps: list[dict]) -> str:
    """The "What we couldn't verify" box printed at the end of an issue."""
    import html as _h

    if not gaps:
        return ""
    items = "".join(f"<li>{_h.escape(g['claim'])}</li>" for g in gaps[:20])
    return ("<h3>What we couldn't verify</h3>"
            "<p>We took these out because we couldn't confirm them from a source. If you can, "
            "reply to this email and we'll run the correction.</p>"
            f"<ul>{items}</ul>")


# ---------------------------------------------------------------------------
# 6. Pre-send re-check
# ---------------------------------------------------------------------------

def presend_recheck(repo, config, issue_id: int, *, refetch: bool = True) -> list[str]:
    """Re-check every section against today's date and freshly fetched sources.

    Returns blocking reasons; empty means the issue may go out. Runs a new
    fact-check for each section, so the result is stored like any other run.
    """
    reasons: list[str] = []
    today = date.today()
    for d in repo.get_drafts_for_issue(issue_id):
        if d.get("status") == "rejected":
            continue
        sources = get_source_pack(repo, d["id"])
        if refetch:
            fresh: list[SourceDoc] = []
            for s in sources:
                if s.kind == "reference" and s.url:
                    try:
                        f = fetch_reference(s.url)
                    except Exception:
                        f = None
                    if f is not None:
                        fresh.append(f)
                        continue
                fresh.append(s)
            sources = fresh
        out = run_factcheck(repo, config, d["id"], ref=today, sources=sources, trigger="presend")
        reasons += [f"{d['section_slug']}: {c.claim[:120]} ({c.detail or c.verdict})"
                    for c in out.blockers
                    if (c.kind, c.claim) not in _confirmed_claims(repo, d["id"])]
    return reasons


# ---------------------------------------------------------------------------
# 7. Corrections log
# ---------------------------------------------------------------------------

def log_correction(repo, *, issue_id: Optional[int], section_slug: str, what_was_wrong: str,
                   correction: str, reported_by: str = "", caught_by: str = "reader") -> int:
    conn = repo._conn()
    cur = conn.execute(
        "INSERT INTO corrections (issue_id, section_slug, what_was_wrong, correction, reported_by, caught_by) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (issue_id, section_slug, what_was_wrong, correction, reported_by, caught_by),
    )
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def list_corrections(repo, limit: int = 100) -> list[dict]:
    conn = repo._conn()
    rows = conn.execute("SELECT * FROM corrections ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def accuracy_stats(repo) -> dict:
    """How well the checks are working: blocks caught vs errors that reached readers."""
    conn = repo._conn()
    def one(sql: str) -> int:
        row = conn.execute(sql).fetchone()
        return int(row["n"] or 0) if row else 0
    stats = {
        "runs": one("SELECT COUNT(*) AS n FROM factcheck_runs"),
        "claims_checked": one("SELECT COUNT(*) AS n FROM claim_checks"),
        "claims_blocked": one("SELECT COUNT(*) AS n FROM claim_checks WHERE verdict IN ('fail','unsupported','contradicted')"),
        "confirmed_by_person": one("SELECT COUNT(*) AS n FROM claim_checks WHERE resolution = 'confirmed'"),
        "removed_as_gaps": one("SELECT COUNT(*) AS n FROM verification_gaps"),
        "reader_corrections": one("SELECT COUNT(*) AS n FROM corrections"),
    }
    conn.close()
    return stats
