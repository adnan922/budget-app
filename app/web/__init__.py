"""Public interface for the web module."""

from .formatting import format_inr, parse_inr_to_paise
from .routes import STATIC_DIR, web_router

__all__ = ["STATIC_DIR", "format_inr", "parse_inr_to_paise", "web_router"]
