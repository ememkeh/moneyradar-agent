"""
MoneyRadar Agent — remittance transfer promo watcher (UK / US senders)

Reads the money-transfer apps' own promo pages (Ria, WorldRemit, Xe, LemFi ...)
listed in config.REMIT_PROMO_PAGES, every REMIT_CHECK_EVERY_HOURS hours.

  1. FREE  — fetch each page, keep only the sentences about codes / money off
  2. FREE  — if that text hasn't changed since last time, nothing else happens
  3. PAID  — when it changed, ONE small AI call lists the live offers on it
             (~$0.002 a page, only on change)
  4. Any offer not seen before -> one "TRANSFER PROMO (UK/US)" alert.
     The same offer is never alerted twice (it's remembered while it stays on
     the page, plus 30 days after it disappears).

These are the one exception to the Nigeria rule: they're for UK/US senders and
alert even though Nigerians can't use them (the owner asked for this).

Run by hand to test, without sending or saving anything:
    python remit_promos.py --dry-run
"""
import hashlib
import json
import os
import re
import sys
import time
from datetime import date, datetime, timezone

import requests

import config
import ai_verify

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9",
}
MAX_BYTES = 2_500_000      # promo pages are big (lots of terms text)
TEXT_BUDGET = 16000        # characters of offer text sent to the AI per page
FORGET_AFTER_DAYS = 30     # an offer gone from its page this long can alert again

OFFER_WORDS = re.compile(
    r"promo|code|coupon|voucher|discount|bonus|credit|top-?up|cash ?back|reward|"
    r"refer|invite|welcome|first (?:transfer|transaction|payment|send)|new customer|"
    r"\boff\b|free|[£$€]\s?\d|\d\s?(?:gbp|usd|eur)\b|expir|valid until|\bends?\b|until \d|"
    r"offer (?:period|runs)",
    re.I,
)


def _text(html):
    # keep Next.js / JSON-in-HTML text too: many promo pages ship their copy
    # inside a <script> data blob instead of plain HTML
    blobs = re.findall(r'(?is)<script[^>]*(?:__NEXT_DATA__|application/(?:ld\+)?json)[^>]*>(.*?)</script>', html)
    html = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?s)<[^>]+>", " ", html)
    for b in blobs:
        for raw in re.findall(r'"((?:[^"\\]|\\.){25,})"', b):
            try:
                html += " " + json.loads('"' + raw + '"')
            except ValueError:
                html += " " + raw
    html = re.sub(r"&nbsp;|&#160;", " ", html)
    html = re.sub(r"&amp;", "&", html)
    html = re.sub(r"&pound;", "£", html)
    html = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"\s+", " ", html).strip()


READER = "https://r.jina.ai/"   # free public page reader, used only when a site blocks GitHub's servers


def fetch(url):
    """Returns (text, status_note). text is '' when the page couldn't be read.
    Some sites (Ria, deals sites) refuse requests from GitHub's servers. Then the
    page is read once more through a free public reader (REMIT_READER_FALLBACK)."""
    text, note = _fetch_direct(url)
    if text or not getattr(config, "REMIT_READER_FALLBACK", False):
        return text, note
    if not re.search(r"HTTP (403|404|429|503)|almost no text|error", note):
        return text, note
    try:
        r = requests.get(READER + url, headers={"Accept": "text/plain", "X-Return-Format": "text"},
                         timeout=40)
        t = re.sub(r"\s+", " ", r.text or "").strip()
        if r.status_code == 200 and len(t) > 300 and "404" not in t[:200]:
            return t, "ok (via reader)"
        return "", f"{note}; reader: HTTP {r.status_code}"
    except Exception as e:
        return "", f"{note}; reader error: {str(e)[:60]}"


def _fetch_direct(url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=20, allow_redirects=True, stream=True)
        if r.status_code != 200:
            r.close()
            return "", f"HTTP {r.status_code}"
        raw = r.raw.read(MAX_BYTES, decode_content=True)
        r.close()
        text = _text(raw.decode("utf-8", "ignore"))
        if len(text) < 200:
            return "", "page had almost no text (blocked or built by script)"
        return text, "ok"
    except Exception as e:
        return "", f"error: {str(e)[:80]}"


def offer_text(text):
    """Only the sentences that talk about codes, money off, bonuses, dates."""
    parts = re.split(r"(?<=[.!?])\s+|\s{2,}|\s[•·|]\s", text)
    keep, total, seen = [], 0, set()
    for p in parts:
        p = p.strip()
        if len(p) < 12 or not OFFER_WORDS.search(p):
            continue
        k = p.lower()[:80]
        if k in seen:
            continue
        seen.add(k)
        keep.append(p[:500])
        total += len(p)
        if total > TEXT_BUDGET:
            break
    return "\n".join(keep)


EXTRACT_PROMPT = """You read the offer text from a money-transfer app's promotions \
page (or a deals site page about that app). List the offers that are LIVE today and \
that people sending money FROM the UK or the US can use.

Keep only offers with real money value on a transfer: £/$/€ off, a bonus or top-up \
added to the amount sent, a credit or voucher, cashback, or a referral/sign-up \
bonus for the NEW user. {fee_rule}
Drop: expired offers (end date before today), in-store-only offers, prize draws / \
contests / giveaways, offers only for countries other than the UK/US, and rewards \
that only the REFERRER gets.

For each offer give:
  code     — the exact code, or "" if none / applied automatically / a friend's referral code is needed
  offer    — what the user gets, max 14 words, with the amount, e.g. "£20 off first transfer"
  value    — the money amount with its currency, e.g. "£20", "$10", or "" if none
  who      — e.g. "new UK customers", "US senders, first transfer, app only"
  minimum  — minimum send, e.g. "£50", or ""
  ends     — end date as written, or ""
  how      — max 12 words: how to get it, e.g. "enter code at checkout", "use a friend's referral code"
  for_new_user — true if the person SENDING the transfer gets the money (a new user, or anyone using the code); false if only the referrer gets it

Respond with ONLY a JSON array (empty [] if nothing qualifies):
[{{"code": "", "offer": "", "value": "", "who": "", "minimum": "", "ends": "", "how": "", "for_new_user": true}}]"""


def extract_offers(page, text):
    """One small AI call. Returns a list of offer dicts, or None if the AI failed."""
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key or ai_verify.AI_DOWN["reason"]:
        return None
    fee_rule = ("Fee-free transfers and better exchange rates also count."
                if getattr(config, "REMIT_INCLUDE_FEE_WAIVERS", False) else
                "A fee waiver or better exchange rate ON ITS OWN does NOT count.")
    system = EXTRACT_PROMPT.format(fee_rule=fee_rule)
    content = (f"Today: {date.today().isoformat()}\nApp: {page['app']}\n"
               f"Page is about senders in: {page.get('region', '')}\nSource: {page['url']}\n\n"
               f"Offer text:\n{text}")
    try:
        resp = requests.post(
            ai_verify.ANTHROPIC_API_URL,
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01",
                     "content-type": "application/json"},
            json={"model": ai_verify.MODEL, "max_tokens": 900, "system": system,
                  "messages": [{"role": "user", "content": content}]},
            timeout=45,
        )
        if ai_verify._check_account_error(resp):
            return None
        resp.raise_for_status()
        data = resp.json()
        ai_verify._track(data)
        raw = ai_verify._strip_fences(data["content"][0]["text"])
        start = raw.find("[")
        out = json.JSONDecoder().raw_decode(raw[start:])[0] if start >= 0 else []
        if not isinstance(out, list):
            return []
        keep = []
        for o in out:
            if not isinstance(o, dict) or not o.get("offer"):
                continue
            if str(o.get("for_new_user", True)).lower() in ("false", "no", "0"):
                continue        # referrer-only reward — not something you can grab
            if _ended(o.get("ends", "")):
                continue        # the AI sometimes keeps expired ones; drop them here
            amount = re.findall(r"\d+(?:\.\d+)?", o.get("value") or "")
            if not getattr(config, "REMIT_INCLUDE_FEE_WAIVERS", False) and not any(float(a) > 0 for a in amount):
                continue        # fee waiver / better rate only — no money off
            code = (o.get("code") or "").strip()
            if code and code.lower() not in text.lower():
                o["code"] = ""  # never pass on a code that isn't written on the page
            keep.append(o)
        return keep
    except Exception as e:
        print(f"[remit] offer read failed for {page['app']} ({page['url']}): {e}")
        return None


_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _ended(ends):
    """True if an end date like 'July 31, 2026', '31 December 2026' or '12/31/26' is past."""
    e = (ends or "").lower()
    d = None
    m = re.search(r"([a-z]{3})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", e) or None
    if m and m.group(1) in _MONTHS:
        d = (int(m.group(3)), _MONTHS[m.group(1)], int(m.group(2)))
    m2 = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]{3})[a-z]*\.?,?\s+(\d{4})", e)
    if not d and m2 and m2.group(2) in _MONTHS:
        d = (int(m2.group(3)), _MONTHS[m2.group(2)], int(m2.group(1)))
    m3 = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b", e)
    if not d and m3:
        y = int(m3.group(3)); y = y + 2000 if y < 100 else y
        a, b = int(m3.group(1)), int(m3.group(2))
        d = (y, a, b) if a <= 12 else (y, b, a)     # US m/d first, else d/m
    if not d:
        return False
    try:
        return date(*d) < date.today()
    except ValueError:
        return False


def _offer_key(page, o):
    code = re.sub(r"[^a-z0-9]", "", (o.get("code") or "").lower())
    value = re.sub(r"[^0-9.£$€]", "", o.get("value") or "")
    if code:
        return f"{page['app'].lower()}|{code}|{value}"
    words = re.sub(r"[^a-z0-9 ]", "", (o.get("offer") or "").lower()).split()[:6]
    return f"{page['app'].lower()}|{value}|{' '.join(words)}"


def _state(fb):
    st = fb.setdefault("remit", {})
    st.setdefault("pages", {})     # url -> {"hash", "status", "checked"}
    st.setdefault("offers", {})    # key -> offer record
    st.setdefault("last_check", 0)
    st.setdefault("seeded", False)
    return st


def due(fb):
    if not getattr(config, "REMIT_PROMOS_ENABLED", True):
        return False
    every = getattr(config, "REMIT_CHECK_EVERY_HOURS", 6) * 3600
    return time.time() - _state(fb)["last_check"] >= every - 600


def check(fb, force=False, dry_run=False):
    """
    Read the promo pages. Returns the list of NEW offers to alert.
    On the very first run nothing is alerted: the offers live right now are
    remembered and one summary message is sent instead (see main.py).
    """
    st = _state(fb)
    if not force and not due(fb):
        return []
    today = date.today().isoformat()
    new_offers = []
    seen_now = set()
    for page in getattr(config, "REMIT_PROMO_PAGES", []):
        url = page["url"]
        pstate = st["pages"].setdefault(url, {})
        text, note = fetch(url)
        pstate["checked"] = today
        if not text:
            pstate["status"] = note
            print(f"[remit] {page['app']} ({page.get('region')}) — couldn't read: {note}")
            # keep its offers alive: a page that's down didn't remove them
            seen_now.update(k for k, o in st["offers"].items() if o.get("url") == url)
            continue
        otext = offer_text(text)
        h = hashlib.sha1(otext.encode()).hexdigest()[:16]
        if pstate.get("hash") == h and not dry_run:
            pstate["status"] = "ok (no change)"
            seen_now.update(k for k, o in st["offers"].items() if o.get("url") == url)
            continue
        offers = extract_offers(page, otext)
        if offers is None:
            pstate["status"] = "ok, AI unavailable — will retry"
            seen_now.update(k for k, o in st["offers"].items() if o.get("url") == url)
            continue
        pstate["hash"] = h
        pstate["status"] = f"ok ({len(offers)} offer(s))"
        print(f"[remit] {page['app']} ({page.get('region')}): {len(offers)} offer(s) — {url}")
        for o in offers:
            key = _offer_key(page, o)
            seen_now.add(key)
            if dry_run:
                print(f"    - {o.get('offer')} | code {o.get('code') or '-'} | {o.get('who')} | "
                      f"min {o.get('minimum') or '-'} | ends {o.get('ends') or '-'}")
            rec = st["offers"].get(key)
            if rec:
                rec["last_seen"] = today
                rec.update({f: o.get(f, "") for f in ("offer", "who", "minimum", "ends", "how")})
                continue
            rec = {f: o.get(f, "") for f in ("code", "offer", "value", "who", "minimum", "ends", "how")}
            rec.update(app=page["app"], region=page.get("region", ""), kind=page.get("kind", "official"),
                       url=url, first_seen=today, last_seen=today)
            st["offers"][key] = rec
            new_offers.append(rec)

    # forget offers that left their page a while ago (so a comeback alerts again)
    for k, o in list(st["offers"].items()):
        if k in seen_now:
            o["last_seen"] = today
        elif (date.today() - date.fromisoformat(o.get("last_seen", today))).days > FORGET_AFTER_DAYS:
            st["offers"].pop(k, None)

    # the same offer can appear on the app's page AND a deals site: alert it once
    unique, keys = [], set()
    for o in new_offers:
        k = (o["app"].lower(), re.sub(r"[^a-z0-9]", "", o.get("code", "").lower()) or o.get("offer", "").lower()[:30])
        if k in keys:
            continue
        keys.add(k)
        unique.append(o)

    st["last_check"] = int(time.time())
    if not st["seeded"]:
        st["seeded"] = True
        st["seed_count"] = len(st["offers"])
        return []        # first run: remember what's live, don't flood
    return unique


def alert_text(o):
    src = "the app's own site" if o.get("kind") == "official" else "a deals site — check it in the app"
    lines = [
        "TRANSFER PROMO (UK/US)",
        f"App: {o['app']} · for senders in: {o.get('region') or 'see below'}",
        "",
        f"Offer: {o.get('offer')}",
    ]
    if o.get("code"):
        lines.append(f"Code: {o['code']}")
    if o.get("how"):
        lines.append(f"How: {o['how']}")
    if o.get("who"):
        lines.append(f"Who can use it: {o['who']}")
    if o.get("minimum"):
        lines.append(f"Minimum send: {o['minimum']}")
    lines.append(f"Ends: {o.get('ends') or 'no end date given'}")
    lines += ["", "Nigeria eligibility not checked: this is a transfer promo for UK/US senders.",
              f"Source: {src}", f"Link: {o.get('url')}"]
    return "\n".join(lines)


def list_text(fb):
    """For the /promos command."""
    st = _state(fb)
    offers = sorted(st["offers"].values(), key=lambda o: (o["app"], o.get("region", "")))
    if not offers:
        return ("No UK/US transfer promos remembered yet. The promo pages are read every "
                f"{getattr(config, 'REMIT_CHECK_EVERY_HOURS', 6)} hours.")
    rows = []
    for o in offers:
        code = f" · code {o['code']}" if o.get("code") else ""
        ends = f" · ends {o['ends']}" if o.get("ends") else ""
        mark = "" if o.get("kind") == "official" else " (deals site)"
        rows.append(f"- {o['app']} [{o.get('region')}]{mark}: {o.get('offer')}{code}{ends}")
    bad = [f"{u.split('/')[2]}: {p.get('status')}" for u, p in st["pages"].items()
           if not str(p.get("status", "")).startswith("ok")]
    text = f"UK/US TRANSFER PROMOS ({len(offers)})\n\n" + "\n".join(rows)
    if bad:
        text += "\n\nPages I couldn't read last time:\n" + "\n".join(f"- {b}" for b in bad)
    return text[:3900]


SAMPLE_POSTS = [
    ("Ria UK", "Use my Ria referral code at sign up and get £20 off your first transfer of £50+. "
               "UK senders only. Send £30, they receive £50 in minutes. Money transfer app."),
    ("Sendwave", "Sendwave promo code SEND10: $10 credit on your first transfer from the US. "
                 "New customers only, enter the code in the app before you send."),
    ("Wise rate", "Wise has a better exchange rate this week for transfers to Nigeria. No code needed."),
]


if __name__ == "__main__":
    # Test runs. Nothing is saved.
    #   --dry-run    read every page, print the offers, check sample posts with the AI
    #   --send-test  same, then send ONE alert to Telegram marked TEST
    if "--dry-run" in sys.argv or "--send-test" in sys.argv:
        fake = {}
        check(fake, force=True, dry_run=True)
        print()
        print(list_text(fake))
        print("\n--- X/Telegram post check (sample posts) ---")
        import filters
        for title, body in SAMPLE_POSTS:
            r = filters.evaluate_post(title, body)
            v = ai_verify.classify_opportunity(title, body, r["tier_hint"]) if r["passes"] else {}
            print(f"[{title}] keyword filter: {'pass' if r['passes'] else 'skip'} | AI: "
                  f"{'ALERT' if v.get('verified') else 'reject'} remit={v.get('remit')} | {v.get('summary_en') or v.get('reason', '')}")
        print(f"\nAI cost of this test: ~${ai_verify.usage_cost():.4f}")
        if "--send-test" in sys.argv:
            from telegram_alert import send_text
            offers = list(fake.get("remit", {}).get("offers", {}).values())
            if offers:
                send_text("TEST ALERT (from the update, ignore it)\n\n" + alert_text(offers[0]))
                print("sent one TEST alert to Telegram")
            else:
                print("no offers found, nothing sent")
    else:
        print(__doc__)
