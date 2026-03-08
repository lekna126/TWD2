import os
from dotenv import load_dotenv

load_dotenv()

# Twitter API
TWITTERAPI_IO_KEY = os.getenv("TWITTERAPI_IO_KEY", "")
TWITTER_API_BASE = "https://api.twitterapi.io/twitter"

# Telegram
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = int(os.getenv("TELEGRAM_CHAT_ID", "0"))

# Database
DATABASE_PATH = os.getenv("DATABASE_PATH", "./data/automation.db")

# Server
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))

# AI Classifier
MIN_CONFIDENCE_THRESHOLD = 0.5
LEARNING_RATE = 0.1

# Polling
POLL_INTERVAL_SECONDS = int(os.getenv("POLL_INTERVAL_SECONDS", "300"))

# ── Default keywords seeded into DB on first run ──────────────────────────────
# These power both the rule-based fallback AND the AI feature extraction.
# Users can add/remove keywords at any time via the dashboard.

COMPLAINT_KEYWORDS = [
    # Transaction failures
    "transaction failed", "tx failed", "transfer failed", "payment failed",
    "transaction stuck", "tx stuck", "stuck transaction", "pending forever",
    "transaction pending", "stuck pending", "not confirmed", "unconfirmed",
    "funds not received", "didn't receive", "haven't received", "not arrived",
    "deposit missing", "deposit not showing", "withdrawal failed",
    "withdrawal stuck", "withdrawal pending", "can't withdraw",
    "unable to withdraw",

    # Balance / token issues
    "tokens missing", "balance wrong", "balance incorrect", "wrong balance",
    "balance not showing", "tokens disappeared", "missing tokens",
    "funds missing", "funds disappeared", "lost tokens",

    # Wallet / connection issues
    "wallet not connecting", "can't connect wallet", "wallet error",
    "metamask error", "wallet disconnected", "wrong network", "network error",
    "can't switch network", "rpc error", "connection failed",

    # Access issues
    "can't login", "can't access", "locked out", "account locked",
    "can't send", "unable to send", "transaction rejected",

    # App / platform issues
    "not working", "doesn't work", "broken", "error", "issue", "problem",
    "bug", "fail", "failed", "crash", "down", "outage", "stuck",
    "slow", "wrong", "keeps failing", "keeps crashing", "won't load",
    "not loading", "glitch", "freezing",

    # Crypto-specific red flags
    "rug", "rug pull", "scam", "exploit", "drained", "empty",
    "got scammed", "got rugged",
]

QUESTION_KEYWORDS = [
    # How-to questions
    "how do i", "how to", "how can i", "how do you", "how does",
    "can someone explain", "can anyone explain", "can you explain",
    "steps to", "tutorial", "guide", "instructions",

    # What / when / where / why
    "what is", "what are", "what's", "what does", "what happened",
    "when will", "when does", "when is", "when can",
    "where can", "where do i", "where is",
    "why is", "why isn't", "why can't", "why does", "why am i",

    # Process questions
    "how long", "how much", "what's the fee", "what fee", "gas fee",
    "slippage", "minimum deposit", "max deposit", "minimum amount",
    "what's the minimum", "how many confirmations", "confirmations needed",
    "apy", "apr", "staking rewards", "how to stake", "how to unstake",
    "how to bridge", "how to swap", "how to buy", "how to sell",

    # Support / help
    "need help", "help me", "can someone help", "anyone help",
    "confused about", "don't understand", "not sure how",
    "new to", "first time", "never done this", "beginner",
    "is it possible", "is there a way",

    # General
    "help", "question", "wondering", "curious", "?",
]

URGENT_KEYWORDS = [
    # Financial loss
    "lost funds", "lost my funds", "lost my money", "funds gone",
    "money gone", "lost everything", "all my funds", "all gone",
    "funds drained", "wallet drained", "account drained",

    # Security incidents
    "hacked", "hack", "got hacked", "been hacked",
    "stolen", "funds stolen", "tokens stolen",
    "phishing", "compromised", "unauthorized transaction",
    "didn't authorize", "i didn't do this", "wasn't me",
    "someone accessed", "unknown transaction",

    # Urgency signals
    "urgent", "emergency", "asap", "immediately", "right now",
    "critical", "help!", "sos", "please help", "desperately",
    "need help now", "losing money", "money at risk",
    "please respond", "anyone there",
]

POSITIVE_KEYWORDS = [
    # Unambiguous praise (multiple words — less likely to appear in complaints)
    "great job", "great work", "good job", "well done", "nice work",
    "keep it up", "you guys are great", "love the team",
    "amazing project", "great project", "awesome project",
    "best project", "best team", "great team",
    "love this project", "love this platform", "love this app",

    # Strong positive sentiment — unlikely to precede a complaint
    "absolutely love", "truly amazing", "so amazing", "so awesome",
    "fantastic project", "incredible project", "outstanding team",
    "best wallet", "best protocol", "best exchange",

    # Crypto bullish slang — clearly not support requests
    "bullish", "to the moon", "mooning", "lfg", "wagmi",
    "ngmi", "diamond hands", "hodl", "hodling",
    "not selling", "buying more", "bought more", "added more",
    "stacking sats", "accumulating",
]
