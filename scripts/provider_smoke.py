#!/usr/bin/env python3
"""One-request live smoke test for The Odds API; never prints the API key."""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

key = os.environ.get("ODDS_API_KEY", "").strip()
if not key:
    print("SKIP: ODDS_API_KEY is not configured; no provider request was made.")
    sys.exit(0)

sport_key = os.environ.get("ODDS_SPORT_KEY", "soccer_epl").strip()
region = os.environ.get("ODDS_REGION", "us").strip()
if sport_key not in {"soccer_epl", "basketball_nba"}:
    raise SystemExit("Refusing unsupported sport_key; allowed: soccer_epl, basketball_nba")
if region not in {"us", "uk", "eu", "au"}:
    raise SystemExit("Refusing unsupported region; allowed: us, uk, eu, au")

params = urllib.parse.urlencode({
    "apiKey": key,
    "regions": region,
    "markets": "spreads",
    "oddsFormat": "decimal",
    "dateFormat": "iso",
})
url = f"https://api.the-odds-api.com/v4/sports/{sport_key}/odds?{params}"
request = urllib.request.Request(url, headers={"User-Agent": "WolfEdge-provider-smoke/1.0"})
try:
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))
        headers = response.headers
except urllib.error.HTTPError as exc:
    print(f"PROVIDER ERROR: HTTP {exc.code}")
    print("credits_used:", exc.headers.get("x-requests-used", "unknown"))
    print("credits_remaining:", exc.headers.get("x-requests-remaining", "unknown"))
    raise SystemExit(1)
except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
    print(f"PROVIDER ERROR: {type(exc).__name__}: {str(exc)[:180]}")
    raise SystemExit(1)

if not isinstance(payload, list):
    raise SystemExit("PROVIDER ERROR: odds response was not a list")

events_with_spreads = 0
for event in payload:
    if not isinstance(event, dict):
        continue
    if any(
        isinstance(book, dict)
        and any(isinstance(market, dict) and market.get("key") == "spreads"
                for market in (book.get("markets") or []))
        for book in (event.get("bookmakers") or [])
    ):
        events_with_spreads += 1

print("provider: the_odds_api")
print("sport_key:", sport_key)
print("region:", region)
print("events_returned:", len(payload))
print("events_with_spreads:", events_with_spreads)
print("credits_used:", headers.get("x-requests-used", "unknown"))
print("credits_remaining:", headers.get("x-requests-remaining", "unknown"))
print("result: valid response")
