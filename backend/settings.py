"""Read server-only settings from the local project .env."""
import os
from pathlib import Path

from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


def load_local_environment():
    load_dotenv(ENV_FILE, override=False, interpolate=False, encoding="utf-8-sig")




def street_tile_config():
    default = "https://tile.openstreetmap.de/{z}/{x}/{y}.png"
    url = os.getenv("STREET_TILE_URL") or default
    return {"url": url, "german": url == default}
