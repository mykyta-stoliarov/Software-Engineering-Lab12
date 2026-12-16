"""Virtual queue (waiting room) for the premiere sale (task 3).

* At sale start every visitor gets a position (in production: Redis ZADD
  queue:<film> <arrival_ts> <visitor_id>; arrivals in the first seconds
  before opening are shuffled so that refresh speed gives no advantage).
* The admitter lets `rate_per_s` visitors in per second and gives each an
  HMAC-signed access token valid for 10 minutes.
* API Gateway accepts /holds and /payments only with a valid token, so the
  booking service sees a controlled flow instead of 33 000+ QPS.
"""
import hashlib
import hmac
import random
from typing import Dict, List, Optional

SECRET = b"rotate-me-in-vault"
TOKEN_TTL_S = 600


def sign(visitor_id: str, film_id: str, expires: int) -> str:
    msg = f"{visitor_id}|{film_id}|{expires}".encode()
    return hmac.new(SECRET, msg, hashlib.sha256).hexdigest()


def verify(token: Dict, now: float) -> bool:
    expected = sign(token["visitor_id"], token["film_id"], token["expires"])
    return hmac.compare_digest(expected, token["sig"]) and now < token["expires"]


class WaitingRoom:
    def __init__(self, film_id: str, rate_per_s: int, seed: int = 0):
        self.film_id = film_id
        self.rate_per_s = rate_per_s
        self.queue: List[str] = []
        self.admitted = 0
        self._rng = random.Random(seed)

    def open_sale(self, early_visitors: List[str]) -> None:
        """Everyone who was on the page before the start gets a random position."""
        early = list(early_visitors)
        self._rng.shuffle(early)
        self.queue.extend(early)

    def join(self, visitor_id: str) -> int:
        self.queue.append(visitor_id)
        return len(self.queue)

    def position(self, visitor_id: str) -> int:
        return self.queue.index(visitor_id) + 1 - self.admitted

    def eta_seconds(self, visitor_id: str) -> float:
        return max(0, self.position(visitor_id)) / self.rate_per_s

    def admit_tick(self, now: int) -> List[Dict]:
        """One second of the admitter: next `rate_per_s` visitors get tokens."""
        batch = self.queue[self.admitted:self.admitted + self.rate_per_s]
        self.admitted += len(batch)
        expires = now + TOKEN_TTL_S
        return [{"visitor_id": v, "film_id": self.film_id, "expires": expires,
                 "sig": sign(v, self.film_id, expires)} for v in batch]


def gateway_allows(token: Optional[Dict], now: float) -> bool:
    return token is not None and verify(token, now)
