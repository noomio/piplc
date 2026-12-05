"""piplc - a small IEC 61131-3 Structured Text runtime."""
from .parser import parse
from .interp import Runtime

__all__ = ["parse", "Runtime"]
__version__ = "0.1.0"
