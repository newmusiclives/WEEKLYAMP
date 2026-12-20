"""Lead magnet business logic — creation, download gating, auto-subscribe."""

from __future__ import annotations

import re
import unicodedata
from typing import Optional

from weeklyamp.core.reserved_names import name_problem, unreserved


class LeadMagnetManager:
    """Manages lead magnets: create, list, gate downloads, auto-subscribe."""

    def __init__(self, repo, config) -> None:
        self.repo = repo
        self.config = config

    @staticmethod
    def generate_slug(title: str) -> str:
        """Generate a URL-safe slug from a title string."""
        slug = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
        slug = slug.lower().strip()
        slug = re.sub(r"[^\w\s-]", "", slug)
        slug = re.sub(r"[-\s]+", "-", slug)
        return slug.strip("-")

    def create_magnet(
        self,
        title: str,
        slug: str,
        description: str,
        edition_slug: str,
        file_url: str,
        cover_image_url: str = "",
    ) -> int:
        """Create a new lead magnet. Returns the new row ID."""
        if not slug:
            slug = unreserved(self.generate_slug(title), "guide")
        elif problem := name_problem(slug):
            raise ValueError(problem)
        return self.repo.create_lead_magnet(
            title=title,
            slug=slug,
            description=description,
            edition_slug=edition_slug,
            file_url=file_url,
            cover_image_url=cover_image_url,
        )

    def get_active_magnets(self, edition_slug: str = "") -> list[dict]:
        """List active lead magnets, optionally filtered by edition."""
        magnets = [m for m in self.repo.get_lead_magnets(active_only=True)
                   if m.get("file_url") and not self._switched_off(m)]     # nothing to download, nothing to offer
        if edition_slug:
            magnets = [m for m in magnets if m.get("edition_slug") == edition_slug]
        return magnets

    def get_all_magnets(self) -> list[dict]:
        """List all lead magnets (admin view)."""
        return self.repo.get_lead_magnets(active_only=False)

    def get_magnet_by_slug(self, slug: str) -> Optional[dict]:
        """Get a single lead magnet by its slug."""
        magnet = self.repo.get_lead_magnet(slug)
        return None if magnet and self._switched_off(magnet) else magnet

    def _switched_off(self, magnet: dict) -> bool:
        """A built-in free guide (/resources/guide/...) is offered only while free_guides is on."""
        if not str(magnet.get("file_url") or "").startswith("/resources/guide/"):
            return False
        from weeklyamp.core.feature_flags import FeatureFlag, enabled
        return not enabled(FeatureFlag.FREE_GUIDES, repo=self.repo)

    def record_download(self, slug: str, email: str) -> Optional[str]:
        """Record a download. Joining a list is a separate, ticked choice.

        Returns the file_url, or None when there is no such guide or no file yet.
        """
        magnet = self.get_magnet_by_slug(slug)
        if not magnet or not magnet.get("file_url"):
            return None

        # Record download via repo
        self.repo.record_lead_magnet_download(
            lead_magnet_id=magnet["id"],
            email=email,
        )

        return magnet["file_url"]
