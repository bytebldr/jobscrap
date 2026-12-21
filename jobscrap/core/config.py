"""Configuration and settings for JobScrap."""

from dataclasses import dataclass, field
import os
from typing import List, Optional

@dataclass
class JobScrapConfig:
    timeout_seconds: int = 15
    max_retries: int = 3
    concurrency: int = 10
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
    impersonate_browser: str = "chrome124"
    impersonate_profiles: List[str] = field(default_factory=lambda: ["chrome124", "chrome120", "safari17_0"])
    proxy: Optional[str] = field(default_factory=lambda: os.getenv("JOBSCRAP_PROXY"))
    proxy_pool: List[str] = field(default_factory=lambda: [
        p.strip() for p in os.getenv("JOBSCRAP_PROXY_POOL", "").split(",") if p.strip()
    ])
    enabled_engines: List[str] = field(default_factory=lambda: [
        "greenhouse", "lever", "ashby", "smartrecruiters", "workday",
        "workable", "bamboohr", "rippling", "dover", "darwinbox", "zohorecruit",
        "personio", "recruitee", "breezy", "teamtailor", "paylocity", "paycom",
        "ukg", "dayforce", "icims", "oraclecloud", "taleo", "successfactors", "custom",
    ])
    rate_limit_per_second: float = 5.0
