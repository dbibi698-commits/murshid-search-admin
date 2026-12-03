#!/bin/bash
# Local verification for murshid-search-admin (run from the admin dir).
# Boots the mock main-service API + the admin app under gunicorn, then
# curls every page and the error paths. Kills everything at the end.
set -u
VENV=~/workspace/murshid-search/.venv/bin
cd ~/workspace/murshid-search-admin

fail=0
check() { # check <label> <expected-status> <actual-status> [extra]
  if [ "$2" = "$3" ]; then echo "PASS: $1 (HTTP $3)"; else echo "FAIL: $1 — expected HTTP $2, got HTTP $3"; fail=1; fi
}
contains() { # contains <label> <file> <pattern>
  if grep -q "$3" "$2"; then echo "PASS: $1"; else echo "FAIL: $1 — pattern '$3' not found"; fail=1; fi
}

echo "== booting mock API on 5099 =="
MOCK_ADMIN_KEY=test-key MOCK_LAST_FILE=/tmp/mock_last.json $VENV/python tests/mock_main.py >/tmp/mock.log 2>&1 &
MOCK_PID=$!
echo "== booting admin app on 5000 (good key) =="
MAIN_API_BASE=http://127.0.0.1:5099 ADMIN_API_KEY=test-key $VENV/gunicorn app:app --bind 127.0.0.1:5000 --workers 1 >/tmp/admin.log 2>&1 &
ADMIN_PID=$!
sleep 3

echo "== GET pages (good key) =="
for p in "/" "/add" "/bulk" "/sites" "/google" "/health"; do
  code=$(curl -s -o /tmp/page.html -w "%{http_code}" "http://127.0.0.1:5000$p")
  check "GET $p" 200 "$code"
done
contains "dashboard stat Total Sites" /tmp/dash.html "Total Sites"
contains "dashboard lists Senori" /tmp/dash.html "Senori Web App"
contains "dashboard lists Wikipedia" /tmp/dash.html "Wikipedia"
contains "private note on dashboard" /tmp/dash.html "Admin URL — do not share."
curl -s http://127.0.0.1:5000/sites > /tmp/sites.html
contains "sites table has URL column" /tmp/sites.html "Last Crawled"
contains "sites table has Recrawl" /tmp/sites.html "Recrawl"
contains "sites table has Delete" /tmp/sites.html "Delete"
curl -s "http://127.0.0.1:5000/sites?q=wiki" > /tmp/sitesq.html
contains "sites filter finds Wikipedia" /tmp/sitesq.html "Wikipedia"
if grep -q "BBC News" /tmp/sitesq.html; then echo "FAIL: sites filter should exclude BBC"; fail=1; else echo "PASS: sites filter excludes BBC"; fi
curl -s http://127.0.0.1:5000/google > /tmp/google.html
contains "google page shows CX" /tmp/google.html "412f83202f71b4940"
contains "google page links control panel" /tmp/google.html "programmablesearchengine.google.com"
contains "google page links public test page" /tmp/google.html "cse.google.com/cse?cx=412f83202f71b4940"
contains "google page shared-index note" /tmp/google.html "reach ALL users instantly"
curl -s http://127.0.0.1:5000/bulk > /tmp/bulk.html
contains "bulk page has textarea" /tmp/bulk.html 'name="urls"'
curl -s http://127.0.0.1:5000/add > /tmp/add.html
contains "add page has URL field" /tmp/add.html 'name="url"'

echo "== POST /bulk (multi-link add) =="
code=$(curl -s -o /tmp/bulk_post.html -w "%{http_code}" -X POST --data-urlencode "urls=https://example.com
https://news.example.org
not-a-url" http://127.0.0.1:5000/bulk)
check "POST /bulk" 200 "$code"
contains "bulk result shows Submitted 3" /tmp/bulk_post.html "Submitted"
contains "bulk result shows Added 2" /tmp/bulk_post.html "Added"
contains "bulk result shows Failed 1" /tmp/bulk_post.html "Failed"
echo "-- mock received payload: --"
cat /tmp/mock_last.json
if grep -q '"urls": \[' /tmp/mock_last.json && grep -q "https://example.com" /tmp/mock_last.json && grep -q "https://news.example.org" /tmp/mock_last.json; then
  echo "PASS: bulk posted exact JSON {urls:[...]} to mock"
else
  echo "FAIL: bulk JSON payload wrong"; fail=1
fi
if grep -q "X-Admin-Key\": \"test-key\"" /tmp/mock_last.json; then echo "PASS: X-Admin-Key header sent"; else echo "FAIL: X-Admin-Key header missing"; fail=1; fi

echo "== POST /add (single site) =="
# plain --data (no -X POST): curl follows the 302 as GET, carrying the flash cookie
code=$(curl -s -c /tmp/cj.txt -b /tmp/cj.txt -o /tmp/add_post.html -w "%{http_code}" -L --data-urlencode "url=https://single.example.com" --data-urlencode "name=Single Example" http://127.0.0.1:5000/add)
check "POST /add -> redirect to /sites" 200 "$code"
contains "add success flash" /tmp/add_post.html "Site add hoye geche"

echo "== POST /recrawl + /delete =="
code=$(curl -s -o /dev/null -w "%{http_code}" -X POST --data "id=1" http://127.0.0.1:5000/recrawl)
check "POST /recrawl" 302 "$code"
code=$(curl -s -o /dev/null -w "%{http_code}" -X POST --data "id=3" http://127.0.0.1:5000/delete)
check "POST /delete" 302 "$code"

echo "== 401 test (wrong key, admin on 5001) =="
MAIN_API_BASE=http://127.0.0.1:5099 ADMIN_API_KEY=wrong-key $VENV/gunicorn app:app --bind 127.0.0.1:5001 --workers 1 >/tmp/admin401.log 2>&1 &
ADMIN401_PID=$!
sleep 2
code=$(curl -s -o /tmp/err401.html -w "%{http_code}" http://127.0.0.1:5001/)
check "GET / with wrong key" 401 "$code"
contains "401 page explains key mismatch" /tmp/err401.html "does not match the key on the main service"

echo "== not-configured test (no key, admin on 5002) =="
MAIN_API_BASE=http://127.0.0.1:5099 $VENV/gunicorn app:app --bind 127.0.0.1:5002 --workers 1 >/tmp/admin_nc.log 2>&1 &
ADMINNC_PID=$!
sleep 2
code=$(curl -s -o /tmp/nc.html -w "%{http_code}" http://127.0.0.1:5002/)
check "GET / with no key" 503 "$code"
contains "not-configured page explains" /tmp/nc.html "ADMIN_API_KEY set kora hoyni"

echo "== 503 test (dead main service, admin on 5003) =="
MAIN_API_BASE=http://127.0.0.1:59999 ADMIN_API_KEY=test-key $VENV/gunicorn app:app --bind 127.0.0.1:5003 --workers 1 >/tmp/admin503.log 2>&1 &
ADMIN503_PID=$!
sleep 2
code=$(curl -s -o /tmp/err503.html -w "%{http_code}" http://127.0.0.1:5003/)
check "GET / with dead main service" 503 "$code"
contains "503 page explains unreachable" /tmp/err503.html "unreachable"

kill $ADMIN_PID $ADMIN401_PID $ADMINNC_PID $ADMIN503_PID $MOCK_PID 2>/dev/null
wait 2>/dev/null
echo "== DONE (fail=$fail) =="
exit $fail
