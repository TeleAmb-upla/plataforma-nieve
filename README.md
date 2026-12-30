# Plataforma Nieve Chile

Sitio estático (sin base de datos) con los promedios mensuales de **VIIRS**, **MODIS**, **Sentinel-2**, **HLSS30** y **SWE** para las **46 cuencas** de `../cuencas_nivales_46.csv`. VIIRS y MODIS cubren las 46. Sentinel-2, HLSS30 y SWE solo las cuencas con producto calculado.

## Abrir
La carpeta es un sitio estático: se puede abrir en local o subir a GitHub Pages, igual que los demás proyectos. Para probarla, `iniciar_plataforma.bat` (o `python servidor.py`) y abrir <http://127.0.0.1:8765/>. El mapa base requiere internet.

Enlace directo: `#p=swe&m=2025-07&b=057&t=cuenca` (`p` = viirs, modis, s2, hls, swe; `t` = resumen, cuenca, valid; `base` = light, sat).

## Formato de las capas
Una imagen por producto, mes y cuenca (`layers/`):

| Producto | Archivo | Cuantización |
|---|---|---|
| VIIRS, MODIS | `layers/{viirs,modis}/AAAA-MM.webp` (500 m, las 46 cuencas en una imagen) | SCI en 11 niveles (pasos de 10 %) |
| Sentinel-2 | `layers/s2/CCC_AAAA-MM.webp` (~20 m) | SCI en 11 niveles |
| HLSS30 | `layers/hls/CCC_AAAA-MM.webp` (~55 m) | SCI en 11 niveles |
| SWE | `layers/swe/CCC_AAAA-MM.webp` (100 m) | 64 niveles, escala raíz cuadrada (0–800 mm) |

WebP sin pérdida, enmascarado al polígono de las cuencas y recortado al área de interés. Fuera de las cuencas todo es transparente. Se descartaron los teselados (pirámides XYZ) y los COG leídos desde el navegador porque exigen un servidor con rangos HTTP o miles de archivos. Con esta forma el sitio funciona en cualquier carpeta o hosting estático y el navegador baja solo la imagen del mes visible (el mes siguiente se precarga).

## Actualizar
`actualizar_datos.bat` (o `python pipeline/actualizar.py`) descubre lo disponible y procesa **solo lo nuevo o modificado**:

- **VIIRS / MODIS:** mosaicos `IT_VIIRS/data/{viirs,modis}/02_all_steps/AAAA/TAC_*.mosaic.tif` (un mes se publica con ≥ 10 días; se reprocesa si cambia el número de días).
- **SWE:** `IT_SWE/results/products/monthly_sd/CCC/CCC_AAAA-MM_swe_mm_pbs_s1.tif` (+ su versión 500 m). Se ignoran archivos modificados en los últimos 3 minutos.
- **HLSS30:** `LIS_STAC/HLSS30/CCC/HLSS30_CCC_AAAA_MM.tif` en `C:\Users\Javier\lis_work` y en `IT_HLSS30/LIS_STAC` (gana el más reciente); respaldo: Aconcagua 2025 desde la serie diaria con control de calidad.
- **Sentinel-2:** `LIS_STAC/S2/CCC/S2_CCC_AAAA_MM.tif` en los mismos dos lugares (gana el más reciente).

Pasos sueltos: `python pipeline/actualizar.py sensores|capas|ensamblar [--workers N]`. Para cambiar las cuencas basta editar `cuencas_nivales_46.csv` (columna `alta_resolucion_10m` = `si` para las 6); la huella de la lista fuerza el reproceso de las capas.

Nota técnica: en `reproject` no se debe usar `dst_nodata=0` con contadores enteros; GDAL reemplaza los ceros válidos por 1.
