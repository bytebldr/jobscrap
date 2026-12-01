"""Resilient HTTP Session Client with TLS Impersonation, Pooling, Rate Limiting, and SSRF Defense."""

import asyncio
import ipaddress
import logging
import socket
import time
from typing import Any, Dict, Optional
import urllib.parse
from curl_cffi.requests import AsyncSession, Session

from jobscrap.core.config import JobScrapConfig
from jobscrap.core.exceptions import NetworkError, RateLimitError

logger = logging.getLogger("jobscrap.session")


_NAT64_NET = ipaddress.IPv6Network("64:ff9b::/96")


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


def is_safe_url(url: str) -> bool:
    """OWASP A01 SSRF guard: validate HTTP/HTTPS scheme and block private/loopback/metadata IPs."""
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return False
        hostname = parsed.hostname
        if not hostname:
            return False
        if hostname.lower() in ("localhost", "metadata.google.internal", "instance-data"):
            return False
        addr_info = socket.getaddrinfo(hostname, None)
        for _, _, _, _, sockaddr in addr_info:
            ip = ipaddress.ip_address(sockaddr[0])
            if _is_disallowed_ip(ip):
                return False
        return True
    except Exception:
        return False


class HttpSession:
    """Synchronous and asynchronous resilient HTTP client with optional connection pooling."""

    def __init__(self, config: Optional[JobScrapConfig] = None):
        self.config = config or JobScrapConfig()
        self.headers = {
            "User-Agent": self.config.user_agent,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
        }
        self.proxies = {"http": self.config.proxy, "https": self.config.proxy} if self.config.proxy else None
        self._last_request_ts: float = 0.0
        self._async_session: Optional[AsyncSession] = None

    def _validate_url(self, url: str) -> None:
        if not is_safe_url(url):
            raise NetworkError(f"Blocked unsafe or private URL: {url}")

    async def __aenter__(self) -> "HttpSession":
        if self._async_session is None:
            self._async_session = AsyncSession(
                headers=self.headers,
                proxies=self.proxies,
                impersonate=self.config.impersonate_browser,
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
        self._validate_url(url)
        req_headers = {**self.headers, **(headers or {})}
        req_timeout = timeout or self.config.timeout_seconds

        for attempt in range(1, self.config.max_retries + 1):
            try:
                with Session(
                    headers=req_headers,
                    proxies=self.proxies,
                    impersonate=self.config.impersonate_browser,
                ) as s:
                    resp = s.request(
                        method,
                        url,
                        params=params,
                        json=json_body,
                        timeout=req_timeout,
                        allow_redirects=allow_redirects,
                    )
                    if resp.status_code == 429:
                        raise RateLimitError(f"Rate limited (429) at {url}")
                    resp.raise_for_status()
                    return resp
            except Exception as e:
                if attempt == self.config.max_retries:
                    raise NetworkError(f"HTTP {method} failed for {url}: {e}") from e
                time.sleep(0.5 * (2 ** (attempt - 1)))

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
        self._validate_url(url)
        req_headers = {**self.headers, **(headers or {})}
        req_timeout = timeout or self.config.timeout_seconds

        # Gentle rate limiting across shared async session
        if self.config.rate_limit_per_second > 0:
            min_interval = 1.0 / self.config.rate_limit_per_second
            now = time.monotonic()
            elapsed = now - self._last_request_ts
            if elapsed < min_interval:
                await asyncio.sleep(min_interval - elapsed)
            self._last_request_ts = time.monotonic()

        for attempt in range(1, self.config.max_retries + 1):
            try:
                if self._async_session is not None:
                    resp = await self._async_session.request(
                        method,
                        url,
                        headers=req_headers,
                        params=params,
                        json=json_body,
                        timeout=req_timeout,
                        allow_redirects=allow_redirects,
                    )
                else:
                    async with AsyncSession(
                        headers=req_headers,
                        proxies=self.proxies,
                        impersonate=self.config.impersonate_browser,
                    ) as s:
                        resp = await s.request(
                            method,
                            url,
                            params=params,
                            json=json_body,
                            timeout=req_timeout,
                            allow_redirects=allow_redirects,
                        )
                if resp.status_code == 429:
                    raise RateLimitError(f"Rate limited (429) at {url}")
                resp.raise_for_status()
                return resp
            except Exception as e:
                if attempt == self.config.max_retries:
                    raise NetworkError(f"Async HTTP {method} failed for {url}: {e}") from e
                await asyncio.sleep(0.5 * (2 ** (attempt - 1)))

    def get_sync(self, url: str, headers: Optional[Dict[str, str]] = None, params: Optional[Dict[str, Any]] = None, **kwargs) -> Any:
        return self._request_sync("GET", url, headers=headers, params=params, **kwargs)

    async def get_async(self, url: str, headers: Optional[Dict[str, str]] = None, params: Optional[Dict[str, Any]] = None, **kwargs) -> Any:
        return await self._request_async("GET", url, headers=headers, params=params, **kwargs)

    def post_sync(self, url: str, headers: Optional[Dict[str, str]] = None, json: Optional[Dict[str, Any]] = None, **kwargs) -> Any:
        return self._request_sync("POST", url, headers=headers, json_body=json, **kwargs)

    async def post_async(self, url: str, headers: Optional[Dict[str, str]] = None, json: Optional[Dict[str, Any]] = None, **kwargs) -> Any:
        return await self._request_async("POST", url, headers=headers, json_body=json, **kwargs)
