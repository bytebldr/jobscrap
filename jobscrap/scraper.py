"""High-Level JobScraper Facade for JobScrap Library."""

import asyncio
import logging
from typing import Dict, List, Optional, Union

from jobscrap.catalog.registry import CompanyCatalog
from jobscrap.core.config import JobScrapConfig
from jobscrap.core.models import (
    CompanyProfile,
    JobFilter,
    JobListing,
    SyncResult,
    expand_location_aliases,
    split_query_terms,
)
from jobscrap.core.session import HttpSession
from jobscrap.discovery.resolver import CompanyResolver
from jobscrap.engines import get_engine, is_supported
from jobscrap.pipeline.dedup import deduplicate_jobs
from jobscrap.storage.store import JobStore

logger = logging.getLogger("jobscrap")


class JobScraper:
    """The unified direct company career scraper and incremental sync interface."""

    def __init__(
        self,
        config: Optional[JobScrapConfig] = None,
        catalog: Optional[CompanyCatalog] = None,
        store: Optional[JobStore] = None,
    ):
        self.config = config or JobScrapConfig()
        self.catalog = catalog or CompanyCatalog()
        self.resolver = CompanyResolver(catalog=self.catalog, config=self.config)
        self.store = store or JobStore()

    def get_company_jobs(self, target: str) -> List[JobListing]:
        """Fetch all live jobs directly from a company's official career portal."""
        profile = self.resolver.resolve(target)
        engine = get_engine(profile.ats_type, config=self.config)
        return engine.fetch_jobs(profile)

    async def get_company_jobs_async(self, target: str) -> List[JobListing]:
        """Asynchronously fetch all live jobs directly from a company's official career portal."""
        profile = await self.resolver.resolve_async(target)
        engine = get_engine(profile.ats_type, config=self.config)
        return await engine.fetch_jobs_async(profile)

    def _select_target_companies(self, job_filter: Optional[JobFilter]) -> List[CompanyProfile]:
        """Resolve and pre-filter target companies with supported ATS engines."""
        if job_filter and job_filter.companies:
            candidates: List[CompanyProfile] = []
            for c in job_filter.companies:
                try:
                    candidates.append(self.resolver.resolve(c))
                except Exception as e:
                    logger.warning(f"Could not resolve target company '{c}': {e}")
        else:
            candidates = self.catalog.all()

        targets: List[CompanyProfile] = []
        for comp in candidates:
            if not is_supported(comp.ats_type):
                continue
            if job_filter and not job_filter.matches_company(comp):
                continue
            targets.append(comp)

        if job_filter and job_filter.locations:
            loc_aliases = {
                a.lower()
                for loc in job_filter.locations
                for a in expand_location_aliases(loc)
            }
            if loc_aliases:
                def _loc_priority(comp: CompanyProfile) -> int:
                    hq = (comp.hq_location or "").lower()
                    tags = " ".join(comp.tags or []).lower()
                    if any(a in hq or a in tags for a in loc_aliases):
                        return 0
                    if "india" in hq or "india" in tags:
                        return 1
                    return 2
                targets.sort(key=_loc_priority)

        if job_filter and job_filter.max_companies and job_filter.max_companies > 0:
            targets = targets[:job_filter.max_companies]

        return targets

    async def sync_jobs_async(
        self,
        job_filter: Optional[JobFilter] = None,
        concurrency: int = 16,
        persist: bool = True,
        limit: Optional[int] = None,
    ) -> SyncResult:
        """
        Sweep matching companies in parallel, filter openings, persist state to JobStore,
        and identify newly opened vs closed jobs.
        """
        flt = job_filter or JobFilter()
        targets = self._select_target_companies(flt)
        sem = asyncio.Semaphore(concurrency)

        total_fetched = 0
        companies_failed = 0
        closed_total = 0
        all_matched: List[JobListing] = []
        all_new: List[JobListing] = []
        errors: Dict[str, str] = {}

        async with HttpSession(self.config) as pooled_session:
            async def process_company(comp: CompanyProfile):
                async with sem:
                    engine = get_engine(comp.ats_type, config=self.config, session=pooled_session)
                    jobs = await engine.fetch_jobs_async(comp)
                    return comp, jobs

            tasks = [process_company(comp) for comp in targets]
            results = await asyncio.gather(*tasks, return_exceptions=True)

            for idx, res in enumerate(results):
                comp = targets[idx]
                if isinstance(res, Exception):
                    companies_failed += 1
                    errors[comp.id] = str(res)
                    logger.debug(f"Sync failed for {comp.name}: {res}")
                    continue

                _, jobs = res
                total_fetched += len(jobs)

                if persist:
                    new_for_comp, closed_cnt = self.store.sync_company_jobs(comp.id, jobs)
                    closed_total += closed_cnt
                    new_ids = {j.id for j in new_for_comp}
                else:
                    new_ids = {j.id for j in jobs}

                for j in jobs:
                    if flt.matches_job(j):
                        all_matched.append(j)
                        if j.id in new_ids:
                            all_new.append(j)

        deduped_matched = deduplicate_jobs(all_matched)
        deduped_new = deduplicate_jobs(all_new)

        if limit is not None:
            deduped_matched = deduped_matched[:limit]
            deduped_new = deduped_new[:limit]

        return SyncResult(
            companies_scanned=len(targets),
            companies_failed=companies_failed,
            total_fetched=total_fetched,
            total_matched=len(deduped_matched),
            new_jobs=deduped_new,
            all_matched_jobs=deduped_matched,
            closed_count=closed_total,
            errors=errors,
        )

    def sync_jobs(
        self,
        job_filter: Optional[JobFilter] = None,
        concurrency: int = 16,
        persist: bool = True,
        limit: Optional[int] = None,
    ) -> SyncResult:
        """Synchronous wrapper for sync_jobs_async."""
        return asyncio.run(
            self.sync_jobs_async(
                job_filter=job_filter,
                concurrency=concurrency,
                persist=persist,
                limit=limit,
            )
        )

    async def search_companies_async(
        self,
        query: str = "",
        locations: Optional[List[str]] = None,
        companies: Optional[List[str]] = None,
        limit: int = 50,
        concurrency: int = 16,
        job_filter: Optional[JobFilter] = None,
    ) -> List[JobListing]:
        """
        Search for matching job titles/roles directly across multiple company career portals in parallel.
        """
        flt = job_filter or JobFilter(
            keywords=[query] if query and query.strip() else None,
            locations=locations,
            companies=companies,
        )
        result = await self.sync_jobs_async(
            job_filter=flt,
            concurrency=concurrency,
            persist=False,
            limit=limit,
        )
        return result.all_matched_jobs

    def search_companies(
        self,
        query: str = "",
        locations: Optional[List[str]] = None,
        companies: Optional[List[str]] = None,
        limit: int = 50,
        job_filter: Optional[JobFilter] = None,
    ) -> List[JobListing]:
        """Synchronous wrapper for search_companies_async."""
        return asyncio.run(
            self.search_companies_async(
                query=query,
                locations=locations,
                companies=companies,
                limit=limit,
                job_filter=job_filter,
            )
        )

    @staticmethod
    def _to_list(val: Optional[Union[str, List[str]]]) -> Optional[List[str]]:
        if val is None:
            return None
        if isinstance(val, str):
            return split_query_terms(val)
        return [x.strip() for x in val if x and x.strip()] or None

    async def find_async(
        self,
        query: Optional[Union[str, List[str]]] = None,
        *,
        exclude: Optional[Union[str, List[str]]] = None,
        location: Optional[Union[str, List[str]]] = None,
        company: Optional[Union[str, List[str]]] = None,
        industry: Optional[str] = None,
        tier: Optional[int] = None,
        ats: Optional[str] = None,
        remote: Optional[bool] = None,
        work_mode: Optional[str] = None,
        job_type: Optional[str] = None,
        experience_level: Optional[str] = None,
        min_salary_inr: Optional[int] = None,
        posted_after: Optional[str] = None,
        posted_within_hours: Optional[int] = None,
        only_new: bool = False,
        persist: bool = False,
        max_companies: Optional[int] = None,
        limit: int = 50,
        concurrency: int = 16,
    ) -> List[JobListing]:
        """Simplified flat-argument async job search/sync for embedding in other apps."""
        flt = JobFilter(
            companies=self._to_list(company),
            industry=industry,
            tier=tier,
            ats_type=ats,
            keywords=self._to_list(query),
            exclude_keywords=self._to_list(exclude),
            locations=self._to_list(location),
            is_remote=remote,
            work_mode=work_mode,
            job_type=job_type,
            experience_level=experience_level,
            min_salary_inr=min_salary_inr,
            posted_after=posted_after,
            posted_within_hours=posted_within_hours,
            only_new=only_new,
            max_companies=max_companies,
        )
        res = await self.sync_jobs_async(
            job_filter=flt,
            concurrency=concurrency,
            persist=persist or only_new,
            limit=limit,
        )
        return res.new_jobs if only_new else res.all_matched_jobs

    def find(
        self,
        query: Optional[Union[str, List[str]]] = None,
        *,
        exclude: Optional[Union[str, List[str]]] = None,
        location: Optional[Union[str, List[str]]] = None,
        company: Optional[Union[str, List[str]]] = None,
        industry: Optional[str] = None,
        tier: Optional[int] = None,
        ats: Optional[str] = None,
        remote: Optional[bool] = None,
        work_mode: Optional[str] = None,
        job_type: Optional[str] = None,
        experience_level: Optional[str] = None,
        min_salary_inr: Optional[int] = None,
        posted_after: Optional[str] = None,
        posted_within_hours: Optional[int] = None,
        only_new: bool = False,
        persist: bool = False,
        max_companies: Optional[int] = None,
        limit: int = 50,
        concurrency: int = 16,
    ) -> List[JobListing]:
        """Simplified synchronous job search/sync for embedding in other apps."""
        return asyncio.run(
            self.find_async(
                query=query,
                exclude=exclude,
                location=location,
                company=company,
                industry=industry,
                tier=tier,
                ats=ats,
                remote=remote,
                work_mode=work_mode,
                job_type=job_type,
                experience_level=experience_level,
                min_salary_inr=min_salary_inr,
                posted_after=posted_after,
                posted_within_hours=posted_within_hours,
                only_new=only_new,
                persist=persist,
                max_companies=max_companies,
                limit=limit,
                concurrency=concurrency,
            )
        )
