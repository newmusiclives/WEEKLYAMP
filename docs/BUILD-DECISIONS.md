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

## Phases 1 to 6 (2026-12-20)

Built behind flags in `src/weeklyamp/network/`, with screens at `/admin/network` and `/admin/city`. With every flag off the site is unchanged. `python3 ops/preview.py` opens all of it on this computer with sample data.

Flags and what they need:

- `new_schedule` switches the public site to the new one. Sending needs `mixer` as well.
- `local_pool` opens city pages. `artist_letters` and `venue_whats_on` open owners' pages.
- `network_sponsors` allows regional and national bookings. Local ones need no flag.
- `paid_front_row` and `paid_industry_pro` show the upgrade, but charge nothing until Stripe's keys are set.
- `amp_magazine` was turned off on the live site on December 20, 2026, and is off in the preview. Its two drafts are kept. With it off, AMP also goes from Team Members, and nobody loses their AMP access. Turn it off when `new_schedule` goes on; that also closes the AMP area to the team member whose login is AMP only.

Chosen while building (change any of these):

- An edition needs a signed issue to send. Reader-chosen items fill the rest, so nothing unsigned goes out.
- A letter sends by itself after its owner approves the first one, and only when there is news.
- Shows from CONNECT, STAGE and venue calendars publish without review; releases get one check in ten; everything else is read in full.
- A failed send is retried for up to six hours, then skipped.
- The new footer says issues are written with AI help and names the person who approved them.

Server settings still empty: `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `DISPATCH_HOOK_SECRET`, and the email settings the Network page lists.

Not built yet, checked against BUILD.md on December 20, 2026:

- Breaking alerts (decision 8).
- What the paid tiers promise: presale codes, the guest-list draw, voice notes, draw data and early access to Who's Booking. Checkout, ad-free issues and the 92/8 split are built. Keep `paid_front_row` and `paid_industry_pro` off until the rest exists.
- A free guide for each edition, and the words of each welcome series. The screens for both are there.
- Sponsors' weekly reports and artists' and venues' monthly reports by email. Each has a live page instead.
- A check for broken links and missing images before a send, and a test list. One test email at a time works.
- Alerts by email and text. Failures show in the admin's notifications only. Nothing pauses by itself when complaints rise, and there is no warning at 80% of the AI budget.
- Reuse beyond the social post: video scripts, quote cards, RADIO segments, podcast and book collections.
- The monthly prize draw for quiz streaks (the list of who qualifies is there), and printing readers' best replies.

## Full-length issues (December 20, 2026)

- A story body can now carry headings, quotes, lists, links and a source list. The marks are explained beside the Body box.
- Stories print in full in the Magazine, Industry Brief, Venue Edition, Setlist and artist letters. This Weekend stays short, as the build doc says: shows, one artist in full, and links to the rest.
- A city reader's Magazine always keeps its lead story, and local items take their half of it, not all of it.
- Reading time is worked out at 176 words a minute, without the source lists.
- The preview's stories (`ops/preview_content/`) are real and sourced. Its Magazine is AMP Issue 173, which the build doc says can't be published as it is: it is there to show the length and the look.
- Paul decided on December 20: This Weekend (about 3 minutes) and The Setlist (five actions) stay short. The Industry Brief and Venue Edition run to about 20 minutes, so each now takes up to 10 stories in place of the 6 in the build doc. It's a maximum, not a target: an issue with fewer good stories runs shorter.
- Each venue sees its own name on the cover of its Venue Edition. The reader sets it in their preferences. Web copies name a venue only if one is set under Network, Settings. The preview uses the Sandia Bar, Corrales.

## Admin check (December 20, 2026)

Every admin page was opened and every visible button pressed on a copy, on both databases, with all flags on and all flags off. Fixed:

- Ordinary admin forms were refused ("CSRF token mismatch") because only the live-update ones sent the security token. This had been so since February 16, 2026. It hit AI Staff, submissions, guests, trivia, contests, editor articles, the calendar, two-factor setup and the subscriber export.
- Full Backup said it worked but saved nothing, and Export Content pointed nowhere. Both now download a file. Passwords and keys are left out of it.
- Admin notifications never saved.
- On Postgres: pages that show dates (Marketing, Submissions, Editor Articles and others), Send Times, and joining an artist's newsletter.
- Five Marketing buttons, and the same five background jobs.
- A new Postgres database was missing 48 tables, so a rebuild from nothing would have failed.
- Free guides with no file asked for an email and then gave nothing. They are hidden until they have a file. Downloading one no longer signs anybody up unless they tick the box.
- Migration v63 adds three columns: the venue's name, and two for notifications.

## Running it safely (December 20, 2026)

Built behind four new flags, all off. With them off nothing changes. The two "Not built yet" lines above about link checks, the test list, alerts, the complaint pause and the AI budget are now built:

- `send_checks`: before a send, links, images, the unsubscribe link, sponsor copy and claims are checked. A failure stops the send (Publish, scheduled sends and network issues) until it is fixed or an admin overrides it with a reason. Overrides are kept on the Safety page and in the security log. The test list sends one copy to every address on it.
- `send_alerts`: failed sends, GoHighLevel and AI errors, sends that are late, and spikes in bounces, complaints or unsubscribes go by email and text to the people listed on the Safety page. Until email or GHL keys are set, each alert shows in Notifications and says why it wasn't sent.
- `complaint_pause`: when an edition's complaint rate is over the line and higher than the week before, its sign-up promo block, referral prompt and embed widget pause until an admin clears it with a note.
- `ai_budget`: a budget per issue on the Cost Dashboard, a warning at 80%, and GoHighLevel sending costs at $0.675 per 1,000.
- Migration v64 adds four tables (`send_checks`, `safety_alerts`, `growth_pauses`, `send_log`). The migration says how to reverse it.

Chosen while building (change any of these):

- A site that answers 401, 403 or 429 is counted as working: those sites turn away link checkers, and the page is there.
- Our own pages and the per-reader links are not checked; outside links in a network issue are read from its items and sponsors, since the email wraps them in tracking links.
- A network issue is checked when it is signed, and again if its last check is more than 12 hours old when it is due. An issue on the Publish page is checked again if it changed or the last check is more than 30 minutes old.
- Defaults on the Safety page: a send is late after 60 minutes; a spike is three times a usual day and at least five; growth pauses at 0.1% complaints over seven days with at least three complaints.
- Alerts and the complaint pause run every 15 minutes from the background workers, so they need `WEEKLYAMP_WORKERS_ENABLED`.

Fixed on the older sending path (not behind a flag, because they are bugs):

- Scheduled sends never worked: the runner wrote to two columns the table doesn't have, so every run stopped before sending. Cancel failed the same way, and the page said it had worked.
- A scheduled time typed in the form was never due on its own day (SQLite compared the text with a different format). Times are now read in `scheduler.default_timezone`.
- Scheduled emails had a dead unsubscribe link and no one-click unsubscribe header.
- Scheduled sends skipped the fact-check hard stop and the preflight checks, marked a send that reached nobody as sent, and could be sent twice by two runs at once.
- The SMTP push on the Publish page sent every issue to every active subscriber. It now sends to the issue's edition; an issue with no edition still goes to everyone.
