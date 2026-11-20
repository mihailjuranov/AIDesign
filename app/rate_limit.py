import time
from collections import defaultdict, deque

from app.errors import HttpError


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str, limit: int) -> None:
        if limit <= 0:
            return
        now = time.monotonic()
        bucket = self._hits[key]
        while bucket and now - bucket[0] >= 60:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HttpError(429, "Слишком много запросов, попробуйте через минуту")
        bucket.append(now)
