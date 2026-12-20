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

## Reports by email, free guides, welcome words and reuse (December 20, 2026)

Built behind five new flags, all off. With them off nothing changes. Migration v66 adds three tables (`report_mail_log`, `reuse_outputs`, `artist_reuse_okays`); it says how to reverse it. This closes three lines of "Not built yet" above: the free guides and welcome words, the emailed reports, and reuse beyond the social post.

- `network_reports`: sponsors get a weekly email (Mondays, last Monday to Sunday: delivered, opens and clicks by edition and by placement), letters' owners a monthly one (on the 1st), and edition health goes to the owner and each city's operator on Mondays. Page: Network, Report emails, with Preview and Send now. Every try is logged; with email not set up, the log says "couldn't send" and what is missing.
- `free_guides`: five guides at `/resources/guide/...`. The show calendar and Who's Booking are built from the pool each time and say plainly when there's little data. The Prompt Kit, the show-night checklist and the fan's guide are evergreen, written with AI help, and need Paul's read before they're offered. Free Guides page adds any of them to Lead Magnets.
- `welcome_words`: three emails per edition (day 0, day 3, day 7), the last inviting a second edition. Paul signs the Magazine's. They go into the Welcome Sequence only when someone presses the button on that page, and send only while `welcome_sequence` and `new_schedule` are on.
- `reuse_outputs`: from any issue, drafts of video scripts (lead and featured artist), quote cards (exact quotes only, text-only SVG, source named), and a RADIO segment. Quarterly collections of evergreen stories and the yearly book are checked again story by story; a story with no source to check against is blocked until a person confirms it and says how. An artist feature goes into the book only with an okay recorded on the Reuse page. An approved collection can be offered as a free guide.
- `backstory_podcast` (needs `reuse_outputs`): weekly BACKSTORY episode notes from the featured artist story.

Chosen while building (change any of these):

- Without an AI key, every draft is built from the story's own sentences, so it all works today. With a key, the AI writer drafts and the output is labelled AI-assisted. Either way, a quote or figure not in the story blocks approval.
- The sponsor report goes to the contact email on the sponsor's record. A booking made without a sponsor record has no address, and the log says so.
- Owner reports go to the letter's reply address. Health reports go to `WEEKLYAMP_ADMIN_EMAIL`, or the admin email in settings.
- Report emails have no unsubscribe link: they're account emails to sponsors, owners and operators, not newsletters.
- A short quoted phrase with no speaker (usually a song title) isn't offered as a quote card.
- Artist letters and Venue What's On have no welcome series: their readers join one owner's letter, not an edition.

Still open:

- Through GoHighLevel, a report to someone who isn't a subscriber fails (GHL needs a contact). SMTP works for anyone.
- "Merges" and "items dropped for the cap" aren't logged as events, so the health report leaves them out and says so.
- No paid product exists yet; the okay records "paid" as well as "books" for when one does.
