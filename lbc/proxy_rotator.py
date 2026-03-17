"""
Proxy rotation with automatic cooldown and health tracking.

Usage:
    from lbc import Proxy, ProxyRotator

    rotator = ProxyRotator([
        Proxy(host="1.2.3.4", port=8080, username="user", password="pass"),
        Proxy(host="5.6.7.8", port=8080, username="user", password="pass"),
    ])

    # Get next available proxy (round-robin)
    proxy = rotator.next()

    # Report a proxy as blocked (goes into cooldown)
    rotator.report_block(proxy, cooldown=120)

    # Or use with Client
    client = Client(proxy_rotator=rotator)
"""

import time
import logging
import random
from typing import Optional, List
from dataclasses import dataclass, field

from .model import Proxy

logger = logging.getLogger("lbc.proxy_rotator")


@dataclass
class _ProxyState:
    """Internal state tracking for a single proxy."""
    proxy: Proxy
    blocked_until: float = 0.0  # timestamp when cooldown expires
    total_requests: int = 0
    total_blocks: int = 0
    total_successes: int = 0
    consecutive_blocks: int = 0
    last_used: float = 0.0

    @property
    def is_available(self) -> bool:
        return time.time() >= self.blocked_until

    @property
    def success_rate(self) -> float:
        total = self.total_successes + self.total_blocks
        if total == 0:
            return 1.0
        return self.total_successes / total

    @property
    def cooldown_remaining(self) -> float:
        remaining = self.blocked_until - time.time()
        return max(0.0, remaining)


class ProxyRotator:
    """
    Manages a pool of proxies with round-robin rotation,
    automatic cooldown on blocks, and health tracking.
    """

    def __init__(
        self,
        proxies: List[Proxy],
        default_cooldown: float = 120.0,
        max_cooldown: float = 600.0,
        include_direct: bool = False,
    ):
        """
        Args:
            proxies: List of Proxy instances to rotate through.
            default_cooldown: Default cooldown in seconds when a proxy gets blocked.
            max_cooldown: Maximum cooldown in seconds (caps exponential backoff).
            include_direct: If True, include a "no proxy" (direct connection) option
                           in the rotation as a fallback.
        """
        if not proxies and not include_direct:
            raise ValueError("At least one proxy is required, or set include_direct=True")

        self._states: List[_ProxyState] = []
        for proxy in proxies:
            self._states.append(_ProxyState(proxy=proxy))

        if include_direct:
            # None proxy = direct connection
            self._states.append(_ProxyState(proxy=None))

        self._index = 0
        self.default_cooldown = default_cooldown
        self.max_cooldown = max_cooldown

    def next(self) -> Optional[Proxy]:
        """
        Get the next available proxy using round-robin.

        Skips proxies that are in cooldown.

        Returns:
            Next available Proxy, or None if using direct connection.

        Raises:
            AllProxiesBlockedError: If all proxies are currently in cooldown.
        """
        n = len(self._states)

        for _ in range(n):
            state = self._states[self._index]
            self._index = (self._index + 1) % n

            if state.is_available:
                state.last_used = time.time()
                state.total_requests += 1
                proxy_name = state.proxy.host if state.proxy else "direct"
                logger.debug(f"Using proxy: {proxy_name}")
                return state.proxy

        # All proxies are blocked - find the one with the shortest cooldown
        soonest = min(self._states, key=lambda s: s.blocked_until)
        wait_time = soonest.cooldown_remaining

        raise AllProxiesBlockedError(
            f"All {n} proxies are in cooldown. "
            f"Shortest wait: {wait_time:.0f}s"
        )

    def next_or_wait(self) -> Optional[Proxy]:
        """
        Get the next available proxy, waiting if all are in cooldown.

        Unlike next(), this method will sleep until a proxy becomes available
        instead of raising an exception.

        Returns:
            Next available Proxy, or None if using direct connection.
        """
        try:
            return self.next()
        except AllProxiesBlockedError:
            # Wait for the soonest proxy to become available
            soonest = min(self._states, key=lambda s: s.blocked_until)
            wait_time = soonest.cooldown_remaining

            if wait_time > 0:
                proxy_name = soonest.proxy.host if soonest.proxy else "direct"
                logger.info(f"All proxies in cooldown, waiting {wait_time:.0f}s for {proxy_name}...")
                time.sleep(wait_time + 0.1)

            return self.next()

    def report_block(self, proxy: Optional[Proxy], cooldown: Optional[float] = None) -> None:
        """
        Report that a proxy was blocked (got 403 or similar).

        The proxy will be put into cooldown with exponential backoff
        based on consecutive blocks.

        Args:
            proxy: The proxy that was blocked (None for direct connection).
            cooldown: Override cooldown duration in seconds. If None,
                     uses exponential backoff based on consecutive blocks.
        """
        state = self._find_state(proxy)
        if not state:
            return

        state.total_blocks += 1
        state.consecutive_blocks += 1

        if cooldown is None:
            # Exponential backoff: default * 2^(consecutive-1), capped at max
            cooldown = min(
                self.default_cooldown * (2 ** (state.consecutive_blocks - 1)),
                self.max_cooldown,
            )
            # Add jitter (±20%)
            jitter = cooldown * 0.2
            cooldown += random.uniform(-jitter, jitter)

        state.blocked_until = time.time() + cooldown

        proxy_name = proxy.host if proxy else "direct"
        logger.warning(
            f"Proxy blocked: {proxy_name} - cooldown {cooldown:.0f}s "
            f"(consecutive: {state.consecutive_blocks})"
        )

    def report_success(self, proxy: Optional[Proxy]) -> None:
        """
        Report that a proxy successfully completed a request.

        Resets the consecutive block counter.

        Args:
            proxy: The proxy that succeeded (None for direct connection).
        """
        state = self._find_state(proxy)
        if not state:
            return

        state.total_successes += 1
        state.consecutive_blocks = 0

    def get_stats(self) -> List[dict]:
        """Get statistics for all proxies."""
        stats = []
        for state in self._states:
            proxy_name = state.proxy.host if state.proxy else "direct"
            stats.append({
                "proxy": proxy_name,
                "available": state.is_available,
                "cooldown_remaining": round(state.cooldown_remaining, 1),
                "total_requests": state.total_requests,
                "total_successes": state.total_successes,
                "total_blocks": state.total_blocks,
                "consecutive_blocks": state.consecutive_blocks,
                "success_rate": round(state.success_rate * 100, 1),
            })
        return stats

    @property
    def available_count(self) -> int:
        """Number of proxies currently available (not in cooldown)."""
        return sum(1 for s in self._states if s.is_available)

    @property
    def total_count(self) -> int:
        """Total number of proxies in the pool."""
        return len(self._states)

    def _find_state(self, proxy: Optional[Proxy]) -> Optional[_ProxyState]:
        """Find the state object for a given proxy."""
        for state in self._states:
            if state.proxy is proxy:
                return state
            if proxy and state.proxy and state.proxy.host == proxy.host and state.proxy.port == proxy.port:
                return state
        return None

    def __len__(self) -> int:
        return len(self._states)

    def __repr__(self) -> str:
        return f"ProxyRotator({self.available_count}/{self.total_count} available)"


from .exceptions import AllProxiesBlockedError  # noqa: E402
