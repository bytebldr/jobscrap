"""Master Indian & Global Tech Company Registry and In-Memory Indexer."""

import json
import logging
from pathlib import Path
import re
import sqlite3
from typing import Dict, List, Optional
from jobscrap.core.models import CompanyProfile

logger = logging.getLogger("company_catalog")

CATALOG_FILE = Path(__file__).parent / "companies.json"
ATS_CATALOG_FILE = Path(__file__).parent / "ats_companies.json"
CUSTOM_CATALOG_FILE = Path(__file__).parent / "custom_portals.json"
CATALOG_DB = Path(__file__).parent / "companies.db"

class CompanyCatalog:
    """Fast indexed in-memory catalog and SQLite FTS5 search engine for global & Indian companies."""

    def __init__(self, catalog_path: Optional[Path] = None, db_path: Optional[Path] = None):
        self._explicit_path = catalog_path is not None
        self.path = catalog_path or CATALOG_FILE
        self.ats_path = self.path.parent / "ats_companies.json" if self._explicit_path else ATS_CATALOG_FILE
        self.custom_path = self.path.parent / "custom_portals.json" if self._explicit_path else CUSTOM_CATALOG_FILE
        self.db_path = db_path or (self.path.parent / "companies.db" if self.path else CATALOG_DB)
        self._companies_by_id: Dict[str, CompanyProfile] = {}
        self._companies_by_name: Dict[str, CompanyProfile] = {}
        self._companies_by_domain: Dict[str, CompanyProfile] = {}
        self._companies_by_tier: Dict[int, List[CompanyProfile]] = {}
        self._load()

    def _index_profile(self, profile: CompanyProfile) -> None:
        self._companies_by_id[profile.id.lower()] = profile
        self._companies_by_name[profile.name.lower()] = profile
        self._companies_by_domain[profile.domain.lower()] = profile
        self._companies_by_tier.setdefault(profile.tier, []).append(profile)

    def _load_file(self, path: Path) -> None:
        if not path.exists():
            return
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for item in data:
            profile = CompanyProfile(
                id=item["id"],
                name=item["name"],
                domain=item["domain"],
                careers_url=item["careers_url"],
                industry=item.get("industry", "Technology"),
                hq_location=item.get("hq_location", "India"),
                tier=item.get("tier", 1),
                ats_type=item.get("ats_type", "custom"),
                ats_identifier=item.get("ats_identifier"),
                api_endpoint=item.get("api_endpoint"),
                is_verified=item.get("is_verified", True),
                tags=item.get("tags", []),
            )
            self._index_profile(profile)

    def _load(self):
        if not self._explicit_path and (self.ats_path.exists() or self.custom_path.exists()):
            self._load_file(self.ats_path)
            self._load_file(self.custom_path)
        else:
            self._load_file(self.path)

    def get(self, query: str) -> Optional[CompanyProfile]:
        """Look up a company by exact or fuzzy name, ID, or domain."""
        q = query.strip().lower()
        if q in self._companies_by_id:
            return self._companies_by_id[q]
        if q in self._companies_by_name:
            return self._companies_by_name[q]
        if q in self._companies_by_domain:
            return self._companies_by_domain[q]
        
        # Substring search
        for name, profile in self._companies_by_name.items():
            if q in name or name in q:
                return profile
        for domain, profile in self._companies_by_domain.items():
            if q in domain:
                return profile
        return None

    def search(
        self,
        query: Optional[str] = None,
        industry: Optional[str] = None,
        ats_type: Optional[str] = None,
        tier: Optional[int] = None,
        portal_type: Optional[str] = None,
    ) -> List[CompanyProfile]:
        """Filter companies by query term, industry, ats_type, tier, or portal_type ('ats'|'custom')."""
        results = list(self._companies_by_tier.get(tier, [])) if tier is not None else list(self._companies_by_id.values())
        if query:
            q = query.lower()
            results = [
                c for c in results
                if q in c.name.lower() or q in c.domain.lower() or any(q in t.lower() for t in c.tags)
            ]
        if industry:
            ind = industry.lower()
            results = [c for c in results if ind in c.industry.lower()]
        if ats_type:
            at = ats_type.lower()
            results = [c for c in results if c.ats_type.lower() == at]
        if portal_type:
            pt = portal_type.strip().lower()
            if pt == "custom":
                results = [c for c in results if c.ats_type.lower() == "custom"]
            elif pt == "ats":
                results = [c for c in results if c.ats_type.lower() != "custom"]
        return results

    def search_fts(
        self,
        query: str,
        limit: int = 50,
        industry: Optional[str] = None,
        ats_type: Optional[str] = None,
        tier: Optional[int] = None,
    ) -> List[CompanyProfile]:
        """Fast full-text search across companies using SQLite FTS5 index with ranked BM25 scoring."""
        if not query or not query.strip():
            return self.search(industry=industry, ats_type=ats_type, tier=tier)[:limit]

        if not self.db_path.exists():
            return self.search(query=query, industry=industry, ats_type=ats_type, tier=tier)[:limit]

        cleaned = re.sub(r"[^\w\s*]", " ", query).strip()
        if not cleaned:
            return []

        # Build prefix match tokens for FTS5 (e.g. "fintech*" "pay*")
        terms = [f'"{term}"*' for term in cleaned.split() if term]
        fts_query = " ".join(terms)

        try:
            sql = (
                "SELECT c.id FROM companies c "
                "JOIN companies_fts f ON c.id = f.id "
                "WHERE companies_fts MATCH ?"
            )
            sql_params: List[object] = [fts_query]
            if industry and industry.strip():
                sql += " AND LOWER(COALESCE(c.industry, '')) LIKE ?"
                sql_params.append(f"%{industry.strip().lower()}%")
            if ats_type and ats_type.strip():
                sql += " AND LOWER(c.ats_type) = ?"
                sql_params.append(ats_type.strip().lower())
            if tier is not None:
                sql += " AND c.tier = ?"
                sql_params.append(tier)
            sql += " ORDER BY rank LIMIT ?"
            sql_params.append(limit)

            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(sql, sql_params).fetchall()
            finally:
                conn.close()

            results: List[CompanyProfile] = []
            for r in rows:
                cid = str(r["id"]).lower()
                profile = self._companies_by_id.get(cid)
                if profile:
                    results.append(profile)
            return results
        except Exception as e:
            logger.debug(f"FTS5 query failed, falling back to in-memory search: {e}")
            return self.search(query=query, industry=industry, ats_type=ats_type, tier=tier)[:limit]

    def ats_companies(self, tier: Optional[int] = None) -> List[CompanyProfile]:
        """Return all companies backed by a known ATS engine (optionally filtered by tier)."""
        return self.search(tier=tier, portal_type="ats")

    def custom_companies(self, tier: Optional[int] = None) -> List[CompanyProfile]:
        """Return all companies running their own custom career portal (optionally filtered by tier)."""
        return self.search(tier=tier, portal_type="custom")

    def all(self) -> List[CompanyProfile]:
        return list(self._companies_by_id.values())

    def _upsert_company_db(self, profile: CompanyProfile) -> None:
        if not self.db_path.exists():
            return
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO companies (
                    id, name, domain, careers_url, industry, hq_location, tier,
                    ats_type, ats_identifier, api_endpoint, is_verified, tags
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name, domain=excluded.domain, careers_url=excluded.careers_url,
                    industry=excluded.industry, hq_location=excluded.hq_location, tier=excluded.tier,
                    ats_type=excluded.ats_type, ats_identifier=excluded.ats_identifier,
                    api_endpoint=excluded.api_endpoint, is_verified=excluded.is_verified, tags=excluded.tags
                """,
                (
                    profile.id, profile.name, profile.domain, profile.careers_url,
                    profile.industry, profile.hq_location, profile.tier, profile.ats_type,
                    profile.ats_identifier, profile.api_endpoint, 1 if profile.is_verified else 0,
                    json.dumps(profile.tags or []),
                ),
            )
            conn.execute("DELETE FROM companies_fts WHERE id = ?", (profile.id,))
            conn.execute(
                "INSERT INTO companies_fts (id, name, domain, industry, hq_location, ats_type, tags) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    profile.id, profile.name, profile.domain, profile.industry,
                    profile.hq_location, profile.ats_type, " ".join(profile.tags or []),
                ),
            )

    def rebuild_fts(self) -> int:
        """Rebuild companies.db and companies_fts from the loaded in-memory catalog."""
        companies = self.all()
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
            CREATE TABLE IF NOT EXISTS companies (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                domain TEXT NOT NULL,
                careers_url TEXT NOT NULL,
                industry TEXT,
                hq_location TEXT,
                tier INTEGER,
                ats_type TEXT NOT NULL,
                ats_identifier TEXT,
                api_endpoint TEXT,
                is_verified INTEGER DEFAULT 1,
                tags TEXT
            )
            """)
            conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS companies_fts USING fts5(
                id UNINDEXED,
                name,
                domain,
                industry,
                hq_location,
                ats_type UNINDEXED,
                tags,
                tokenize = 'unicode61'
            )
            """)
            conn.execute("DELETE FROM companies")
            conn.execute("DELETE FROM companies_fts")
            conn.executemany(
                """
                INSERT INTO companies (
                    id, name, domain, careers_url, industry, hq_location, tier,
                    ats_type, ats_identifier, api_endpoint, is_verified, tags
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        c.id, c.name, c.domain, c.careers_url, c.industry, c.hq_location, c.tier,
                        c.ats_type, c.ats_identifier, c.api_endpoint, 1 if c.is_verified else 0,
                        json.dumps(c.tags or []),
                    )
                    for c in companies
                ],
            )
            conn.executemany(
                "INSERT INTO companies_fts (id, name, domain, industry, hq_location, ats_type, tags) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (c.id, c.name, c.domain, c.industry, c.hq_location, c.ats_type, " ".join(c.tags or []))
                    for c in companies
                ],
            )
        return len(companies)

    def add(self, profile: CompanyProfile, persist: bool = False):
        # Remove old entry from tier index if updating an existing company
        old = self._companies_by_id.get(profile.id.lower())
        if old and old in self._companies_by_tier.get(old.tier, []):
            self._companies_by_tier[old.tier].remove(old)
        self._index_profile(profile)
        if persist:
            if not self._explicit_path and (self.ats_path.exists() or self.custom_path.exists()):
                is_custom = profile.ats_type.lower() == "custom"
                target_path = self.custom_path if is_custom else self.ats_path
                subset = self.custom_companies() if is_custom else self.ats_companies()
                with open(target_path, "w", encoding="utf-8") as f:
                    json.dump([c.to_dict() for c in subset], f, indent=2)
            else:
                data = [c.to_dict() for c in self._companies_by_id.values()]
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2)
            self._upsert_company_db(profile)

    def __len__(self) -> int:
        return len(self._companies_by_id)
