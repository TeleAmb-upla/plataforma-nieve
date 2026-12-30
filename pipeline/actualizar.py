# -*- coding: utf-8 -*-
"""Actualiza la plataforma web a partir de los proyectos fuente (IT_VIIRS, IT_HLSS30, IT_SWE).

Descubre todo lo disponible, procesa SOLO lo nuevo o modificado y vuelve a ensamblar los datos del visor.

  sensores : promedios mensuales MODIS y VIIRS (mosaicos diarios TAC)  -> layers/{viirs,modis}/AAAA-MM.webp
  capas    : SWE, HLSS30 y Sentinel-2 mensuales (LIS_STAC)               -> layers/{swe,hls,s2}/CCC_AAAA-MM.webp
  ensamblar: data/meta.js, series.js, basins.js, val.js

Las capas son WebP sin perdida, cuantizadas (16 niveles SCI, 64 niveles SWE), enmascaradas al poligono de
las cuencas y recortadas al area de interes; los pixeles fuera de las cuencas son transparentes.

Uso:  python actualizar.py [sensores] [capas] [ensamblar] [--workers 6] [--desde 2000-01]
      (sin argumentos: todo)
"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from PIL import Image
from pyproj import Transformer
from rasterio import features
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from rasterio.windows import from_bounds, transform as win_transform

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BASE, CACHE, SENSORS, SIX_NAMES, SITE, basin_set, month_range  # noqa: E402

LAYERS = SITE / "layers"
DATA = SITE / "data"
ITEMS = CACHE / "items"
for d in (LAYERS, DATA, ITEMS):
    d.mkdir(parents=True, exist_ok=True)

SWE_DIR = BASE / "IT_SWE/results/products/monthly_sd"
SWE_FROM, SWE_TO = "2017-01", "2026-11"          # serie Sentinel-1; se publica lo que exista dentro de este rango
# Los mapas anteriores a 2025 escritos antes de esta fecha tienen huecos falsos en 0 mm (celdas ERA5 sin temperatura,
# corregido en produce_pbs_fsca_s1_maps.py). Elqui no se ve afectado. Al regenerarlos entran solos.
SWE_FIX = datetime(2026, 12, 11, 10, 0).timestamp()
SWE_SIN_HUECOS = {"043"}
HLS_ROOTS = [Path(r"C:\Users\Javier\lis_work\LIS_STAC\HLSS30"), BASE / "IT_HLSS30/LIS_STAC/HLSS30"]
S2_ROOTS = [Path(r"C:\Users\Javier\lis_work\LIS_STAC\S2"), BASE / "IT_HLSS30/LIS_STAC/S2"]
HLS_DAILY = BASE / "IT_HLSS30/HLSS30_LIS_054"                       # Aconcagua 2025, serie diaria LIS
HLS_QC = BASE / "IT_HLSS30/analisis_054_2025/diario_054_2025.csv"
RES_DIR = BASE / "Hito_Plataforma_Web" / "validacion" / "resultados"

N_SCI, N_SWE, SWE_VMAX = 11, 64, 800.0       # SCI en pasos de 10 %; SWE con escala raiz cuadrada
SWE_VIS_MIN = 5.0                               # mm; bajo este valor el mapa no pinta nieve
LITE_KINDS, LITE_PX = {"s2", "hls", "swe"}, 1200
MIN_DAYS = 10                    # un mes se publica si tiene al menos 10 dias con mosaico
MIN_CLEAR = 3                    # SCI mensual solo donde hubo >= 3 dias despejados


# ------------------------------------------------------------------------------------------- paletas
def _hex(h):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)]


def ramp(stops, n):
    pos = np.array([s[0] for s in stops], float)
    rgb = np.array([_hex(s[1]) for s in stops], float)
    al = np.array([s[2] for s in stops], float)
    x = np.linspace(0, 1, n)
    out = np.zeros((n, 4))
    for c in range(3):
        out[:, c] = np.interp(x, pos, rgb[:, c])
    out[:, 3] = np.interp(x, pos, al)
    return np.round(out).astype("uint8")


PISO = [224, 228, 232, 255]          # 0 % de nieve, solo dentro de la cuenca


def pal_sci(n=N_SCI, piso=False):
    p = ramp([(0, "#dbe9f6", 150), (0.35, "#8fbde6", 205), (0.7, "#3a7cc0", 228), (1, "#0f2f6b", 240)], n)
    if piso:
        p[0] = PISO                          # el gris marca la cuenca monitoreada; afuera sigue transparente
    else:
        p[0, 3] = 0
    return p


def pal_swe(n=N_SWE):
    p = ramp([(0, "#c9e9f6", 0), (0.06, "#c9e9f6", 150), (0.12, "#8fd0f0", 195), (0.25, "#4aa3e0", 215), (0.4, "#2f6fc0", 228),
              (0.55, "#3a47a8", 236), (0.72, "#6a2f9e", 243), (0.88, "#a42a86", 248), (1, "#d6226a", 250)], n)
    p[0, 3] = 0
    return p


def write_layer(idx, pal, path: Path):
    """idx: uint8, 0 = sin dato; k>=1 -> pal[k-1]. Guarda WebP RGBA sin perdida."""
    full = np.vstack([[0, 0, 0, 0], pal]).astype("uint8")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.stem + ".tmp.webp")
    im = Image.fromarray(full[idx], "RGBA")
    im.save(tmp, "WEBP", lossless=True, quality=100, method=6)
    tmp.replace(path)
    if path.parent.name in LITE_KINDS:          # version liviana para «Todas» y la reproduccion (limite de GitHub Pages)
        s = min(1.0, LITE_PX / max(im.size))
        if s < 1:
            im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.NEAREST)
        lite = path.parent / "lite" / path.name
        lite.parent.mkdir(exist_ok=True)
        tmp = lite.with_name(lite.stem + ".tmp.webp")
        im.save(tmp, "WEBP", lossless=True, quality=100, method=4)
        tmp.replace(lite)
    return path.stat().st_size


def q_sci(sci):
    idx = np.zeros(sci.shape, "uint8")
    ok = np.isfinite(sci)
    idx[ok] = np.round(np.clip(sci[ok], 0, 100) / 100 * (N_SCI - 1)).astype("uint8") + 1
    return idx


def q_swe(v):
    idx = np.zeros(v.shape, "uint8")
    ok = np.isfinite(v) & (v >= SWE_VIS_MIN)
    idx[ok] = np.round(np.sqrt(np.clip(v[ok], 0, SWE_VMAX) / SWE_VMAX) * (N_SWE - 1)).astype("uint8") + 1
    return idx


# ------------------------------------------------------------------------------------------- estado por proceso
B = None


def _init():
    global B
    B = basin_set()


def jwrite(path: Path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj), encoding="utf-8")
    tmp.replace(path)


def jread(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:       # noqa: BLE001
        return None


# ------------------------------------------------------------------------------------------- sensores
def sensor_months(sens):
    cfg = SENSORS[sens]
    out: dict[str, list] = {}
    for ydir in sorted(cfg["folder"].iterdir()):
        if not ydir.name.isdigit():
            continue
        y = int(ydir.name)
        head = f"{cfg['prefix']}.A{y}"
        with os.scandir(ydir) as it:                       # scandir: tamano sin una consulta de red por archivo
            for e in it:
                if not (e.name.startswith(head) and e.name.endswith(".mosaic.tif")):
                    continue
                try:
                    doy = int(e.name[len(head) - 0:][0:3])
                    if e.stat().st_size == 0:
                        continue
                except Exception:       # noqa: BLE001
                    continue
                d = date(y, 1, 1) + timedelta(doy - 1)
                out.setdefault(f"{d.year}-{d.month:02d}", []).append(e.name)
    return {k: v for k, v in out.items() if len(v) >= MIN_DAYS}


def window_for(src):
    tr = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
    LL, AA = np.meshgrid(np.linspace(-76, -66, 60), np.linspace(-56, -22.6, 200))
    X, Y = tr.transform(LL, AA)
    return from_bounds(X.min(), Y.min(), X.max(), Y.max(), src.transform).round_offsets().round_lengths()


def sensor_task(a):
    sens, ym, files = a
    t0 = time.time()
    cfg = SENSORS[sens]
    y = int(ym[:4])
    snow = clear = tot = direct = None
    win = wtr = crs = None
    n = 0
    for name in files:
        yy = int(name.split(".A")[1][:4])
        p = cfg["folder"] / str(yy) / name
        try:
            with rasterio.open(p) as s:
                if win is None:
                    win = window_for(s); wtr = win_transform(win, s.transform); crs = s.crs
                arr = s.read(window=win)
        except Exception:       # noqa: BLE001
            continue
        cls, qa = arr[0], arr[1]
        if snow is None:
            snow = np.zeros(cls.shape, "uint8"); clear = snow.copy(); tot = snow.copy(); direct = snow.copy()
        sn = cls == 100
        cl = sn | (cls == 50)
        snow += sn; clear += cl; tot += cls != 255; direct += cl & (qa >= 10) & (qa <= 12)
        n += 1
    if n < MIN_DAYS:
        return "sens", f"{sens} {ym}", "sin datos suficientes"
    out = {}
    for k, ar in (("snow", snow), ("clear", clear), ("tot", tot), ("direct", direct)):
        dst = np.zeros(B["shape"], "uint8")
        reproject(ar, dst, src_transform=wtr, src_crs=crs, dst_transform=B["transform"], dst_crs="EPSG:4326",
                  resampling=Resampling.nearest)       # sin dst_nodata: GDAL cambiaria los ceros validos por 1
        out[k] = dst
    w = np.repeat(B["cell_km2"][:, None], B["shape"][1], axis=1).ravel()
    lab = B["lab"].ravel().astype(np.int64)
    nb = int(lab.max()) + 1
    sums = {k: np.bincount(lab, weights=w * v.ravel(), minlength=nb) for k, v in out.items()}
    with np.errstate(invalid="ignore", divide="ignore"):
        cl = out["clear"].astype("float32")
        sci = np.where((cl >= MIN_CLEAR) & B["inset"], 100.0 * out["snow"] / cl, np.nan)
    idx = q_sci(sci)
    idx[(idx == 0) & (B["lab"] > 0)] = 1       # dentro de la cuenca, 0 % se dibuja; afuera queda transparente
    size = guardar_cuencas(idx, sens, ym)
    rec = dict(kind="sens", sens=sens, ym=ym, ndias=len(files), key=B["key"],
               b={str(i): [float(sums[k][i]) for k in ("snow", "clear", "tot", "direct")] for i in B["ids"]})
    jwrite(ITEMS / f"sens_{sens}_{ym}.json", rec)
    return "sens", f"{sens} {ym}", f"{n} dias, {size / 1024:.0f} KB, {time.time() - t0:.0f}s"


def guardar_cuencas(idx, sens, ym):
    """Una imagen por cuenca, recortada a su poligono. Lo que cae fuera de esa cuenca no se guarda."""
    pal = pal_sci(piso=True)
    total = 0
    for code, (r0, r1, c0, c1, bid) in B["windows"].items():
        tile = idx[r0:r1, c0:c1].copy()
        tile[B["lab"][r0:r1, c0:c1] != bid] = 0
        total += write_layer(tile, pal, LAYERS / sens / f"{code}_{ym}.webp")
    return total


def plan_sensors(desde):
    bs = basin_set()
    key, probe = bs["key"], "054" if "054" in bs["windows"] else next(iter(bs["windows"]))
    tasks = []
    for sens in SENSORS:
        for ym, files in sensor_months(sens).items():
            if ym < desde:
                continue
            j = jread(ITEMS / f"sens_{sens}_{ym}.json")
            if j and j.get("ndias") == len(files) and j.get("key") == key and (LAYERS / sens / f"{probe}_{ym}.webp").exists():
                continue
            tasks.append((sens, ym, sorted(files)))
    tasks.sort(key=lambda t: t[1], reverse=True)               # primero lo mas reciente
    return tasks


# ------------------------------------------------------------------------------------------- grillas por cuenca
def basin_grid(code, res_base, max_px=3600):
    g = B["g"]
    row = g[g.COD_CUEN == code].iloc[0]
    x0, y0, x1, y1 = row.geometry.bounds
    pad = 0.03
    x0, y0, x1, y1 = x0 - pad, y0 - pad, x1 + pad, y1 + pad
    res = max(res_base, max(x1 - x0, y1 - y0) / max_px)
    ncol = int(np.ceil((x1 - x0) / res)); nrow = int(np.ceil((y1 - y0) / res))
    tr = from_origin(x0, y1, res, res)
    mask = features.rasterize([(row.geometry, 1)], out_shape=(nrow, ncol), transform=tr, fill=0, dtype="uint8").astype(bool)
    return dict(transform=tr, shape=(nrow, ncol), mask=mask, bounds=[[y1 - nrow * res, x0], [y1, x0 + ncol * res]],
                cell_km2=(res * 111.195) ** 2 * np.cos(np.radians(y1 - (np.arange(nrow) + 0.5) * res)))


# ------------------------------------------------------------------------------------------- SWE
def swe_items():
    """Solo el producto adoptado, entre SWE_FROM y SWE_TO, sin los mapas historicos con huecos de ERA5."""
    out = {}
    if not SWE_DIR.exists():
        return out
    pat = re.compile(r"^(\d{3})_(\d{4}-\d{2})_swe_mm_pbs_s1\.tif$")
    now = time.time()
    for d in sorted(SWE_DIR.iterdir()):
        if not d.is_dir():
            continue
        for f in d.iterdir():
            m = pat.match(f.name)
            if not m or m.group(1) not in B_CODES:
                continue
            ym = m.group(2)
            if ym < SWE_FROM or ym > SWE_TO:
                continue
            f5 = d / f.name.replace("_swe_mm", "_500m_swe_mm")
            st = f.stat()
            if ym < "2025-01" and m.group(1) not in SWE_SIN_HUECOS and st.st_mtime < SWE_FIX:
                continue
            if not f5.exists() or now - st.st_mtime < 180 or now - f5.stat().st_mtime < 180:
                continue
            out[(m.group(1), ym)] = (f, f5, f"{st.st_mtime:.0f}|{st.st_size}|vis{SWE_VIS_MIN:g}")
    return out


def swe_task(a):
    (code, ym), (f10, f500, key) = a
    t0 = time.time()
    G = basin_grid(code, 0.001)
    with rasterio.open(f10) as s:
        v = s.read(1, out_shape=(s.height // 10, s.width // 10), resampling=Resampling.average).astype("float32")
        nod = s.nodata
        tr10 = s.transform * s.transform.scale(s.width / v.shape[1], s.height / v.shape[0])
        crs = s.crs
    if nod is not None:
        v[v == nod] = np.nan
    dst = np.full(G["shape"], np.nan, "float32")
    reproject(v, dst, src_transform=tr10, src_crs=crs, dst_transform=G["transform"], dst_crs="EPSG:4326",
              resampling=Resampling.nearest, src_nodata=np.nan, dst_nodata=np.nan)
    dst[~G["mask"]] = np.nan
    size = write_layer(q_swe(dst), pal_swe(), LAYERS / "swe" / f"{code}_{ym}.webp")
    with rasterio.open(f500) as s:
        b = s.read(1).astype("float32")
        if s.nodata is not None:
            b[b == s.nodata] = np.nan
        pix = abs(s.res[0] * s.res[1]) / 1e6
        poly = B["g"].query("COD_CUEN == @code").to_crs(s.crs).geometry.iloc[0]
        inside = features.geometry_mask([poly], out_shape=b.shape, transform=s.transform, invert=True)
    x = b[np.isfinite(b) & inside]
    if x.size == 0:
        rec = dict(kind="swe", code=code, ym=ym, key=key, bounds=G["bounds"], area_km2=0.0,
                   mean=None, p95=None, max=None, area_nieve=0.0, vol_hm3=0.0)
    else:
        snow = x >= 10
        rec = dict(kind="swe", code=code, ym=ym, key=key, bounds=G["bounds"], area_km2=float(x.size * pix),
                   mean=float(x.mean()), p95=float(np.percentile(x, 95)), max=float(x.max()),
                   area_nieve=float(snow.sum() * pix), vol_hm3=float(x.sum() * pix * 1e-3))
    jwrite(ITEMS / f"swe_{code}_{ym}.json", rec)
    return "swe", f"{code} {ym}", f"{size / 1024:.0f} KB, {time.time() - t0:.0f}s"


# ------------------------------------------------------------------------------------------- HLSS30 y Sentinel-2
def _lis_months(roots, pat):
    """Mosaicos mensuales LIS (bandas SCI, CCI, pixel_count). Gana el archivo mas reciente."""
    out = {}
    rx = re.compile(pat)
    for root in roots:
        if not root.exists():
            continue
        for d in root.iterdir():
            if not d.is_dir() or d.name not in B_CODES:
                continue
            for f in d.iterdir():
                m = rx.match(f.name)
                if not m:
                    continue
                st = f.stat()
                if st.st_size == 0 or time.time() - st.st_mtime < 180:
                    continue
                k = (m.group(1), f"{m.group(2)}-{m.group(3)}")
                if k not in out or st.st_mtime > out[k][2]:
                    out[k] = ("lis", f, st.st_mtime, f"{st.st_mtime:.0f}|{st.st_size}")
    return out


def hls_items():
    out = _lis_months(HLS_ROOTS, r"^HLSS30_(\d{3})_(\d{4})_(\d{2})\.tif$")
    # respaldo: Aconcagua 2025 desde la serie diaria LIS (solo meses que LIS_STAC aun no trae)
    if "054" in B_CODES and HLS_QC.exists() and HLS_DAILY.exists():
        qc = pd.read_csv(HLS_QC, parse_dates=["fecha"])
        key = f"daily|{HLS_QC.stat().st_mtime:.0f}"
        for m in sorted(qc.fecha.dt.month.unique()):
            ym = f"2025-{m:02d}"
            if ("054", ym) not in out and (qc[(qc.fecha.dt.month == m) & (qc.qc == "ok")].shape[0] > 0):
                out[("054", ym)] = ("daily", None, 0, key)
    return out


def _hls_stats(G, sci, cci):
    msk = G["mask"]
    w = G["cell_km2"][:, None] * np.ones((1, sci.shape[1]))
    sel = msk & np.isfinite(sci)
    selc = msk & np.isfinite(cci)
    return dict(sci=float((w * sci)[sel].sum() / w[sel].sum()) if sel.any() else None,
                cci=float((w * cci)[selc].sum() / w[selc].sum()) if selc.any() else None,
                cobertura=float(100 * sel.sum() / max(msk.sum(), 1)))


def s2_items():
    return _lis_months(S2_ROOTS, r"^S2_(\d{3})_(\d{4})_(\d{2})\.tif$")


def sci_month_task(kind, res, a):
    (code, ym), (src, path, _, key) = a
    t0 = time.time()
    G = basin_grid(code, res)
    extra = {}
    if src == "lis":
        with rasterio.open(path) as s:
            h, w = s.height // 2, s.width // 2
            arr = s.read(out_shape=(3, h, w), resampling=Resampling.nearest).astype("float32")
            tr = s.transform * s.transform.scale(s.width / w, s.height / h)
            crs, tags = s.crs, s.tags()
        dst = []
        for i in range(3):
            d = np.full(G["shape"], np.nan, "float32")
            reproject(arr[i], d, src_transform=tr, src_crs=crs, dst_transform=G["transform"], dst_crs="EPSG:4326",
                      resampling=Resampling.nearest, src_nodata=np.nan, dst_nodata=np.nan)
            dst.append(d)
        sci, cci = dst[0], dst[1]
        extra = dict(escenas=int(tags.get("escenas_ok", 0) or 0), dias=int(tags.get("dias", 0) or 0))
    else:                                                      # Aconcagua 2025 diario con control de calidad
        m = int(ym[5:])
        qc = pd.read_csv(HLS_QC, parse_dates=["fecha"])
        qc = qc[qc.fecha.dt.month == m]
        snow = clear = tot = None
        for d in qc[qc.qc == "ok"].fecha.dt.strftime("%Y%m%d"):
            p = HLS_DAILY / f"HLSS30_054_{d}_LIS.tif"
            if not p.exists():
                continue
            with rasterio.open(p) as s:
                x = s.read(1); tr, crs = s.transform, s.crs
            if snow is None:
                snow = np.zeros(x.shape, "uint8"); clear = snow.copy(); tot = snow.copy()
            snow += x == 100; clear += (x == 100) | (x == 0); tot += x != 254
        if snow is None:
            return kind, f"{code} {ym}", "sin datos"
        r = {}
        for k, ar in (("snow", snow), ("clear", clear), ("tot", tot)):
            d = np.zeros(G["shape"], "uint8")
            reproject(ar, d, src_transform=tr, src_crs=crs, dst_transform=G["transform"], dst_crs="EPSG:4326", resampling=Resampling.nearest)
            r[k] = d.astype("float32")
        with np.errstate(invalid="ignore", divide="ignore"):
            sci = np.where(r["clear"] >= 2, 100.0 * r["snow"] / r["clear"], np.nan)
            cci = np.where(r["tot"] > 0, 100.0 * (1 - r["clear"] / r["tot"]), np.nan)
        extra = dict(escenas=int((qc.qc == "ok").sum()), dias=int(len(qc)), fuente="diario")
    sci[~G["mask"]] = np.nan
    if not np.isfinite(sci).any():
        jwrite(ITEMS / f"{kind}_{code}_{ym}.json", dict(kind=kind, code=code, ym=ym, key=key, vacio=True))
        return kind, f"{code} {ym}", "mes sin dato util"
    size = write_layer(q_sci(sci), pal_sci(), LAYERS / kind / f"{code}_{ym}.webp")
    st = _hls_stats(G, sci, cci)
    jwrite(ITEMS / f"{kind}_{code}_{ym}.json", dict(kind=kind, code=code, ym=ym, key=key, bounds=G["bounds"], **st, **extra))
    return kind, f"{code} {ym}", f"{size / 1024:.0f} KB, {time.time() - t0:.0f}s"


def hls_task(a):
    return sci_month_task("hls", 0.0005, a)


def s2_task(a):
    return sci_month_task("s2", 0.00018, a)


def _plan_sci(kind, items, fn):
    tasks = []
    for k, v in items.items():
        j = jread(ITEMS / f"{kind}_{k[0]}_{k[1]}.json")
        if j and j.get("key") == v[3] and ((LAYERS / kind / f"{k[0]}_{k[1]}.webp").exists() or j.get("vacio")):
            continue
        tasks.append((fn, (k, v)))
    return tasks


def plan_capas():
    tasks = []
    for k, v in swe_items().items():
        j = jread(ITEMS / f"swe_{k[0]}_{k[1]}.json")
        if j and j.get("key") == v[2] and (LAYERS / "swe" / f"{k[0]}_{k[1]}.webp").exists():
            continue
        tasks.append((swe_task, (k, v)))
    tasks += _plan_sci("hls", hls_items(), hls_task)
    tasks += _plan_sci("s2", s2_items(), s2_task)
    tasks.sort(key=lambda t: t[1][0][1], reverse=True)
    return tasks


def _run(fn_args):
    fn, a = fn_args
    try:
        return fn(a)
    except Exception as e:       # noqa: BLE001
        return "error", str(a[:2])[:60], repr(e)[:200]


def run_pool(tasks, workers, label):
    print(f"[{label}] {len(tasks)} pendientes", flush=True)
    if not tasks:
        return
    t0 = time.time()
    with Pool(workers, initializer=_init, maxtasksperchild=25) as pool:
        for i, (kind, name, msg) in enumerate(pool.imap_unordered(_run, tasks), 1):
            print(f"[{label} {i}/{len(tasks)}] {kind} {name}: {msg} (t={time.time() - t0:.0f}s)", flush=True)


# ------------------------------------------------------------------------------------------- ensamblado
def r(x, d=1):
    return None if x is None or not np.isfinite(x) else round(float(x), d)


def jsw(name, var, obj):
    (DATA / name).write_text(f"window.{var} = " + json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")


def css(p):
    return [f"rgba({a},{b},{c},{d / 255:.2f})" for a, b, c, d in p]


def ensamblar():
    Bs = basin_set()
    key = Bs["key"]
    csv = Bs["csv"].set_index("codigo_BNA")
    g = Bs["g"]
    bid_of = dict(zip(g.COD_CUEN, g.bid))
    lab = Bs["lab"]
    wcell = np.repeat(Bs["cell_km2"][:, None], lab.shape[1], axis=1)
    area_b = {int(i): float(wcell[lab == i].sum()) for i in Bs["ids"]}

    # --- sensores
    sens = {}
    for s in SENSORS:
        d = {}
        for f in ITEMS.glob(f"sens_{s}_*.json"):
            j = jread(f)
            if j and j.get("key") == key and (LAYERS / s / f"054_{j['ym']}.webp").exists():
                d[j["ym"]] = j
        sens[s] = d
    allm = {m for s in sens for m in sens[s]}
    allm |= {f.stem[-7:] for pre in ("swe", "hls", "s2") for f in ITEMS.glob(f"{pre}_*.json")}
    allm = sorted(allm)
    months = [f"{y}-{m:02d}" for y, m in month_range(int(allm[0][:4]), int(allm[0][5:]), int(allm[-1][:4]), int(allm[-1][5:]))]

    def series(rec_list):
        sci, cci, dr = [], [], []
        for rec in rec_list:
            if rec is None or rec[2] <= 0:
                sci.append(None); cci.append(None); dr.append(None); continue
            sn, cl, to, di = rec
            sci.append(r(100 * sn / cl) if cl > 0 else None)
            cci.append(r(100 * (1 - cl / to)))
            dr.append(r(100 * di / cl) if cl > 0 else None)
        return dict(sci=sci, cci=cci, dir=dr)

    def clim(vals, yr_ok):
        mean, lo, hi = [], [], []
        for k in range(12):
            v = [vals[i] for i, m in enumerate(months) if int(m[5:]) == k + 1 and vals[i] is not None and m[:4] in yr_ok]
            if len(v) >= 4:
                mean.append(r(np.mean(v))); lo.append(r(np.percentile(v, 10))); hi.append(r(np.percentile(v, 90)))
            else:
                mean.append(None); lo.append(None); hi.append(None)
        return dict(mean=mean, lo=lo, hi=hi)

    S = {"months": months, "nac": {}, "basin": {}, "clim": {"nac": {}, "basin": {}}, "swe": {}, "hls": {}, "s2": {}}
    for s in sens:
        yrs = {m[:4] for m in sens[s]}
        full = {y for y in yrs if all(f"{y}-{k:02d}" in sens[s] for k in range(1, 13))}      # climatologia: anios completos
        recs = [[sum(sens[s][m]["b"][str(i)][k] for i in Bs["ids"]) for k in range(4)] if m in sens[s] else None for m in months]
        S["nac"][s] = series(recs)
        S["clim"]["nac"][s] = clim(S["nac"][s]["sci"], full)
        for i in Bs["ids"]:
            S["basin"].setdefault(int(i), {})[s] = series([sens[s][m]["b"][str(i)] if m in sens[s] else None for m in months])
            S["clim"]["basin"].setdefault(int(i), {})[s] = clim(S["basin"][int(i)][s]["sci"], full)
    S["nac"]["area"] = r(sum(area_b.values()), 0)

    # --- una capa por cuenca (VIIRS y MODIS recortados; SWE y HLSS30)
    layers = {s: {code: {"bounds": bnds, "months": sorted(sens[s])} for code, bnds in Bs["basin_bounds"].items()} for s in sens}
    layers["swe"] = {}
    for f in ITEMS.glob("swe_*.json"):
        j = jread(f)
        if not j or j["code"] not in Bs["codes"] or not (SWE_FROM <= j["ym"] <= SWE_TO):
            continue
        if not (LAYERS / "swe" / f"{j['code']}_{j['ym']}.webp").exists():
            continue
        S["swe"].setdefault(j["code"], {})[j["ym"]] = {k: r(j[k]) for k in ("mean", "p95", "max", "area_nieve", "vol_hm3")}
        L = layers["swe"].setdefault(j["code"], {"bounds": j["bounds"], "months": []}); L["months"].append(j["ym"])
    for kind in ("hls", "s2"):
        layers[kind] = {}
        for f in ITEMS.glob(f"{kind}_*.json"):
            j = jread(f)
            if not j or j.get("vacio") or j["code"] not in Bs["codes"] or not (LAYERS / kind / f"{j['code']}_{j['ym']}.webp").exists():
                continue
            S[kind].setdefault(j["code"], {})[j["ym"]] = {k: r(j.get(k)) for k in ("sci", "cci", "cobertura")} | {"n": j.get("escenas")}
            L = layers[kind].setdefault(j["code"], {"bounds": j["bounds"], "months": []}); L["months"].append(j["ym"])
    for k in layers:
        for c in layers[k]:
            layers[k][c]["months"] = sorted(set(layers[k][c]["months"]))

    # --- cuencas
    basins = []
    for code in sorted(Bs["codes"]):
        row = csv.loc[code]
        basins.append({"id": int(bid_of[code]), "code": code, "name": str(row.cuenca), "region": str(row.region),
                       "area": r(row.area_km2, 0), "six": str(row.alta_resolucion_10m).strip().lower() == "si"})
    gj = g.copy()
    gj["geometry"] = gj.geometry.simplify(0.004, preserve_topology=True)
    feats = [{"type": "Feature", "properties": {"id": int(rw.bid), "code": rw.COD_CUEN}, "geometry": _geom(rw.geometry)} for _, rw in gj.iterrows()]
    jsw("basins.js", "BASINS_GEO", {"type": "FeatureCollection", "features": feats})

    def month_union(kind):
        return sorted({m for c in layers[kind] for m in layers[kind][c]["months"]})

    sw_u = month_union("swe")                    # eje continuo entre el primer y el ultimo mes publicado
    sw_m = [f"{y}-{m:02d}" for y, m in month_range(int(sw_u[0][:4]), int(sw_u[0][5:]), int(sw_u[-1][:4]), int(sw_u[-1][5:]))]
    MES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
    sw_txt = " – ".join(f"{MES[int(m[5:]) - 1]} {m[:4]}" for m in (sw_m[0], sw_m[-1]))
    hl_m, s2_m = month_union("hls"), month_union("s2")
    sci_prod = {"unit": "%", "vmax": 100, "levels": N_SCI, "pal": css(pal_sci()), "scale": "lin", "title": "Cobertura de nieve (SCI)"}
    P = {"generado": datetime.now().strftime("%Y-%m-%d %H:%M"), "bounds": Bs["bounds"], "months": months, "basins": basins, "layers": layers,
         "products": {
             "viirs": {"label": "VIIRS", "sub": "375 m · Suomi-NPP + NOAA-20", "scope": "all", "months": sorted(sens["viirs"]), "unit": "%", "vmax": 100, "levels": N_SCI,
                       "pal": css(pal_sci(piso=True)), "scale": "lin", "title": "Cobertura de nieve (SCI)"},
             "modis": {"label": "MODIS", "sub": "500 m · Terra + Aqua", "scope": "all", "months": sorted(sens["modis"]), "unit": "%", "vmax": 100, "levels": N_SCI,
                       "pal": css(pal_sci(piso=True)), "scale": "lin", "title": "Cobertura de nieve (SCI)"},
             "s2": {"label": "Sentinel-2", "sub": "20 m · cobertura de nieve", "scope": "six", "months": s2_m, **sci_prod},
             "hls": {"label": "HLSS30", "sub": "30 m · Landsat + Sentinel-2", "scope": "six", "months": hl_m, **sci_prod},
             "swe": {"label": "SWE", "sub": f"{sw_txt} · 10 m", "scope": "six", "months": sw_m, "unit": "mm", "vmax": SWE_VMAX, "levels": N_SWE,
                     "pal": css(pal_swe()), "scale": "sqrt", "title": "Equivalente en agua de nieve"},
         }}
    jsw("meta.js", "PLAT", P)
    jsw("series.js", "SERIES", S)
    try:
        jsw("val.js", "VAL", build_val())
    except Exception as e:       # noqa: BLE001
        print("validacion no actualizada:", repr(e))
    print("ensamblado:", {k: len(v["months"]) for k, v in P["products"].items()},
          "| SWE", {c: len(v["months"]) for c, v in layers["swe"].items()},
          "| HLS", {c: len(v["months"]) for c, v in layers["hls"].items()},
          "| S2", {c: len(v["months"]) for c, v in layers["s2"].items()})


def _geom(geom):
    from shapely.geometry import mapping
    d = mapping(geom)

    def rnd(c):
        return [round(c[0], 4), round(c[1], 4)] if isinstance(c[0], (int, float)) else [rnd(x) for x in c]
    return {"type": d["type"], "coordinates": rnd(d["coordinates"])}


def build_val():
    v1 = json.loads((RES_DIR / "V1_resumen.json").read_text(encoding="utf-8"))
    v2 = json.loads((RES_DIR / "V2_resumen.json").read_text(encoding="utf-8"))
    v3 = json.loads((RES_DIR / "V3_resumen.json").read_text(encoding="utf-8"))
    v4 = json.loads((RES_DIR / "V4_resumen.json").read_text(encoding="utf-8"))
    md = v1["mismos_dias_5cm"]
    k5 = ["exactitud", "kappa", "recall", "precision", "falsa_nieve"]
    g = v2["sd_adoptado_loso_global"]
    sg = v2["swe_adoptado_vs_estacion"]
    hm = pd.read_csv(RES_DIR / "V3_hlss30_portillo_diario_metricas.csv")
    hm = hm[(hm.umbral_swe_mm == 10) & (hm.base == "pixel central 30 m")]

    def hrow(esc):
        x = hm[hm.escenas == esc].iloc[0]
        return {"n": int(x.n), "exactitud": r(x.exactitud, 3), "kappa": r(x.kappa, 3), "recall": r(x.recall, 3), "falsa_nieve": r(x.falsa_nieve, 3)}
    met = {s.replace("_", " ").title(): {k: r(v4[f"metricas_500m_{s}"][k], 2) for k in ("r", "mae", "sesgo")} for s in ("PORTILLO", "LAGUNA_NEGRA")}
    return {"sensores": {"n": md["n"], "n_est": v1["n_estaciones"], "viirs": {k: r(md["viirs"][k], 3) for k in k5}, "modis": {k: r(md["modis"][k], 3) for k in k5}},
            "sd": {"n": int(g["n"]), "r": r(g["r"], 2), "mae": r(g["mae"], 3), "sesgo": r(g["sesgo"], 3)},
            "swe": {"n": int(sg["n"]), "r": r(sg["r"], 2), "sesgo": r(sg["sesgo"], 1), "est": met},
            "hls": {"todas": hrow("todas las escenas"), "qc": hrow("QC: sin escenas vacias de cuenca")}}


# ------------------------------------------------------------------------------------------- recorte por cuenca
def cortar_uno(a):
    """Parte la imagen nacional ya calculada en una imagen por cuenca, sin volver a leer los mosaicos."""
    sens, ym = a
    im = np.array(Image.open(LAYERS / sens / f"{ym}.webp"))
    if im.shape[:2] != B["shape"]:
        return "cortar", f"{sens} {ym}", f"tamano distinto {im.shape[:2]}"
    piso = np.array(PISO, "uint8")
    for code, (r0, r1, c0, c1, bid) in B["windows"].items():
        tile = im[r0:r1, c0:c1].copy()
        sub = B["lab"][r0:r1, c0:c1] == bid
        tile[~sub] = 0
        tile[sub & (tile[..., 3] == 0)] = piso
        outp = LAYERS / sens / f"{code}_{ym}.webp"
        tmp = outp.with_name(outp.stem + ".part.webp")
        Image.fromarray(tile, "RGBA").save(tmp, "WEBP", lossless=True, quality=100, method=4)
        tmp.replace(outp)
    return "cortar", f"{sens} {ym}", f"{len(B['windows'])} cuencas"


def plan_cortar():
    tasks = []
    for sens in SENSORS:
        for f in (LAYERS / sens).glob("????-??.webp"):
            if not (LAYERS / sens / f"054_{f.stem}.webp").exists():
                tasks.append((sens, f.stem))
    return tasks


def borrar_mosaicos():
    for sens in SENSORS:
        for f in (LAYERS / sens).glob("????-??.webp"):
            if (LAYERS / sens / f"054_{f.stem}.webp").exists():
                f.unlink()


# ------------------------------------------------------------------------------------------- main
B_CODES: set = set()


def main():
    global B_CODES, B
    ap = argparse.ArgumentParser()
    ap.add_argument("pasos", nargs="*", choices=["sensores", "capas", "cortar", "ensamblar"])
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--desde", default="2000-01")
    a = ap.parse_args()
    pasos = a.pasos or ["sensores", "capas", "ensamblar"]
    B = basin_set()
    B_CODES = set(B["codes"])
    print(f"{len(B['codes'])} cuencas (huella {B['key']}), recorte {B['crop']}", flush=True)
    for intento in range(3):                                   # reintenta lo que fallo (p. ej. cortes de red)
        n0 = None
        if "capas" in pasos:
            t = plan_capas(); n0 = len(t)
            run_pool(t, max(1, min(a.workers, 4)), "capas")
        if "sensores" in pasos:
            t = [(sensor_task, x) for x in plan_sensors(a.desde)]; n0 = (n0 or 0) + len(t)
            run_pool(t, a.workers, "sensores")
        if not n0:
            break
        pend = len(plan_capas() if "capas" in pasos else []) + len(plan_sensors(a.desde) if "sensores" in pasos else [])
        if pend == 0 or pend >= n0:
            break
    if "cortar" in pasos:
        run_pool([(cortar_uno, t) for t in plan_cortar()], a.workers, "cortar")
        borrar_mosaicos()
    if "ensamblar" in pasos:
        ensamblar()


if __name__ == "__main__":
    main()
