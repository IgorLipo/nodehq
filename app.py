"""Grok Build / PaaS entry for the public read-only NodeHQ demo."""

from __future__ import annotations

import os

os.environ["NODEHQ_DEMO"] = "1"
os.environ["NODEHQ_HOSTED_DEMO"] = "1"
os.environ.setdefault("NODEHQ_HOST", "0.0.0.0")
os.environ.setdefault("NODEHQ_DB_PATH", ":memory:")
os.environ["NODEHQ_ALLOW_NO_AUTH"] = "0"
os.environ["NODEHQ_ENABLE_SCREEN_CONTROL"] = "0"
os.environ["TERMINAL_MODE"] = "sandbox"

from nodehq.config import load_settings
from nodehq.main import create_app

app = create_app(load_settings())
