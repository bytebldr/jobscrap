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
    normalize_experience_level,
    normalize_filter_value,
    split_multi_values,
)
from jobscrap.core.query import keyword_stems, parse_query


def _resolve_default_db() -> Path:
    env_path = os.getenv("JOBSCRAP_DB_PATH")
    if env_path:
        return Path(env_path)
    repo_root = Path(__file__).resolve().parent.parent.parent
    if (repo_root / "pyproject.toml").exists():
        return repo_root / "jobs.db"
    return Path.cwd() / "jobs.db"


DEFAULT_JOBS_DB = _resolve_default_db()
VALID_ATS_SOURCES = (
    "greenhouse", "lever", "ashby", "smartrecruiters", "workday",
    "custom", "jsonld", "workable", "bamboohr", "rippling", "dover", "darwinbox", "zohorecruit",
)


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
                max_salary_inr INTEGER,
                skills TEXT,
                min_yoe INTEGER,
                max_yoe INTEGER,
                visa_sponsored INTEGER,
                country TEXT,
                summary TEXT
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
                "skills": "ALTER TABLE jobs ADD COLUMN skills TEXT;",
                "min_yoe": "ALTER TABLE jobs ADD COLUMN min_yoe INTEGER;",
                "max_yoe": "ALTER TABLE jobs ADD COLUMN max_yoe INTEGER;",
                "visa_sponsored": "ALTER TABLE jobs ADD COLUMN visa_sponsored INTEGER;",
                "country": "ALTER TABLE jobs ADD COLUMN country TEXT;",
                "summary": "ALTER TABLE jobs ADD COLUMN summary TEXT;",
            }
            for col, ddl in migrations.items():
                if col not in existing_cols:
                    conn.execute(ddl)

            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs(company);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_company_id ON jobs(company_id);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_title ON jobs(title);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_first_seen ON jobs(first_seen_at);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_country ON jobs(country);")

            fts_existed = bool(
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='jobs_fts'"
                ).fetchone()
            )
            # FTS5 full-text search index with BM25 ranking
            conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS jobs_fts USING fts5(
                title, department, company, skills, description,
                content='jobs', content_rowid='rowid'
            );
            """)
            conn.execute("""
            CREATE TRIGGER IF NOT EXISTS jobs_ai AFTER INSERT ON jobs BEGIN
                INSERT INTO jobs_fts(rowid, title, department, company, skills, description)
                VALUES (new.rowid, new.title, COALESCE(new.department,''), new.company, COALESCE(new.skills,''), COALESCE(new.description,''));
            END;
            """)
            conn.execute("""
            CREATE TRIGGER IF NOT EXISTS jobs_ad AFTER DELETE ON jobs BEGIN
                INSERT INTO jobs_fts(jobs_fts, rowid, title, department, company, skills, description)
                VALUES ('delete', old.rowid, old.title, COALESCE(old.department,''), old.company, COALESCE(old.skills,''), COALESCE(old.description,''));
            END;
            """)
            conn.execute("""
            CREATE TRIGGER IF NOT EXISTS jobs_au AFTER UPDATE ON jobs BEGIN
                INSERT INTO jobs_fts(jobs_fts, rowid, title, department, company, skills, description)
                VALUES ('delete', old.rowid, old.title, COALESCE(old.department,''), old.company, COALESCE(old.skills,''), COALESCE(old.description,''));
                INSERT INTO jobs_fts(rowid, title, department, company, skills, description)
                VALUES (new.rowid, new.title, COALESCE(new.department,''), new.company, COALESCE(new.skills,''), COALESCE(new.description,''));
            END;
            """)

            # Purge any legacy third-party aggregator rows (naukri, shine, indeed, instahyre, etc.)
            placeholders = ",".join("?" for _ in VALID_ATS_SOURCES)
            conn.execute(
                f"DELETE FROM jobs WHERE LOWER(source) NOT IN ({placeholders})",
                VALID_ATS_SOURCES,
            )

            # Rebuild FTS5 index when migrating an existing populated jobs table
            if not fts_existed:
                job_cnt = conn.execute("SELECT COUNT(*) AS c FROM jobs").fetchone()["c"]
                if job_cnt > 0:
                    conn.execute("INSERT INTO jobs_fts(jobs_fts) VALUES('rebuild');")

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
                        dedup_group_id, min_salary_inr, max_salary_inr,
                        skills, min_yoe, max_yoe, visa_sponsored, country, summary
                    ) VALUES (
                        :id, :source, :source_type, :company, :company_id, :title, :location, :url,
                        :description, :is_remote, :job_type, :experience_level, :department,
                        :posted_date, :first_seen_at, :last_seen_at, :scraped_at, 'live',
                        :dedup_group_id, :min_salary_inr, :max_salary_inr,
                        :skills, :min_yoe, :max_yoe, :visa_sponsored, :country, :summary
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
                        max_salary_inr=COALESCE(excluded.max_salary_inr, jobs.max_salary_inr),
                        skills=excluded.skills,
                        min_yoe=COALESCE(excluded.min_yoe, jobs.min_yoe),
                        max_yoe=COALESCE(excluded.max_yoe, jobs.max_yoe),
                        visa_sponsored=COALESCE(excluded.visa_sponsored, jobs.visa_sponsored),
                        country=COALESCE(excluded.country, jobs.country),
                        summary=COALESCE(NULLIF(excluded.summary, ''), jobs.summary);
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
                        "skills": json.dumps(job.skills or []),
                        "min_yoe": job.min_yoe,
                        "max_yoe": job.max_yoe,
                        "visa_sponsored": None if job.visa_sponsored is None else (1 if job.visa_sponsored else 0),
                        "country": job.country,
                        "summary": job.summary or "",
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
        """Query persisted jobs with FTS5 BM25 ranking and parameterized SQL filters."""
        placeholders = ",".join("?" for _ in VALID_ATS_SOURCES)
        clauses = ["j.status = ?", f"LOWER(j.source) IN ({placeholders})"]
        params: List[Any] = [status, *VALID_ATS_SOURCES]
        fts_expr: Optional[str] = None
        join_fts = ""

        if job_filter:
            pq = job_filter.parsed_query()
            if pq and not pq.is_empty():
                fts_expr = pq.to_fts5()
                for ex in pq.exclude_terms:
                    clauses.append("LOWER(j.title) NOT LIKE ?")
                    params.append(f"%{ex}%")
            elif job_filter.keywords:
                kw_expr_parts = []
                for kw in job_filter.keywords:
                    if kw.strip():
                        p_kw = parse_query(kw)
                        part = p_kw.to_fts5()
                        if part:
                            kw_expr_parts.append(part)
                if kw_expr_parts:
                    fts_expr = " OR ".join(f"({p})" for p in kw_expr_parts)

            if fts_expr:
                join_fts = "JOIN jobs_fts f ON j.rowid = f.rowid"
                clauses.append("jobs_fts MATCH ?")
                params.append(fts_expr)

            if job_filter.exclude_keywords:
                for ex in job_filter.exclude_keywords:
                    if ex.strip():
                        clauses.append("j.title NOT LIKE ?")
                        params.append(f"%{ex.strip()}%")

            if job_filter.skills:
                for sk in job_filter.skills:
                    if sk.strip():
                        like_sk = f"%{sk.strip()}%"
                        clauses.append("(j.skills LIKE ? OR j.title LIKE ? OR j.description LIKE ?)")
                        params.extend([like_sk, like_sk, like_sk])

            if job_filter.department:
                depts = job_filter.department if isinstance(job_filter.department, list) else split_multi_values(job_filter.department)
                if depts:
                    dept_sub = []
                    for d in depts:
                        dept_sub.append("(j.department LIKE ? OR j.title LIKE ?)")
                        params.extend([f"%{d}%", f"%{d}%"])
                    clauses.append("(" + " OR ".join(dept_sub) + ")")

            if job_filter.locations:
                loc_sub = []
                for loc in job_filter.locations:
                    for alias in expand_location_aliases(loc):
                        loc_sub.append("j.location LIKE ?")
                        params.append(f"%{alias}%")
                if loc_sub:
                    clauses.append("(" + " OR ".join(loc_sub) + ")")

            country_val = normalize_filter_value(job_filter.country)
            if country_val:
                clauses.append("(LOWER(COALESCE(j.country,'')) LIKE ? OR LOWER(COALESCE(j.location,'')) LIKE ?)")
                params.extend([f"%{country_val}%", f"%{country_val}%"])

            if job_filter.companies:
                comp_sub = []
                for c in job_filter.companies:
                    if c.strip():
                        comp_sub.append("(j.company LIKE ? OR j.company_id = ?)")
                        params.extend([f"%{c.strip()}%", c.strip().lower()])
                if comp_sub:
                    clauses.append("(" + " OR ".join(comp_sub) + ")")

            if job_filter.exclude_companies:
                for ex_c in job_filter.exclude_companies:
                    if ex_c.strip():
                        clauses.append("LOWER(j.company) NOT LIKE ?")
                        params.append(f"%{ex_c.strip().lower()}%")

            ats_list = split_multi_values(job_filter.ats_type)
            if ats_list:
                ats_ph = ",".join("?" for _ in ats_list)
                clauses.append(f"LOWER(j.source) IN ({ats_ph})")
                params.extend(ats_list)

            if job_filter.is_remote is not None:
                clauses.append("j.is_remote = ?")
                params.append(1 if job_filter.is_remote else 0)

            wms = split_multi_values(job_filter.work_mode)
            if wms:
                wm_sub = []
                for wm in wms:
                    if wm == "remote":
                        wm_sub.append("(j.is_remote = 1 OR LOWER(j.title || ' ' || COALESCE(j.location, '') || ' ' || COALESCE(j.description, '')) LIKE '%remote%' OR LOWER(j.title || ' ' || COALESCE(j.description, '')) LIKE '%wfh%')")
                    elif wm == "hybrid":
                        wm_sub.append("LOWER(j.title || ' ' || COALESCE(j.location, '') || ' ' || COALESCE(j.description, '')) LIKE '%hybrid%'")
                    elif wm == "onsite":
                        wm_sub.append("(j.is_remote = 0 AND LOWER(j.title || ' ' || COALESCE(j.location, '') || ' ' || COALESCE(j.description, '')) NOT LIKE '%remote%' AND LOWER(j.title || ' ' || COALESCE(j.location, '') || ' ' || COALESCE(j.description, '')) NOT LIKE '%hybrid%')")
                if wm_sub:
                    clauses.append("(" + " OR ".join(wm_sub) + ")")

            jts = split_multi_values(job_filter.job_type)
            if jts:
                jt_ph = ",".join("?" for _ in jts)
                clauses.append(f"LOWER(j.job_type) IN ({jt_ph})")
                params.extend(jts)

            exps = [normalize_experience_level(e) for e in split_multi_values(job_filter.experience_level)]
            exps = [e for e in exps if e]
            if exps:
                exp_ph = ",".join("?" for _ in exps)
                clauses.append(f"LOWER(j.experience_level) IN ({exp_ph})")
                params.extend(exps)

            if job_filter.min_yoe is not None:
                clauses.append("(j.max_yoe IS NULL OR j.max_yoe >= ?)")
                params.append(job_filter.min_yoe)
            if job_filter.max_yoe is not None:
                clauses.append("(j.min_yoe IS NULL OR j.min_yoe <= ?)")
                params.append(job_filter.max_yoe)

            if job_filter.visa_sponsored is not None:
                clauses.append("j.visa_sponsored = ?")
                params.append(1 if job_filter.visa_sponsored else 0)

            if job_filter.min_salary_inr is not None:
                clauses.append("COALESCE(j.max_salary_inr, j.min_salary_inr, 0) >= ?")
                params.append(job_filter.min_salary_inr)

            cutoff = compute_posted_after(
                job_filter.posted_after,
                job_filter.posted_within_hours,
                job_filter.posted_within_days,
            )
            if cutoff:
                clauses.append(
                    "(j.posted_date IS NULL OR (LENGTH(j.posted_date) = 10 AND j.posted_date >= ?) OR (LENGTH(j.posted_date) > 10 AND j.posted_date >= ?))"
                )
                params.extend([cutoff[:10], cutoff])

        where_sql = " AND ".join(clauses)
        sort_l = (sort_by or "").lower()
        if sort_l == "salary_desc":
            order_sql = "COALESCE(j.max_salary_inr, j.min_salary_inr, 0) DESC, COALESCE(j.posted_date, j.first_seen_at, j.scraped_at) DESC"
        elif (sort_l == "relevance" or (fts_expr and not sort_l)) and join_fts:
            order_sql = "bm25(jobs_fts) ASC, COALESCE(j.posted_date, j.first_seen_at, j.scraped_at) DESC"
        else:
            order_sql = "COALESCE(j.posted_date, j.first_seen_at, j.scraped_at) DESC"

        params.extend([limit, offset])

        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT j.* FROM jobs j
                {join_fts}
                WHERE {where_sql}
                ORDER BY {order_sql}
                LIMIT ? OFFSET ?
                """,
                params,
            ).fetchall()
            out: List[Dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                if isinstance(d.get("skills"), str):
                    try:
                        d["skills"] = json.loads(d["skills"])
                    except Exception:
                        d["skills"] = []
                if d.get("visa_sponsored") is not None:
                    d["visa_sponsored"] = bool(d["visa_sponsored"])
                out.append(d)
            return out

    def facets(self, limit: int = 20) -> Dict[str, Any]:
        """Return live facet counts from stored jobs for UI filter dropdowns."""
        with self._connect() as conn:
            def _group(col: str) -> Dict[str, int]:
                rows = conn.execute(
                    f"SELECT COALESCE(NULLIF({col}, ''), 'unknown') AS k, COUNT(*) AS c FROM jobs WHERE status = 'live' GROUP BY k ORDER BY c DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                return {r["k"]: r["c"] for r in rows}

            remote_cnt = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE status = 'live' AND is_remote = 1").fetchone()["c"]
            onsite_cnt = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE status = 'live' AND is_remote = 0").fetchone()["c"]

            skill_counts: Dict[str, int] = {}
            for row in conn.execute("SELECT skills FROM jobs WHERE status = 'live' AND skills IS NOT NULL").fetchall():
                try:
                    for sk in json.loads(row["skills"]):
                        skill_counts[sk] = skill_counts.get(sk, 0) + 1
                except Exception:
                    continue
            top_skills = dict(sorted(skill_counts.items(), key=lambda x: x[1], reverse=True)[:limit])

            return {
                "ats_engines": _group("source"),
                "experience_levels": _group("experience_level"),
                "job_types": _group("job_type"),
                "work_modes": {"remote": remote_cnt, "onsite": onsite_cnt},
                "top_locations": _group("location"),
                "countries": _group("country"),
                "top_skills": top_skills,
            }

    def stats(self) -> Dict[str, Any]:
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) AS c FROM jobs").fetchone()["c"]
            live = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE status = 'live'").fetchone()["c"]
            closed = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE status = 'closed'").fetchone()["c"]
            return {"total_jobs": total, "live_jobs": live, "closed_jobs": closed}
