"""Lightweight Stdio JSON-RPC 2.0 MCP Server for JobScrap."""

import json
import sys
from typing import Any, Dict

from jobscrap import __version__
from jobscrap.catalog.registry import CompanyCatalog
from jobscrap.core.models import JobFilter, split_query_terms
from jobscrap.core.taxonomy import CANONICAL_INDUSTRIES
from jobscrap.pipeline.nl_search import parse_nl_query
from jobscrap.scraper import JobScraper
from jobscrap.storage.store import JobStore

_TOOLS = [
    {
        "name": "search_jobs",
        "description": "Search jobs in JobScrap synced DB or live ATS portals with boolean query and multi-facet filters.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Boolean or keyword query e.g. 'backend (python OR go) -intern'"},
                "location": {"type": "string"},
                "work_mode": {"type": "string", "description": "remote, hybrid, onsite"},
                "experience_level": {"type": "string", "description": "fresher, mid, senior, lead"},
                "min_salary_lpa": {"type": "number"},
                "skills": {"type": "string", "description": "Comma-separated skills"},
                "live": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "search_jobs_nl",
        "description": "Natural language job search e.g. 'remote backend python roles in fintech 0-2 yoe paying >15 LPA'.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "live": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "default": 20},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "get_company_jobs",
        "description": "Fetch live jobs directly from a company's career portal.",
        "inputSchema": {
            "type": "object",
            "properties": {"company": {"type": "string"}},
            "required": ["company"],
        },
    },
    {
        "name": "get_filter_facets",
        "description": "Return available industries, ATS engines, work modes, locations, and top skills.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def handle_mcp_request(
    req: Dict[str, Any],
    scraper: JobScraper,
    store: JobStore,
    catalog: CompanyCatalog,
) -> Dict[str, Any]:
    """Handle a single JSON-RPC 2.0 MCP request."""
    req_id = req.get("id")
    method = req.get("method", "")
    params = req.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "jobscrap-mcp", "version": __version__},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": _TOOLS}}

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "search_jobs":
            flt = JobFilter(
                raw_query=args.get("query"),
                locations=split_query_terms(args.get("location")),
                work_mode=args.get("work_mode"),
                experience_level=args.get("experience_level"),
                skills=split_query_terms(args.get("skills")),
                min_salary_inr=int(args["min_salary_lpa"] * 100000) if args.get("min_salary_lpa") is not None else None,
            )
            limit = int(args.get("limit", 20))
            if args.get("live"):
                jobs = [j.to_dict() for j in scraper.search_companies(job_filter=flt, limit=limit)]
            else:
                jobs = store.query_jobs(job_filter=flt, limit=limit)
            payload = {"count": len(jobs), "jobs": jobs}
        elif name == "search_jobs_nl":
            flt = parse_nl_query(args.get("prompt", ""))
            limit = int(args.get("limit", 20))
            if args.get("live"):
                jobs = [j.to_dict() for j in scraper.search_companies(job_filter=flt, limit=limit)]
            else:
                jobs = store.query_jobs(job_filter=flt, limit=limit)
            payload = {"count": len(jobs), "jobs": jobs}
        elif name == "get_company_jobs":
            jobs = [j.to_dict() for j in scraper.get_company_jobs(args["company"])]
            payload = {"count": len(jobs), "jobs": jobs}
        elif name == "get_filter_facets":
            payload = {"canonical_industries": CANONICAL_INDUSTRIES, **store.facets()}
        else:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown tool: {name}"}}

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": json.dumps(payload, default=str)}]},
        }

    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main() -> None:
    catalog = CompanyCatalog()
    store = JobStore()
    scraper = JobScraper(catalog=catalog, store=store)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            resp = handle_mcp_request(req, scraper, store, catalog)
            if req.get("id") is not None:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
        except Exception as err:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(err)}}) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
