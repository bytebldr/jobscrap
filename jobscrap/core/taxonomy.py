"""Canonical Industry Taxonomy Normalizer (~25 Clean Buckets)."""

import re
from typing import Dict, List, Optional, Tuple

_INDUSTRY_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("AI & ML", ("ai", "artificial intelligence", "machine learning", "generative ai", "llm", "nlp", "computer vision", "robotics")),
    ("FinTech", ("fintech", "payments", "wealthtech", "insurtech", "crypto", "blockchain", "web3", "lending", "neobank", "regtech")),
    ("Banking & Financial Services", ("bank", "financial", "investment", "asset management", "insurance", "capital market", "credit")),
    ("Cybersecurity", ("cybersecurity", "security", "infosec", "iam", "zero trust", "threat")),
    ("SaaS & Cloud", ("saas", "cloud", "infrastructure", "paas", "iaas", "observability", "data platform", "analytics")),
    ("Developer Tools", ("developer", "devtools", "api", "open source", "database", "testing", "ci/cd", "low-code", "no-code")),
    ("HealthTech & BioTech", ("health", "medtech", "biotech", "pharma", "clinical", "medical", "life sciences", "wellness", "diagnostics")),
    ("E-Commerce & Retail", ("e-commerce", "ecommerce", "retail", "d2c", "marketplace", "commerce", "fashion", "apparel", "grocery")),
    ("EdTech", ("edtech", "education", "learning", "e-learning", "university", "upskilling")),
    ("Enterprise Software", ("enterprise", "erp", "crm", "b2b software", "workflow", "automation", "productivity")),
    ("HR & WorkTech", ("hr", "human resources", "recruiting", "talent", "payroll", "worktech", "staffing")),
    ("Gaming & Media", ("gaming", "game", "media", "entertainment", "streaming", "music", "publishing", "adtech", "martech", "advertising")),
    ("Hardware & Semiconductors", ("hardware", "semiconductor", "chip", "vlsi", "iot", "embedded", "electronics", "robotics")),
    ("Logistics & Supply Chain", ("logistics", "supply chain", "freight", "shipping", "delivery", "warehousing", "fleet")),
    ("Mobility & EV", ("mobility", "automotive", "ev", "electric vehicle", "autonomous", "aerospace", "aviation", "drone")),
    ("CleanTech & Energy", ("cleantech", "energy", "solar", "renewable", "climate", "sustainability", "power", "oil", "gas")),
    ("Consulting & IT Services", ("consulting", "it services", "system integrator", "outsourcing", "advisory", "digital transformation")),
    ("Telecom & Networking", ("telecom", "telecommunications", "5g", "networking", "wireless", "isp")),
    ("PropTech & Real Estate", ("proptech", "real estate", "housing", "construction", "architecture")),
    ("FoodTech & AgriTech", ("food", "agritech", "agriculture", "restaurant", "beverage", "dairy")),
    ("Travel & Hospitality", ("travel", "hospitality", "hotel", "tourism", "airline")),
    ("LegalTech & GovTech", ("legal", "govtech", "government", "compliance", "defense", "public sector")),
    ("Manufacturing & Industrial", ("manufacturing", "industrial", "chemical", "steel", "cement", "machinery", "textile")),
    ("Consumer & Social", ("consumer", "social", "dating", "lifestyle", "fitness", "sports")),
]

CANONICAL_INDUSTRIES: List[str] = [bucket for bucket, _ in _INDUSTRY_RULES] + ["Technology", "Other"]


def normalize_industry(raw: Optional[str]) -> str:
    """Map fragmented raw industry strings into one of ~25 canonical industry buckets."""
    if not raw or not raw.strip():
        return "Other"
    raw_l = raw.strip().lower()

    # Exact canonical match first
    for bucket in CANONICAL_INDUSTRIES:
        if raw_l == bucket.lower():
            return bucket

    for bucket, keywords in _INDUSTRY_RULES:
        for kw in keywords:
            if re.search(rf"\b{re.escape(kw)}\b", raw_l):
                return bucket

    if "tech" in raw_l or "software" in raw_l or "internet" in raw_l or "digital" in raw_l:
        return "Technology"
    return "Other"


def industry_matches(filter_value: str, raw_industry: str) -> bool:
    """Match a filter industry against either canonical bucket or raw industry with word boundaries."""
    fv = filter_value.strip().lower()
    if not fv or fv in ("all", "any"):
        return True
    canonical = normalize_industry(raw_industry).lower()
    if fv == canonical:
        return True
    pat = rf"(?<!\w){re.escape(fv)}(?!\w)"
    return bool(re.search(pat, canonical) or re.search(pat, (raw_industry or "").lower()))
