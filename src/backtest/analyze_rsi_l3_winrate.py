#!/usr/bin/env python3
"""
RSI L3 Win Rate Analyzer
Analyzes signals from Supabase and calculates real win rate using Binance historical data.
"""

import os
import requests
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

headers = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}"
}

def get_klines(symbol, start_time, hours=24):
    """Fetch klines from Binance"""
    if not symbol.endswith("USDT"):
        symbol = symbol + "USDT"
    
    start_ms = int(start_time.timestamp() * 1000)
    end_ms = int((start_time + timedelta(hours=hours)).timestamp() * 1000)
    
    url = "https://api.binance.com/api/v3/klines"
    params = {
        "symbol": symbol,
        "interval": "5m",
        "startTime": start_ms,
        "endTime": end_ms,
        "limit": 500
    }
    
    try:
        r = requests.get(url, params=params, timeout=10)
        if r.status_code == 200:
            return r.json()
    except:
        pass
    return []


def analyze_signals():
    """Main analysis function"""
    url = f"{SUPABASE_URL}/rest/v1/rsi_l3_signals"
    params = {
        "select": "id,pair,direction,entry_price,stop_loss_price,take_profit_price,signal_time,rsi_value,confidence_score",
        "order": "signal_time.desc",
        "limit": "500"
    }

    r = requests.get(url, headers=headers, params=params, timeout=30)
    signals = r.json()

    print(f"Analyzing {len(signals)} signals with Binance data...")

    wins = losses = pending = errors = 0
    pnl_wins = []
    pnl_losses = []
    by_direction = {"long": {"w": 0, "l": 0}, "short": {"w": 0, "l": 0}, "sell": {"w": 0, "l": 0}, "buy": {"w": 0, "l": 0}}
    by_pair = {}

    for i, s in enumerate(signals[:200]):
        pair = s.get("pair", "")
        direction = s.get("direction")
        entry = s.get("entry_price")
        sl = s.get("stop_loss_price")
        tp = s.get("take_profit_price")
        sig_time = s.get("signal_time")
        
        if not all([entry, sl, tp, direction, sig_time]):
            errors += 1
            continue
        
        try:
            if "+" in sig_time or "Z" in sig_time:
                sig_dt = datetime.fromisoformat(sig_time.replace("Z", "+00:00"))
            else:
                sig_dt = datetime.fromisoformat(sig_time).replace(tzinfo=timezone.utc)
        except:
            errors += 1
            continue
        
        now = datetime.now(timezone.utc)
        if now - sig_dt < timedelta(hours=2):
            pending += 1
            continue
        
        klines = get_klines(pair, sig_dt, hours=24)
        
        if not klines:
            errors += 1
            continue
        
        result = None
        for k in klines:
            high = float(k[2])
            low = float(k[3])
            
            if direction == "long":
                if low <= sl:
                    result = "loss"
                    pnl = ((sl - entry) / entry) * 100
                    pnl_losses.append(pnl)
                    break
                if high >= tp:
                    result = "win"
                    pnl = ((tp - entry) / entry) * 100
                    pnl_wins.append(pnl)
                    break
            else:
                if high >= sl:
                    result = "loss"
                    pnl = ((entry - sl) / entry) * 100
                    pnl_losses.append(pnl)
                    break
                if low <= tp:
                    result = "win"
                    pnl = ((entry - tp) / entry) * 100
                    pnl_wins.append(pnl)
                    break
        
        if result == "win":
            wins += 1
            by_direction[direction]["w"] += 1
            if pair not in by_pair:
                by_pair[pair] = {"w": 0, "l": 0}
            by_pair[pair]["w"] += 1
        elif result == "loss":
            losses += 1
            by_direction[direction]["l"] += 1
            if pair not in by_pair:
                by_pair[pair] = {"w": 0, "l": 0}
            by_pair[pair]["l"] += 1
        else:
            pending += 1
        
        if (i+1) % 50 == 0:
            print(f"Processed {i+1}/200...")

    closed = wins + losses

    print()
    print("=" * 60)
    print("📊 RSI L3 WIN RATE ANALYSIS")
    print("=" * 60)
    print()
    print(f"✅ Wins:    {wins}")
    print(f"❌ Losses:  {losses}")
    print(f"⏳ Pending: {pending}")
    print(f"⚠️  Errors:  {errors}")
    print()

    if closed > 0:
        wr = (wins / closed) * 100
        print(f"🎯 WIN RATE: {wr:.1f}% ({wins}/{closed} closed)")
        
        if pnl_wins:
            avg_win = sum(pnl_wins) / len(pnl_wins)
            print(f"📈 Avg Win:  +{avg_win:.2f}%")
        if pnl_losses:
            avg_loss = sum(pnl_losses) / len(pnl_losses)
            print(f"📉 Avg Loss: {avg_loss:.2f}%")
        
        total_pnl = sum(pnl_wins) + sum(pnl_losses)
        print(f"💰 Total PnL: {total_pnl:+.2f}%")
        
        if pnl_wins and pnl_losses:
            rr = abs(avg_win / avg_loss) if avg_loss != 0 else 0
            print(f"⚖️  Risk/Reward: 1:{rr:.2f}")
            exp = (wr/100 * avg_win) + ((100-wr)/100 * avg_loss)
            print(f"📊 Expectancy: {exp:+.2f}% per trade")
        
        print()
        print("By Direction:")
        for d in ["long", "short", "buy", "sell"]:
            dc = by_direction[d]["w"] + by_direction[d]["l"]
            if dc > 0:
                dwr = (by_direction[d]["w"] / dc) * 100
                print(f"  {d.upper()}: {dwr:.1f}% ({by_direction[d]['w']}/{dc})")
        
        print()
        print("By Pair (min 3 trades):")
        for p, stats in sorted(by_pair.items(), key=lambda x: -(x[1]["w"]+x[1]["l"])):
            pc = stats["w"] + stats["l"]
            if pc >= 3:
                pwr = (stats["w"] / pc) * 100
                print(f"  {p}: {pwr:.1f}% ({stats['w']}/{pc})")
    else:
        print("No closed trades to analyze")


if __name__ == "__main__":
    analyze_signals()
