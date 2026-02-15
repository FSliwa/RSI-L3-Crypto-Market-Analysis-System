#!/usr/bin/env python3
"""
Backtrader Backtesting Engine for RSI L3 Orderbook Bot
Optimized for Raspberry Pi (Headless)
Uses EXACT logic from indicators.py
"""
import sys
import os
import argparse
import datetime
import logging
import pandas as pd
import numpy as np
import collections

# --- MONKEY PATCH FOR PYTHON 3.10+ ---
try:
    collections.Iterable = collections.abc.Iterable
except AttributeError:
    pass
# -------------------------------------

# --- HEADLESS PLOTTING SETUP ---
import matplotlib
matplotlib.use('Agg') # Must be before importing pyplot
import matplotlib.pyplot as plt

try:
    import backtrader as bt
    import backtrader.analyzers as btanalyzers
except ImportError:
    print("CRITICAL: 'backtrader' is not installed.")
    print("Please install it: pip install backtrader")
    sys.exit(1)

try:
    import ccxt
except ImportError:
    print("CRITICAL: 'ccxt' is not installed.")
    print("Please install it: pip install ccxt")
    sys.exit(1)

# Import Bot Config & Indicators
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
try:
    from .config.legacy_config import Settings
    from indicators import IndicatorsCalculator
    bot_settings = Settings()
except ImportError as e:
    print(f"CRITICAL: Could not import bot modules: {e}")
    sys.exit(1)

# Configure Logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("backtest.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("BacktestEngine")

class RSI_L3_Strategy(bt.Strategy):
    """
    Exact implementation of bot.py logic using IndicatorsCalculator.
    """
    params = (
        ('conn_name', 'binance'),
    )

    def __init__(self):
        self.dataclose = self.datas[0].close
        self.datahigh = self.datas[0].high
        self.datalow = self.datas[0].low
        self.datavolume = self.datas[0].volume
        
        self.order = None
        self.buyprice = None
        self.buycomm = None

    def log(self, txt, dt=None):
        dt = dt or self.datas[0].datetime.datetime(0)
        logger.info(f'{dt.isoformat()}, {txt}')

    def notify_order(self, order):
        if order.status in [order.Submitted, order.Accepted]:
            return

        if order.status in [order.Completed]:
            if order.isbuy():
                self.log(f'BUY EXECUTED, Price: {order.executed.price:.2f}, Cost: {order.executed.value:.2f}, Comm: {order.executed.comm:.2f}')
                self.buyprice = order.executed.price
                self.buycomm = order.executed.comm
            elif order.issell():
                self.log(f'SELL EXECUTED, Price: {order.executed.price:.2f}, Cost: {order.executed.value:.2f}, Comm: {order.executed.comm:.2f}')
            self.bar_executed = len(self)

        elif order.status in [order.Canceled, order.Margin, order.Rejected]:
            self.log(f'Order Canceled/Margin/Rejected: {order.info}')
        
        self.order = None

    def notify_trade(self, trade):
        if not trade.isclosed:
            return
        self.log(f'OPERATION PROFIT, GROSS {trade.pnl:.2f}, NET {trade.pnlcomm:.2f}')

    def next(self):
        # We need enough history for indicators (max lookback approx 100)
        if len(self) < 100:
            return

        if self.order:
            return

        # Fetch history from Backtrader data feed
        # .get(ago=0, size=N) returns list/array in chronological order (oldest -> newest)
        closes = list(self.dataclose.get(ago=0, size=100))
        highs = list(self.datahigh.get(ago=0, size=100))
        lows = list(self.datalow.get(ago=0, size=100))
        volumes = list(self.datavolume.get(ago=0, size=100))

        # --- CALCULATE INDICATORS (Using user's class) ---
        rsi_period = bot_settings.RSI_PERIOD
        
        # Calculate current RSI
        rsi = IndicatorsCalculator.calculate_rsi(closes, rsi_period)
        
        # Calculate RSI history for dynamic thresholds (last 30 bars)
        rsi_history = []
        for i in range(min(30, len(closes))):
            # simulate calculating RSI at each past point
            idx = len(closes) - 30 + i
            if idx > rsi_period + 1:
                # Optimized slice
                # in real bot it is iterative, here we re-calc. 
                # For speed in python loop, this might be slow if history is huge, but for 30 its fine.
                past_closes = closes[:idx+1]
                rsi_val = IndicatorsCalculator.calculate_rsi(past_closes, rsi_period)
                rsi_history.append(rsi_val)

        # Dynamic Thresholds
        dynamic_thresholds = IndicatorsCalculator.get_dynamic_rsi_threshold(
            rsi_history,
            lookback=bot_settings.RSI_DYNAMIC_LOOKBACK,
            base_oversold=bot_settings.RSI_OVERSOLD,
            base_overbought=bot_settings.RSI_OVERBOUGHT,
            extreme_oversold=bot_settings.RSI_EXTREME_OVERSOLD,
            extreme_overbought=bot_settings.RSI_EXTREME_OVERBOUGHT,
            adjustment=bot_settings.RSI_DYNAMIC_ADJUSTMENT
        )

        # --- SIGNAL LOGIC (Simplified from bot.py check_long_conditions_v2) ---
        
        # BUY LOGIC
        if not self.position:
            # 1. Check Oversold
            if rsi < dynamic_thresholds['oversold_threshold']:
                # 2. Check Structure (Divergence/Failure Swing)
                if bot_settings.RSI_FAILURE_SWING_REQUIRED:
                    rsi_structure = IndicatorsCalculator.validate_rsi_structure(
                        rsi_history, 
                        closes[-len(rsi_history):], 
                        direction='long',
                        lookback=bot_settings.RSI_DIVERGENCE_LOOKBACK,
                        oversold=bot_settings.RSI_OVERSOLD,
                        overbought=bot_settings.RSI_OVERBOUGHT
                    )
                    valid_structure = rsi_structure['valid']
                    reason = rsi_structure['reason']
                else:
                    valid_structure = True
                    reason = "Structure check disabled"

                if valid_structure:
                    self.log(f"BUY SIGNAL | RSI={rsi:.2f} (<{dynamic_thresholds['oversold_threshold']:.1f}) | {reason}")
                    
                    # Size: Use 95% of cash
                    cash = self.broker.get_cash()
                    size = (cash * 0.95) / closes[-1]
                    self.order = self.buy(size=size)

        # SELL LOGIC
        else:
            # 1. Check Overbought
            if rsi > dynamic_thresholds['overbought_threshold']:
                if bot_settings.RSI_FAILURE_SWING_REQUIRED:
                     rsi_structure = IndicatorsCalculator.validate_rsi_structure(
                        rsi_history, 
                        closes[-len(rsi_history):], 
                        direction='short',
                        lookback=bot_settings.RSI_DIVERGENCE_LOOKBACK,
                        oversold=bot_settings.RSI_OVERSOLD,
                        overbought=bot_settings.RSI_OVERBOUGHT
                    )
                     valid_structure = rsi_structure['valid']
                     reason = rsi_structure['reason']
                else:
                    valid_structure = True
                    reason = "Structure check disabled"

                if valid_structure:
                    self.log(f"SELL SIGNAL | RSI={rsi:.2f} (>{dynamic_thresholds['overbought_threshold']:.1f}) | {reason}")
                    self.order = self.sell(size=self.position.size)

def fetch_data(symbol, timeframe, days):
    """ Fetch OHLCV from Binance via ccxt """
    logger.info(f"Fetching data for {symbol} ({timeframe}) - Last {days} days...")
    exchange = ccxt.binance()
    limit = 1000
    since = exchange.milliseconds() - (days * 24 * 60 * 60 * 1000)
    
    all_candles = []
    
    while True:
        try:
            candles = exchange.fetch_ohlcv(symbol, timeframe, since, limit)
            if not candles: break
            
            all_candles.extend(candles)
            since = candles[-1][0] + 1
            if len(candles) < limit: break
            
        except Exception as e:
            logger.error(f"Fetch Error: {e}")
            break
            
    if not all_candles:
        return pd.DataFrame()
        
    df = pd.DataFrame(all_candles, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
    df.set_index('timestamp', inplace=True)
    df = df[~df.index.duplicated(keep='first')]
    
    # Ensure numeric columns (pandas update fix)
    cols = ['open', 'high', 'low', 'close', 'volume']
    df[cols] = df[cols].apply(pd.to_numeric)
    
    return df

def run_backtest(symbol='ETH/USDT', days=7, plot=False):
    cerebro = bt.Cerebro()
    cerebro.addstrategy(RSI_L3_Strategy)

    df = fetch_data(symbol, bot_settings.TIMEFRAME, days)
    if df.empty:
        logger.error("No data.")
        return

    data = bt.feeds.PandasData(dataname=df)
    cerebro.adddata(data)

    cerebro.broker.setcash(bot_settings.ACCOUNT_BALANCE)
    cerebro.broker.setcommission(commission=0.001)

    cerebro.addanalyzer(btanalyzers.SharpeRatio, _name='sharpe')
    cerebro.addanalyzer(btanalyzers.DrawDown, _name='drawdown')
    cerebro.addanalyzer(btanalyzers.TradeAnalyzer, _name='trades')

    logger.info(f'Starting Value: {cerebro.broker.getvalue():.2f}')
    results = cerebro.run()
    strat = results[0]
    final_value = cerebro.broker.getvalue()
    logger.info(f'Final Value: {final_value:.2f}')
    
    # Results Report
    print("\n" + "="*40)
    print(f" BACKTEST RESULTS: {symbol}")
    print("="*40)
    print(f"Days Analyzed: {days}")
    print(f"Initial Balance: {bot_settings.ACCOUNT_BALANCE:.2f}")
    print(f"Final Balance:   {final_value:.2f}")
    print(f"Return:          {((final_value - bot_settings.ACCOUNT_BALANCE)/bot_settings.ACCOUNT_BALANCE)*100:.2f}%")
    
    ta = strat.analyzers.trades.get_analysis()
    total_trades = ta.get('total', {}).get('total', 0)
    if total_trades > 0:
        won = ta.get('won', {}).get('total', 0)
        lost = ta.get('lost', {}).get('total', 0)
        print(f"Total Trades:    {total_trades}")
        print(f"Win Rate:        {(won/total_trades)*100:.1f}% ({won} Won / {lost} Lost)")
        print(f"Max Drawdown:    {strat.analyzers.drawdown.get_analysis()['max']['drawdown']:.2f}%")
    else:
        print("No trades executed.")
    print("="*40 + "\n")

    if plot:
        logger.info("Generating chart.png...")
        try:
            fig = cerebro.plot(style='candlestick', barup='green', bardown='red', volume=False)[0][0]
            fig.set_size_inches(18, 10)
            fig.savefig('backtest_chart.png')
            logger.info("Chart saved to backtest_chart.png")
        except Exception as e:
            logger.error(f"Plotting failed: {e}")

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--symbol', default='ETH/USDT')
    parser.add_argument('--days', type=int, default=3)
    parser.add_argument('--plot', action='store_true')
    args = parser.parse_args()
    
    run_backtest(args.symbol, args.days, args.plot)
