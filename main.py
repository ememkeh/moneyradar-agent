"""
MoneyRadar Agent – Main orchestrator
Run this on a schedule (every 2 hours via GitHub Actions – see .github/workflows/scan.yml).

What it does each run:
1. Scans X (if enabled + token present) and public Telegram channels (if enabled)
2. Filters posts: cash offers need an opportunity keyword + category + amount ≥ ₦500 / $1 / ₩1500;
   task airdrops and convertible points campaigns pass without a stated amount
   (rejects betting/gambling/gift-card/scam content regardless)
3. Skips posts already alerted on (dedupe via seen_posts.json). Posts the AI couldn't
   check (credits empty, outage) wait in feedback.json and are checked next run
4. Skips a second alert from the same X author on the same day (X only, and not for
   the exchanges' own accounts: like their Telegram channels, they often post
   several real campaigns a day)
5. Runs a Claude Haiku check that confirms the post is real and live, picks the tier
   (💰 cash / 🪂 airdrop / 🎯 points) and writes a one-line English summary
6. Sends a Telegram alert for each new qualifying post
"""

import json
import os
import re
from difflib import SequenceMatcher
from datetime import date, timedelta

from config import SEEN_POSTS_FILE, MAX_SEEN_POSTS_STORED, TELEGRAM_ENABLED, TIER_LABELS
import config

# How far back to remember alerted campaigns. A repost of the same campaign
# (same reward + tasks) inside this window is skipped; a NEW campaign from the
# same project always alerts. (Set PROJECT_DEDUPE_DAYS in config.py)
PROJECT_DEDUPE_DAYS = getattr(config, "PROJECT_DEDUPE_DAYS", 30)
MAX_COMPARED = 15   # earlier alerts shown to the AI when it looks for a repeat
OFFICIAL = {a.lower() for a in getattr(config, "X_OFFICIAL_ACCOUNTS", [])}   # the exchanges' own X accounts
from x_scanner import scan_x
import x_scanner
from telegram_scanner import scan_telegram_channels
from filters import evaluate_post
from ai_verify import classify_many, is_same_campaign
import feedback
import link_check
import eligibility
import remit_promos
import grok_feed
import filters
import telegram_alert
from telegram_alert import send_alert, send_summary, send_text
import ai_verify


class SeenPosts:
    """
    A set that remembers insertion order, so the oldest IDs are the ones
    dropped when the file hits MAX_SEEN_POSTS_STORED. (A plain set has no
    order — trimming it dropped random IDs, including fresh ones, which
    could cause repeat alerts.)
    """
    def __init__(self, ids=None):
        self._ids = dict.fromkeys(ids or [])

    def add(self, item):
        self._ids.pop(item, None)   # re-adding moves it to the newest end
        self._ids[item] = None

    def __contains__(self, item):
        return item in self._ids

    def __len__(self):
        return len(self._ids)

    def as_list(self):
        return list(self._ids)

    def keys_starting(self, prefix):
        return [k for k in self._ids if k.startswith(prefix)]


# Alerted campaigns are stored inside seen_posts.json as text entries:
#   "alert|<project>|<YYYY-MM-DD>|<english summary>"
def _same_project(a, b):
    """The AI names one project in slightly different ways: "variational" and
    "variationals", "binance" and "binancecard". Treat those as related."""
    return a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))


def _words(text):
    return set(re.findall(r"[^\W_]{2,}", (text or "").lower()))


def _recent_campaigns(seen_ids, project, days, summary=""):
    """Earlier alerts for this project (and its close variants) as "[date] summary".
    Busy projects have dozens, so the ones most like the new post are picked —
    not just the newest, which is how older repeats used to slip through."""
    cutoff = (date.today() - timedelta(days=days - 1)).isoformat()
    new, rows = _words(summary), []
    for key in seen_ids.keys_starting("alert|"):
        parts = key.split("|", 3)
        if len(parts) == 4 and parts[2] >= cutoff and _same_project(project, parts[1]):
            old = _words(parts[3])
            rows.append((len(new & old) / (len(new | old) or 1), parts[2], parts[3]))
    rows.sort(reverse=True)
    return [f"[{d}] {s}" for _, d, s in sorted(rows[:MAX_COMPARED], key=lambda r: r[1])]


# ── FREE COPY-PASTE CHECK (runs before Claude, costs nothing) ──
# KOLs often post near-identical template text. If a new post is almost the
# same text as one already alerted (or confirmed as a repeat), skip it without
# calling Claude. Safety rules so real opportunities aren't missed:
#   - only compares against posts already ALERTED in the last PROJECT_DEDUPE_DAYS
#   - needs >= 85% identical text (links and ref codes ignored)
#   - every number must match — a different reward amount, date or season
#     number always goes to Claude
COPY_SIMILARITY = 0.85
_URL_RE = re.compile(r"https?://\S+|t\.co/\S+|\b\w+\.(?:com|xyz|io|me|app|ai|org|net)/\S*", re.I)
_CODE_RE = re.compile(r"\b(?=\w*\d)(?=\w*[a-z])\w{6,}\b", re.I)   # ref codes like ff96d9c8c6e0
_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")


def _normalize(text):
    text = (text or "").lower()
    text = _URL_RE.sub(" ", text)
    text = _CODE_RE.sub(" ", text)
    text = re.sub(r"[^\w\s]", " ", text)      # drop emoji/punctuation, keep CJK
    return re.sub(r"\s+", " ", text).strip()[:400]


def _numbers(norm):
    return set(_NUM_RE.findall(norm))


def _recent_texts(seen_ids, days):
    cutoff = (date.today() - timedelta(days=days - 1)).isoformat()
    texts = []
    for key in seen_ids.keys_starting("txt|"):
        parts = key.split("|", 2)
        if len(parts) == 3 and parts[1] >= cutoff:
            texts.append(parts[2])
    return texts[-300:]


def _is_copy_paste(norm, recent_texts):
    if len(norm) < 40:
        return False  # too short to judge safely
    nums = _numbers(norm)
    for old in recent_texts:
        if _numbers(old) != nums:
            continue
        sm = SequenceMatcher(None, norm, old)
        if sm.quick_ratio() >= COPY_SIMILARITY and sm.ratio() >= COPY_SIMILARITY:
            return True
    return False


def _record_text(seen_ids, norm):
    if len(norm) >= 40:
        seen_ids.add(f"txt|{date.today().isoformat()}|{norm}")


def _record_campaign(seen_ids, project, summary):
    clean = (summary or "").replace("|", "/").replace("\n", " ").strip()[:200]
    seen_ids.add(f"alert|{project}|{date.today().isoformat()}|{clean}")


def _local_now():
    from datetime import datetime, timezone, timedelta as _td
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(getattr(config, "QUIET_TIMEZONE", "Africa/Lagos")))
    except Exception:
        return datetime.now(timezone.utc) + _td(hours=1)   # Lagos = UTC+1


def _in_quiet_hours():
    if not getattr(config, "QUIET_HOURS_ENABLED", False):
        return False
    hour = _local_now().hour
    start, end = getattr(config, "QUIET_START", 23), getattr(config, "QUIET_END", 6)
    return (hour >= start or hour < end) if start > end else (start <= hour < end)


def _quality(post, result, verdict):
    """Score how useful a post is, to pick the best of several versions."""
    score = 0
    author = (post.get("author") or "").lower().replace("_", "")
    project = verdict.get("project") or ""
    if project and author and (project in author or author in project):
        score += 100                      # the project's own account
    level = (post.get("link_report") or {}).get("level")
    score += {"ok": 20, "unknown": 8, "caution": 0, "danger": -60, "skip": -5}.get(level, -5)
    if result.get("matched_amount"):
        score += 10                       # states the reward
    if verdict.get("summary_en"):
        score += 5
    if post.get("watched"):
        score += 5                        # an account you've liked before
    score += min(len(post.get("body") or ""), 1000) // 100   # more detail, up to +10
    return score


def load_seen_posts():
    if os.path.exists(SEEN_POSTS_FILE):
        try:
            with open(SEEN_POSTS_FILE, "r") as f:
                return SeenPosts(json.load(f))
        except (ValueError, OSError) as e:
            print(f"Could not read {SEEN_POSTS_FILE} ({e}) — starting fresh.")
    return SeenPosts()


def save_seen_posts(seen_ids):
    # Keep the file from growing forever – drop oldest when over the cap.
    ids_list = seen_ids.as_list()
    if len(ids_list) > MAX_SEEN_POSTS_STORED:
        # past alerts stay for the whole repeat-check window, whatever the volume
        cutoff = (date.today() - timedelta(days=PROJECT_DEDUPE_DAYS)).isoformat()
        cut = len(ids_list) - MAX_SEEN_POSTS_STORED
        keep = [k for k in ids_list[:cut] if k.startswith("alert|") and k.split("|", 3)[2] >= cutoff]
        ids_list = keep + ids_list[cut:]
    with open(SEEN_POSTS_FILE, "w") as f:
        json.dump(ids_list, f)


def run_scan():
    print("=== MoneyRadar Agent – starting scan ===")

    seen_ids = load_seen_posts()
    print(f"Loaded {len(seen_ids)} previously-seen post IDs.")

    # ── your 👍 / 👎 / 🔇 taps and typed commands since last run ──
    fb = feedback.load()
    taps = feedback.collect_taps(fb)
    if taps:
        print(f"[controls] handled {taps} tap(s)/command(s)")

    # how much the AI may still spend (config.py: AI_MONTHLY_LIMIT_USD / AI_DAILY_LIMIT_USD)
    ai_verify.BUDGET["month_left"], ai_verify.BUDGET["day_left"] = feedback.ai_budget_left(
        fb, config.AI_MONTHLY_LIMIT_USD, config.AI_DAILY_LIMIT_USD)

    import time as _time
    if fb["paused"]:
        # Paused with /pause: no X or AI spend. Keep "last run" at now so
        # /resume starts fresh instead of flooding you with the backlog.
        for k in seen_ids.keys_starting("lastrun|") + seen_ids.keys_starting("lastfull|"):
            seen_ids._ids.pop(k, None)
        seen_ids.add(f"lastrun|{int(_time.time())}")
        seen_ids.add(f"lastfull|{int(_time.time())}")
        save_seen_posts(seen_ids)
        feedback.save(fb)
        print("⏸️  Paused via /pause — skipping this scan. Send /resume to start again.")
        return

    # 🌙 Quiet hours: skip the scan entirely (no X/AI spend). "last run" is NOT
    # moved forward, so the first run after QUIET_END catches up on the night.
    if _in_quiet_hours():
        save_seen_posts(seen_ids)
        feedback.save(fb)
        print("🌙 Quiet hours — no scan. Overnight posts will be caught up after "
              f"{getattr(config, 'QUIET_END', 6)}:00.")
        return

    # alerts Telegram wouldn't take last time go first
    if fb["unsent"]:
        waiting = len(fb["unsent"])
        fb["unsent"] = telegram_alert.resend(fb["unsent"])
        print(f"📨 {waiting - len(fb['unsent'])}/{waiting} unsent alert(s) from last run delivered")

    # 🔁 near-misses you rescued from the digest → send them as full alerts
    for key in list(fb["rescue_queue"]):
        nm = fb["near_misses"].get(key)
        fb["rescue_queue"].remove(key)
        if not nm:
            continue
        post = dict(nm["post"])
        post["tier"] = nm.get("tier", "cash")
        post["summary_en"] = nm.get("summary", "")
        post["link_report"] = link_check.check_post(post, fb["domain_cache"])
        if getattr(config, "ELIGIBILITY_CHECK", True):
            try:
                post["eligibility"] = eligibility.check(post, fb["elig_cache"])
            except Exception:
                pass
        if nm.get("project"):
            _record_campaign(seen_ids, nm["project"], nm.get("summary", ""))
        _record_text(seen_ids, _normalize(post.get("body", "")))
        feedback.remember_alert(fb, key, post, nm.get("project", ""), nm.get("summary", ""))
        print(f"🔁 RESCUED → alert: {nm.get('summary', '')[:60]}")
        send_alert(post, nm.get("amount") or None, feedback.buttons(key, nm.get("project", "")))

    reddit_posts = []  # Reddit disabled — no API access

    # Read X only since the last successful run (minus overlap), so nothing is
    # missed between runs and nothing old is re-paid for. Capped at 24h back.
    #   lastrun  = any run (fast lane accounts read since then)
    #   lastfull = last full keyword sweep
    #   lastkw   = last sweep where the keyword searches really worked
    now_ts = int(_time.time())
    def _last(prefix):
        vals = [int(k.split("|")[1]) for k in seen_ids.keys_starting(prefix) if k.split("|")[1].isdigit()]
        return max(vals) if vals else None
    last_any, last_full = _last("lastrun|"), _last("lastfull|")
    last_kw = _last("lastkw|") or last_full
    full_every = getattr(config, "FULL_SWEEP_EVERY_MINUTES", 120) * 60
    # 10-min slack so GitHub's cron delays don't push a sweep back a whole slot
    full_sweep = last_full is None or now_ts - last_full >= full_every - 600
    if os.getenv("FORCE_FULL", "").lower() == "true":
        print("🔁 manual run asked for a full sweep")
        full_sweep = True
    forced = bool(fb.get("force_catchup"))
    if forced:
        # /catchup: full sweep of the last 6h, whatever the bookmarks say
        print("🔁 /catchup requested — full sweep of the last 6 hours")
        last_full = last_any = last_kw = now_ts - 6 * 3600 + 1200
        full_sweep = True
        fb["force_catchup"] = False
    # keywords are read from the last sweep that worked, so a spell of failed
    # searches is caught up (max 8h back) instead of leaving a hole
    since_full = max(min(last_full, last_kw) - 1200, now_ts - 8 * 3600) if last_full else (
        max(last_any - 1200, now_ts - 8 * 3600) if last_any else None)
    since_any = max(last_any - 600, now_ts - 8 * 3600) if last_any else since_full
    print("🔎 FULL SWEEP (keywords + accounts + Telegram)" if full_sweep else "⚡ FAST LANE (watched + official accounts only)")

    # Morning catch-up: a long gap (e.g. after quiet hours) gets more result
    # pages per search, so a busy night isn't cut off at the usual page limit.
    gap_hours = (now_ts - since_full) / 3600 if since_full else 0
    pages = None
    if full_sweep and gap_hours >= 4:
        pages = min(10, getattr(config, "X_MAX_PAGES", 3) * int(gap_hours // 2 + 1))
        if forced:
            pages = getattr(config, "X_MAX_PAGES", 3)   # /catchup: normal page limit, keeps cost low
        msg = (("☀️ morning catch-up" if _local_now().hour < 10 else "🔄 catch-up")
               + f" — scanning the last ~{gap_hours:.0f}h of posts")
        print(msg)
        # once per gap: during an outage every run is a catch-up run, and this
        # used to message you every 30 minutes. A gap left only by unanswered
        # keyword searches isn't announced, the daily warning covers that.
        kw_gap_only = bool(last_full) and now_ts - last_full < 3.5 * 3600
        if forced or (not kw_gap_only and now_ts - fb["health"].get("catchup_msg", 0) >= 6 * 3600):
            fb["health"]["catchup_msg"] = now_ts
            send_text(msg)

    for msg in feedback.update_watchlist(fb):
        print(f"[sources] {msg}")
        send_text(msg)
    x_posts = scan_x(since_full, fb["watched"], keywords=full_sweep, accounts_since=since_any,
                     official=getattr(config, "X_OFFICIAL_ACCOUNTS", []), max_pages=pages,
                     regulars=feedback.regulars(fb) if full_sweep else None)
    if not full_sweep:
        for p in x_posts:
            p["fast"] = True

    # X down? (every search failed — usually the X data credits ran out)
    xs = x_scanner.X_STATUS
    x_down = xs["requests"] > 0 and xs["errors"] >= xs["requests"]
    if x_down:
        print(f"⚠️  X search is failing on every query: {xs['last_error']}")
        fb["x_fail_streak"] = fb.get("x_fail_streak", 0) + 1
    else:
        fb["x_fail_streak"] = 0
    print(f"Fetched {len(x_posts)} posts from X.")

    telegram_posts = []
    if TELEGRAM_ENABLED and full_sweep:
        try:
            telegram_posts = scan_telegram_channels()
        except Exception as e:
            # A Telegram failure should never stop X alerts from going out
            print(f"[telegram] scanner failed, skipping this run: {e}")
    print(f"Fetched {len(telegram_posts)} posts from Telegram channels.")

    # offers Grok found on X (read free from its finds file, full sweeps only)
    grok_posts = grok_feed.scan() if full_sweep and getattr(config, "GROK_FEED_ENABLED", True) else []

    all_posts = reddit_posts + x_posts + telegram_posts + grok_posts
    new_alerts = 0

    # ── UK/US remittance transfer promos, read from the apps' own pages ──
    # (every few hours; doesn't need X, so it works even while X is down)
    if getattr(config, "REMIT_PROMOS_ENABLED", True) and remit_promos.due(fb):
        first = not fb.get("remit", {}).get("seeded")
        try:
            promos = remit_promos.check(fb)
        except Exception as e:      # never let this stop the rest of the scan
            print(f"[remit] promo page check failed: {e}")
            promos = []
        if first and fb.get("remit", {}).get("seeded"):
            n = fb["remit"].get("seed_count", 0)
            send_text("TRANSFER PROMO WATCH IS ON\n\n"
                      f"{n} UK/US transfer promo(s) are live on the apps' own pages right now. "
                      "Send /promos to see the list. From now on, each NEW one gets its own "
                      "alert, labelled TRANSFER PROMO (UK/US).")
        for o in promos:
            project = re.sub(r"[^a-z0-9]", "", o["app"].lower())
            if project in fb["muted"]:
                continue
            _record_campaign(seen_ids, project, f"[{o.get('region')}] {o.get('offer')} code {o.get('code') or '-'}")
            print(f"✅ TRANSFER PROMO: {o['app']} — {o.get('offer')} ({o.get('code') or 'no code'})")
            send_text(remit_promos.alert_text(o))
            new_alerts += 1
    today_str = date.today().isoformat()

    ai_verify.set_feedback_examples(feedback.liked_examples(fb), feedback.disliked_examples(fb))

    # ── PHASE 1: free checks (no AI) ──
    candidates = []
    # posts from earlier runs that the AI couldn't check yet go first
    held = feedback.take_held(fb, getattr(config, "HELD_MAX_POSTS", 200),
                              getattr(config, "HELD_MAX_HOURS", 48))
    held_info = {h["post"]["id"]: h for h in held}
    if held:
        print(f"⏯️  {len(held)} post(s) waiting for the AI check from earlier runs")
    for post in [h["post"] for h in held] + all_posts:
        waiting = held_info.get(post["id"])
        if waiting is not None and waiting["post"] is post:
            seen_ids.add(post["id"])
            result = {"passes": True, "tier_hint": waiting["tier_hint"], "matched_amount": waiting["amount"]}
        else:
            if post["id"] in seen_ids:
                continue  # already handled
            seen_ids.add(post["id"])  # mark as seen regardless of pass/fail — don't re-evaluate it next run
            result = evaluate_post(post["title"], post["body"])
            if post.get("grok") and not filters.has_excluded_keyword(post["body"]):   # picked by our own rules: straight to the AI check
                result = {**result, "passes": True, "tier_hint": result.get("tier_hint") or "cash",
                          "matched_amount": result.get("matched_amount")}
            if not result["passes"]:
                continue  # silently skip — no need to log every non-match

        # Same-day author dedupe — X only. Checked here, but only recorded
        # after the AI approves, so a rejected post doesn't block that
        # author's genuine offer later the same day.
        author = post.get("author")
        author_key = None
        # (watched accounts and the exchanges' own accounts are exempt: a 2nd,
        #  different offer from them the same day still comes through — repeats
        #  are caught by the campaign check)
        if author and post.get("source") != "telegram" and not post.get("watched"):
            if feedback.is_bad_author(fb, author):
                print(f"👎 SKIPPED (author you downvoted 2+ times, no AI used): @{author}")
                continue
            if author.lower() not in OFFICIAL:
                author_key = f"authorday_{author}_{today_str}"
            if author_key and author_key in seen_ids:
                print(f"⏭️  SKIPPED (already alerted this author today): {post['title'][:60]}")
                continue

        muted = feedback.muted_project_in_text(fb, post["body"])
        if muted:
            print(f"🔇 SKIPPED (muted project '{muted}', no AI used): {post['title'][:60]}")
            continue

        # Free copy-paste check — near-identical to something already alerted?
        norm = _normalize(post["body"])
        if _is_copy_paste(norm, _recent_texts(seen_ids, PROJECT_DEDUPE_DAYS)):
            print(f"📋 SKIPPED (copy-paste of an alerted post, no AI used): {post['title'][:60]}")
            continue

        candidates.append((post, result, author_key, norm))

    # ── PHASE 2: AI check, 10 posts per call ──
    if candidates:
        print(f"🤖 AI checking {len(candidates)} post(s) in batches of {ai_verify.BATCH_SIZE}")
    verdicts = classify_many([(p["title"], p["body"], r["tier_hint"]) for p, r, _, _ in candidates])

    def _hold(post, result, tried=False):
        """Keep the post for the next run. Gives up on one the AI can't read 3 times."""
        info = held_info.get(post["id"], {})
        tries = info.get("tries", 0) + (1 if tried else 0)
        if tries >= 3:
            feedback.add_near_miss(fb, post["id"][-40:], post,
                                   {"reason": "the AI couldn't read this post", "tier_guess": result.get("tier_hint")},
                                   result["matched_amount"])
            return
        feedback.hold(fb, post, result, info.get("since"), tries)

    # ── PHASE 3a: keep AI-approved posts, run the link check, score them ──
    approved = []
    for (post, result, author_key, norm), verdict in zip(candidates, verdicts):
        if not verdict["verified"]:
            if ai_verify.AI_DOWN["reason"]:
                # Not a real rejection — hold it so it's checked again once AI is back
                _hold(post, result)
                continue
            if verdict.get("retry"):
                print(f"⏳ HELD (AI hiccup, will check again next run): {post['title'][:60]}")
                _hold(post, result, tried=True)
                continue
            if verdict.get("close"):
                feedback.add_near_miss(fb, post["id"][-40:], post, verdict, result["matched_amount"])
                print(f"🤏 NEAR MISS (saved for digest): {post['title'][:60]} — {verdict['reason']}")
            else:
                print(f"🤖 AI REJECTED: {post['title'][:60]} — {verdict['reason']}")
            continue
        post["link_report"] = link_check.check_post(post, fb["domain_cache"])
        approved.append((post, result, author_key, norm, verdict))

    # Best version first: when several creators post the same campaign in one
    # scan, the clearest one is alerted and the rest are skipped as repeats.
    approved.sort(key=lambda x: _quality(x[0], x[1], x[4]), reverse=True)

    # ── PHASE 3b: dedupe + alert ──
    for post, result, author_key, norm, verdict in approved:
        # re-check things that may have changed earlier in this same run
        if author_key and author_key in seen_ids:
            print(f"⏭️  SKIPPED (already alerted this author today): {post['title'][:60]}")
            continue
        if _is_copy_paste(norm, _recent_texts(seen_ids, PROJECT_DEDUPE_DAYS)):
            print(f"📋 SKIPPED (copy-paste of a post alerted this run): {post['title'][:60]}")
            continue

        project = verdict.get("project") or ""
        if project and project in fb["muted"]:
            print(f"🔇 SKIPPED (muted project '{project}'): {post['title'][:60]}")
            continue

        # Same-campaign dedupe: 10 KOLs shilling one campaign = 1 alert,
        # but a NEW campaign from the same project still alerts.
        if project:
            previous = _recent_campaigns(seen_ids, project, PROJECT_DEDUPE_DAYS, verdict["summary_en"])
            same = bool(previous) and is_same_campaign(project, verdict["summary_en"], post["body"], previous)
            if ai_verify.AI_DOWN["reason"]:
                _hold(post, result)   # the AI stopped halfway — check it again next run
                continue
            if same:
                print(f"🔁 SKIPPED (same '{project}' campaign already alerted): {post['title'][:60]}")
                _record_text(seen_ids, norm)   # confirmed repeat — catch its copies for free next time
                continue
            _record_campaign(seen_ids, project, verdict["summary_en"])
        _record_text(seen_ids, norm)

        if author_key:
            seen_ids.add(author_key)

        # Extra fields for telegram_alert.py (ignored by older versions of it)
        post["tier"] = verdict["tier"]
        post["tier_label"] = TIER_LABELS.get(verdict["tier"], "")
        post["summary_en"] = verdict["summary_en"]

        # 🛡️ link safety check (done in phase 3a)
        report = post["link_report"]
        if report["level"] == "danger":
            print(f"🚨 risky link: {report['lines']}")
            if getattr(config, "BLOCK_DANGER", False):
                print(f"🚫 BLOCKED (risky link, BLOCK_DANGER on): {post['title'][:60]}")
                continue

        # UK/US transfer promos: the one exception to the Nigeria rule — no
        # Nigeria check, never hidden, labelled clearly instead
        if verdict.get("remit") and getattr(config, "REMIT_PROMOS_ENABLED", True):
            post["remit"] = True
            post["eligibility"] = {"status": "remit", "line":
                "WHO CAN USE IT: UK/US senders (transfer promo) — Nigeria eligibility not checked"}
            print(f"💸 transfer promo (UK/US) — Nigeria check skipped")
        # Nigeria eligibility (free checks first; one tiny AI call only if terms were found)
        elif getattr(config, "ELIGIBILITY_CHECK", True):
            try:
                elig = eligibility.check(post, fb["elig_cache"])
            except Exception as e:      # never let this stop an alert
                print(f"[eligibility] failed: {e}")
                elig = {"status": "unclear", "line": "NIGERIA ELIGIBILITY: UNCLEAR — check failed"}
            post["eligibility"] = elig
            print(f"🇳🇬 {elig['line']}")
            if elig["status"] == "no" and getattr(config, "HIDE_NOT_ELIGIBLE", False):
                print(f"🚫 HIDDEN (not available in Nigeria): {post['title'][:60]}")
                # shown in the evening digest instead, so you can still rescue it
                why = elig["line"].split("—", 1)[-1].strip()
                feedback.add_near_miss(fb, post["id"][-40:], post, {
                    "summary_en": verdict["summary_en"], "project": project, "tier_guess": verdict["tier"],
                    "reason": f"Not open to Nigeria: {why}", "hidden": True}, result["matched_amount"])
                if author_key:
                    seen_ids._ids.pop(author_key, None)   # no alert went out for this author
                continue

        fb_key = post["id"][-40:]
        feedback.remember_alert(fb, fb_key, post, project, verdict["summary_en"])

        print(f"✅ MATCH [{verdict['tier']}]: {post['title'][:80]} ({result['matched_amount']})")
        success = send_alert(post, result["matched_amount"], feedback.buttons(fb_key, project))
        if success:
            new_alerts += 1

    # ── spend this run ──
    ai_cost = ai_verify.usage_cost()
    month_cost = feedback.add_spend(fb, ai_cost)
    feedback.add_ai_budget(fb, ai_cost)
    x_cost = len(x_posts) * 0.00015   # about $0.15 per 1,000 tweets
    spend_line = (f"Cost this scan: AI {ai_verify.USAGE['calls']} call(s) ~${ai_cost:.3f} "
                  f"(this month ~${month_cost:.2f}) · X {len(x_posts)} tweets ~${x_cost:.3f}")
    print(spend_line)
    feedback.record_run(fb, new_alerts, len(all_posts), ai_cost, len(x_posts))

    # ── health, shown in /stats and used for the warnings below ──
    ai_down, health = ai_verify.AI_DOWN["reason"], fb["health"]
    ai_was_down = str(health.get("ai", "")).startswith("DOWN")
    if ai_down:
        health["ai"] = "DOWN"
    elif ai_verify.USAGE["calls"]:
        health["ai"] = "working"
        if ai_was_down:
            n = len(held)
            send_text("The AI check is working again."
                      + (f" I went through the {n} post(s) that were waiting." if n else ""))
    acc_errors = xs["errors"] - xs["kw_errors"]
    if xs["requests"] > xs["kw_requests"]:
        health["accounts"] = "failing" if acc_errors else "working"
    kw_ok = True
    if full_sweep and xs["kw_requests"]:
        answered = xs["kw_requests"] - xs["kw_errors"]
        kw_ok = xs["kw_errors"] < xs["kw_requests"] * 0.5
        health["keywords"] = f"{answered} of {xs['kw_requests']} answered in the last full scan"
        health["kw_fail_streak"] = 0 if kw_ok else health.get("kw_fail_streak", 0) + 1
    if fb["held"]:
        print(f"⏸️  {len(fb['held'])} post(s) waiting for the AI check")
    fb["unsent"] = (fb["unsent"] + telegram_alert.UNSENT)[-30:]
    feedback.save(fb)

    # Posts the AI couldn't check are saved in fb["held"], so the bookmarks can
    # move on even while it's down (no paying to read the same tweets again).
    if x_down:
        # X was down: keep the old bookmarks, so once credits are topped up
        # the next run catches up on what was missed (up to 8h back).
        print("⏸️  X down — not moving the 'last scanned' bookmark forward")
    else:
        for k in seen_ids.keys_starting("lastrun|"):
            seen_ids._ids.pop(k, None)
        seen_ids.add(f"lastrun|{now_ts}")
        if full_sweep:
            for k in seen_ids.keys_starting("lastfull|"):
                seen_ids._ids.pop(k, None)
            seen_ids.add(f"lastfull|{now_ts}")
            for k in seen_ids.keys_starting("lastkw|"):
                seen_ids._ids.pop(k, None)
            seen_ids.add(f"lastkw|{now_ts if kw_ok else (last_kw or now_ts)}")
    save_seen_posts(seen_ids)
    if full_sweep:
        # one summary per full sweep — fast-lane runs only send the alerts themselves
        send_summary(new_alerts, len(all_posts), spend_line)

    # 🔁 daily near-miss digest (or on demand via /nearmiss)
    today_local = _local_now().date().isoformat()
    due = (getattr(config, "DIGEST_ENABLED", True)
           and _local_now().hour >= getattr(config, "DIGEST_HOUR", 20)
           and fb["digest_sent"] != today_local)
    if due or fb["digest_now"]:
        text, markup = feedback.build_digest(fb)
        if text:
            send_text(text, markup)
            print(f"🔁 near-miss digest sent ({len(markup['inline_keyboard'])} button row(s))")
        if due:
            fb["digest_sent"] = today_local
        fb["digest_now"] = False
        feedback.save(fb)

    # AI down (credits empty / bad key): one Telegram warning per day, no spam
    # Warn only when it matters: a credits/key problem right away, but a
    # "X search busy" hiccup only if it lasts 3 runs (~1.5h) in a row.
    if x_down and (xs["credit_problem"] or fb.get("x_fail_streak", 0) >= 3):
        warn_key = f"xdown_warned_{date.today().isoformat()}"
        if warn_key not in seen_ids:
            if xs["credit_problem"]:
                cause = ("Most likely your TwittrAPI credits ran out or the key stopped "
                         "working. Check your TwittrAPI balance at twittrapi.com.")
            else:
                cause = ("The X data provider has been busy/down for the last 3 scans "
                         "(their side, you're not charged). Nothing to do — it should recover.")
            send_text(
                "⚠️ MoneyRadar can't search X right now — every X search failed.\n\n"
                f"Reason: {xs['last_error'][:200]}\n\n"
                f"{cause} The bot catches up on the last few hours "
                "automatically once it works again. (Telegram channels are still scanned.)"
            )
            seen_ids.add(warn_key)
            save_seen_posts(seen_ids)

    # Keyword searches limited (the backup ran out, or most went unanswered):
    # account alerts still come, but new offers get missed. One warning a day.
    elif xs["backup_problem"] or fb["health"].get("kw_fail_streak", 0) >= 2:
        warn_key = f"kwdown_warned_{date.today().isoformat()}"
        if warn_key not in seen_ids:
            detail = (f"Blipbird, the backup, refused the searches ({xs['backup_problem']}). Its credit has "
                      "probably run out. You can check it at blipbird.com."
                      if xs["backup_problem"] else
                      "The X data provider was too busy to answer most of them. You're not charged for those.")
            send_text(
                "MoneyRadar is missing most X keyword searches, so new offers from accounts it "
                "doesn't follow may not reach you.\n\n"
                f"Last full scan: {fb['health'].get('keywords', 'most failed')}.\n{detail}\n\n"
                "Exchange accounts, Telegram channels and transfer promos are still checked."
            )
            seen_ids.add(warn_key)
            save_seen_posts(seen_ids)

    if ai_verify.AI_DOWN["reason"]:
        warn_key = f"aidown_warned_{date.today().isoformat()}"
        if "this month's" in ai_verify.AI_DOWN["reason"]:
            warn_key = f"ailimit_warned_{date.today().isoformat()[:7]}"   # once is enough
        if warn_key not in seen_ids:
            if ai_verify.LIMIT_HINT in ai_verify.AI_DOWN["reason"]:
                send_text(
                    f"MoneyRadar is resting: {ai_verify.AI_DOWN['reason']}, so your credits don't drain.\n\n"
                    f"{len(fb['held'])} post(s) are waiting (kept for {getattr(config, 'HELD_MAX_HOURS', 48)} hours). "
                    f"The limit is ${config.AI_MONTHLY_LIMIT_USD:.2f} a month and ${config.AI_DAILY_LIMIT_USD:.2f} a day."
                )
            else:
                send_text(
                "⚠️ MoneyRadar paused alerts — the Claude AI check isn't working.\n\n"
                f"Reason: {ai_verify.AI_DOWN['reason'][:200]}\n\n"
                "Most likely the Anthropic credits ran out. Top up at "
                "platform.claude.com → Billing. Alerts resume on the next run after that.\n\n"
                f"{len(fb['held'])} post(s) are waiting and will be checked then "
                f"(they're kept for {getattr(config, 'HELD_MAX_HOURS', 48)} hours)."
            )
            seen_ids.add(warn_key)
            save_seen_posts(seen_ids)

    print(f"=== Scan complete. {new_alerts} new alert(s) sent out of {len(all_posts)} posts scanned. ===")


if __name__ == "__main__":
    run_scan()
