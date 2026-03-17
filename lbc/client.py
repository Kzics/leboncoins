from typing import Optional, Union, List
from curl_cffi import BrowserTypeLiteral
import time
import random
import logging

from .mixin import (
    SessionMixin,
    SearchMixin,
    UserMixin,
    AdMixin
)
from .model import Proxy
from .proxy_rotator import ProxyRotator
from .rate_limiter import RateLimiter
from .exceptions import DatadomeError, RequestError, NotFoundError

logger = logging.getLogger("lbc.client")


class Client(
    SessionMixin,
    SearchMixin,
    UserMixin,
    AdMixin
):
    def __init__(
        self,
        proxy: Optional[Proxy] = None,
        impersonate: BrowserTypeLiteral = None,
        request_verify: bool = True,
        timeout: float = 30.0,
        max_retries: int = 5,
        proxy_rotator: Optional[ProxyRotator] = None,
        flaresolverr_url: Optional[str] = None,
        max_requests_per_minute: Optional[float] = None,
    ):
        """
        Initializes a Leboncoin Client instance with optional proxy, browser impersonation,
        anti-bot bypass, and rate limiting.

        Args:
            proxy (Optional[Proxy], optional): Single proxy to use. Ignored if proxy_rotator is provided.
            impersonate (BrowserTypeLiteral, optional): Browser type to impersonate. If None, randomly chosen.
            request_verify (bool, optional): Whether to verify SSL certificates. Defaults to True.
            timeout (float, optional): Request timeout in seconds. Defaults to 30.
            max_retries (int, optional): Max retries on 403 errors. Defaults to 5.
            proxy_rotator (Optional[ProxyRotator], optional): Proxy pool with rotation and cooldown.
            flaresolverr_url (Optional[str], optional): FlareSolverr URL (e.g. "http://localhost:8191").
                Used as last-resort fallback to solve Datadome challenges with a headless browser.
            max_requests_per_minute (Optional[float], optional): Rate limit. If set, requests are
                throttled to this rate using a token bucket algorithm.
        """
        super().__init__(
            proxy=proxy,
            impersonate=impersonate,
            request_verify=request_verify,
            proxy_rotator=proxy_rotator,
            flaresolverr_url=flaresolverr_url,
        )

        self.request_verify = request_verify
        self.timeout = timeout
        self.max_retries = max_retries

        # Rate limiter
        self._rate_limiter: Optional[RateLimiter] = None
        if max_requests_per_minute:
            self._rate_limiter = RateLimiter(max_per_minute=max_requests_per_minute)
            logger.info(f"Rate limiter enabled: {max_requests_per_minute} req/min")

    def _fetch(self, method: str, url: str, payload: Optional[dict] = None, max_retries: int = -1) -> dict:
        """
        Internal method to send an HTTP request with retry logic.

        Features:
        - Exponential backoff with jitter on 403 errors
        - Session rotation (new fingerprint + proxy) on each retry
        - FlareSolverr fallback on persistent 403s
        - Rate limiting (if configured)
        - Proactive cookie refresh

        Args:
            method (str): HTTP method ("GET", "POST").
            url (str): Full URL of the API endpoint.
            payload (Optional[dict], optional): JSON payload for POST requests.
            max_retries (int, optional): Number of retries. -1 uses self.max_retries.

        Raises:
            DatadomeError: When blocked by Datadome after all retries are exhausted.
            RequestError: For other HTTP errors.
            NotFoundError: When the resource is not found (404/410).

        Returns:
            dict: Parsed JSON response.
        """
        if max_retries == -1:
            max_retries = self.max_retries

        # Rate limiting
        if self._rate_limiter:
            if not self._rate_limiter.acquire():
                raise RequestError("Rate limiter timeout - too many requests queued.")

        # Proactive cookie refresh
        self._refresh_cookies_if_needed()

        last_exception = None

        for attempt in range(max_retries + 1):
            try:
                response = self.session.request(
                    method=method,
                    url=url,
                    json=payload,
                    verify=self.request_verify,
                    timeout=self.timeout
                )

                if response.ok:
                    # Report success to proxy rotator and rate limiter
                    if self._proxy_rotator:
                        self._proxy_rotator.report_success(self._proxy)
                    if self._rate_limiter:
                        self._rate_limiter.report_success()
                    return response.json()

                elif response.status_code == 403:
                    remaining = max_retries - attempt
                    logger.warning(
                        f"403 blocked (attempt {attempt + 1}/{max_retries + 1}) - "
                        f"{remaining} retries remaining"
                    )

                    # Report block to rate limiter
                    if self._rate_limiter:
                        self._rate_limiter.report_block()

                    if remaining <= 0:
                        # Last resort: try FlareSolverr before giving up
                        if self._flaresolverr or self._flaresolverr_url:
                            logger.info("All retries exhausted, attempting FlareSolverr...")
                            if self._solve_with_flaresolverr(self.request_verify):
                                # Retry once more with the solved cookies
                                response = self.session.request(
                                    method=method,
                                    url=url,
                                    json=payload,
                                    verify=self.request_verify,
                                    timeout=self.timeout
                                )
                                if response.ok:
                                    if self._proxy_rotator:
                                        self._proxy_rotator.report_success(self._proxy)
                                    return response.json()

                        # All retries + FlareSolverr exhausted
                        if self.proxy:
                            raise DatadomeError(
                                "Access blocked by Datadome: your proxy appears to have a poor reputation, try to change it."
                            )
                        else:
                            raise DatadomeError(
                                "Access blocked by Datadome: your activity was flagged as suspicious. "
                                "Please avoid sending excessive requests."
                            )

                    # --- Exponential backoff with jitter ---
                    base_delay = 2.0 * (2 ** attempt)  # 2s, 4s, 8s, 16s, 32s...
                    max_delay = min(base_delay, 60.0)   # Cap at 60s
                    jitter = random.uniform(0, max_delay * 0.5)
                    delay = max_delay + jitter

                    logger.info(f"Backoff: waiting {delay:.1f}s before retry...")
                    time.sleep(delay)

                    # Try FlareSolverr mid-retry (every other attempt after the 2nd)
                    if attempt >= 1 and attempt % 2 == 1 and (self._flaresolverr or self._flaresolverr_url):
                        logger.info("Attempting FlareSolverr mid-retry...")
                        if self._solve_with_flaresolverr(self.request_verify):
                            continue  # Retry with new cookies, skip session rotation

                    # Rotate session: new fingerprint + new proxy
                    self._rotate_session(request_verify=self.request_verify)

                elif response.status_code in (404, 410):
                    raise NotFoundError("Unable to find ad or user.")

                else:
                    raise RequestError(f"Request failed with status code {response.status_code}.")

            except (DatadomeError, NotFoundError, RequestError):
                raise
            except Exception as e:
                last_exception = e
                logger.error(f"Request error (attempt {attempt + 1}): {e}")

                if attempt < max_retries:
                    delay = 2.0 * (2 ** attempt) + random.uniform(0, 2)
                    time.sleep(delay)
                    self._rotate_session(request_verify=self.request_verify)
                else:
                    raise RequestError(f"Request failed after {max_retries + 1} attempts: {e}") from e
