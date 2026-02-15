#!/usr/bin/env python3
"""
RSI L3 Real Signals Win Rate Analyzer
Analizuje rzeczywiste sygnały z tabeli rsi_l3_signals i oblicza win rate
na podstawie danych historycznych z Binance.
"""

import os
import logging
from datetime import datetime, timedelta
from typing import Optional, Dict, List
import requests
from supabase import create_client
from dotenv import load_dotenv

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('signal_analysis.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

load_dotenv()

# Supabase client
supabase = create_client(
    os.getenv('SUPABASE_URL'),
    os.getenv('SUPABASE_SERVICE_ROLE_KEY')
)


def get_binance_klines(symbol: str, start_time: datetime, end_time: datetime, interval: str = '1m') -> List[Dict]:
    """Pobiera dane klines z Binance dla danego okresu"""
    # Konwertuj symbol (BTC -> BTCUSDT)
    if not symbol.endswith('USDT'):
        symbol = symbol + 'USDT'
    
    url = 'https://api.binance.com/api/v3/klines'
    
    start_ms = int(start_time.timestamp() * 1000)
    end_ms = int(end_time.timestamp() * 1000)
    
    all_klines = []
    current_start = start_ms
    
    while current_start < end_ms:
        params = {
            'symbol': symbol,
            'interval': interval,
            'startTime': current_start,
            'endTime': end_ms,
            'limit': 1000
        }
        
        try:
            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()
            klines = response.json()
            
            if not klines:
                break
                
            all_klines.extend(klines)
            current_start = klines[-1][0] + 60000  # +1 minuta
            
        except Exception as e:
            logger.error(f"Error fetching klines for {symbol}: {e}")
            break
    
    return all_klines


def analyze_signal_result(signal: Dict) -> Dict:
    """
    Analizuje wynik sygnału na podstawie danych historycznych.
    Zwraca: 'win', 'loss', 'pending', 'no_data'
    """
    entry_price = signal.get('entry_price')
    stop_loss = signal.get('stop_loss_price')
    take_profit = signal.get('take_profit_price')
    direction = signal.get('direction')
    pair = signal.get('pair')
    signal_time_str = signal.get('signal_time')
    
    if not all([entry_price, stop_loss, take_profit, direction, pair, signal_time_str]):
        return {'result': 'no_data', 'exit_price': None, 'pnl_pct': None}
    
    # Parse signal time
    signal_time = datetime.fromisoformat(signal_time_str.replace('Z', '+00:00'))
    
    # Pobierz dane do 24h po sygnale (lub do teraz)
    end_time = min(signal_time + timedelta(hours=24), datetime.now(signal_time.tzinfo))
    
    # Jeśli sygnał jest zbyt świeży (< 5 min), oznacz jako pending
    if datetime.now(signal_time.tzinfo) - signal_time < timedelta(minutes=5):
        return {'result': 'pending', 'exit_price': None, 'pnl_pct': None}
    
    klines = get_binance_klines(pair, signal_time, end_time, '1m')
    
    if not klines:
        return {'result': 'no_data', 'exit_price': None, 'pnl_pct': None}
    
    # Analizuj każdą świecę
    for kline in klines:
        high = float(kline[2])
        low = float(kline[3])
        
        if direction in ['long', 'buy']:
            # LONG: SL poniżej entry, TP powyżej entry
            # Sprawdź czy SL został trafiony (cena spadła do SL)
            if low <= stop_loss:
                pnl_pct = ((stop_loss - entry_price) / entry_price) * 100
                return {'result': 'loss', 'exit_price': stop_loss, 'pnl_pct': pnl_pct}
            # Sprawdź czy TP został trafiony (cena wzrosła do TP)
            if high >= take_profit:
                pnl_pct = ((take_profit - entry_price) / entry_price) * 100
                return {'result': 'win', 'exit_price': take_profit, 'pnl_pct': pnl_pct}
                
        else:  # short/sell
            # SHORT: SL powyżej entry, TP poniżej entry
            # Sprawdź czy SL został trafiony (cena wzrosła do SL)
            if high >= stop_loss:
                pnl_pct = ((entry_price - stop_loss) / entry_price) * 100
                return {'result': 'loss', 'exit_price': stop_loss, 'pnl_pct': pnl_pct}
            # Sprawdź czy TP został trafiony (cena spadła do TP)
            if low <= take_profit:
                pnl_pct = ((entry_price - take_profit) / entry_price) * 100
                return {'result': 'win', 'exit_price': take_profit, 'pnl_pct': pnl_pct}
    
    # Jeśli żaden poziom nie został osiągnięty w ciągu 24h, pozycja wciąż otwarta
    return {'result': 'pending', 'exit_price': None, 'pnl_pct': None}


def update_signal_result(signal_id: str, result: str, exit_price: Optional[float], pnl_pct: Optional[float]):
    """Aktualizuje wynik sygnału w bazie danych"""
    try:
        update_data = {'trade_result': result}
        if exit_price is not None:
            update_data['exit_price'] = exit_price
        if pnl_pct is not None:
            update_data['realized_pnl_pct'] = pnl_pct
        
        supabase.table('rsi_l3_signals').update(update_data).eq('id', signal_id).execute()
        
    except Exception as e:
        logger.error(f"Error updating signal {signal_id}: {e}")


def calculate_win_rate() -> Dict:
    """Oblicza win rate dla wszystkich par"""
    results = {
        'BTC': {'wins': 0, 'losses': 0, 'pending': 0, 'total_pnl': 0},
        'ETH': {'wins': 0, 'losses': 0, 'pending': 0, 'total_pnl': 0},
        'ALL': {'wins': 0, 'losses': 0, 'pending': 0, 'total_pnl': 0}
    }
    
    # Pobierz wszystkie sygnały z entry_price
    response = supabase.table('rsi_l3_signals').select('*').not_.is_('entry_price', 'null').execute()
    signals = response.data
    
    logger.info(f"Analyzing {len(signals)} signals with entry prices...")
    
    for i, signal in enumerate(signals):
        pair = signal.get('pair', '').replace('USDT', '')
        if pair not in ['BTC', 'ETH']:
            pair = 'BTC' if 'BTC' in signal.get('pair', '') else 'ETH'
        
        # Sprawdź czy już mamy wynik w bazie
        existing_result = signal.get('trade_result')
        
        if existing_result and existing_result != 'pending':
            # Użyj istniejącego wyniku
            if existing_result == 'win':
                results[pair]['wins'] += 1
                results['ALL']['wins'] += 1
            elif existing_result == 'loss':
                results[pair]['losses'] += 1
                results['ALL']['losses'] += 1
            
            pnl = signal.get('realized_pnl_pct', 0) or 0
            results[pair]['total_pnl'] += pnl
            results['ALL']['total_pnl'] += pnl
        else:
            # Analizuj sygnał
            analysis = analyze_signal_result(signal)
            result = analysis['result']
            
            if result == 'win':
                results[pair]['wins'] += 1
                results['ALL']['wins'] += 1
                results[pair]['total_pnl'] += analysis['pnl_pct'] or 0
                results['ALL']['total_pnl'] += analysis['pnl_pct'] or 0
            elif result == 'loss':
                results[pair]['losses'] += 1
                results['ALL']['losses'] += 1
                results[pair]['total_pnl'] += analysis['pnl_pct'] or 0
                results['ALL']['total_pnl'] += analysis['pnl_pct'] or 0
            elif result == 'pending':
                results[pair]['pending'] += 1
                results['ALL']['pending'] += 1
            
            # Zapisz wynik do bazy (jeśli nie jest no_data)
            if result != 'no_data':
                update_signal_result(signal['id'], result, analysis['exit_price'], analysis['pnl_pct'])
        
        if (i + 1) % 50 == 0:
            logger.info(f"Progress: {i+1}/{len(signals)}")
    
    # Oblicz win rate
    for pair in results:
        total_closed = results[pair]['wins'] + results[pair]['losses']
        if total_closed > 0:
            results[pair]['win_rate'] = (results[pair]['wins'] / total_closed) * 100
        else:
            results[pair]['win_rate'] = 0
        results[pair]['total_closed'] = total_closed
    
    return results


def save_win_rate_to_supabase(results: Dict):
    """Zapisuje podsumowanie win rate do Supabase"""
    try:
        timestamp = datetime.utcnow().isoformat()
        
        records = []
        for pair in ['BTC', 'ETH', 'ALL']:
            record = {
                'symbol': pair,
                'timestamp': timestamp,
                'total_signals': results[pair]['wins'] + results[pair]['losses'] + results[pair]['pending'],
                'closed_trades': results[pair]['total_closed'],
                'wins': results[pair]['wins'],
                'losses': results[pair]['losses'],
                'pending': results[pair]['pending'],
                'win_rate': results[pair]['win_rate'],
                'total_pnl_pct': results[pair]['total_pnl'],
                'data_source': 'real_signals'
            }
            records.append(record)
        
        # Upsert do tabeli rsi_win_rate_summary
        supabase.table('rsi_win_rate_summary').upsert(
            records,
            on_conflict='symbol'
        ).execute()
        
        logger.info(f"✅ Saved win rate summary to Supabase")
        
    except Exception as e:
        logger.error(f"Error saving win rate summary: {e}")


def main():
    logger.info("=" * 60)
    logger.info("RSI L3 REAL SIGNALS WIN RATE ANALYSIS")
    logger.info(f"Time: {datetime.utcnow().isoformat()} UTC")
    logger.info("=" * 60)
    
    results = calculate_win_rate()
    
    # Wyświetl wyniki
    logger.info("\n" + "=" * 60)
    logger.info("WIN RATE SUMMARY (Real Signals)")
    logger.info("=" * 60)
    
    for pair in ['BTC', 'ETH', 'ALL']:
        r = results[pair]
        logger.info(f"\n{pair}:")
        logger.info(f"  Total Signals: {r['wins'] + r['losses'] + r['pending']}")
        logger.info(f"  Closed Trades: {r['total_closed']}")
        logger.info(f"  Wins: {r['wins']}")
        logger.info(f"  Losses: {r['losses']}")
        logger.info(f"  Pending: {r['pending']}")
        logger.info(f"  Win Rate: {r['win_rate']:.2f}%")
        logger.info(f"  Total PnL: {r['total_pnl']:.2f}%")
    
    # Zapisz do Supabase
    save_win_rate_to_supabase(results)
    
    logger.info("\n" + "=" * 60)
    logger.info("ANALYSIS COMPLETE")
    logger.info("=" * 60)
    
    return results


if __name__ == '__main__':
    main()
