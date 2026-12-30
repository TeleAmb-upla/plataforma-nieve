# -*- coding: utf-8 -*-
"""Constantes y utilidades comunes del pipeline de la plataforma web de nieve.

La plataforma trabaja sobre una grilla geografica unica (EPSG:4326) de 0,005 grados (~500 m)
que cubre Chile continental. Cada producto mensual se reproyecta a esa grilla, se cuantiza a 8 bits
y se guarda como PNG indexado (liviano y legible por el navegador).
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
from rasterio.transform import from_origin

BASE = Path(__file__).resolve().parents[3]        # carpeta FONDEF_IT; no depende de la IP del servidor
SITE = BASE / "Hito_Plataforma_Web" / "plataforma"
CACHE = Path(os.environ.get("PLAT_CACHE", r"C:\Users\Javier\tmp_hito\plat_cache"))   # temporales locales (rapido)
CACHE.mkdir(parents=True, exist_ok=True)

# ---- grilla nacional -------------------------------------------------------------------------
W_LON, E_LON, N_LAT, S_LAT, RES = -76.0, -66.0, -17.5, -56.0, 0.005
NCOL = int(round((E_LON - W_LON) / RES))
NROW = int(round((N_LAT - S_LAT) / RES))
TRANSFORM = from_origin(W_LON, N_LAT, RES, RES)
CRS = "EPSG:4326"

# area de cada celda (km2) por fila
_lat_c = N_LAT - (np.arange(NROW) + 0.5) * RES
CELL_KM2 = ((RES * 111.195) ** 2 * np.cos(np.radians(_lat_c))).astype("float64")

SHP = BASE / "IT_SWE" / "Cuencas_BNA" / "Cuencas_BNA.shp"
SIX = ["043", "054", "057", "081", "094", "115"]
SIX_NAMES = {"043": "Río Elqui", "054": "Río Aconcagua", "057": "Río Maipo", "081": "Río Itata",
             "094": "Río Toltén", "115": "Río Baker"}

SENSORS = {
    "viirs": dict(folder=BASE / "IT_VIIRS/data/viirs/02_all_steps", prefix="TAC_VIIRS"),
    "modis": dict(folder=BASE / "IT_VIIRS/data/modis/02_all_steps", prefix="TAC_MODIS"),
}


def month_range(y0: int, m0: int, y1: int, m1: int):
    y, m = y0, m0
    while (y, m) <= (y1, m1):
        yield y, m
        m += 1
        if m == 13:
            y, m = y + 1, 1


def basins_chile():
    """Cuencas BNA de Chile (sin el poligono de Argentina), una fila por COD_CUEN, con id entero 1..N."""
    import geopandas as gpd
    g = gpd.read_file(SHP)
    g = g[~g.REGION.str.contains("Argentina", case=False, na=False)].copy()
    g["COD_CUEN"] = g.COD_CUEN.astype(str).str.zfill(3)
    g = g.dissolve(by="COD_CUEN", aggfunc="first").reset_index()
    g = g.sort_values("COD_CUEN").reset_index(drop=True)
    g["bid"] = np.arange(1, len(g) + 1)
    return g


CSV46 = BASE / "Hito_Plataforma_Web" / "cuencas_nivales_46.csv"


def basin_set():
    """Cuencas de la plataforma = las listadas en cuencas_nivales_46.csv (editable). Devuelve ids, recorte y una huella."""
    import hashlib

    import pandas as pd
    csv = pd.read_csv(CSV46, dtype={"codigo_BNA": str})
    csv["codigo_BNA"] = csv.codigo_BNA.str.zfill(3)
    g = basins_chile()
    g = g[g.COD_CUEN.isin(csv.codigo_BNA)].copy()
    lab = labels_raster()
    mask = np.isin(lab, g.bid.values)
    rows = np.where(mask.any(1))[0]
    cols = np.where(mask.any(0))[0]
    r0, r1, c0, c1 = int(rows[0]), int(rows[-1]) + 1, int(cols[0]), int(cols[-1]) + 1
    key = hashlib.md5((",".join(sorted(g.COD_CUEN)) + f"|{r0},{r1},{c0},{c1}").encode()).hexdigest()[:10]
    tr = from_origin(W_LON + c0 * RES, N_LAT - r0 * RES, RES, RES)
    lab_c = lab[r0:r1, c0:c1]
    windows, basin_bounds = {}, {}
    for code, bid in zip(g.COD_CUEN, g.bid):
        sel = lab_c == int(bid)
        if not sel.any():
            continue
        rr = np.flatnonzero(sel.any(1)); cc = np.flatnonzero(sel.any(0))
        a, b, c, d = int(rr[0]), int(rr[-1]) + 1, int(cc[0]), int(cc[-1]) + 1
        west, north = tr * (c, a)
        east, south = tr * (d, b)
        windows[code] = (a, b, c, d, int(bid))
        basin_bounds[code] = [[south, west], [north, east]]
    return dict(csv=csv, g=g, ids=g.bid.tolist(), codes=g.COD_CUEN.tolist(), crop=(r0, r1, c0, c1), key=key,
                lab=lab_c, inset=mask[r0:r1, c0:c1], transform=tr, shape=(r1 - r0, c1 - c0),
                cell_km2=CELL_KM2[r0:r1], windows=windows, basin_bounds=basin_bounds,
                bounds=[[N_LAT - r1 * RES, W_LON + c0 * RES], [N_LAT - r0 * RES, W_LON + c1 * RES]])


def labels_raster():
    f = CACHE / "labels.npy"
    if f.exists():
        return np.load(f)
    from rasterio import features
    g = basins_chile()
    lab = features.rasterize(((geom, int(b)) for geom, b in zip(g.geometry, g.bid)), out_shape=(NROW, NCOL),
                             transform=TRANSFORM, fill=0, dtype="uint8")
    np.save(f, lab)
    return lab
