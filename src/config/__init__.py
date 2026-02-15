from .settings import ImprovedSettings, get_delta_threshold

# Create singleton instance
settings = ImprovedSettings()

__all__ = ["ImprovedSettings", "settings", "get_delta_threshold"]
