from curl_cffi import requests, BrowserTypeLiteral
from typing import Optional
import random
import uuid
import time
import logging

from ..model import Proxy
from ..proxy_rotator import ProxyRotator

logger = logging.getLogger("lbc.session")


class SessionMixin:
    def __init__(self, proxy: Optional[Proxy] = None, impersonate: BrowserTypeLiteral = None,
            request_verify: bool = True, proxy_rotator: Optional[ProxyRotator] = None,
            flaresolverr_url: Optional[str] = None, **kwargs):

        self._proxy_rotator = proxy_rotator
        self._flaresolverr = None
        self._flaresolverr_url = flaresolverr_url
        self._cookie_timestamp: float = 0.0
        self._cookie_max_age: float = 600.0  # Refresh cookies every 10 minutes

        # If a proxy rotator is provided, use it for the initial proxy
        if proxy_rotator and proxy is None:
            try:
                proxy = proxy_rotator.next()
            except Exception:
                pass

        self.session = self._init_session(proxy=proxy, impersonate=impersonate, request_verify=request_verify)
        self._proxy = proxy
        self._impersonate = impersonate

        # Init FlareSolverr if URL provided
        if flaresolverr_url:
            self._init_flaresolverr(flaresolverr_url)

        super().__init__(**kwargs)

    def _init_flaresolverr(self, url: str) -> None:
        """Initialize the FlareSolverr client."""
        try:
            from ..flaresolverr import FlareSolverr
            self._flaresolverr = FlareSolverr(url=url)
            if self._flaresolverr.is_available():
                logger.info(f"FlareSolverr connected at {url}")
            else:
                logger.warning(f"FlareSolverr not reachable at {url}, will retry on 403")
        except ImportError:
            logger.warning("httpx not installed, FlareSolverr disabled. Install with: pip install httpx")
            self._flaresolverr = None

    def _generate_user_agent(self) -> str:
        # LBC;<OS>;<OS_VERSION>;<MODEL>;phone;<DEVICE_ID>;wifi;<APP_VERSION>
        os = random.choice(["iOS", "Android"])
        if os == "iOS":
            os_version = random.choice(["18.0", "18.1", "18.2", "18.3", "18.4", "18.5", "18.6", "18.7", "18.7.3",
                    "26.0", "26.1", "26.2"])
            model = "iPhone"
            device_id = str(uuid.uuid4())
            app_version = random.choice(["101.45.0", "101.44.0", "101.43.1", "101.43.0", "101.42.1", "101.42.0", "101.41.0", "101.40.0", "101.39.0", "101.38.0"])
        else:
            os_version = random.choice(["11", "12", "13", "14", "15"])
            model = random.choice(["SM-G991B", "SM-G996B", "SM-G998B", "SM-S911B", "SM-S916B", "SM-S918B", "SM-A505F", "SM-A546B", "SM-A137F", "SM-M336B",
                    "Pixel 5", "Pixel 6", "Pixel 6a", "Pixel 7", "Pixel 7 Pro", "Pixel 8", "Pixel 8 Pro",
                    "Mi 10", "Mi 11", "Mi 11 Lite", "Redmi Note 10", "Redmi Note 11", "Redmi Note 12", "POCO F3", "POCO F4", "POCO X3 Pro",
                    "ONEPLUS A6003", "ONEPLUS A6013", "ONEPLUS A5000", "ONEPLUS A5010", "OnePlus 8", "OnePlus 9", "OnePlus 10 Pro", "OnePlus Nord"])
            device_id = uuid.uuid4().hex[:16]
            app_version = random.choice(["100.85.2", "100.84.1", "100.83.1", "100.82.0", "100.81.1"])
        return f"LBC;{os};{os_version};{model};phone;{device_id};wifi;{app_version}"

    def _init_session(self, proxy: Optional[Proxy] = None, impersonate: BrowserTypeLiteral = None, request_verify: bool = True) -> requests.Session:
        """
        Initializes an HTTP session with optional proxy configuration and browser impersonation.

        If no `impersonate` value is provided, a random browser type will be selected among common options.

        Args:
            proxy (Optional[Proxy], optional): Proxy configuration to use for the session.
            impersonate (BrowserTypeLiteral, optional): Browser type to impersonate for requests.
            request_verify (bool, optional): Whether to verify SSL certificates. Defaults to True.

        Returns:
            requests.Session: A configured session instance ready to send requests.
        """
        if impersonate == None: # Pick a random browser client
            impersonate: BrowserTypeLiteral = random.choice(
                [
                    "safari",
                    "safari_ios",
                    "chrome_android",
                    "firefox"
                ]
            )

        session = requests.Session(
            impersonate=impersonate
        )

        session.headers.update(
            {
                'User-Agent': self._generate_user_agent(),
                'Sec-Fetch-Dest': 'empty',
                'Sec-Fetch-Mode': 'cors',
                'Sec-Fetch-Site': 'same-site',
            }
        )
        if proxy:
            session.proxies = {
                "http": proxy.url,
                "https": proxy.url
            }

        session.get("https://www.leboncoin.fr/", verify=request_verify) # Init cookies
        self._cookie_timestamp = time.time()
        return session

    def _rotate_session(self, request_verify: bool = True) -> None:
        """
        Rotate the session: new fingerprint, new proxy (if rotator available), fresh cookies.

        Called after a 403 to get a completely fresh identity.
        """
        new_proxy = self._proxy

        # Rotate proxy if we have a rotator
        if self._proxy_rotator:
            # Report the current proxy as blocked
            self._proxy_rotator.report_block(self._proxy)

            # Get next available proxy
            try:
                new_proxy = self._proxy_rotator.next_or_wait()
            except Exception as e:
                logger.warning(f"Proxy rotation failed: {e}, keeping current proxy")

        self._proxy = new_proxy
        # Always pick a new random fingerprint (impersonate=None triggers random selection)
        self.session = self._init_session(
            proxy=new_proxy,
            impersonate=None,
            request_verify=request_verify
        )

        proxy_name = new_proxy.host if new_proxy else "direct"
        logger.info(f"Session rotated - proxy: {proxy_name}")

    def _solve_with_flaresolverr(self, request_verify: bool = True) -> bool:
        """
        Use FlareSolverr to solve a Datadome challenge and inject cookies into the session.

        Returns:
            True if challenge was solved and cookies were injected, False otherwise.
        """
        if not self._flaresolverr:
            if self._flaresolverr_url:
                self._init_flaresolverr(self._flaresolverr_url)
            if not self._flaresolverr:
                return False

        try:
            result = self._flaresolverr.solve("https://www.leboncoin.fr/")

            if result.cookies:
                # Inject the solved cookies into our curl_cffi session
                for name, value in result.cookies.items():
                    self.session.cookies.set(name, value)

                self._cookie_timestamp = time.time()
                logger.info(f"FlareSolverr injected {len(result.cookies)} cookies")
                return True
            else:
                logger.warning("FlareSolverr returned no cookies")
                return False

        except Exception as e:
            logger.error(f"FlareSolverr failed: {e}")
            return False

    def _should_refresh_cookies(self) -> bool:
        """Check if cookies should be proactively refreshed."""
        if self._cookie_timestamp == 0:
            return True
        return (time.time() - self._cookie_timestamp) >= self._cookie_max_age

    def _refresh_cookies_if_needed(self) -> None:
        """Proactively refresh cookies if they're getting old."""
        if self._should_refresh_cookies():
            logger.debug("Proactively refreshing cookies...")
            try:
                self.session.get(
                    "https://www.leboncoin.fr/",
                    verify=getattr(self, 'request_verify', True)
                )
                self._cookie_timestamp = time.time()
            except Exception as e:
                logger.warning(f"Cookie refresh failed: {e}")

    @property
    def proxy(self) -> Proxy:
        return self._proxy

    @proxy.setter
    def proxy(self, value: Proxy):
        if value:
            if isinstance(value, Proxy):
                self.session.proxies = {
                    "http": value.url,
                    "https": value.url
                }
            else:
                raise TypeError("Proxy must be an instance of the lbc.Proxy")
        else:
            self.session.proxies = {}
        self._proxy = value
