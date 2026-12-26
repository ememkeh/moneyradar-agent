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


if __name__ == "__main__":
    unittest.main()
