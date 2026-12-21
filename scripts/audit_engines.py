#!/usr/bin/env python3
"""Balanced live health & field-completeness audit across all registered ATS engines."""

import argparse
import asyncio
import time
from collections import defaultdict
from jobscrap import CompanyCatalog
from jobscrap.core.config import JobScrapConfig
from jobscrap.engines import ENGINES, get_engine


async def _audit(per_engine: int = 2, timeout: float = 12.0) -> None:
    cat = CompanyCatalog()
    by_ats = defaultdict(list)
    for c in cat.all():
        by_ats[c.ats_type.lower()].append(c)

    cfg = JobScrapConfig(timeout_seconds=8, max_retries=1)
    print(f"{'ENGINE':16s} {'OK':>5s} {'JOBS':>6s} {'MS':>6s} {'NO_DATE':>8s} {'NO_DESC':>8s} {'NO_YOE':>8s}")
    print("-" * 64)
    for name in sorted(ENGINES):
        if name == "jsonld":
            continue
        samples = by_ats.get(name, [])[:per_engine]
        if not samples:
            print(f"{name:16s} {'n/a':>5s} {'0':>6s} {'0':>6s} {'-':>8s} {'-':>8s} {'-':>8s}")
            continue
        eng = get_engine(name, config=cfg)
        ok = 0
        total_jobs = 0
        no_date = 0
        no_desc = 0
        no_yoe = 0
        t0 = time.monotonic()
        for co in samples:
            try:
                jobs = await asyncio.wait_for(eng.fetch_jobs_async(co), timeout=timeout)
                ok += 1
                total_jobs += len(jobs)
                no_date += sum(1 for j in jobs if not j.posted_date)
                no_desc += sum(1 for j in jobs if not (j.description or "").strip())
                no_yoe += sum(1 for j in jobs if j.min_yoe is None and j.max_yoe is None)
            except Exception:
                pass
        ms = int((time.monotonic() - t0) * 1000)
        nd = f"{no_date*100//total_jobs}%" if total_jobs else "-"
        ndsc = f"{no_desc*100//total_jobs}%" if total_jobs else "-"
        ny = f"{no_yoe*100//total_jobs}%" if total_jobs else "-"
        print(f"{name:16s} {ok}/{len(samples):<3d} {total_jobs:6d} {ms:6d} {nd:>8s} {ndsc:>8s} {ny:>8s}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--per-engine", type=int, default=2)
    p.add_argument("--timeout", type=float, default=12.0)
    args = p.parse_args()
    asyncio.run(_audit(per_engine=args.per_engine, timeout=args.timeout))
