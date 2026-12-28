"""
MoneyRadar Agent — Telegram alert sender
Sends formatted alerts to your Telegram via Bot API. See README.md for bot setup steps.

Alert layout:
  🪂 TASK AIRDROP
  🐦 X · @author · 🇨🇳 chinese
  💵 $10.00            (only when an amount was found)

  📝 one-line english summary from the AI check

  original post text (trimmed)

  🔗 link
"""
import os
import re
import time
import requests

import filters

TELEGRAM_API_URL = "https://api.telegram.org/bot{token}/sendMessage"

TIER_HEADERS = {
    "cash": "💰 CASH OFFER",
    "airdrop": "🪂 TASK AIRDROP",
    "points": "🎯 POINTS → CASH",
}

LANG_LABELS = {
    "zh": "Chinese post",
    "ko": "Korean post",
}

MAX_ORIGINAL_CHARS = 600   # keeps alerts readable; full post is one tap away


def _source_line(post):
    source = post.get("source")
    author = post.get("author") or ""
    if source == "telegram":
        line = f"Source: Telegram · @{author}" if author else "Source: Telegram"
    elif source == "reddit":
        line = f"Source: Reddit · r/{post['subreddit']}" if post.get("subreddit") else "Source: Reddit"
    else:
        line = f"Source: X · @{author}" if author else "Source: X"

    if post.get("fast"):
        line = "FAST LANE (caught early) · " + line
    if post.get("grok"):
        line += " · found by Grok"
    lang_label = LANG_LABELS.get(post.get("lang"))
    if lang_label:
        line += f" · {lang_label}"
    return line


_ANY_NUMBER = re.compile(filters._NUM, re.I)


def amount_agrees(amount, summary):
    """The amount comes from the keyword filter: the biggest number anywhere in the
    post, often a prize pool, a trading volume or the price of a raffle prize. It's
    only shown as the reward when the AI's summary names the same number."""
    def numbers(text):
        found = set()
        for m in _ANY_NUMBER.finditer(text or ""):
            try:
                found.add(filters._to_number(m.group(1)))
            except ValueError:
                pass
        return found
    return bool(numbers(str(amount)) & numbers(summary))


def _post_link(post):
    return post.get("permalink") or post.get("url") or ""


# Alerts Telegram wouldn't take after 3 tries. main.py saves them and sends
# them again at the next run, so an offer is never lost to a Telegram hiccup.
UNSENT = []


def _post(payload, tries=3):
    """Send one message; waits and retries on rate limits and hiccups."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    err = ""
    for attempt in range(tries):
        try:
            resp = requests.post(TELEGRAM_API_URL.format(token=token),
                                 json={"chat_id": chat_id, **payload}, timeout=15)
            if resp.status_code < 400:
                return True
            err = f"HTTP {resp.status_code}"
            if resp.status_code != 429 and resp.status_code < 500:
                print(f"[telegram_alert] Telegram refused the message: {err} {resp.text[:120]}")
                return None      # it will never accept this one, don't retry
            wait = 3 * (attempt + 1)
            if resp.status_code == 429:
                try:
                    wait = int(resp.json()["parameters"]["retry_after"]) + 1
                except (ValueError, KeyError, TypeError):
                    pass
        except requests.RequestException as e:
            err, wait = type(e).__name__, 3 * (attempt + 1)   # never print the URL: it holds the token
        if attempt < tries - 1:
            time.sleep(min(wait, 40))
    print(f"[telegram_alert] Failed to send after {tries} tries: {err}")
    return False


def resend(items):
    """Send alerts left over from the last run. Returns the ones still unsent."""
    return [p for p in items if _post(p) is False]


def send_alert(post, matched_amount, reply_markup=None):
    """
    Sends a formatted Telegram message for a single qualifying post.
    Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from environment variables.
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        print("[telegram_alert] Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID — cannot send alert.")
        print(f"[telegram_alert] Would have alerted: {post.get('title', '')}")
        return False

    header = TIER_HEADERS.get(post.get("tier"), "💰 NEW OPPORTUNITY")
    if post.get("remit"):
        header = "TRANSFER PROMO (UK/US)"   # remittance promo code, not withdrawable cash
    report = post.get("link_report") or {}
    if report.get("level") == "danger":
        header = "🚨 WARNING: RISKY LINK — likely scam, check before you share\n" + header

    lines = [header, _source_line(post)]
    # Only cash offers show 💵 — for airdrops/points the number found is often a
    # prize pool or a trading requirement ("trade 500 USDT"), not your reward.
    # (transfer promos skip it: the biggest number there is often the minimum
    #  send, not the discount — the summary states the discount)
    summary = (post.get("summary_en") or "").strip()
    if (matched_amount and post.get("tier", "cash") == "cash" and not post.get("remit")
            and (not summary or amount_agrees(matched_amount, summary))):
        lines.append(f"Reward: {matched_amount}")

    if summary:
        lines.append("")
        lines.append(f"Summary: {summary}")

    original = (post.get("body") or post.get("title") or "").strip()
    if len(original) > MAX_ORIGINAL_CHARS:
        original = original[:MAX_ORIGINAL_CHARS].rstrip() + "…"
    if original:
        lines.append("")
        lines.append(original)

    elig = post.get("eligibility")
    if elig and elig.get("line"):
        lines.append("")
        lines.append(elig["line"])

    if report.get("lines"):
        lines.append("")
        lines.append("LINK SAFETY CHECK:")
        lines.extend(report["lines"])

    link = _post_link(post)
    if link:
        lines.append("")
        lines.append(f"Link: {link}")

    # Plain text, no Markdown — post/tweet content is unpredictable (can contain
    # *, _, [, ] etc.) and Telegram rejects the whole message with a 400 error
    # if Markdown parsing fails on any of it. Plain text can never break.
    message = "\n".join(lines)[:4000]  # Telegram's hard limit is 4096

    payload = {"text": message, "disable_web_page_preview": False}
    if reply_markup:
        payload["reply_markup"] = reply_markup   # Good alert / Bad alert / Mute buttons

    ok = _post(payload)
    if ok is False:
        UNSENT.append(payload)     # no chat id in here: this gets saved in the repo
    return bool(ok)


def send_summary(new_count, scanned_count, extra=""):
    """Send a short 'scan complete' summary — only when something was found."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return

    if new_count == 0:
        return  # stay quiet on empty scans

    message = f"✅ Scan complete: {new_count} new opportunit{'y' if new_count == 1 else 'ies'} found (of {scanned_count} posts scanned)."
    if extra:
        message += "\n" + extra
    _post({"text": message}, tries=1)


def send_text(message, reply_markup=None):
    """Send a plain message (warnings, digests). Optional inline buttons."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print(f"[telegram_alert] Would have sent: {message}")
        return
    payload = {"text": message[:4000], "disable_web_page_preview": True}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    return bool(_post(payload))
