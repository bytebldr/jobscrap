"""Deterministic sample listings used by the offline demo command."""

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from jobscrap.core.models import JobListing, SalaryRange


def demo_jobs() -> Dict[str, List[JobListing]]:
    today = datetime.now(timezone.utc).date()
    return {
        "demo-northstar": [
            JobListing(
                id="demo_001",
                source="greenhouse",
                source_type="ats",
                company="Northstar Analytics (Demo)",
                title="Python Backend Engineer",
                location="Bengaluru, India",
                url="https://example.com/careers/demo_001",
                description="Build Python and FastAPI services with PostgreSQL and Docker.",
                work_mode="hybrid",
                department="Platform Engineering",
                posted_date=today.isoformat(),
                salary=SalaryRange(
                    min_inr=1800000,
                    max_inr=2600000,
                    currency="INR",
                    raw_text="INR 18-26 LPA (demo)",
                ),
                raw_metadata={"demo": True, "source_id": "sample-001"},
            ),
            JobListing(
                id="demo_002",
                source="greenhouse",
                source_type="ats",
                company="Northstar Analytics (Demo)",
                title="Data Platform Engineer",
                location="Remote",
                url="https://example.com/careers/demo_002",
                description="Work with Python, SQL, Kafka, and cloud data infrastructure.",
                is_remote=True,
                department="Data",
                posted_date=(today - timedelta(days=1)).isoformat(),
                raw_metadata={"demo": True, "source_id": "sample-002"},
            ),
        ],
        "demo-bluebird": [
            JobListing(
                id="demo_003",
                source="ashby",
                source_type="ats",
                company="Bluebird Robotics (Demo)",
                title="Senior Robotics Software Engineer",
                location="Toronto, Canada",
                url="https://example.com/careers/demo_003",
                description="Develop production robotics software using Python, C++, and Linux.",
                work_mode="onsite",
                department="Robotics",
                posted_date=(today - timedelta(days=2)).isoformat(),
                salary=SalaryRange(currency="USD", raw_text="USD 120,000-150,000 (demo)"),
                raw_metadata={"demo": True, "source_id": "sample-003"},
            ),
            JobListing(
                id="demo_004",
                source="lever",
                source_type="ats",
                company="Bluebird Robotics (Demo)",
                title="Customer Support Specialist",
                location="London, United Kingdom",
                url="https://example.com/careers/demo_004",
                description="Help customers troubleshoot robotics products and software.",
                work_mode="hybrid",
                department="Customer Success",
                posted_date=(today - timedelta(days=3)).isoformat(),
                raw_metadata={"demo": True, "source_id": "sample-004"},
            ),
        ],
    }
