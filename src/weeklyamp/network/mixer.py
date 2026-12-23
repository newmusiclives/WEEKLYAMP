"""Which items each reader gets, in which send, on which day.

Pure functions over plain dicts: no database and no clock of their own, so the
send run, the admin preview and the tests all get the same answer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from weeklyamp.network import cadence
from weeklyamp.network.editions import EDITIONS, item_limit

# Who keeps their slot first when a reader is over their weekly cap.
HOME, ARTIST_LETTER, VENUE_LETTER, ADDED, EXTRA = 0, 1, 2, 3, 4      # EXTRA: a cadence's Replay or Story


@dataclass
class Slot:
    key: str                      # e.g. magazine:2026-12-23, letter-7:2026-12-25
    edition: str                  # edition slug, or "letter"
    when: datetime                # reader's local time
    limit: int
    priority: int
    letter: Optional[dict] = None
    lead: int = 0                 # the item the editor chose to lead with
    beat: str = ""                # set when the edition sends three times a week (network/cadence.py)


@dataclass
class Pick:
    item: dict
    score: int
    reasons: list[str]
    extras: list[dict] = field(default_factory=list)   # same story, one card
    teaser: bool = False

    @property
    def ids(self) -> list[int]:
        return [self.item["id"], *(e["id"] for e in self.extras)]


@dataclass
class Send:
    slot: Slot
    when: datetime
    parts: list[tuple[Slot, list[Pick]]]               # one per source merged in
    folded: list[Pick] = field(default_factory=list)   # "From your follows"

    @property
    def priority(self) -> int:
        return min(s.priority for s, _ in self.parts)

    def picks(self) -> list[Pick]:
        return [p for _, ps in self.parts for p in ps] + self.folded


@dataclass
class Plan:
    sends: list[Send]
    skipped: list[str] = field(default_factory=list)   # why a slot is not going out
    dropped_for_cap: int = 0


# ---- item helpers ----

def tags(item: dict) -> set[str]:
    return ({f"artist:{a}" for a in item["artists"]}
            | {f"genre:{g.lower()}" for g in item["genre_list"]}
            | ({f"venue:{item['venue_id']}"} if item["venue_id"] else set()))


def is_local(item: dict, city: str) -> bool:
    return item["scope"] == "local" and bool(city) and item["city"] == city


# ---- matching ----

def blocked(item: dict, reader: dict, slot: Slot) -> str:
    """Why a hard filter rejects this item, or '' if it passes them all."""
    if item["status"] not in ("approved", "live") or not item["rights_ok"]:
        return "not approved"
    if item["scope"] in ("local", "regional") and item["city"] != reader["city"] and not slot.letter:
        return "another city"
    sends_on = slot.when.replace(tzinfo=None).isoformat()
    if item["expiry"] and item["expiry"] <= sends_on:
        return "expired"
    if item["type"] == "show" and item["event_start"] and item["event_start"] <= sends_on:
        return "show is over"
    monday = (slot.when + timedelta(days=7 - slot.when.weekday())).date().isoformat()
    if slot.edition == "fan" and item["type"] == "show" and item["event_start"] >= monday:
        return "not this weekend"
    if item["id"] in reader["seen"]:
        return "already sent"
    hold = reader.get("pro_hold_days")         # set only while Industry Pro is on, for readers without it
    if hold and not slot.letter and item["type"] == "opportunity":
        cutoff = (slot.when.astimezone(timezone.utc) - timedelta(days=hold)).strftime("%Y-%m-%d %H:%M:%S")
        if str(item.get("created_at") or "")[:19].replace("T", " ") > cutoff:
            return "Industry Pro early access"
    if slot.letter:
        want = slot.letter["ref"]
        mine = want in item["artists"] if slot.letter["kind"] == "artist" else want == item["venue_id"]
        return "" if mine else "not theirs"
    if slot.beat and not cadence.fits(item, slot.beat):
        return "kept for another day"
    edition = EDITIONS[slot.edition]
    if edition.brand == "general":
        # The General DISPATCH: its own readers' stories, actions and offers, plus live music
        # near the reader in the next five weeks, never the music editions' stories.
        if item["type"] == "show":
            if not is_local(item, reader["city"]):
                return "another city"
            if item["event_start"] and item["event_start"] >= (slot.when + timedelta(days=35)).replace(tzinfo=None).isoformat():
                return "too far ahead"
            return ""
        if item["type"] not in ("story", "action", "offer", "opportunity", "venue news"):
            return "wrong type"
        return "" if edition.audience & set(item["audience_list"]) else "another audience"
    if item["type"] == "offer":
        return "wrong type"
    if (slot.edition == "artist") != (item["type"] == "action"):
        return "wrong type"
    if slot.edition == "fan" and item["type"] not in ("show", "release", "story"):
        return "wrong type"
    follows = reader["follows"]
    if not (edition.audience & set(item["audience_list"])
            or follows["artist"] & set(item["artists"]) or item["venue_id"] in follows["venue"]):
        return "another audience"
    return ""


def score(item: dict, reader: dict, slot: Slot, s: dict) -> tuple[int, list[str]]:
    """Points and the reasons for them. No reasons means no relevance link."""
    total, why = 0, []

    def add(points: str, reason: str) -> None:
        nonlocal total
        total += int(s[points])
        why.append(reason)

    follows = reader["follows"]
    if slot.letter:
        why.append("their own letter")
    if follows["artist"] & set(item["artists"]):
        add("points_follow_artist", "follows the artist")
    if item["venue_id"] and item["venue_id"] in follows["venue"]:
        add("points_follow_venue", "follows the venue")
    if follows["genre"] & {g.lower() for g in item["genre_list"]}:
        add("points_follow_genre", "follows the genre")
    if item["core_pick"]:
        if slot.edition == reader["home_edition"]:
            add("points_core_pick", "core pick")
        elif not slot.letter:
            why.append("core pick")
    if not why and EDITIONS.get(slot.edition) and EDITIONS[slot.edition].brand == "general" and is_local(item, reader["city"]):
        add("points_follow_genre", "in your town")       # the General DISPATCH reader's town is their follow
    if not why:
        return 0, []
    if item["type"] == "show" and item["event_start"]:
        starts = datetime.fromisoformat(item["event_start"])
        if timedelta(0) < starts - slot.when.replace(tzinfo=None) <= timedelta(hours=72):
            add("points_show_soon", "on within 72 hours")
    liked = tags(item) & reader["affinity"]
    if liked:
        add("points_affinity", "clicked something like it")
    if item["featured"]:
        add("points_featured", "featured this week")
    if item["id"] in reader["teased"]:
        add("points_teased", "already teased")
    if tags(item) & reader["less_like"]:
        total -= 2 * int(s["points_affinity"])
        why.append("asked for less like this")
    return total, why


# ---- filling one send ----

def _fill(picks: list[Pick], slot: Slot, reader: dict, s: dict) -> tuple[list[Pick], list[Pick]]:
    """Choose what goes in: (chosen, left over). ``picks`` is best first."""
    chosen: list[Pick] = []
    rest: list[Pick] = []
    by_cluster: dict[str, Pick] = {}
    per_artist: dict[str, int] = {}
    city_rule = not slot.letter and reader["city_live"] and slot.edition in ("fan", "magazine", "gd-town", "gd-business")
    local_goal = -(-slot.limit * int(s["local_share_pct"]) // 100)
    local_ready = sum(is_local(p.item, reader["city"]) for p in picks) >= local_goal
    max_national = slot.limit - local_goal if city_rule and local_ready else slot.limit
    # The Magazine is national with a local section: local gets its share, not the whole issue.
    others = sum(not is_local(p.item, reader["city"]) for p in picks)
    max_local = slot.limit - min(others, slot.limit - local_goal) if city_rule and slot.edition in ("magazine", "gd-business") else slot.limit
    picks = sorted(picks, key=lambda p: p.item["id"] != slot.lead)      # the lead always runs; the rest keep their order

    national = locals_ = teasers = 0
    for p in picks:
        item = p.item
        cluster = item["cluster_id"]
        if cluster and cluster in by_cluster:
            by_cluster[cluster].extras.append(item)
            continue
        if item["paid_only"] and not reader["paid"]:
            if teasers or not s.get("paid_on"):
                rest.append(p)
                continue
            p.teaser = True
            teasers += 1
        local = is_local(item, reader["city"])
        too_many = not slot.letter and any(
            per_artist.get(a, 0) >= int(s["max_per_artist"]) for a in item["artists"])
        if len(chosen) >= slot.limit or too_many or (locals_ >= max_local if local else national >= max_national):
            rest.append(p)
            continue
        chosen.append(p)
        national += not local
        locals_ += local
        for a in item["artists"]:
            per_artist[a] = per_artist.get(a, 0) + 1
        if cluster:
            by_cluster[cluster] = p
    return chosen, rest


def setlist_order(picks: list[Pick]) -> list[Pick]:
    """Opener a quick win, the big task in the middle, the closer brings in fans or money."""
    if len(picks) < 3:
        return picks
    left = list(picks)
    closer = next((p for p in left if "closer" in {g.lower() for g in p.item["genre_list"]}), left[-1])
    left.remove(closer)
    opener = min(left, key=lambda p: p.item["effort_minutes"] or 99)
    left.remove(opener)
    big = max(left, key=lambda p: p.item["effort_minutes"] or 0)
    left.remove(big)
    middle = left[:len(left) // 2] + [big] + left[len(left) // 2:]
    return [opener, *middle, closer]


# ---- the week ----

def _order(p: Pick, exposure: dict) -> tuple:
    """Best first; ties to the newer item, then to the less-seen artist."""
    item = p.item
    return (-p.score, _neg(str(item["created_at"])),
            min((exposure.get(a, 0) for a in item["artists"]), default=0), item["id"])


def _neg(text: str) -> tuple:
    return tuple(-ord(c) for c in text[:19])


def plan(reader: dict, items: list[dict], slots: list[Slot], settings: dict,
         *, exposure: Optional[dict] = None) -> Plan:
    """Plan a reader's remaining sends this week.

    ``slots`` are the sends still to come. ``reader["sends_this_week"]`` and
    ``reader["last_sent"]`` carry what already went out.
    """
    exposure = exposure or {}
    out = Plan([])
    slots = sorted(slots, key=lambda x: x.when)

    # A quiet day moves the send to the next day the reader allows.
    quiet = reader["quiet_days"]
    if len(quiet) < 7:
        for slot in slots:
            while slot.when.weekday() in quiet:
                slot.when += timedelta(days=1)

    # One item, one place: every slot it qualifies for, best score first.
    # A letter wins a tie, because that artist's news belongs in their letter.
    options: dict[int, list[tuple[Slot, Pick]]] = {}
    for item in items:
        for slot in slots:
            if blocked(item, reader, slot):
                continue
            points, why = score(item, reader, slot, settings)
            if why:
                options.setdefault(item["id"], []).append((slot, Pick(item, points, why)))
        if item["id"] in options:
            options[item["id"]].sort(key=lambda o: (
                o[0].lead != item["id"], -o[1].score, o[0].letter is None, o[0].priority, o[0].when))

    live = list(slots)
    filled: dict[str, list[Pick]] = {}
    while True:
        queue: dict[str, list[Pick]] = {x.key: [] for x in live}
        keys = set(queue)
        tried: dict[int, int] = {}
        for item_id, opts in options.items():
            for n, (slot, pick) in enumerate(opts):
                if slot.key in keys:
                    queue[slot.key].append(pick)
                    tried[item_id] = n
                    break
        # Fill in date order; what does not fit tries its next-best later slot.
        filled = {}
        for slot in live:
            waiting = sorted(queue[slot.key], key=lambda p: _order(p, exposure))
            for p in waiting:
                p.extras, p.teaser = [], False
            chosen, rest = _fill(waiting, slot, reader, settings)
            filled[slot.key] = chosen
            for p in rest:
                opts = options[p.item["id"]]
                for nxt, np in opts[tried[p.item["id"]] + 1:]:
                    if nxt.key in keys and nxt.when > slot.when:
                        queue[nxt.key].append(np)
                        tried[p.item["id"]] = opts.index((nxt, np))
                        break
        # Too thin to send: drop the thinnest slot and share its items out again.
        thin = []
        for slot in live:
            need = 1 if slot.letter or cadence.is_short(slot.beat) else (item_limit(EDITIONS["artist"], settings)
                                          if slot.edition == "artist" else int(settings["min_items"]))
            if len(filled[slot.key]) < need:
                thin.append((len(filled[slot.key]), slot, need))
        if not thin:
            break
        count, slot, need = min(thin, key=lambda t: (t[0], t[1].when))
        out.skipped.append(f"{slot.key}: {count} of the {need} items it needs")
        live = [x for x in live if x.key != slot.key]

    # Same day, one email.
    sends: list[Send] = []
    for slot in live:
        picks = filled[slot.key]
        if slot.edition == "artist":
            picks = setlist_order(picks)
        same = next((x for x in sends if x.when.date() == slot.when.date()), None)
        if same:
            same.parts.append((slot, picks))
            same.parts.sort(key=lambda part: part[0].priority)
            same.slot = same.parts[0][0]
        else:
            sends.append(Send(slot, slot.when, [(slot, picks)]))

    # Over the cap: the most important keep their slot, the rest fold into the
    # home issue, or wait for next week if home has gone or is not going out.
    room = max(0, int(reader["weekly_cap"]) - int(reader["sends_this_week"]))
    keep = sorted(sends, key=lambda x: (x.priority, x.when))[:room]
    home = next((x for x in keep if x.priority == HOME), None)
    for extra in sends:
        if extra in keep:
            continue
        for slot, picks in extra.parts:
            if cadence.is_short(slot.beat):
                continue                    # unread, so it keeps for another week
            for p in picks:
                expires = p.item["expiry"] or p.item["event_start"] if p.item["type"] == "show" else p.item["expiry"]
                alive = home and (not expires or expires > home.when.replace(tzinfo=None).isoformat())
                if alive and slot.edition != "artist":
                    home.folded.append(p)
                else:
                    out.dropped_for_cap += 1
        out.skipped.append(f"{extra.slot.key}: over the weekly cap")

    # Never two emails within twelve hours.
    gap = timedelta(hours=int(settings["min_gap_hours"]))
    last = reader["last_sent"]
    for send in sorted(keep, key=lambda x: x.when):
        if last and send.when - last < gap:
            send.when = last + gap
        last = send.when
        out.sends.append(send)
    return out
