"""Webhook alert delivery for saved-search watches (Discord / Slack compatible)."""

import logging
import os
from typing import Any, Dict, Optional

logger = logging.getLogger("jobscrap")


def send_webhook_alert(job: Dict[str, Any], webhook_url: Optional[str] = None) -> None:
    """POST a formatted new-job alert to a webhook URL (or WEBHOOK_URL env var)."""
    url = (webhook_url or os.getenv("WEBHOOK_URL") or "").strip()
    if not url:
        return
    try:
        from jobscrap.core.session import is_safe_url

        if not is_safe_url(url):
            logger.warning("Webhook delivery blocked: unsafe or private webhook URL")
            return
        from curl_cffi import requests

        payload = {
            "content": (
                f"🎯 **New High-Match Job Found!**\n"
                f"**{job.get('title', '')}** at **{job.get('company', '')}**\n"
                f"📍 {job.get('location', '')} | 💼 {str(job.get('source', '')).upper()}\n"
                f"🔗 {job.get('url', '')}"
            )
        }
        resp = requests.post(url, json=payload, timeout=5, allow_redirects=False)
        status = getattr(resp, "status_code", 200)
        if isinstance(status, int) and status >= 400:
            logger.warning(f"Webhook delivery returned HTTP {status} for {url.split('/api/', 1)[0]}/***")
    except Exception as e:
        logger.warning(f"Webhook delivery failed ({type(e).__name__})")
