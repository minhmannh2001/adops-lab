from adops_ingest.resilient_http import TokenBucket


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def test_burst_is_free_then_calls_wait_for_refill():
    clock = Clock()
    bucket = TokenBucket(rate=2.0, burst=2, clock=clock)
    assert [bucket.acquire(), bucket.acquire()] == [0.0, 0.0]
    assert bucket.acquire() == 0.5          # third call in the same instant waits for one token
    clock.t = 10.0
    assert bucket.acquire() == 0.0          # long idle refills, but never above burst
    assert bucket.acquire() == 0.0
    assert bucket.acquire() == 0.5
