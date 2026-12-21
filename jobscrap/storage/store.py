"""SQLite persistence store with incremental new-job detection and filtered search."""

import contextlib
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Tuple
import uuid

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
    "personio", "recruitee", "breezy", "teamtailor", "paylocity", "paycom",
    "ukg", "dayforce", "icims", "oraclecloud", "taleo", "successfactors",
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
        conn.execute("PRAGMA busy_timeout=5000;")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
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
                work_mode TEXT DEFAULT 'onsite',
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
                "work_mode": "ALTER TABLE jobs ADD COLUMN work_mode TEXT DEFAULT 'onsite';",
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
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_work_mode ON jobs(work_mode);")
            conn.execute("""
            CREATE TABLE IF NOT EXISTS watches (
                id TEXT PRIMARY KEY,
                name TEXT,
                filter_json TEXT NOT NULL,
                webhook_url TEXT NOT NULL,
                created_at TEXT NOT NULL,
                last_notified_at TEXT
            );
            """)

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
            CREATE TABLE IF NOT EXISTS company_sync_state (
                company_id TEXT PRIMARY KEY,
                last_synced_at TEXT,
                payload_hash TEXT,
                etag TEXT,
                last_modified TEXT,
                consecutive_failures INTEGER DEFAULT 0,
                last_error TEXT
            );
            """)

            conn.execute("DROP TRIGGER IF EXISTS jobs_au;")
            conn.execute("""
            CREATE TRIGGER IF NOT EXISTS jobs_au AFTER UPDATE OF title, department, company, skills, description ON jobs BEGIN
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

    def get_sync_state(self, company_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM company_sync_state WHERE company_id = ?",
                (company_id,),
            ).fetchone()
            return dict(row) if row else None

    def update_sync_state(
        self,
        company_id: str,
        *,
        payload_hash: Optional[str] = None,
        etag: Optional[str] = None,
        last_modified: Optional[str] = None,
        failed: bool = False,
        error: Optional[str] = None,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            if failed:
                conn.execute(
                    """
                    INSERT INTO company_sync_state (company_id, last_synced_at, consecutive_failures, last_error)
                    VALUES (?, ?, 1, ?)
                    ON CONFLICT(company_id) DO UPDATE SET
                        last_synced_at = excluded.last_synced_at,
                        consecutive_failures = company_sync_state.consecutive_failures + 1,
                        last_error = excluded.last_error
                    """,
                    (company_id, now, (error or "")[:500]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO company_sync_state (company_id, last_synced_at, payload_hash, etag, last_modified, consecutive_failures, last_error)
                    VALUES (?, ?, ?, ?, ?, 0, NULL)
                    ON CONFLICT(company_id) DO UPDATE SET
                        last_synced_at = excluded.last_synced_at,
                        payload_hash = COALESCE(excluded.payload_hash, company_sync_state.payload_hash),
                        etag = COALESCE(excluded.etag, company_sync_state.etag),
                        last_modified = COALESCE(excluded.last_modified, company_sync_state.last_modified),
                        consecutive_failures = 0,
                        last_error = NULL
                    """,
                    (company_id, now, payload_hash, etag, last_modified),
                )

    def should_skip_sync(self, company_id: str, freshness_ttl_seconds: Optional[int] = None) -> bool:
        """Check SWR freshness TTL or circuit-breaker backoff."""
        st = self.get_sync_state(company_id)
        if not st or not st.get("last_synced_at"):
            return False
        try:
            last_dt = datetime.fromisoformat(st["last_synced_at"].replace("Z", "+00:00"))
        except Exception:
            return False
        age = (datetime.now(timezone.utc) - last_dt).total_seconds()
        failures = int(st.get("consecutive_failures") or 0)
        if failures >= 3:
            backoff = min(86400, 300 * (2 ** min(failures - 3, 6)))
            if age < backoff:
                return True
        if freshness_ttl_seconds is not None and age < freshness_ttl_seconds:
            return True
        return False

    def sync_company_jobs(self, company_id: str, jobs: List[JobListing]) -> Tuple[List[JobListing], int]:
        """
        Persist fetched jobs for a company, returning (newly_seen_jobs, closed_count).
        Short-circuits FTS5 trigger churn when payload hash is unchanged.
        """
        now = datetime.now(timezone.utc).isoformat()
        new_jobs: List[JobListing] = []
        current_ids = {j.id for j in jobs}

        digest_src = "|".join(sorted(f"{j.id}:{j.title}:{j.location}:{len(j.description)}" for j in jobs))
        payload_hash = hashlib.blake2b(digest_src.encode("utf-8"), digest_size=16).hexdigest()

        with self._connect() as conn:
            state_row = conn.execute(
                "SELECT payload_hash FROM company_sync_state WHERE company_id = ?",
                (company_id,),
            ).fetchone()
            existing_rows = conn.execute(
                "SELECT id, status FROM jobs WHERE company_id = ?",
                (company_id,),
            ).fetchall()
            existing_map = {r["id"]: r["status"] for r in existing_rows}

            if (
                state_row
                and state_row["payload_hash"] == payload_hash
                and set(existing_map.keys()) == current_ids
                and all(st == "live" for st in existing_map.values())
            ):
                conn.execute(
                    "UPDATE jobs SET last_seen_at = ? WHERE company_id = ? AND status = 'live'",
                    (now, company_id),
                )
                conn.execute(
                    "UPDATE company_sync_state SET last_synced_at = ?, consecutive_failures = 0, last_error = NULL WHERE company_id = ?",
                    (now, company_id),
                )
                return [], 0

            for job in jobs:
                is_new = job.id not in existing_map or existing_map.get(job.id) == "closed"
                if is_new:
                    new_jobs.append(job)

                conn.execute(
                    """
                    INSERT INTO jobs (
                        id, source, source_type, company, company_id, title, location, url,
                        description, is_remote, work_mode, job_type, experience_level, department,
                        posted_date, first_seen_at, last_seen_at, scraped_at, status,
                        dedup_group_id, min_salary_inr, max_salary_inr,
                        skills, min_yoe, max_yoe, visa_sponsored, country, summary
                    ) VALUES (
                        :id, :source, :source_type, :company, :company_id, :title, :location, :url,
                        :description, :is_remote, :work_mode, :job_type, :experience_level, :department,
                        :posted_date, :first_seen_at, :last_seen_at, :scraped_at, 'live',
                        :dedup_group_id, :min_salary_inr, :max_salary_inr,
                        :skills, :min_yoe, :max_yoe, :visa_sponsored, :country, :summary
                    ) ON CONFLICT(id) DO UPDATE SET
                        title=excluded.title,
                        location=excluded.location,
                        url=excluded.url,
                        description=excluded.description,
                        is_remote=excluded.is_remote,
                        work_mode=excluded.work_mode,
                        job_type=excluded.job_type,
                        experience_level=excluded.experience_level,
                        department=excluded.department,
                        posted_date=COALESCE(excluded.posted_date, jobs.posted_date),
                        first_seen_at=CASE WHEN jobs.status = 'closed' THEN excluded.first_seen_at ELSE jobs.first_seen_at END,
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
                        "work_mode": job.work_mode or ("remote" if job.is_remote else "onsite"),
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

            conn.execute(
                """
                INSERT INTO company_sync_state (company_id, last_synced_at, payload_hash, consecutive_failures, last_error)
                VALUES (?, ?, ?, 0, NULL)
                ON CONFLICT(company_id) DO UPDATE SET
                    last_synced_at = excluded.last_synced_at,
                    payload_hash = excluded.payload_hash,
                    consecutive_failures = 0,
                    last_error = NULL
                """,
                (company_id, now, payload_hash),
            )

        return new_jobs, len(closed_ids)

    def query_jobs(
        self,
        job_filter: Optional[JobFilter] = None,
        status: str = "live",
        limit: int = 50,
        offset: int = 0,
        sort_by: Optional[str] = None,
        matching_company_ids: Optional[List[str]] = None,
        collapse_duplicates: bool = False,
        include_snippets: bool = False,
    ) -> List[Dict[str, Any]]:
        """Query persisted jobs with FTS5 BM25 ranking and parameterized SQL filters."""
        placeholders = ",".join("?" for _ in VALID_ATS_SOURCES)
        clauses = ["j.status = ?", f"LOWER(j.source) IN ({placeholders})"]
        params: List[Any] = [status, *VALID_ATS_SOURCES]
        fts_expr: Optional[str] = None
        join_fts = ""
        fts_param_idx: Optional[int] = None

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
                if job_filter.title_only:
                    fts_expr = f"title : ({fts_expr})"
                join_fts = "JOIN jobs_fts f ON j.rowid = f.rowid"
                clauses.append("jobs_fts MATCH ?")
                fts_param_idx = len(params)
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

            if matching_company_ids is not None:
                if not matching_company_ids:
                    return []
                if len(matching_company_ids) > 500:
                    clauses.append("LOWER(COALESCE(j.company_id, '')) IN (SELECT value FROM json_each(?))")
                    params.append(json.dumps([cid.lower() for cid in matching_company_ids]))
                else:
                    cid_ph = ",".join("?" for _ in matching_company_ids)
                    clauses.append(f"LOWER(COALESCE(j.company_id, '')) IN ({cid_ph})")
                    params.extend(cid.lower() for cid in matching_company_ids)

            if job_filter.department:
                depts = split_multi_values(job_filter.department)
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
                    loc_sql = "(" + " OR ".join(loc_sub) + ")"
                    if job_filter.include_remote:
                        clauses.append(f"({loc_sql} OR j.is_remote = 1 OR LOWER(COALESCE(j.location,'')) LIKE '%remote%')")
                    else:
                        clauses.append(loc_sql)

            pt = normalize_filter_value(job_filter.portal_type)
            if pt == "custom":
                clauses.append("LOWER(j.source) IN ('custom', 'jsonld')")
            elif pt == "ats":
                clauses.append("LOWER(j.source) NOT IN ('custom', 'jsonld')")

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
                wm_ph = ",".join("?" for _ in wms)
                clauses.append(
                    f"(LOWER(COALESCE(j.work_mode, CASE WHEN j.is_remote = 1 THEN 'remote' ELSE 'onsite' END)) IN ({wm_ph}))"
                )
                params.extend(wms)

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
                job_filter.posted_within_days or job_filter.max_age_days,
            )
            if cutoff:
                clauses.append(
                    "(j.posted_date IS NULL OR (LENGTH(j.posted_date) = 10 AND j.posted_date >= ?) OR (LENGTH(j.posted_date) > 10 AND j.posted_date >= ?))"
                )
                params.extend([cutoff[:10], cutoff])

        where_sql = " AND ".join(clauses)
        sort_l = (sort_by or "").lower()
        use_fts_rank = bool(join_fts and not collapse_duplicates)
        if sort_l == "salary_desc":
            order_sql = "COALESCE(j.max_salary_inr, j.min_salary_inr, 0) DESC, COALESCE(j.posted_date, j.first_seen_at, j.scraped_at) DESC"
        elif (sort_l == "relevance" or (use_fts_rank and not sort_l)) and use_fts_rank:
            order_sql = "bm25(jobs_fts) ASC, COALESCE(j.posted_date, j.first_seen_at, j.scraped_at) DESC"
        else:
            order_sql = "COALESCE(j.posted_date, j.first_seen_at, j.scraped_at) DESC"

        group_sql = "GROUP BY COALESCE(j.dedup_group_id, j.id)" if collapse_duplicates else ""
        snippet_col = (
            ", snippet(jobs_fts, 4, '<b>', '</b>', '...', 24) AS snippet"
            if (include_snippets and join_fts and not collapse_duplicates)
            else ""
        )
        sql_query = f"""
            SELECT j.*{snippet_col} FROM jobs j
            {join_fts}
            WHERE {where_sql}
            {group_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
        """
        params.extend([limit, offset])

        with self._connect() as conn:
            try:
                rows = conn.execute(sql_query, params).fetchall()
            except sqlite3.OperationalError:
                # Safe fallback if FTS5 query contains unsupported syntax
                if join_fts:
                    clean_clauses = [c for c in clauses if "jobs_fts MATCH" not in c]
                    clean_params = [
                        p for i, p in enumerate(params[:-2]) if i != fts_param_idx
                    ] + params[-2:]
                    rows = conn.execute(
                        f"SELECT j.* FROM jobs j WHERE {' AND '.join(clean_clauses)} {group_sql} ORDER BY COALESCE(j.posted_date, j.first_seen_at, j.scraped_at) DESC LIMIT ? OFFSET ?",
                        clean_params,
                    ).fetchall()
                else:
                    raise

            now_dt = datetime.now(timezone.utc)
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
                first_seen = d.get("first_seen_at") or d.get("scraped_at")
                if first_seen:
                    try:
                        fs_dt = datetime.fromisoformat(str(first_seen).replace("Z", "+00:00"))
                        if fs_dt.tzinfo is None:
                            fs_dt = fs_dt.replace(tzinfo=timezone.utc)
                        age_days = max(0, (now_dt - fs_dt).days)
                        d["age_days"] = age_days
                        # Deterministic hiring likelihood & ghost-job risk from age + posted_date
                        score = 95
                        if age_days >= 60:
                            score -= 45
                        elif age_days >= 30:
                            score -= 20
                        if not d.get("posted_date"):
                            score -= 10
                        d["hiring_likelihood_score"] = max(10, score)
                        d["ghost_risk"] = "high" if score < 55 else ("medium" if score < 80 else "low")
                    except Exception:
                        d["age_days"] = None
                        d["hiring_likelihood_score"] = 70
                        d["ghost_risk"] = "medium"
                out.append(d)
            return out

    def facets(self, limit: int = 20) -> Dict[str, Any]:
        """Return live facet counts from stored jobs using SQL aggregation."""
        with self._connect() as conn:
            def _group(col: str) -> Dict[str, int]:
                rows = conn.execute(
                    f"SELECT COALESCE(NULLIF({col}, ''), 'unknown') AS k, COUNT(*) AS c FROM jobs WHERE status = 'live' GROUP BY k ORDER BY c DESC LIMIT ?",
                    (limit,),
                ).fetchall()
                return {r["k"]: r["c"] for r in rows}

            remote_cnt = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE status = 'live' AND is_remote = 1").fetchone()["c"]
            onsite_cnt = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE status = 'live' AND is_remote = 0").fetchone()["c"]

            top_skills: Dict[str, int] = {}
            try:
                skill_rows = conn.execute(
                    """
                    SELECT value AS sk, COUNT(*) AS c
                    FROM jobs, json_each(jobs.skills)
                    WHERE jobs.status = 'live' AND jobs.skills IS NOT NULL AND jobs.skills != '[]'
                    GROUP BY value ORDER BY c DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
                top_skills = {r["sk"]: r["c"] for r in skill_rows}
            except sqlite3.OperationalError:
                pass

            return {
                "ats_engines": _group("source"),
                "experience_levels": _group("experience_level"),
                "job_types": _group("job_type"),
                "work_modes": {"remote": remote_cnt, "onsite": onsite_cnt},
                "top_locations": _group("location"),
                "countries": _group("country"),
                "top_skills": top_skills,
            }

    def hiring_velocity(self, days: int = 7, limit: int = 20) -> List[Dict[str, Any]]:
        """Compute company hiring velocity (newly opened vs closed roles) from stored history."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    company,
                    COALESCE(company_id, LOWER(company)) AS company_id,
                    SUM(CASE WHEN status = 'live' THEN 1 ELSE 0 END) AS live_count,
                    SUM(CASE WHEN first_seen_at >= ? THEN 1 ELSE 0 END) AS opened_recent,
                    SUM(CASE WHEN status = 'closed' AND last_seen_at >= ? THEN 1 ELSE 0 END) AS closed_recent
                FROM jobs
                GROUP BY company
                HAVING live_count > 0 OR opened_recent > 0
                ORDER BY opened_recent DESC, live_count DESC
                LIMIT ?
                """,
                (cutoff, cutoff, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            if isinstance(d.get("skills"), str):
                try:
                    d["skills"] = json.loads(d["skills"])
                except Exception:
                    d["skills"] = []
            return d

    def update_job_description(
        self,
        job_id: str,
        description: str,
        skills: List[str],
        min_yoe: Optional[int],
        max_yoe: Optional[int],
        visa_sponsored: Optional[bool],
        summary: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE jobs SET
                    description = ?,
                    skills = ?,
                    min_yoe = COALESCE(?, min_yoe),
                    max_yoe = COALESCE(?, max_yoe),
                    visa_sponsored = COALESCE(?, visa_sponsored),
                    summary = ?
                WHERE id = ?
                """,
                (
                    description,
                    json.dumps(skills or []),
                    min_yoe,
                    max_yoe,
                    None if visa_sponsored is None else (1 if visa_sponsored else 0),
                    summary,
                    job_id,
                ),
            )

    def add_watch(self, name: str, filter_dict: Dict[str, Any], webhook_url: str) -> Dict[str, Any]:
        wid = str(uuid.uuid4())[:8]
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO watches (id, name, filter_json, webhook_url, created_at) VALUES (?, ?, ?, ?, ?)",
                (wid, name, json.dumps(filter_dict), webhook_url, now),
            )
        return {"id": wid, "name": name, "filter": filter_dict, "webhook_url": webhook_url, "created_at": now}

    def list_watches(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM watches ORDER BY created_at DESC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["filter"] = json.loads(d.pop("filter_json"))
                out.append(d)
            return out

    def delete_watch(self, watch_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM watches WHERE id = ?", (watch_id,))
            return cur.rowcount > 0

    def stats(self) -> Dict[str, Any]:
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) AS c FROM jobs").fetchone()["c"]
            live = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE status = 'live'").fetchone()["c"]
            closed = conn.execute("SELECT COUNT(*) AS c FROM jobs WHERE status = 'closed'").fetchone()["c"]
            return {"total_jobs": total, "live_jobs": live, "closed_jobs": closed}
