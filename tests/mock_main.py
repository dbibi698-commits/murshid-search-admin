"""LOCAL VERIFICATION ONLY — stub of the main Murshid Search admin API.

Implements the contract the real main service is adding:
  GET  /api/admin/stats
  GET  /api/admin/sites
  POST /api/admin/add     {url, name?}
  POST /api/admin/bulk    {urls: [...]}
  POST /api/admin/recrawl {id}
  POST /api/admin/delete  {id}
All calls require header X-Admin-Key == MOCK_ADMIN_KEY (default "test-key").

Records the last request JSON to MOCK_LAST_FILE (default /tmp/mock_last.json)
so the admin app's outgoing payloads can be inspected.

Run: python3 tests/mock_main.py   (listens on 127.0.0.1:5099)
Do NOT deploy this file — it is a test stub only.
"""
import json
import os
from datetime import datetime, timezone

from flask import Flask, jsonify, request

app = Flask(__name__)

MOCK_KEY = os.environ.get("MOCK_ADMIN_KEY")  # no default on purpose — set it when booting
if not MOCK_KEY:
    raise SystemExit("Set MOCK_ADMIN_KEY env var to boot the mock (e.g. MOCK_ADMIN_KEY=test-key)")
LAST_FILE = os.environ.get("MOCK_LAST_FILE", "/tmp/mock_last.json")

SITES = [
    {
        "id": 1,
        "url": "https://senori.web.app",
        "name": "Senori Web App",
        "status": "ok",
        "pages_indexed": 50,
        "created_at": "2026-12-03T08:00:00Z",
        "last_crawled": "2026-12-03T09:50:00Z",
    },
    {
        "id": 2,
        "url": "https://wikipedia.org",
        "name": "Wikipedia",
        "status": "ok",
        "pages_indexed": 5,
        "created_at": "2026-12-03T08:00:00Z",
        "last_crawled": "2026-12-03T09:51:00Z",
    },
    {
        "id": 3,
        "url": "https://bbc.com",
        "name": "BBC News",
        "status": "pending",
        "pages_indexed": 0,
        "created_at": "2026-12-03T08:00:00Z",
        "last_crawled": None,
    },
]
NEXT_ID = 4


def _record():
    try:
        with open(LAST_FILE, "w") as f:
            json.dump(
                {
                    "method": request.method,
                    "path": request.path,
                    "json": request.get_json(silent=True),
                    "headers": {"X-Admin-Key": request.headers.get("X-Admin-Key")},
                },
                f,
                indent=2,
            )
    except OSError:
        pass


def _auth():
    if request.headers.get("X-Admin-Key") != MOCK_KEY:
        return jsonify({"error": "unauthorized"}), 401
    return None


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@app.route("/api/admin/stats")
def stats():
    err = _auth()
    if err:
        return err
    _record()
    return jsonify(
        {
            "total_sites": len(SITES),
            "total_pages": sum(s["pages_indexed"] for s in SITES),
        }
    )


@app.route("/api/admin/sites")
def sites():
    err = _auth()
    if err:
        return err
    _record()
    return jsonify(SITES)


@app.route("/api/admin/add", methods=["POST"])
def add():
    global NEXT_ID
    err = _auth()
    if err:
        return err
    _record()
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "url required"}), 400
    site = {
        "id": NEXT_ID,
        "url": url,
        "name": data.get("name") or url.split("//")[-1].split("/")[0],
        "status": "pending",
        "pages_indexed": 0,
        "created_at": _now(),
        "last_crawled": None,
    }
    NEXT_ID += 1
    SITES.append(site)
    return jsonify(site), 201


@app.route("/api/admin/bulk", methods=["POST"])
def bulk():
    global NEXT_ID
    err = _auth()
    if err:
        return err
    _record()
    data = request.get_json(silent=True) or {}
    urls = data.get("urls") or []
    added = 0
    failed = []
    for url in urls:
        url = (url or "").strip()
        if not url.startswith("http"):
            failed.append({"url": url, "error": "not a valid http(s) URL"})
            continue
        SITES.append(
            {
                "id": NEXT_ID,
                "url": url,
                "name": url.split("//")[-1].split("/")[0],
                "status": "pending",
                "pages_indexed": 0,
                "created_at": _now(),
                "last_crawled": None,
            }
        )
        NEXT_ID += 1
        added += 1
    return jsonify({"added": added, "failed": failed})


@app.route("/api/admin/recrawl", methods=["POST"])
def recrawl():
    err = _auth()
    if err:
        return err
    _record()
    data = request.get_json(silent=True) or {}
    for s in SITES:
        if s["id"] == data.get("id"):
            s["status"] = "pending"
            return jsonify({"ok": True, "id": s["id"]})
    return jsonify({"error": "site not found"}), 404


@app.route("/api/admin/delete", methods=["POST"])
def delete():
    err = _auth()
    if err:
        return err
    _record()
    data = request.get_json(silent=True) or {}
    for i, s in enumerate(SITES):
        if s["id"] == data.get("id"):
            SITES.pop(i)
            return jsonify({"ok": True, "id": s["id"]})
    return jsonify({"error": "site not found"}), 404


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("MOCK_PORT", 5099)))
