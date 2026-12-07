# The TrueFans AMP, written by DISPATCH

DISPATCH writes the weekly AMP Magazine issue in Paul's voice, in the AMP's own format, and holds it for approval. Nothing is sent without a click.

**Status (2026-12-07):** built, tested, and kept ready for 2027. Not switched on: `amp.enabled` and `amp.auto_draft` are both off, and no issue has been sent. The admin **Dashboard** has an AMP card linking to the desk (`/admin/amp`) and showing whether each delivery option is set up. Both delivery options are kept on purpose, so they can be compared before deciding.

## To switch it on in 2027

1. Generate a test issue on `/admin/amp` and review it.
2. Pick a delivery path (or keep both):
   - **Option A, Beehiiv draft:** set `BEEHIIV_API_KEY` in the server env (Beehiiv → Settings → API; needs a plan with API post creation).
   - **Option B, DISPATCH send:** turn on email (`email.enabled` + SMTP/GHL creds), set `amp.enabled: true`, and create an `amp` edition with the AMP subscribers.
3. When happy, set `amp.auto_draft: true` so Monday's draft is waiting for you.

## Reference sample

`docs/amp_samples/issue-172-commitment/` is the first live issue (theme "Commitment", Joni Mitchell as Greatest), written 2026-12-07: both renders, the plain text, and the plan, sections and remaining flags in `issue.json`. The Greatest section was rewritten once under the "memory is not a source" rule (flags 15 → 5) and one wording fix was made by hand. Cost: about $8.70 including the rewrite.

## The weekly loop

1. **Monday:** open `/admin/amp`, set the send date (it defaults to the coming Wednesday), and optionally a theme, partner and per-section notes. Click **Research & write the issue**. It takes several minutes; the page refreshes itself.
   - Or set `amp.auto_draft: true` to have the scheduler start the next issue every `draft_weekday` at `draft_hour`.
2. **Review:** the issue page shows both renders side by side and, for each section, its flags:
   - **mechanical:** a link that wasn't found during research, a quotation that isn't word for word in a fetched page, a banned phrase from Paul's voice guide, the old 80/20 split, CONNECT called a "tip", a length outside the usual range.
   - **fact-check:** a second model pass that compares every name, date, number and claim with the pages the writer fetched.
   - Fix things with **Edit this section** (re-runs the mechanical checks) or **Rewrite this section**.
3. **Approve**, then deliver by either path:
   - **Push to Beehiiv as draft:** creates the post in the AMP publication as a draft. Review it and send from Beehiiv as usual. Needs `BEEHIIV_API_KEY` in the env and a Beehiiv plan with API post creation (Pro or Enterprise).
   - **Send via DISPATCH:** sends the DISPATCH render to subscribers of the `amp` edition. Needs `amp.enabled: true`, working email, and an `amp` edition with subscribers. **Send DISPATCH test** sends to the addresses you type.

## How an issue is made

`src/weeklyamp/content/amp_magazine.py`:

| Step | Call | Tools |
|---|---|---|
| Plan: theme, subjects, sources | 1 | web search |
| Write each of 5 sections | 5 | web search + web fetch (not the P.S.) |
| Fact-check each sourced section | 4 | none: reads the fetched pages |

The partner block is copied verbatim from the archive (latest wording of each partner) and rotates through `amp.partner_rotation`, or the 8 most recent partners if that's empty.

Model: `amp.model` (default `claude-opus-5-5`, effort `high`). A server-side refusal fallback is on (`amp.refusal_fallbacks`). Cost per issue shows on the desk; the first live run (Issue 172) came to about $7.

## The style pack

`src/weeklyamp/content/amp_style_pack.json` is built from the AMP archive in PKS-GROW-OS:

```
python3 scripts/build_amp_style_pack.py
```

It holds the section structure examples, Paul's own P.S. pieces (the voice reference), the partner blocks, Paul's voice guide and confirmed stories, and everything already covered (Greatest artists, Recommends, Features, opening-quote speakers) so new issues don't repeat it. Rebuild it after the Thursday AMP sync, then commit and deploy. It lives in the package because `.dockerignore` drops `data/` and `*.md`.

## Settings (`config/default.yaml` → `amp:`)

`enabled`, `model`, `effort`, `verify_effort`, `spelling` (`us`), `send_weekday`, `auto_draft`, `draft_weekday`, `draft_hour`, `check_links`, `logo_url`, `signature_url`, `facebook_group_url`, `playlist_url`, `edition_slug`, `test_recipients`, `partner_rotation`, `beehiiv_publication_id`. Env: `BEEHIIV_API_KEY`, `WEEKLYAMP_AMP_MODEL`.
