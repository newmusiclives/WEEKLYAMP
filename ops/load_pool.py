"""Copy the preview's real, sourced stories into a DISPATCH pool.

The stories live in ops/preview_content/*.md, which never ship to the server
(.dockerignore leaves out *.md). So this runs in two halves joined by a pipe:

    # on your Mac: pack the stories, send them, load them on the server (a dry run first)
    python3 ops/load_pool.py --pack | ssh root@89.167.23.152 \
        'cd /opt/dispatch/app/ops/hetzner && docker compose -p dispatch exec -T web python ops/load_pool.py --load'
    # the same with --apply at the end writes them

Only the 40 stories in ops/preview.py's STORIES come across: 36 with their
sources, and 4 of the editor's own advice pieces that state no outside facts. Each is an
approved core pick that keeps for 60 days. Nothing invented in the preview
(readers, sponsors, sample bands and rooms, numbers) is included. Loading twice
changes nothing: the pool merges a story it already has.

--load reads the database the app itself uses (DATABASE_URL on the server).
--db PATH points it at a SQLite file instead, for a trial run on a copy.
"""

import json
import os
import pathlib
import sys
from datetime import date, timedelta

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))


def pack() -> list[dict]:
    import ast
    src = (ROOT / "ops" / "preview.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    names = next(ast.literal_eval(n.value) for n in tree.body
                 if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "STORIES")
    out = []
    for name in names:
        head, body = (ROOT / "ops" / "preview_content" / f"{name}.md").read_text(encoding="utf-8").split("\n\n", 1)
        f = dict(line.split(": ", 1) for line in head.splitlines())
        links = {k: f.pop(k) for k in ("support", "listen", "act") if k in f}
        out.append({**f, "body": body.strip(), "links": links, "scope": "local" if f.get("city") else "national"})
    return out


OWN = "the editor's own piece, no outside facts"


def load(stories: list[dict], apply: bool, db: str = "") -> None:
    from weeklyamp.network import pool
    from weeklyamp.network.editions import one
    if db:
        from weeklyamp.db.repository import Repository
        repo = Repository(db)
    else:
        from weeklyamp.web.deps import get_repo
        repo = get_repo()
    far = (date.today() + timedelta(days=60)).isoformat()
    added = have = 0
    for s in stories:
        raw = {"rights_ok": 1, "audience": "fan,artist,industry,venue", "expiry": far, "core_pick": 1, **s}
        key = pool.normalize(raw, "staff")["dedupe_key"]
        old = one(repo, "SELECT id, status FROM pool_items WHERE dedupe_key = ?", (key,))
        if old:
            have += 1
            print(f"  already there ({old['status']}): {s['title']}")
            continue
        added += 1
        print(f"  {'ADD' if apply else 'would add'} [{s.get('audience', '')}] {s['title']}  — {s.get('source_name') or OWN}")
        if apply:
            i, _ = pool.add_item(repo, raw, "staff")
            why = pool.approve(repo, i)
            if why:
                print(f"    not approved: {why}")
    print(f"\n{added} {'added' if apply else 'to add'}, {have} already in the pool."
          + ("" if apply else "  Dry run: nothing written. Add --apply to write."))


if __name__ == "__main__":
    args = sys.argv[1:]
    if "--pack" in args:
        json.dump(pack(), sys.stdout)
    elif "--load" in args:
        db = args[args.index("--db") + 1] if "--db" in args else ""
        load(json.load(sys.stdin), "--apply" in args, db)
    else:
        print(__doc__)
