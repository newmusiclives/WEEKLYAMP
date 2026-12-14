"""Generate the Local Business Edition sample issue — Corrales NM.

Hand-built rather than agent-generated, like the Venue Edition sample: every
factual claim traces to a source listed under the section that makes it, and
anything we could not verify is stated as a gap instead of filled in.

Audience: owners and managers of local businesses that back local music, or
could — cafés, breweries, shops, studios. The edition's job is to show them
how the local scene brings in customers, and how to take part.

Run:  python3 generate_local_business_sample.py
Out:  demo_local_business_corrales.html
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from weeklyamp.delivery.templates import render_newsletter, render_section  # noqa: E402

BYLINE = "Written by the DISPATCH AI writers, Local Business Edition"

SRC = {
    "sol_music": {"title": "Second Sundays at Solamente — Music Events", "url": "https://solamentenaturalplaster.com/music-events"},
    "sol_about": {"title": "About Solamente Natural Plaster", "url": "https://solamentenaturalplaster.com/about-solamente-plaster"},
    "sol_contact": {"title": "Solamente Natural Plaster — Contact and Plaster Gallery", "url": "https://solamentenaturalplaster.com/contact-us"},
    "grt": {"title": "Higher prices give Corrales $200K summer tax boost (Dec 11, 2026)",
            "url": "https://nm.news/2026/12/11/higher-prices-give-corrales-200k-summer-tax-boost/", "author": "The Corrales Comment / The New Mexico News"},
    "visitabq": {"title": "Weekend Live Music at Sandia Bar — event listing",
                 "url": "https://www.visitalbuquerque.org/event/weekend-live-music-at-sandia-bar/64066/", "author": "Visit Albuquerque / Today in ABQ"},
    "sandia_site": {"title": "Sandia Bar — official site", "url": "https://sandiabar.com/"},
    "sandia_submit": {"title": "Sandia Bar — Live Music Submission", "url": "https://sandiabar.com/live-music-submission/"},
    "council": {"title": "Corrales Council to meet for last time in 2026 (Dec 11, 2026)",
                "url": "https://nm.news/2026/12/11/corrales-council-to-meet-for-last-time-in-2026/", "author": "The Corrales Comment / The New Mexico News"},
    "village_cal": {"title": "Village of Corrales calendar, December 2026",
                    "url": "https://www.corrales-nm.org/calendar.aspx?view=list&year=2026&month=12&day=1&CID=23%2C14"},
    "noise_2026": {"title": "The sound of silence: Corrales council takes next step in drafting noise ordinance (Apr 1, 2026)",
                   "url": "https://corralescomment.com/2026/04/01/the-sound-of-silence-corrales-council-takes-next-step-in-drafting-noise-ordinance/", "author": "The Corrales Comment"},
    "arts_center": {"title": "Corrales Arts Center finally puts the 'center' in its name (Nov 16, 2026)",
                    "url": "https://corralescomment.com/2026/11/16/corrales-arts-center-2/", "author": "The Corrales Comment"},
    "bead_gala": {"title": "Let the good times bead: Mardi Gras gala comes to Corrales (Dec 7, 2026)",
                  "url": "https://nm.news/2026/12/07/let-the-good-times-bead-mardi-gras-gala-comes-to-corrales/", "author": "The New Mexico News"},
    "mic_season": {"title": "Music in Corrales — current season", "url": "https://musicincorrales.org/current-season"},
    "mic_tickets": {"title": "Music in Corrales — tickets", "url": "https://www.musicincorrales.org/tickets"},
    "mic_40": {"title": "40th Anniversary of Music in Corrales — event listing",
               "url": "https://www.visitalbuquerque.org/event/40th-anniversary-of-music-in-corrales/63711/", "author": "Visit Albuquerque"},
    "outpost": {"title": "Outpost Performance Space — schedule", "url": "https://outpostspace.org/schedule"},
    "siphon": {"title": "Corrales siphon construction complete just as MRGCD predicts good irrigation year (Dec 4, 2026)",
               "url": "https://nm.news/2026/12/04/corrales-siphon-construction-complete-just-as-mrgcd-predicts-good-irrigation-year/", "author": "The Corrales Comment / The New Mexico News"},
}


def s(*keys):
    return [SRC[k] for k in keys]


def ad(kind):
    """The three ad slots. At least one slot in every issue is TrueFans CONNECT."""
    if kind == "connect":
        return """<div style="margin:24px 0;padding:24px;background:linear-gradient(135deg, #fdf2f8 0%, #fce7f3 100%);border:1px solid #fbcfe8;border-radius:10px;font-family:Arial,sans-serif;text-align:center;">
<div style="font-size:10px;text-transform:uppercase;letter-spacing:1.5px;color:#9d174d;margin-bottom:12px;">From TrueFans</div>
<div style="font-size:22px;font-weight:bold;color:#1a1a1a;margin-bottom:10px;">Support the Artists You Love, Directly</div>
<div style="font-size:15px;color:#555;line-height:1.7;margin-bottom:16px;max-width:480px;margin-left:auto;margin-right:auto;">TrueFans CONNECT lets fans subscribe directly to the working artists they love &mdash; bypassing the platform middlemen and putting more of every dollar in the artist's hand. Tell your customers about the artists who play your room.</div>
<a href="https://truefansconnect.com" style="display:inline-block;padding:14px 32px;background:#db2777;color:#fff;text-decoration:none;border-radius:30px;font-weight:bold;font-size:15px;letter-spacing:0.5px;">Join as a Fan</a>
<div style="font-size:11px;color:#9d174d;margin-top:12px;">Brought to you by TrueFans CONNECT</div>
</div>"""
    if kind == "local":
        return """<div style="margin:24px 0;padding:24px;background:#ffffff;border:2px dashed #fdba74;border-radius:10px;font-family:Arial,sans-serif;text-align:center;">
<div style="font-size:10px;text-transform:uppercase;letter-spacing:1.5px;color:#9a3412;margin-bottom:12px;">Sponsored &middot; sample placement</div>
<div style="font-size:20px;font-weight:bold;color:#1a1a1a;margin-bottom:10px;">Your Corrales business here</div>
<div style="font-size:15px;color:#555;line-height:1.7;margin-bottom:16px;max-width:480px;margin-left:auto;margin-right:auto;">This slot goes to a local advertiser, sold by the city's DISPATCH operator. When it isn't sold, a TrueFans promotion runs instead.</div>
<a href="/advertise" style="display:inline-block;padding:12px 28px;background:#ea580c;color:#fff;text-decoration:none;border-radius:30px;font-weight:bold;font-size:14px;">Advertise with DISPATCH</a>
</div>"""
    if kind == "amp":
        return """<div style="margin:24px 0;padding:24px;background:#f5f5f4;border:1px solid #e7e5e4;border-radius:10px;font-family:Arial,sans-serif;text-align:center;">
<div style="font-size:10px;text-transform:uppercase;letter-spacing:1.5px;color:#57534e;margin-bottom:12px;">From TrueFans</div>
<div style="font-size:20px;font-weight:bold;color:#1a1a1a;margin-bottom:10px;">TrueFans AMP: the music magazine for people who listen closely</div>
<div style="font-size:15px;color:#555;line-height:1.7;margin-bottom:16px;max-width:480px;margin-left:auto;margin-right:auto;">A paid monthly magazine edited by John Milton Fogg. $20 a month.</div>
<a href="https://newmusiclives.beehiiv.com/subscribe" style="display:inline-block;padding:12px 28px;background:#1c1917;color:#fff;text-decoration:none;border-radius:30px;font-weight:bold;font-size:14px;">Read AMP</a>
</div>"""
    raise ValueError(kind)


INTRO = """<p>Welcome to the first Local Business Edition. It's for the people who run
the cafés, bars, shops and studios around a town's music: what the local scene can do
for your business, and what your business can do for it.</p>

<p>This issue is about <strong>Corrales, New Mexico</strong>, where a plaster company
runs a monthly concert series, a 1948 bar puts on free music every weekend afternoon, and
the village's budget depends on people spending money on Corrales Road.</p>

<p><em>Everything below is sourced. Where we couldn't verify something, we say so rather
than filling the gap.</em></p>"""

SECTIONS = [
    dict(
        display_name="LOCAL SPOTLIGHT",
        headline="A plaster company that runs a concert series",
        sources=s("sol_music", "sol_about", "sol_contact"),
        content_html="""<p>Solamente Natural Plaster in Bernalillo makes clay and lime wall
finishes. Kent and Sally Gurley founded it in 2006, and it has plastered more than a million
square feet of interior walls. It's also one of the most interesting music venues in the area.</p>

<p><strong>Second Sundays at Solamente</strong> is an acoustic concert series held in the
company's showroom, the Plaster Gallery. It runs on the second Sunday of every month, with doors
at 6:30pm and music at 7pm. The music is singer-songwriter, Americana and folk, with the
occasional Western or country set. Kent hosts, sings a few songs himself and introduces the
featured musician. <strong>All money from ticket sales goes to the musician.</strong></p>

<p>What any business owner can take from it:</p>
<ul>
<li><strong>You don't need a bar to host music.</strong> A showroom people might visit once
becomes somewhere they come back to every month.</li>
<li><strong>The musician gets every ticket dollar.</strong> That makes it easy to book good
players, and it makes the series a gift to the scene, not a sideline.</li>
<li><strong>It's regular.</strong> Second Sunday, every month, at the same time. A regular
date is much easier to promote than a one-off.</li>
</ul>

<p>Solamente's Plaster Gallery is at 135 North Camino del Pueblo, Bernalillo, open Monday to
Friday, 10am–4pm. Visits are by appointment on (505) 205-6010.</p>""",
    ),
    dict(
        display_name="MUSIC MEANS BUSINESS",
        headline="Free music is a bet on what people spend",
        sources=s("visitabq", "sandia_site", "grt"),
        content_html="""<p>Sandia Bar on Corrales Road puts on <strong>free live music on
Saturdays and Sundays, 2–5pm</strong>. With no cover charge, the music doesn't earn money by
itself. It pays off only if people stay longer and spend more on food and drink than they would
on an afternoon without it.</p>

<p>That's true for any business that puts music on. It's also measurable. Compare the same
afternoon in weeks with music and weeks without, using your own till records. If you aren't
comparing, you're guessing.</p>

<p>Three things to know about a free afternoon slot:</p>
<ul>
<li><strong>It brings in the widest crowd, families included.</strong> Each person spends less
than they would in the evening, so judge it on afternoon numbers, not evening ones.</li>
<li><strong>It's the safest time with the neighbours.</strong> The music is over before
dinner.</li>
<li><strong>The artist's pay is the first question.</strong> With no door money, agree the
fee before the date.</li>
</ul>

<p><strong>Why it matters to the whole village:</strong> Corrales took in about
<strong>$1.67 million</strong> in gross receipts tax for July to September, about $204,000 more
than a year earlier. That tax pays for about <strong>60% of the village's $11.38 million
budget</strong>, and Mayor Fred Hashimoto has asked residents to support Corrales businesses.
Anything that gives people a reason to spend an afternoon on Corrales Road helps pay for the
village.</p>""",
    ),
    dict(
        display_name="HOST A SHOW",
        headline="Before you put music on: the noise rules, the pay and the paperwork",
        sources=s("noise_2026", "council", "sandia_submit"),
        content_html="""<p><strong>Noise.</strong> Corrales is still working on a new noise
ordinance. In April 2026 the village had hired a sound engineer to recommend a standard, and
the mayor said a new ordinance was "at least a few months" away. The council's final agenda
of 2026 left the noise ordinance for another day. Until a measurable standard arrives, there's
no decibel number to point to. Afternoon music and indoor music are the safest choices.</p>

<p><strong>Pay.</strong> Agree it before the date, in writing, even if it's an email. A flat
fee, a share of the door, ticket money straight to the artist (as Solamente does) and tips
only are all fair, as long as everyone knows which one it is.</p>

<p><strong>What to agree up front:</strong></p>
<ol>
<li>The fee, and how and when it's paid</li>
<li>Who brings the sound system, and who runs it</li>
<li>Set length and start time</li>
<li>Load-in time and where to park</li>
<li>How you'll both promote the show</li>
</ol>

<p><strong>Music licences.</strong> Playing copyrighted music in public, live or recorded,
usually needs a licence from the organisations that collect for songwriters. Ask your
industry association or an accountant what applies to your business before you start a
regular series.</p>

<p><strong>Finding artists.</strong> Ask the venues. Sandia Bar takes pitches from
musicians through a form on its website, so the musicians who play it are looking for
rooms.</p>""",
    ),
    dict(
        display_name="CROSS-PROMO PLAYBOOK",
        headline="Your customers are your neighbours' customers",
        sources=s("arts_center", "bead_gala", "mic_tickets"),
        content_html="""<p><strong>New neighbours.</strong> The Corrales Arts Center has
opened its first storefront at <strong>4436 Corrales Road, Suite A1</strong>, across from Sandia
Bar. The nonprofit, led by president Charlene Spiegel, plans art classes, and you don't need to
live in Corrales or be an artist to join. A new arts space across from a music bar is a natural
partnership waiting to happen.</p>

<p><strong>One Saturday, two crowds.</strong> On Saturday, January 23, the Bead Society of New
Mexico holds its Mardi Gras gala, 1–4pm, at the San Ysidro Church reception hall, 5015 Corrales
Road. At 6pm the same day, Music in Corrales presents pianist <strong>Natasha Paremski</strong>
at Old San Ysidro Church ($32). That's an afternoon crowd and an evening crowd, with a gap in
between that Corrales Road businesses can fill.</p>

<p><strong>Ideas to try:</strong></p>
<ul>
<li>A shared offer: show a same-day concert ticket for a discount next door.</li>
<li>A shared poster in each other's windows for the next show.</li>
<li>A "before the show" or "after the show" menu on concert nights.</li>
</ul>""",
    ),
    dict(
        display_name="SPONSOR THE SCENE",
        headline="A 40-year-old series that sells out",
        sources=s("mic_40", "mic_season", "mic_tickets"),
        content_html="""<p><strong>Music in Corrales</strong> was created in 1986 by the
all-volunteer Corrales Cultural Arts Council. Its 2026–27 season is billed as its 40th
anniversary.</p>

<p>It's popular. The Kenari Quartet on Wednesday, December 16 is <strong>sold out</strong>,
with a waiting list at the door from 5pm. Jazz pianist Connie Han on Saturday, February 20 is
also sold out. Natasha Paremski on January 23 still has tickets.</p>

<p>For a business, a long-running, sold-out series is the kind of thing worth having your
name next to. If you want to support it, ask the Cultural Arts Council directly what
sponsorship looks like. We couldn't find a published sponsorship package.</p>""",
    ),
    dict(
        display_name="THIS WEEK IN THE SCENE",
        headline="Shows to tell your customers about",
        sources=s("mic_season", "outpost", "visitabq", "sol_music", "mic_tickets"),
        content_html="""<ul>
<li><strong>Wed, Dec 16, 6pm: Kenari Quartet</strong>, saxophone quartet. Music in Corrales,
Old San Ysidro Church. Sold out; waiting list at the door from 5pm.</li>
<li><strong>Thu, Dec 17, 7:30pm: Paul Cornish Trio</strong>, jazz. Outpost Performance Space,
Albuquerque. $17.13–$38.43.</li>
<li><strong>Saturdays and Sundays, 2–5pm: free live music at Sandia Bar</strong>, Corrales
Road. The listing has no end date; check with the bar for winter dates.</li>
<li><strong>Sun, Jan 10, 7pm: Second Sundays at Solamente</strong>, Bernalillo. That's the
series' second-Sunday date; the performer hasn't been announced on the website.</li>
<li><strong>Sat, Jan 23, 6pm: Natasha Paremski</strong>, piano. Music in Corrales, Old San
Ysidro Church. $32.</li>
</ul>""",
    ),
    dict(
        display_name="AROUND TOWN",
        headline="What's on the village's desk",
        sources=s("council", "village_cal", "siphon"),
        content_html="""<p><strong>The council's last meeting of 2026</strong> is Tuesday,
December 15, at 6:30pm in the Council Chambers, 4324 Corrales Road. It's set to consider
buying two farmland conservation easements and to adopt the 2027 meeting calendar. Four issues
that matter to businesses were held over to another day: the <strong>noise ordinance, water
rights, parking and lot-coverage rules</strong>. The next meeting is Tuesday, January 12.</p>

<p><strong>The new Corrales siphon is built</strong>, with testing set for mid-December. The
Middle Rio Grande Conservancy District expects gravity-fed irrigation next season, the first
since the old siphon failed in 2021. That's good news for the farms and farm stands that bring
people to Corrales.</p>""",
    ),
    dict(
        display_name="WHAT WE COULD NOT VERIFY",
        headline="The gaps, stated rather than filled",
        sources=s("sol_music", "visitabq"),
        content_html="""<ul>
<li><strong>Second Sundays' January performer and ticket price.</strong> The website
sends readers to a separate newsletter for those. January 10 comes from the series' rule (the
second Sunday of the month), not a listing.</li>
<li><strong>How long Second Sundays has run.</strong> The website says both "born in 2019"
and "6.5 years", so we haven't given a number.</li>
<li><strong>Whether Sandia Bar's free weekend music runs in winter.</strong> The listing has
no end date.</li>
<li><strong>Attendance, and how much music adds to sales</strong>, at either business.
Neither publishes it, and we won't make it up.</li>
<li><strong>The year of the Bead Society gala.</strong> The article says Saturday, January 23
without a year; we've taken it as January 23, 2027, the next one.</li>
<li><strong>Music in Corrales sponsorship packages.</strong> None published that we could
find.</li>
</ul>

<p>Run a Corrales business that backs local music? Reply to this email. We'd like to
feature you, and corrections run in the next issue.</p>""",
    ),
]

PS = ("Every business in a small town shares the same customers. The ones who come for "
      "the music are the same ones who buy the bread, plaster the bathroom and stay for one "
      "more round. When local businesses back the scene, the scene sends customers back to "
      "them. — PS")


def main():
    def sec_html(sec):
        return render_section(display_name=sec["display_name"], content_html=sec["content_html"],
                              headline=sec["headline"], byline=BYLINE, sources=sec["sources"])

    rendered = [{"html": ad("connect")}]                      # top slot
    for i, sec in enumerate(SECTIONS):
        rendered.append({"html": sec_html(sec)})
        if i == 2:
            rendered.append({"html": ad("local")})            # middle slot
    rendered.insert(len(rendered) - 1, {"html": ad("amp")})   # footer slot, before the gaps

    html = render_newsletter(
        newsletter_name="TrueFans DISPATCH",
        tagline="Local business, local music",
        issue_number=1,
        title="Corrales: a plaster company's concert series, a free weekend patio, and a village that runs on local spending",
        sections=rendered,
        intro_copy=INTRO,
        ps_closing=PS,
        edition_slug="local-business",
        issue_date="Monday, December 14, 2026",
        preheader_text="A plaster company that hosts concerts, a bar that bets on free music, "
                       "and why Corrales' budget depends on Corrales Road.",
    )

    out = os.path.join(os.path.dirname(__file__), "demo_local_business_corrales.html")
    with open(out, "w") as f:
        f.write(html)
    print(f"Wrote {out} ({len(html):,} bytes, {len(SECTIONS)} sections, 3 ad slots)")


if __name__ == "__main__":
    main()
