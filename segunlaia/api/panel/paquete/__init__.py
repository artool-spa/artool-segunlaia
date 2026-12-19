"""El panel levantado desde un paquete de datos (`docs/PAQUETE_DE_DATOS.md`).

    python -m segunlaia.api.panel.paquete <carpeta-del-paquete>

- `carga.py`: la carpeta → los tres almacenes del panel, con la zona
  cualitativa ya calculada.
- `__main__.py`: el arranque local, sin Google Cloud.

Este archivo no importa nada a propósito: `python -m` lo importa ANTES de
`__main__.py`, y `__main__.py` tiene que fijar el entorno antes de que se
importe `store.py` (ver `aislar_de_google_cloud`).
"""
