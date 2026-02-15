# RSI L3 Trading Bot

Professional trading bot combining RSI indicator with Level 3 orderbook analysis.

## Project Structure

```
rsi_l3_bot/
├── src/
│   ├── core/              # Bot core logic
│   │   ├── bot.py         # Main bot (improved_bot.py)
│   │   ├── l3_analyzer.py # L3 orderbook analysis
│   │   └── rsi_indicator.py
│   ├── config/            # Configuration
│   │   └── settings.py    # Settings (improved_config.py)
│   ├── indicators/        # Technical indicators
│   ├── clients/           # API clients (Binance, Supabase)
│   ├── data/              # Data management
│   ├── correlation/       # 10+ correlation sources
│   ├── agents/            # AI agents (GPT-4, Claude)
│   ├── backtest/          # Backtesting engine
│   └── utils/             # Utilities
├── tests/                 # Unit & integration tests
├── scripts/               # Utility scripts
├── logs/                  # Log files
├── docs/                  # Documentation
├── main.py               # Entry point
└── requirements.txt      # Dependencies
```

## Running the Bot

```bash
source venv/bin/activate
python main.py
```

## Backtest

```bash
python -m src.backtest.backtrader_engine
```

## Configuration

Edit `src/config/settings.py` to configure:
- RSI thresholds (OVERSOLD/OVERBOUGHT)
- L3 score requirements
- API keys (Binance, Supabase)
- Trading pairs

## Requirements

- Python 3.13+
- See requirements.txt for dependencies
