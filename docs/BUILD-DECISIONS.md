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

## The General DISPATCH (Paul, December 20, 2026)

Not in the build doc: Paul asked for "a similar system but for general businesses", called the General DISPATCH, following the same pattern with a different design. His answers:

- **Readers:** both business owners and the people who live in a town, as separate editions. Town Edition (Fridays, written town by town) and Business Edition (Tuesdays, national with a local section).
- **How businesses pay:** the same three sponsor spots, sold locally, regionally and nationally, with the same 70/30 split for local operators.
- **Music:** a local music section in each issue ("Live music nearby" and "Music means business"), plus TrueFans in the house spots.
- **Design:** the same layout as the DISPATCH Magazine with its own look: serif headlines, navy on warm paper, terracotta for Town and steel blue for Business.

How it's built:

- One engine. The two editions sit beside the music ones with `brand = general`. They share the pool, mixer, weekly cap, sponsors, cities, sending and reports. Music stories never go in General editions, and General stories and offers never go in music ones. Pool items for General readers are marked "Town readers" or "Business owners".
- Switched by `general_dispatch`, off on the live site. When it's off, every General page 404s, its editions are hidden from the admin, and nothing warns about unsigned General issues.
- Public pages at `/general`: sign-up, every issue, a form where a business posts an offer, and the sponsor tiers. Offers always wait for a person to approve them.
- Cross-promotion: businesses' offers run in Local deals and on the Business Edition's cross-promotion board. Town readers are invited to This Weekend, the music edition, and owners to the Town Edition. A General reader's From TrueFans note points to the music DISPATCH. One sponsor booking can now cover several editions across both families.
- Admin: Network, General DISPATCH tab (readers, offers waiting, issues, sponsors). Settings has the town that web copies are written for.

Still to decide: whether the General DISPATCH has its own flagship, like the Magazine; prices for its sponsor spots; who signs it; and its own domain.

## Blocks and sponsors in every issue (Paul, December 20, 2026)

- Every edition now carries a quiz, a poll, last issue's results and a note From TrueFans, set between the stories, not bunched at the end. This replaces the build doc's one block for This Weekend, The Setlist, Industry and Venue. They still need `interactive_blocks` on, which is off on the live site.
- Order between stories: quiz, middle sponsor, last time we asked, poll, From TrueFans. Whatever doesn't fit goes after the last story.
- The top sponsor is now a card with its own words and button, not one line.
- Unsold slots: the middle goes to TrueFans CONNECT, worded for the edition's readers; the bottom asks for a sponsor and links to the advertise page.
- The preview's sponsors: The Long Way Home at the top and TrueFans CONNECT in the middle of every edition, with the bottom left open. Prices there are samples.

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

## Paid perks, the quiz-streak draw and printed replies (December 20, 2026)

Built behind the flags that were already there. With them off, nobody sees any of it. Screens: Network, Paid perks (`/admin/network/perks`, and Paid Perks in the sidebar under Revenue once either paid flag is on), and Network, Questions for the streak draw and replies. Migration v65 adds four tables (`presale_codes`, `perk_draws`, `voice_notes`, `reader_replies`); it says how to reverse it. This closes the "what the paid tiers promise" and "quiz streaks and best replies" lines under Not built yet. Breaking alerts are still not built (decision 8).

- Front Row (`paid_front_row`): presale codes, added by staff or by an artist or venue from their letter page. Members see open codes in each issue and on their page; a code for a show in another city reaches only readers who follow that artist or room. Web copies never show codes.
- The monthly guest-list draw takes every Front Row member whose payment is live. The winner is entrant number sha256(seed:entrant ids) mod the number of entrants; the seed and the list are kept, and the page checks it. "Email the winner" sends a claim button (the link alone claims nothing, so mail scanners can't). No reply: draw again, without the first winner. With email not set up, the page says so and gives the address.
- Voice notes: MP3, M4A, OGG or WAV, read from the file itself, up to 1 MB (the site refuses any request over 1 MB). They're kept in the database, because the web container has no lasting disk. An artist's own upload waits for a listen; staff uploads go live. Members get a play link for three weeks; the newest from artists in that issue or that they follow come first.
- Industry Pro (`paid_industry_pro`): draw data by artist and city. There are no ticket sales or attendance figures anywhere in DISPATCH, so it counts shows listed, readers following, and ticket clicks, and says so on the page.
- Who's Booking: free readers get a new opportunity item 7 days after Industry Pro members (change it on Paid perks; 0 turns the wait off). Pro members get both links in their Industry Brief.
- Quiz streak draw (`interactive_blocks`): draw a month once it's over, from the readers who answered every quiz that closed in it. First names run in the next Magazine (the date can be changed); readers with no first name are counted, not named. The winner isn't named.
- Printed replies (`interactive_blocks`): paste a reply to an open question, then "Print it" only after writing down how the reader said yes. It runs in the Magazine of that date, with first name and, if given, town. Never the email address.
- The preview has invented samples of each, including a silent two-second stand-in for a voice note.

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

## Side menu review (December 20, 2026)

Every side-menu page, and the pages and tabs reached from them, was opened in Chrome at desktop and phone width with every flag on and every flag off, and its buttons pressed on a copy. Fixed:

- Feature Flags switches did nothing when clicked: the page listened for a change on the hidden field instead of the switch.
- On a phone, a wide table stretched 32 admin pages past the screen edge. Tables now scroll inside their card.
- Contests, Lead Magnets, Reader Content, Sponsor Inquiries, Embed Widgets, Artist Profiles, the Setup Wizard, Change Password, Daily Action, Promo Block and Feature Flags still had the old look (dark boxes, purple and gold buttons, small headings). They now use the new design. The Setup Wizard's buttons had invisible labels.
- Approve and Publish on Artist Profiles put a second copy of the whole admin inside the table.
- Living Editions lit up Publish in the menu; pages with no menu item of their own (such as two-factor setup) lit up nothing.
- Trivia & Polls had an invisible menu icon. Promo Block had no menu link at all; it is now under Marketing.
- Pricing & Tiers, Community Forum and Marketplace are public pages: they now open in a new tab, marked with an arrow.
- New trivia with no issue built yet, and a scheduled send with no issue picked, showed raw error text.
- Lead Magnets offered "View" links that went to a missing page for guides with no file.
- The media kit carried a made-up audience breakdown, said three editions and left out Venue. It now shows only real figures, the same ones as the Advertise page.
- Amber and teal edition colours used as text were too faint to read; they are darkened where used as text.
- The old samples (/sample/fan, artist, industry, corrales, tucson) had poll buttons the security policy blocked and invented vote counts. The buttons now work and say a sample doesn't count answers; the counts are gone.

Not pressed, because they send email, call an outside service or change the login: AI writing and research, scraping, GoHighLevel and Spotify, test sends, win-back and resend campaigns, file import, password, two-factor. `tests/test_side_menu.py` checks every menu link opens with flags on and off, and that switched-off features are hidden.

## Issue players (December 22, 2026)

Behind `network_players`, off. Two players per issue, set on the issue's page and managed at `/admin/network/players`.

- An email can't play audio. It gets a card and a button; the web page of the issue has the players. That page alone is allowed to load audio and a frame, and only from the sites its own tracks and station are on.
- Station: automatic, by artist, then the reader's town, then genre. A business station is never automatic. Staff can choose another, or none, per issue. Nothing shows when nothing fits.
- Tracks: from TrueFans LABEL or typed in. Each needs a person to record who gave permission and how. AI artists are labelled, and a LABEL track can't be relabelled.
- Songs aren't uploaded here (the site takes 1 MB at most). A track needs the web address of its audio file.
- Server settings: `DISPATCH_RADIO_URL` (RADIO's `/api/public/stations.json`), `DISPATCH_RADIO_TOKEN` (its newsletter feed token), `DISPATCH_LABEL_URL`, `DISPATCH_LABEL_TOKEN`. Read once a day by the workers, or with the button on the Players page.
- What LABEL must send, with the token as a Bearer header: `{"tracks": [{"id", "title", "artist", "origin": "ai" | "human", "signed": true, "consent": true, "bio", "genre", "artistUrl", "artUrl", "audioUrl"}]}`. A human artist is left out unless `signed` and `consent` are both true. A track missing from the list is withdrawn. `audioUrl` must not expire.

## The weekly cadence (Paul, December 23, 2026)

Paul asked for the pattern in Daniel Bustamante's "The 6-Figure Newsletter Cadence" to be built in. The guide: three emails a week in the same three formats (curation, deep dive, story), far more giving than asking, and one promotion a month or a launch every two to three months.

Behind `network_cadence`, off. With it off nothing changes. Code: `network/cadence.py`. Screen: Network, Cadence. Migration v69 adds four columns (`pool_items.beat`; `network_issues.next_text`, `next_url`, `next_label`) and says how to reverse it.

- The formats are The Replay, The Deep Cut and The Story. A person marks a story with one on its page. "Start from the format's outline" fills an empty body with prompts in [[double brackets]], and nothing can be approved while any are left. The AI writer follows the format too, from the card's facts only.
- Every edition stays at one issue a week until someone changes it on the Cadence page. In one issue, the Deep Cut and the Story come after the lead and the Replay comes last.
- "Three" keeps the main issue on its day and adds a short Replay two days before and a Story two days after. The short ones have no sponsors, quiz, poll or issue number, and need one marked piece, a subject and a signature.
- This Weekend and The Setlist can't be set to three: Paul decided on December 20 that both stay short. Artist and venue letters keep their owner's day; the page only gives them ideas.
- The reader's weekly cap still decides. Short sends are the first to go, after letters and other editions, and don't fold into the main issue.
- A Replay has no closing line. Other issues can carry one next step. A promotion takes its place for one week, never adds an email, and each edition gets one at most every four weeks.
- A story can reach the same reader again after 90 days, which is what makes a Replay work. Sending one again now restarts that count, for every edition. Before, the first date was kept.

Chosen while building (change any of these): the format names, the word ranges, the four-week gap, and the two-day spacing (Tuesday editions would send Sunday, Tuesday and Thursday).

Before setting an edition to three: tell its readers, and have about four weeks of Replays and Stories approved. Sponsors aren't sold on the short sends.
