"""
ASE INVESTMENT FUNDS - Private Titan V3 Instance
===============================================

This is a SEPARATE instance of Titan V3 running ONLY for ASE Investment Funds.
It does NOT affect the main commercial system (main.py).

Features:
- Tracks equity at signal time
- Calculates position size with leverage
- Uses PrimeXBT available symbols
- Saves to trading_signals_ASE_INVESTMENT_FUNDS table
- Completely independent from main system
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import os

from fastapi import FastAPI
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from config import get_settings
from ase_fund.orchestrator_ase_fund import ase_fund_orchestrator
from ase_fund.primexbt_symbols import PRIMEXBT_SYMBOLS

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("ASEFundMain")

settings = get_settings()

# Scheduler
scheduler = AsyncIOScheduler()


async def run_ase_fund_analysis():
    """
    Run ASE Fund signal generation cycle.
    Analyzes top 10 PrimeXBT assets every hour.
    """
    logger.info("=" * 60)
    logger.info("🚀 [ASE FUND] Starting Hourly Analysis Cycle")
    logger.info("=" * 60)
    
    try:
        # Initialize with latest equity (will fetch from DB or use cached)
        await ase_fund_orchestrator.initialize()
        
        # ASE FUND SCALPING: Tylko BTC i ETH z max leverage
        # Cel: trade ~15 minut, dynamiczne SL/TP z ATR
        priority_symbols = [
            "BTC", "ETH"
        ]
        
        # Run pipeline
        await ase_fund_orchestrator.run_signal_pipeline(priority_symbols)
        
        logger.info("=" * 60)
        logger.info("✅ [ASE FUND] Hourly Analysis Complete")
        logger.info("=" * 60)
        
    except Exception as e:
        logger.error(f"❌ [ASE FUND] Analysis failed: {e}")


async def update_equity_snapshot():
    """
    Update equity snapshot from PrimeXBT automatically.
    Called on startup and scheduled hourly.
    """
    try:
        equity = await ase_fund_orchestrator.fund_manager.get_equity_snapshot()
        if equity:
            logger.info(f"📸 [ASE FUND] Equity snapshot: ${equity.total_equity_usd:,.2f}")
        else:
            logger.warning("⚠️ [ASE FUND] Could not fetch equity from PrimeXBT")
    except Exception as e:
        logger.error(f"❌ [ASE FUND] Equity snapshot failed: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan context manager for startup and shutdown"""
    logger.info("=" * 60)
    logger.info("🏦 ASE INVESTMENT FUNDS - Private Titan V3 Instance")
    logger.info("=" * 60)
    logger.info(f"📊 Exchange: PrimeXBT")
    logger.info(f"💹 Available Symbols: {len(PRIMEXBT_SYMBOLS)}")
    logger.info(f"⏰ Schedule: Hourly Analysis")
    logger.info("=" * 60)
    
    # Initialize fund manager
    await ase_fund_orchestrator.initialize()
    
    # Schedule hourly analysis
    scheduler.add_job(
        run_ase_fund_analysis,
        trigger=IntervalTrigger(hours=1),
        id="ase_fund_hourly_analysis",
        name="ASE Fund Hourly Analysis",
        replace_existing=True,
        next_run_time=datetime.now(timezone.utc)  # Run immediately on start
    )
    
    # Schedule daily equity snapshot reminder at 00:00 UTC
    scheduler.add_job(
        update_equity_snapshot,
        trigger=CronTrigger(hour=0, minute=0),
        id="ase_fund_equity_snapshot",
        name="ASE Fund Daily Equity Snapshot",
        replace_existing=True
    )
    
    scheduler.start()
    logger.info("📅 Scheduler started - Hourly analysis active")
    
    yield
    
    # Shutdown
    scheduler.shutdown(wait=False)
    logger.info("🛑 [ASE FUND] Shutdown complete")


# FastAPI App
app = FastAPI(
    title="ASE Investment Funds - Private Titan V3",
    description="Private trading signal generator for ASE Investment Funds",
    version="1.0.0",
    lifespan=lifespan
)


@app.get("/")
async def root():
    """Health check endpoint"""
    return {
        "status": "running",
        "service": "ASE Investment Funds - Private Titan V3",
        "exchange": "PrimeXBT",
        "symbols_available": len(PRIMEXBT_SYMBOLS)
    }


@app.get("/status")
async def status():
    """Detailed status endpoint"""
    fm = ase_fund_orchestrator.fund_manager
    
    equity_data = None
    if fm and fm.current_equity:
        equity_data = {
            "total_usd": fm.current_equity.total_equity_usd,
            "available_usd": fm.current_equity.available_balance_usd,
            "daily_pnl_pct": fm.current_equity.daily_pnl_pct,
            "drawdown_pct": fm.current_equity.drawdown_from_peak_pct
        }
    
    settings_data = None
    if fm and fm.settings:
        settings_data = {
            "use_max_leverage": fm.settings.use_max_leverage,
            "tp_pct": fm.settings.default_tp_pct,
            "sl_pct": fm.settings.default_sl_pct,
            "max_position_pct": fm.settings.max_position_size_pct,
            "min_confidence": fm.settings.min_confidence_threshold
        }
    
    return {
        "status": "running",
        "equity": equity_data,
        "settings": settings_data,
        "symbols_count": len(PRIMEXBT_SYMBOLS)
    }


@app.post("/analyze")
async def trigger_analysis():
    """Manually trigger analysis cycle"""
    asyncio.create_task(run_ase_fund_analysis())
    return {"status": "analysis_started"}


@app.post("/update-equity")
async def update_equity(equity_usd: float, available_usd: float = None):
    """
    Update fund equity manually.
    Call this daily with your current PrimeXBT account balance.
    
    Args:
        equity_usd: Total account equity in USD
        available_usd: Available balance (optional, defaults to 95% of equity)
    
    Example:
        curl -X POST "http://localhost:8001/update-equity?equity_usd=15000"
    """
    try:
        equity = await ase_fund_orchestrator.fund_manager.update_equity(
            equity_usd=equity_usd,
            available_usd=available_usd
        )
        return {
            "status": "success",
            "equity_usd": equity.total_equity_usd,
            "available_usd": equity.available_balance_usd,
            "margin_used_usd": equity.margin_used_usd,
            "peak_equity_usd": equity.peak_equity_usd,
            "drawdown_pct": equity.drawdown_from_peak_pct
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/equity")
async def get_equity():
    """Get current fund equity"""
    equity = ase_fund_orchestrator.fund_manager.current_equity
    if equity:
        return {
            "equity_usd": equity.total_equity_usd,
            "available_usd": equity.available_balance_usd,
            "margin_used_usd": equity.margin_used_usd,
            "unrealized_pnl_usd": equity.unrealized_pnl_usd,
            "peak_equity_usd": equity.peak_equity_usd,
            "drawdown_pct": equity.drawdown_from_peak_pct,
            "last_update": equity.timestamp.isoformat() if equity.timestamp else None
        }
    return {"status": "no_data", "message": "No equity data. Call POST /update-equity first."}


@app.get("/data-sources")
async def test_data_sources():
    """
    Test all ASE Fund exclusive data sources.
    Returns current readings from Coinglass, TradingView, Macro, etc.
    """
    from ase_fund.coinglass_client import get_coinglass_client
    from ase_fund.macro_data_client import get_macro_data_client
    from ase_fund.tradingview_client import get_tradingview_client
    
    results = {}
    
    # Coinglass Liquidations
    try:
        cg = get_coinglass_client()
        ls_ratio = await cg.get_long_short_ratio("BTC")
        results["coinglass"] = {
            "status": "ok",
            "long_ratio": ls_ratio.get("long_ratio", 50),
            "short_ratio": ls_ratio.get("short_ratio", 50)
        }
    except Exception as e:
        results["coinglass"] = {"status": "error", "message": str(e)}
    
    # Fear & Greed Index
    try:
        macro = get_macro_data_client()
        fg = await macro.get_fear_greed_index()
        results["fear_greed"] = {
            "status": "ok",
            "value": fg.get("value", 50),
            "classification": fg.get("classification", "Neutral"),
            "interpretation": fg.get("interpretation", {}).get("signal", "N/A")
        }
    except Exception as e:
        results["fear_greed"] = {"status": "error", "message": str(e)}
    
    # TradingView Technical Analysis
    try:
        tv = get_tradingview_client()
        ta = await tv.get_technical_analysis("BTCUSDT")
        results["tradingview"] = {
            "status": "ok",
            "recommendation": ta.get("recommendation", "N/A"),
            "score": ta.get("recommendation_score", 0)
        }
    except Exception as e:
        results["tradingview"] = {"status": "error", "message": str(e)}
    
    # Enhanced Macro (DXY, VIX, SPX)
    try:
        dxy = await macro.get_dxy_data()
        vix = await macro.get_vix_data()
        results["macro"] = {
            "status": "ok",
            "dxy": {"value": dxy.get("value"), "trend": dxy.get("trend")},
            "vix": {"value": vix.get("value"), "state": vix.get("state")}
        }
    except Exception as e:
        results["macro"] = {"status": "error", "message": str(e)}
    
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data_sources": results
    }


@app.get("/daily-summary")
async def get_daily_summary(date: str = None):
    """
    Get daily summary for a specific date.
    
    Args:
        date: Optional date in YYYY-MM-DD format (defaults to today)
    
    Example:
        curl "http://localhost:8001/daily-summary"
        curl "http://localhost:8001/daily-summary?date=2026-01-05"
    """
    summary = await ase_fund_orchestrator.fund_manager.get_daily_summary(date)
    if summary:
        return summary
    return {"status": "no_data", "message": f"No daily summary for {date or 'today'}"}


@app.post("/daily-summary")
async def update_daily_summary(
    starting_equity: float = None,
    ending_equity: float = None,
    realized_pnl: float = None,
    signals_generated: int = None,
    trades_executed: int = None,
    winning_trades: int = None,
    losing_trades: int = None
):
    """
    Update or create today's daily summary.
    
    THIS IS THE PRIMARY WAY TO SET EQUITY FOR ASE FUND!
    
    Args:
        starting_equity: Starting equity for the day (set once at start of day)
        ending_equity: Current/ending equity (update throughout the day)
        realized_pnl: Realized P&L for the day
        signals_generated: Number of signals generated
        trades_executed: Number of trades executed
        winning_trades: Number of winning trades
        losing_trades: Number of losing trades
    
    Examples:
        # Set starting equity at beginning of day:
        curl -X POST "http://localhost:8001/daily-summary?starting_equity=15000"
        
        # Update ending equity:
        curl -X POST "http://localhost:8001/daily-summary?ending_equity=15250"
        
        # Update after trade closes:
        curl -X POST "http://localhost:8001/daily-summary?ending_equity=15300&winning_trades=1"
    """
    try:
        result = await ase_fund_orchestrator.fund_manager.update_daily_summary(
            starting_equity=starting_equity,
            ending_equity=ending_equity,
            realized_pnl=realized_pnl,
            signals_generated=signals_generated,
            trades_executed=trades_executed,
            winning_trades=winning_trades,
            losing_trades=losing_trades
        )
        
        if result:
            # Refresh equity snapshot
            await ase_fund_orchestrator.fund_manager.get_equity_snapshot()
            
            return {
                "status": "success",
                "date": result.get("date"),
                "starting_equity_usd": result.get("starting_equity_usd"),
                "ending_equity_usd": result.get("ending_equity_usd"),
                "daily_pnl_pct": result.get("daily_pnl_pct"),
                "signals_generated": result.get("signals_generated"),
                "trades_executed": result.get("trades_executed"),
                "win_rate_pct": result.get("win_rate_pct")
            }
        return {"status": "error", "message": "Failed to update daily summary"}
        
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/daily-history")
async def get_daily_history(days: int = 7):
    """
    Get daily summary history for the last N days.
    
    Args:
        days: Number of days to fetch (default 7)
    
    Example:
        curl "http://localhost:8001/daily-history?days=30"
    """
    try:
        from supabase import create_client
        
        client = ase_fund_orchestrator.fund_manager.client
        if not client:
            return {"status": "error", "message": "No database connection"}
        
        result = client.table('ase_fund_daily_summary')\
            .select('*')\
            .order('date', desc=True)\
            .limit(days)\
            .execute()
        
        if result.data:
            return {
                "status": "ok",
                "days": len(result.data),
                "history": result.data
            }
        return {"status": "no_data", "history": []}
        
    except Exception as e:
        return {"status": "error", "message": str(e)}


if __name__ == "__main__":
    import uvicorn
    
    # Run on different port than main Titan V3 (8000 -> 8080)
    port = int(os.getenv("ASE_FUND_PORT", 8080))
    
    uvicorn.run(
        "main_ase_fund_fix:app",
        host="0.0.0.0",
        port=port,
        reload=False
    )

