"""Resilient HTTP Session Client with TLS Impersonation, Pooling, Per-Host Rate Limiting, and SSRF Defense."""

import asyncio
import contextvars
import ipaddress
import logging
import random
import socket
import time
from typing import Any, Dict, Optional
import urllib.parse
from curl_cffi.requests import AsyncSession, Session

from jobscrap.core.config import JobScrapConfig
from jobscrap.core.exceptions import NetworkError, NotModifiedError, RateLimitError

logger = logging.getLogger("jobscrap.session")

_NAT64_NET = ipaddress.IPv6Network("64:ff9b::/96")
_MAX_REDIRECTS = 5
CONDITIONAL_CTX: contextvars.ContextVar[Optional[Dict[str, Optional[str]]]] = contextvars.ContextVar(
    "jobscrap_conditional_ctx", default=None
)


def _is_disallowed_ip(ip: ipaddress._BaseAddress) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip in _NAT64_NET:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or (ip.is_reserved and not ip.is_global)
    )


def _check_url_parts(url: str) -> Optional[str]:
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return None
        hostname = parsed.hostname
        if not hostname or hostname.lower() in ("localhost", "metadata.google.internal", "instance-data"):
            return None
        return hostname
    except Exception:
        return None


def is_safe_url(url: str) -> bool:
    """OWASP A01 SSRF guard: validate HTTP/HTTPS scheme and block private/loopback/metadata IPs."""
    hostname = _check_url_parts(url)
    if not hostname:
        return False
    try:
        addr_info = socket.getaddrinfo(hostname, None)
        for _, _, _, _, sockaddr in addr_info:
            if _is_disallowed_ip(ipaddress.ip_address(sockaddr[0])):
                return False
        return True
    except Exception:
        return False


async def is_safe_url_async(url: str) -> bool:
    """Non-blocking async SSRF guard using the event loop's getaddrinfo."""
    hostname = _check_url_parts(url)
    if not hostname:
        return False
    try:
        loop = asyncio.get_running_loop()
        addr_info = await loop.getaddrinfo(hostname, None)
        for _, _, _, _, sockaddr in addr_info:
            if _is_disallowed_ip(ipaddress.ip_address(sockaddr[0])):
                return False
        return True
    except Exception:
        return False


class HttpSession:
    """Synchronous and asynchronous resilient HTTP client with per-host rate limiting and redirect SSRF checks."""

    def __init__(self, config: Optional[JobScrapConfig] = None):
        self.config = config or JobScrapConfig()
        self.headers = {
            "User-Agent": self.config.user_agent,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
        }
        self._host_timestamps: Dict[str, float] = {}
        self._host_locks: Dict[str, asyncio.Lock] = {}
        self._async_session: Optional[AsyncSession] = None

    def _pick_proxies(self) -> Optional[Dict[str, str]]:
        pool = self.config.proxy_pool
        proxy = random.choice(pool) if pool else self.config.proxy
        return {"http": proxy, "https": proxy} if proxy else None

    def _pick_browser(self) -> str:
        profiles = self.config.impersonate_profiles
        return random.choice(profiles) if profiles else self.config.impersonate_browser

    def _validate_url(self, url: str) -> None:
        if not is_safe_url(url):
            raise NetworkError(f"Blocked unsafe or private URL: {url}")

    async def _validate_url_async(self, url: str) -> None:
        if not await is_safe_url_async(url):
            raise NetworkError(f"Blocked unsafe or private URL: {url}")

    async def _throttle_host(self, url: str) -> None:
        if self.config.rate_limit_per_second <= 0:
            return
        host = urllib.parse.urlparse(url).netloc.lower()
        lock = self._host_locks.setdefault(host, asyncio.Lock())
        min_interval = 1.0 / self.config.rate_limit_per_second
        async with lock:
            last_ts = self._host_timestamps.get(host, 0.0)
            elapsed = time.monotonic() - last_ts
            if elapsed < min_interval:
                await asyncio.sleep(min_interval - elapsed)
            self._host_timestamps[host] = time.monotonic()

    @staticmethod
    def _retry_delay(attempt: int, resp: Any = None) -> float:
        if resp is not None:
            ra = resp.headers.get("Retry-After") if hasattr(resp, "headers") else None
            if ra and str(ra).isdigit():
                return min(float(ra), 30.0)
        return 0.5 * (2 ** (attempt - 1)) + random.uniform(0.05, 0.35)

    async def __aenter__(self) -> "HttpSession":
        if self._async_session is None:
            self._async_session = AsyncSession(
                headers=self.headers,
                proxies=self._pick_proxies(),
                impersonate=self._pick_browser(),
            )
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._async_session is not None:
            await self._async_session.close()
            self._async_session = None

    def _request_sync(
        self,
        method: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        allow_redirects: bool = True,
        timeout: Optional[int] = None,
    ) -> Any:
        req_headers = {**self.headers, **(headers or {})}
        ctx = CONDITIONAL_CTX.get()
        if ctx and method == "GET":
            if ctx.get("etag") and "If-None-Match" not in req_headers:
                req_headers["If-None-Match"] = str(ctx["etag"])
            if ctx.get("last_modified") and "If-Modified-Since" not in req_headers:
                req_headers["If-Modified-Since"] = str(ctx["last_modified"])
        req_timeout = timeout or self.config.timeout_seconds

        for attempt in range(1, self.config.max_retries + 1):
            curr_url = url
            curr_params = params
            last_resp = None
            try:
                with Session(
                    headers=req_headers,
                    proxies=self._pick_proxies(),
                    impersonate=self._pick_browser(),
                ) as s:
                    for _ in range(_MAX_REDIRECTS + 1):
                        self._validate_url(curr_url)
                        resp = s.request(
                            method,
                            curr_url,
                            params=curr_params,
                            json=json_body,
                            timeout=req_timeout,
                            allow_redirects=False,
                        )
                        last_resp = resp
                        if allow_redirects and resp.status_code in (301, 302, 303, 307, 308):
                            loc = resp.headers.get("Location")
                            if not loc:
                                break
                            curr_url = urllib.parse.urljoin(curr_url, loc)
                            curr_params = None
                            continue
                        break

                    if resp.status_code == 304:
                        raise NotModifiedError(f"Not modified (304) at {curr_url}")
                    if resp.status_code == 429:
                        raise RateLimitError(f"Rate limited (429) at {curr_url}")
                    if 400 <= resp.status_code < 500 and resp.status_code != 408:
                        raise NetworkError(f"HTTP {resp.status_code} at {curr_url}")
                    resp.raise_for_status()
                    if ctx is not None and hasattr(resp, "headers"):
                        ctx["resp_etag"] = resp.headers.get("ETag") or resp.headers.get("etag")
                        ctx["resp_last_modified"] = resp.headers.get("Last-Modified") or resp.headers.get("last-modified")
                    return resp
            except NotModifiedError:
                raise
            except NetworkError as ne:
                if "Blocked unsafe" in str(ne) or "HTTP 4" in str(ne) or attempt == self.config.max_retries:
                    raise
                time.sleep(self._retry_delay(attempt, last_resp))
            except Exception as e:
                if attempt == self.config.max_retries:
                    raise NetworkError(f"HTTP {method} failed for {url}: {e}") from e
                time.sleep(self._retry_delay(attempt, last_resp))

    async def _request_async(
        self,
        method: str,
        url: str,
        headers: Optional[Dict[str, str]] = None,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        allow_redirects: bool = True,
        timeout: Optional[int] = None,
    ) -> Any:
        req_headers = {**self.headers, **(headers or {})}
        ctx = CONDITIONAL_CTX.get()
        if ctx and method == "GET":
            if ctx.get("etag") and "If-None-Match" not in req_headers:
                req_headers["If-None-Match"] = str(ctx["etag"])
            if ctx.get("last_modified") and "If-Modified-Since" not in req_headers:
                req_headers["If-Modified-Since"] = str(ctx["last_modified"])
        req_timeout = timeout or self.config.timeout_seconds

        for attempt in range(1, self.config.max_retries + 1):
            curr_url = url
            curr_params = params
            last_resp = None
            try:
                async def _send(client: AsyncSession, target_url: str, target_params: Any) -> Any:
                    await self._validate_url_async(target_url)
                    await self._throttle_host(target_url)
                    return await client.request(
                        method,
                        target_url,
                        headers=req_headers,
                        params=target_params,
                        json=json_body,
                        timeout=req_timeout,
                        allow_redirects=False,
                    )

                if self._async_session is not None:
                    for _ in range(_MAX_REDIRECTS + 1):
                        resp = await _send(self._async_session, curr_url, curr_params)
                        last_resp = resp
                        if allow_redirects and resp.status_code in (301, 302, 303, 307, 308):
                            loc = resp.headers.get("Location")
                            if not loc:
                                break
                            curr_url = urllib.parse.urljoin(curr_url, loc)
                            curr_params = None
                            continue
                        break
                else:
                    async with AsyncSession(
                        headers=req_headers,
                        proxies=self._pick_proxies(),
                        impersonate=self._pick_browser(),
                    ) as s:
                        for _ in range(_MAX_REDIRECTS + 1):
                            resp = await _send(s, curr_url, curr_params)
                            last_resp = resp
                            if allow_redirects and resp.status_code in (301, 302, 303, 307, 308):
                                loc = resp.headers.get("Location")
                                if not loc:
                                    break
                                curr_url = urllib.parse.urljoin(curr_url, loc)
                                curr_params = None
                                continue
                            break

                if resp.status_code == 304:
                    raise NotModifiedError(f"Not modified (304) at {curr_url}")
                if resp.status_code == 429:
                    raise RateLimitError(f"Rate limited (429) at {curr_url}")
                if 400 <= resp.status_code < 500 and resp.status_code != 408:
                    raise NetworkError(f"HTTP {resp.status_code} at {curr_url}")
                resp.raise_for_status()
                if ctx is not None and hasattr(resp, "headers"):
                    ctx["resp_etag"] = resp.headers.get("ETag") or resp.headers.get("etag")
                    ctx["resp_last_modified"] = resp.headers.get("Last-Modified") or resp.headers.get("last-modified")
                return resp
            except NotModifiedError:
                raise
            except NetworkError as ne:
                if "Blocked unsafe" in str(ne) or "HTTP 4" in str(ne) or attempt == self.config.max_retries:
                    raise
                await asyncio.sleep(self._retry_delay(attempt, last_resp))
            except Exception as e:
                if attempt == self.config.max_retries:
                    raise NetworkError(f"Async HTTP {method} failed for {url}: {e}") from e
                await asyncio.sleep(self._retry_delay(attempt, last_resp))

    def get_sync(self, url: str, headers: Optional[Dict[str, str]] = None, params: Optional[Dict[str, Any]] = None, **kwargs) -> Any:
        return self._request_sync("GET", url, headers=headers, params=params, **kwargs)

    async def get_async(self, url: str, headers: Optional[Dict[str, str]] = None, params: Optional[Dict[str, Any]] = None, **kwargs) -> Any:
        return await self._request_async("GET", url, headers=headers, params=params, **kwargs)

    def post_sync(self, url: str, headers: Optional[Dict[str, str]] = None, json: Optional[Dict[str, Any]] = None, **kwargs) -> Any:
        return self._request_sync("POST", url, headers=headers, json_body=json, **kwargs)

    async def post_async(self, url: str, headers: Optional[Dict[str, str]] = None, json: Optional[Dict[str, Any]] = None, **kwargs) -> Any:
        return await self._request_async("POST", url, headers=headers, json_body=json, **kwargs)
