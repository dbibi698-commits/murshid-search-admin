"""Murshid Search — Admin Panel (standalone service).

Manages the main Murshid Search index through its admin API.
This service stores NOTHING itself — no database, no files.
All state lives on the main search service (MAIN_API_BASE).

Config (env vars only — never put secrets in this repo):
  MAIN_API_BASE  base URL of the main search service
                 (default https://murshid-search.onrender.com)
  ADMIN_API_KEY  secret sent as header X-Admin-Key on every API call.
                 If unset, every page shows a clear "not configured" page.
"""
import os

import requests
from flask import Flask, flash, redirect, render_template, request, url_for

app = Flask(__name__)
# Only used to sign session cookies for flash messages. Not an API key.
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "murshid-admin-dev-only-change-me")

MAIN_API_BASE = os.environ.get(
    "MAIN_API_BASE", "https://murshid-search.onrender.com"
).rstrip("/")
ADMIN_API_KEY = os.environ.get("ADMIN_API_KEY")

CSE_CX = "412f83202f71b4940"
CSE_CONTROL_PANEL = (
    "https://programmablesearchengine.google.com/controlpanel/overview?cx="
    + CSE_CX
)
CSE_PUBLIC_PAGE = "https://cse.google.com/cse?cx=" + CSE_CX


class ApiError(Exception):
    """A plain, specific failure talking to the main search service."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


def api_call(method, path, payload=None, timeout=30):
    """Call the main service's admin API. Raises ApiError on any failure."""
    if not ADMIN_API_KEY:
        raise ApiError(
            503,
            "ADMIN_API_KEY is not set on this admin service. "
            "Set it in the Render dashboard (env var ADMIN_API_KEY) "
            "and redeploy.",
        )
    url = MAIN_API_BASE + path
    try:
        resp = requests.request(
            method,
            url,
            json=payload,
            headers={"X-Admin-Key": ADMIN_API_KEY},
            timeout=timeout,
        )
    except requests.exceptions.ConnectionError:
        raise ApiError(
            503,
            "Main search service is unreachable at %s — it may be asleep "
            "(Render free tier wakes in about 50 seconds) or down. "
            "Wait a minute and try again." % MAIN_API_BASE,
        )
    except requests.exceptions.Timeout:
        raise ApiError(
            504,
            "Main search service timed out — it may be waking up. "
            "Try again in a minute.",
        )
    if resp.status_code == 401:
        raise ApiError(
            401,
            "Main search service rejected the admin key (HTTP 401) — "
            "ADMIN_API_KEY does not match the key on the main service. "
            "Check the env var on BOTH services.",
        )
    if resp.status_code == 404:
        raise ApiError(
            404,
            "Admin API endpoint not found on the main service (%s) — "
            "the main service may not have the admin API yet." % path,
        )
    if resp.status_code >= 500:
        # The main service is sick (e.g. its database is rebuilding) —
        # plain words, and the error page is served with HTTP 200
        # (see handle_api_error): the admin panel itself is healthy
        # and must never 500 because the main service did.
        raise ApiError(
            503,
            "Main search service is having a database problem — "
            "it heals itself, try again in a minute.",
        )
    if resp.status_code >= 400:
        raise ApiError(
            resp.status_code,
            "Main search service refused the request (HTTP %d): %s"
            % (resp.status_code, resp.text[:200]),
        )
    try:
        return resp.json()
    except ValueError:
        raise ApiError(
            502, "Main search service returned an unreadable response."
        )


@app.before_request
def require_admin_key():
    """If the admin key is not configured, every page explains that plainly."""
    if request.endpoint in ("health", "static"):
        return None
    if not ADMIN_API_KEY:
        return (
            render_template(
                "not_configured.html", main_api_base=MAIN_API_BASE
            ),
            503,
        )
    return None


@app.errorhandler(ApiError)
def handle_api_error(err):
    # An upstream failure (main service down or sick, HTTP 5xx) is
    # the main service's problem, not this panel's: show the plain
    # message with HTTP 200 so the admin panel never 500s. Real
    # configuration errors (401/404) keep their own status.
    http_status = 200 if err.status >= 500 else err.status
    return (
        render_template(
            "error.html", status=err.status, message=err.message
        ),
        http_status,
    )


@app.route("/health")
def health():
    return {"status": "ok"}


@app.route("/")
def dashboard():
    stats = api_call("GET", "/api/admin/stats")
    sites = api_call("GET", "/api/admin/sites")
    last_crawled = None
    for site in sites:
        stamp = site.get("last_crawled")
        if stamp and (last_crawled is None or stamp > last_crawled):
            last_crawled = stamp
    return render_template(
        "dashboard.html",
        stats=stats,
        recent=sites[:8],
        last_crawled=last_crawled,
    )


@app.route("/add", methods=["GET", "POST"])
def add_site():
    if request.method == "POST":
        url = (request.form.get("url") or "").strip()
        name = (request.form.get("name") or "").strip()
        if not url:
            flash("URL likhte hobe — khali URL add kora jabe na.", "error")
            return redirect(url_for("add_site"))
        payload = {"url": url}
        if name:
            payload["name"] = name
        result = api_call("POST", "/api/admin/add", payload)
        flash(
            "Site add hoye geche: %s" % result.get("name") or url,
            "success",
        )
        return redirect(url_for("sites"))
    return render_template("add.html")


@app.route("/bulk", methods=["GET", "POST"])
def bulk_add():
    result = None
    if request.method == "POST":
        raw = request.form.get("urls") or ""
        urls = []
        seen = set()
        for line in raw.splitlines():
            url = line.strip()
            if url and url not in seen:
                seen.add(url)
                urls.append(url)
        if not urls:
            flash("Ektao URL pelam na — ek line-e ekta kore URL likho.", "error")
            return redirect(url_for("bulk_add"))
        data = api_call("POST", "/api/admin/bulk", {"urls": urls})
        added = data.get("added", 0)
        failed = data.get("failed", []) or []
        if isinstance(added, list):
            added_count = len(added)
        else:
            added_count = int(added)
        result = {
            "submitted": len(urls),
            "added": added_count,
            "failed": failed,
        }
    return render_template("bulk.html", result=result)


@app.route("/sites")
def sites():
    sites = api_call("GET", "/api/admin/sites")
    query = (request.args.get("q") or "").strip().lower()
    if query:
        sites = [
            s
            for s in sites
            if query in (s.get("url") or "").lower()
            or query in (s.get("name") or "").lower()
        ]
    return render_template("sites.html", sites=sites, query=query)


@app.route("/recrawl", methods=["POST"])
def recrawl():
    site_id = request.form.get("id")
    api_call("POST", "/api/admin/recrawl", {"id": int(site_id)})
    flash("Recrawl shuru hoye geche (site id %s)." % site_id, "success")
    return redirect(url_for("sites"))


@app.route("/delete", methods=["POST"])
def delete_site():
    site_id = request.form.get("id")
    api_call("POST", "/api/admin/delete", {"id": int(site_id)})
    flash("Site delete hoye geche (site id %s)." % site_id, "success")
    return redirect(url_for("sites"))


@app.route("/google")
def google_search():
    return render_template(
        "google.html",
        cx=CSE_CX,
        control_panel=CSE_CONTROL_PANEL,
        public_page=CSE_PUBLIC_PAGE,
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
