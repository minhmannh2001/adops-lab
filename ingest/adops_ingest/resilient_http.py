"""HTTP calls to ad platforms that survive transient failures."""
import random
import time

import httpx
from opentelemetry import metrics

# Exported as ads_api_errors_total{status=...} in Prometheus.
_errors = metrics.get_meter(__name__).create_counter(
    "ads.api.errors", description="Ad platform responses with HTTP 429 or 5xx")


class TokenBucket:
    """`rate` calls per second on average, up to `burst` at once.
    acquire() reserves a token and returns how long the caller must sleep before using it."""

    def __init__(self, rate: float, burst: int, clock=time.monotonic):
        self.rate, self.burst, self.clock = rate, burst, clock
        self.tokens, self.last = float(burst), clock()

    def acquire(self) -> float:
        now = self.clock()
        self.tokens = min(self.burst, self.tokens + (now - self.last) * self.rate)
        self.last = now
        self.tokens -= 1  # may go negative: that debt is the wait
        return max(0.0, -self.tokens / self.rate)


class ApiError(Exception):
    """status 0 means no response arrived (timeout, connection error)."""

    def __init__(self, url: str, status: int, attempts: int, body: str):
        super().__init__(f"{url} failed with HTTP {status} after {attempts} attempt(s): {body[:200]}")
        self.url, self.status, self.attempts = url, status, attempts


class ResilientHttp:
    def __init__(self, http: httpx.Client, *, max_attempts: int = 5, base_delay: float = 0.5,
                 max_delay: float = 8.0, rate: float | None = None, burst: int = 5,
                 quota_threshold: int = 80, quota_pause: float = 1.0,
                 sleep=time.sleep, clock=time.monotonic, rng=random.random):
        """rate: calls per second per limit_key (one bucket per ad account); None = unlimited."""
        self.http, self.max_attempts = http, max_attempts
        self.base_delay, self.max_delay = base_delay, max_delay
        self.rate, self.burst = rate, burst
        self.sleep, self.clock, self.rng = sleep, clock, rng
        self.buckets: dict[str, TokenBucket] = {}
        # ponytail: fixed pause when quota is nearly used; scale it by usage if one pause is not enough
        self.quota_threshold, self.quota_pause = quota_threshold, quota_pause

    def _backoff(self, attempt: int) -> float:
        # Exponential with jitter: workers that failed together do not retry together.
        return min(self.max_delay, self.base_delay * 2 ** (attempt - 1)) * self.rng()

    def post(self, url: str, *, limit_key: str = "", **kw) -> httpx.Response:
        return self.request("POST", url, limit_key=limit_key, **kw)

    def get(self, url: str, *, limit_key: str = "", **kw) -> httpx.Response:
        return self.request("GET", url, limit_key=limit_key, **kw)

    def request(self, method: str, url: str, *, limit_key: str = "", **kw) -> httpx.Response:
        for attempt in range(1, self.max_attempts + 1):
            self._wait_for_token(limit_key)
            try:
                res = self.http.request(method, url, **kw)
            except httpx.TransportError as e:  # timeout, connection reset: no response at all
                _errors.add(1, {"status": "transport"})
                if attempt == self.max_attempts:
                    raise ApiError(url, 0, attempt, repr(e)) from e
                self.sleep(self._backoff(attempt))
                continue
            if int(res.headers.get("X-Quota-Usage", 0)) >= self.quota_threshold:
                self.sleep(self.quota_pause)  # let the platform's window roll over before the next call
            if res.is_success:
                return res
            retryable = res.status_code >= 500 or res.status_code == 429
            if retryable:
                _errors.add(1, {"status": str(res.status_code)})
            if not retryable or attempt == self.max_attempts:
                raise ApiError(url, res.status_code, attempt, res.text)
            retry_after = res.headers.get("Retry-After")
            self.sleep(float(retry_after) if retry_after else self._backoff(attempt))

    def _wait_for_token(self, key: str) -> None:
        if self.rate is None:
            return
        if key not in self.buckets:
            self.buckets[key] = TokenBucket(self.rate, self.burst, self.clock)
        wait = self.buckets[key].acquire()
        if wait:
            self.sleep(wait)
