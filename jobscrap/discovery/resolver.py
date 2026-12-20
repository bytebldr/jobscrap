"""Autonomous Career Portal Discovery and Resolver."""

from typing import Optional
import re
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

    def _direct_ats_profile(self, target: str) -> Optional[CompanyProfile]:
        """Resolve a direct ATS board URL (e.g. jobs.ashbyhq.com/acme) without probing the host."""
        raw = target.strip()
        if "://" in raw:
            url = raw
        elif "/" in raw and "." in raw.split("/", 1)[0]:
            url = "https://" + raw
        else:
            return None
        engine, token = fingerprint_html("", url)
        if not engine or not token:
            return None
        token_l = token.lower()
        for profile in self.catalog.all():
            if profile.ats_type.lower() == engine and (profile.ats_identifier or "").lower() == token_l:
                return profile
        host = urllib.parse.urlparse(url).netloc.replace("www.", "")
        slug = re.sub(r"[^a-z0-9]+", "-", token_l).strip("-") or "company"
        return CompanyProfile(
            id=slug,
            name=slug.replace("-", " ").title(),
            domain=host,
            careers_url=url,
            ats_type=engine,
            ats_identifier=token,
            is_verified=False,
        )

    def _lookup_catalog(self, target: str):
        direct = self._direct_ats_profile(target)
        if direct:
            return direct
        clean = target.strip()
        if clean.startswith(("http://", "https://")):
            return self.catalog.get(self._normalize_domain(clean))
        return self.catalog.get(clean)

    def resolve(self, target: str, force: bool = False) -> CompanyProfile:
        """
        Resolves a company name, domain, or URL into a CompanyProfile.
        First consults the catalog; if not found (or force=True), dynamically probes the domain.
        """
        if not force:
            existing = self._lookup_catalog(target)
            if existing:
                return existing
        direct = self._direct_ats_profile(target)
        if direct:
            return direct

        domain = self._normalize_domain(target)
        name = domain.split(".")[0].capitalize()

        for url in self._candidate_urls(domain):
            try:
                resp = self.session.get_sync(url, timeout=8, allow_redirects=True)
                final_url = str(resp.url)
                engine, token = fingerprint_html(resp.text, final_url)
                if engine and (token or engine == "custom"):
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

    async def resolve_async(self, target: str, force: bool = False) -> CompanyProfile:
        """Asynchronous resolver for company career portals."""
        if not force:
            existing = self._lookup_catalog(target)
            if existing:
                return existing
        direct = self._direct_ats_profile(target)
        if direct:
            return direct

        domain = self._normalize_domain(target)
        name = domain.split(".")[0].capitalize()

        for url in self._candidate_urls(domain):
            try:
                resp = await self.session.get_async(url, timeout=8, allow_redirects=True)
                final_url = str(resp.url)
                engine, token = fingerprint_html(resp.text, final_url)
                if engine and (token or engine == "custom"):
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
