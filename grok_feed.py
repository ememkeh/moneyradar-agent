"""
Offers Grok found on X ("X Search" in the owner's Grok Bot). It saves its finds
once a day to finds.txt in the grok-finds repo; this reads the MONEY lines and
hands them to the normal checks (AI check, link safety, Nigeria eligibility,
repeats). Grok's word alone never sends an alert.

    MONEY | app | who can join | what you get | cost | deadline | website | X post link | time posted
"""
import os
import re

import requests

REPO = os.getenv("GROK_REPO", "ememkeh/grok-finds")
POST_RE = re.compile(r"https?://(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/(\d{6,25})")
URL_RE = re.compile(r"https?://[^\s<>()\"'|]+")
MAX_LINES = 20


def fetch():
    """finds.txt, or "" when there's nothing to read."""
    h = {"Accept": "application/vnd.github.raw+json", "User-Agent": "moneyradar"}
    tok = os.getenv("GROK_FINDS_TOKEN", "").strip()
    if tok:
        h["Authorization"] = "Bearer " + tok
    r = requests.get(f"https://api.github.com/repos/{REPO}/contents/finds.txt", headers=h, timeout=15)
    if r.status_code != 200:
        print(f"[grok] can't open the finds folder ({r.status_code})")
        return ""
    return r.text[:40_000]


def parse(text):
    posts = []
    for line in (text or "").splitlines():
        f = [x.strip() for x in line.strip().strip("`").lstrip("-•* ").split("|")]
        if len(f) < 8 or f[0].upper() != "MONEY":
            continue
        post = POST_RE.search(f[-2])
        if not post:
            continue
        links = [u.rstrip(".,;") for u in URL_RE.findall(f[-3])][:3]
        body = (f"{f[1]}: {f[3]}\nWho can join: {f[2]}\nCost / requirement: {f[4]}\nDeadline: {f[5]}\n"
                + " ".join(links) + "\n(summary of an X post, written by a research bot)")
        posts.append({"id": f"x_{post.group(2)}", "source": "x", "lang": "en", "title": f"{f[1]}: {f[3]}"[:100],
                      "body": body[:1500], "url": post.group(0), "permalink": post.group(0), "subreddit": None,
                      "author": post.group(1), "created_at": "", "links": links, "watched": False, "grok": True})
        if len(posts) >= MAX_LINES:
            break
    return posts


def scan():
    try:
        posts = parse(fetch())
    except Exception as e:      # never let this stop the rest of the scan
        print(f"[grok] skipped this run: {str(e)[:120]}")
        return []
    print(f"Fetched {len(posts)} offer(s) from Grok's finds.")
    return posts
