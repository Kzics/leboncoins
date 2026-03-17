"""
FlareSolverr integration for solving Datadome/Cloudflare challenges.

FlareSolverr is a proxy server that uses a headless browser to solve
anti-bot challenges (Datadome, Cloudflare, etc.) and returns the
cookies needed to access the protected site.

Usage:
    Start FlareSolverr via Docker:
        docker run -d --name flaresolverr -p 8191:8191 ghcr.io/flaresolverr/flaresolverr:latest

    Then use it in the client:
        from lbc import Client
        client = Client(flaresolverr_url="http://localhost:8191")
"""

import time
import logging
from typing import Optional
from urllib.parse import urljoin

try:
    import httpx
    _HTTPX_AVAILABLE = True
except ImportError:
    _HTTPX_AVAILABLE = False

logger = logging.getLogger("lbc.flaresolverr")


class FlareSolverr:
    """
    Wrapper around the FlareSolverr API.

    FlareSolverr solves anti-bot challenges using a real headless browser,
    then returns the cookies and user-agent needed to make direct requests.
    """

    def __init__(self, url: str = "http://localhost:8191", timeout: float = 60.0):
        """
        Args:
            url: Base URL of the FlareSolverr instance (e.g. "http://localhost:8191").
            timeout: Maximum time in seconds to wait for challenge resolution.
        """
        if not _HTTPX_AVAILABLE:
            raise ImportError(
                "httpx is required for FlareSolverr support. "
                "Install it with: pip install httpx"
            )

        self.url = url.rstrip("/")
        self.timeout = timeout
        self._session_id: Optional[str] = None
        self._http = httpx.Client(timeout=timeout + 10)

    def _post(self, payload: dict) -> dict:
        """Send a POST request to the FlareSolverr /v1 endpoint."""
        endpoint = f"{self.url}/v1"
        try:
            response = self._http.post(endpoint, json=payload)
            response.raise_for_status()
            data = response.json()

            if data.get("status") == "ok":
                return data
            else:
                error_msg = data.get("message", "Unknown FlareSolverr error")
                logger.error(f"FlareSolverr error: {error_msg}")
                raise FlareSolverrError(error_msg)

        except httpx.HTTPStatusError as e:
            raise FlareSolverrError(f"FlareSolverr HTTP error: {e.response.status_code}") from e
        except httpx.ConnectError:
            raise FlareSolverrError(
                f"Cannot connect to FlareSolverr at {self.url}. "
                "Make sure it's running: docker run -d -p 8191:8191 ghcr.io/flaresolverr/flaresolverr:latest"
            )

    def create_session(self) -> str:
        """
        Create a persistent FlareSolverr browser session.

        Returns:
            Session ID string.
        """
        payload = {
            "cmd": "sessions.create",
            "maxTimeout": int(self.timeout * 1000),
        }
        data = self._post(payload)
        self._session_id = data.get("session", data.get("solution", {}).get("session"))

        # The session ID is in the response
        if not self._session_id:
            # Try to extract from the response structure
            self._session_id = f"lbc_{int(time.time())}"
            payload_with_id = {
                "cmd": "sessions.create",
                "session": self._session_id,
                "maxTimeout": int(self.timeout * 1000),
            }
            self._post(payload_with_id)

        logger.info(f"FlareSolverr session created: {self._session_id}")
        return self._session_id

    def destroy_session(self) -> None:
        """Destroy the current FlareSolverr browser session."""
        if self._session_id:
            try:
                payload = {
                    "cmd": "sessions.destroy",
                    "session": self._session_id,
                }
                self._post(payload)
                logger.info(f"FlareSolverr session destroyed: {self._session_id}")
            except FlareSolverrError:
                logger.warning(f"Failed to destroy FlareSolverr session: {self._session_id}")
            finally:
                self._session_id = None

    def solve(self, target_url: str = "https://www.leboncoin.fr/") -> "FlareSolverrResult":
        """
        Solve the anti-bot challenge for the target URL.

        This navigates a real headless browser to the target URL,
        waits for any challenges (Datadome, Cloudflare) to be solved,
        and returns the cookies + user-agent.

        Args:
            target_url: The URL to solve challenges for.

        Returns:
            FlareSolverrResult with cookies, user_agent, and status.
        """
        payload = {
            "cmd": "request.get",
            "url": target_url,
            "maxTimeout": int(self.timeout * 1000),
        }

        if self._session_id:
            payload["session"] = self._session_id

        logger.info(f"Solving challenge for: {target_url}")
        start = time.time()

        data = self._post(payload)
        elapsed = time.time() - start

        solution = data.get("solution", {})

        # Extract cookies from the solution
        cookies = {}
        for cookie in solution.get("cookies", []):
            cookies[cookie["name"]] = cookie["value"]

        user_agent = solution.get("userAgent", "")
        status_code = solution.get("status", 0)

        logger.info(
            f"Challenge solved in {elapsed:.1f}s - "
            f"status={status_code}, cookies={len(cookies)}, "
            f"ua={user_agent[:50]}..."
        )

        return FlareSolverrResult(
            cookies=cookies,
            user_agent=user_agent,
            status=status_code,
            elapsed=elapsed,
        )

    def is_available(self) -> bool:
        """Check if FlareSolverr is reachable and running."""
        try:
            response = self._http.get(f"{self.url}/health", timeout=5)
            return response.status_code == 200
        except Exception:
            try:
                # Some versions don't have /health, try /v1
                response = self._http.post(
                    f"{self.url}/v1",
                    json={"cmd": "sessions.list"},
                    timeout=5,
                )
                return response.status_code == 200
            except Exception:
                return False

    def close(self) -> None:
        """Clean up resources."""
        self.destroy_session()
        self._http.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class FlareSolverrResult:
    """Result from a FlareSolverr challenge resolution."""

    __slots__ = ("cookies", "user_agent", "status", "elapsed")

    def __init__(self, cookies: dict, user_agent: str, status: int, elapsed: float):
        self.cookies = cookies
        self.user_agent = user_agent
        self.status = status
        self.elapsed = elapsed

    def get_cookie_string(self) -> str:
        """Get cookies as a single string (name=value; name2=value2)."""
        return "; ".join(f"{k}={v}" for k, v in self.cookies.items())

    def __repr__(self):
        return (
            f"FlareSolverrResult(status={self.status}, "
            f"cookies={len(self.cookies)}, elapsed={self.elapsed:.1f}s)"
        )


from .exceptions import FlareSolverrError  # noqa: E402
