# GoHighLevel for DISPATCH

DISPATCH uses its own GHL sub-account, **TrueFans DISPATCH** (location `MJ8bh3jFKw3r0HeK91yA`, created 2026-12-07), for two jobs:

1. **Contacts.** Every website signup is copied into the sub-account (`/contacts/upsert`), tagged with the editions chosen (`newsletter-fan`, `newsletter-artist`, `newsletter-venue`, `newsletter-industry`, `newsletter-daily-action`) and carrying the subscriber's DISPATCH token in the custom field **DISPATCH Token** (`contact.dispatch_token`). Unsubscribing on the site removes the newsletter tags from the contact. Admin → Subscribers → **Push to GoHighLevel** copies everyone already in the database.
2. **Sending (optional).** With `GHL_SEND_EMAIL=true`, Publish → Send creates an HTML email campaign in the sub-account and sends it straight away to the edition's tag, through GHL's own email service, so no SMTP settings are needed. Unsubscribe and preference links in the email become `…/unsubscribe?token={{contact.dispatch_token}}`, which GHL fills in for each contact. Opens, clicks and bounces show up in GHL under Marketing → Emails.

A GHL outage never blocks a signup or unsubscribe on the site; the failure is logged.

## Server environment (`/opt/dispatch/dispatch.env`)

```
GHL_API_KEY=<Private Integration token from the DISPATCH sub-account>
# GHL_LOCATION_ID is already in config/default.yaml; set it only to override.

# To send through GHL instead of SMTP (needs the domain first):
GHL_SEND_EMAIL=true
GHL_FROM_EMAIL=dispatch@truefansdispatch.com
GHL_USER_ID=<GHL user id the campaigns are created as>
```

- **Private Integration token:** in the sub-account, open Settings → Private Integrations → Create. Give it the scopes for Contacts (read/write), Locations (read), Location tags (read) and Email campaigns (read/write).
- **User ID:** in the sub-account, open Settings → My Staff, open your user, and copy the ID from the URL. The campaign API requires one.
- **From address:** it must be on a sending domain set up in the sub-account (Settings → Email Services → Dedicated Domain). On 2026-12-07 the only sending domain available was the agency's `support.lightworkdigital.com`, so DISPATCH email waits for truefansdispatch.com and its DNS records.

## Not tested against the live API yet

The request shapes come from GHL's published operations (create campaign, schedule campaign, upsert contact, location tags), and tests run against a stub. Before the first real send:

- Push one test subscriber.
- Check the tag and the token field on the contact in GHL.
- Send an issue to a tag that only contains you, and click its unsubscribe link.
