"""SQLite persistence store with incremental new-job detection and filtered search."""

import contextlib
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from jobscrap.core.models import (
    JobFilter,
    JobListing,
    compute_posted_after,
    expand_location_aliases,
    keyword_stems,
    normalize_experience_level,
    normalize_filter_value,
)


def _resolve_default_db() -> Path:
    env_path = os.getenv("JOBSCRAP_DB_PATH")
    if env_path:
        return Path(env_path)
    repo_root = Path(__file__).resolve().parent.parent.parent
    if (repo_root / "pyproject.toml").exists():
        return repo_root / "jobs.db"
    return Path.cwd() / "jobs.db"


DEFAULT_JOBS_DB = _resolve_default_db()
VALID_ATS_SOURCES = ("greenhouse", "lever", "ashby", "smartrecruiters", "workday")


class JobStore:
    """Manages persisted JobListing state to detect newly opened and closed roles across syncs."""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path) if db_path else DEFAULT_JOBS_DB
        self.init_db()

    @contextlib.contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("""
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                source_type TEXT NOT NULL DEFAULT 'ats',
                company TEXT NOT NULL,
                company_id TEXT,
                title TEXT NOT NULL,
                location TEXT,
                url TEXT NOT NULL,
                description TEXT,
                is_remote INTEGER DEFAULT 0,
                job_type TEXT DEFAULT 'fulltime',
                experience_level TEXT DEFAULT 'mid',
                department TEXT,
                posted_date TEXT,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                scraped_at TEXT NOT NULL,
                status TEXT DEFAULT 'live',
                dedup_group_id TEXT,
                min_salary_inr INTEGER,
                max_salary_inr INTEGER
            );
            """)
            # Migrate older jobs.db schemas missing newer columns
            existing_cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
            migrations = {
                "source_type": "ALTER TABLE jobs ADD COLUMN source_type TEXT NOT NULL DEFAULT 'ats';",
                "company_id": "ALTER TABLE jobs ADD COLUMN company_id TEXT;",
                "is_remote": "ALTER TABLE jobs ADD COLUMN is_remote INTEGER DEFAULT 0;",
                "department": "ALTER TABLE jobs ADD COLUMN department TEXT;",
                "first_seen_at": "ALTER TABLE jobs ADD COLUMN first_seen_at TEXT;",
                "last_seen_at": "ALTER TABLE jobs ADD COLUMN last_seen_at TEXT;",
            }
            for col, ddl in migrations.items():
                if col not in existing_cols:
                    conn.execute(ddl)

            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs(company);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_company_id ON jobs(company_id);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_title ON jobs(title);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_first_seen ON jobs(first_seen_at);")

            # Purge any legacy third-party aggregator rows (naukri, shine, indeed, instahyre, etc.)
            placeholders = ",".join("?" for _ in VALID_ATS_SOURCES)
            conn.execute(
                f"DELETE FROM jobs WHERE LOWER(source) NOT IN ({placeholders})",
                VALID_ATS_SOURCES,
            )

    def sync_company_jobs(self, company_id: str, jobs: List[JobListing]) -> Tuple[List[JobListing], int]:
        """
        Persist fetched jobs for a company, returning (newly_seen_jobs, closed_count).
        Any previously 'live' job for this company_id absent from `jobs` is marked 'closed'.
        """
        now = datetime.now(timezone.utc).isoformat()
        new_jobs: List[JobListing] = []
        current_ids = {j.id for j in jobs}

        with self._connect() as conn:
            existing_rows = conn.execute(
                "SELECT id, status FROM jobs WHERE company_id = ?",
                (company_id,),
            ).fetchall()
            existing_map = {r["id"]: r["status"] for r in existing_rows}

            for job in jobs:
                is_new = job.id not in existing_map
                if is_new:
                    new_jobs.append(job)

                conn.execute(
                    """
                    INSERT INTO jobs (
                        id, source, source_type, company, company_id, title, location, url,
                        description, is_remote, job_type, experience_level, department,
                        posted_date, first_seen_at, last_seen_at, scraped_at, status,
                        dedup_group_id, min_salary_inr, max_salary_inr
                    ) VALUES (
                        :id, :source, :source_type, :company, :company_id, :title, :location, :url,
                        :description, :is_remote, :job_type, :experience_level, :department,
                        :posted_date, :first_seen_at, :last_seen_at, :scraped_at, 'live',
                        :dedup_group_id, :min_salary_inr, :max_salary_inr
                    ) ON CONFLICT(id) DO UPDATE SET
                        title=excluded.title,
                        location=excluded.location,
                        url=excluded.url,
                        description=excluded.description,
                        is_remote=excluded.is_remote,
                        job_type=excluded.job_type,
                        experience_level=excluded.experience_level,
                        department=excluded.department,
                        posted_date=COALESCE(excluded.posted_date, jobs.posted_date),
                        last_seen_at=excluded.last_seen_at,
                        scraped_at=excluded.scraped_at,
                        status='live',
                        dedup_group_id=COALESCE(excluded.dedup_group_id, jobs.dedup_group_id),
                        min_salary_inr=COALESCE(excluded.min_salary_inr, jobs.min_salary_inr),
                        max_salary_inr=COALESCE(excluded.max_salary_inr, jobs.max_salary_inr);
                    """,
                    {
                        "id": job.id,
                        "source": job.source,
                        "source_type": job.source_type,
                        "company": job.company,
                        "company_id": company_id,
                        "title": job.title,
                        "location": job.location,
                        "url": job.url,
                        "description": job.description,
                        "is_remote": 1 if job.is_remote else 0,
                        "job_type": job.job_type,
                        "experience_level": job.experience_level,
                        "department": job.department,
                        "posted_date": job.posted_date,
                        "first_seen_at": now,
                        "last_seen_at": now,
                        "scraped_at": job.scraped_at,
                        "dedup_group_id": job.dedup_group_id,
                        "min_salary_inr": job.min_salary_inr,
                        "max_salary_inr": job.max_salary_inr,
                    },
                )

            # Mark missing previously-live jobs as closed
            closed_ids = [
                jid for jid, st in existing_map.items()
                if st == "live" and jid not in current_ids
            ]
            if closed_ids:
                placeholders = ",".join("?" for _ in closed_ids)
                conn.execute(
                    f"UPDATE jobs SET status = 'closed', last_seen_at = ? WHERE id IN ({placeholders})",
                    [now, *closed_ids],
                )

        return new_jobs, len(closed_ids)

    def query_jobs(
        self,
        job_filter: Optional[JobFilter] = None,
        status: str = "live",
        limit: int = 50,
        offset: int = 0,
        sort_by: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Query persisted jobs with parameterized SQL filters."""
        placeholders = ",".join("?" for _ in VALID_ATS_SOURCES)
        clauses = ["status = ?", f"LOWER(source) IN ({placeholders})"]
        params: List[Any] = [status, *VALID_ATS_SOURCES]

        if job_filter:
            if job_filter.keywords:
                kw_sub = []
                for kw in job_filter.keywords:
                    if kw.strip():
                        stems = keyword_stems(kw)
                        if stems:
                            stem_clauses = []
                            for stem in stems:
                                like = f"%{stem}%"
                                stem_clauses.append("(title LIKE ? OR department LIKE ? OR description LIKE ?)")
                                params.extend([like, like, like])
                            kw_sub.append("(" + " AND ".join(stem_clauses) + ")")
                if kw_sub:
                    clauses.append("(" + " OR ".join(kw_sub) + ")")

            if job_filter.exclude_keywords:
                for ex in job_filter.exclude_keywords:
                    if ex.strip():
                        clauses.append("title NOT LIKE ?")
                        params.append(f"%{ex.strip()}%")

            if job_filter.locations:
                loc_sub = []
                for loc in job_filter.locations:
                    for alias in expand_location_aliases(loc):
                        loc_sub.append("location LIKE ?")
                        params.append(f"%{alias}%")
                if loc_sub:
                    clauses.append("(" + " OR ".join(loc_sub) + ")")

            if job_filter.companies:
                comp_sub = []
                for c in job_filter.companies:
                    if c.strip():
                        comp_sub.append("(company LIKE ? OR company_id = ?)")
                        params.extend([f"%{c.strip()}%", c.strip().lower()])
                if comp_sub:
                    clauses.append("(" + " OR ".join(comp_sub) + ")")

            ats_val = normalize_filter_value(job_filter.ats_type)
            if ats_val:
                clauses.append("LOWER(source) = ?")
                params.append(ats_val)

            if job_filter.is_remote is not None:
                clauses.append("is_remote = ?")
                params.append(1 if job_filter.is_remote else 0)

            wm = normalize_filter_value(job_filter.work_mode)
            if wm == "remote":
                clauses.append("(is_remote = 1 OR LOWER(title || ' ' || COALESCE(location, '') || ' ' || COALESCE(description, '')) LIKE '%remote%' OR LOWER(title || ' ' || COALESCE(description, '')) LIKE '%wfh%')")
            elif wm == "hybrid":
                clauses.append("LOWER(title || ' ' || COALESCE(location, '') || ' ' || COALESCE(description, '')) LIKE '%hybrid%'")
            elif wm == "onsite":
                clauses.append("is_remote = 0 AND LOWER(title || ' ' || COALESCE(location, '') || ' ' || COALESCE(description, '')) NOT LIKE '%remote%' AND LOWER(title || ' ' || COALESCE(location, '') || ' ' || COALESCE(description, '')) NOT LIKE '%hybrid%'")

            jt = normalize_filter_value(job_filter.job_type)
            if jt:
                clauses.append("LOWER(job_type) = ?")
                params.append(jt)

            if job_filter.experience_level:
                target_exp = normalize_experience_level(job_filter.experience_level)
                if target_exp:
                    clauses.append("LOWER(experience_level) = ?")
                    params.append(target_exp)

            if job_filter.min_salary_inr is not None:
                clauses.append("COALESCE(max_salary_inr, min_salary_inr, 0) >= ?")
                params.append(job_filter.min_salary_inr)

            cutoff = compute_posted_after(job_filter.posted_after, job_filter.posted_within_hours)
            if cutoff:
                clauses.append(
                    "(posted_date IS NULL OR (LENGTH(posted_date) = 10 AND posted_date >= ?) OR (LENGTH(posted_date) > 10 AND posted_date >= ?))"
                )
                params.extend([cutoff[:10], cutoff])

        where_sql = " AND ".join(clauses)
        order_sql = (
            "COALESCE(max_salary_inr, min_salary_inr, 0) DESC, COALESCE(posted_date, first_seen_at, scraped_at) DESC"
            if (sort_by or "").lower() == "salary_desc"
            else "COALESCE(posted_date, first_seen_at, scraped_at) DESC"
        )
        params.extend([limit, offset])

        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM jobs
                WHERE {where_sql}
                ORDER BY {order_sql}
                LIMIT ? OFFSET ?
                """,
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    def stats(self) -> Dict[str, Any]:
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) AS c FROM jobs").fetchone()["c"]
            live = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE status = 'live'").fetchone()["c"]
            closed = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE status = 'closed'").fetchone()["c"]
            return {"total_jobs": total, "live_jobs": live, "closed_jobs": closed}
