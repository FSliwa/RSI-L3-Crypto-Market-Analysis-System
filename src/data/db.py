import logging
from typing import List, Dict, Any, Optional
from supabase import create_client, Client
from src.config.legacy_config import get_settings
from datetime import datetime

logger = logging.getLogger("TitanDB")
settings = get_settings()

class Database:
    def __init__(self):
        self.client: Optional[Client] = None
        try:
            if settings.SUPABASE_URL and settings.SUPABASE_SERVICE_ROLE_KEY:
                self.client = create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_ROLE_KEY)
                logger.info("✅ Connected to Supabase (REST)")
            else:
                logger.warning("⚠️ Supabase credentials missing!")
        except Exception as e:
            logger.error(f"❌ Supabase connection failed: {e}")

    async def connect(self):
        # No-op for REST, but kept for interface compatibility if needed
        pass

    async def disconnect(self):
        pass

    def _calculate_trade_stats(self, trades: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Calculates detailed performance stats from raw trades (V2.0 Logic).
        """
        if not trades:
            return {}
            
        wins = [t for t in trades if t['pnl'] > 0]
        losses = [t for t in trades if t['pnl'] < 0]
        
        # Hourly Performance
        hourly_perf = {}
        for t in trades:
            # Parse created_at if string
            created_at = t['created_at']
            if isinstance(created_at, str):
                try:
                    created_at = datetime.fromisoformat(created_at.replace('Z', '+00:00'))
                except:
                    pass
            
            # Ensure created_at is a datetime object
            if not isinstance(created_at, datetime):
                continue

            hour = created_at.hour
            if hour not in hourly_perf: hourly_perf[hour] = {'wins': 0, 'total': 0}
            hourly_perf[hour]['total'] += 1
            if t['pnl'] > 0: hourly_perf[hour]['wins'] += 1
            
        best_hour = 0
        best_win_rate = 0.0
        for hour, perf in hourly_perf.items():
            wr = perf['wins'] / perf['total'] if perf['total'] >= 5 else 0
            if wr > best_win_rate:
                best_win_rate = wr
                best_hour = hour
                
        # Streaks
        streak_count = 0
        streak_type = 'neutral'
        if trades:
            recent = trades[:10]
            streak_type = 'win' if recent[0]['pnl'] > 0 else 'loss'
            for t in recent:
                if (streak_type == 'win' and t['pnl'] > 0) or (streak_type == 'loss' and t['pnl'] <= 0):
                    streak_count += 1
                else:
                    break
                    
        total_pnl = sum(t['pnl'] for t in trades)
        avg_win = sum(t['pnl'] for t in wins) / len(wins) if wins else 0
        avg_loss = sum(abs(t['pnl']) for t in losses) / len(losses) if losses else 0
        
        return {
            "totalTrades": len(trades),
            "winRate": round(len(wins) / len(trades) * 100, 1),
            "totalPnL": round(total_pnl, 2),
            "avgWin": round(avg_win, 2),
            "avgLoss": round(avg_loss, 2),
            "bestTrade": round(max(t['pnl'] for t in trades), 2) if trades else 0,
            "worstTrade": round(min(t['pnl'] for t in trades), 2) if trades else 0,
            "bestHourUTC": f"{best_hour:02d}:00-{best_hour+1:02d}:00" if best_win_rate >= 0.6 else None,
            "currentStreak": f"{streak_count} {streak_type.upper()}" if streak_count >= 3 else None
        }

    async def fetch_token_performance_stats(self, symbol: str) -> Dict[str, Any]:
        """
        Fetches raw trades and returns calculated stats.
        """
        trades = await self.fetch_historical_trades(symbol)
        return self._calculate_trade_stats(trades)

    async def fetch_historical_trades(self, symbol: str, limit: int = 5000) -> List[Dict[str, Any]]:
        """
        Fetches historical trades for a symbol to analyze past performance.
        """
        if not self.client: return []
        
        try:
            # Supabase query
            response = self.client.table('trades')\
                .select('symbol, trade_type, price, amount, pnl, created_at, source, emotion')\
                .eq('symbol', f"{symbol}/USDT")\
                .not_.is_('pnl', 'null')\
                .order('created_at', desc=True)\
                .limit(limit)\
                .execute()
            return response.data
        except Exception as e:
            logger.error(f"❌ Error fetching trades: {e}")
            return []

    async def fetch_past_signals(self, symbol: str, limit: int = 100, source: str = None) -> List[Dict[str, Any]]:
        """
        Fetches past AI signals for context.
        """
        if not self.client: return []
        
        try:
            query = self.client.table('trading_signals')\
                .select('symbol, signal_type, strength, confidence_score, price_target, created_at, ai_analysis')\
                .eq('symbol', symbol)
            
            if source:
                query = query.eq('source', source)
                
            response = query.order('created_at', desc=True).limit(limit).execute()
            return response.data
        except Exception as e:
            logger.error(f"❌ Error fetching signals: {e}")
            return []

    async def fetch_neuroflow_reasoning(self, symbol: str) -> Optional[Dict[str, Any]]:
        """
        Fetches the latest NeuroFlow V3 reasoning snapshot (System 1 & 2 insights).
        """
        if not self.client: return None
        
        try:
            # Query the latest entry for the symbol
            response = self.client.table('neuroflow_reasoning')\
                .select('*')\
                .eq('symbol', symbol)\
                .order('created_at', desc=True)\
                .limit(1)\
                .execute()
                
            if response.data:
                return response.data[0]
            return None
        except Exception as e:
            logger.error(f"❌ Error fetching NeuroFlow reasoning: {e}")
            return None

    async def save_signal(self, signal_data: Dict[str, Any]):
        """
        Saves a newly generated signal to the database.
        """
        if not self.client: return
        
        try:
            # Archive old signals
            self.client.table('trading_signals')\
                .update({'is_active': False})\
                .eq('symbol', signal_data['symbol'])\
                .eq('source', 'titan_v3')\
                .execute()
                
            # Insert new signal
            data = {
                'symbol': signal_data['symbol'],
                'signal_type': signal_data['action'].lower(),
                'strength': signal_data['confidence'] / 100.0,
                'confidence_score': signal_data['confidence'],
                'price_target': signal_data['entryPrice'],
                'take_profit': signal_data['takeProfitPrice'],
                'stop_loss': signal_data['stopLossPrice'],
                'ai_analysis': signal_data['reasoning'],
                'source': 'titan_v3',
                'duration': signal_data['duration'],
                'is_active': True,
                'market_sentiment': 'neutral',
                'technical_analysis': 'Multi-Agent Consensus',
                'historical_insight': 'Verified by Audit Board'
            }
            
            self.client.table('trading_signals').insert(data).execute()
            logger.info(f"✅ Saved signal for {signal_data['symbol']}")
        except Exception as e:
            logger.error(f"❌ Error saving signal: {e}")

    async def fetch_last_analysis_times(self, symbols: List[str]) -> Dict[str, Any]:
        """
        Fetches the last analysis timestamp for a list of symbols.
        Used for Smart Rotation (prioritizing stale assets).
        """
        if not self.client or not symbols: return {}
        
        try:
            # Fetch recent signals for these symbols
            response = self.client.table('trading_signals')\
                .select('symbol, created_at')\
                .in_('symbol', symbols)\
                .order('created_at', desc=True)\
                .limit(100)\
                .execute()
                
            last_times = {}
            for row in response.data:
                sym = row['symbol']
                # Keep the latest one
                if sym not in last_times:
                    last_times[sym] = row['created_at']
            return last_times
        except Exception as e:
            logger.error(f"❌ Error fetching analysis times: {e}")
            return {}

# Global DB instance
db = Database()
