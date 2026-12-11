from __future__ import annotations

from src.api.art import router as art_router
from src.api.concepts import router as concepts_router
from src.api.v1 import router as v1_router

__all__ = ["art_router", "concepts_router", "v1_router"]
