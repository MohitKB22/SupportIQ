"""Redis helpers. Real-time and rate limits degrade safely when Redis is down."""
import json
import logging
import time
from collections import defaultdict

import redis

from app.core.config import settings
from app.core.errors import TooMany

log = logging.getLogger("supportiq")
client = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True, socket_timeout=2, socket_connect_timeout=1)
_local: dict[str, list[float]] = defaultdict(list)


def publish(channel: str, message: dict) -> None:
    try:
        client.publish(channel, json.dumps(message, default=str))
    except redis.RedisError:
        log.warning("realtime publish failed", extra={"channel": channel})


def rate_limit(key: str, limit: int, seconds: int) -> None:
    """Fixed window. Falls back to counting in this process if Redis is unreachable."""
    window = int(time.time() // seconds)
    try:
        k = f"rl:{key}:{window}"
        p = client.pipeline()
        p.incr(k)
        p.expire(k, seconds)
        count = p.execute()[0]
    except redis.RedisError:
        cutoff = time.time() - seconds
        _local[key] = [t for t in _local[key] if t > cutoff] + [time.time()]
        count = len(_local[key])
    if count > limit:
        raise TooMany("Too many attempts. Wait a minute and try again.", headers={"Retry-After": str(seconds)})


def once(key: str, seconds: int) -> bool:
    """True the first time a key is used. Fails closed: used for single-use tokens."""
    try:
        return bool(client.set(f"once:{key}", 1, nx=True, ex=seconds))
    except redis.RedisError:
        return False
