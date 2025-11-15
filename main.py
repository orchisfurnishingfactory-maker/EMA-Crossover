import os
import time
import requests
import pandas as pd
from datetime import datetime

# --- Configuration (values read from environment variables) ---
BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = os.getenv("CHAT_ID")

# Symbols and intervals requested by user
SYMBOLS = ["BTCUSDT", "SOLUSDT", "ETHUSDT", "XRPUSDT"]
INTERVALS = ["5m", "15m"]

# How many klines to fetch (must be >= 20 for EMA20 to be meaningful)
KLINE_LIMIT = 80

# Time between full cycles (seconds)
CYCLE_SLEEP = 20

# Simple retry/backoff settings for HTTP requests
HTTP_RETRIES = 3
HTTP_BACKOFF = 2  # seconds

# Validate environment
if not BOT_TOKEN or not CHAT_ID:
    raise SystemExit("ERROR: BOT_TOKEN and CHAT_ID must be set as environment variables.")

def now_ts():
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")

def safe_get(url, params=None, retries=HTTP_RETRIES):
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(url, params=params, timeout=10)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            print(f"[{now_ts()}] HTTP error (attempt {attempt}/{retries}): {e}")
            if attempt < retries:
                time.sleep(HTTP_BACKOFF * attempt)
    return None

def send_telegram(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": CHAT_ID, "text": message, "parse_mode": "Markdown"}
    try:
        r = requests.post(url, data=payload, timeout=10)
        if r.status_code != 200:
            print(f"[{now_ts()}] Telegram API error: {r.status_code} - {r.text}")
    except Exception as e:
        print(f"[{now_ts()}] Failed to send Telegram message: {e}")

def get_klines(symbol, interval, limit=KLINE_LIMIT):
    url = "https://api.binance.com/api/v3/klines"
    params = {"symbol": symbol, "interval": interval, "limit": limit}
    data = safe_get(url, params=params)
    if not data:
        return None
    try:
        df = pd.DataFrame(data)
        df = df[[0,4]]
        df.columns = ["time","close"]
        df["close"] = df["close"].astype(float)
        return df
    except Exception as e:
        print(f"[{now_ts()}] Error parsing klines for {symbol} {interval}: {e}")
        return None

def format_msg(symbol, interval, side, price):
    emoji = "🚀" if side == "BULL" else "🔻"
    return f"{emoji} *{side} EMA 9/20 CROSS*\n{symbol} ({interval})\nPrice: {price:.6f}\nTime: {now_ts()}"

def calculate_and_check(df, key, last_state_map):
    # Expects df with 'close' column
    df["EMA9"] = df["close"].ewm(span=9, adjust=False).mean()
    df["EMA20"] = df["close"].ewm(span=20, adjust=False).mean()
    ema9 = df["EMA9"].iloc[-1]
    ema20 = df["EMA20"].iloc[-1]
    close = df["close"].iloc[-1]
    prev = last_state_map.get(key)

    if ema9 > ema20 and prev != "BULL":
        last_state_map[key] = "BULL"
        return "BULL", close
    elif ema9 < ema20 and prev != "BEAR":
        last_state_map[key] = "BEAR"
        return "BEAR", close
    return None, None

def main_loop():
    print(f"[{now_ts()}] EMA crossover bot started. Monitoring: {', '.join(SYMBOLS)} on {', '.join(INTERVALS)}")
    last_state = {}

    while True:
        for symbol in SYMBOLS:
            for interval in INTERVALS:
                key = f"{symbol}_{interval}"
                try:
                    df = get_klines(symbol, interval)
                    if df is None or df.empty:
                        print(f"[{now_ts()}] No data for {symbol} {interval}, skipping.")
                        continue

                    side, price = calculate_and_check(df, key, last_state)
                    if side:
                        # Prepare and send message
                        msg = format_msg(symbol, interval, side, price)
                        send_telegram(msg)
                        print(f"[{now_ts()}] Alert sent: {key} -> {side} at {price}")
                except Exception as e:
                    print(f"[{now_ts()}] Unexpected error for {symbol} {interval}: {e}")
        time.sleep(CYCLE_SLEEP)

if __name__ == "__main__":
    try:
        main_loop()
    except KeyboardInterrupt:
        print("Bot stopped by user.")
    except Exception as e:
        print(f"Fatal error: {e}")
