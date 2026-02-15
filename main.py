#!/usr/bin/env python3
"""
RSI L3 Bot - Main Entry Point
"""
import sys
import asyncio
from pathlib import Path

# Dodaj src do Python path
sys.path.insert(0, str(Path(__file__).parent))

from src.core.bot import main

if __name__ == "__main__":
    asyncio.run(main())
