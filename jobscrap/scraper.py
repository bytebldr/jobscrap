"""High-Level JobScraper Facade for JobScrap Library."""

import asyncio
import html
import logging
import re
import time
from dataclasses import replace
from typing import Callable, Dict, List, Optional, Union

from jobscrap.catalog.registry import CompanyCatalog
from jobscrap.core.config import JobScrapConfig
from jobscrap.core.exceptions import NotModifiedError
from jobscrap.core.models import (
    CompanyProfile,
    JobFilter,
    JobListing,
    SyncResult,
    expand_location_aliases,
    split_query_terms,
)
from jobscrap.core.session import CONDITIONAL_CTX, HttpSession
from jobscrap.discovery.resolver import CompanyResolver
from jobscrap.engines import get_engine, is_supported
from jobscrap.pipeline.dedup import deduplicate_jobs
from jobscrap.pipeline.enrichment import enrich_job
from jobscrap.pipeline.webhook import send_webhook_alert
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

    def get_company_jobs(self, target: str, persist: bool = True) -> List[JobListing]:
        """Fetch all live jobs directly from a company's official career portal (and cache in store)."""
        profile = self.resolver.resolve(target)
        engine = get_engine(profile.ats_type, config=self.config)
        jobs = engine.fetch_jobs(profile)
        if persist:
            self.store.sync_company_jobs(profile.id, jobs)
        return jobs

    async def get_company_jobs_async(self, target: str, persist: bool = True) -> List[JobListing]:
        """Asynchronously fetch all live jobs directly from a company's official career portal (and cache in store)."""
        profile = await self.resolver.resolve_async(target)
        engine = get_engine(profile.ats_type, config=self.config)
        jobs = await engine.fetch_jobs_async(profile)
        if persist:
            await asyncio.to_thread(self.store.sync_company_jobs, profile.id, jobs)
        return jobs

    def _finalize_targets(self, candidates: List[CompanyProfile], job_filter: Optional[JobFilter]) -> List[CompanyProfile]:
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
        return self._finalize_targets(candidates, job_filter)

    async def _select_target_companies_async(self, job_filter: Optional[JobFilter]) -> List[CompanyProfile]:
        """Non-blocking async target company selection."""
        if job_filter and job_filter.companies:
            candidates: List[CompanyProfile] = []
            for c in job_filter.companies:
                try:
                    candidates.append(await self.resolver.resolve_async(c))
                except Exception as e:
                    logger.warning(f"Could not resolve target company '{c}': {e}")
        elif job_filter and job_filter.parsed_tiers():
            candidates = []
            for t in job_filter.parsed_tiers():
                candidates.extend(self.catalog.search(tier=t, portal_type=job_filter.portal_type))
        elif job_filter and job_filter.portal_type:
            candidates = self.catalog.search(portal_type=job_filter.portal_type)
        else:
            candidates = self.catalog.all()
        return self._finalize_targets(candidates, job_filter)

    async def sync_jobs_async(
        self,
        job_filter: Optional[JobFilter] = None,
        concurrency: int = 16,
        persist: bool = True,
        limit: Optional[int] = None,
        freshness_ttl_seconds: Optional[int] = None,
    ) -> SyncResult:
        """
        Sweep matching companies in parallel, filter openings, persist state to JobStore,
        and identify newly opened vs closed jobs.
        """
        flt = job_filter or JobFilter()
        targets = await self._select_target_companies_async(flt)
        if freshness_ttl_seconds is not None:
            targets = [t for t in targets if not self.store.should_skip_sync(t.id, freshness_ttl_seconds)]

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
                    st = await asyncio.to_thread(self.store.get_sync_state, comp.id) if persist else None
                    ctx: Dict[str, Optional[str]] = {
                        "etag": st.get("etag") if st else None,
                        "last_modified": st.get("last_modified") if st else None,
                        "resp_etag": None,
                        "resp_last_modified": None,
                    }
                    tok = CONDITIONAL_CTX.set(ctx)
                    try:
                        engine = get_engine(comp.ats_type, config=self.config, session=pooled_session)
                        jobs = await asyncio.wait_for(engine.fetch_jobs_async(comp), timeout=30.0)
                        return comp, jobs, ctx, None
                    except Exception as exc:
                        return comp, None, ctx, exc
                    finally:
                        CONDITIONAL_CTX.reset(tok)

            tasks = [asyncio.create_task(process_company(comp)) for comp in targets]

            for fut in asyncio.as_completed(tasks):
                comp, jobs, ctx, outcome = await fut
                if isinstance(outcome, NotModifiedError):
                    if persist:
                        await asyncio.to_thread(self.store.update_sync_state, comp.id)
                    continue
                if isinstance(outcome, Exception):
                    companies_failed += 1
                    err_str = str(outcome)
                    errors[comp.id] = err_str
                    logger.debug(f"Sync failed for {comp.name}: {err_str}")
                    if persist:
                        await asyncio.to_thread(self.store.update_sync_state, comp.id, failed=True, error=err_str)
                    if comp.domain and ("HTTP 404" in err_str or "HTTP 410" in err_str):
                        try:
                            re_prof = await asyncio.wait_for(
                                self.resolver.resolve_async(comp.domain, force=True), timeout=10.0
                            )
                            if re_prof.ats_type != comp.ats_type or re_prof.ats_identifier != comp.ats_identifier:
                                updated = CompanyProfile(
                                    id=comp.id,
                                    name=comp.name,
                                    domain=comp.domain,
                                    careers_url=re_prof.careers_url or comp.careers_url,
                                    industry=comp.industry,
                                    hq_location=comp.hq_location,
                                    tier=comp.tier,
                                    ats_type=re_prof.ats_type,
                                    ats_identifier=re_prof.ats_identifier,
                                    api_endpoint=re_prof.api_endpoint,
                                    is_verified=re_prof.is_verified,
                                    tags=comp.tags,
                                )
                                self.catalog.add(updated, persist=True)
                        except Exception:
                            pass
                    continue

                total_fetched += len(jobs)

                if persist:
                    new_for_comp, closed_cnt = await asyncio.to_thread(self.store.sync_company_jobs, comp.id, jobs)
                    if ctx.get("resp_etag") or ctx.get("resp_last_modified"):
                        await asyncio.to_thread(
                            self.store.update_sync_state,
                            comp.id,
                            etag=ctx.get("resp_etag"),
                            last_modified=ctx.get("resp_last_modified"),
                        )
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

        if persist and deduped_new:
            await asyncio.to_thread(self._dispatch_watches, deduped_new)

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

    def _dispatch_watches(self, new_jobs: List[JobListing]) -> int:
        sent = 0
        for w in self.store.list_watches():
            try:
                flt = JobFilter(**w["filter"])
            except Exception:
                continue
            for job in new_jobs:
                if flt.matches_job(job):
                    send_webhook_alert(job.to_dict(), webhook_url=w["webhook_url"])
                    sent += 1
        return sent

    async def backfill_descriptions_async(self, job_ids: List[str]) -> int:
        """Lazily fetch & enrich descriptions for stored jobs missing description text."""
        updated = 0
        async with HttpSession(self.config) as session:
            for jid in job_ids:
                row = await asyncio.to_thread(self.store.get_job, jid)
                if not row or (row.get("description") or "").strip():
                    continue
                url = row.get("url")
                if not url:
                    continue
                try:
                    resp = await asyncio.wait_for(session.get_async(url, timeout=8), timeout=10.0)
                    clean = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(resp.text))).strip()[:3000]
                    if not clean:
                        continue
                    tmp = JobListing(
                        id=row["id"], source=row["source"], source_type=row.get("source_type", "ats"),
                        company=row["company"], title=row["title"], location=row.get("location") or "",
                        url=url, description=clean, is_remote=bool(row.get("is_remote")),
                        job_type=row.get("job_type") or "fulltime", department=row.get("department"),
                    )
                    enrich_job(tmp)
                    await asyncio.to_thread(
                        self.store.update_job_description,
                        jid, clean, tmp.skills, tmp.min_yoe, tmp.max_yoe, tmp.visa_sponsored, tmp.summary,
                    )
                    updated += 1
                except Exception:
                    continue
        return updated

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

    def run_daemon_sync(
        self,
        job_filter: Optional[JobFilter] = None,
        interval_hours: float = 6.0,
        concurrency: int = 16,
        max_cycles: Optional[int] = None,
        on_cycle: Optional[Callable[[int, SyncResult], None]] = None,
    ) -> None:
        """Staggered Tier 1 -> Tier 2 -> Tier 3 background sync scheduler with delta tracking."""
        base_flt = job_filter or JobFilter()
        explicit_tiers = base_flt.parsed_tiers()
        tiers = explicit_tiers if explicit_tiers else [1, 2, 3]
        cycle = 0
        while max_cycles is None or cycle < max_cycles:
            cycle += 1
            for t in tiers:
                # Tier 1 runs every cycle, Tier 2 every 2nd, Tier 3 every 4th
                if not explicit_tiers and ((t == 2 and cycle % 2 != 0) or (t == 3 and cycle % 4 != 0)):
                    continue
                tier_flt = replace(base_flt, tier=t, only_new=True)
                res = self.sync_jobs(job_filter=tier_flt, concurrency=concurrency, persist=True)
                logger.info(
                    f"[Daemon cycle {cycle} Tier {t}] scanned={res.companies_scanned} "
                    f"new={len(res.new_jobs)} closed={res.closed_count}"
                )
                if on_cycle:
                    on_cycle(t, res)
            if max_cycles is not None and cycle >= max_cycles:
                break
            time.sleep(max(1.0, interval_hours * 3600.0))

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
            persist=True,
            limit=limit,
        )
        result.all_matched_jobs.sort(key=lambda j: j.posted_date or j.scraped_at or "", reverse=True)
        return result.all_matched_jobs[:limit] if limit else result.all_matched_jobs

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
        exclude_companies: Optional[Union[str, List[str]]] = None,
        industry: Optional[str] = None,
        tier: Optional[int] = None,
        ats: Optional[str] = None,
        remote: Optional[bool] = None,
        work_mode: Optional[str] = None,
        job_type: Optional[str] = None,
        experience_level: Optional[str] = None,
        skills: Optional[Union[str, List[str]]] = None,
        department: Optional[Union[str, List[str]]] = None,
        min_yoe: Optional[int] = None,
        max_yoe: Optional[int] = None,
        visa_sponsored: Optional[bool] = None,
        country: Optional[str] = None,
        min_salary_inr: Optional[int] = None,
        posted_after: Optional[str] = None,
        posted_within_hours: Optional[int] = None,
        posted_within_days: Optional[int] = None,
        only_new: bool = False,
        persist: bool = False,
        max_companies: Optional[int] = None,
        limit: int = 50,
        concurrency: int = 16,
    ) -> List[JobListing]:
        """Simplified flat-argument async job search/sync for embedding in other apps."""
        q_str = query if isinstance(query, str) else None
        is_bool = bool(q_str and any(op in q_str for op in (" OR ", " AND ", " NOT ", '"', "(", " -")))
        flt = JobFilter(
            companies=self._to_list(company),
            exclude_companies=self._to_list(exclude_companies),
            industry=industry,
            tier=tier,
            ats_type=ats,
            raw_query=q_str if is_bool else None,
            keywords=None if is_bool else self._to_list(query),
            exclude_keywords=self._to_list(exclude),
            skills=self._to_list(skills),
            department=self._to_list(department),
            locations=self._to_list(location),
            country=country,
            is_remote=remote,
            work_mode=work_mode,
            job_type=job_type,
            experience_level=experience_level,
            min_yoe=min_yoe,
            max_yoe=max_yoe,
            visa_sponsored=visa_sponsored,
            min_salary_inr=min_salary_inr,
            posted_after=posted_after,
            posted_within_hours=posted_within_hours,
            posted_within_days=posted_within_days,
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
        **kwargs,
    ) -> List[JobListing]:
        """Simplified synchronous job search/sync for embedding in other apps."""
        return asyncio.run(self.find_async(query=query, **kwargs))
