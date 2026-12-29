"""Wispbyte writes settings next to start.py, independent of working directory."""
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent

def load_settings():
    load_dotenv(ROOT / ".env", override=False, interpolate=False, encoding="utf-8-sig")
