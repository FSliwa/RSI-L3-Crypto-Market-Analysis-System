"""
Signal Visualizer
Generuje wykresy PNG dla każdego sygnału LONG/SHORT
Pokazuje świece OHLCV + RSI + L3 patterns + markery
"""
import logging
from typing import Dict, List, Any
from datetime import datetime
import pandas as pd
import matplotlib
matplotlib.use('Agg')  # Backend bez GUI
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.patches import Rectangle
import numpy as np
from pathlib import Path

logger = logging.getLogger(__name__)


class SignalVisualizer:
    """
    Tworzy wykresy PNG dla sygnałów tradingowych
    """
    
    def __init__(self, output_dir: str = "charts"):
        """
        Args:
            output_dir: Folder do zapisu PNG (utworzy jeśli nie istnieje)
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(exist_ok=True)
        logger.info(f"📊 Visualizer initialized: {self.output_dir.absolute()}")
    
    def generate_signal_chart(
        self,
        candles: List[Dict],
        signal: Dict[str, Any],
        l3_metrics: Dict[str, Any],
        save: bool = True
    ) -> str:
        """
        Generuj wykres sygnału z OHLCV + RSI + L3 patterns
        
        Args:
            candles: Lista świec [{'timestamp': datetime, 'open': X, 'high': X, 'low': X, 'close': X, 'volume': X}]
            signal: Dict z sygnałem {'direction': 'long'/'short', 'rsi': X, 'reasons': [...], ...}
            l3_metrics: Dict z metrykami L3
            save: Czy zapisać plik PNG
            
        Returns:
            Ścieżka do pliku PNG
        """
        try:
            # Przygotuj DataFrame
            df = pd.DataFrame(candles[-100:])  # Ostatnie 100 świec
            df['datetime'] = pd.to_datetime(df['timestamp'], unit='ms')
            df.set_index('datetime', inplace=True)
            
            # Oblicz RSI dla wszystkich świec
            rsi_values = []
            for i in range(14, len(df) + 1):
                rsi_val = self._calculate_rsi(df['close'].iloc[:i].values)
                rsi_values.append(rsi_val)
            
            # Dopełnij RSI na początku
            rsi_series = [np.nan] * 13 + rsi_values
            df['rsi'] = rsi_series
            
            # Stwórz wykres (3 panele: OHLCV, L3 Imbalance, RSI)
            fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(16, 10), 
                                                 gridspec_kw={'height_ratios': [3, 1, 1]},
                                                 sharex=True)
            
            # ===== Panel 1: OHLCV Candlesticks =====
            self._plot_candlesticks(ax1, df)
            
            # Dodaj marker sygnału
            signal_time = df.index[-1]
            signal_price = df['close'].iloc[-1]
            
            if signal['direction'] == 'long':
                ax1.scatter(signal_time, signal_price, marker='^', s=300, 
                           color='green', edgecolors='black', linewidths=2, 
                           zorder=5, label='LONG Signal')
            else:
                ax1.scatter(signal_time, signal_price, marker='v', s=300,
                           color='red', edgecolors='black', linewidths=2,
                           zorder=5, label='SHORT Signal')
            
            # Dodaj L3 pattern markers
            self._add_l3_markers(ax1, df, l3_metrics, signal_time)
            
            ax1.set_ylabel('Price (USDT)', fontsize=12, fontweight='bold')
            ax1.legend(loc='upper left', fontsize=9)
            ax1.grid(True, alpha=0.3)
            
            # Tytuł z informacjami
            pair = signal.get('pair', 'BTCUSDT')
            title = f"{pair} {signal['direction'].upper()} Signal - {df.index[-1].strftime('%Y-%m-%d %H:%M')}\n"
            title += f"RSI: {signal.get('rsi', 0):.2f} | "
            title += f"L3 Score: {l3_metrics.get('total_score', 0)}/{l3_metrics.get('max_possible', 11)} | "
            title += f"Imbalance: {l3_metrics.get('raw_metrics', {}).get('imbalance_ratio', 0):.3f}"
            ax1.set_title(title, fontsize=14, fontweight='bold', pad=20)
            
            # ===== Panel 2: L3 Imbalance Ratio =====
            # Symulujemy historię imbalance (w rzeczywistości musiałbyś to trackować)
            imbalance_history = [l3_metrics.get('raw_metrics', {}).get('imbalance_ratio', 0)] * len(df)
            ax2.fill_between(df.index, 0, imbalance_history, 
                            where=np.array(imbalance_history) > 0,
                            color='green', alpha=0.3, label='Bid Imbalance')
            ax2.fill_between(df.index, 0, imbalance_history,
                            where=np.array(imbalance_history) < 0,
                            color='red', alpha=0.3, label='Ask Imbalance')
            ax2.axhline(0, color='black', linewidth=0.8)
            ax2.axhline(0.4, color='green', linestyle='--', alpha=0.5, label='Threshold +0.4')
            ax2.axhline(-0.4, color='red', linestyle='--', alpha=0.5, label='Threshold -0.4')
            ax2.set_ylabel('Imbalance', fontsize=10, fontweight='bold')
            ax2.legend(loc='upper left', fontsize=8)
            ax2.grid(True, alpha=0.3)
            ax2.set_ylim(-1, 1)
            
            # ===== Panel 3: RSI =====
            ax3.plot(df.index, df['rsi'], color='purple', linewidth=2, label='RSI(14)')
            ax3.axhline(70, color='red', linestyle='--', alpha=0.5, label='Overbought (70)')
            ax3.axhline(30, color='green', linestyle='--', alpha=0.5, label='Oversold (30)')
            ax3.axhline(50, color='gray', linestyle=':', alpha=0.3)
            ax3.fill_between(df.index, 30, 70, alpha=0.1, color='gray')
            ax3.set_ylabel('RSI', fontsize=10, fontweight='bold')
            ax3.set_xlabel('Time', fontsize=10, fontweight='bold')
            ax3.legend(loc='upper left', fontsize=8)
            ax3.grid(True, alpha=0.3)
            ax3.set_ylim(0, 100)
            
            # Format X axis
            ax3.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M'))
            ax3.xaxis.set_major_locator(mdates.MinuteLocator(interval=10))
            plt.setp(ax3.xaxis.get_majorticklabels(), rotation=45, ha='right')
            
            plt.tight_layout()
            
            # Zapisz plik
            if save:
                pair = signal.get('pair', 'BTCUSDT')
                filename = f"signal_{pair}_{signal['direction']}_{df.index[-1].strftime('%Y%m%d_%H%M%S')}.png"
                filepath = self.output_dir / filename
                plt.savefig(filepath, dpi=100, bbox_inches='tight')
                plt.close(fig)
                logger.info(f"📊 Chart saved: {filepath}")
                return str(filepath)
            
            return ""
            
        except Exception as e:
            logger.error(f"❌ Error generating chart: {e}", exc_info=True)
            return ""
    
    def _plot_candlesticks(self, ax, df: pd.DataFrame):
        """Narysuj świeczki OHLCV"""
        # Up candles (close > open)
        up = df[df['close'] >= df['open']]
        # Down candles (close < open)
        down = df[df['close'] < df['open']]
        
        width = 0.0003  # szerokość świecy (w dniach)
        width2 = 0.0001  # szerokość knota
        
        # Up candles - zielone
        ax.bar(up.index, up['close'] - up['open'], width, 
               bottom=up['open'], color='green', alpha=0.8, edgecolor='darkgreen')
        ax.bar(up.index, up['high'] - up['close'], width2,
               bottom=up['close'], color='green', alpha=0.8)
        ax.bar(up.index, up['open'] - up['low'], width2,
               bottom=up['low'], color='green', alpha=0.8)
        
        # Down candles - czerwone
        ax.bar(down.index, down['open'] - down['close'], width,
               bottom=down['close'], color='red', alpha=0.8, edgecolor='darkred')
        ax.bar(down.index, down['high'] - down['open'], width2,
               bottom=down['open'], color='red', alpha=0.8)
        ax.bar(down.index, down['close'] - down['low'], width2,
               bottom=down['low'], color='red', alpha=0.8)
    
    def _add_l3_markers(self, ax, df: pd.DataFrame, l3_metrics: Dict, signal_time):
        """Dodaj markery L3 patterns na wykresie"""
        raw = l3_metrics.get('raw_metrics', {})
        breakdown = l3_metrics.get('breakdown', {})
        
        # Pozycja markerów (nad ostatnią świecą)
        y_pos = df['high'].iloc[-1] * 1.005
        
        markers_text = []
        
        # Imbalance
        if 'imbalance' in breakdown:
            markers_text.append(f"📊 Imbalance: {raw.get('imbalance_ratio', 0):.3f}")
        
        # Delta
        if 'cumulative_delta' in breakdown:
            markers_text.append(f"Δ: {raw.get('cumulative_delta', 0):.0f}")
        
        # Absorption
        if 'absorption' in breakdown:
            abs_type = breakdown['absorption'].get('type', '')
            markers_text.append(f"💧 Absorption ({abs_type})")
        
        # Stacked/Iceberg
        if 'stacked_iceberg' in breakdown:
            stacked = breakdown['stacked_iceberg'].get('stacked', 0)
            icebergs = breakdown['stacked_iceberg'].get('icebergs', 0)
            if stacked > 0:
                markers_text.append(f"📚 Stacked: {stacked}")
            if icebergs > 0:
                markers_text.append(f"🧊 Iceberg: {icebergs}")
        
        # Momentum
        if 'imbalance_momentum' in breakdown:
            trend = breakdown['imbalance_momentum'].get('trend', '')
            markers_text.append(f"📈 Momentum: {trend}")
        
        # Dodaj tekst obok sygnału
        text = "\n".join(markers_text)
        ax.text(signal_time, y_pos, text, 
               fontsize=8, verticalalignment='bottom',
               bbox=dict(boxstyle='round,pad=0.5', facecolor='yellow', alpha=0.7))
    
    @staticmethod
    def _calculate_rsi(prices: np.ndarray, period: int = 14) -> float:
        """Oblicz RSI"""
        if len(prices) < period + 1:
            return 50.0
        
        deltas = np.diff(prices)
        gains = np.where(deltas > 0, deltas, 0)
        losses = np.where(deltas < 0, -deltas, 0)
        
        avg_gain = np.mean(gains[-period:])
        avg_loss = np.mean(losses[-period:])
        
        if avg_loss == 0:
            return 100.0
        
        rs = avg_gain / avg_loss
        rsi = 100 - (100 / (1 + rs))
        return float(rsi)


# Singleton instance
_visualizer = None

def get_visualizer(output_dir: str = "charts") -> SignalVisualizer:
    """Get or create visualizer instance"""
    global _visualizer
    if _visualizer is None:
        _visualizer = SignalVisualizer(output_dir)
    return _visualizer
