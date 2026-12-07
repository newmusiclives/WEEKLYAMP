"""Minimal Beehiiv API v2 client: create a draft post from custom HTML.

Used by the AMP Magazine builder (``weeklyamp.content.amp_magazine``) for
the "Beehiiv" delivery path, so an issue made in DISPATCH lands in the
existing AMP publication as a draft that someone reviews and sends from
Beehiiv. This client never schedules or sends.

Beehiiv's Create Post endpoint is available on its Pro and Enterprise
plans (and the free trial). On other plans the API answers 403, which is
surfaced to the review desk as-is.
"""

from __future__ import annotations

import httpx

API_BASE = "https://api.beehiiv.com/v2"


class BeehiivError(RuntimeError):
    pass


class BeehiivClient:
    def __init__(self, api_key: str, publication_id: str, timeout: float = 30.0) -> None:
        if not api_key or not publication_id:
            raise BeehiivError("Beehiiv API key and publication id are both required.")
        self.publication_id = publication_id
        self._client = httpx.Client(
            base_url=API_BASE,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            timeout=timeout,
        )

    def create_draft(self, title: str, body_html: str, subtitle: str = "") -> dict:
        """Create a draft post. Returns Beehiiv's post object (``id``, ``web_url``...)."""
        payload = {
            "title": title,
            "body_content": body_html,
            "status": "draft",
        }
        if subtitle:
            payload["subtitle"] = subtitle
        try:
            resp = self._client.post(f"/publications/{self.publication_id}/posts", json=payload)
        except httpx.HTTPError as e:
            raise BeehiivError(f"Couldn't reach Beehiiv: {e}") from e
        finally:
            self._client.close()
        if resp.status_code == 403:
            raise BeehiivError(
                "Beehiiv refused (403). Creating posts through the API needs a Pro or "
                "Enterprise plan, and an API key with access to this publication."
            )
        if resp.status_code >= 400:
            raise BeehiivError(f"Beehiiv returned {resp.status_code}: {resp.text[:300]}")
        return (resp.json() or {}).get("data", {})
