"""JobScrap — Standalone Open-Source Direct Company Career & ATS Job Scraper."""

__version__ = "0.5.0-alpha"

from typing import List, Optional, Union

from jobscrap.catalog.registry import CompanyCatalog
from jobscrap.core.config import JobScrapConfig
from jobscrap.core.models import CompanyProfile, JobFilter, JobListing, SalaryRange, SyncResult
from jobscrap.discovery.resolver import CompanyResolver
from jobscrap.scraper import JobScraper
from jobscrap.storage.store import JobStore


def fetch_company(target: str, *, config: Optional[JobScrapConfig] = None) -> List[JobListing]:
    """One-liner: fetch all live jobs directly from a company's official career portal."""
    return JobScraper(config=config).get_company_jobs(target)


def find_jobs(
    query: Optional[Union[str, List[str]]] = None,
    *,
    exclude: Optional[Union[str, List[str]]] = None,
    location: Optional[Union[str, List[str]]] = None,
    company: Optional[Union[str, List[str]]] = None,
    industry: Optional[str] = None,
    remote: Optional[bool] = None,
    work_mode: Optional[str] = None,
    job_type: Optional[str] = None,
    experience_level: Optional[str] = None,
    posted_after: Optional[str] = None,
    posted_within_hours: Optional[int] = None,
    limit: int = 50,
    config: Optional[JobScrapConfig] = None,
) -> List[JobListing]:
    """One-liner: search live jobs across company career portals using simple filters."""
    return JobScraper(config=config).find(
        query=query,
        exclude=exclude,
        location=location,
        company=company,
        industry=industry,
        remote=remote,
        work_mode=work_mode,
        job_type=job_type,
        experience_level=experience_level,
        posted_after=posted_after,
        posted_within_hours=posted_within_hours,
        limit=limit,
    )


def sync_new_jobs(
    query: Optional[Union[str, List[str]]] = None,
    *,
    exclude: Optional[Union[str, List[str]]] = None,
    location: Optional[Union[str, List[str]]] = None,
    company: Optional[Union[str, List[str]]] = None,
    industry: Optional[str] = None,
    remote: Optional[bool] = None,
    work_mode: Optional[str] = None,
    job_type: Optional[str] = None,
    experience_level: Optional[str] = None,
    posted_after: Optional[str] = None,
    posted_within_hours: Optional[int] = None,
    limit: int = 50,
    db_path: Optional[str] = None,
    config: Optional[JobScrapConfig] = None,
) -> List[JobListing]:
    """One-liner: sync matching companies, persist state, and return only newly opened jobs."""
    store = JobStore(db_path=db_path) if db_path else None
    return JobScraper(config=config, store=store).find(
        query=query,
        exclude=exclude,
        location=location,
        company=company,
        industry=industry,
        remote=remote,
        work_mode=work_mode,
        job_type=job_type,
        experience_level=experience_level,
        posted_after=posted_after,
        posted_within_hours=posted_within_hours,
        only_new=True,
        persist=True,
        limit=limit,
    )


__all__ = [
    "JobScraper",
    "CompanyCatalog",
    "CompanyResolver",
    "CompanyProfile",
    "JobListing",
    "JobFilter",
    "SalaryRange",
    "SyncResult",
    "JobStore",
    "JobScrapConfig",
    "fetch_company",
    "find_jobs",
    "sync_new_jobs",
]
