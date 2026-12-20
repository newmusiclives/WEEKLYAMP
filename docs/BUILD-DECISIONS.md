# Build decisions

Companion to `docs/BUILD.md`. What Paul has decided, and what was chosen while building.

## Paul's answers (2026-12-20)

1. `interactive_blocks` starts off.
2. `referrals` off for now.
3. Hide the AMP desk behind its flag. Archive its drafts, never delete them.
4. This Weekend replaces the Fan Edition. The Setlist replaces the Artist Edition.
5. A reader with no city edition can subscribe to the core Magazine.
6. Paul signs the Magazine.
7. Monthly license fees stay alongside the 70/30 split. There are no licensees yet.
8. Breaking alerts: undecided. Front Row is off for now.
9. The Single Daily Action is an add-on to the Artist Edition: short, every day, in the inbox by 9am in the reader's own time zone.

## Chosen while building (change any of these)

- Sending starts at 7am reader time, and nothing starts after 9am (`daily_action.send_hour`, `deliver_by_hour`). Readers with no known time zone get US Eastern.
- The time zone comes from the reader's browser at sign-up. They can change it in preferences.
- It sends all seven days. Drafts build a week ahead, so a week can be approved in one sitting. Unapproved days do not send.
- It sits outside the weekly cap and the 12-hour gap, because readers ask for it separately.
- Every email has its own "stop only the daily action" link, separate from unsubscribe.
- The `daily_action` flag is the switch. `enabled` in `default.yaml` stays false.

## Before switching on `daily_action`

- Background workers on (`WEEKLYAMP_WORKERS_ENABLED`) and email sending set up.
- Approve the first week on the Daily Action page.
- Two places still say "every weekday": the daily-action edition description in the database, and the sponsor audience line in `content/sponsor_rates.py`.

## Deploy notes for Phase 0

- Migration v61 adds one table (`daily_action_sends`). The migration says how to reverse it.
- New flags arrive off by themselves. `referrals` is on in production and needs switching off by hand.
- `amp_magazine` stays on until Phase 1. Switching it off also closes the AMP area to the team member whose login is AMP only.
