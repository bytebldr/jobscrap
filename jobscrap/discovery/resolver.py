"""Autonomous Career Portal Discovery and Resolver."""

from typing import Optional
import urllib.parse

from jobscrap.catalog.registry import CompanyCatalog
from jobscrap.core.config import JobScrapConfig
from jobscrap.core.exceptions import CareerEngineNotFoundError
from jobscrap.core.models import CompanyProfile
from jobscrap.core.session import HttpSession
from jobscrap.discovery.detector import fingerprint_html


class CompanyResolver:
    """Discovers and resolves company career portals to their underlying ATS engine."""

    def __init__(self, catalog: Optional[CompanyCatalog] = None, config: Optional[JobScrapConfig] = None):
        self.catalog = catalog or CompanyCatalog()
        self.config = config or JobScrapConfig()
        self.session = HttpSession(self.config)

    def _normalize_domain(self, target: str) -> str:
        clean = target.strip().lower()
        if clean.startswith("http://") or clean.startswith("https://"):
            parsed = urllib.parse.urlparse(clean)
            return parsed.netloc.replace("www.", "")
        if "/" in clean:
            clean = clean.split("/")[0]
        return clean.replace("www.", "")

    def _candidate_urls(self, domain: str):
        return [
            f"https://careers.{domain}",
            f"https://{domain}/careers",
            f"https://{domain}/jobs",
            f"https://{domain}/about/careers",
            f"https://{domain}",
        ]

    def resolve(self, target: str) -> CompanyProfile:
        """
        Resolves a company name, domain, or URL into a CompanyProfile.
        First consults the catalog; if not found, dynamically probes the domain.
        """
        existing = self.catalog.get(target)
        if existing:
            return existing

        domain = self._normalize_domain(target)
        name = domain.split(".")[0].capitalize()

        for url in self._candidate_urls(domain):
            try:
                resp = self.session.get_sync(url, timeout=8, allow_redirects=True)
                final_url = str(resp.url)
                engine, token = fingerprint_html(resp.text, final_url)
                if engine and token:
                    profile = CompanyProfile(
                        id=name.lower(),
                        name=name,
                        domain=domain,
                        careers_url=final_url,
                        ats_type=engine,
                        ats_identifier=token,
                        is_verified=False,
                    )
                    self.catalog.add(profile, persist=False)
                    return profile
            except Exception:
                continue

        raise CareerEngineNotFoundError(
            f"Could not automatically detect the career portal engine for '{target}' ({domain})."
        )

    async def resolve_async(self, target: str) -> CompanyProfile:
        """Asynchronous resolver for company career portals."""
        existing = self.catalog.get(target)
        if existing:
            return existing

        domain = self._normalize_domain(target)
        name = domain.split(".")[0].capitalize()

        for url in self._candidate_urls(domain):
            try:
                resp = await self.session.get_async(url, timeout=8, allow_redirects=True)
                final_url = str(resp.url)
                engine, token = fingerprint_html(resp.text, final_url)
                if engine and token:
                    profile = CompanyProfile(
                        id=name.lower(),
                        name=name,
                        domain=domain,
                        careers_url=final_url,
                        ats_type=engine,
                        ats_identifier=token,
                        is_verified=False,
                    )
                    self.catalog.add(profile, persist=False)
                    return profile
            except Exception:
                continue

        raise CareerEngineNotFoundError(
            f"Could not automatically detect the career portal engine for '{target}' ({domain})."
        )
