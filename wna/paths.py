"""Where WhatnotAnalytics keeps its files.

Live data lives outside the project folder, in %LOCALAPPDATA%\\WhatnotAnalytics\\data (same style as
Yugioh_NewsBot). Tests and test servers set the WNA_DATA environment variable (or pass --data) to a temp folder.
"""
import os
from pathlib import Path

APP_NAME = "WhatnotAnalytics"
PROJECT_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = PROJECT_DIR / "web"

PC_PORT = 5590       # PC page, 127.0.0.1 only
PHONE_PORT = 5591    # phone page, Tailscale address only
# Test ports: 5592-5599.


def data_dir() -> Path:
    env = os.environ.get("WNA_DATA")
    if env:
        p = Path(env)
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        p = Path(base) / APP_NAME / "data"
    p.mkdir(parents=True, exist_ok=True)
    return p


def db_path() -> Path:
    return data_dir() / "analytics.db"


def raw_dir(source: str) -> Path:
    """Folder for raw downloads/imports of one source, e.g. raw_dir('tcgcsv')."""
    p = data_dir() / "raw" / source
    p.mkdir(parents=True, exist_ok=True)
    return p


def token_path() -> Path:
    """The owner's Whatnot Seller API token for THIS app. Secret: never print, log or send anywhere but
    api.whatnot.com. Only wna.collect.whatnot reads or writes it."""
    return data_dir() / "whatnot-token.txt"


def phone_path() -> Path:
    """Phone PIN file (secret)."""
    return data_dir() / "phone.json"


def lock_path() -> Path:
    return data_dir() / "collect.lock"


def newsbot_db_path() -> Path:
    """Yugioh_NewsBot's live database. READ ONLY (open with mode=ro). Never touch anything else in that folder."""
    base = os.environ.get("WNA_NEWSBOT_DB")
    if base:
        return Path(base)
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "Yugioh_NewsBot" / "data" / "newsbot.db"
