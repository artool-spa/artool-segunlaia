"""Fixtures del universo declarado."""
from __future__ import annotations

import pytest

from segunlaia.api.maqueta.universe import Universe


@pytest.fixture(scope="session")
def universe() -> Universe:
    return Universe()
