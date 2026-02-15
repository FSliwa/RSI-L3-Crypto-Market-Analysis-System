from supabase import create_client
import os
from dotenv import load_dotenv
from datetime import datetime, timezone, timedelta
import requests

load_dotenv()
supabase = create_client(os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY"))

# Pobierz sygnały z confidence >= 60
result = supabase.table("rsi_l3_signals").select("*").not_.is_("entry_price", "null").gte("confidence_score", 60).order("signal_time", desc=True).execute()
signals = result.data

print(f"Analizuję {len(signals)} sygnałów z confidence >= 60...")

stats = {
    "BTC": {"wins": 0, "losses": 0, "pending": 0, "pnl": 0.0, "long_w": 0, "long_l": 0, "short_w": 0, "short_l": 0},
    "ETH": {"wins": 0, "losses": 0, "pending": 0, "pnl": 0.0, "long_w": 0, "long_l": 0, "short_w": 0, "short_l": 0},
}

confidence_buckets = {"60-70": {"w": 0, "l": 0}, "70-80": {"w": 0, "l": 0}, "80+": {"w": 0, "l": 0}}

def analyze_signal(signal):
    entry = signal.get("entry_price")
    sl = signal.get("stop_loss_price")
    tp = signal.get("take_profit_price")
    direction = signal.get("direction")
    pair = signal.get("pair", "").replace("USDT", "")
    signal_time_str = signal.get("signal_time")
    confidence = signal.get("confidence_score", 0)
    
    if not all([entry, sl, tp, direction, signal_time_str]):
        return None, None, pair, direction, confidence
    
    try:
        if signal_time_str.endswith("Z"):
            signal_time = datetime.fromisoformat(signal_time_str.replace("Z", "+00:00"))
        elif "+" in signal_time_str:
            signal_time = datetime.fromisoformat(signal_time_str)
        else:
            signal_time = datetime.fromisoformat(signal_time_str).replace(tzinfo=timezone.utc)
    except:
        return None, None, pair, direction, confidence
    
    now = datetime.now(timezone.utc)
    if now - signal_time < timedelta(minutes=30):
        return "pending", None, pair, direction, confidence
    
    # Fetch klines
    symbol = pair + "USDT" if not pair.endswith("USDT") else pair
    end_time = min(signal_time + timedelta(hours=24), now)
    
    url = "https://api.binance.com/api/v3/klines"
    params = {
        "symbol": symbol,
        "interval": "1m",
        "startTime": int(signal_time.timestamp() * 1000),
        "endTime": int(end_time.timestamp() * 1000),
        "limit": 1000
    }
    
    try:
        resp = requests.get(url, params=params, timeout=10)
        klines = resp.json() if resp.status_code == 200 else []
    except:
        return None, None, pair, direction, confidence
    
    if not klines or isinstance(klines, dict):
        return None, None, pair, direction, confidence
    
    for kline in klines:
        high = float(kline[2])
        low = float(kline[3])
        
        if direction in ["long", "buy"]:
            if low <= sl:
                pnl = ((sl - entry) / entry) * 100
                return "loss", pnl, pair, direction, confidence
            if high >= tp:
                pnl = ((tp - entry) / entry) * 100
                return "win", pnl, pair, direction, confidence
        else:
            if high >= sl:
                pnl = ((entry - sl) / entry) * 100
                return "loss", pnl, pair, direction, confidence
            if low <= tp:
                pnl = ((entry - tp) / entry) * 100
                return "win", pnl, pair, direction, confidence
    
    return "pending", None, pair, direction, confidence

count = 0
for signal in signals[:200]:  # Limit do 200
    result_type, pnl, pair, direction, confidence = analyze_signal(signal)
    if pair not in ["BTC", "ETH"]:
        pair = "BTC" if "BTC" in signal.get("pair", "") else "ETH"
    
    if result_type == "win":
        stats[pair]["wins"] += 1
        stats[pair]["pnl"] += pnl or 0
        if direction in ["long", "buy"]:
            stats[pair]["long_w"] += 1
        else:
            stats[pair]["short_w"] += 1
        # Confidence buckets
        if confidence >= 80:
            confidence_buckets["80+"]["w"] += 1
        elif confidence >= 70:
            confidence_buckets["70-80"]["w"] += 1
        else:
            confidence_buckets["60-70"]["w"] += 1
    elif result_type == "loss":
        stats[pair]["losses"] += 1
        stats[pair]["pnl"] += pnl or 0
        if direction in ["long", "buy"]:
            stats[pair]["long_l"] += 1
        else:
            stats[pair]["short_l"] += 1
        # Confidence buckets
        if confidence >= 80:
            confidence_buckets["80+"]["l"] += 1
        elif confidence >= 70:
            confidence_buckets["70-80"]["l"] += 1
        else:
            confidence_buckets["60-70"]["l"] += 1
    elif result_type == "pending":
        stats[pair]["pending"] += 1
    
    count += 1
    if count % 50 == 0:
        print(f"Progress: {count}/200")

print("\n" + "="*55)
print("    WIN RATE ANALYSIS - RSI L3 (confidence >= 60)")
print("="*55)

for pair in ["BTC", "ETH"]:
    s = stats[pair]
    total = s["wins"] + s["losses"]
    wr = (s["wins"] / total * 100) if total > 0 else 0
    long_total = s["long_w"] + s["long_l"]
    short_total = s["short_w"] + s["short_l"]
    long_wr = (s["long_w"] / long_total * 100) if long_total > 0 else 0
    short_wr = (s["short_w"] / short_total * 100) if short_total > 0 else 0
    
    print(f"\n📊 {pair}:")
    print(f"   Wins: {s['wins']}, Losses: {s['losses']}, Pending: {s['pending']}")
    print(f"   ✅ Win Rate: {wr:.1f}%")
    print(f"   💰 Total PnL: {s['pnl']:.2f}%")
    print(f"   📈 LONG Win Rate: {long_wr:.1f}% ({s['long_w']}/{long_total})")
    print(f"   📉 SHORT Win Rate: {short_wr:.1f}% ({s['short_w']}/{short_total})")

# ALL
all_wins = stats["BTC"]["wins"] + stats["ETH"]["wins"]
all_losses = stats["BTC"]["losses"] + stats["ETH"]["losses"]
all_pending = stats["BTC"]["pending"] + stats["ETH"]["pending"]
all_pnl = stats["BTC"]["pnl"] + stats["ETH"]["pnl"]
all_total = all_wins + all_losses
all_wr = (all_wins / all_total * 100) if all_total > 0 else 0

# LONG/SHORT overall
all_long_w = stats["BTC"]["long_w"] + stats["ETH"]["long_w"]
all_long_l = stats["BTC"]["long_l"] + stats["ETH"]["long_l"]
all_short_w = stats["BTC"]["short_w"] + stats["ETH"]["short_w"]
all_short_l = stats["BTC"]["short_l"] + stats["ETH"]["short_l"]
all_long_total = all_long_w + all_long_l
all_short_total = all_short_w + all_short_l
all_long_wr = (all_long_w / all_long_total * 100) if all_long_total > 0 else 0
all_short_wr = (all_short_w / all_short_total * 100) if all_short_total > 0 else 0

print(f"\n🔥 RAZEM:")
print(f"   Wins: {all_wins}, Losses: {all_losses}, Pending: {all_pending}")
print(f"   ✅ Win Rate: {all_wr:.1f}%")
print(f"   💰 Total PnL: {all_pnl:.2f}%")
print(f"   📈 LONG Win Rate: {all_long_wr:.1f}% ({all_long_w}/{all_long_total})")
print(f"   📉 SHORT Win Rate: {all_short_wr:.1f}% ({all_short_w}/{all_short_total})")

print("\n" + "-"*55)
print("📊 Win Rate by Confidence Score:")
for bucket, data in confidence_buckets.items():
    total_b = data["w"] + data["l"]
    wr_b = (data["w"] / total_b * 100) if total_b > 0 else 0
    print(f"   {bucket}: {wr_b:.1f}% ({data['w']}/{total_b})")
print("="*55)
