"""Modular game packs, Anime Adventures native support, and safe .dmacro pack validation."""

from .anime_adventures import (
    AA_CURSES,
    AA_DROPS,
    AA_MAPS,
    AA_MODES,
    AA_PLACE_ID,
    AA_SHOP_ITEMS,
    anime_adventures_metadata,
    import_assets_from_nitmas_zip,
)
from .pack_format import ALLOWED_CATEGORIES, ALLOWED_PACK_KEYS, sanitize_pack, validate_pack
from .registry import GameDefinition, GameRegistry

__all__ = [
    "AA_CURSES",
    "AA_DROPS",
    "AA_MAPS",
    "AA_MODES",
    "AA_PLACE_ID",
    "AA_SHOP_ITEMS",
    "ALLOWED_CATEGORIES",
    "ALLOWED_PACK_KEYS",
    "GameDefinition",
    "GameRegistry",
    "anime_adventures_metadata",
    "import_assets_from_nitmas_zip",
    "sanitize_pack",
    "validate_pack",
]
