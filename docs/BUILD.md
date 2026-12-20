TrueFans DISPATCH build doc

Dec 19, 2026 · @Paul K Saunders

How to use this doc

This doc upgrades the DISPATCH that is already running; it is not a fresh build. Rules for the build:

Start with a read-only gap report: read the codebase against this doc and report what exists, what is missing and what conflicts, before writing any code.
Work on a separate branch, never directly on the live site.
Put every change behind a feature flag using the existing Feature Flags screen; with all new flags off, the current site must run exactly as it does today.
Never delete existing content, subscribers, drafts or sources. Back up with the existing Backup & Export before each phase.
Write a database migration for every schema change, reversible where possible.
Keep keys and passwords out of code and docs: the GHL and Stripe keys and server logins live in the server’s environment settings only.
Reuse existing modules wherever the conversion table says Reuse or Extend; build new only where it says New.
Finish each phase with its pass test (see Build phases) before starting the next.
Ask before deciding anything this doc leaves open (see Decisions).

This doc lives in the project as docs/BUILD.md; re-read it at the start of every session.

Before the build

Paul completes these before handing the doc to Claude Code:

[ ] Confirm with John Fogg that the AMP sale terms let TrueFans keep using AMP’s 169 back issues as a research resource for DISPATCH Magazine.
[ ] AMP’s subscribers go with the sale; DISPATCH contacts them only if John and the buyer agree.
[ ] Set the conversion table’s AMP row to Remove.
[ ] Clear the 50 AI staff tasks and 87 drafts waiting in the dashboard.
[ ] Export this doc as Markdown and save it in the project as docs/BUILD.md.
[ ] Put the GHL and Stripe keys in the server’s environment settings.
[ ] Decide the editor byline before going live.
Overview

TrueFans DISPATCH is an automated newsletter engine. One tagged content pool feeds every edition, every city, and every artist’s and venue’s own newsletter. An AI writer and a rules-based mixer do the work of a newsroom.

Launch order: DISPATCH Magazine is the flagship and the main brand, and it launches first, nationally, because it needs no Local Operator, artist or venue to run. The other national editions follow, then city editions as Local Operators come on, then artist and venue letters as artists and venues join.

Editorial brief: DISPATCH Magazine

DISPATCH Magazine is the weekly read for people who love music and want the people who make it to thrive. It is artist-centered: every story asks what it means for the artists involved, how they create, earn, reach fans and keep going. It reports music through TrueFans’ mission, reparation with technology: correcting economics that took from artists, told honestly and with facts.

Reader promise: one issue a week, worth opening every time. What happened in music, why it matters to artists and fans, and one thing the reader can do about it.
Who it’s for: fans first, with artists, venues and industry people reading alongside.
Every issue features at least one independent or emerging artist, and ends with a way to support artists directly through TrueFans CONNECT.
We cover    We leave out
New music and the stories behind it    Celebrity gossip
How artists earn now: streaming, live, direct support, rights    Hot takes without facts
Live music and the venues that host it    Rumors presented as news
Industry moves, explained for fans and artists    Press releases repeated as stories
Independent artists alongside known names    AI-invented content of any kind

The story test, passed before anything runs:

What does this mean for the artists involved?
Is every fact sourced, and is the source linked?
Does the reader leave knowing something new, or with something to do: listen, attend, support?

Voice: artist-centered, warm, plain and curious. Fair to labels, platforms and companies: critical when the facts support it, never cheap shots, and when a story criticizes a company it includes the company’s response or says it did not respond. No hype words.

Section map: lead story, featured artist (with a support link and one song), new music, money and rights, live, a backstage deep dive, an interactive block, and a local section for readers in live cities.

Readers: fans, artists, industry people and venues.
Replaces: SIGNAL, the retired name.
Home: dispatch.truefanslocal.com/<city>, one of the TrueFans platforms that Local Operators run in their territory.
Connections: shows come from TrueFans CONNECT and STAGE; every artist mention links to support through CONNECT; RADIO supplies the song picks.

Targets:

Target    Measure
Every edition at 1,000 subscribers or more    Active subscribers per edition
DISPATCH Magazine at 5,000 or more nationally first, then growing as the flagship    Active Magazine subscribers per city
A network audience big enough for regional and national sponsors    Total active readers across all cities, with open rates and audience data a sponsor can verify
No reader over their weekly cap    Sends per reader per week, checked daily
Every item reaches a reader once    Duplicate deliveries: zero
Paid tiers ready to switch on    Front Row and Industry Pro built behind feature flags, off until needed

Out of scope for this build: print editions, SMS newsletters, and audio versions (TrueFans BACKSTORY covers audio).

Converting the current build

This is an upgrade of the DISPATCH already running, not a new build. Most of the admin, writing, sponsor and reporting system exists; the work is the local layer: the tagged pool of shows, reader follows, the mixer with its weekly cap, the paid tiers and the new schedule.

Current state: no subscribers and no issues published yet; 150 sources, about 34,700 content items and about 80 rotating sections in place; drafts written by claude-sonnet-5 waiting for review.

Build doc part    Existing module    Action    What changes
Content pool and ingestion    Research, sources, content items    Extend    Add the item card fields (city, venue, artists, scope, expiry, rights) and feeds from CONNECT, STAGE and venue calendars
AI writing and review    Drafts, Review, Accuracy, AI Staff    Reuse    Add review levels by item type
Send templates    Sections, Living Editions    Extend    Map the existing sections into the five templates; add local sections
Mixer    None    New    Matching, scoring, merge rules and the weekly cap
Reader profiles    Subscribers, Segments    Extend    Add city, home edition, follows, cap, paid tier and affinity
Schedule    Schedule, Calendar, Scheduled Sends    Extend    Move from Mon, Wed, Sat to Tue, Wed, Thu, Sun
Send times    Send-Time Optimization    Reuse    Optimize the hour within each edition’s fixed day
Cities    Markets    Extend    Grow into the city records described under Multi-city rollout
Sign-up and growth    Subscribe page, Embed Widgets, Lead Magnets, Welcome Sequence    Extend    Three-field sign-up with city, source tracking, auto-follow; referral rewards are new
Artist letters    Artist Newsletters, Artist Profiles    Extend    Add the scene footer, owner approval and subscriber export
Venue What’s On    None    New    Build on the Artist Newsletters pattern
Sponsors    Ad Blocks, Sponsor Analytics, Advertiser Portal, Sponsor Inquiries, Sponsor Pipeline    Extend    Keep the three placements per send (top, middle, bottom); add the category clash rule
Paid tiers    None    New    Front Row and Industry Pro on Stripe
Analytics    Analytics Hub, Growth, Weekly Report, Section Analytics    Reuse    Add growth by sign-up source
Roles    Team Members, Advertiser Portal    Extend    Add Local Operator, artist and venue roles
Licensing    License Revenue, License a city page    Extend    Update terms to 70% operator, 30% TrueFans
Quiet readers    Re-engagement    Reuse    Becomes the 90-day win-back
AMP Magazine    AMP desk    Remove    Remove the AMP desk and its Beehiiv option from DISPATCH. AMP Magazine is being sold separately by John Fogg; DISPATCH Magazine takes its place at TrueFans. AMP’s 169 back issues serve only as a research resource (see Archive and content reuse)
Deliverability    Sending setup    Check    Confirm the dedicated sending subdomain and authentication before the first send
Resend to non-openers    Resend Non-Openers    Remove    Removed for now: repeat sends raise spam complaints
Subscriber import    Import    Remove    Removed for now; artist, venue and business lists join through their own opt-in forms instead

One thing to change before launch: issues are signed by a named editor. If the issues are AI-written, either a real person reviews and signs them (the Local Operator in each city is the natural choice) or the byline says plainly that the issue is AI-assisted. Readers trust “every fact sourced” more when the name on it is real.

Editions and schedule

Five editions go out each week, each timed for when its readers plan; artist and venue newsletters go out on the day each owner picks. DISPATCH Magazine is national, the flagship, and gains a local section for readers in each live city. This Weekend is written per city. The Setlist, Industry brief and Venue edition are national with a local section, because a single city has too few artists, industry people and venue operators to reach 1,000 readers on its own. Send times and item limits are under Send cap and scheduling.

Newsletter    Readers    Scope    Day    Job    Paid by
DISPATCH Magazine    Everyone    National flagship, launched first; local section in live cities    Wed    The weekly read: lead story, featured artist, releases, shows    Sponsors; Front Row when switched on
This Weekend    Fans    City    Thu    Who’s playing this weekend, one artist, one song: two minutes    Sponsors; Front Row when switched on
The Setlist    Artists    National, with a local section    Sun    Five actions for the week, 30 minutes each at most, with links and templates    Sponsors (gear, studios, distributors)
Industry brief    Bookers, managers, labels    National, with a local section    Tue    Who’s drawing, who’s breaking, who’s booking    Sponsors; Industry Pro when switched on
Venue edition    People who run venues    National, with a local section    Tue    Booking, door deals, production, licensing, local marketing    Sponsors (suppliers, ticketing, services)
Artist letters    One artist’s fans    One artist    Artist’s choice    The artist’s news in their voice, plus a link to the Magazine    Included in TrueFans CONNECT paid tiers
Venue What’s On    One venue’s fans    One venue    Venue’s choice    The venue’s listings, white-labeled    Venue fee when switched on
Genre sections    Fans who pick a genre    Inside the Magazine and This Weekend    —    Their genre leads the issue    —

A genre becomes its own newsletter only once around 1,000 readers have chosen it.

Breaking alerts (presales, surprise shows) go only to readers who opt in, at most two a week.

Business model

Every edition is free to read, paid for by local sponsors; readers who want more upgrade, and venues pay for their own newsletter. Prices are set for launch.

Revenue line    Price    Who pays    Notes
Local sponsorship    Set per city by the operator    Venues, music shops, studios, local brands    “Presented by” slot plus one mid-issue card per send
Front Row (fan tier)    $5/month    Fans    Ad-free, presale codes, guest-list draw, featured-artist voice notes; 92% to featured artists, 8% to TrueFans; the subscriber pays transaction fees
Industry Pro    $10/month    Bookers, managers, labels    Full Industry brief, draw data by artist and city
Venue What’s On    $50/month    Venues    White-labeled venue newsletter built from show data
Artist letters    Included in CONNECT paid tiers    Artists    Not offered on CONNECT’s free tier

Network ad programs are a fallback, not the plan: at 5,000 readers, one local sponsor will likely pay more.

System architecture

Diagram: One tagged pool feeds every DISPATCH newsletter (DISPATCH architecture · 8 pipeline stages, 5 supporting parts)

Items flow down the pipeline once; reader profiles, sponsors and the admin console feed in from the side, and every open and click flows back into the profiles.

Ingestion

Items enter the pool from five sources, and every one passes the same five steps before the writer sees it.

Source    How it arrives    When    Trust level
TrueFans CONNECT    Event when an artist schedules a show    Live    High: auto-tagged
TrueFans STAGE    Venue calendar sync    Hourly    High: auto-tagged
Artist uploads    Form in the artist dashboard: release, news, photo    Anytime    Medium: check rights and facts
Venue feeds    Calendar link the venue provides (iCal or Google Calendar)    Daily    Medium: check matching
Staff and Local Operators    Admin console entry    Anytime    High

The five steps:

Normalize: map the source’s fields onto the item card in Content pool tag schema.
Dedupe: the same artist, venue and date is one item; merge the details, keep the higher-trust source’s facts.
Tag: city, venue and artist come from the source; genres come from the artist’s profile; audience is set by type.
Set expiry: shows end at event end, opportunities at their deadline, stories after 14 days.
Check rights: items with media or artist quotes need rights_ok = yes before they can go live.

An item that fails a step goes to the review queue in the admin console with the reason attached.

AI writing and review pipeline

The AI writer drafts every headline, summary and story from the item card alone; people review only what carries risk.

Writing rules:

Facts only from the card: no invented dates, prices, quotes or numbers. A missing field stays out of the copy.
Three lengths per item: title, a 25-word summary, and a body for the Magazine and artist letters.
Voice: artist-centered, warm, plain, as set in the Editorial brief. Fans “support” or “donate to” artists; never “tip”.
Artist letters: written in the artist’s own voice from their style notes, and approved by the artist before the first send.
Sponsors: copy marked “Presented by” or “Sponsored”, never disguised as editorial.

Review levels:

Item    Review
Show listings from CONNECT, STAGE or venue feeds    None: publish automatically
Releases and artist news    Spot check: one in ten
Stories, interviews and anything about money, health or disputes    Full review before send
Sponsor copy    Full review, plus the sponsor’s approval
Anything the writer flags as uncertain    Full review

The review queue is worked by the support team in the admin console, with a two-hour target before each send’s cutoff.

Accuracy guardrails, which no setting can switch off:

No AI-invented content: every fact, name, number, date and quote must trace to an item card field or a cited source. A claim that can’t be traced is cut, not softened.
Claim check before review: the existing Accuracy module checks each claim against its source; any unmatched claim is flagged and blocks the send until a person clears it.
Quotes: only exact words from a linked source, never paraphrase inside quote marks, never invented.
Reports stay reports: unconfirmed news is labeled with its source (“according to”), never stated as fact.
Images: licensed, or supplied by the artist or venue; no AI-generated images of real people.
Quiz and trivia answers are checked against a source like any other fact.
Corrections: a mistake is fixed at once on the web archive and noted at the top of the next issue.

Rules for summarizing other publications’ news:

Write original summaries in our own words; never follow the source’s structure or wording.
Keep any quote to one sentence at most, and only when the exact words matter.
Always name the publication and link the original.
Add the artist-centered angle, what it means for artists; that is DISPATCH’s own contribution.
Never republish full articles, paywalled content or song lyrics.
Mixer: purpose and inputs

The mixer decides, for each reader, which items they get, in which send, and on which day. It runs once a day and builds the next 24 hours of sends in each reader’s local time.

Inputs:

Item cards from the content pool: city, venue, artists, genres, type (show, release, story, opportunity, action), audience (fan, artist, industry), event date, expiry date, sponsor flag, paid-only flag.
Reader profiles: home edition, city, follows (artists, venues, genres), weekly cap (default 3), paid tier, quiet days, sends received this week, items already seen, consent per list.
The schedule: Industry brief Tue, Magazine Wed, This Weekend Thu, The Setlist Sun, plus artist and venue letters.

Output: one assembled send per reader per slot, or no send.

Content pool tag schema

Every item is tagged once when it enters the pool; every newsletter is a filter on these fields. Genres, types and audiences use fixed lists, never free text, so filters never miss a misspelled tag.

Field    Values    Set by    Used for
item_id    ID    System    Key, dedupe
type    Show, release, story, opportunity, action, venue news, sponsor    Source    Template, item limits
status    Draft, approved, live, cancelled, expired    System    Publish gate, cancellation rule
source    CONNECT, STAGE, artist upload, venue feed, staff    System    How much review it needs
rights_ok    Yes or no    Artist consent    Nothing publishes without yes
title    Text    AI writer, then review    Headline
summary_short    25 words max    AI writer    This Weekend, teasers, alerts
body    Text    AI writer    Magazine, artist letters
city    Fixed city list    Source    Location filter
scope    Local, regional, national, online    Source    Location filter
venue_id    ID    Source    Venue follows, venue letters, sponsor clash rule
artist_ids    List of IDs    Source    Artist follows, artist letters, two-per-send limit
genres    Up to 3 from the fixed list    Artist profile, AI-checked    Genre follows, genre sections
audience    Fan, artist, industry (one or more)    Default by type, editor can change    Edition matching
event_start    Date and time    Source    Show freshness, 72-hour boost
expiry    Date and time    Rule: shows end at event end, opportunities at deadline, stories after 14 days    Freshness filter
core_pick    Yes or no    Editor or weekly rule    +30 ranking
featured    Yes or no    Weekly rotation    +10 ranking
paid_only    Yes or no    Editor    Access filter
sponsor_id    ID    Sales    Fixed sponsor slot, clash rule
cluster_id    ID    System groups items on the same artist or event    One merged card
links    Tickets, listen, support (TrueFans CONNECT), take action    Source    Calls to action
price    Free or ticket price    Source    Display
media    Image, credit, rights confirmed    Source    Layout
effort_minutes    Number, actions only    Editor    The Setlist (30 minutes max)
template_link    Link, actions only    Editor    The Setlist
created_at, updated_at    Dates    System    Audit, newest-first ties
Reader profile fields

Sign-up asks for three things only: email, city and home edition. Genres are an optional one-tap step. Everything else is set by how the reader joined and what they click.

Field    Type    Set by    Used for
reader_id    ID    System    Key for everything
email    Text    Reader    Delivery
first_name    Text, optional    Reader    Greeting
city    Choice    Reader at sign-up    Location filter
timezone    From city    System    Local send times
home_edition    Fan, Artist or Industry    Reader at sign-up    The send that always keeps its slot
added_editions    List    Reader    Extra sends
follows_artists    List of artist IDs    Reader; automatic when joining through an artist’s QR or letter    +40 relevance
follows_venues    List of venue IDs    Reader; automatic through a venue’s QR    +25 relevance
follows_genres    List    Reader ticks at sign-up or later    +15 relevance, genre sections
less_like_this    List of tags    Reader    Lowers those tags
weekly_cap    1 to 7, default 3    Reader    Send cap
quiet_days    Days of the week    Reader    Scheduling
breaking_alerts    Yes or no    Reader    Alerts outside the cap
paid_tier    Free or Front Row    Billing    Paid-only items, ad-free sends
consent_lists    List, each with date and source    System at each opt-in    Consent filter, compliance record
signup_source    Artist, venue, show, referral, partner or ad    System    Growth reporting
referred_by    reader_id    System    Referral rewards
referral_count    Number    System    Reward tiers
seen_items    Item IDs, last 90 days    System    Dedupe
sends_this_week    Number, resets Monday    System    Send cap
affinity    Tag scores, each expiring after 30 days    System, from clicks    +10 ranking
last_open, last_click    Dates    System    Quiet-reader rules
engagement_state    Active, cooling, quiet or suppressed    System    Cadence and win-back
Matching rules

An item matches a reader only when every hard filter passes and at least one relevance link exists.

Hard filters, all required:

Location: the item’s city is the reader’s city, or the item is tagged national or online.
Freshness: the send goes out before the item’s expiry; a show’s event date is after the send date.
Audience: the item’s audience includes the reader’s edition, or the reader follows an artist or venue on the item.
Access: paid-only items go to paid readers only; free readers get at most one teaser line per send.
Not seen: the reader has not received this item before.
Consent: the reader opted in to the list the item would arrive in.

Relevance links, at least one required:

The reader follows an artist on the item.
The reader follows the venue.
The reader follows one of the item’s genres.
The item is a core pick for the reader’s home edition (the lead story, the featured artist, the week’s top shows).
Scoring and ranking

Every matched item gets a score; the send fills from the highest score down.

Signal    Points
Reader follows an artist on the item    +40
Core pick for the home edition    +30
Reader follows the venue    +25
Show within the next 72 hours    +20
Reader follows one of its genres    +15
Reader clicked this artist, venue or genre in the last 30 days    +10
Featured artist this week    +10
Already shown to this reader as a teaser    -15

Sponsor slots are not scored: they take a fixed position in each send.

Ties go to the newer item, then to the artist with fewer appearances this month, so exposure spreads across the scene. No single artist gets more than two items in one send.

Local first: once a city’s pool holds enough local items, at least 50% of the items in each of its city editions must be local (scope = local); national stories fill the rest. In a live city, readers’ Magazine issues follow the same rule through their local section. Artist letters and Venue What’s On are outside this mix: they feature only their own artist or venue, never national filler. Until then, national items fill the gap, and the weekly edition health report shows each city’s local share.

Merge and dedupe rules

Each item reaches a reader once, in the send where it scores highest.

One item, one place: if an item qualifies for several of a reader’s sends this week, it goes only where it scores highest and is dropped from the rest.
Same story, one card: several items about the same artist or event merge into one card with links underneath.
Same day, one email: if a reader is due two or more sends on the same day, they merge into one email with a section per source.
Over the cap, fold in: a send that would break the reader’s weekly cap becomes a “From your follows” section inside their next home issue instead of its own email.
Item limits per send: Magazine 12, This Weekend 8, The Setlist 5 actions, Industry brief 6, Venue edition 6. Overflow rolls to the reader’s next send if it hasn’t expired; otherwise it’s dropped.
Too thin to send: if fewer than three items qualify for a send, skip it and roll the items forward. The Setlist is the exception and always sends five actions.
Send cap and scheduling

No reader gets more than their weekly cap, which defaults to three emails and can be set from one to seven.

Send    Day    Reader’s local time    Max items    Readers
Industry brief    Tue    7am    6    Industry
Venue edition    Tue    9am    6    Venue operators
Magazine    Wed    7am    12    Everyone
This Weekend    Thu    3pm    8    Fans
The Setlist    Sun    6pm    5 actions    Artists
Artist letters    Artist’s chosen day    10am    8    That artist’s followers
Venue What’s On    Venue’s chosen day    10am    8    That venue’s followers

When a reader is over the cap, sends keep their slot in this order and the rest fold into the home issue:

Home edition
Letters from followed artists
Letters from followed venues
Other editions the reader added

Other rules:

Never two emails to the same reader within 12 hours.
Quiet days are honored; a send due on one moves to the next allowed day.
Breaking alerts (presales, surprise shows) go only to readers who opted in, outside the cap, with a maximum of two a week.
Edge cases and feedback loop

Edge cases:

New reader with no follows: gets home edition core picks only, with three suggested artists to follow at the top.
Cancelled show: pulled from every unsent email; if it already went out, the reader’s next send opens with a one-line correction.
Artist leaves DISPATCH: all their items leave the pool within 24 hours.
Sponsor clash: a venue sponsor is never placed in the same send as a rival venue’s lead story.
Quiet reader: no opens for 60 days drops them to one send a week; at 90 days they get a win-back email; at 120 days they’re suppressed to protect deliverability.

Feedback loop:

A click on an item adds +10 affinity to its artist, venue and genre for 30 days.
“Less like this” removes that affinity and lowers that item type for the reader.
Three unopened sends in a row lower the reader’s cap by one.
A weekly report per edition shows opens, clicks, merges made and items dropped for the cap, so the weights can be tuned.

Artist letters count against the reader’s weekly cap.

Send templates

Every template has a fixed section order so readers know where to look; the mixer fills the sections, and empty sections are dropped.

Every template carries the three sponsor slots (top, middle, bottom) and at least one interactive block; the renderer places them, so they are not repeated in each list below.

DISPATCH Magazine (Wed)

Presented by (sponsor line)
Lead story
Featured artist, with a support link and one song
From your follows (artists, venues and genres the reader chose)
New releases
Shows this week
Sponsor card
Front Row upgrade line (free readers only, once a month)
Footer: refer a friend, preferences, unsubscribe

This Weekend (Thu)

Presented by
Top three shows this weekend
One artist to discover, one song
The rest of the weekend’s shows, one line each
Footer

The Setlist (Sun)

Opener: a quick win
Actions two to four, the big task in the middle
Closer: one action that brings in fans or money
Sponsor card
Footer

Industry brief (Tue)

Who’s drawing: top artists by draw this week
Who’s breaking: fastest-growing artists
Who’s booking: venues and buyers with open dates
Sponsor card
Footer

Venue edition (Tue)

The Door: one practical lesson on running a room (booking, door deals, production, licensing)
Booking Desk: artists drawing well and touring nearby, from CONNECT and STAGE
Packed House: one local marketing idea that worked
Local section for the reader’s city
Footer

Artist letters and Venue What’s On: the owner’s header and branding, their news or listings, then a one-line scene footer linking to the city’s edition.

Interactive blocks

Every send includes at least one quiz, trivia or question block, so readers act as well as read; this builds on the polls and quizzes already in the current issues.

Block    What it is    Example    Answer shown
Quiz    Music knowledge, three or four options    Which of these albums came out first?    Next issue
Trivia    About the local scene, built from the pool    Which Tucson venue hosted the most shows this month?    Next issue
Poll question    Opinion, one tap    How do you find most of your new music?    Results next issue
Open question    A reply by email    What show changed your life?    Best replies featured next issue, with permission

Blocks per send:

Send    Blocks
DISPATCH Magazine    Two: a quiz or trivia, plus a poll
This Weekend    One: trivia about this weekend’s artists or venues
The Setlist    One poll or open question for artists
Industry brief    One poll
Venue edition    One poll or open question for venue operators
Artist letters    One optional question from the artist to their fans

Rules:

One tap, no login: each answer is a tracked link that records the reply and opens a results page.
Always a follow-up: answers and results run in the reader’s next issue, which gives them a reason to open it.
Facts checked: quiz and trivia answers come from the item cards or a cited source and go through the same review as stories.
Feeds the mixer: answers add affinity to the artists, venues and genres they mention.
Monthly streaks: readers who answer every quiz in a month go into a draw for a guest-list spot, and their first names are listed in the next Magazine.
Sign-up and growth engine

Every edition needs at least 1,000 subscribers and the Magazine at least 5,000 nationally to start, but those are floors. The real goal is a network audience large enough that regional, national and major sponsors buy it.

Edition    Scope    Floor    Main channels
DISPATCH Magazine    National flagship    5,000 first, then far beyond    Every channel below, plus the support flow on TrueFans CONNECT, artist-letter footers, venue QR codes, on-air mentions on TrueFans RADIO, social clips and partner swaps
This Weekend    City    1,000 per city    Venue table QR codes, show-night sign-ups, ticketing and event-listing partners, RADIO
The Setlist    National, local section    1,000    Every artist who joins CONNECT, the 2027 Music Community Prompt kit, paulksaunders.com course members, the Sonicbids partnership, music schools
Industry brief    National, local section    1,000    The “Who’s Booking” list, LinkedIn outreach, Sonicbids
Venue edition    National, local section    1,000    Venues on STAGE and CONNECT, Local Operators, BackBeat and DIALOG venue clients, independent venue associations

Growth tools to build or extend:

Three-field sign-up: email, city, home edition; genres as an optional one-tap step.
Source-aware forms: every form records signup_source and auto-follows the artist or venue it came from.
Opt-in only: artist, venue and business contacts join through their own opt-in forms, never by upload.
Referral program: a personal link in every footer, progress shown, rewards that cost nothing (name read on RADIO at 5, a guest-list spot at 10).
One lead magnet per edition in the existing Lead Magnets module: a local show calendar for fans, the Music Community Prompt kit for artists, the monthly “Who’s Booking” list for industry, a show-night checklist for venues.
Welcome series per edition in the existing Welcome Sequence, ending with an invitation to a second edition.
Cross-promotion: each edition recommends one other edition once a month.
Embed widgets (existing) for artists, venues and partners to place on their own sites.
Social clips: the AI writer turns each issue’s top story into a short post with a sign-up link.
Partner swaps: recommendation trades with other city, genre and music-business newsletters.

Scaling for regional and national sponsors:

Network reach: sponsors buy readers across every city and the national editions, reported as one audience.
Audience data sponsors expect: city, genre interests and role (fan, artist, venue, industry), from reader profiles, shared only as totals.
Engagement proof: open rates, click rates and quiz participation matter more than raw list size, so quiet readers are cleaned out on schedule.
Media kit: generated monthly from the analytics, with current reach and engagement by city and edition.
Planning milestones, to test: around 25,000 network readers to approach regional sponsors; around 100,000 to approach national brands. Each new city adds to the total.
Archive and content reuse

Every story is written once and used many times; the web archive is DISPATCH’s library and a growth channel in its own right.

Archive build, extending the existing Archive:

A page for every issue and story on dispatch.truefanslocal.com, each with a sign-up box, related stories and the featured artist’s support link.
Search basics: clear titles and descriptions, article markup, a sitemap and fast pages, so search engines and AI answer tools find and cite DISPATCH.
Timely or evergreen: each story is tagged; evergreen pieces stay linked from topic pages such as “How streaming pays artists”.
Topic and artist pages that gather every story on a subject or artist, each with its own sign-up box.
Reuse output    Built from    How often
Social posts and short video scripts    Each issue’s lead story and featured artist    Every issue
Quote and stat cards    Sourced facts and quotes    Weekly
TrueFans RADIO segments    Featured artist stories, for the DJs    Weekly
Lead magnets    Evergreen stories collected by topic    Quarterly
Books    The year’s best stories and artist features, edited into a yearly collection    Yearly
Course and toolkit material    Setlist actions and money-and-rights explainers    As each is built
Podcast episodes (TrueFans BACKSTORY)    Featured artist stories    Weekly, once live

Reuse rules:

Reuse only DISPATCH’s own writing and material it has rights to.
Artist features go into books or paid products only with the artist’s okay.
Facts are checked again before reuse in anything long-lived, such as a book or course.

AMP back issues as a resource: AMP’s 169 back issues are a research library for the AI writer and editors, a source of ideas, background and artist stories to update and retell in new words for DISPATCH Magazine. They are never republished as they are or shown in the DISPATCH archive, every fact taken from them is checked again against a current source, and their use follows the terms of AMP’s sale.

Sponsors and ads

Each send carries up to three sponsor placements, top, middle and bottom, sold locally and booked in the admin console; paid readers see none.

Slots per send:

Top: “Presented by” line under the masthead, the sponsor’s name and link.
Middle: a card mid-issue with image, two lines and a button.
Bottom: a card just above the footer, same format as the middle card.

Booking rules:

A sponsor books an edition, a city and a date range; the console shows open slots on a calendar.
One sponsor per category per send (one venue, one music shop), and no venue sponsor in a send whose lead story is about a rival venue.
Sponsor copy is reviewed by staff and approved by the sponsor before it can run.
Unsold slots fall back to TrueFans house ads: Front Row, TrueFans CONNECT, upcoming events.

Reporting, sent to each sponsor weekly: sends delivered, opens and clicks on their placements, by edition.

Sponsor tiers:

Tier    Reach    Sold by    Revenue split
Local    One city    Local Operator    70% operator, 30% TrueFans
Regional    Several cities or a state    TrueFans    Each city’s share is set by its delivered sends; the operator gets 30% of that share
National    Every city, plus the national editions    TrueFans    Same as regional

Regional and national sponsors buy the same three slots, booked ahead of local sponsors only when the operator agrees, so local relationships are protected.

Paid tier and billing

Two paid tiers are built now but stay switched off behind feature flags until TrueFans decides to launch them. With a flag off, nothing about that tier shows to readers: no upgrade lines, no checkout, no paid-only items. Switching a flag on changes the reader’s paid_tier options, which the mixer and templates read.

Tier    Price    What it unlocks
Front Row    $5/month    Ad-free sends, presale codes, monthly guest-list draw, voice notes from featured artists, breaking alerts
Industry Pro    $10/month    Full Industry brief, draw data by artist and city, early access to the “Who’s Booking” list

Build requirements:

Checkout: a hosted payment page linked from every upgrade line; monthly billing, cancel anytime from preferences.
Artist share: the Front Row split to featured artists is recorded per send, and paid out monthly through TrueFans CONNECT’s existing artist payouts, not a new payout system.
Failed payments: three retries over 10 days, then the reader drops back to free with no lost follows.
Upgrade prompts: at most one upgrade line per free reader per month.

Payments run on Stripe at launch, moving to Manifest Financial later. Front Row splits 92/8, as on TrueFans CONNECT: 92% to featured artists, 8% to TrueFans, with transaction fees paid by the subscriber.

Artist and venue newsletters

Every artist and venue gets a newsletter in their own name, built from the same pool; their subscribers are theirs to keep.

Setup, about ten minutes in the dashboard:

Name, logo, colors and a short voice note (three sentences on how they talk to fans).
Send day and time.
Sender name, shown as “Artist Name via DISPATCH”, with replies going to the owner’s email.
Approve the first issue; after that it sends automatically, with an optional preview each week.

Rules:

Ownership: artists and venues can export their subscriber list anytime.
Scene footer: every letter ends with one line linking to the city’s edition; this is the main growth path.
Content: an artist letter features only that artist (their shows, releases, news and story) plus the scene footer, with no national stories or other artists’ items; a venue letter features only that venue (its listings and news) plus one featured artist playing there, with no national stories.
Skip weeks: no new items means no send that week, never a filler issue.
Deliverability and compliance

If emails land in spam, nothing else matters, so sending is set up correctly before the first issue and watched every week.

Sending service: GoHighLevel to start, using its built-in LC Email at $0.675 per 1,000 emails. DISPATCH builds each reader’s email and hands it to GHL one contact at a time through the GHL API. A new GHL sending domain starts on a daily ramp-up limit, so the first full sends must be planned around it. All sending goes through one sending adapter in the code, so DISPATCH can later move to a cheaper service such as Amazon SES (from $0.10 per 1,000 emails) by changing a setting, without touching the mixer or templates.

Sending domain: a dedicated subdomain (for example mail.truefanslocal.com) with SPF, DKIM and DMARC set up, kept separate from TrueFans’ everyday email.
Warm-up: start with the most engaged readers and increase volume gradually over the first weeks.
One-click unsubscribe in the email header and a visible link in every footer, honored immediately.
Spam complaints: watched per send; a rising rate pauses that edition’s growth channels until it’s fixed.
Bounces: hard bounces suppressed at once; soft bounces after three in a row.
Consent record: date, source and form for every opt-in, kept per list.
Legal footer: TrueFans’ postal address and why the reader is receiving the email.
No purchased or imported lists, ever.
Quiet readers: handled by the rules under Edge cases and feedback loop, which protects the sending reputation.

Privacy page: update it to say DISPATCH records opens, clicks, poll and quiz answers and interest scores to personalize each issue, that this data is never sold, and that readers can see and reset their interests from preferences.

Analytics and reporting

Every open, click, sign-up and upgrade is logged as an event, and four reports are built from those events.

Report    For    Shows    How often
Edition health    TrueFans and operators    Subscribers, growth by source, opens, clicks, unsubscribes, complaints, merges, items dropped for the cap    Weekly
Growth tracker    TrueFans and operators    Progress to 5,000 per edition, referrals, top-performing artist and venue sign-up sources    Daily
Artist and venue report    Each artist and venue    Their subscribers, opens, clicks on their items, fans who came via the scene edition    Monthly
Sponsor report    Each sponsor    Delivered, opens and clicks on their placements    Weekly

Events to log: delivered, opened, clicked (with item_id), unsubscribed, complained, bounced, signed up (with source), followed, unfollowed, less like this, upgraded, cancelled, referred, answered (with block_id and answer).

Admin console

One console with five roles; each sees only what it needs.

Role    Can see    Can do
TrueFans staff    Everything, every city    Edit any item, set weights and limits, manage cities, approve sponsors, override any send
Review team    The review queue    Approve, edit or reject items before cutoff
Local Operator    Their city    Add items, sell and book sponsors, view city reports, invite artists and venues
Artist or venue    Their own newsletter and items    Branding, send day, preview, approve, export subscribers, view their report
Sponsor    Their placements    Submit and approve copy, view their report

Key screens:

Pool: every item with its tags, status and expiry, filterable by city, type and source.
Review queue: items waiting for review, sorted by the next send cutoff.
Send preview: what a sample reader will get in each upcoming send, with the reason each item was picked.
Sponsor calendar: open and booked slots by edition and date.
Mixer settings: scoring weights, item limits and caps, changed without new code.
Kill switch: pause any edition or the whole city instantly.
Multi-city rollout and Local Operators

The Magazine launches nationally first, with no Local Operator needed. Cities follow, Tucson first; a new city opens only after Tucson’s This Weekend reaches 1,000, and opening one should be a configuration change, not a code change.

A city record holds:

Name, timezone and URL path (dispatch.truefanslocal.com/<city>).
Masthead and colors for each edition.
Venue list and calendar feeds.
Local Operator account and sponsor price list.
Launch state: setup, warm-up, live or paused.

The Local Operator runs the city: brings artists and venues onto TrueFans CONNECT and DISPATCH, sells local sponsors, adds local stories, and works the growth channels. TrueFans runs the platform, the AI writer, the review queue and sending.

The Local Operator receives 70% of sponsorship revenue in their city, and 70% of TrueFans’ share of paid-tier revenue; TrueFans keeps 30%, matching RADIO’s local ad split.

Feature flags

Every new capability ships behind a flag in the existing Feature Flags screen, so it can be tested, switched on per city, and switched off without a code change.

Flag    Controls    Starts
local_pool    Local item fields and feeds from CONNECT, STAGE and venues    Off; on for Tucson in Phase 3
mixer    Per-reader matching, scoring, merging and the weekly cap    Off; on after Phase 2 passes
new_schedule    Tue, Wed, Thu, Sun sends in place of Mon, Wed, Sat    Off; on at cutover
ghl_sending    Sending through GoHighLevel’s LC Email    Off; on after warm-up
interactive_blocks    Quizzes, trivia, polls and open questions    On
referrals    Referral links and rewards    Off; on in Phase 1
artist_letters    Artist newsletters for CONNECT paid-tier artists    Off; on in Phase 4
venue_whats_on    Venue newsletters    Off; on in Phase 4
network_sponsors    Regional and national sponsor booking    Off; on in Phase 5
paid_front_row    Front Row checkout, perks and ad-free sends    Off until TrueFans launches it
paid_industry_pro    Industry Pro checkout and full brief    Off until TrueFans launches it
venue_billing    The $50/month Venue What’s On fee    Off; venues get it free until switched on
resend_non_openers    The existing resend feature    Off (removed for now)
subscriber_import    The existing import feature    Off (removed for now)
Running it safely

Nothing goes out unchecked, every send can be stopped, and problems reach a person fast.

Before every send:

Test send to a test list, checked on phone, desktop and dark mode.
Automatic checks: broken links, missing images, unsubscribe link present, sponsor copy approved, every claim cleared by the accuracy check.
Pause button for each send, plus the city and global kill switches.

Monitoring:

Alerts by email and text for failed GHL sends, API errors, a send that hasn’t gone out on time, and spikes in bounces, complaints or unsubscribes.
Costs: an AI budget per issue on the existing Cost Dashboard, with an alert at 80%; GHL sending costs tracked alongside.
Uptime checks on the site and every sign-up form.

Readers and their data:

Export or delete a reader’s data on request, within the time the law requires.
Open-question replies are reviewed before anything appears in an issue, and names are used only with permission.

Recovery: every phase can be switched off by its feature flag, and backups run before each phase starts.

Build phases

Seven upgrade steps on the running build, each finished only when its test passes: the Magazine launches first, then the other national editions, then cities, then artist and venue letters.

Phase    Scope    Done when
0. Safe start    Read-only gap report; branch, backup, every flag in place and off; Resend Non-Openers and Import switched off; clear the waiting review queue    The current site runs unchanged with every new flag off
1. Magazine launch    Reader profile basics with existing edition choices migrated; three-field sign-up with source tracking; the Magazine template with three sponsor slots and interactive blocks; Wednesday send; GHL sending adapter and domain warm-up; referral program, Magazine lead magnet and welcome series; AMP desk and its Beehiiv option removed from DISPATCH; the web archive and reuse outputs    The Magazine goes out every Wednesday through GHL to real subscribers, and every sign-up is credited to its source
2. National editions    The Setlist, Industry brief and Venue edition on the new schedule; the mixer and weekly cap across editions    Readers on several editions get each item once and never exceed their cap
3. First city    Item card fields on existing content items; feeds from CONNECT, STAGE and venue calendars; Markets grown into city records; Tucson set up with This Weekend and the Magazine’s local section; Local Operator role    A week of Tucson shows lands in the pool with no duplicates, and Tucson readers’ city issues are at least 50% local
4. Artist and venue letters    Artist letters for CONNECT paid-tier artists, Venue What’s On, scene footers linking to the Magazine, growth-by-source reports    An artist letter sends featuring only that artist, and its sign-ups are credited to it
5. Sponsors and network    Local, regional and national sponsor tiers; category clash rule; media kit from analytics; 70/30 and 30% revenue reports    A local and a national sponsor run in the same week and the splits report correctly
6. Paid tiers, switched off    Front Row, Industry Pro and venue billing on Stripe; artist share paid through CONNECT payouts    In a test setup, switching a flag on lets a reader upgrade and drops their ads; switching it off hides everything
Decisions

Everything is decided except the editor byline, which must be decided before Phase 1 sends to real readers.

Decision    Answer
Sending service    GoHighLevel LC Email to start, behind a sending adapter; Amazon SES as the cheaper later option
Hosting and database    Hetzner server, PostgreSQL
Payment provider    Stripe at launch, then Manifest Financial
Paid tiers    Built behind feature flags, off until TrueFans switches them on
Front Row split    92% to featured artists, 8% to TrueFans; subscriber pays transaction fees; artists paid through CONNECT payouts
Prices    Front Row $5/month, Industry Pro $10/month, Venue What’s On $50/month
Artist letters    Included in TrueFans CONNECT paid tiers
Weekly cap    Artist letters count against it
Local Operator share    Local sponsors: 70% to the operator, 30% to TrueFans, matching RADIO
Regional and national sponsor split    30% of each city’s share to its operator
URL structure    dispatch.truefanslocal.com/<city>
Edition scope    Magazine national flagship, launched first, with a local section in live cities; This Weekend per city; Setlist, Industry brief and Venue edition national with a local section
Resend Non-Openers, subscriber Import    Switched off for now
Editor byline    Deferred: decide before Phase 1 sends to real readers (a real reviewer’s name, or labeled AI-assisted)
Local-first share    At least 50% of each city edition; artist and venue letters feature only their own artist or venue
