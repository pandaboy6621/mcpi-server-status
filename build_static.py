"""Build a static copy of the site with fresh results, for GitHub Pages.

    python build_static.py [output_dir]      # default: _site

GitHub Pages can't run the Flask app, so a scheduled GitHub Actions job runs this instead:
it pings every server once, builds the page plus status.json / history.json, and deploys it.
State (uptime, last seen, the last 24h of checks) is carried between runs by reading the
previous status.json and samples.json back from the live site (MCPI_SITE_URL).
"""
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request

OUT_DIR = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "_site")
SITE_URL = os.environ.get("MCPI_SITE_URL", "").rstrip("/")
# How often the workflow is scheduled. GitHub often starts scheduled runs late, so the page
# only calls the data stale after STALE_AFTER_MIN minutes.
INTERVAL = float(os.environ.get("MCPI_PING_INTERVAL", "300"))
STALE_AFTER_MIN = float(os.environ.get("MCPI_STALE_AFTER_MIN", "60"))

# Keep the checker's files out of the repo while building.
os.environ["MCPI_DATA_DIR"] = tempfile.mkdtemp(prefix="mcpi-")

import config  # noqa: E402  (must come after MCPI_DATA_DIR is set)
import db  # noqa: E402
import history  # noqa: E402
import ping  # noqa: E402

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def fetch_json(name):
    if not SITE_URL:
        return None
    try:
        req = urllib.request.Request(f"{SITE_URL}/{name}?t={int(time.time())}",
                                     headers={"User-Agent": "mcpi-server-status-build"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.load(resp)
    except Exception as exc:
        print(f"[build] no previous {name} ({exc}); starting fresh")
        return None


def restore_previous_state():
    prev_status = fetch_json("status.json")
    if isinstance(prev_status, dict) and prev_status.get("servers"):
        with open(config.STATUS_PATH, "w", encoding="utf-8") as f:
            json.dump(prev_status, f)

    db.init_db()
    samples = fetch_json("samples.json") or []
    rows_by_time = {}
    for s in samples:
        rows_by_time.setdefault(s["recorded_at"], []).append(
            {"address": s["address"], "online": bool(s["online"])})
    for recorded_at, rows in rows_by_time.items():
        db.log_history(rows, recorded_at)
    print(f"[build] restored {len(samples)} samples")


def write_json(name, data):
    with open(os.path.join(OUT_DIR, name), "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))


def main():
    restore_previous_state()
    # run_ping keeps counting uptime across gaps of up to 4x the interval it's given;
    # use the stale window so late GitHub runs don't reset everyone's uptime.
    results = ping.run_ping(interval=STALE_AFTER_MIN * 60 / 4)
    now_ms = int(time.time() * 1000)

    shutil.rmtree(OUT_DIR, ignore_errors=True)
    shutil.copytree(os.path.join(BASE_DIR, "static"), os.path.join(OUT_DIR, "static"))
    shutil.copy(os.path.join(BASE_DIR, "templates", "index.html"), os.path.join(OUT_DIR, "index.html"))
    open(os.path.join(OUT_DIR, ".nojekyll"), "w").close()

    write_json("status.json", {
        "checked_at": now_ms,
        "interval": INTERVAL,
        "server_time": now_ms,
        "mode": "static",
        "stale_after_ms": int(STALE_AFTER_MIN * 60 * 1000),
        "servers": sorted(results, key=lambda s: not s.get("online")),
    })
    write_json("history.json", history.build_history(now_ms))
    # Raw checks from the last 24h, read back by the next run.
    write_json("samples.json", db.fetch_history_since(now_ms - history.HEARTBEAT_BUCKETS * history.BUCKET_MS))

    up = sum(1 for s in results if s["online"])
    print(f"[build] {up}/{len(results)} online, site written to {OUT_DIR}")


if __name__ == "__main__":
    main()
