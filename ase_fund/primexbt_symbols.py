"""
PrimeXBT Available Crypto Assets
All crypto pairs available for trading on PrimeXBT
"""

# All PrimeXBT crypto pairs (as of 2024/2025)
PRIMEXBT_CRYPTO_PAIRS = [
    # MAJOR PAIRS (BTC Quote)
    "ETH/BTC", "XRP/BTC", "LTC/BTC", "EOS/BTC", "XLM/BTC",
    
    # MAJOR PAIRS (USDT Quote)
    "BTC/USDT", "ETH/USDT", "XRP/USDT", "LTC/USDT", "EOS/USDT",
    "ADA/USDT", "DOT/USDT", "LINK/USDT", "UNI/USDT", "BCH/USDT",
    "SOL/USDT", "DOGE/USDT", "AVAX/USDT", "SHIB/USDT", "MATIC/USDT",
    "ATOM/USDT", "TRX/USDT", "XLM/USDT", "ALGO/USDT", "VET/USDT",
    "FIL/USDT", "THETA/USDT", "XTZ/USDT", "XMR/USDT", "AAVE/USDT",
    "SAND/USDT", "MANA/USDT", "AXS/USDT", "ENJ/USDT", "CHZ/USDT",
    "GALA/USDT", "CRV/USDT", "FTM/USDT", "NEAR/USDT", "APE/USDT",
    "ZEC/USDT", "DASH/USDT", "NEO/USDT", "MKR/USDT", "COMP/USDT",
    "SNX/USDT", "YFI/USDT", "SUSHI/USDT", "1INCH/USDT", "BAT/USDT",
    "GRT/USDT", "RUNE/USDT", "KAVA/USDT", "ANKR/USDT", "CRO/USDT",
    "ICP/USDT", "EGLD/USDT", "HBAR/USDT", "QNT/USDT", "OP/USDT",
    "ARB/USDT", "LDO/USDT", "STX/USDT", "APT/USDT", "IMX/USDT",
    "INJ/USDT", "SUI/USDT", "SEI/USDT", "TIA/USDT", "JUP/USDT",
    "PEPE/USDT", "WIF/USDT", "BONK/USDT", "FLOKI/USDT", "NOT/USDT",
    "TON/USDT", "ORDI/USDT", "WLD/USDT", "PYTH/USDT", "JTO/USDT",
    "STRK/USDT", "MANTA/USDT", "DYM/USDT", "PIXEL/USDT", "PORTAL/USDT",
    "BOME/USDT", "ETHFI/USDT", "ENA/USDT", "W/USDT", "TNSR/USDT",
    "SAGA/USDT", "TAO/USDT", "OMNI/USDT", "REZ/USDT", "BB/USDT",
    "IO/USDT", "ZK/USDT", "ZRO/USDT", "LISTA/USDT", "BLAST/USDT",
    "RENDER/USDT", "FET/USDT", "AGIX/USDT", "OCEAN/USDT", "RNDR/USDT",
    
    # USD Quote (for Turbo)
    "BTC/USD", "ETH/USD", "LTC/USD", "XRP/USD"
]

# Simplified symbol list (without quote)
PRIMEXBT_SYMBOLS = [
    "BTC", "ETH", "XRP", "LTC", "EOS", "ADA", "DOT", "LINK", "UNI", "BCH",
    "SOL", "DOGE", "AVAX", "SHIB", "MATIC", "ATOM", "TRX", "XLM", "ALGO", "VET",
    "FIL", "THETA", "XTZ", "XMR", "AAVE", "SAND", "MANA", "AXS", "ENJ", "CHZ",
    "GALA", "CRV", "FTM", "NEAR", "APE", "ZEC", "DASH", "NEO", "MKR", "COMP",
    "SNX", "YFI", "SUSHI", "1INCH", "BAT", "GRT", "RUNE", "KAVA", "ANKR", "CRO",
    "ICP", "EGLD", "HBAR", "QNT", "OP", "ARB", "LDO", "STX", "APT", "IMX",
    "INJ", "SUI", "SEI", "TIA", "JUP", "PEPE", "WIF", "BONK", "FLOKI", "NOT",
    "TON", "ORDI", "WLD", "PYTH", "JTO", "STRK", "MANTA", "DYM", "PIXEL", "PORTAL",
    "BOME", "ETHFI", "ENA", "W", "TNSR", "SAGA", "TAO", "OMNI", "REZ", "BB",
    "IO", "ZK", "ZRO", "LISTA", "BLAST", "RENDER", "FET", "AGIX", "OCEAN", "RNDR"
]

# Max leverage per asset category on PrimeXBT
PRIMEXBT_LEVERAGE_LIMITS = {
    # Majors - up to 200x
    "BTC": 200, "ETH": 200, "LTC": 100, "XRP": 100, "EOS": 100,
    
    # Large caps - up to 100x
    "ADA": 100, "DOT": 100, "LINK": 100, "UNI": 100, "BCH": 100,
    "SOL": 100, "AVAX": 100, "ATOM": 100, "TRX": 100, "XLM": 100,
    "XMR": 100, "MATIC": 100,
    
    # Mid caps - up to 50x
    "DOGE": 50, "SHIB": 50, "ALGO": 50, "VET": 50, "FIL": 50,
    "THETA": 50, "XTZ": 50, "AAVE": 50, "SAND": 50, "MANA": 50,
    "AXS": 50, "ENJ": 50, "CHZ": 50, "GALA": 50, "CRV": 50,
    "FTM": 50, "NEAR": 50, "APE": 50, "ZEC": 50, "DASH": 50,
    "NEO": 50, "MKR": 50, "COMP": 50, "SNX": 50, "YFI": 50,
    "SUSHI": 50, "1INCH": 50, "BAT": 50, "GRT": 50, "RUNE": 50,
    "KAVA": 50, "ANKR": 50, "CRO": 50, "ICP": 50, "EGLD": 50,
    "HBAR": 50, "QNT": 50, "OP": 50, "ARB": 50, "LDO": 50,
    "STX": 50, "APT": 50, "IMX": 50, "INJ": 50, "SUI": 50,
    "SEI": 50, "TIA": 50, "JUP": 50, "TON": 50,
    
    # New/Small caps - up to 25x
    "PEPE": 25, "WIF": 25, "BONK": 25, "FLOKI": 25, "NOT": 25,
    "ORDI": 25, "WLD": 25, "PYTH": 25, "JTO": 25, "STRK": 25,
    "MANTA": 25, "DYM": 25, "PIXEL": 25, "PORTAL": 25, "BOME": 25,
    "ETHFI": 25, "ENA": 25, "W": 25, "TNSR": 25, "SAGA": 25,
    "TAO": 25, "OMNI": 25, "REZ": 25, "BB": 25, "IO": 25,
    "ZK": 25, "ZRO": 25, "LISTA": 25, "BLAST": 25, "RENDER": 25,
    "FET": 25, "AGIX": 25, "OCEAN": 25, "RNDR": 25
}

# Default for unlisted
DEFAULT_MAX_LEVERAGE = 25


def get_max_leverage(symbol: str) -> int:
    """Get maximum allowed leverage for a symbol on PrimeXBT"""
    clean_symbol = symbol.replace("/USDT", "").replace("/USD", "").replace("/BTC", "").upper()
    return PRIMEXBT_LEVERAGE_LIMITS.get(clean_symbol, DEFAULT_MAX_LEVERAGE)


def get_all_symbols() -> list:
    """Get all available symbols"""
    return PRIMEXBT_SYMBOLS.copy()


def is_valid_symbol(symbol: str) -> bool:
    """Check if symbol is available on PrimeXBT"""
    clean_symbol = symbol.replace("/USDT", "").replace("/USD", "").replace("/BTC", "").upper()
    return clean_symbol in PRIMEXBT_SYMBOLS

