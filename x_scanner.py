"""
MoneyRadar Agent – X (Twitter) scanner
Uses TwittrAPI (main) and Blipbird (backup) – third-party paid data providers,
NOT the official X API.

Why a third-party provider: X's official API costs ~$0.005 per read with no
subscription tier under $200/month for meaningful access. These charge roughly
$0.15 per 1,000 tweets returned.

Cost at the current setup (every 2 hours = 12 runs/day, ~20 tweets per query):
  12 English + 6 Chinese + 3 Korean = 21 queries/run
  21 x 12 x 20 = ~5,000 tweets/day = ~$0.75/day = ~$23/month
To cut cost, remove queries in config.py or set X_LANGUAGES below to ["en"].

Trade-off: this is NOT an official X partner. It's a data reseller. If X changes
how it blocks scraping, this could stop working with no advance notice.

Setup: sign up at https://www.twittrapi.com, get an API key, set it as the
TWITTERAPI_IO_KEY environment variable (GitHub Actions secret), and keep
X_ENABLED = True in config.py.
"""

import os
import time
from datetime import datetime, timedelta, timezone

import requests
import config
from config import X_SEARCH_QUERIES, X_ENABLED

# TwitterAPI.io shut down on Dec 19, 2026. TwittrAPI accepts the same paths,
# header (X-API-Key) and JSON, so only the host changed. Key stays in the
# TWITTERAPI_IO_KEY secret.
TWITTERAPI_IO_URL = os.getenv("X_API_URL", "https://api.twittrapi.com/twitter/tweet/advanced_search")
# Backup provider (same paths/JSON). Only used when TwittrAPI answers "busy"
# on a search, which mostly happens to keyword searches. Key: BLIPBIRD_KEY secret.
BLIPBIRD_URL = "https://api.blipbird.com/twitter/tweet/advanced_search"

# Which language sets to run. Remove "zh" or "ko" to switch them off.
X_LANGUAGES = ["en", "zh", "ko"]

# Fallback window when main.py doesn't pass a "since" time (first run, or an
# old main.py). Normally the scanner reads only tweets since the last run.
X_LOOKBACK_DAYS = 3
X_MAX_PAGES = getattr(config, "X_MAX_PAGES", 3)


# How the last scan_x() call went — main.py uses this to notice when X is down
# (e.g. the X data credits ran out) instead of silently scanning nothing.
X_STATUS = {"requests": 0, "errors": 0, "last_error": "", "credit_problem": False, "backup_used": 0, "backup_ok": 0,
            "backup_problem": "", "kw_requests": 0, "kw_errors": 0}


def _query_sets():
    """Use the multi-language sets from config.py; fall back to English-only."""
    sets = getattr(config, "X_SEARCH_QUERY_SETS", None)
    if not sets:
        sets = [{"lang": "en", "queries": X_SEARCH_QUERIES}]
    return [s for s in sets if s.get("lang") in X_LANGUAGES and s.get("queries")]


def _watched_queries(accounts, per_query=10):
    """Group watched accounts into a few searches: (from:a OR from:b ...)."""
    accounts = [a.lstrip("@") for a in accounts if a]
    return ["(" + " OR ".join(f"from:{a}" for a in accounts[i:i + per_query]) + ")"
            for i in range(0, len(accounts), per_query)]


def scan_x(since_timestamp=None, watched=None, keywords=True, accounts_since=None, official=None,
           max_pages=None, regulars=None):
    """
    Returns a list of normalized post dicts from X, or an
    empty list if X_ENABLED is False or no API key is configured.
      keywords=False   -> fast lane: skip the keyword searches
      watched/official -> accounts read directly (since accounts_since)
      regulars         -> accounts that gave alerts before, full sweeps only (since since_timestamp)
    """
    if not X_ENABLED:
        print("[x_scanner] X_ENABLED is False in config.py — skipping X scan.")
        return []

    api_key = os.environ.get("TWITTERAPI_IO_KEY")
    if not api_key:
        print("[x_scanner] X_ENABLED is True but TWITTERAPI_IO_KEY env var is missing — skipping X scan.")
        print("[x_scanner] Set TWITTERAPI_IO_KEY as a GitHub Actions secret to activate X scanning.")
        return []

    X_STATUS.update(requests=0, errors=0, last_error="", credit_problem=False, backup_used=0, backup_ok=0,
                    backup_problem="", kw_requests=0, kw_errors=0)
    blip_key = os.getenv("BLIPBIRD_KEY", "").strip()
    pages_cap = int(max_pages or X_MAX_PAGES)
    headers = {"X-API-Key": api_key}
    all_posts = []
    if not since_timestamp:
        since_dt = datetime.now(timezone.utc) - timedelta(days=X_LOOKBACK_DAYS)
        since_timestamp = int(since_dt.timestamp())
    since_timestamp = int(since_timestamp)
    print(f"[x_scanner] reading tweets since {datetime.fromtimestamp(since_timestamp, timezone.utc):%Y-%m-%d %H:%M} UTC, up to {pages_cap} page(s) per query")

    sets = _query_sets() if keywords else []
    acc_since = int(accounts_since or since_timestamp)
    if watched:
        # auto-discovered accounts: every post they make is read, then goes
        # through exactly the same filters + AI check as everything else
        sets = sets + [{"lang": None, "queries": _watched_queries(watched), "watched": True,
                        "since": acc_since, "label": "watched accounts"}]
    official = [a for a in (official or []) if a.lower() not in {w.lower() for w in (watched or [])}]
    if official:
        sets = sets + [{"lang": None, "queries": _watched_queries(official), "since": acc_since,
                        "label": "official accounts"}]
    skip = {a.lower() for a in (watched or []) + official}
    regulars = [a for a in (regulars or []) if a.lower() not in skip]
    if regulars:
        sets = sets + [{"lang": None, "queries": _watched_queries(regulars), "label": "regular accounts"}]

    first = True
    for qset in sets:
        lang = qset["lang"]
        lang_count = 0

        for query in qset["queries"]:
            if not first:
                time.sleep(2)  # avoid 429 rate-limiting — space queries out
            first = False

            cursor = ""
            on_backup = False   # once a query moves to the backup, its next pages stay there
            if lang:            # keyword search (account searches have no language)
                X_STATUS["kw_requests"] += 1
            for page in range(pages_cap):
                if page > 0:
                    time.sleep(1)
                params = {
                    "query": (f"{query} lang:{lang}" if lang else query)
                             + f" -filter:retweets since_time:{qset.get('since', since_timestamp)}",
                    "queryType": "Latest",
                    "cursor": cursor,
                }
                X_STATUS["requests"] += 1
                try:
                    # the provider sometimes answers "busy, retry in a few
                    # seconds" (429/5xx, not charged) — try up to 3 times
                    tries = 0 if on_backup else (2 if blip_key else 3)
                    resp = None
                    for attempt in range(tries):
                        try:
                            resp = requests.get(TWITTERAPI_IO_URL, headers=headers, params=params, timeout=20)
                        except (requests.Timeout, requests.ConnectionError):
                            if attempt == 2:
                                raise
                            time.sleep(4 * (attempt + 1))
                            continue
                        if resp.status_code in (409, 429) or resp.status_code >= 500:
                            if attempt < tries - 1:
                                print(f"[x_scanner] X search busy (HTTP {resp.status_code}) — retrying")
                                time.sleep(4 * (attempt + 1))
                                continue
                        break
                    busy = resp is None or resp.status_code in (409, 429) or resp.status_code >= 500
                    if blip_key and busy and (on_backup or page == 0) and not X_STATUS["backup_problem"]:
                        # main provider busy → same search on the backup
                        if not on_backup:
                            print(f"[x_scanner] busy — using backup (Blipbird) for '{query[:40]}'")
                        on_backup = True
                        X_STATUS["backup_used"] += 1
                        try:
                            resp = requests.get(BLIPBIRD_URL, headers={"X-API-Key": blip_key},
                                                params=params, timeout=25)
                        except (requests.Timeout, requests.ConnectionError):
                            time.sleep(3)
                            resp = requests.get(BLIPBIRD_URL, headers={"X-API-Key": blip_key},
                                                params=params, timeout=25)
                        if resp.status_code < 400:
                            X_STATUS["backup_ok"] += 1
                        else:
                            print(f"[x_scanner] backup failed too: HTTP {resp.status_code} {resp.text[:120]}")
                            if resp.status_code in (401, 402, 403):
                                # out of credit / bad key: don't ask it again this run,
                                # and let main.py tell the owner once a day
                                X_STATUS["backup_problem"] = f"HTTP {resp.status_code}: {resp.text[:120]}"
                                print("[x_scanner] Blipbird key/credit problem — check blipbird.com")
                    elif resp is None:
                        raise requests.ConnectionError("no reply")
                    if resp.status_code in (401, 402, 403) and not on_backup:
                        X_STATUS["credit_problem"] = True
                    if resp.status_code >= 400:
                        X_STATUS["errors"] += 1
                        X_STATUS["last_error"] = f"HTTP {resp.status_code}: {resp.text[:160]}"
                        X_STATUS["kw_errors"] += 1 if (lang and page == 0) else 0
                        print(f"[x_scanner] Failed to search '{query[:50]}': {X_STATUS['last_error']}")
                        break
                    data = resp.json()
                except requests.RequestException as e:
                    X_STATUS["errors"] += 1
                    X_STATUS["last_error"] = str(e)[:160]
                    X_STATUS["kw_errors"] += 1 if (lang and page == 0) else 0
                    print(f"[x_scanner] Failed to search '{query[:50]}': {e}")
                    break
                except ValueError as e:
                    X_STATUS["errors"] += 1
                    X_STATUS["last_error"] = f"bad reply: {e}"
                    X_STATUS["kw_errors"] += 1 if (lang and page == 0) else 0
                    print(f"[x_scanner] Bad JSON for '{query[:50]}': {e}")
                    break

                for tweet in data.get("tweets", []) or []:
                    tweet_id = tweet.get("id", "")
                    if not tweet_id:
                        continue
                    author = tweet.get("author", {}) or {}
                    text = tweet.get("text", "") or ""
                    url = tweet.get("url") or f"https://x.com/i/web/status/{tweet_id}"
                    # real destinations of the t.co links, for the link safety check
                    ents = tweet.get("entities") or {}
                    links = [u.get("expanded_url") for u in (ents.get("urls") or [])
                             if isinstance(u, dict) and u.get("expanded_url")]
                    all_posts.append({
                        "id": f"x_{tweet_id}",
                        "source": "x",
                        "lang": lang,
                        "title": text[:100],
                        "body": text,
                        "url": url,
                        "permalink": url,
                        "subreddit": None,
                        "author": author.get("userName", ""),
                        "created_at": tweet.get("createdAt", ""),
                        "links": links,
                        "watched": bool(qset.get("watched")),
                    })
                    lang_count += 1

                cursor = data.get("next_cursor") or ""
                if not data.get("has_next_page") or not cursor:
                    break
                if page == pages_cap - 1:
                    print(f"[x_scanner] page limit hit for '{query[:50]}…' — raise X_MAX_PAGES in config.py if this shows often")

        print(f"[x_scanner] {lang or qset.get('label', 'accounts')}: {lang_count} tweets from {len(qset['queries'])} queries")
    if X_STATUS["backup_used"]:
        print(f"[x_scanner] backup (Blipbird): {X_STATUS['backup_ok']}/{X_STATUS['backup_used']} searches answered")

    # Same tweet can match several queries — keep the first copy only
    unique = {}
    for p in all_posts:
        unique.setdefault(p["id"], p)
    return list(unique.values())
