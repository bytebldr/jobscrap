"""Measured source-health summaries for the API and command line."""

from datetime import datetime, timezone
from typing import Any, Dict

from jobscrap.catalog.registry import CompanyCatalog
from jobscrap.storage.store import JobStore


def _empty_engine_metrics() -> Dict[str, Any]:
    return {
        "companies": 0,
        "verified_companies": 0,
        "checked_companies": 0,
        "companies_with_failures": 0,
        "last_success_at": None,
        "durations_ms": [],
        "jobs_reported_last_success": 0,
        "snapshot_jobs": 0,
        "snapshot_descriptions": 0,
        "snapshot_posted_dates": 0,
    }


def build_source_health(catalog: CompanyCatalog, store: JobStore) -> Dict[str, Any]:
    companies = catalog.all()
    sync_states = store.get_sync_states()
    snapshot_metrics = store.snapshot_source_metrics()
    grouped: Dict[str, Dict[str, Any]] = {}

    for company in companies:
        engine = (company.ats_type or "unknown").lower()
        item = grouped.setdefault(engine, _empty_engine_metrics())
        item["companies"] += 1
        item["verified_companies"] += int(bool(company.is_verified))
        state = sync_states.get(company.id)
        if not state:
            continue
        if state.get("last_synced_at"):
            item["checked_companies"] += 1
        if int(state.get("consecutive_failures") or 0) > 0:
            item["companies_with_failures"] += 1
        success_at = state.get("last_success_at")
        if success_at and (item["last_success_at"] is None or success_at > item["last_success_at"]):
            item["last_success_at"] = success_at
        if state.get("last_duration_ms") is not None:
            item["durations_ms"].append(int(state["last_duration_ms"]))
        item["jobs_reported_last_success"] += int(state.get("last_jobs_count") or 0)

    for source, metrics in snapshot_metrics.items():
        item = grouped.setdefault(source.lower(), _empty_engine_metrics())
        item["snapshot_jobs"] = metrics["jobs"]
        item["snapshot_descriptions"] = metrics["descriptions"]
        item["snapshot_posted_dates"] = metrics["posted_dates"]

    now = datetime.now(timezone.utc)
    for item in grouped.values():
        durations = item.pop("durations_ms", [])
        item["average_duration_ms"] = round(sum(durations) / len(durations)) if durations else None
        company_count = item["companies"]
        if item["checked_companies"] == 0:
            item["status"] = "not_checked"
        elif item["companies_with_failures"]:
            item["status"] = "degraded"
        elif item["checked_companies"] < company_count:
            item["status"] = "partial"
        else:
            item["status"] = "healthy"
        last_success = item.get("last_success_at")
        try:
            parsed = datetime.fromisoformat(str(last_success).replace("Z", "+00:00")) if last_success else None
            if parsed and parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            item["last_success_age_seconds"] = max(0, int((now - parsed).total_seconds())) if parsed else None
        except ValueError:
            item["last_success_age_seconds"] = None
        jobs = item["snapshot_jobs"]
        item["description_coverage"] = round(item["snapshot_descriptions"] / jobs, 4) if jobs else None
        item["posted_date_coverage"] = round(item["snapshot_posted_dates"] / jobs, 4) if jobs else None

    latest_scan = store.get_latest_scan()
    return {
        "catalog_companies": len(companies),
        "engines": dict(sorted(grouped.items())),
        "latest_scan": latest_scan,
    }
