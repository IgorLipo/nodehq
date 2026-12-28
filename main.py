"""Compatibility entry so hosts that look for main.py still start the hosted demo."""

from app import app

__all__ = ["app"]
