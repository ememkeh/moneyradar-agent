"""
Offline tests for MoneyRadar. No internet, no keys, nothing is sent or spent:
X, Telegram and the AI are all stand-ins.   Run:  python -m unittest discover tests
"""
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import date, timedelta
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.update(TWITTERAPI_IO_KEY="x", BLIPBIRD_KEY="b", ANTHROPIC_API_KEY="a",
                  TELEGRAM_BOT_TOKEN="t", TELEGRAM_CHAT_ID="42")

import ai_verify, eligibility, feedback, main, telegram_alert, x_scanner  # noqa: E402


class Resp:
    def __init__(self, code=200, data=None, text=""):
        self.status_code, self._d = code, data if data is not None else {}
        self.text = text or json.dumps(self._d)
        self.headers = {"content-type": "text/html"}

    def json(self):
        return self._d

    def close(self):
        pass

    def raise_for_status(self):
        if self.status_code >= 400:
            raise main.telegram_alert.requests.HTTPError(f"HTTP {self.status_code}")


def tweet(n, text, author="someone"):
    return {"id": str(n), "text": text, "url": f"https://x.com/{author}/status/{n}",
            "author": {"userName": author}, "createdAt": "", "entities": {}}


class World:
    """Stand-in internet."""
    def __init__(self):
        self.tweets, self.ai, self.main_x, self.blip, self.tg = [], "ok", "ok", "ok", "ok"
        self.sent, self.verdicts, self.same = [], {}, False
        self.ai_calls = self.blip_calls = 0
        self.grok = ""

    def x(self, params, ok):
        if ok == "busy":
            return Resp(409, text="busy")
        if ok == "nocredit":
            return Resp(402, text="insufficient credits")
        kw = " lang:" in params["query"]
        hit = kw and "lang:en" in params["query"] and '"referral bonus"' in params["query"] and "usdt" in params["query"]
        return Resp(data={"tweets": self.tweets if hit else [], "has_next_page": False})

    def get(self, url, headers=None, params=None, **kw):
        if "grok-finds" in url:
            return Resp(200, text=self.grok) if self.grok else Resp(404)
        if "twittrapi" in url:
            return self.x(params, "ok" if " lang:" not in params["query"] and self.main_x == "busy_kw" else
                          {"busy_kw": "busy"}.get(self.main_x, self.main_x))
        if "blipbird" in url:
            self.blip_calls += 1
            return self.x(params, self.blip)
        return Resp(404)

    def post(self, url, json=None, **kw):
        if "api.telegram.org" in url:
            if url.endswith("/getUpdates"):
                return Resp(data={"ok": True, "result": []})
            if url.endswith("/sendMessage"):
                if self.tg != "ok":
                    return Resp(self.tg, {"parameters": {"retry_after": 1}})
                self.sent.append(json["text"])
            return Resp(data={"ok": True})
        self.ai_calls += 1
        if self.ai == "nocredit":
            return Resp(400, text="Your credit balance is too low to access the Anthropic API")
        if self.ai == "overloaded":
            return Resp(529, text="overloaded")
        content, system = json["messages"][0]["content"], json["system"]
        if isinstance(system, list):          # sent as cacheable blocks, like the real API
            system = " ".join(b["text"] for b in system)
        if "ONE alert" in system:
            out = {"same": self.same, "reason": "test"}
            self.compared = content
        elif "NIGERIA can sign up" in system:
            out = {"status": "unclear", "evidence": ""}
        else:
            def one(t, n=None):
                v = next((v for k, v in self.verdicts.items() if k in t),
                         {"verified": False, "tier": "none", "reason": "no"})
                return {**v, **({"n": n} if n else {})}
            if "### POST 1" in content:
                out = [one(t, i) for i, t in enumerate(content.split("### POST ")[1:], 1)]
            else:
                out = one(content)
        import json as j
        return Resp(data={"content": [{"type": "text", "text": j.dumps(out)}], "usage": {"input_tokens": 10, "output_tokens": 5}})


def offer(name, **kw):
    return {"verified": True, "tier": "cash", "reason": "ok", "project": name.lower(),
            "summary_en": f"{name}: sign up, get $10 bonus.", **kw}


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cwd = os.getcwd()
        os.chdir(self.dir.name)
        self.w = World()
        import requests
        self.clock = time.time() // 86400 * 86400 + 6 * 3600     # 6 AM today, so no test crosses midnight
        for p in (mock.patch.object(requests, "get", self.w.get), mock.patch.object(requests, "post", self.w.post),
                  mock.patch.object(time, "sleep", lambda s: None),
                  mock.patch.object(main, "scan_telegram_channels", lambda: []),
                  mock.patch.object(main.remit_promos, "due", lambda fb: False),
                  mock.patch.object(main.config, "QUIET_HOURS_ENABLED", False),
                  mock.patch.object(main.config, "DIGEST_ENABLED", False),
                  mock.patch.object(time, "time", lambda: self.clock)):
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        os.chdir(self.cwd)
        self.dir.cleanup()

    def scan(self, minutes=0, full=True):
        self.clock += minutes * 60
        ai_verify.AI_DOWN["reason"] = None
        ai_verify.USAGE.update(calls=0, input=0, output=0)
        telegram_alert.UNSENT.clear()
        os.environ["FORCE_FULL"] = "true" if full else ""
        main.run_scan()
        return json.load(open("feedback.json")), json.load(open("seen_posts.json"))

    def alerts(self):
        return [m for m in self.w.sent if "CASH OFFER" in m]

    def test_normal_alert_goes_out_once(self):
        self.w.tweets = [tweet(1, "Acme wallet referral bonus: sign up, get $10 USDT")]
        self.w.verdicts = {"Acme": offer("Acme")}
        self.scan()
        self.scan(120)
        self.assertEqual(len(self.alerts()), 1)

    def test_posts_survive_an_ai_outage_with_quiet_runs_between(self):
        self.w.tweets = [tweet(1, "Acme wallet referral bonus: sign up, get $10 USDT")]
        self.w.verdicts = {"Acme": offer("Acme")}
        self.w.ai = "nocredit"
        fb, _ = self.scan()
        self.assertEqual(len(fb["held"]), 1)
        self.w.tweets = []                       # X no longer returns it
        for _ in range(20):                      # ten hours of runs with nothing new
            fb, _ = self.scan(30, full=False)
        self.assertEqual(len(fb["held"]), 1)
        self.assertEqual(self.alerts(), [])
        self.assertEqual(sum("paused alerts" in m for m in self.w.sent), 1)
        self.w.ai = "ok"
        fb, _ = self.scan(30, full=False)
        self.assertEqual(len(self.alerts()), 1)
        self.assertEqual(fb["held"], [])
        self.assertTrue(any("working again" in m for m in self.w.sent))
        self.scan(30, full=False)
        self.assertEqual(len(self.alerts()), 1)

    def test_bookmark_moves_during_ai_outage(self):
        self.w.tweets = [tweet(1, "Acme wallet referral bonus: sign up, get $10 USDT")]
        self.w.ai = "nocredit"
        _, seen = self.scan()
        self.assertIn(f"lastfull|{int(self.clock)}", seen)

    def test_ai_hiccup_never_alerts_unchecked_and_is_retried(self):
        self.w.tweets = [tweet(1, "Acme wallet referral bonus: sign up, get $10 USDT")]
        self.w.verdicts = {"Acme": offer("Acme")}
        self.w.ai = "overloaded"
        fb, _ = self.scan()
        self.assertEqual(self.alerts(), [])
        self.assertEqual(fb["held"][0]["tries"], 1)
        self.w.ai, self.w.tweets = "ok", []
        self.scan(30, full=False)
        self.assertEqual(len(self.alerts()), 1)

    def test_unreadable_post_is_dropped_to_digest_after_three_tries(self):
        self.w.tweets = [tweet(1, "Acme wallet referral bonus: sign up, get $10 USDT")]
        self.w.ai = "overloaded"
        for _ in range(3):
            fb, _ = self.scan(30)
        self.assertEqual(fb["held"], [])
        self.assertEqual(len(fb["near_misses"]), 1)

    def test_old_held_posts_expire(self):
        self.w.tweets = [tweet(1, "Acme wallet referral bonus: sign up, get $10 USDT")]
        self.w.ai = "nocredit"
        self.scan()
        self.w.tweets = []
        fb, _ = self.scan(49 * 60)
        self.assertEqual(fb["held"], [])

    def test_telegram_failure_is_sent_next_run(self):
        self.w.tweets = [tweet(1, "Acme wallet referral bonus: sign up, get $10 USDT")]
        self.w.verdicts = {"Acme": offer("Acme")}
        self.w.tg = 502
        fb, _ = self.scan()
        self.assertEqual(len(fb["unsent"]), 1)
        self.assertNotIn("42", json.dumps(fb["unsent"][0].get("chat_id", "")))
        self.w.tg = "ok"
        fb, _ = self.scan(30)
        self.assertEqual(len(self.alerts()), 1)
        self.assertEqual(fb["unsent"], [])

    def test_blipbird_out_of_credit_warns_once_and_stops_asking(self):
        self.w.main_x, self.w.blip = "busy_kw", "nocredit"
        fb, seen = self.scan()
        self.assertEqual(self.w.blip_calls, 1)
        self.scan(120)
        warnings = [m for m in self.w.sent if "missing most X keyword searches" in m]
        self.assertEqual(len(warnings), 1)
        self.assertIn("blipbird.com", warnings[0])
        self.assertIn("0 of ", fb["health"]["keywords"])
        self.assertEqual(fb["health"]["accounts"], "working")

    def test_failed_keyword_window_is_read_again(self):
        self.scan()
        good = int(self.clock)
        self.w.main_x, self.w.blip = "busy_kw", "nocredit"
        _, seen = self.scan(120)
        self.assertIn(f"lastkw|{good}", seen)
        self.assertIn(f"lastfull|{int(self.clock)}", seen)
        self.w.main_x = self.w.blip = "ok"
        with mock.patch.object(main, "scan_x", wraps=main.scan_x) as sx:
            _, seen = self.scan(120)
        self.assertEqual(sx.call_args[0][0], good - 1200)
        self.assertIn(f"lastkw|{int(self.clock)}", seen)

    def test_catchup_message_is_not_repeated_every_run(self):
        self.scan()
        self.w.main_x = self.w.blip = "nocredit"
        self.clock += 5 * 3600
        for _ in range(6):
            self.scan(30)
        self.assertEqual(sum("catch-up" in m for m in self.w.sent), 1)

    def test_failed_keyword_searches_alone_dont_announce_catchups(self):
        self.scan()
        self.w.main_x, self.w.blip = "busy_kw", "nocredit"
        for _ in range(12):                      # a day of full scans, accounts still fine
            self.scan(120)
        self.assertEqual(sum("catch-up" in m for m in self.w.sent), 0)
        self.assertLessEqual(sum("missing most X keyword searches" in m for m in self.w.sent), 2)

    def test_offer_closed_to_nigeria_goes_to_digest(self):
        self.w.tweets = [tweet(1, "Acme wallet referral bonus: sign up, get $10 USDT"),
                         tweet(2, "Ria referral bonus promo code: £20 off, crypto wallet too", "ria")]
        self.w.verdicts = {"Acme": offer("Acme", summary_en="[US only] Acme: sign up, get $10."),
                           "Ria": offer("Ria", summary_en="[UK senders] Ria: £20 off first transfer.", remit=True)}
        fb, _ = self.scan()
        self.assertFalse(any("Acme" in m for m in self.alerts()))
        self.assertTrue(any("TRANSFER PROMO (UK/US)" in m for m in self.w.sent))
        self.assertIn("Not open to Nigeria", [v["reason"][:19] for v in fb["near_misses"].values()])
        text, _ = feedback.build_digest(fb)
        self.assertIn("Acme", text)

    def test_repeat_check_sees_variants_and_old_alerts(self):
        seen = main.SeenPosts()
        old = (date.today() - timedelta(days=12)).isoformat()
        seen.add(f"alert|binance|{old}|60% cashback up to 5 USDC on first Binance Card transaction")
        for i in range(40):
            seen.add(f"alert|binance|{date.today().isoformat()}|Trade futures pair number {i} share a pool")
        seen.add(f"alert|kucoin|{old}|Sign up KuCoin")
        got = main._recent_campaigns(seen, "binancecard", 30, "Binance Card: 50% cashback up to 5 USDC on first transaction")
        self.assertEqual(len(got), main.MAX_COMPARED)
        self.assertTrue(any("first Binance Card" in g for g in got))
        self.assertFalse(any("KuCoin" in g for g in got))

    def test_repeat_is_skipped(self):
        self.w.tweets = [tweet(1, "Acme wallet referral bonus: sign up, get $10 USDT", "a")]
        self.w.verdicts = {"Acme": offer("Acme")}
        self.scan()
        self.w.same = True
        self.w.tweets = [tweet(2, "Earn now! Acme wallet pays a referral bonus of 12 USDT to all new friends today", "b")]
        self.scan(120)
        self.assertEqual(len(self.alerts()), 1)
        self.assertIn("[20", self.w.compared)

    def test_alert_history_survives_trimming(self):
        seen = main.SeenPosts()
        seen.add(f"alert|acme|{date.today().isoformat()}|keep me")
        for i in range(main.MAX_SEEN_POSTS_STORED + 50):
            seen.add(f"x_{i}")
        main.save_seen_posts(seen)
        kept = json.load(open("seen_posts.json"))
        self.assertIn(f"alert|acme|{date.today().isoformat()}|keep me", kept)
        self.assertNotIn("x_0", kept)

    def test_region_limits(self):
        for s in ("[US only] x", "[India] x", "[MENA & South Asia] x", "[US/EU only] x", "[EEA only, excl. Malta] x",
                  "[South Africa] x", "[Korea] x"):
            self.assertTrue(eligibility.region_limit(s), s)
        for s in ("[Nigeria] x", "[Nigeria & Ghana] x", "[Global] x", "[Ends Dec 26] x", "[Gate.io] x", "[Africa] x", "x"):
            self.assertFalse(eligibility.region_limit(s), s)

    def test_stats_shows_health(self):
        fb, _ = self.scan()
        text = feedback._stats_text(fb)
        self.assertIn("X account searches: working", text)
        self.assertIn("X keyword searches:", text)



class _Base(unittest.TestCase):
    setUp, tearDown, scan, alerts = ScanTests.setUp, ScanTests.tearDown, ScanTests.scan, ScanTests.alerts


class GrokFeedTests(_Base):
    """Offers from Grok's finds file go through the same checks as any other post."""
    LINE = ("run: 2026-12-26\nMINT | Eggs | Ethereum | x | free | unknown | https://opensea.io/collection/e | https://x.com/a/status/2136872500495868228 | now\n"
            "MONEY | Payzo | Nigeria | $10 for signing up, code AB1 | free | Dec 31 | https://payzo.com/r | https://x.com/bee/status/2136900567620272519 | 8 PM\n"
            "MONEY | Broken | no link at all\n")

    def test_grok_offer_alerts_once(self):
        self.w.grok, self.w.verdicts = self.LINE, {"Payzo": offer("Payzo")}
        self.scan()
        self.assertEqual(len(self.alerts()), 1)
        self.assertIn("found by Grok", self.alerts()[0])
        self.scan(minutes=150)
        self.assertEqual(len(self.alerts()), 1)

    def test_grok_offer_still_needs_the_ai_check(self):
        self.w.grok = self.LINE
        self.scan()
        self.assertEqual(self.alerts(), [])

    def test_grok_folder_closed_changes_nothing(self):
        self.scan()
        self.assertEqual(self.alerts(), [])


class AlertTextTests(_Base):
    """The Reward line, the evening digest and the exchanges' own accounts (Dec 28 repair)."""

    def test_reward_line_only_shows_an_amount_the_summary_names(self):
        self.w.tweets = [tweet(1, "Acme wallet referral bonus: sign up, get $10 USDT. $27,000 watch in the raffle")]
        self.w.verdicts = {"Acme": offer("Acme")}                       # summary says $10
        self.scan()
        self.assertEqual(len(self.alerts()), 1)
        self.assertNotIn("Reward:", self.alerts()[0])
        self.assertIn("get $10 bonus", self.alerts()[0])

    def test_reward_line_stays_when_the_summary_agrees(self):
        for amount, summary in (("$1,600.00", "BloFin: up to $1,600 futures bonus."), ("₦1,000", "OgaPay: ₦1,000 bonus"),
                                ("$2,000,000.00", "Acme: share of $2M"), ("5,000 sats", "Breez: 5k sats each"),
                                ("16.5 TRX", "16.5 TRX for new users"), ("£20.00", "[UK] Ria: £20 off")):
            self.assertTrue(telegram_alert.amount_agrees(amount, summary), summary)
        for amount, summary in (("$25,000,000,000.00", "BloFin: $25-$1,000 futures bonus."), ("$250,000.00", "Coinbase: up to 155 USDC"),
                                ("$8.00", "Binance: 1.88 USDC welcome bonus")):
            self.assertFalse(telegram_alert.amount_agrees(amount, summary), summary)

    def _near(self, fb, n, summary, project="", why="x" * 140):
        post = {"id": f"x_{n}", "title": summary, "body": summary, "url": f"https://x.com/someone/status/{n}0000000000000000"}
        feedback.add_near_miss(fb, post["id"], post, {"summary_en": summary, "reason": why, "project": project}, "$10.00")

    def test_digest_is_never_cut_off(self):
        fb = feedback.load()
        for n in range(15):
            self._near(fb, n, f"\U0001f384 Offer number {n} " + "abcdefghi "[n % 9:] * 17)
        seen, rounds = [], 0
        while True:
            text, markup = feedback.build_digest(fb)
            if not text:
                break
            rounds += 1
            self.assertLessEqual(len(text.encode("utf-16-le")) // 2, 4000)      # how Telegram counts
            buttons = [b["callback_data"].split("|")[2] for row in markup["inline_keyboard"] for b in row]
            for key in buttons:                                                # every button's offer is in the message
                self.assertIn(fb["near_misses"][key]["post"]["url"], text)
            self.assertIn(f"{len(buttons)} post(s)", text)
            seen += buttons
        self.assertEqual(len(seen), 15)
        self.assertEqual(len(set(seen)), 15)
        self.assertEqual(rounds, 2)

    def test_digest_shows_one_campaign_once(self):
        fb = feedback.load()
        for n in range(9):
            self._near(fb, n, "Grey Circ airdrop claimed live on Ink but no details on tasks or rewards.", "greycirc")
        self._near(fb, 20, "Zulti: $10 referral bonus, $37 minimum withdrawal to Solana.", "zulti")
        self._near(fb, 21, "Bitunix: up to 400 USDT futures bonus on deposit.", "bitunix")
        self._near(fb, 22, "Bitunix: refer a friend, both get 5 USDT in cash.", "bitunix")
        text, markup = feedback.build_digest(fb)
        self.assertEqual(text.count("Grey Circ"), 1)
        self.assertEqual(text.count("Bitunix"), 2)
        self.assertEqual(sum(len(r) for r in markup["inline_keyboard"]), 4)
        self.assertEqual(feedback.build_digest(fb), (None, None))               # the copies don't come back tomorrow

    def test_second_offer_from_an_exchange_the_same_day_comes_through(self):
        self.w.tweets = [tweet(1, "Acme card: new users get $10 USDT cashback", "binance"),
                         tweet(2, "Zebra earn: first deposit bonus of 25 USDT for all", "binance"),
                         tweet(3, "Quick wallet: sign up bonus 10 USDT", "somekol"),
                         tweet(4, "Lemon exchange: invite friends, 7 USDT each", "somekol")]
        self.w.verdicts = {k: offer(k) for k in ("Acme", "Zebra", "Quick", "Lemon")}
        self.scan()
        self.assertEqual(len(self.alerts()), 3)                                 # both exchange offers, one from the KOL
        self.assertTrue(any("Acme" in m for m in self.alerts()) and any("Zebra" in m for m in self.alerts()))

    def test_downvoted_exchange_account_is_still_skipped(self):
        fb = feedback.load()
        fb["bad_authors"]["binance"] = feedback.BAD_AUTHOR_THRESHOLD
        feedback.save(fb)
        self.w.tweets = [tweet(1, "Acme card: new users get $10 USDT cashback", "binance")]
        self.w.verdicts = {"Acme": offer("Acme")}
        self.scan()
        self.assertEqual(self.alerts(), [])

    def test_accounts_that_gave_alerts_are_read_when_keywords_are_busy(self):
        fb = feedback.load()
        day, old = date.today().isoformat(), (date.today() - timedelta(days=90)).isoformat()
        fb["author_hits"].update({f"kol{i}": {"up": 0, "down": 0, "alerts": 1, "last": day} for i in range(80)})
        fb["author_hits"].update(top={"up": 0, "down": 0, "alerts": 5, "last": day}, old={"up": 0, "down": 0, "alerts": 9, "last": old},
                                 bad={"up": 0, "down": 1, "alerts": 9, "last": day}, odd={"alerts": 3, "last": ""})
        r = feedback.regulars(fb)
        self.assertEqual((len(r), r[0]), (feedback.REGULARS_MAX, "top"))
        self.assertFalse({"old", "bad", "odd"} & set(r))
        asked = []

        def get(url, headers=None, params=None, timeout=0):
            q = params["query"]
            asked.append(q)
            if "from:" not in q:
                return Resp(409, {"message": "TWI-BUSY"})
            return Resp(200, {"tweets": [tweet(1, "Acme card: new users get $10", "top")] if "from:top" in q else []})
        with mock.patch.object(x_scanner.requests, "get", get), mock.patch.object(x_scanner.time, "sleep", lambda s: None):
            posts = x_scanner.scan_x(1000, [], accounts_since=5000, official=["binance", "top"], regulars=r)
        named = [q for q in asked if "from:" in q]
        self.assertEqual([p["author"] for p in posts], ["top"])
        self.assertFalse(posts[0]["watched"])                                   # same checks as any other post
        self.assertEqual(len(named), 1 + 6)
        self.assertTrue(all("since_time:1000" in q for q in named[1:]) and "since_time:5000" in named[0])
        self.assertTrue(all(len(q) <= 512 for q in named))


if __name__ == "__main__":
    unittest.main()
