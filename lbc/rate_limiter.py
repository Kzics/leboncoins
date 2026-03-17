"""
Token bucket rate limiter for controlling request throughput.

Usage:
    from lbc import Client

    # Max 20 requests per minute
    client = Client(max_requests_per_minute=20)

    # Or use standalone:
    from lbc.rate_limiter import RateLimiter
    limiter = RateLimiter(max_per_minute=20)
    limiter.acquire()  # blocks until a token is available
"""

import time
import threading
import logging

logger = logging.getLogger("lbc.rate_limiter")


class RateLimiter:
    """
    Token bucket rate limiter.

    Tokens are added at a steady rate (max_per_minute / 60 per second).
    Each request consumes one token. If no tokens are available,
    acquire() blocks until one is.

    The rate can be dynamically reduced when blocks are detected,
    and gradually restored when requests succeed.
    """

    def __init__(self, max_per_minute: float = 30.0, burst: int = 0):
        """
        Args:
            max_per_minute: Maximum number of requests per minute.
            burst: Extra tokens allowed for bursts above the steady rate.
                  0 means no bursting allowed (strict rate limiting).
        """
        self.base_rate = max_per_minute
        self._max_per_minute = max_per_minute
        self._max_tokens = max_per_minute + burst
        self._tokens = self._max_tokens
        self._last_refill = time.time()
        self._lock = threading.Lock()

        # Adaptive rate tracking
        self._total_requests = 0
        self._total_blocks = 0
        self._slowdown_until = 0.0
        self._slowdown_factor = 1.0  # 1.0 = normal, 0.5 = half speed, etc.

    @property
    def effective_rate(self) -> float:
        """Current effective requests per minute (accounting for slowdowns)."""
        return self._max_per_minute * self._slowdown_factor

    def acquire(self, timeout: float = 120.0) -> bool:
        """
        Acquire a token, blocking until one is available.

        Args:
            timeout: Maximum time to wait in seconds.
                    Returns False if timeout is exceeded.

        Returns:
            True if a token was acquired, False if timed out.
        """
        deadline = time.time() + timeout

        while True:
            with self._lock:
                self._refill()

                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    self._total_requests += 1
                    return True

                # Calculate wait time for next token
                rate_per_second = (self._max_per_minute * self._slowdown_factor) / 60.0
                if rate_per_second <= 0:
                    wait_time = 1.0
                else:
                    wait_time = (1.0 - self._tokens) / rate_per_second

            if time.time() + wait_time > deadline:
                logger.warning(f"Rate limiter timeout after {timeout}s")
                return False

            logger.debug(f"Rate limited, waiting {wait_time:.1f}s (rate: {self.effective_rate:.0f}/min)")
            time.sleep(min(wait_time, 1.0))  # Sleep in small increments

    def report_block(self) -> None:
        """
        Report that a request was blocked (403).

        Temporarily reduces the request rate to avoid further blocks.
        """
        with self._lock:
            self._total_blocks += 1

            # Reduce rate by 50% on each block, minimum 20% of base rate
            self._slowdown_factor = max(0.2, self._slowdown_factor * 0.5)

            # Slow down for at least 30 seconds
            self._slowdown_until = time.time() + 30.0

            logger.warning(
                f"Block reported - reducing rate to {self.effective_rate:.0f}/min "
                f"(factor: {self._slowdown_factor:.2f})"
            )

    def report_success(self) -> None:
        """
        Report that a request succeeded.

        Gradually restores the rate if it was previously reduced.
        """
        with self._lock:
            if self._slowdown_factor < 1.0 and time.time() > self._slowdown_until:
                # Gradually restore: increase by 10%
                self._slowdown_factor = min(1.0, self._slowdown_factor * 1.1)

                if self._slowdown_factor >= 0.99:
                    self._slowdown_factor = 1.0
                    logger.info("Rate fully restored")

    def _refill(self) -> None:
        """Refill tokens based on elapsed time."""
        now = time.time()
        elapsed = now - self._last_refill
        self._last_refill = now

        rate_per_second = (self._max_per_minute * self._slowdown_factor) / 60.0
        new_tokens = elapsed * rate_per_second
        self._tokens = min(self._max_tokens, self._tokens + new_tokens)

    def get_stats(self) -> dict:
        """Get rate limiter statistics."""
        with self._lock:
            return {
                "base_rate": self.base_rate,
                "effective_rate": round(self.effective_rate, 1),
                "slowdown_factor": round(self._slowdown_factor, 2),
                "tokens_available": round(self._tokens, 1),
                "total_requests": self._total_requests,
                "total_blocks": self._total_blocks,
            }

    def __repr__(self) -> str:
        return f"RateLimiter({self.effective_rate:.0f}/min, tokens={self._tokens:.1f})"
