#!/usr/bin/env python3
"""
ASE Fund Signal Backtesting Program
====================================
Runs every hour via cron to analyze last 5000 signals.
Calculates win rate and saves to text file.

Usage:
    python backtest_signals.py

Cron (every hour):
    0 * * * * cd ~/titan-v4-ase-fund && source .venv/bin/activate && python backtest_signals.py
"""

import os
import sys
import requests
import time
from datetime import datetime, timezone, timedelta
from collections import defaultdict
import json
from dotenv import load_dotenv

# Load environment - use absolute path
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(SCRIPT_DIR, '.env'))

SUPABASE_URL = os.getenv('SUPABASE_URL')
SUPABASE_KEY = os.getenv('SUPABASE_SERVICE_ROLE_KEY')
OUTPUT_FILE = os.path.join(SCRIPT_DIR, 'backtest_results.txt')


def fetch_signals(limit: int = 5000) -> list:
    """
    Fetch last N signals from Supabase.
    """
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("ERROR: Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY")
        return []
    
    headers = {
        'apikey': SUPABASE_KEY,
        'Authorization': f'Bearer {SUPABASE_KEY}',
        'Prefer': 'count=exact'
    }
    
    # Fetch signals with all needed fields from TITAN V3 ASE Fund table
    url = f"{SUPABASE_URL}/rest/v1/trading_signals_ase_investment_funds"
    params = {
        'select': 'id,symbol,signal_type,entry_price,take_profit_price,stop_loss_price,confidence_score,created_at,close_reason,realized_pnl_pct,closed_at,is_closed,leverage_used',
        'order': 'created_at.desc',
        'limit': str(limit)
    }
    
    print(f"📡 Connecting to Supabase: {url}...")
    
    try:
        response = requests.get(url, headers=headers, params=params, timeout=60.0)
        
        if response.status_code in [200, 206]:  # 206 = Partial Content (valid)
            signals = response.json()
            total_count = response.headers.get('content-range', f'0-{len(signals)}/{len(signals)}')
            print(f"✅ Fetched {len(signals)} signals (Total in DB: {total_count})")
            return signals
        else:
            print(f"❌ Error fetching signals: {response.status_code} - {response.text[:200]}")
            return []
    except Exception as e:
        print(f"❌ Exception fetching signals: {e}")
        return []


# Global cache for klines
KLINES_CACHE = {}


def fetch_historical_klines(symbol: str, start_time: datetime, end_time: datetime = None) -> list:
    """
    Fetch historical OHLC klines from Binance with caching.
    
    Returns list of candles: [open_time, open, high, low, close, volume, ...]
    Uses 1-minute candles for precise TP/SL hit detection.
    """
    global KLINES_CACHE
    
    if end_time is None:
        end_time = datetime.now(timezone.utc)
    
    # Create cache key based on symbol and day
    cache_day = start_time.strftime('%Y-%m-%d')
    cache_key = f"{symbol}_{cache_day}"
    
    # Check cache first
    if cache_key in KLINES_CACHE:
        cached = KLINES_CACHE[cache_key]
        start_ms = int(start_time.timestamp() * 1000)
        # Return klines from our start time onwards
        return [k for k in cached if k[0] >= start_ms]
    
    # Convert to milliseconds
    start_ms = int(start_time.timestamp() * 1000)
    end_ms = int(end_time.timestamp() * 1000)
    
    # Max 1000 candles per request (1000 minutes = ~16.6 hours)
    # For longer periods, we need multiple requests
    all_klines = []
    current_start = start_ms
    
    binance_symbol = f"{symbol}USDT" if not symbol.endswith('USDT') else symbol
    
    retry_count = 0
    max_retries = 3
    
    try:
        while current_start < end_ms:
            url = 'https://api.binance.com/api/v3/klines'
            params = {
                'symbol': binance_symbol,
                'interval': '1m',  # 1-minute candles for precision
                'startTime': current_start,
                'endTime': end_ms,
                'limit': 1000
            }
            
            try:
                response = requests.get(url, params=params, timeout=10.0)
                
                if response.status_code == 200:
                    klines = response.json()
                    if not klines:
                        break
                    all_klines.extend(klines)
                    # Move to next batch
                    current_start = klines[-1][0] + 60000  # +1 minute in ms
                    retry_count = 0 # Reset retries on success
                elif response.status_code == 429:
                    print("⚠️ Binance Rate Limit Hit. Sleeping 2s...")
                    time.sleep(2)
                    continue
                else:
                    print(f"⚠️ Binance API Error {response.status_code}: {response.text}")
                    break
            except requests.exceptions.ConnectionError as ce:
                retry_count += 1
                if retry_count > max_retries:
                    print(f"❌ Detailed Connection Error for {symbol}: {ce}")
                    break
                time.sleep(1)
                continue
            except Exception as req_err:
                print(f"⚠️ Request Error: {req_err}")
                break
                
            # Limit to 7 days max (10080 candles)
            if len(all_klines) >= 10080:
                break
                
    except Exception as e:
        print(f"⚠️ Error in fetch loop for {symbol}: {e}")
    
    # Cache the results for this symbol/day
    if all_klines:
        KLINES_CACHE[cache_key] = all_klines
    
    return all_klines


def check_tp_sl_hit(klines: list, entry_price: float, tp_price: float, sl_price: float, direction: str) -> dict:
    """
    Check if TP or SL was hit first by iterating through historical candles.
    
    For LONG: TP hit when high >= tp_price, SL hit when low <= sl_price
    For SHORT: TP hit when low <= tp_price, SL hit when high >= sl_price
    
    Returns: {'outcome': 'WIN'/'LOSS'/'OPEN', 'hit_price': float, 'hit_time': datetime}
    """
    if not klines or not entry_price or entry_price <= 0:
        return {'outcome': 'UNKNOWN', 'hit_price': None, 'hit_time': None}
    
    for candle in klines:
        # candle format: [open_time, open, high, low, close, volume, close_time, ...]
        open_time = datetime.fromtimestamp(candle[0] / 1000, tz=timezone.utc)
        high = float(candle[2])
        low = float(candle[3])
        
        if direction == 'LONG':
            # For LONG: price going up = win, price going down = loss
            # Check SL first (if both hit in same candle, SL is more conservative)
            if sl_price and sl_price > 0 and low <= sl_price:
                pnl = ((sl_price - entry_price) / entry_price) * 100
                return {
                    'outcome': 'LOSS',
                    'hit_price': sl_price,
                    'hit_time': open_time,
                    'pnl': pnl
                }
            if tp_price and tp_price > 0 and high >= tp_price:
                pnl = ((tp_price - entry_price) / entry_price) * 100
                return {
                    'outcome': 'WIN',
                    'hit_price': tp_price,
                    'hit_time': open_time,
                    'pnl': pnl
                }
                
        elif direction == 'SHORT':
            # For SHORT: price going down = win, price going up = loss
            # Check SL first (if both hit in same candle, SL is more conservative)
            if sl_price and sl_price > 0 and high >= sl_price:
                pnl = ((entry_price - sl_price) / entry_price) * 100
                return {
                    'outcome': 'LOSS',
                    'hit_price': sl_price,
                    'hit_time': open_time,
                    'pnl': pnl
                }
            if tp_price and tp_price > 0 and low <= tp_price:
                pnl = ((entry_price - tp_price) / entry_price) * 100
                return {
                    'outcome': 'WIN',
                    'hit_price': tp_price,
                    'hit_time': open_time,
                    'pnl': pnl
                }
    
    # Neither TP nor SL hit yet - calculate current unrealized PnL
    if klines:
        last_close = float(klines[-1][4])
        if direction == 'LONG':
            pnl = ((last_close - entry_price) / entry_price) * 100
        else:
            pnl = ((entry_price - last_close) / entry_price) * 100
        return {
            'outcome': 'OPEN',
            'hit_price': last_close,
            'hit_time': None,
            'pnl': pnl
        }
    
    return {'outcome': 'UNKNOWN', 'hit_price': None, 'hit_time': None, 'pnl': 0}


def fetch_current_prices(symbols: list) -> dict:
    """
    Fetch current prices for symbols from Binance.
    (Kept for fallback, but historical check is now preferred)
    """
    prices = {}
    
    try:
        response = requests.get(
            'https://api.binance.com/api/v3/ticker/price',
            timeout=30.0
        )
        
        if response.status_code == 200:
            data = response.json()
            for item in data:
                symbol = item['symbol'].replace('USDT', '')
                if symbol in symbols:
                    prices[symbol] = float(item['price'])
    except Exception as e:
        print(f"⚠️ Error fetching prices: {e}")
    
    return prices


def calculate_signal_outcome(signal: dict, current_price: float = None, use_historical: bool = True) -> dict:
    """
    Calculate if signal hit TP, SL, or is still open.
    
    NEW: Uses historical klines to check if TP/SL was hit FIRST.
    """
    signal_type = signal.get('signal_type', '').upper()
    entry_price = signal.get('entry_price', 0) or 0
    target_price = signal.get('take_profit_price', 0) or 0
    stop_loss = signal.get('stop_loss_price', 0) or 0
    close_reason = signal.get('close_reason')
    pnl_percent = signal.get('realized_pnl_pct')
    is_closed = signal.get('is_closed', False)
    
    # Determine direction from signal_type (handle both 'buy'/'BUY'/'LONG' etc)
    signal_type_upper = signal_type.upper()
    if 'LONG' in signal_type_upper:
        direction = 'LONG'
    elif 'SHORT' in signal_type_upper:
        direction = 'SHORT'
    elif 'BUY' in signal_type_upper:
        direction = 'LONG'
    elif 'SELL' in signal_type_upper:
        direction = 'SHORT'
    elif 'HOLD' in signal_type_upper:
        # HOLD signals should not be backtested as trades
        return {'outcome': 'HOLD', 'pnl': 0, 'direction': 'HOLD'}
    else:
        direction = 'UNKNOWN'
    
    # If already closed with outcome
    if is_closed and close_reason:
        close_upper = close_reason.upper()
        if any(w in close_upper for w in ['WIN', 'TP', 'PROFIT', 'TARGET']):
            return {'outcome': 'WIN', 'pnl': pnl_percent or 0, 'direction': direction}
        elif any(w in close_upper for w in ['LOSS', 'SL', 'STOP', 'LIQUIDAT']):
            return {'outcome': 'LOSS', 'pnl': pnl_percent or 0, 'direction': direction}
        elif any(w in close_upper for w in ['BREAK', 'BE', 'NEUTRAL']):
            return {'outcome': 'BREAKEVEN', 'pnl': 0, 'direction': direction}
    
    # If we have realized PnL, use it
    if pnl_percent is not None and is_closed:
        if pnl_percent > 0.1:
            return {'outcome': 'WIN', 'pnl': pnl_percent, 'direction': direction}
        elif pnl_percent < -0.1:
            return {'outcome': 'LOSS', 'pnl': pnl_percent, 'direction': direction}
        else:
            return {'outcome': 'BREAKEVEN', 'pnl': pnl_percent, 'direction': direction}
    
    # NEW: Use historical klines to check TP/SL hit order
    if use_historical and entry_price and entry_price > 0 and direction != 'UNKNOWN':
        created_at = signal.get('created_at')
        if created_at:
            # Parse signal creation time
            if isinstance(created_at, str):
                # Handle ISO format with or without timezone
                try:
                    if '+' in created_at or 'Z' in created_at:
                        entry_time = datetime.fromisoformat(created_at.replace('Z', '+00:00'))
                    else:
                        entry_time = datetime.fromisoformat(created_at).replace(tzinfo=timezone.utc)
                except:
                    entry_time = datetime.now(timezone.utc) - timedelta(hours=1)
            else:
                entry_time = created_at
            
            symbol = signal.get('symbol', '').replace('/USDT', '').replace('USDT', '')
            
            # Fetch historical klines from entry time
            klines = fetch_historical_klines(symbol, entry_time)
            
            if klines:
                result = check_tp_sl_hit(klines, entry_price, target_price, stop_loss, direction)
                result['direction'] = direction
                return result
    
    # Fallback: If we have current price, simulate outcome (old behavior)
    if current_price and entry_price and entry_price > 0:
        if direction == 'LONG':
            # For LONG: price goes up = win
            if target_price and current_price >= target_price:
                pnl = ((target_price - entry_price) / entry_price) * 100
                return {'outcome': 'WIN', 'pnl': pnl, 'direction': direction}
            elif stop_loss and current_price <= stop_loss:
                pnl = ((stop_loss - entry_price) / entry_price) * 100
                return {'outcome': 'LOSS', 'pnl': pnl, 'direction': direction}
            else:
                pnl = ((current_price - entry_price) / entry_price) * 100
                return {'outcome': 'OPEN', 'pnl': pnl, 'direction': direction}
                
        elif direction == 'SHORT':
            # For SHORT: price goes down = win
            if target_price and current_price <= target_price:
                pnl = ((entry_price - target_price) / entry_price) * 100
                return {'outcome': 'WIN', 'pnl': pnl, 'direction': direction}
            elif stop_loss and current_price >= stop_loss:
                pnl = ((entry_price - stop_loss) / entry_price) * 100
                return {'outcome': 'LOSS', 'pnl': pnl, 'direction': direction}
            else:
                pnl = ((entry_price - current_price) / entry_price) * 100
                return {'outcome': 'OPEN', 'pnl': pnl, 'direction': direction}
    
    return {'outcome': 'UNKNOWN', 'pnl': 0, 'direction': direction}


def run_backtest(limit: int = 1000):
    """
    Main backtesting function.
    
    Args:
        limit: Maximum number of signals to analyze (default 1000 for faster runs)
    """
    global KLINES_CACHE
    KLINES_CACHE = {}  # Clear cache at start
    
    print("=" * 60)
    print(f"🔄 ASE FUND BACKTEST - {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')} UTC")
    print("=" * 60)
    
    # Fetch signals
    signals = fetch_signals(limit)
    
    if not signals:
        print("❌ No signals to analyze")
        return
    
    # Get unique symbols
    symbols = list(set(s.get('symbol', '').replace('/USDT', '').replace('USDT', '') for s in signals if s.get('symbol')))
    print(f"📊 Analyzing {len(signals)} signals across {len(symbols)} symbols")
    
    # Fetch current prices (fallback only)
    current_prices = fetch_current_prices(symbols)
    print(f"💹 Fetched current prices for {len(current_prices)} symbols (fallback)")
    print(f"📈 Using HISTORICAL klines with caching for TP/SL detection...")
    
    # Analyze each signal
    stats = {
        'total': len(signals),
        'wins': 0,
        'losses': 0,
        'breakeven': 0,
        'open': 0,
        'unknown': 0,
        'hold': 0,  # HOLD signals (not trades)
        'total_pnl': 0.0,
        'by_symbol': defaultdict(lambda: {'wins': 0, 'losses': 0, 'total': 0}),
        'by_direction': defaultdict(lambda: {'wins': 0, 'losses': 0, 'total': 0}),
        'by_confidence': defaultdict(lambda: {'wins': 0, 'losses': 0, 'total': 0}),
        'winning_streak': 0,
        'current_streak': 0,
        'max_win': 0,
        'max_loss': 0,
        'historical_checks': 0,  # Count of signals checked with historical data
        'fallback_checks': 0     # Count of signals using fallback (current price)
    }
    
    # Process signals
    processed = 0
    for signal in signals:
        processed += 1
        if processed % 100 == 0:
            print(f"   Processing signal {processed}/{len(signals)}...")
            
        symbol = signal.get('symbol', '').replace('/USDT', '').replace('USDT', '')
        confidence = signal.get('confidence_score', 0) or 0
        
        # Get current price for fallback
        price = current_prices.get(symbol)
        
        # Calculate outcome (uses historical klines first, then falls back to current price)
        result = calculate_signal_outcome(signal, price, use_historical=True)
        outcome = result['outcome']
        pnl = result.get('pnl', 0) or 0
        direction = result.get('direction', 'UNKNOWN')
        
        # Skip HOLD signals from trade statistics
        if outcome == 'HOLD':
            stats['hold'] += 1
            continue
        
        # Track method used
        if result.get('hit_time'):
            stats['historical_checks'] += 1
        else:
            stats['fallback_checks'] += 1
        
        # Update stats
        if outcome == 'WIN':
            stats['wins'] += 1
            stats['current_streak'] += 1
            stats['winning_streak'] = max(stats['winning_streak'], stats['current_streak'])
            stats['max_win'] = max(stats['max_win'], pnl)
        elif outcome == 'LOSS':
            stats['losses'] += 1
            stats['current_streak'] = 0
            stats['max_loss'] = min(stats['max_loss'], pnl)
        elif outcome == 'BREAKEVEN':
            stats['breakeven'] += 1
        elif outcome == 'OPEN':
            stats['open'] += 1
        else:
            stats['unknown'] += 1
        
        stats['total_pnl'] += pnl
        
        # By symbol
        stats['by_symbol'][symbol]['total'] += 1
        if outcome == 'WIN':
            stats['by_symbol'][symbol]['wins'] += 1
        elif outcome == 'LOSS':
            stats['by_symbol'][symbol]['losses'] += 1
        
        # By direction
        stats['by_direction'][direction]['total'] += 1
        if outcome == 'WIN':
            stats['by_direction'][direction]['wins'] += 1
        elif outcome == 'LOSS':
            stats['by_direction'][direction]['losses'] += 1
        
        # By confidence tier
        if confidence >= 80:
            tier = '80-100'
        elif confidence >= 60:
            tier = '60-79'
        elif confidence >= 40:
            tier = '40-59'
        else:
            tier = '0-39'
        
        stats['by_confidence'][tier]['total'] += 1
        if outcome == 'WIN':
            stats['by_confidence'][tier]['wins'] += 1
        elif outcome == 'LOSS':
            stats['by_confidence'][tier]['losses'] += 1
    
    # Calculate win rate
    closed_signals = stats['wins'] + stats['losses']
    win_rate = (stats['wins'] / closed_signals * 100) if closed_signals > 0 else 0
    
    # Generate report
    report = []
    report.append("=" * 70)
    report.append(f" ASE FUND BACKTEST REPORT - {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')} UTC")
    report.append("=" * 70)
    report.append("")
    report.append("📊 OVERALL STATISTICS")
    report.append("-" * 40)
    trade_signals = stats['total'] - stats['hold']
    report.append(f"   Total Signals in DB:     {stats['total']}")
    report.append(f"   ⏸️  HOLD (no trade):     {stats['hold']}")
    report.append(f"   📊 Actual Trades:        {trade_signals}")
    report.append("")
    report.append(f"   ✅ Wins:      {stats['wins']}")
    report.append(f"   ❌ Losses:    {stats['losses']}")
    report.append(f"   ➖ Breakeven: {stats['breakeven']}")
    report.append(f"   ⏳ Open:      {stats['open']}")
    report.append(f"   ❓ Unknown:   {stats['unknown']}")
    report.append("")
    report.append(f"   🎯 WIN RATE: {win_rate:.2f}%")
    report.append(f"   💰 Total PnL: {stats['total_pnl']:.2f}%")
    report.append(f"   🔥 Max Win Streak: {stats['winning_streak']}")
    report.append(f"   📈 Best Trade: +{stats['max_win']:.2f}%")
    report.append(f"   📉 Worst Trade: {stats['max_loss']:.2f}%")
    report.append("")
    report.append("🔬 METHODOLOGY")
    report.append("-" * 40)
    report.append(f"   📈 Historical klines checks: {stats['historical_checks']}")
    report.append(f"   ⚡ Fallback (current price): {stats['fallback_checks']}")
    report.append(f"   ℹ️  Historical = checks 1m candles from entry to see if TP/SL hit first")
    report.append("")
    
    # By Direction
    report.append("📈 BY DIRECTION")
    report.append("-" * 40)
    for direction, data in sorted(stats['by_direction'].items()):
        if data['total'] > 0 and direction != 'HOLD':
            dr = (data['wins'] / (data['wins'] + data['losses']) * 100) if (data['wins'] + data['losses']) > 0 else 0
            report.append(f"   {direction}: {data['wins']}/{data['losses']} = {dr:.1f}% win rate ({data['total']} signals)")
    report.append("")
    
    # By Confidence
    report.append("🎯 BY CONFIDENCE TIER")
    report.append("-" * 40)
    for tier in ['80-100', '60-79', '40-59', '0-39']:
        data = stats['by_confidence'][tier]
        if data['total'] > 0:
            cr = (data['wins'] / (data['wins'] + data['losses']) * 100) if (data['wins'] + data['losses']) > 0 else 0
            report.append(f"   {tier}%: {data['wins']}/{data['losses']} = {cr:.1f}% win rate ({data['total']} signals)")
    report.append("")
    
    # Top 10 Symbols by Volume
    report.append("🏆 TOP 10 SYMBOLS BY VOLUME")
    report.append("-" * 40)
    sorted_symbols = sorted(stats['by_symbol'].items(), key=lambda x: x[1]['total'], reverse=True)[:10]
    for symbol, data in sorted_symbols:
        if data['total'] > 0:
            sr = (data['wins'] / (data['wins'] + data['losses']) * 100) if (data['wins'] + data['losses']) > 0 else 0
            report.append(f"   {symbol}: {data['wins']}/{data['losses']} = {sr:.1f}% ({data['total']} signals)")
    report.append("")
    
    # Footer
    report.append("=" * 70)
    report.append(f" Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} Local Time")
    report.append("=" * 70)
    
    # Print report
    report_text = "\n".join(report)
    print(report_text)
    
    # Save to file
    try:
        with open(OUTPUT_FILE, 'w') as f:
            f.write(report_text)
        print(f"\n✅ Report saved to: {OUTPUT_FILE}")
    except Exception as e:
        print(f"❌ Error saving report: {e}")
    
    # Also append to history file
    history_file = OUTPUT_FILE.replace('.txt', '_history.txt')
    try:
        with open(history_file, 'a') as f:
            f.write(f"\n\n{'='*70}\n")
            f.write(f"SNAPSHOT: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')} UTC\n")
            f.write(f"Win Rate: {win_rate:.2f}% | Signals: {stats['total']} | PnL: {stats['total_pnl']:.2f}%\n")
            f.write(f"Wins: {stats['wins']} | Losses: {stats['losses']} | Open: {stats['open']}\n")
    except Exception as e:
        print(f"⚠️ Could not append to history: {e}")
    
    print(f"\n📦 Cache stats: {len(KLINES_CACHE)} symbol/day combinations cached")
    
    # Save to Supabase (NEW Feature)
    save_backtest_to_db(stats, report_text)
    
    return {
        'win_rate': win_rate,
        'total_signals': stats['total'],
        'wins': stats['wins'],
        'losses': stats['losses'],
        'pnl': stats['total_pnl']
    }


def save_backtest_to_db(stats: dict, report_text: str):
    """
    Save backtest results to Supabase table 'backtesting_titanv3_ase_fund'.
    """
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("⚠️ DB Save Skipped: Missing Supabase credentials")
        return
        
    url = f"{SUPABASE_URL}/rest/v1/backtesting_titanv3_ase_fund"
    headers = {
        'apikey': SUPABASE_KEY,
        'Authorization': f'Bearer {SUPABASE_KEY}',
        'Content-Type': 'application/json',
        'Prefer': 'return=minimal'
    }
    
    # Calculate key metrics
    closed_signals = stats['wins'] + stats['losses']
    win_rate = (stats['wins'] / closed_signals * 100) if closed_signals > 0 else 0.0
    
    # Map to existing table schema
    # Columns: symbol, total_return_pct, total_trades, winning_trades, losing_trades, win_rate_pct, trades_json, notes
    # Plus mandatory fields likely: initial_capital, final_capital, etc.
    
    initial_cap = 10000.0
    final_cap = initial_cap * (1 + (stats['total_pnl'] / 100.0))
    
    payload = {
        "symbol": "ALL_ASE_FUND",  # Aggregate report
        "total_trades": stats['total'],
        "winning_trades": stats['wins'],
        "losing_trades": stats['losses'],
        "win_rate_pct": round(win_rate, 2),
        "total_return_pct": round(stats['total_pnl'], 2),
        "trades_json": json.loads(json.dumps(stats)), # Store detailed stats here
        "notes": report_text, # Store the full text report
        "created_at": datetime.now(timezone.utc).isoformat(),
        
        # Mandatory fields fillers
        "initial_capital": initial_cap,
        "final_capital": round(final_cap, 2),
        "timeframe": "1h",
        "start_date": (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(), # Approx
        "end_date": datetime.now(timezone.utc).isoformat(),
        "profit_factor": 0,
        "avg_win": 0,
        "avg_loss": 0,
        "sharpe_ratio": 0,
        "max_drawdown_pct": 0,
        "max_drawdown_duration": 0,
        "calmar_ratio": 0
    }
    
    try:
        print(f"📡 Saving results to Supabase table: backtesting_titanv3_ase_fund ...")
        response = requests.post(url, headers=headers, json=payload, timeout=10.0)
        
        if response.status_code in [200, 201]:
            print("✅ Backtest results successfully saved to DB!")
        elif response.status_code == 404:
             print("❌ Table 'backtesting_titanv3_ase_fund' not found.")
        else:
            print(f"⚠️ DB Save Failed: {response.status_code} - {response.text[:200]}")
            
    except Exception as e:
        print(f"⚠️ DB Save Exception: {e}")


if __name__ == '__main__':
    import sys
    
    # Allow command line limit: python backtest_signals.py 500
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    result = run_backtest(limit)
    
    if result:
        print(f"\n🎯 SUMMARY: Win Rate = {result['win_rate']:.2f}%")
