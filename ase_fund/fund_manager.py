"""
ASE Investment Funds - Fund Manager
Handles equity tracking, position sizing with leverage, and risk management
"""

import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timedelta
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN
import asyncio

from config import get_settings
from .primexbt_symbols import get_max_leverage, is_valid_symbol, get_all_symbols

settings = get_settings()

logger = logging.getLogger("ASEFundManager")


@dataclass
class FundSettings:
    """Fund configuration from Supabase"""
    fund_name: str = "ASE Investment Funds"
    is_active: bool = True
    
    # Risk Management
    daily_profit_target_pct: float = 3.0
    daily_max_loss_pct: float = 5.0
    weekly_max_loss_pct: float = 10.0
    monthly_max_loss_pct: float = 20.0
    
    # Position Sizing - OPTIMIZED FOR 15-MIN SCALPING
    default_tp_pct: float = 2.0  # 2% TP for 15-min scalping
    default_sl_pct: float = 1.5  # 1.5% SL for 15-min scalping
    max_position_size_pct: float = 5.0
    min_position_size_usd: float = 50.0
    max_position_size_usd: float = 10000.0
    max_open_positions: int = 5
    
    # Leverage - System automatycznie wybiera MAX dla każdego symbolu
    use_max_leverage: bool = True  # TRUE = zawsze max leverage per symbol
    margin_type: str = "isolated"
    
    # Trading Style
    trading_style: str = "hybrid"
    min_confidence_threshold: int = 60
    allowed_actions: List[str] = None
    allowed_symbols: List[str] = None
    blacklisted_symbols: List[str] = None
    
    # Timing
    trading_hours_enabled: bool = False
    pause_on_high_volatility: bool = False
    volatility_threshold_pct: float = 8.0
    
    # Advanced
    use_trailing_stop: bool = False
    trailing_stop_pct: float = 1.5
    use_partial_tp: bool = False
    cooldown_after_loss_min: int = 30

    def __post_init__(self):
        if self.allowed_actions is None:
            self.allowed_actions = ['BUY', 'SELL']
        if self.blacklisted_symbols is None:
            self.blacklisted_symbols = []


@dataclass
class EquitySnapshot:
    """Current fund equity state"""
    total_equity_usd: float
    available_balance_usd: float
    unrealized_pnl_usd: float = 0.0
    margin_used_usd: float = 0.0
    open_positions_count: int = 0
    daily_pnl_usd: float = 0.0
    daily_pnl_pct: float = 0.0
    peak_equity_usd: float = 0.0
    drawdown_from_peak_pct: float = 0.0
    timestamp: datetime = None
    
    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.utcnow()
        if self.peak_equity_usd == 0:
            self.peak_equity_usd = self.total_equity_usd
        if self.total_equity_usd > 0 and self.peak_equity_usd > self.total_equity_usd:
            self.drawdown_from_peak_pct = ((self.peak_equity_usd - self.total_equity_usd) / self.peak_equity_usd) * 100


@dataclass
class PositionCalculation:
    """Calculated position for a signal"""
    symbol: str
    action: str
    
    # Position sizing
    position_size_tokens: float
    position_size_usd: float
    position_size_pct_equity: float
    
    # Leverage
    leverage: float
    margin_required_usd: float
    effective_exposure_usd: float
    
    # Price levels
    entry_price: float
    stop_loss_price: float
    take_profit_price: float
    stop_loss_pct: float
    take_profit_pct: float
    
    # Risk metrics
    risk_reward_ratio: float
    max_loss_usd: float
    expected_profit_usd: float
    kelly_criterion: float
    position_risk_pct: float
    
    # Validation
    is_valid: bool = True
    rejection_reason: str = None


class ASEFundManager:
    """
    Manages the ASE Investment Fund private trading system.
    Equity is updated manually via dashboard or API endpoint.
    """
    
    def __init__(self):
        self.client = None
        self.settings: FundSettings = FundSettings()
        self.current_equity: EquitySnapshot = None
        self._initialized = False
        
    async def initialize(self):
        """Initialize connection to Supabase and load settings"""
        if self._initialized:
            return
            
        try:
            from supabase import create_client
            self.client = create_client(
                settings.SUPABASE_URL,
                settings.SUPABASE_SERVICE_ROLE_KEY
            )
            
            await self.load_settings()
            
            # Fetch current equity from database
            await self.get_equity_snapshot()
            
            self._initialized = True
            logger.info("✅ ASE Fund Manager initialized")
        except Exception as e:
            logger.error(f"❌ Failed to initialize ASE Fund Manager: {e}")
            raise
    
    async def load_settings(self) -> FundSettings:
        """Load fund settings from Supabase"""
        if not self.client:
            return self.settings
            
        try:
            result = self.client.table('ase_fund_settings_v4')\
                .select('*')\
                .eq('is_active', True)\
                .limit(1)\
                .execute()
                
            if result.data:
                row = result.data[0]
                self.settings = FundSettings(
                    fund_name=row.get('fund_name', 'ASE Investment Funds'),
                    is_active=row.get('is_active', True),
                    daily_profit_target_pct=float(row.get('daily_profit_target_pct', 3.0)),
                    daily_max_loss_pct=float(row.get('daily_max_loss_pct', 5.0)),
                    weekly_max_loss_pct=float(row.get('weekly_max_loss_pct', 10.0)),
                    monthly_max_loss_pct=float(row.get('monthly_max_loss_pct', 20.0)),
                    default_tp_pct=float(row.get('default_tp_pct', 3.0)),
                    default_sl_pct=float(row.get('default_sl_pct', 5.0)),
                    max_position_size_pct=float(row.get('max_position_size_pct', 5.0)),
                    min_position_size_usd=float(row.get('min_position_size_usd', 50.0)),
                    max_position_size_usd=float(row.get('max_position_size_usd', 10000.0)),
                    max_open_positions=int(row.get('max_open_positions', 5)),
                    use_max_leverage=row.get('use_max_leverage', True),
                    margin_type=row.get('margin_type', 'isolated'),
                    trading_style=row.get('trading_style', 'hybrid'),
                    min_confidence_threshold=int(row.get('min_confidence_threshold', 60)),
                    allowed_actions=row.get('allowed_actions', ['BUY', 'SELL']),
                    allowed_symbols=row.get('allowed_symbols'),
                    blacklisted_symbols=row.get('blacklisted_symbols', []),
                    trading_hours_enabled=row.get('trading_hours_enabled', False),
                    pause_on_high_volatility=row.get('pause_on_high_volatility', False),
                    volatility_threshold_pct=float(row.get('volatility_threshold_pct', 8.0)),
                    use_trailing_stop=row.get('use_trailing_stop', False),
                    trailing_stop_pct=float(row.get('trailing_stop_pct', 1.5)),
                    use_partial_tp=row.get('use_partial_tp', False),
                    cooldown_after_loss_min=int(row.get('cooldown_after_loss_min', 30))
                )
                leverage_mode = "MAX per symbol" if self.settings.use_max_leverage else "1x"
                logger.info(f"📋 Loaded settings: {self.settings.fund_name}, Leverage: {leverage_mode}")
            else:
                logger.warning("⚠️ No active settings found, using defaults")
                
        except Exception as e:
            logger.error(f"❌ Failed to load settings: {e}")
            
        return self.settings
    
    async def get_equity_snapshot(self) -> EquitySnapshot:
        """
        Get current equity snapshot.
        
        Priority:
        1. ase_fund_daily_summary_v4 (today's record) - PRIMARY SOURCE
        2. ase_fund_equity_snapshots_v4 (fallback)
        """
        if not self.client:
            logger.error("❌ No Supabase client")
            return None
        
        # Try to get from daily summary first (PRIMARY)
        try:
            from datetime import date
            today = date.today().isoformat()
            
            result = self.client.table('ase_fund_daily_summary_v4')\
                .select('*')\
                .eq('date', today)\
                .limit(1)\
                .execute()
                
            if result.data:
                row = result.data[0]
                # Use ending_equity if available, otherwise starting_equity
                equity_usd = float(row.get('ending_equity_usd') or row.get('starting_equity_usd', 0))
                peak_equity = float(row.get('peak_equity_usd', equity_usd))
                
                self.current_equity = EquitySnapshot(
                    total_equity_usd=equity_usd,
                    available_balance_usd=equity_usd * 0.95,  # Estimate 5% in margin
                    unrealized_pnl_usd=float(row.get('unrealized_pnl_usd', 0)),
                    margin_used_usd=equity_usd * 0.05,
                    open_positions_count=int(row.get('trades_executed', 0)),
                    daily_pnl_usd=float(row.get('daily_pnl_usd', 0)),
                    daily_pnl_pct=float(row.get('daily_pnl_pct', 0)),
                    peak_equity_usd=peak_equity,
                    drawdown_from_peak_pct=float(row.get('max_drawdown_pct', 0))
                )
                
                logger.info(f"💰 Fund Equity (from daily_summary): ${self.current_equity.total_equity_usd:,.2f} | Daily PnL: {self.current_equity.daily_pnl_pct:+.2f}%")
                return self.current_equity
                
        except Exception as e:
            logger.warning(f"⚠️ Could not fetch from daily_summary: {e}")
        
        # Fallback to equity_snapshots
        try:
            result = self.client.table('ase_fund_equity_snapshots_v4')\
                .select('*')\
                .order('timestamp', desc=True)\
                .limit(1)\
                .execute()
                
            if result.data:
                row = result.data[0]
                self.current_equity = EquitySnapshot(
                    total_equity_usd=float(row.get('total_equity_usd', 0)),
                    available_balance_usd=float(row.get('available_balance_usd', 0)),
                    unrealized_pnl_usd=float(row.get('unrealized_pnl_usd', 0)),
                    margin_used_usd=float(row.get('margin_used_usd', 0)),
                    open_positions_count=int(row.get('open_positions_count', 0)),
                    daily_pnl_usd=float(row.get('daily_pnl_usd', 0)),
                    daily_pnl_pct=float(row.get('daily_pnl_pct', 0)),
                    peak_equity_usd=float(row.get('peak_equity_usd', 0)),
                    drawdown_from_peak_pct=float(row.get('drawdown_from_peak_pct', 0))
                )
                
                logger.info(f"💰 Fund Equity (from snapshots): ${self.current_equity.total_equity_usd:,.2f}")
                return self.current_equity
            else:
                logger.warning("⚠️ No equity data. Add record to ase_fund_daily_summary_v4 or call /update-equity")
                return None
                
        except Exception as e:
            logger.error(f"❌ Failed to fetch equity: {e}")
            return None
    
    async def get_daily_summary(self, target_date: str = None) -> Dict[str, Any]:
        """
        Get daily summary for a specific date.
        
        Args:
            target_date: Date in YYYY-MM-DD format (defaults to today)
        """
        if not self.client:
            return None
            
        try:
            from datetime import date
            if target_date is None:
                target_date = date.today().isoformat()
            
            result = self.client.table('ase_fund_daily_summary_v4')\
                .select('*')\
                .eq('date', target_date)\
                .limit(1)\
                .execute()
                
            if result.data:
                return result.data[0]
            return None
            
        except Exception as e:
            logger.error(f"❌ Failed to fetch daily summary: {e}")
            return None
    
    async def update_daily_summary(
        self,
        starting_equity: float = None,
        ending_equity: float = None,
        realized_pnl: float = None,
        signals_generated: int = None,
        trades_executed: int = None,
        winning_trades: int = None,
        losing_trades: int = None
    ) -> Dict[str, Any]:
        """
        Update or create today's daily summary record.
        
        This is the PRIMARY way to set equity for the ASE Fund system.
        """
        if not self.client:
            return None
            
        try:
            from datetime import date
            today = date.today().isoformat()
            
            # Check if record exists
            existing = await self.get_daily_summary(today)
            
            if existing:
                # Update existing record
                update_data = {"updated_at": "now()"}
                
                if ending_equity is not None:
                    update_data["ending_equity_usd"] = ending_equity
                    # Update peak if new high
                    if ending_equity > float(existing.get('peak_equity_usd', 0)):
                        update_data["peak_equity_usd"] = ending_equity
                    # Calculate daily PnL
                    start = float(existing.get('starting_equity_usd', ending_equity))
                    if start > 0:
                        update_data["daily_pnl_usd"] = ending_equity - start
                        update_data["daily_pnl_pct"] = ((ending_equity - start) / start) * 100
                
                if realized_pnl is not None:
                    update_data["realized_pnl_usd"] = realized_pnl
                if signals_generated is not None:
                    update_data["signals_generated"] = signals_generated
                if trades_executed is not None:
                    update_data["trades_executed"] = trades_executed
                if winning_trades is not None:
                    update_data["winning_trades"] = winning_trades
                if losing_trades is not None:
                    update_data["losing_trades"] = losing_trades
                    # Calculate win rate
                    total = (winning_trades or 0) + (losing_trades or 0)
                    if total > 0:
                        update_data["win_rate_pct"] = (winning_trades / total) * 100
                
                result = self.client.table('ase_fund_daily_summary_v4')\
                    .update(update_data)\
                    .eq('date', today)\
                    .execute()
                    
                logger.info(f"📊 Updated daily summary for {today}")
                return result.data[0] if result.data else None
                
            else:
                # Create new record
                insert_data = {
                    "date": today,
                    "starting_equity_usd": starting_equity or ending_equity or 0,
                    "ending_equity_usd": ending_equity or starting_equity or 0,
                    "peak_equity_usd": max(starting_equity or 0, ending_equity or 0),
                    "lowest_equity_usd": min(starting_equity or 0, ending_equity or 0) if starting_equity and ending_equity else (starting_equity or ending_equity or 0),
                    "daily_pnl_usd": 0,
                    "daily_pnl_pct": 0,
                    "realized_pnl_usd": realized_pnl or 0,
                    "signals_generated": signals_generated or 0,
                    "trades_executed": trades_executed or 0,
                    "winning_trades": winning_trades or 0,
                    "losing_trades": losing_trades or 0,
                    "win_rate_pct": 0
                }
                
                result = self.client.table('ase_fund_daily_summary_v4')\
                    .insert(insert_data)\
                    .execute()
                    
                logger.info(f"📊 Created daily summary for {today}: ${starting_equity or ending_equity:,.2f}")
                return result.data[0] if result.data else None
                
        except Exception as e:
            logger.error(f"❌ Failed to update daily summary: {e}")
            return None
    
    async def increment_signal_count(self):
        """Increment signals_generated counter for today"""
        try:
            from datetime import date
            today = date.today().isoformat()
            
            existing = await self.get_daily_summary(today)
            if existing:
                current = int(existing.get('signals_generated', 0))
                await self.update_daily_summary(signals_generated=current + 1)
        except Exception as e:
            logger.debug(f"Could not increment signal count: {e}")
    
    async def update_equity(self, equity_usd: float, available_usd: float = None) -> EquitySnapshot:
        """
        Manually update equity (called from dashboard/API).
        
        Args:
            equity_usd: Total account equity in USD
            available_usd: Available balance (defaults to 95% of equity if not provided)
        """
        if available_usd is None:
            available_usd = equity_usd * 0.95  # Assume 5% in margin
        
        # Get previous peak for drawdown calculation
        peak_equity = await self._get_peak_equity()
        if peak_equity < equity_usd:
            peak_equity = equity_usd
        
        drawdown = ((peak_equity - equity_usd) / peak_equity * 100) if peak_equity > 0 else 0
        
        self.current_equity = EquitySnapshot(
            total_equity_usd=equity_usd,
            available_balance_usd=available_usd,
            unrealized_pnl_usd=0.0,
            margin_used_usd=equity_usd - available_usd,
            open_positions_count=0,
            peak_equity_usd=peak_equity,
            drawdown_from_peak_pct=drawdown
        )
        
        await self._save_equity_snapshot(self.current_equity)
        logger.info(f"💰 Equity updated: ${equity_usd:,.2f} (Available: ${available_usd:,.2f})")
        
        return self.current_equity
    
    async def _get_peak_equity(self) -> float:
        """Get peak equity from database for drawdown calculation"""
        if not self.client:
            return 0.0
            
        try:
            result = self.client.table('ase_fund_equity_snapshots_v4')\
                .select('peak_equity_usd')\
                .order('peak_equity_usd', desc=True)\
                .limit(1)\
                .execute()
                
            if result.data:
                return float(result.data[0].get('peak_equity_usd', 0))
        except Exception:
            pass
            
        return 0.0
    
    async def _save_equity_snapshot(self, snapshot: EquitySnapshot):
        """Save equity snapshot to database"""
        if not self.client:
            return
            
        try:
            data = {
                'total_equity_usd': snapshot.total_equity_usd,
                'available_balance_usd': snapshot.available_balance_usd,
                'unrealized_pnl_usd': snapshot.unrealized_pnl_usd,
                'margin_used_usd': snapshot.margin_used_usd,
                'open_positions_count': snapshot.open_positions_count,
                'daily_pnl_usd': snapshot.daily_pnl_usd,
                'daily_pnl_pct': snapshot.daily_pnl_pct,
                'peak_equity_usd': snapshot.peak_equity_usd,
                'drawdown_from_peak_pct': snapshot.drawdown_from_peak_pct,
                'exchange': 'primexbt',
                'snapshot_type': 'on_signal'
            }
            self.client.table('ase_fund_equity_snapshots_v4').insert(data).execute()
            logger.debug("📸 Equity snapshot saved")
        except Exception as e:
            logger.error(f"❌ Failed to save equity snapshot: {e}")
    
    def calculate_position(
        self,
        symbol: str,
        action: str,
        entry_price: float,
        confidence: int,
        custom_tp_pct: float = None,
        custom_sl_pct: float = None,
        custom_leverage: float = None
    ) -> PositionCalculation:
        """
        Calculate optimal position size with leverage
        """
        if not self.current_equity:
            return PositionCalculation(
                symbol=symbol, action=action,
                position_size_tokens=0, position_size_usd=0, position_size_pct_equity=0,
                leverage=1, margin_required_usd=0, effective_exposure_usd=0,
                entry_price=entry_price, stop_loss_price=0, take_profit_price=0,
                stop_loss_pct=0, take_profit_pct=0,
                risk_reward_ratio=0, max_loss_usd=0, expected_profit_usd=0,
                kelly_criterion=0, position_risk_pct=0,
                is_valid=False, rejection_reason="No equity data available"
            )
        
        # 1. Validate symbol
        if not is_valid_symbol(symbol):
            return self._invalid_position(symbol, action, entry_price, f"Symbol {symbol} not available on PrimeXBT")
        
        if symbol in (self.settings.blacklisted_symbols or []):
            return self._invalid_position(symbol, action, entry_price, f"Symbol {symbol} is blacklisted")
        
        # 2. Check confidence threshold
        if confidence < self.settings.min_confidence_threshold:
            return self._invalid_position(symbol, action, entry_price, 
                f"Confidence {confidence}% below threshold {self.settings.min_confidence_threshold}%")
        
        # 3. Determine leverage - ZAWSZE MAX dla danego symbolu
        max_symbol_leverage = get_max_leverage(symbol)
        
        if self.settings.use_max_leverage:
            # Automatycznie wybierz MAX leverage dla tego symbolu
            leverage = float(max_symbol_leverage)
        elif custom_leverage:
            # Użyj custom leverage jeśli podano
            leverage = min(custom_leverage, max_symbol_leverage)
        else:
            leverage = 1.0
        
        # 4. Calculate SL/TP prices
        tp_pct = custom_tp_pct or self.settings.default_tp_pct
        sl_pct = custom_sl_pct or self.settings.default_sl_pct
        
        if action.upper() == 'BUY':
            take_profit_price = entry_price * (1 + tp_pct / 100)
            stop_loss_price = entry_price * (1 - sl_pct / 100)
        else:  # SELL (short)
            take_profit_price = entry_price * (1 - tp_pct / 100)
            stop_loss_price = entry_price * (1 + sl_pct / 100)
        
        # 5. Calculate risk/reward
        risk_reward_ratio = tp_pct / sl_pct if sl_pct > 0 else 0
        
        # 6. Kelly Criterion (simplified)
        # Kelly f* = (p*b - q) / b where p=win probability, b=odds, q=1-p
        # Approximate win probability from confidence
        win_prob = confidence / 100
        loss_prob = 1 - win_prob
        odds = risk_reward_ratio
        
        if odds > 0:
            kelly = (win_prob * odds - loss_prob) / odds
            kelly = max(0, min(kelly, 0.25))  # Cap at 25%
        else:
            kelly = 0
        
        # 7. Calculate position size based on equity
        equity = self.current_equity.total_equity_usd
        available = self.current_equity.available_balance_usd
        
        # Base position size (% of equity)
        base_size_pct = min(
            self.settings.max_position_size_pct,
            kelly * 100  # Kelly-adjusted
        )
        base_size_pct = max(base_size_pct, 1.0)  # Minimum 1%
        
        # Position value (before leverage)
        margin_required = equity * (base_size_pct / 100)
        
        # Apply min/max limits
        margin_required = max(margin_required, self.settings.min_position_size_usd)
        margin_required = min(margin_required, self.settings.max_position_size_usd)
        margin_required = min(margin_required, available * 0.95)  # Max 95% of available
        
        # Effective exposure (with leverage)
        effective_exposure = margin_required * leverage
        
        # Position size in tokens
        position_size_tokens = effective_exposure / entry_price if entry_price > 0 else 0
        
        # 8. Calculate risk metrics
        max_loss_usd = margin_required * (sl_pct / 100) * leverage  # Leveraged loss
        max_loss_usd = min(max_loss_usd, margin_required)  # Cap at margin (isolated)
        
        expected_profit_usd = margin_required * (tp_pct / 100) * leverage
        position_risk_pct = (max_loss_usd / equity) * 100 if equity > 0 else 0
        
        # 9. Final validation
        rejection_reason = None
        is_valid = True
        
        if margin_required < self.settings.min_position_size_usd:
            is_valid = False
            rejection_reason = f"Position ${margin_required:.2f} below minimum ${self.settings.min_position_size_usd}"
        
        if position_risk_pct > self.settings.daily_max_loss_pct:
            is_valid = False
            rejection_reason = f"Position risk {position_risk_pct:.1f}% exceeds daily limit {self.settings.daily_max_loss_pct}%"
        
        if self.current_equity.drawdown_from_peak_pct > self.settings.weekly_max_loss_pct:
            is_valid = False
            rejection_reason = f"Drawdown {self.current_equity.drawdown_from_peak_pct:.1f}% exceeds weekly limit"
        
        return PositionCalculation(
            symbol=symbol,
            action=action.upper(),
            position_size_tokens=round(position_size_tokens, 8),
            position_size_usd=round(effective_exposure, 2),
            position_size_pct_equity=round(base_size_pct, 2),
            leverage=leverage,
            margin_required_usd=round(margin_required, 2),
            effective_exposure_usd=round(effective_exposure, 2),
            entry_price=entry_price,
            stop_loss_price=round(stop_loss_price, 8),
            take_profit_price=round(take_profit_price, 8),
            stop_loss_pct=sl_pct,
            take_profit_pct=tp_pct,
            risk_reward_ratio=round(risk_reward_ratio, 2),
            max_loss_usd=round(max_loss_usd, 2),
            expected_profit_usd=round(expected_profit_usd, 2),
            kelly_criterion=round(kelly, 4),
            position_risk_pct=round(position_risk_pct, 2),
            is_valid=is_valid,
            rejection_reason=rejection_reason
        )
    
    def _invalid_position(self, symbol: str, action: str, entry_price: float, reason: str) -> PositionCalculation:
        """Create an invalid position calculation"""
        return PositionCalculation(
            symbol=symbol, action=action.upper(),
            position_size_tokens=0, position_size_usd=0, position_size_pct_equity=0,
            leverage=1, margin_required_usd=0, effective_exposure_usd=0,
            entry_price=entry_price, stop_loss_price=0, take_profit_price=0,
            stop_loss_pct=0, take_profit_pct=0,
            risk_reward_ratio=0, max_loss_usd=0, expected_profit_usd=0,
            kelly_criterion=0, position_risk_pct=0,
            is_valid=False, rejection_reason=reason
        )
    
    async def save_signal(self, signal_data: Dict[str, Any], position: PositionCalculation):
        """Save signal with position calculation to ASE Fund table"""
        if not self.client:
            logger.error("❌ No Supabase client")
            return
        
        try:
            # Get current equity for the signal
            equity = self.current_equity
            
            data = {
                'symbol': signal_data['symbol'],
                'signal_type': signal_data['action'].lower(),
                'confidence_score': signal_data['confidence'],
                
                # Equity at signal
                'equity_at_signal_usd': equity.total_equity_usd if equity else None,
                'available_balance_usd': equity.available_balance_usd if equity else None,
                'daily_pnl_at_signal_pct': equity.daily_pnl_pct if equity else None,
                'drawdown_at_signal_pct': equity.drawdown_from_peak_pct if equity else None,
                
                # Leverage
                'leverage_used': position.leverage,
                'margin_required_usd': position.margin_required_usd,
                
                # Position sizing
                'calculated_position_size_tokens': position.position_size_tokens,
                'calculated_position_size_usd': position.margin_required_usd,
                'position_size_pct_equity': position.position_size_pct_equity,
                'effective_exposure_usd': position.effective_exposure_usd,
                
                # Price levels
                'entry_price': position.entry_price,
                'stop_loss_price': position.stop_loss_price,
                'take_profit_price': position.take_profit_price,
                'stop_loss_pct': position.stop_loss_pct,
                'take_profit_pct': position.take_profit_pct,
                
                # Risk metrics
                'risk_reward_ratio': position.risk_reward_ratio,
                'max_loss_usd': position.max_loss_usd,
                'expected_profit_usd': position.expected_profit_usd,
                'kelly_criterion': position.kelly_criterion,
                'position_risk_pct': position.position_risk_pct,
                
                # AI analysis
                'ai_analysis': signal_data.get('reasoning', ''),
                'source': 'titan_v4_ase_fund',
                'duration': signal_data.get('duration', '15min'),  # TITAN V4: 15-minute trades
                'is_active': True
            }
            
            # Archive old signals for this symbol
            # TITAN V4: Uses _v4 table
            self.client.table('trading_signals_ase_investment_funds_v4')\
                .update({'is_active': False})\
                .eq('symbol', signal_data['symbol'])\
                .eq('is_active', True)\
                .execute()
            
            # Insert new signal to V4 table
            self.client.table('trading_signals_ase_investment_funds_v4').insert(data).execute()
            
            logger.info(f"✅ [ASE FUND] Saved {signal_data['symbol']} {signal_data['action']} "
                       f"| Size: {position.position_size_tokens:.4f} ({position.margin_required_usd:.2f} USD @ {position.leverage}x)")
            
        except Exception as e:
            logger.error(f"❌ Failed to save ASE Fund signal: {e}")
    
    def get_symbols_to_analyze(self) -> List[str]:
        """Get list of symbols to analyze based on settings"""
        # If specific symbols are set, use those
        if self.settings.allowed_symbols:
            symbols = [s for s in self.settings.allowed_symbols if is_valid_symbol(s)]
        else:
            # Use all PrimeXBT symbols
            symbols = get_all_symbols()
        
        # Remove blacklisted
        if self.settings.blacklisted_symbols:
            symbols = [s for s in symbols if s not in self.settings.blacklisted_symbols]
        
        return symbols


# Singleton instance
_fund_manager: ASEFundManager = None

async def get_fund_manager() -> ASEFundManager:
    """Get or create fund manager singleton"""
    global _fund_manager
    if _fund_manager is None:
        _fund_manager = ASEFundManager()
        await _fund_manager.initialize()
    return _fund_manager

