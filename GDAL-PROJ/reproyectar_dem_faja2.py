#!/usr/bin/env python3
"""
Reproyección de DEM ALOS PALSAR RTC (ASF Vertex)
    ORIGEN : EPSG:32719  (WGS 84 / UTM 19S) + alturas ELIPSOIDALES WGS84
    DESTINO: EPSG:5344   (POSGAR 2007 / Argentina 2 - Gauss-Kruger Faja 2)
             + EPSG:9255 (SRVN16 height - alturas ORTOMETRICAS)
    GEOIDE : GEOIDE-Ar 16  (grilla PROJ: ar_ign_GEOIDE-Ar16.tif)

Metodo en 2 pasos (auditable):
    1. Se muestrea la ondulacion geoidal N sobre la malla exacta del DEM.
    2. H = h - N   (elipsoidal -> ortometrica)
    3. Reproyeccion horizontal UTM 19S -> Gauss-Kruger Faja 2
    4. Etiquetado del CRS compuesto EPSG:5344+9255

Deja como subproducto N_ar16.tif (la grilla de ondulacion aplicada), que
sirve de respaldo tecnico ante cualquier revision del cliente o revisor tecnico.

Uso:
    python reproyectar_dem_faja2.py entrada.tif [-o salida.tif] [--res 12.5]
    python reproyectar_dem_faja2.py entrada.tif --pipeline   # metodo 1 paso

Requiere: GDAL >= 3.4 (CLI en el PATH) y conexion a cdn.proj.org la 1a vez.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# ---------------------------------------------------------------------------
# Parametros fijos de la Faja 2 (POSGAR 2007 / Argentina 2)
# ---------------------------------------------------------------------------
EPSG_ORIGEN = "EPSG:32719"
EPSG_HORIZ = "EPSG:5344"          # GK Faja 2, CM -69, x_0 = 2.500.000, y_0 = 0
EPSG_VERT = "EPSG:9255"           # SRVN16 height
EPSG_COMPUESTO = "EPSG:5344+9255"
GRILLA_GEOIDE = "ar_ign_GEOIDE-Ar16.tif"

PROJ_FAJA2 = (
    "+proj=tmerc +lat_0=-90 +lon_0=-69 +k=1 "
    "+x_0=2500000 +y_0=0 +ellps=WGS84 +units=m +no_defs"
)

# Rango plausible de ondulacion geoidal en Argentina (m). Fuera de esto,
# algo esta mal (grilla equivocada, signo invertido, AOI fuera del pais).
N_MIN_ESPERADO = 0.0
N_MAX_ESPERADO = 50.0

NODATA = -32768.0

CREATE_OPTS = [
    "-co", "COMPRESS=DEFLATE",
    "-co", "PREDICTOR=3",
    "-co", "TILED=YES",
    "-co", "BIGTIFF=IF_SAFER",
    "-co", "NUM_THREADS=ALL_CPUS",
]


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------
def log(msg, nivel="INFO"):
    print(f"[{nivel:^5}] {msg}", flush=True)


def correr(cmd, descripcion):
    log(descripcion)
    log("  $ " + " ".join(str(c) for c in cmd), "cmd")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        log(r.stdout, "out")
        log(r.stderr, "err")
        sys.exit(f"FALLO: {descripcion}")
    return r.stdout


def verificar_gdal():
    for exe in ("gdalinfo", "gdalwarp", "gdal_calc.py", "gdal_edit.py", "projinfo"):
        if shutil.which(exe) is None and shutil.which(exe.replace(".py", "")) is None:
            sys.exit(
                f"No se encuentra '{exe}' en el PATH.\n"
                "En Windows abri el 'OSGeo4W Shell'; en conda: conda activate gdal"
            )
    v = subprocess.run(["gdalinfo", "--version"], capture_output=True, text=True).stdout
    log(f"GDAL detectado: {v.strip()}")


def ruta_grilla_geoide():
    """Localiza ar_ign_GEOIDE-Ar16.tif; si no esta, intenta descargarla."""
    dirs = subprocess.run(
        ["projinfo", "--searchpaths"], capture_output=True, text=True
    ).stdout.splitlines()

    for d in dirs:
        p = Path(d.strip()) / GRILLA_GEOIDE
        if p.exists():
            log(f"Grilla de geoide encontrada: {p}")
            return str(p)

    log("Grilla no encontrada localmente. Intentando projsync...", "WARN")
    r = subprocess.run(
        ["projsync", "--file", GRILLA_GEOIDE], capture_output=True, text=True
    )
    if r.returncode == 0:
        for d in dirs:
            p = Path(d.strip()) / GRILLA_GEOIDE
            if p.exists():
                log(f"Grilla descargada: {p}")
                return str(p)

    sys.exit(
        f"\nNo se pudo obtener '{GRILLA_GEOIDE}'.\n"
        "Opciones:\n"
        "  1) export PROJ_NETWORK=ON   (Windows: set PROJ_NETWORK=ON)\n"
        "  2) projsync --file ar_ign_GEOIDE-Ar16.tif\n"
        "  3) Descargarla a mano desde https://cdn.proj.org/ y copiarla\n"
        f"     a alguno de estos directorios: {dirs}\n"
        "SIN ESTA GRILLA NO SE PUEDE PASAR A SRVN16. No sigas sin ella."
    )


def info(tif):
    return json.loads(
        subprocess.run(
            ["gdalinfo", "-json", "-stats", tif], capture_output=True, text=True
        ).stdout
    )


def stats(tif):
    b = info(tif)["bands"][0]
    m = b.get("metadata", {}).get("", {})
    return {
        "min": float(m.get("STATISTICS_MINIMUM", "nan")),
        "max": float(m.get("STATISTICS_MAXIMUM", "nan")),
        "mean": float(m.get("STATISTICS_MEAN", "nan")),
    }


def chequear_faja(tif):
    """Confirma que el AOI realmente cae en Faja 2 (70°30'W - 67°30'W)."""
    d = info(tif)
    ext = d.get("wgs84Extent", {}).get("coordinates", [[]])[0]
    if not ext:
        log("No se pudo leer wgs84Extent; salteo el chequeo de faja.", "WARN")
        return
    lons = [c[0] for c in ext]
    lo, hi = min(lons), max(lons)
    log(f"Extension longitudinal del DEM: {lo:.4f}° a {hi:.4f}°")
    if not (-70.5 <= lo and hi <= -67.5):
        log(
            f"El AOI NO queda contenido en Faja 2 (-70.5° a -67.5°). "
            f"Parte del raster caera lejos del meridiano central y la "
            f"deformacion de escala crecera. Revisa si corresponde recortar "
            f"o usar otra faja.",
            "WARN",
        )
    else:
        log("AOI contenido en Faja 2. OK.")


# ---------------------------------------------------------------------------
# Metodo 2 pasos (recomendado, auditable)
# ---------------------------------------------------------------------------
def metodo_dos_pasos(entrada, salida, res, grilla, tmp):
    d = info(entrada)
    cc = d["cornerCoordinates"]
    xmin, ymin = cc["lowerLeft"]
    xmax, ymax = cc["upperRight"]

    n_tif = tmp / "N_ar16.tif"
    dem_ortho = tmp / "dem_ortometrico_utm19s.tif"

    # --- Paso 1: ondulacion geoidal N sobre la malla exacta del DEM ---------
    correr(
        [
            "gdalwarp", "-overwrite",
            "-t_srs", EPSG_ORIGEN,
            "-te", str(xmin), str(ymin), str(xmax), str(ymax),
            "-tr", str(res), str(res),
            "-r", "bilinear",
            "-ot", "Float32",
            *CREATE_OPTS,
            grilla, str(n_tif),
        ],
        "Paso 1/4: muestreando ondulacion geoidal GEOIDE-Ar16 (N) sobre la malla del DEM",
    )

    sn = stats(str(n_tif))
    log(f"  N: min={sn['min']:.3f} m  max={sn['max']:.3f} m  media={sn['mean']:.3f} m")
    if not (N_MIN_ESPERADO <= sn["mean"] <= N_MAX_ESPERADO):
        sys.exit(
            f"ABORTADO: la ondulacion media ({sn['mean']:.2f} m) esta fuera del rango "
            f"plausible para Argentina ({N_MIN_ESPERADO}-{N_MAX_ESPERADO} m).\n"
            "Probablemente el AOI cae fuera de la cobertura de la grilla, o la "
            "grilla es la equivocada."
        )

    # --- Paso 2: H = h - N --------------------------------------------------
    calc = shutil.which("gdal_calc.py") or shutil.which("gdal_calc")
    correr(
        [
            sys.executable if calc.endswith(".py") else calc,
            *([calc] if calc.endswith(".py") else []),
            "-A", entrada, "-B", str(n_tif),
            "--outfile", str(dem_ortho),
            "--calc", "A-B",
            "--NoDataValue", str(NODATA),
            "--type", "Float32",
            "--co", "COMPRESS=DEFLATE", "--co", "TILED=YES",
            "--overwrite",
        ],
        "Paso 2/4: aplicando H = h - N (elipsoidal -> ortometrica SRVN16)",
    )

    # --- Paso 3: reproyeccion horizontal a GK Faja 2 ------------------------
    correr(
        [
            "gdalwarp", "-overwrite",
            "-s_srs", EPSG_ORIGEN,
            "-t_srs", EPSG_HORIZ,
            "-r", "cubic",
            "-tr", str(res), str(res),
            "-tap",
            "-dstnodata", str(NODATA),
            "-ot", "Float32",
            "-multi", "-wo", "NUM_THREADS=ALL_CPUS",
            *CREATE_OPTS,
            str(dem_ortho), salida,
        ],
        "Paso 3/4: reproyeccion horizontal UTM 19S -> POSGAR 2007 / GK Faja 2",
    )

    # --- Paso 4: etiquetar CRS compuesto ------------------------------------
    edit = shutil.which("gdal_edit.py") or shutil.which("gdal_edit")
    correr(
        [
            sys.executable if edit.endswith(".py") else edit,
            *([edit] if edit.endswith(".py") else []),
            "-a_srs", EPSG_COMPUESTO,
            salida,
        ],
        "Paso 4/4: etiquetando CRS compuesto EPSG:5344+9255",
    )

    # Conservar la grilla de ondulacion como respaldo tecnico
    destino_n = Path(salida).with_name("N_ar16_aplicado.tif")
    shutil.copy(str(n_tif), destino_n)
    log(f"Grilla de ondulacion conservada en: {destino_n}")
    return destino_n


# ---------------------------------------------------------------------------
# Metodo 1 paso (pipeline PROJ explicito)
# ---------------------------------------------------------------------------
def metodo_pipeline(entrada, salida, res, grilla):
    pipeline = (
        "+proj=pipeline "
        "+step +inv +proj=utm +zone=19 +south +ellps=WGS84 "
        f"+step +proj=vgridshift +grids={GRILLA_GEOIDE} +multiplier=1 "
        "+step +proj=tmerc +lat_0=-90 +lon_0=-69 +k=1 "
        "+x_0=2500000 +y_0=0 +ellps=WGS84"
    )
    correr(
        [
            "gdalwarp", "-overwrite",
            "-s_srs", EPSG_ORIGEN,
            "-t_srs", EPSG_COMPUESTO,
            "-ct", pipeline,
            "-r", "cubic",
            "-tr", str(res), str(res),
            "-tap",
            "-dstnodata", str(NODATA),
            "-ot", "Float32",
            "-multi", "-wo", "NUM_THREADS=ALL_CPUS",
            *CREATE_OPTS,
            entrada, salida,
        ],
        "Pipeline PROJ: UTM19S(h) -> vgridshift(Ar16) -> GK Faja 2 (H)",
    )
    return None


# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(
        description="DEM ALOS PALSAR (UTM19S/WGS84 elipsoidal) -> POSGAR 2007 GK Faja 2 + SRVN16"
    )
    ap.add_argument("entrada", help="GeoTIFF de entrada (EPSG:32719)")
    ap.add_argument("-o", "--salida", default=None, help="GeoTIFF de salida")
    ap.add_argument("--res", type=float, default=12.5, help="Resolucion de salida en m (default 12.5)")
    ap.add_argument("--pipeline", action="store_true",
                    help="Usar pipeline PROJ de 1 paso en vez del metodo de 2 pasos")
    args = ap.parse_args()

    entrada = str(Path(args.entrada).resolve())
    if not Path(entrada).exists():
        sys.exit(f"No existe: {entrada}")

    salida = args.salida or str(
        Path(entrada).with_name(Path(entrada).stem + "_POSGAR07_F2_SRVN16.tif")
    )

    print("=" * 78)
    log("REPROYECCION DEM -> POSGAR 2007 / Argentina 2 + SRVN16 (GEOIDE-Ar16)")
    print("=" * 78)

    verificar_gdal()

    # Confirmar CRS de entrada
    crs_in = info(entrada).get("coordinateSystem", {}).get("wkt", "")
    if "32719" not in crs_in and "UTM zone 19S" not in crs_in:
        log("El CRS de entrada no parece ser EPSG:32719. Verifica antes de seguir.", "WARN")

    chequear_faja(entrada)
    grilla = ruta_grilla_geoide()

    s_ini = stats(entrada)
    log(f"DEM entrada  (h elipsoidal): media = {s_ini['mean']:.2f} m")

    os.environ.setdefault("PROJ_NETWORK", "ON")

    if args.pipeline:
        metodo_pipeline(entrada, salida, args.res, grilla)
    else:
        with tempfile.TemporaryDirectory() as td:
            metodo_dos_pasos(entrada, salida, args.res, grilla, Path(td))

    # ------------------------------------------------------------------------
    # VERIFICACION FINAL
    # -----------------------------------------------------------------------
    print("=" * 78)
    s_fin = stats(salida)
    delta = s_ini["mean"] - s_fin["mean"]
    log(f"DEM salida   (H ortometrica): media = {s_fin['mean']:.2f} m")
    log(f"Descenso medio aplicado (N)  : {delta:.2f} m")

    if delta < 1.0:
        log("NO SE APLICO EL GEOIDE. El descenso es ~0 m. Revisa la grilla.", "ERROR")
    elif 10.0 <= delta <= 20.0:
        log(
            "El descenso (~15 m) es tipico de EGM96, no de GEOIDE-Ar16. "
            "Puede que se haya aplicado el geoide equivocado. VERIFICA.",
            "WARN",
        )
    elif 20.0 <= delta <= 45.0:
        log("Descenso coherente con GEOIDE-Ar16 en la zona andina. OK.")
    else:
        log(f"Descenso de {delta:.1f} m fuera de lo esperado. Revisa manualmente.", "WARN")

    cc = info(salida)["cornerCoordinates"]
    log(f"Esquina inf-izq (GK F2): E={cc['lowerLeft'][0]:.1f}  N={cc['lowerLeft'][1]:.1f}")
    log("  (E debe rondar 2.500.000 +/- 150.000 ; N entre 4.000.000 y 7.700.000)")
    log(f"\nSALIDA: {salida}")
    print("=" * 78)


if __name__ == "__main__":
    main()
