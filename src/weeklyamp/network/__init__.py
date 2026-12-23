"""The DISPATCH network: one tagged pool, a per-reader mixer, five editions.

Built from docs/BUILD.md. Everything here is reached only through the feature
flags in ``core/feature_flags.py``; with them off, none of it runs.

* ``editions`` the five editions, their slots and limits, and tunable settings
* ``pool``     item cards: ingest, dedupe, expiry, rights, review levels
* ``mixer``    matching, scoring, merging and the weekly cap (pure functions)
* ``readers``  reader profiles, follows, consent, affinity, quiet-reader rules
* ``render``   one email template for every edition, plus owner letters
* ``sending``  the sending adapter (GoHighLevel or SMTP) and the send run
* ``cadence``  the three repeating formats, and promotion weeks
* ``sponsors`` three slots per send, clash rule, revenue split
* ``billing``  Front Row, Industry Pro and venue billing on Stripe
* ``reports``  edition health, growth by source, sponsor and owner reports
"""
