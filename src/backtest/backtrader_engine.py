#!/usr/bin/env python3
"""
RSI L3 Backtesting Program using Backtrader
=============================================
Runs every quarter hour (xx:15) to:
1. Analyze REAL signals from rsi_l3_signals table
2. Calculate actual win rate from ALL trading signals (aggregated)
3. Run parameter optimization on historical data - AVERAGED across ALL symbols

Usage:
    python backtest_rsi_backtrader.py

Cron (every quarter hour at xx:15):
    15 * * * * cd ~/rsi_l3_bot && /home/filipsliwa/rsi_l3_bot/venv/bin/python backtest_rsi_backtrader.py
"""

import os
import sys
import json
import logging
from datetime import datetime, timezone, timedelta
from typing import Dict, List, Any, Optional
import requests
import numpy as np



# ============================================================================
# CAPITAL SIMULATION (Added 2026-02-03)
# ============================================================================

class CapitalSimulator:
    """
    Simulates capital through trades with proper:
    - Compound returns (each trade affects next trade's capital)
    - Liquidation protection (-100% max loss per trade)
    - Position sizing based on current capital
    """
    
    def __init__(self, initial_capital: float = 10000.0, position_size_pct: float = 1.0):
        self.initial_capital = initial_capital
        self.current_capital = initial_capital
        self.position_size_pct = min(position_size_pct, 1.0)
        self.peak_capital = initial_capital
        self.max_drawdown = 0.0
        self.trades_log = []
        self.is_liquidated = False
    
    def apply_trade(self, pnl_pct: float, leverage: float = 1.0, symbol: str = '') -> dict:
        """Apply a trade's PnL to current capital."""
        if self.is_liquidated:
            return {
                'applied': False,
                'reason': 'Account liquidated',
                'capital_before': 0,
                'capital_after': 0,
                'pnl_usd': 0
            }
        
        leverage = max(1.0, min(leverage, 100.0))
        capital_before = self.current_capital
        position_capital = capital_before * self.position_size_pct
        pnl_pct_leveraged = pnl_pct * leverage
        
        # CRITICAL: Cap loss at -100%
        if pnl_pct_leveraged < -100:
            pnl_pct_leveraged = -100.0
        
        pnl_usd = position_capital * (pnl_pct_leveraged / 100)
        self.current_capital = capital_before + pnl_usd
        
        # CRITICAL: Capital cannot go below 0
        if self.current_capital <= 0:
            self.current_capital = 0
            self.is_liquidated = True
        
        if self.current_capital > self.peak_capital:
            self.peak_capital = self.current_capital
        
        current_drawdown = (self.peak_capital - self.current_capital) / self.peak_capital * 100 if self.peak_capital > 0 else 0
        self.max_drawdown = max(self.max_drawdown, current_drawdown)
        
        trade_record = {
            'symbol': symbol,
            'capital_before': round(capital_before, 2),
            'capital_after': round(self.current_capital, 2),
            'pnl_pct_leveraged': round(pnl_pct_leveraged, 2),
            'pnl_usd': round(pnl_usd, 2),
            'applied': True
        }
        self.trades_log.append(trade_record)
        
        return trade_record
    
    def get_summary(self) -> dict:
        """Get capital simulation summary."""
        total_return_pct = ((self.current_capital - self.initial_capital) / self.initial_capital * 100) if self.initial_capital > 0 else 0
        
        return {
            'initial_capital': self.initial_capital,
            'final_capital': round(self.current_capital, 2),
            'total_return_pct': round(total_return_pct, 2),
            'peak_capital': round(self.peak_capital, 2),
            'max_drawdown_pct': round(self.max_drawdown, 2),
            'is_liquidated': self.is_liquidated,
            'total_trades': len(self.trades_log)
        }


# Backtrader imports
try:
    import backtrader as bt
    import backtrader.analyzers as btanalyzers
except ImportError:
    print("ERROR: backtrader not installed. Run: pip install backtrader")
    sys.exit(1)

from dotenv import load_dotenv

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('backtest.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Load environment
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(SCRIPT_DIR, '.env'))

SUPABASE_URL = os.getenv('SUPABASE_URL')
SUPABASE_KEY = os.getenv('SUPABASE_SERVICE_ROLE_KEY')

# ============================================================================
# CONFIGURATION
# ============================================================================

SYMBOLS = ['BTCUSDT', 'ETHUSDT']
RSI_PERIODS = [14]
RSI_OVERSOLD_RANGE = [25, 30, 35]
RSI_OVERBOUGHT_RANGE = [65, 70, 75]
ATR_PERIOD = 14
SL_MULTIPLIERS = [2.0, 3.0, 3.6, 4.0]
TP_MULTIPLIERS = [6.0, 9.0, 10.8, 12.0]
INITIAL_CASH = 10000.0
COMMISSION = 0.001
LEVERAGE = 20
LOOKBACK_DAYS = 30


# ============================================================================
# REAL SIGNALS ANALYSIS - WIN RATE FROM rsi_l3_signals (ALL SYMBOLS AGGREGATED)
# ============================================================================

def fetch_real_signals() -> List[Dict]:
    """
    Pobiera rzeczywiste sygnaly z tabeli rsi_l3_signals ktore maja entry_price
    """
    if not SUPABASE_URL or not SUPABASE_KEY:
        logger.warning("Supabase credentials not configured")
        return []
    
    headers = {
        'apikey': SUPABASE_KEY,
        'Authorization': f'Bearer {SUPABASE_KEY}',
        'Content-Type': 'application/json'
    }
    
    # Pobierz sygnaly z entry_price (te ktore maja dane do analizy)
    url = f"{SUPABASE_URL}/rest/v1/rsi_l3_signals"
    params = {
        'select': '*',
        'entry_price': 'not.is.null',
        'order': 'signal_time.desc'
    }
    
    try:
        response = requests.get(url, headers=headers, params=params, timeout=30)
        if response.status_code == 200:
            signals = response.json()
            logger.info(f"Fetched {len(signals)} real signals from database")
            return signals
        else:
            logger.error(f"Error fetching signals: {response.status_code}")
            return []
    except Exception as e:
        logger.error(f"Exception: {e}")
        return []


def get_binance_klines_for_analysis(symbol: str, start_time: datetime, end_time: datetime) -> List[List]:
    """Pobiera klines dla analizy konkretnego sygnalu"""
    start_ms = int(start_time.timestamp() * 1000)
    end_ms = int(end_time.timestamp() * 1000)
    
    url = "https://api.binance.com/api/v3/klines"
    params = {
        'symbol': symbol,
        'interval': '1m',
        'startTime': start_ms,
        'endTime': end_ms,
        'limit': 1000
    }
    
    try:
        response = requests.get(url, params=params, timeout=30)
        if response.status_code == 200:
            return response.json()
    except Exception as e:
        logger.error(f"Error: {e}")
    
    return []


def analyze_single_signal(signal: Dict) -> Dict:
    """
    Analizuje pojedynczy sygnal - czy osiagnal TP czy SL
    """
    try:
        entry_price = float(signal.get('entry_price', 0))
        stop_loss = float(signal.get('stop_loss', 0))
        take_profit = float(signal.get('take_profit', 0))
        signal_type = signal.get('signal_type', 'LONG')
        pair = signal.get('pair', 'BTCUSDT')
        
        if not entry_price or not stop_loss or not take_profit:
            return {'result': 'no_data', 'exit_price': None, 'pnl_pct': None}
        
        # Parsuj czas sygnalu
        signal_time_str = signal.get('signal_time')
        if not signal_time_str:
            return {'result': 'no_data', 'exit_price': None, 'pnl_pct': None}
        
        if isinstance(signal_time_str, str):
            signal_time = datetime.fromisoformat(signal_time_str.replace('Z', '+00:00'))
        else:
            signal_time = signal_time_str
        
        # Pobierz dane 24h po sygnale
        end_time = signal_time + timedelta(hours=24)
        klines = get_binance_klines_for_analysis(pair.replace('/', ''), signal_time, end_time)
        
        if not klines:
            return {'result': 'no_data', 'exit_price': None, 'pnl_pct': None}
        
        # Sprawdz czy cena osiagnela SL lub TP
        for kline in klines:
            high = float(kline[2])
            low = float(kline[3])
            
            if signal_type == 'LONG':
                # LONG: SL ponizej entry, TP powyzej entry
                if low <= stop_loss:
                    pnl_pct = ((stop_loss - entry_price) / entry_price) * 100 * LEVERAGE
                    return {'result': 'loss', 'exit_price': stop_loss, 'pnl_pct': pnl_pct}
                if high >= take_profit:
                    pnl_pct = ((take_profit - entry_price) / entry_price) * 100 * LEVERAGE
                    return {'result': 'win', 'exit_price': take_profit, 'pnl_pct': pnl_pct}
            else:
                # SHORT: SL powyzej entry, TP ponizej entry
                if high >= stop_loss:
                    pnl_pct = ((entry_price - stop_loss) / entry_price) * 100 * LEVERAGE
                    return {'result': 'loss', 'exit_price': stop_loss, 'pnl_pct': pnl_pct}
                if low <= take_profit:
                    pnl_pct = ((entry_price - take_profit) / entry_price) * 100 * LEVERAGE
                    return {'result': 'win', 'exit_price': take_profit, 'pnl_pct': pnl_pct}
        
        # Zaden poziom nie osiagniety w 24h
        return {'result': 'pending', 'exit_price': None, 'pnl_pct': None}
        
    except Exception as e:
        logger.error(f"Error analyzing signal: {e}")
        return {'result': 'error', 'exit_price': None, 'pnl_pct': None}


def calculate_real_win_rate() -> Dict:
    """
    Oblicza win rate z RZECZYWISTYCH sygnalow z tabeli rsi_l3_signals
    AGREGUJE WSZYSTKIE SYMBOLE RAZEM (bez podzialu na BTC/ETH)
    """
    logger.info("\n" + "=" * 60)
    logger.info("ANALYZING REAL SIGNALS WIN RATE (ALL SYMBOLS AGGREGATED)")
    logger.info("=" * 60)
    
    signals = fetch_real_signals()
    
    if not signals:
        logger.warning("No real signals to analyze")
        return {}
    
    # Statystyki LACZNIE (wszystkie symbole razem)
    stats = {
        'wins': 0,
        'losses': 0,
        'pending': 0,
        'no_data': 0,
        'total_pnl': 0.0,
        'trades': []
    }
    
    for i, signal in enumerate(signals):
        # Analizuj sygnal (bez podzialu na symbole)
        result = analyze_single_signal(signal)
        
        if result['result'] == 'win':
            stats['wins'] += 1
            pnl = result['pnl_pct'] or 0
            stats['total_pnl'] += pnl
            stats['trades'].append({'result': 'win', 'pnl': pnl, 'pair': signal.get('pair')})
        elif result['result'] == 'loss':
            stats['losses'] += 1
            pnl = result['pnl_pct'] or 0
            stats['total_pnl'] += pnl
            stats['trades'].append({'result': 'loss', 'pnl': pnl, 'pair': signal.get('pair')})
        elif result['result'] == 'pending':
            stats['pending'] += 1
        else:
            stats['no_data'] += 1
        
        # Progress
        if (i + 1) % 20 == 0:
            logger.info(f"Progress: {i+1}/{len(signals)} signals analyzed")
    
    # Oblicz win rate i srednie
    total_closed = stats['wins'] + stats['losses']
    stats['total_closed'] = total_closed
    stats['total_signals'] = len(signals)
    
    if total_closed > 0:
        stats['win_rate'] = round((stats['wins'] / total_closed) * 100, 2)
        stats['avg_pnl_per_trade'] = round(stats['total_pnl'] / total_closed, 4)
    else:
        stats['win_rate'] = 0.0
        stats['avg_pnl_per_trade'] = 0.0
    
    # Loguj wyniki - LACZNIE
    logger.info("\n" + "=" * 60)
    logger.info("REAL SIGNALS WIN RATE RESULTS (ALL SYMBOLS AGGREGATED)")
    logger.info("=" * 60)
    logger.info(f"  Total Signals Fetched: {stats['total_signals']}")
    logger.info(f"  Closed Trades: {stats['total_closed']}")
    logger.info(f"  Wins: {stats['wins']}")
    logger.info(f"  Losses: {stats['losses']}")
    logger.info(f"  Pending: {stats['pending']}")
    logger.info(f"  No Data: {stats['no_data']}")
    logger.info(f"  Win Rate: {stats['win_rate']}%")
    logger.info(f"  Total PnL: {stats['total_pnl']:.2f}%")
    logger.info(f"  Avg PnL per Trade: {stats['avg_pnl_per_trade']:.4f}%")
    
    return stats


def save_real_win_rate_to_supabase(stats: Dict) -> bool:
    """
    Zapisuje win rate z rzeczywistych sygnalow do tabeli rsi_backtest_results
    JEDEN rekord dla WSZYSTKICH symboli razem
    """
    if not SUPABASE_URL or not SUPABASE_KEY:
        return False
    
    headers = {
        'apikey': SUPABASE_KEY,
        'Authorization': f'Bearer {SUPABASE_KEY}',
        'Content-Type': 'application/json',
        'Prefer': 'return=minimal'
    }
    
    run_time = datetime.now(timezone.utc).isoformat()
    
    # Jeden rekord - WSZYSTKIE symbole razem
    record = {
        'symbol': 'ALL',
        'rsi_oversold': 0,
        'rsi_overbought': 0,
        'sl_multiplier': 0,
        'tp_multiplier': 0,
        'total_trades': stats.get('total_closed', 0),
        'won_trades': stats.get('wins', 0),
        'lost_trades': stats.get('losses', 0),
        'win_rate': stats.get('win_rate', 0),
        'pnl': stats.get('total_pnl', 0),
        'pnl_pct': stats.get('total_pnl', 0),
        'sharpe_ratio': 0,
        'max_drawdown': 0,
        'initial_capital': INITIAL_CASH,
        'final_capital': INITIAL_CASH * (1 + stats.get('total_pnl', 0) / 100),
        'created_at': run_time,
        'lookback_days': 0,
        'is_real_signals': True
    }
    
    url = f"{SUPABASE_URL}/rest/v1/rsi_backtest_results"
    
    try:
        response = requests.post(url, headers=headers, json=[record], timeout=30)
        if response.status_code in [200, 201, 204]:
            logger.info("Saved aggregated real signals win rate to Supabase")
            return True
        else:
            logger.warning(f"Could not save: {response.status_code}")
            return False
    except Exception as e:
        logger.error(f"Exception: {e}")
        return False


# ============================================================================
# RSI STRATEGY FOR BACKTRADER
# ============================================================================

class RSIStrategy(bt.Strategy):
    params = (
        ('rsi_period', 14),
        ('rsi_oversold', 30),
        ('rsi_overbought', 70),
        ('atr_period', 14),
        ('sl_mult', 3.6),
        ('tp_mult', 10.8),
        ('printlog', False),
    )
    
    def __init__(self):
        self.rsi = bt.indicators.RSI(self.data.close, period=self.params.rsi_period)
        self.atr = bt.indicators.ATR(self.data, period=self.params.atr_period)
        self.order = None
        self.entry_price = None
        self.stop_loss = None
        self.take_profit = None
        self.trade_count = 0
        self.won_trades = 0
        self.lost_trades = 0
    
    def notify_order(self, order):
        if order.status in [order.Completed]:
            if order.isbuy():
                self.entry_price = order.executed.price
                atr_value = self.atr[0]
                self.stop_loss = self.entry_price - (atr_value * self.params.sl_mult)
                self.take_profit = self.entry_price + (atr_value * self.params.tp_mult)
            elif order.issell() and self.entry_price:
                exit_price = order.executed.price
                if exit_price >= self.take_profit * 0.99:
                    self.won_trades += 1
                else:
                    self.lost_trades += 1
                self.entry_price = None
        self.order = None
    
    def next(self):
        if self.order:
            return
        
        if not self.position:
            if self.rsi[0] < self.params.rsi_oversold:
                self.order = self.buy()
                self.trade_count += 1
        else:
            current_price = self.data.close[0]
            if current_price <= self.stop_loss or current_price >= self.take_profit:
                self.order = self.sell()


# ============================================================================
# DATA FETCHING
# ============================================================================

def fetch_binance_klines(symbol: str, interval: str = '1m', days: int = 30) -> List[List]:
    end_time = datetime.now(timezone.utc)
    start_time = end_time - timedelta(days=days)
    
    all_klines = []
    current_start = int(start_time.timestamp() * 1000)
    end_ms = int(end_time.timestamp() * 1000)
    
    logger.info(f"Fetching {days} days of {interval} klines for {symbol}...")
    
    while current_start < end_ms:
        url = "https://api.binance.com/api/v3/klines"
        params = {
            'symbol': symbol,
            'interval': interval,
            'startTime': current_start,
            'endTime': end_ms,
            'limit': 1000
        }
        
        try:
            response = requests.get(url, params=params, timeout=30)
            if response.status_code == 200:
                klines = response.json()
                if not klines:
                    break
                all_klines.extend(klines)
                current_start = klines[-1][0] + 1
            else:
                logger.error(f"Binance API error: {response.status_code}")
                break
        except Exception as e:
            logger.error(f"Error fetching klines: {e}")
            break
    
    logger.info(f"Fetched {len(all_klines)} klines for {symbol}")
    return all_klines


def klines_to_dataframe(klines: List[List]):
    try:
        import pandas as pd
    except ImportError:
        logger.error("pandas not installed")
        return None
    
    df = pd.DataFrame(klines, columns=[
        'timestamp', 'open', 'high', 'low', 'close', 'volume',
        'close_time', 'quote_volume', 'trades', 'taker_buy_base',
        'taker_buy_quote', 'ignore'
    ])
    
    df['datetime'] = pd.to_datetime(df['timestamp'], unit='ms')
    df.set_index('datetime', inplace=True)
    
    for col in ['open', 'high', 'low', 'close', 'volume']:
        df[col] = df[col].astype(float)
    
    return df[['open', 'high', 'low', 'close', 'volume']]


# ============================================================================
# BACKTESTING ENGINE
# ============================================================================

def run_single_backtest(symbol: str, df, rsi_oversold: int, rsi_overbought: int,
                        sl_mult: float, tp_mult: float, printlog: bool = False) -> Dict[str, Any]:
    cerebro = bt.Cerebro()
    
    cerebro.addstrategy(
        RSIStrategy,
        rsi_oversold=rsi_oversold,
        rsi_overbought=rsi_overbought,
        sl_mult=sl_mult,
        tp_mult=tp_mult,
        printlog=printlog
    )
    
    data = bt.feeds.PandasData(
        dataname=df,
        datetime=None,
        open='open',
        high='high',
        low='low',
        close='close',
        volume='volume',
        openinterest=-1
    )
    cerebro.adddata(data)
    
    cerebro.broker.setcash(INITIAL_CASH)
    cerebro.broker.setcommission(commission=COMMISSION)
    cerebro.addsizer(bt.sizers.PercentSizer, percents=10)
    
    cerebro.addanalyzer(btanalyzers.SharpeRatio, _name='sharpe', riskfreerate=0.0)
    cerebro.addanalyzer(btanalyzers.DrawDown, _name='drawdown')
    cerebro.addanalyzer(btanalyzers.TradeAnalyzer, _name='trades')
    
    results = cerebro.run()
    strat = results[0]
    
    final_value = cerebro.broker.getvalue()
    pnl = final_value - INITIAL_CASH
    pnl_pct = (pnl / INITIAL_CASH) * 100
    
    trade_analysis = strat.analyzers.trades.get_analysis()
    total_trades = trade_analysis.get('total', {}).get('total', 0) or 0
    won_trades = trade_analysis.get('won', {}).get('total', 0) or 0
    lost_trades = trade_analysis.get('lost', {}).get('total', 0) or 0
    
    win_rate = (won_trades / total_trades * 100) if total_trades > 0 else 0
    
    sharpe = strat.analyzers.sharpe.get_analysis()
    sharpe_ratio = sharpe.get('sharperatio', 0) or 0
    
    dd = strat.analyzers.drawdown.get_analysis()
    max_drawdown = dd.get('max', {}).get('drawdown', 0) or 0
    
    return {
        'symbol': symbol,
        'rsi_oversold': rsi_oversold,
        'rsi_overbought': rsi_overbought,
        'sl_multiplier': sl_mult,
        'tp_multiplier': tp_mult,
        'total_trades': total_trades,
        'won_trades': won_trades,
        'lost_trades': lost_trades,
        'win_rate': round(win_rate, 2),
        'pnl': round(pnl, 2),
        'pnl_pct': round(pnl_pct, 2),
        'sharpe_ratio': round(sharpe_ratio, 4) if sharpe_ratio else 0,
        'max_drawdown': round(max_drawdown, 2),
        'initial_capital': INITIAL_CASH,
        'final_capital': round(final_value, 2)
    }


def run_aggregated_optimization(symbol_dataframes: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Uruchamia optymalizacje na WSZYSTKICH symbolach i oblicza SREDNIA z wynikow
    Kazda kombinacja parametrow jest testowana na wszystkich symbolach,
    a wynik to srednia ze wszystkich symboli
    """
    results = []
    total_combinations = (
        len(RSI_OVERSOLD_RANGE) * 
        len(RSI_OVERBOUGHT_RANGE) * 
        len(SL_MULTIPLIERS) * 
        len(TP_MULTIPLIERS)
    )
    
    logger.info(f"\n{'='*60}")
    logger.info("RUNNING AGGREGATED OPTIMIZATION (AVERAGE OF ALL SYMBOLS)")
    logger.info(f"{'='*60}")
    logger.info(f"Testing {total_combinations} parameter combinations across {len(symbol_dataframes)} symbols...")
    
    count = 0
    for rsi_os in RSI_OVERSOLD_RANGE:
        for rsi_ob in RSI_OVERBOUGHT_RANGE:
            for sl_mult in SL_MULTIPLIERS:
                for tp_mult in TP_MULTIPLIERS:
                    count += 1
                    
                    # Testuj na wszystkich symbolach
                    symbol_results = []
                    for symbol, df in symbol_dataframes.items():
                        try:
                            result = run_single_backtest(
                                symbol=symbol, df=df,
                                rsi_oversold=rsi_os, rsi_overbought=rsi_ob,
                                sl_mult=sl_mult, tp_mult=tp_mult,
                                printlog=False
                            )
                            symbol_results.append(result)
                        except Exception as e:
                            logger.error(f"Error in backtest for {symbol}: {e}")
                    
                    # Oblicz srednia ze wszystkich symboli
                    if symbol_results:
                        avg_total_trades = sum(r['total_trades'] for r in symbol_results) / len(symbol_results)
                        avg_won_trades = sum(r['won_trades'] for r in symbol_results) / len(symbol_results)
                        avg_lost_trades = sum(r['lost_trades'] for r in symbol_results) / len(symbol_results)
                        avg_win_rate = sum(r['win_rate'] for r in symbol_results) / len(symbol_results)
                        avg_pnl = sum(r['pnl'] for r in symbol_results) / len(symbol_results)
                        avg_pnl_pct = sum(r['pnl_pct'] for r in symbol_results) / len(symbol_results)
                        avg_sharpe = sum(r['sharpe_ratio'] for r in symbol_results) / len(symbol_results)
                        avg_max_dd = sum(r['max_drawdown'] for r in symbol_results) / len(symbol_results)
                        avg_final_capital = sum(r['final_capital'] for r in symbol_results) / len(symbol_results)
                        
                        # Zapisz zagregowany wynik
                        aggregated_result = {
                            'symbol': 'AVG_ALL',
                            'rsi_oversold': rsi_os,
                            'rsi_overbought': rsi_ob,
                            'sl_multiplier': sl_mult,
                            'tp_multiplier': tp_mult,
                            'total_trades': int(round(avg_total_trades)),
                            'won_trades': int(round(avg_won_trades)),
                            'lost_trades': int(round(avg_lost_trades)),
                            'win_rate': round(avg_win_rate, 2),
                            'pnl': round(avg_pnl, 2),
                            'pnl_pct': round(avg_pnl_pct, 2),
                            'sharpe_ratio': round(avg_sharpe, 4),
                            'max_drawdown': round(avg_max_dd, 2),
                            'initial_capital': INITIAL_CASH,
                            'final_capital': round(avg_final_capital, 2)
                        }
                        results.append(aggregated_result)
                        
                        # Zapisz tez wyniki per-symbol dla referencji
                        for r in symbol_results:
                            results.append(r)
                    
                    if count % 20 == 0:
                        logger.info(f"Progress: {count}/{total_combinations}")
    
    return results


def save_results_to_supabase(results: List[Dict[str, Any]]) -> bool:
    if not SUPABASE_URL or not SUPABASE_KEY:
        logger.warning("Supabase credentials not configured")
        return False
    
    headers = {
        'apikey': SUPABASE_KEY,
        'Authorization': f'Bearer {SUPABASE_KEY}',
        'Content-Type': 'application/json',
        'Prefer': 'return=minimal'
    }
    
    run_time = datetime.now(timezone.utc).isoformat()
    for r in results:
        r['created_at'] = run_time
        r['lookback_days'] = LOOKBACK_DAYS
    
    url = f"{SUPABASE_URL}/rest/v1/rsi_backtest_results"
    
    try:
        response = requests.post(url, headers=headers, json=results, timeout=30)
        if response.status_code in [200, 201, 204]:
            logger.info(f"Saved {len(results)} backtest results to Supabase")
            return True
        else:
            logger.error(f"Error saving: {response.status_code} - {response.text}")
            return False
    except Exception as e:
        logger.error(f"Exception: {e}")
        return False


def get_best_aggregated_parameters(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Znajduje najlepsze parametry z ZAGREGOWANYCH wynikow (AVG_ALL)"""
    if not results:
        return {}
    
    # Filtruj tylko zagregowane wyniki
    avg_results = [r for r in results if r.get('symbol') == 'AVG_ALL' and r.get('total_trades', 0) >= 5]
    if not avg_results:
        return {}
    
    def score(r):
        return r['win_rate'] * 0.4 + r['pnl_pct'] * 0.4 + (r['sharpe_ratio'] * 10) * 0.2
    
    sorted_results = sorted(avg_results, key=score, reverse=True)
    return sorted_results[0] if sorted_results else {}


# ============================================================================
# MAIN
# ============================================================================

def main():
    logger.info("=" * 80)
    logger.info("RSI BACKTRADER - ANALYSIS STARTED (AGGREGATED MODE)")
    logger.info(f"Time: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}")
    logger.info("=" * 80)
    
    # ========================================
    # PART 1: Analyze REAL signals win rate (ALL SYMBOLS AGGREGATED)
    # ========================================
    real_stats = calculate_real_win_rate()
    if real_stats:
        save_real_win_rate_to_supabase(real_stats)
    
    # ========================================
    # PART 2: Run AGGREGATED parameter optimization
    # ========================================
    logger.info("\n" + "=" * 60)
    logger.info("FETCHING DATA FOR ALL SYMBOLS")
    logger.info("=" * 60)
    
    # Pobierz dane dla wszystkich symboli
    symbol_dataframes = {}
    for symbol in SYMBOLS:
        logger.info(f"Fetching data for {symbol}...")
        klines = fetch_binance_klines(symbol, interval='5m', days=LOOKBACK_DAYS)
        if klines:
            df = klines_to_dataframe(klines)
            if df is not None and not df.empty:
                symbol_dataframes[symbol] = df
                logger.info(f"  {symbol}: {len(df)} candles, {df.index[0]} to {df.index[-1]}")
            else:
                logger.error(f"Failed to create DataFrame for {symbol}")
        else:
            logger.error(f"No data for {symbol}")
    
    if not symbol_dataframes:
        logger.error("No data available for any symbol")
        return [], {}, real_stats
    
    # Uruchom zagregowana optymalizacje
    all_results = run_aggregated_optimization(symbol_dataframes)
    
    # Znajdz najlepsze zagregowane parametry
    best_params = get_best_aggregated_parameters(all_results)
    
    if all_results:
        save_results_to_supabase(all_results)
    
    # ========================================
    # SUMMARY
    # ========================================
    logger.info("\n" + "=" * 80)
    logger.info("ANALYSIS COMPLETE (AGGREGATED MODE)")
    logger.info("=" * 80)
    
    # Real signals summary - LACZNIE
    if real_stats:
        logger.info(f"\nREAL SIGNALS WIN RATE (ALL AGGREGATED): {real_stats.get('win_rate', 0):.1f}%")
        logger.info(f"   Trades: {real_stats.get('wins', 0)}W / {real_stats.get('losses', 0)}L")
        logger.info(f"   Avg PnL per Trade: {real_stats.get('avg_pnl_per_trade', 0):.4f}%")
    
    # Optimization summary - ZAGREGOWANY
    if best_params:
        logger.info("\n" + "=" * 60)
        logger.info("BEST PARAMETERS (AVERAGE OF ALL SYMBOLS)")
        logger.info("=" * 60)
        logger.info(f"   RSI: {best_params.get('rsi_oversold')}/{best_params.get('rsi_overbought')}")
        logger.info(f"   SL: {best_params.get('sl_multiplier')}x ATR")
        logger.info(f"   TP: {best_params.get('tp_multiplier')}x ATR")
        logger.info(f"   Avg Win Rate: {best_params.get('win_rate')}%")
        logger.info(f"   Avg PnL: {best_params.get('pnl_pct')}%")
        logger.info(f"   Avg Sharpe: {best_params.get('sharpe_ratio')}")
        logger.info(f"   Avg Trades: {best_params.get('total_trades')}")
    
    # Top 5 konfiguracji
    avg_results = [r for r in all_results if r.get('symbol') == 'AVG_ALL']
    if avg_results:
        logger.info("\n" + "=" * 60)
        logger.info("TOP 5 PARAMETER CONFIGURATIONS (BY SCORE)")
        logger.info("=" * 60)
        
        def score(r):
            return r['win_rate'] * 0.4 + r['pnl_pct'] * 0.4 + (r['sharpe_ratio'] * 10) * 0.2
        
        sorted_avg = sorted(avg_results, key=score, reverse=True)[:5]
        for i, r in enumerate(sorted_avg, 1):
            logger.info(f"  #{i}: RSI {r['rsi_oversold']}/{r['rsi_overbought']}, "
                       f"SL {r['sl_multiplier']}x, TP {r['tp_multiplier']}x | "
                       f"WR: {r['win_rate']}% | PnL: {r['pnl_pct']:.1f}%")
    
    logger.info(f"\nTotal backtest configurations: {len(all_results)}")
    logger.info(f"  - AVG_ALL (aggregated): {len(avg_results)}")
    logger.info(f"  - Per-symbol: {len(all_results) - len(avg_results)}")
    logger.info("=" * 80)
    
    return all_results, best_params, real_stats


if __name__ == '__main__':
    main()
