"""Vercel entry point. Vercel's Python runtime looks for `app` in this file."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from erudite_v1.app import app  # noqa: E402,F401
