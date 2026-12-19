"""Toda action de los workflows va fijada por SHA de commit, con la versión en
un comentario al lado (C14)."""
import re
from pathlib import Path

WORKFLOWS = Path(__file__).parent.parent.parent / ".github" / "workflows"


def test_las_actions_van_fijadas_por_sha_con_su_version():
    usos = []
    for f in sorted(WORKFLOWS.glob("*.y*ml")):
        for n, linea in enumerate(f.read_text().splitlines(), 1):
            m = re.match(r"\s*-?\s*uses:\s*(\S+)(.*)", linea)
            if m and not m[1].startswith("./"):
                usos.append((f.name, n, m[1], m[2]))
    assert usos
    for archivo, n, ref, resto in usos:
        assert re.search(r"@[0-9a-f]{40}$", ref), f"{archivo}:{n} {ref} sin SHA"
        assert re.search(r"#\s*v\d+\.\d+", resto), f"{archivo}:{n} sin versión en comentario"
