"""
Advanced Risk & Performance Metrics
Ported from advanced_analytics_engine.py (V2.0 system)
"""

import numpy as np
from scipy import stats
from typing import List, Dict, Any, Optional
import logging

logger = logging.getLogger("AdvancedMetrics")

# ============================================================================
# Z-SCORE & PERCENTILE
# ============================================================================

def calculate_z_score_percentile(current_price: float, historical_prices: List[float]) -> Dict[str, float]:
    """
    Calculates Z-Score and Percentile ranking for current price.
    
    Returns:
        {
            "z_score": float,
            "percentile": float (0-100),
            "mean": float,
            "std": float
        }
    """
    if not historical_prices or len(historical_prices) < 10:
        return {"z_score": 0.0, "percentile": 50.0, "mean": current_price, "std": 0.0}
    
    hist_array = np.array(historical_prices)
    mean = np.mean(hist_array)
    std = np.std(hist_array)
    
    if std == 0:
        return {"z_score": 0.0, "percentile": 50.0, "mean": mean, "std": 0.0}
    
    z_score = (current_price - mean) / std
    
    # Calculate percentile using cumulative distribution
    percentile = stats.norm.cdf(z_score) * 100
    
    return {
        "z_score": round(float(z_score), 3),
        "percentile": round(float(percentile), 1),
        "mean": round(float(mean), 6),
        "std": round(float(std), 6)
    }

# ============================================================================
# VALUE AT RISK (VaR)
# ============================================================================

def calculate_var(returns: List[float], confidence_level: float = 0.95, method: str = "historical") -> Dict[str, float]:
    """
    Calculates Value at Risk (VaR).
    
    Args:
        returns: List of historical returns (decimal format, e.g. 0.05 for 5%)
        confidence_level: Confidence level (0.95 = 95%)
        method: "historical" or "parametric"
    
    Returns:
        {
            "var_daily": float (percentage),
            "var_weekly": float,
            "confidence": float
        }
    """
    if not returns or len(returns) < 10:
        return {"var_daily": 0.0, "var_weekly": 0.0, "confidence": confidence_level * 100}
    
    returns_array = np.array(returns)
    
    if method == "historical":
        var = np.percentile(returns_array, (1 - confidence_level) * 100)
    elif method == "parametric":
        var = np.mean(returns_array) - stats.norm.ppf(confidence_level) * np.std(returns_array)
    else:
        var = np.percentile(returns_array, (1 - confidence_level) * 100)
    
    var_weekly = var * np.sqrt(7)  # Scale to weekly
    
    return {
        "var_daily": round(float(var) * 100, 2),  # Convert to percentage
        "var_weekly": round(float(var_weekly) * 100, 2),
        "confidence": confidence_level * 100,
        "method": method
    }

# ============================================================================
# BETA (not just correlation)
# ============================================================================

def calculate_beta(asset_returns: List[float], btc_returns: List[float]) -> Dict[str, float]:
    """
    Calculates Beta relative to BTC.
    
    Beta = Covariance(asset, btc) / Variance(btc)
    
    Returns:
        {
            "beta": float,
            "correlation": float,
            "r_squared": float
        }
    """
    if (not asset_returns or not btc_returns or 
        len(asset_returns) != len(btc_returns) or len(asset_returns) < 10):
        return {"beta": 1.0, "correlation": 0.0, "r_squared": 0.0}
    
    asset_array = np.array(asset_returns)
    btc_array = np.array(btc_returns)
    
    # Calculate covariance and variance
    covariance = np.cov(asset_array, btc_array)[0, 1]
    market_variance = np.var(btc_array)
    
    if market_variance == 0:
        beta = 1.0
    else:
        beta = covariance / market_variance
    
    # Calculate correlation and R-squared
    correlation = np.corrcoef(asset_array, btc_array)[0, 1]
    r_squared = correlation ** 2 if not np.isnan(correlation) else 0
    
    return {
        "beta": round(float(beta), 3),
        "correlation": round(float(correlation) if not np.isnan(correlation) else 0, 3),
        "r_squared": round(float(r_squared), 3),
        "covariance": round(float(covariance), 6)
    }

# ============================================================================
# SHARPE RATIO
# ============================================================================

def calculate_sharpe_ratio(returns: List[float], risk_free_rate: float = 0.02) -> Dict[str, float]:
    """
    Calculates Sharpe Ratio.
    
    Args:
        returns: List of returns (decimal format)
        risk_free_rate: Annual risk-free rate (default 2%)
    
    Returns:
        {
            "sharpe": float,
            "mean_return": float,
            "volatility": float
        }
    """
    if not returns or len(returns) < 10:
        return {"sharpe": 0.0, "mean_return": 0.0, "volatility": 0.0}
    
    returns_array = np.array(returns)
    
    # Convert to excess returns (daily)
    excess_returns = returns_array - (risk_free_rate / 252)
    
    if np.std(excess_returns) == 0:
        sharpe = 0.0
    else:
        sharpe = np.mean(excess_returns) / np.std(excess_returns) * np.sqrt(252)  # Annualized
    
    return {
        "sharpe": round(float(sharpe), 3),
        "mean_return": round(float(np.mean(returns_array)) * 100, 3),
        "volatility": round(float(np.std(returns_array)) * np.sqrt(252) * 100, 2)
    }

# ============================================================================
# CVD (Cumulative Volume Delta) - Simplified
# ============================================================================

def calculate_cvd_simple(buy_volume: float, sell_volume: float, previous_cvd: float = 0.0) -> float:
    """
    Calculates Cumulative Volume Delta (simplified version).
    
    For real CVD, need tick-by-tick aggressor side data.
    This uses orderbook imbalance as proxy.
    
    Args:
        buy_volume: Buy-side volume (from orderbook or trades)
        sell_volume: Sell-side volume
        previous_cvd: Previous CVD value
    
    Returns:
        float: Current CVD
    """
    delta = buy_volume - sell_volume
    cvd = previous_cvd + delta
    return round(float(cvd), 2)

# ============================================================================
# CONVERGENCE SCORE
# ============================================================================

def calculate_convergence_score(
    technical_signal: float,    # -1 to 1 (bearish to bullish)
    sentiment_signal: float,    # -1 to 1
    onchain_signal: float,      # -1 to 1
    momentum_signal: float,     # -1 to 1
    weights: Optional[List[float]] = None
) -> Dict[str, Any]:
    """
    Calculates convergence score between different signal types.
    
    Score 0-100:
    - 0-30: Divergence (signals conflict)
    - 30-60: Weak convergence
    - 60-80: Moderate convergence
    - 80-100: Strong convergence (all signals agree)
    
    Returns:
        {
            "score": float (0-100),
            "agreement": str ("strong"/"moderate"/"weak"/"divergence"),
            "signals": Dict
        }
    """
    if weights is None:
        weights = [0.3, 0.25, 0.25, 0.2]  # Technical, Sentiment, On-chain, Momentum
    
    signals = np.array([technical_signal, sentiment_signal, onchain_signal, momentum_signal])
    
    # Calculate weighted average direction
    weighted_direction = np.average(signals, weights=weights)
    
    # Calculate variance (how much signals differ)
    variance = np.var(signals)
    
    # Calculate agreement (inverse of variance, scaled to 0-100)
    # Low variance = high agreement
    max_variance = 1.0  # Max possible variance when signals are at extremes (-1, +1)
    agreement = (1 - min(variance / max_variance, 1.0)) * 100
    
    # Adjust for absolute strength (weak signals = lower score)
    strength_factor = np.abs(weighted_direction)
    convergence_score = agreement * (0.5 + 0.5 * strength_factor)
    
    # Determine agreement level
    if convergence_score >= 80:
        agreement_level = "strong"
    elif convergence_score >= 60:
        agreement_level = "moderate"
    elif convergence_score >= 30:
        agreement_level = "weak"
    else:
        agreement_level = "divergence"
    
    return {
        "score": round(float(convergence_score), 1),
        "agreement": agreement_level,
        "weighted_direction": round(float(weighted_direction), 3),
        "variance": round(float(variance), 3),
        "signals": {
            "technical": technical_signal,
            "sentiment": sentiment_signal,
            "onchain": onchain_signal,
            "momentum": momentum_signal
        }
    }

# ============================================================================
# NET TAKER VOLUME (Proxy)
# ============================================================================

def calculate_net_taker_volume(trades: List[Dict[str, Any]]) -> float:
    """
    Calculates Net Taker Volume from trade data.
    
    Requires trades with 'side' field ('buy' or 'sell').
    Buy trades = taker buying (bullish)
    Sell trades = taker selling (bearish)
    
    Args:
        trades: List of trades with 'quantity' and 'is_buyer_maker' fields
    
    Returns:
        float: Net taker volume (positive = bullish, negative = bearish)
    """
    if not trades:
        return 0.0
    
    buy_volume = 0.0
    sell_volume = 0.0
    
    for trade in trades:
        qty = trade.get('quantity', trade.get('amount', 0))
        
        # If trade has 'is_buyer_maker' from Binance
        if 'is_buyer_maker' in trade:
            if trade['is_buyer_maker']:
                sell_volume += qty  # Buyer is maker = seller is taker
            else:
                buy_volume += qty   # Buyer is taker
        # If trade has 'side' field
        elif 'side' in trade:
            if trade['side'] == 'buy':
                buy_volume += qty
            else:
                sell_volume += qty
    
    net_taker = buy_volume - sell_volume
    return round(float(net_taker), 2)

# ============================================================================
# ALL METRICS COMBINED
# ============================================================================

async def calculate_all_advanced_metrics(
    current_price: float,
    historical_prices: List[float],
    asset_returns: List[float],
    btc_returns: List[float],
    trades: Optional[List[Dict]] = None,
    technical_signal: float = 0.0,
    sentiment_signal: float = 0.0,
    onchain_signal: float = 0.0,
    momentum_signal: float = 0.0
) -> Dict[str, Any]:
    """
    Calculates all advanced metrics in one call.
    
    Returns comprehensive metrics dict for Council agents.
    """
    try:
        # 1. Z-Score & Percentile
        zscore_data = calculate_z_score_percentile(current_price, historical_prices)
        
        # 2. VaR
        var_data = calculate_var(asset_returns, confidence_level=0.95, method="historical")
        
        # 3. Beta
        beta_data = calculate_beta(asset_returns, btc_returns)
        
        # 4. Sharpe
        sharpe_data = calculate_sharpe_ratio(asset_returns)
        
        # 5. Convergence Score
        convergence_data = calculate_convergence_score(
            technical_signal, sentiment_signal, onchain_signal, momentum_signal
        )
        
        # 6. Net Taker (if trades available)
        net_taker = calculate_net_taker_volume(trades) if trades else 0.0
        
        return {
            "z_score": zscore_data["z_score"],
            "percentile": zscore_data["percentile"],
            "var_daily": var_data["var_daily"],
            "var_weekly": var_data["var_weekly"],
            "beta": beta_data["beta"],
            "correlation": beta_data["correlation"],
            "r_squared": beta_data["r_squared"],
            "sharpe": sharpe_data["sharpe"],
            "convergence_score": convergence_data["score"],
            "convergence_agreement": convergence_data["agreement"],
            "net_taker_volume": net_taker,
            "volatility_annual": sharpe_data["volatility"]
        }
    except Exception as e:
        logger.error(f"❌ Error calculating advanced metrics: {e}")
        return {}


