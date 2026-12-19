"""El scoring del índice: matcher, menciones, jueces, pesos y fórmulas.

Cada módulo documenta lo suyo. Aquí se reexporta el matcher (`matching`).
"""
from segunlaia.scoring.matching import (  # noqa: F401
    BrandMatcher,
    Mention,
    normalize_text,
)
