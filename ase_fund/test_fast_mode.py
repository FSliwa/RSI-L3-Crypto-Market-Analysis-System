#!/usr/bin/env python3
"""
TITAN V4 - Fast Mode Test
=========================

Tests the fast mode orchestrator to verify signals are generated quickly.
"""

import asyncio
import logging
from datetime import datetime, timezone

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("FastModeTest")


async def main():
    logger.info("=" * 70)
    logger.info("⚡ TITAN V4 - FAST MODE TEST")
    logger.info("=" * 70)
    
    start = datetime.now(timezone.utc)
    
    try:
        from ase_fund.orchestrator_fast_mode import fast_orchestrator
        
        # Initialize
        logger.info("🔧 Initializing fast orchestrator...")
        await fast_orchestrator.initialize()
        
        # Run for BTC only (fastest test)
        logger.info("🚀 Running FAST analysis for BTC...")
        await fast_orchestrator.run_signal_pipeline(['BTC'])
        
        elapsed = (datetime.now(timezone.utc) - start).total_seconds()
        logger.info(f"✅ Test complete in {elapsed:.1f}s")
        
        if elapsed < 60:
            logger.info(f"🎉 SUCCESS! Fast mode is working ({elapsed:.1f}s < 60s target)")
        else:
            logger.warning(f"⚠️ Still slow ({elapsed:.1f}s) - need more optimization")
            
    except Exception as e:
        logger.error(f"❌ Test failed: {e}")
        import traceback
        traceback.print_exc()
    
    logger.info("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
