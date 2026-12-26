"""
MoneyRadar Agent — Configuration
Edit this file to tune what the agent looks for. No code changes needed elsewhere.
"""


# ── SUBREDDITS TO SCAN ──
# Reddit is disabled in main.py (reddit_posts = []). Kept here so nothing that
# imports it breaks.
SUBREDDITS = [
    "Nigeria",
    "NigerianDiaspora",
    "CryptoCurrency",
    "defi",
    "fintech",
    "passive_income",
    "beermoney",
    "referral",
]


# ── X (TWITTER) SEARCH TERMS ──
# Queries use X's OR grouping, so one query covers what used to take 3-4.
# Fewer queries = fewer API credits per run, same coverage.
# -filter:replies drops "drop your wallet below" reply spam.
# -"drop your" drops engagement-bait giveaways.
_X_EXCLUDE = '-bet -betting -casino -gambling -filter:replies -"drop your"'

# English (x_scanner currently adds lang:en to these)
X_SEARCH_QUERIES = [
    # cash offers
    f'("referral bonus" OR "refer and earn" OR "invite friends") (fintech OR remittance OR "cross border") {_X_EXCLUDE}',
    f'("referral bonus" OR "refer and earn" OR "invite friends") (usdt OR "crypto wallet" OR web3) {_X_EXCLUDE}',
    f'("registration bonus" OR "welcome bonus" OR "sign up bonus" OR "new users get") (exchange OR wallet OR crypto) {_X_EXCLUDE}',
    f'("instant cashback" OR "trading bonus" OR "deposit bonus") (naira OR crypto OR usdt) {_X_EXCLUDE}',
    f'("complete survey" OR "task reward" OR "claim reward") (usdc OR usdt OR wallet) {_X_EXCLUDE}',
    f'("bonus code" OR "promo code") ("send money" OR remittance OR "virtual card") {_X_EXCLUDE}',
    f'("sign up bonus" OR "new user") (polymarket OR solana) {_X_EXCLUDE}',
    # task airdrops
    f'airdrop ("connect x" OR "connect twitter" OR "connect wallet" OR "complete tasks") {_X_EXCLUDE}',
    f'airdrop ("create an account" OR "sign up" OR deposit) (exchange OR claim) {_X_EXCLUDE}',
    f'("airdrop is live" OR "claim is live" OR "eligibility checker" OR "claim now") {_X_EXCLUDE}',
    # points that convert to cash right away
    f'(points OR xp) ("convert to usdt" OR "redeem for usdt" OR "swap to usdt" OR "withdraw as usdt") {_X_EXCLUDE}',
    # KOL referral-app posts ("FREE $18 + $1 per ref", "enter code", "instant withdrawal")
    f'("refer friends" OR "per referral" OR "per ref" OR "referral code" OR "invite code") ("instant withdrawal" OR "withdraw instantly" OR "withdrawn directly" OR "instant payment" OR "withdraw to your wallet") {_X_EXCLUDE}',
    f'("enter code" OR "bind referral code" OR "use my code" OR "use code") (rewards OR bonus OR "free") (app OR wallet OR withdraw) {_X_EXCLUDE}',
    # free credit -> cash apps (Phygitals-style: ref credit -> open pack -> sell instantly)
    f'("open a pack" OR "open packs" OR "sell instantly" OR "instant sell" OR "sell back") (referral OR "per ref" OR "free" OR "sign up") {_X_EXCLUDE}',
    # learn-and-earn (Robinhood SUI 101, Coinbase Learn, etc.)
    f'("learn and earn" OR "learn & earn" OR "learn to earn" OR "short lessons") (crypto OR btc OR sui OR usdc OR sol OR "free") {_X_EXCLUDE}',
    # bitcoin / lightning sats giveaways (Breez "coffee on us", etc.)
    f'(sats OR satoshis) ("we\'ll send you" OR "we will send" OR "first come" OR "on us" OR "free sats" OR "lightning address") {_X_EXCLUDE}',
    # "free $5 of X" / "we'll send you" style giveaways from apps and brands
    f'("we\'ll send you" OR "first come, first served" OR "first come first served" OR "on us") (crypto OR wallet OR app OR usdt OR btc) {_X_EXCLUDE}',
    f'("first trade" OR "first deposit" OR "first purchase") (bonus OR reward OR earn OR get) (crypto OR exchange OR app) {_X_EXCLUDE}',
    # naira — any app, especially new ones launching referral programs
    f'("just launched" OR "new app" OR "now live" OR "launching" OR "beta") (referral OR "refer and earn" OR "invite friends" OR "sign up bonus") (naira OR ngn OR nigeria OR nigerians) {_X_EXCLUDE}',
    f'("referral program" OR "refer and earn" OR "referral bonus" OR "per referral" OR "per invite") (naira OR ngn OR nigeria OR nigerians) {_X_EXCLUDE}',
    f'(naira OR ngn) ("sign up" OR "welcome bonus" OR bonus OR cashback OR "earn") (app OR withdraw OR bank) {_X_EXCLUDE}',
    f'(nigeria OR nigerians OR naija) ("free money" OR "earn money" OR "get paid" OR "instant payment") (app OR "sign up" OR referral) {_X_EXCLUDE}',
    f'("withdraw to your bank" OR "withdraw to bank" OR "free airtime" OR "free data") (app OR "sign up" OR referral OR earn) {_X_EXCLUDE}',
    # remittance / transfer promo codes for UK or US senders (Ria, Sendwave, LemFi,
    # Remitly, WorldRemit, Taptap Send...) — not withdrawable, but "send £30, they get £50"
    f'("promo code" OR "discount code" OR "referral code" OR "use code") ("first transfer" OR "off your transfer" OR "money transfer" OR remittance) (ria OR sendwave OR lemfi OR remitly OR worldremit OR taptap OR "western union" OR xoom OR afriex OR moneygram OR paysend OR transfergo OR "xe money") {_X_EXCLUDE}',
    f'("£10 off" OR "£15 off" OR "£20 off" OR "$10 off" OR "$15 off" OR "$20 off" OR "£20 bonus" OR "$20 bonus" OR "free transfer") ("first transfer" OR "send money" OR remittance) {_X_EXCLUDE}',
]

# Chinese — needs the updated x_scanner.py (uses lang:zh). Not used until then.
_X_EXCLUDE_ZH = '-博彩 -菠菜 -filter:replies'
X_SEARCH_QUERIES_ZH = [
    f'(空投 OR 撸毛) (任务 OR 领取 OR 白名单) {_X_EXCLUDE_ZH}',
    f'(零撸 OR 0撸) (空投 OR 项目) {_X_EXCLUDE_ZH}',
    f'(交易所 OR 钱包) (新用户 OR 注册) (奖励 OR 福利) (USDT OR U) {_X_EXCLUDE_ZH}',
    f'(邀请 OR 返佣) 奖励 USDT {_X_EXCLUDE_ZH}',
    f'积分 (兑换 OR 提现) USDT {_X_EXCLUDE_ZH}',
    f'(测试网 OR 交互) 空投 {_X_EXCLUDE_ZH}',
]

# Korean — needs the updated x_scanner.py (uses lang:ko). Not used until then.
_X_EXCLUDE_KO = '-filter:replies'
X_SEARCH_QUERIES_KO = [
    f'(에어드랍 OR 에어드롭) (이벤트 OR 퀘스트 OR 화이트리스트) {_X_EXCLUDE_KO}',
    f'거래소 (신규가입 OR 가입) (이벤트 OR 보상) (USDT OR 에어드랍) {_X_EXCLUDE_KO}',
    f'포인트 (전환 OR 교환) USDT {_X_EXCLUDE_KO}',
]

# One place for the scanner to loop over once it's updated.
X_SEARCH_QUERY_SETS = [
    {"lang": "en", "queries": X_SEARCH_QUERIES},
    {"lang": "zh", "queries": X_SEARCH_QUERIES_ZH},
    {"lang": "ko", "queries": X_SEARCH_QUERIES_KO},
]


# ── TELEGRAM CHANNELS (public t.me/s/<handle> preview, no login) ──
# A handle with no public preview just returns 0 posts and gets skipped.
# Check the per-channel counts in the Actions log after a few runs and
# prune the ones that never produce alerts.
# Exchange channels: only add handles you've confirmed on the exchange's own
# website — impersonation channels with near-identical handles are common.
TELEGRAM_ENABLED = True
TELEGRAM_CHANNELS = [
    # english — exchange campaigns (fixed-reward promos, new-user bonuses)
    "Bybit_Announcements",
    "binance_announcements",
    # english — airdrop aggregators
    "officialairdropalert",
    # chinese — airdrop / 撸毛 aggregators
    "kongtoufabu",
    "tglukongtou",
    "newsforbitcoin",
    # chinese — news (catches claim-checker openings, exchange campaigns)
    "wublock",
]
TELEGRAM_MAX_AGE_DAYS = 3   # ignore channel posts older than this


# ── ALERT TIERS ──
TIER_LABELS = {
    "cash": "💰 cash offer",
    "airdrop": "🪂 task airdrop",
    "points": "🎯 points → cash",
}
POINTS_TIER_ENABLED = True   # points/XP only alert if convertible to money right now


# ── KEYWORDS ──
# Matching is whole-word for latin text ("bet" no longer matches "better",
# "between" or "beta"). Chinese/Korean match as plain substrings.

# Cash-offer phrasing (post must match one of these, an airdrop keyword,
# or a points keyword)
OPPORTUNITY_KEYWORDS = [
    "referral", "refer a friend", "refer and earn", "invite code",
    "invite friend", "refer friend", "referral bonus", "referral code",
    "refer & earn", "sign up bonus", "signup bonus",
    "cashback", "instant cashback", "registration bonus", "welcome bonus",
    "deposit bonus", "trading bonus", "cash reward", "instant reward",
    "survey reward", "complete survey", "claim reward", "claim your",
    "bonus code", "task reward", "complete task", "quest reward",
    "sign up and get", "deposit and get", "new user", "new users get",
    "first deposit", "promo code",
    "learn and earn", "learn & earn", "learn to earn", "we'll send you",
    "we will send you", "first come, first served", "first come first served",
    "fcfs", "on us", "free sats", "earn free", "get free", "free crypto",
    "first trade", "lands in your",
    "refer friends", "per referral", "per ref", "enter code", "use my code",
    "use code", "instant withdrawal", "withdraw instantly", "instant payment",
    "claim your free", "free bonus", "bonus", "free airtime", "free data",
    "earn ₦", "get ₦", "free ₦",
    # remittance transfer promos (UK/US senders)
    "discount code", "transfer code", "voucher code", "first transfer",
    "off your first transfer", "off your transfer", "transfer bonus", "welcome offer",
    "£10 off", "£15 off", "£20 off", "$10 off", "$15 off", "$20 off",
    # chinese
    "邀请", "返佣", "注册奖励", "新用户", "新人", "福利", "奖励", "领取",
    # korean
    "추천인", "신규가입", "가입 이벤트", "보상", "이벤트",
]

# Task-airdrop phrasing. A match here skips the category check (an airdrop
# is crypto by definition) and doesn't need a stated amount.
AIRDROP_KEYWORDS = [
    "airdrop", "air drop", "testnet",
    "retroactive", "whitelist", "allowlist", "eligibility checker",
    "claim is live", "airdrop is live",
    # chinese
    "空投", "撸毛", "零撸", "0撸", "白名单", "测试网",
    # korean
    "에어드랍", "에어드롭", "화이트리스트",
]

# Points/XP — only counts when a conversion word is also present
POINTS_KEYWORDS = ["points", "xp", "credits", "积分", "포인트"]
CONVERSION_KEYWORDS = [
    "convert", "redeem", "swap to", "exchange for", "withdraw", "cash out",
    "兑换", "提现", "전환", "교환", "출금",
]

# Category (post must match one, unless it matched an airdrop keyword)
CATEGORY_KEYWORDS = [
    "fintech", "crypto", "wallet", "exchange", "remit", "remittance",
    "cross-border", "cross border", "usdt", "usdc", "bitcoin", "stablecoin",
    "defi", "web3", "virtual card", "neobank", "naira", "cash app", "p2p",
    "solana", "polymarket", "international transfer", "money transfer", "send money",
    "binance", "bybit", "okx", "bitget", "kucoin", "mexc", "gate.io", "bnb",
    "withdraw", "withdrawal", "withdrawn", "cash out",
    "sats", "satoshi", "lightning", "btc", "eth", "sol", "trx", "sui", "ton",
    "robinhood", "coinbase", "blockchain.com", "kraken", "trust wallet",
    # naira / nigeria (any app — names below are just extra hits, not a limit)
    "nigeria", "nigerian", "nigerians", "naija", "bank account", "to your bank",
    "₦", "ngn", "opay", "palmpay", "moniepoint", "kuda", "paga", "chipper",
    "fairmoney", "piggyvest", "cowrywise", "risevest", "geegpay", "raenest",
    "cleva", "airtime", "bank transfer",
    # remittance / money-transfer apps (transfer promo codes for UK/US senders)
    "ria", "ria money transfer", "sendwave", "lemfi", "remitly", "worldremit",
    "taptap send", "taptapsend", "western union", "xoom", "afriex", "moneygram",
    "paysend", "transfergo", "xe money transfer", "nala", "zepz", "boss money",
    "small world", "wise",

    # chinese
    "币", "钱包", "交易所", "链上", "加密", "web3",
    # korean
    "코인", "지갑", "거래소", "가상자산",
]

# ── FREE CREDIT THAT TURNS INTO CASH ──
# Apps that pay referral/signup rewards as in-app credit you can turn into
# withdrawable money — e.g. Phygitals: $1 per referral -> open a pack -> sell
# the card instantly for cash. True = alert on these (no deposit needed).
# False = skip anything pack / mystery-box based.
ALLOW_FREE_CHANCE_CREDIT = True


# ── EXCLUDE KEYWORDS (post is rejected if ANY of these appear) ──
# Betting/gambling and gift cards per explicit request, generic noise
# formats, plus wallet-drainer / scam tells.
EXCLUDE_KEYWORDS = [
    "bet", "betting", "casino", "gamble", "gambling", "gambler", "sportsbook",
    "wager", "odds", "parlay",
    "daily alpha", "giveaway list",
    "gift card", "giftcard", "gift-card",
    # scam tells
    "seed phrase", "recovery phrase", "private key", "drop your wallet",
    "drop your address", "guaranteed profit", "double your",
    "助记词", "私钥", "博彩", "菠菜", "付费推广",
    "시드 문구", "개인키", "도박",
]


# ── MINIMUM PAYOUT THRESHOLDS ──
MIN_NAIRA = 500
MIN_USD = 1        # also applies to USDT/USDC/"U"/美元/刀
MIN_KRW = 1500     # ~$1
# Bitcoin sats: roughly how many sats make $1. At ~$100K BTC it's ~1,000.
# Only used for the minimum-reward check — adjust if BTC moves a lot.
SATS_PER_USD = 1000


# ── SCAN FREQUENCY ──
# Informational only — actual frequency is the cron in
# .github/workflows/scan.yml (every 2 hours: "17 */2 * * *").
SCAN_FREQUENCY_HOURS = 2


# ── DEDUPE ──
# Posts already alerted on are stored here so you don't get repeat pings.
# One alert per campaign: a repost inside this many days is skipped. A new
# campaign from the same project still alerts.
PROJECT_DEDUPE_DAYS = 30
SEEN_POSTS_FILE = "seen_posts.json"
MAX_SEEN_POSTS_STORED = 20000  # oldest entries drop off after this many (~6 days at current volume)


# ── X (TWITTER) TOGGLE ──
# Set to True once TWITTERAPI_IO_KEY is set as a GitHub secret (see README).
X_ENABLED = True

# How many result pages (up to 20 tweets each) to read per query per run.
# The scanner only reads tweets posted since the last successful run, so most
# queries need 1 page. Busy queries used to lose everything past the first 20
# — that's how offers like the Blockchain.com $5 TRX bonus slipped through.
# Higher = fewer misses, more X data credits.
X_MAX_PAGES = 3

# ── ⚡ FAST LANE ──
# The workflow now runs every 30 minutes. Every 30 min: only the accounts below
# + your watched accounts are checked (cheap, few searches). Every ~2 hours:
# the full keyword sweep (all languages + Telegram channels) runs as before.
# Every post still goes through the same filters, AI check and dedupe.
# Offers Grok finds on X once a day (grok_feed.py). False = ignore them.
GROK_FEED_ENABLED = True

FULL_SWEEP_EVERY_MINUTES = 120

# Official accounts to watch in the fast lane. Use the exact X handle (no @).
# A wrong handle just returns nothing. Add the projects/apps you care about.
X_OFFICIAL_ACCOUNTS = [
    "binance", "Bybit_Official", "okx", "bitgetglobal", "kucoincom",
    "MEXC_Official", "coinbase", "krakenfx", "gate_io",
]

# Quest-platform campaigns (Galxe, Zealy, Layer3, TaskOn, Intract, QuestN...)
# are usually low-paying and saturated — rejected by the AI check.
# Set to False to allow them again.
SKIP_QUEST_PLATFORMS = True

# ── 🌙 QUIET HOURS ──
# No scanning (no X/AI spend, no alerts) between these hours, your local time.
# The first run after QUIET_END does a full catch-up sweep of everything posted
# overnight, so nothing is missed — it just arrives when you're awake.
# Set QUIET_HOURS_ENABLED = False to scan around the clock again.
QUIET_HOURS_ENABLED = True
QUIET_START = 23        # 11 pm
QUIET_END = 6           # 6 am
QUIET_TIMEZONE = "Africa/Lagos"

# ── 🔁 NEAR-MISS DIGEST ──
# Once a day you get a list of posts the AI ALMOST rejected (real-looking
# offers it wasn't sure about). Tap 🔁 to get any of them as a full alert.
# Type /nearmiss to get it early.
DIGEST_ENABLED = True
DIGEST_HOUR = 20        # 8 pm your local time (first run at/after this hour)

# ── NIGERIA ELIGIBILITY CHECK ──
# Every alert gets a line: NIGERIA ELIGIBILITY: YES / NO / UNCLEAR, with the
# reason (e.g. quoted from the platform's terms). Opportunities from anywhere
# in the world are still sent — this just tells you if Nigerians can join.
# HIDE_NOT_ELIGIBLE = True keeps offers Nigerians clearly can't join out of your
# alerts. They go to the evening near-miss digest instead, with the reason, so
# you can still tap Rescue. UK/US transfer promos are never hidden.
ELIGIBILITY_CHECK = True
HIDE_NOT_ELIGIBLE = True

# ── POSTS WAITING FOR THE AI CHECK ──
# When the AI check is down (credits empty, outage) posts that need checking
# wait here and are checked as soon as it's back, so nothing is lost.
HELD_MAX_POSTS = 200     # oldest drop off after this many
HELD_MAX_HOURS = 48      # older than this = probably over, dropped

# ── LINK SAFETY CHECK ──
# Every alert shows a 🛡️ line per link (✅ official/established, 🟡 very new,
# 🔴 lookalike or brand-new claim site). False = 🔴 alerts still come through
# with a 🚨 warning so you decide. True = 🔴 alerts are dropped entirely.
BLOCK_DANGER = False


# ── REMITTANCE TRANSFER PROMOS (UK / US senders) ──
# Promo codes, referral codes and first-transfer bonuses on money-transfer apps
# (Ria, WorldRemit, LemFi, Taptap Send, Xe ...) that UK or US senders can use:
# "send £30, they receive £50". Not withdrawable cash, so they're the one
# exception to the Nigeria rule — they alert even if Nigerians can't sign up.
# Alerts are labelled "TRANSFER PROMO (UK/US)". Same rules as everything else:
# one alert per offer, no same-day reshare.
REMIT_PROMOS_ENABLED = True

# Besides X/Telegram posts, the apps' own promo pages are read directly every
# few hours. The AI only runs when a page's offer text changes, so it's cheap.
# A page that can't be read is just skipped (shown in /promos).
REMIT_CHECK_EVERY_HOURS = 6
# Fee-free / better-rate offers have no cash value — False = only alert offers
# that knock money off or add money (£X off, $X bonus, credit, voucher, top-up).
REMIT_INCLUDE_FEE_WAIVERS = False
# Some sites (Ria, deals sites) refuse GitHub's servers (HTTP 403), so their
# pages show as "couldn't read" in /promos. True = read those pages once more
# through r.jina.ai, a free public page reader (it only sees the page URL).
# Off until you decide to turn it on.
REMIT_READER_FALLBACK = False

# "official" = the app's own site. "deal site" = a third-party offers site,
# shown as such in the alert (less reliable — check in the app).
REMIT_PROMO_PAGES = [
    {"app": "Ria", "region": "US", "kind": "official", "url": "https://www.riamoneytransfer.com/en-us/promo/"},
    {"app": "Ria", "region": "UK", "kind": "official", "url": "https://www.riamoneytransfer.com/en-gb/promo/"},
    {"app": "WorldRemit", "region": "UK", "kind": "official", "url": "https://www.worldremit.com/en/promo-codes"},
    {"app": "WorldRemit", "region": "US", "kind": "official", "url": "https://www.worldremit.com/en-us/faq/refer-a-friend"},
    {"app": "WorldRemit", "region": "UK", "kind": "official", "url": "https://www.worldremit.com/en-gb/faq/refer-a-friend"},
    {"app": "Xe", "region": "UK/US", "kind": "official", "url": "https://www.xe.com/en-gb/promo/"},
    {"app": "LemFi", "region": "US", "kind": "official", "url": "https://lemfi.com/en-us/promotions"},
    {"app": "BOSS Money", "region": "US", "kind": "official", "url": "https://www.bossmoney.com/en-us/blog/boss-money-promo-codes"},
    {"app": "Taptap Send", "region": "UK", "kind": "deal site", "url": "https://www.finder.com/uk/international-money-transfers/taptap-send-promo-codes"},
]

# ── AI SPENDING LIMIT ──
# The most the Claude AI check may cost. At a limit the AI rests, posts wait
# (HELD_MAX_HOURS) and you get one message. Nothing is alerted unchecked.
AI_MONTHLY_LIMIT_USD = 2.50
AI_DAILY_LIMIT_USD = 0.25    # stops one wild day from eating the month
