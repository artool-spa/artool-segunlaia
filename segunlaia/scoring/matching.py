"""Matching de marcas con aliases (dominio T2).

Reglas de la especificación (edge cases):
- El matching usa el nombre canónico + la lista de aliases de `brands.yaml`,
  normalizado sin tildes ni mayúsculas ("Banco de Chile" ≡ "BancoChile" vía
  alias explícito, "Colún" ≡ "Colun" vía normalización).
- Marca no mencionada en una respuesta → `visibility_hit=False`, no es error.
- Los matches respetan límites de palabra: el alias "Metro" no matchea dentro
  de "metropolitana".

`mention_rank` (contrato C3/C5): orden 1-based de la primera mención de la
marca entre las marcas del set mencionadas en el mismo texto. Solo es
significativo en respuestas `level='category'`; el llamador decide dónde
aplicarlo.

Limitación conocida (se documenta, no se "arregla" acá): aliases
cortos y genéricos pueden dar falsos positivos fuera de contexto (ej. "Santa
María" en "Universidad Santa María"). El set de la POC se lee con esa reserva.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from segunlaia.config import Brand


def normalize_text(text: str) -> str:
    """Normalización canónica del matching: minúsculas (casefold), sin
    tildes/diacríticos (NFKD, se descartan los combining chars — también
    ñ→n, aplicado igual a ambos lados de la comparación) y espacios en
    blanco colapsados a uno."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped.casefold()).strip()


@dataclass(frozen=True)
class Mention:
    """Primera mención de una marca en un texto."""
    brand_id: str
    variant: str   # variante que matcheó, tal como está en brands.yaml
    start: int     # offset de la mención en el texto normalizado


class BrandMatcher:
    """Matcher del set completo de marcas.

    Compila un patrón por variante (canónico + aliases) sobre texto
    normalizado, con guardas de límite de palabra `(?<!\\w)…(?!\\w)` para no
    matchear dentro de otra palabra.
    """

    def __init__(self, brands: list[Brand]):
        self._brands = list(brands)
        # (brand_id, variante original, patrón compilado); variantes de más
        # larga a más corta para reportar la forma más específica cuando una
        # contiene a otra ("Clínica Alemana de Santiago" antes que "Alemana").
        self._patterns: list[tuple[str, str, re.Pattern[str]]] = []
        for brand in self._brands:
            seen: set[str] = set()
            variants = [brand.name, *brand.aliases]
            variants.sort(key=lambda v: len(normalize_text(v)), reverse=True)
            for variant in variants:
                norm = normalize_text(variant)
                if not norm or norm in seen:
                    continue
                seen.add(norm)
                pattern = re.compile(r"(?<!\w)" + re.escape(norm) + r"(?!\w)")
                self._patterns.append((brand.brand_id, variant, pattern))

    def find_mentions(self, text: str) -> dict[str, Mention]:
        """Primera mención por marca. Marcas no mencionadas no aparecen en el
        resultado (no es error)."""
        norm_text = normalize_text(text)
        best: dict[str, Mention] = {}
        for brand_id, variant, pattern in self._patterns:
            match = pattern.search(norm_text)
            if match is None:
                continue
            current = best.get(brand_id)
            if current is None or match.start() < current.start:
                best[brand_id] = Mention(
                    brand_id=brand_id, variant=variant, start=match.start()
                )
        return best

    def visibility_hit(self, text: str, brand_id: str) -> bool:
        """¿La marca aparece en el texto? Falso cuando no se menciona —
        dato válido, nunca excepción."""
        self._require_known(brand_id)
        return brand_id in self.find_mentions(text)

    def mention_ranks(self, text: str) -> dict[str, int]:
        """Rank 1-based de primera mención para cada marca del set mencionada
        en el texto. Desempate determinístico por brand_id (offsets iguales
        son teóricamente posibles con variantes que comparten inicio)."""
        mentions = sorted(
            self.find_mentions(text).values(),
            key=lambda m: (m.start, m.brand_id),
        )
        return {m.brand_id: rank for rank, m in enumerate(mentions, start=1)}

    def mention_rank(self, text: str, brand_id: str) -> int | None:
        """Rank de la marca en el texto; None si no se menciona."""
        self._require_known(brand_id)
        return self.mention_ranks(text).get(brand_id)

    def _require_known(self, brand_id: str) -> None:
        if all(b.brand_id != brand_id for b in self._brands):
            raise KeyError(f"brand_id fuera del set: {brand_id}")
