# Compatibility wrapper
from src.config import ImprovedSettings
from src.config.settings import ImprovedSettings as Settings

def get_settings():
    return ImprovedSettings()

__all__ = ["Settings", "ImprovedSettings", "get_settings"]
