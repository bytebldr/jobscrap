"""Hierarchical role categories, sub-role presets, and standard filter option metadata."""

import re
from typing import Any, Dict, List, Optional

ROLE_CATEGORIES: Dict[str, Dict[str, Any]] = {
    "technical_support_it_ops": {
        "label": "Technical Support & IT Operations",
        "sub_roles": [
            {
                "slug": "tech_support_specialist",
                "label": "Technical Support / IT Support Specialist",
                "query": '("technical support" OR "tech support" OR "it support" OR "product support" OR "support specialist" OR "support engineer")',
            },
            {
                "slug": "application_support_l1_l2_l3",
                "label": "L1 / L2 / L3 Application Support Executive",
                "query": '("application support" OR "production support" OR "l1 support" OR "l2 support" OR "l3 support" OR "tier 1 support" OR "tier 2 support" OR "tier 3 support" OR "escalation engineer")',
            },
            {
                "slug": "desktop_network_support",
                "label": "Desktop & Network Support Engineer",
                "query": '("desktop support" OR "network support" OR "helpdesk" OR "help desk" OR "service desk" OR "field engineer" OR "it technician")',
            },
            {
                "slug": "cloud_support_it_ops",
                "label": "Cloud Support & IT Operations Specialist",
                "query": '("cloud support" OR "it operations" OR "it ops" OR "noc engineer" OR "infrastructure support" OR "systems support")',
            },
        ],
    },
    "software_engineering_web": {
        "label": "Software Engineering & Web Development",
        "sub_roles": [
            {
                "slug": "software_fullstack",
                "label": "Software Engineer / Full Stack Developer",
                "query": '("software engineer" OR "software developer" OR "sde" OR "full stack" OR "fullstack" OR "full-stack" OR "web developer")',
            },
            {
                "slug": "frontend_react_angular",
                "label": "Frontend / React / Angular Developer",
                "query": '("frontend" OR "front end" OR "front-end" OR "ui engineer" OR "ui developer" OR "react" OR "angular" OR "vue" OR "nextjs")',
            },
            {
                "slug": "backend_node_java_python",
                "label": "Backend / Node.js / Java / Python Developer",
                "query": '("backend" OR "back end" OR "back-end" OR "api engineer" OR "node.js" OR "nodejs" OR "java developer" OR "python developer" OR "django" OR "fastapi" OR "spring boot")',
            },
            {
                "slug": "cpp_csharp_golang_php",
                "label": "C++ / C# / Golang / PHP Developer",
                "query": '("cpp" OR "c++ developer" OR "c++ engineer" OR "csharp" OR "c# developer" OR "c# engineer" OR "dotnet" OR ".net developer" OR ".net engineer" OR "golang" OR "go developer" OR "go engineer" OR "php" OR "laravel" OR "rust developer" OR "systems engineer")',
            },
        ],
    },
    "cloud_devops_infra": {
        "label": "Cloud, DevOps & Systems Infrastructure",
        "sub_roles": [
            {
                "slug": "devops_sre_cloud",
                "label": "DevOps / SRE / Cloud Architect",
                "query": '("devops" OR "site reliability" OR "sre" OR "cloud architect" OR "cloud engineer" OR "platform engineer" OR "infrastructure engineer" OR "kubernetes")',
            },
            {
                "slug": "system_network_admin",
                "label": "System & Network Administrator",
                "query": '("system administrator" OR "systems administrator" OR "sysadmin" OR "network administrator" OR "network engineer" OR "linux administrator" OR "windows administrator")',
            },
            {
                "slug": "database_admin_dba",
                "label": "Database Administrator (DBA)",
                "query": '("database administrator" OR "dba" OR "database engineer" OR "oracle dba" OR "sql administrator" OR "postgres")',
            },
            {
                "slug": "embedded_firmware",
                "label": "Embedded Systems & Firmware Engineer",
                "query": '("embedded" OR "firmware" OR "iot engineer" OR "rtos" OR "fpga" OR "hardware engineer" OR "vlsi")',
            },
        ],
    },
    "mobile_engineering": {
        "label": "Mobile App Engineering",
        "sub_roles": [
            {
                "slug": "android_ios",
                "label": "Android / iOS Developer",
                "query": '("android" OR "ios developer" OR "ios engineer" OR "swift" OR "kotlin" OR "mobile engineer" OR "mobile developer")',
            },
            {
                "slug": "flutter_react_native",
                "label": "Flutter / React Native Developer",
                "query": '("flutter" OR "react native" OR "cross platform mobile" OR "cross-platform")',
            },
        ],
    },
    "ai_data_analytics": {
        "label": "AI, Data & Analytics",
        "sub_roles": [
            {
                "slug": "data_science_ml_ai",
                "label": "Data Science / Machine Learning / AI Engineer",
                "query": '("data scientist" OR "machine learning" OR "ml engineer" OR "ai engineer" OR "llm" OR "deep learning" OR "nlp" OR "computer vision" OR "genai")',
            },
            {
                "slug": "data_engineer_big_data",
                "label": "Data Engineer & Big Data Specialist",
                "query": '("data engineer" OR "big data" OR "etl" OR "spark" OR "databricks" OR "snowflake" OR "data platform" OR "analytics engineer")',
            },
            {
                "slug": "data_analyst_bi",
                "label": "Data Analyst & BI Developer",
                "query": '("data analyst" OR "bi developer" OR "bi analyst" OR "business intelligence" OR "power bi" OR "tableau" OR "sql analyst")',
            },
        ],
    },
    "cybersecurity_qa": {
        "label": "Cybersecurity & Software QA Testing",
        "sub_roles": [
            {
                "slug": "cybersecurity_soc",
                "label": "Cybersecurity & SOC Analyst / Security Engineer",
                "query": '("cybersecurity" OR "security engineer" OR "soc analyst" OR "infosec" OR "information security" OR "appsec" OR "cloud security" OR "iam")',
            },
            {
                "slug": "qa_automation_sdet",
                "label": "QA Automation & SDET Engineer",
                "query": '("qa automation" OR "sdet" OR "automation engineer" OR "automation tester" OR "qa engineer" OR "test engineer" OR "selenium" OR "playwright")',
            },
            {
                "slug": "manual_tester_pentester",
                "label": "Manual Software Tester & Penetration Tester",
                "query": '("manual tester" OR "manual testing" OR "software tester" OR "quality assurance" OR "penetration tester" OR "pentester" OR "ethical hacker" OR "vulnerability")',
            },
        ],
    },
    "customer_support_bpo": {
        "label": "Customer Support, BPO & Telecalling",
        "sub_roles": [
            {
                "slug": "customer_support_exec",
                "label": "Customer Support Executive (Voice / Non-Voice / Chat)",
                "query": '("customer support" OR "customer service" OR "customer care" OR "chat support" OR "non voice" OR "non-voice" OR "voice process")',
            },
            {
                "slug": "international_bpo",
                "label": "International Voice & BPO Process Associate",
                "query": '("bpo" OR "process associate" OR "international voice" OR "international process" OR "us process" OR "uk process" OR "back office")',
            },
            {
                "slug": "call_center_telecalling",
                "label": "Call Center & Telecalling Executive",
                "query": '("call center" OR "telecaller" OR "telecalling" OR "telesales" OR "inside support" OR "contact center")',
            },
            {
                "slug": "escalation_client_support",
                "label": "Escalation & Client Support Specialist",
                "query": '("escalation" OR "client support" OR "client servicing" OR "customer advocacy" OR "account support")',
            },
        ],
    },
    "sales_business_dev": {
        "label": "Sales, Business Development & Commercial",
        "sub_roles": [
            {
                "slug": "bde_bdm",
                "label": "Business Development Executive / Manager (BDE / BDM)",
                "query": '("business development" OR "bde" OR "bdm" OR "bdr" OR "sales development" OR "sdr" OR "partnerships")',
            },
            {
                "slug": "inside_sales_ae",
                "label": "Inside Sales & Corporate Account Executive",
                "query": '("inside sales" OR "account executive" OR "enterprise sales" OR "saas sales" OR "corporate sales" OR "sales executive")',
            },
            {
                "slug": "sales_ops_field",
                "label": "Sales Operations & Field Sales Manager",
                "query": '("sales operations" OR "sales ops" OR "revops" OR "revenue operations" OR "field sales" OR "territory sales" OR "sales manager")',
            },
        ],
    },
    "marketing_seo_content": {
        "label": "Marketing, Digital Ads, SEO & Content",
        "sub_roles": [
            {
                "slug": "digital_performance_marketing",
                "label": "Digital Marketing & Performance Marketer (PPC / Meta)",
                "query": '("digital marketing" OR "performance marketing" OR "ppc" OR "paid media" OR "growth marketing" OR "sem" OR "meta ads" OR "google ads")',
            },
            {
                "slug": "seo_content_strategist",
                "label": "SEO Specialist & Content Strategist",
                "query": '("seo" OR "search engine optimization" OR "content strategist" OR "content marketing" OR "content manager")',
            },
            {
                "slug": "social_media_brand",
                "label": "Social Media & Brand Marketing Manager",
                "query": '("social media" OR "brand marketing" OR "brand manager" OR "community manager" OR "product marketing" OR "marketing manager")',
            },
            {
                "slug": "technical_writer_copywriter",
                "label": "Technical Writer & Copywriter",
                "query": '("technical writer" OR "copywriter" OR "content writer" OR "documentation" OR "editor")',
            },
        ],
    },
    "product_design_pm": {
        "label": "Product Management, UI/UX & Design",
        "sub_roles": [
            {
                "slug": "product_manager_ba",
                "label": "Product Manager & Business Analyst (PM / APM / BA)",
                "query": '("product manager" OR "associate product manager" OR "apm" OR "product owner" OR "business analyst" OR "product analyst")',
            },
            {
                "slug": "project_manager_scrum",
                "label": "Project Manager & Scrum Master",
                "query": '("project manager" OR "program manager" OR "technical program manager" OR "tpm" OR "scrum master" OR "delivery manager" OR "agile coach")',
            },
            {
                "slug": "ui_ux_product_designer",
                "label": "UI/UX & Product Designer",
                "query": '("product designer" OR "ui/ux" OR "ux designer" OR "ui designer" OR "interaction designer" OR "design systems")',
            },
            {
                "slug": "graphic_visual_ux_research",
                "label": "Graphic Designer & Visual / UX Researcher",
                "query": '("graphic designer" OR "visual designer" OR "motion designer" OR "ux researcher" OR "user researcher" OR "creative designer")',
            },
        ],
    },
    "hr_operations_finance": {
        "label": "HR, Operations & Finance",
        "sub_roles": [
            {
                "slug": "hr_generalist_recruiter",
                "label": "HR Executive / HR Generalist & Recruiter",
                "query": '("hr executive" OR "hr generalist" OR "human resources" OR "recruiter" OR "recruitment" OR "people operations" OR "hr operations")',
            },
            {
                "slug": "talent_acquisition_hrbp",
                "label": "Talent Acquisition Specialist & HRBP",
                "query": '("talent acquisition" OR "hrbp" OR "hr business partner" OR "technical recruiter" OR "sourcing specialist")',
            },
            {
                "slug": "operations_csm",
                "label": "Operations & Customer Success Manager (CSM)",
                "query": '("customer success" OR "csm" OR "operations manager" OR "operations executive" OR "bizops" OR "business operations" OR "supply chain")',
            },
            {
                "slug": "finance_accounts_analyst",
                "label": "Finance, Accounts & Financial Analyst",
                "query": '("financial analyst" OR "accountant" OR "accounts" OR "finance manager" OR "finance executive" OR "fp&a" OR "chartered accountant" OR "audit" OR "payroll")',
            },
        ],
    },
}


def _build_role_presets() -> Dict[str, str]:
    presets: Dict[str, str] = {}
    for cat_slug, cat in ROLE_CATEGORIES.items():
        all_parts: List[str] = []
        for sub in cat["sub_roles"]:
            presets[sub["slug"]] = sub["query"]
            all_parts.append(sub["query"])
        presets[cat_slug] = "(" + " OR ".join(all_parts) + ")"
    # Backwards-compatible shorthand aliases
    presets.update(
        {
            "tech_support": presets["tech_support_specialist"],
            "it_support": presets["desktop_network_support"],
            "backend": presets["backend_node_java_python"],
            "frontend": presets["frontend_react_angular"],
            "fullstack": presets["software_fullstack"],
            "devops": presets["devops_sre_cloud"],
            "data": "(" + presets["data_engineer_big_data"] + " OR " + presets["data_analyst_bi"] + ")",
            "ai_ml": presets["data_science_ml_ai"],
            "qa": "(" + presets["qa_automation_sdet"] + " OR " + presets["manual_tester_pentester"] + ")",
            "security": presets["cybersecurity_soc"],
            "mobile": "(" + presets["android_ios"] + " OR " + presets["flutter_react_native"] + ")",
            "product": presets["product_manager_ba"],
            "design": presets["ui_ux_product_designer"],
            "sales": "(" + presets["bde_bdm"] + " OR " + presets["inside_sales_ae"] + ")",
        }
    )
    return presets


ROLE_PRESETS: Dict[str, str] = _build_role_presets()

_LABEL_TO_QUERY: Dict[str, str] = {
    **{cat["label"].lower(): ROLE_PRESETS[cat_slug] for cat_slug, cat in ROLE_CATEGORIES.items()},
    **{sub["label"].lower(): sub["query"] for cat in ROLE_CATEGORIES.values() for sub in cat["sub_roles"]},
}

FILTER_OPTIONS: Dict[str, List[Dict[str, Any]]] = {
    "date_ranges": [
        {"value": "24h", "label": "Last 24 hours", "hours": 24},
        {"value": "3d", "label": "Last 3 days", "days": 3},
        {"value": "7d", "label": "Last 7 days", "days": 7},
        {"value": "14d", "label": "Last 14 days", "days": 14},
        {"value": "30d", "label": "Last 30 days", "days": 30},
    ],
    "experience_levels": [
        {"value": "fresher", "label": "Fresher / Entry (0–1 yrs)"},
        {"value": "mid", "label": "Mid-Level (2–4 yrs)"},
        {"value": "senior", "label": "Senior (5–8 yrs)"},
        {"value": "lead", "label": "Lead / Staff / Principal (8+ yrs)"},
    ],
    "work_modes": [
        {"value": "remote", "label": "Remote"},
        {"value": "hybrid", "label": "Hybrid"},
        {"value": "onsite", "label": "Onsite"},
    ],
    "job_types": [
        {"value": "fulltime", "label": "Full-time"},
        {"value": "contract", "label": "Contract"},
        {"value": "internship", "label": "Internship"},
    ],
    "company_tiers": [
        {"value": 1, "label": "Tier 1 — Global MNCs & Unicorns"},
        {"value": 2, "label": "Tier 2 — Growth Companies & GCCs"},
        {"value": 3, "label": "Tier 3 — Startups & Regional Employers"},
    ],
}


def resolve_role_preset(raw: Optional[str]) -> Optional[str]:
    """Resolve one or more comma-separated role/category slugs or labels into a Boolean OR query."""
    if not raw or not str(raw).strip():
        return None
    parts: List[str] = []
    for token in str(raw).split(","):
        cleaned = token.strip().lower()
        if not cleaned or cleaned in ("all", "any"):
            continue
        if cleaned in _LABEL_TO_QUERY:
            parts.append(_LABEL_TO_QUERY[cleaned])
            continue
        key = re.sub(r"[\s\-/&()]+", "_", cleaned).strip("_")
        if key in ROLE_PRESETS:
            parts.append(ROLE_PRESETS[key])
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")"
