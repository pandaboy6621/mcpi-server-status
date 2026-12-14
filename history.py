"""24-hour heartbeat buckets, shared by the Flask app and the static GitHub Pages build."""
import time

import config
import db

HEARTBEAT_BUCKETS = 96          # 24h split into 15-minute slots
BUCKET_MS = 15 * 60 * 1000


def build_history(now_ms=None):
    """Per server: 96 slots covering the last 24h. 1 = seen online, 0 = only seen offline, None = no data."""
    now_ms = now_ms or int(time.time() * 1000)
    since_ms = now_ms - HEARTBEAT_BUCKETS * BUCKET_MS
    addresses = [s["address"] for s in config.load_servers()]
    history = {a: [None] * HEARTBEAT_BUCKETS for a in addresses}

    for row in db.fetch_history_since(since_ms):
        buckets = history.get(row["address"])
        if buckets is None:
            continue
        idx = (row["recorded_at"] - since_ms) // BUCKET_MS
        if 0 <= idx < HEARTBEAT_BUCKETS:
            buckets[idx] = 1 if row["online"] or buckets[idx] == 1 else 0

    return {
        "since": since_ms,
        "bucket_ms": BUCKET_MS,
        "servers": [{"address": a, "buckets": b} for a, b in history.items()],
    }
