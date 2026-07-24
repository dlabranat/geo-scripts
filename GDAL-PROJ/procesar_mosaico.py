#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
procesar_mosaico.py
-------------------
Mosaicado de ortofotos (VRT -> BigTIFF/COG comprimido + pirámides).

Correcciones respecto a la versión anterior:
  1. Detecta automáticamente el número de bandas y su ColorInterp.
     - RGB + Alpha  -> exporta 3 bandas y convierte el alpha en máscara interna
                       de 1 bit (compatible con JPEG/YCbCr).
     - RGB          -> JPEG + YCbCr directo.
     - 4 bandas sin alpha (p.ej. RGBN) -> DEFLATE o WEBP, sin YCbCr.
  2. Fija PROJ_LIB / PROJ_DATA para evitar el conflicto entre instalaciones
     de PROJ (warning DATABASE.LAYOUT.VERSION.MINOR).
  3. Fija GTIFF_SRS_SOURCE=EPSG para usar los parámetros oficiales del CRS.
  4. Pasa la lista de entrada por archivo (-input_file_list) para no exceder
     el límite de ~8191 caracteres de la línea de comandos de Windows.
  5. Genera pirámides (overviews) comprimidas en el mismo archivo.
  6. Verifica la existencia de cada raster antes de empezar.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

# =============================================================================
# CONFIGURACIÓN
# =============================================================================

BASE_DIR = Path(
    r"ruta1\ruta1.1"
    r"\ORTOFOTOMOSAICO\TIFF"
    r"\TESELAS\"
)

# Teselas a mosaicar (solo el sufijo de la grilla). El orden importa: en un
# solape, la ÚLTIMA de la lista queda encima.
TESELAS = [
    "01", "02", "03", "04", "05", "06",
]

PREFIJO = "NOMBRE_DEL_ARCHIVO"

LISTA_RASTERS = [BASE_DIR / f"{PREFIJO}_{t}.tif" for t in TESELAS]

VRT_OUTPUT       = BASE_DIR / f"{PREFIJO}.vrt"
TIF_OUTPUT       = BASE_DIR / f"{PREFIJO}.tif"
FILE_LIST_OUTPUT = BASE_DIR / f"{PREFIJO}_input_list.txt"

# Directorio de datos de PROJ.
#
# Dejar en None si se ejecuta desde la OSGeo4W Shell: el entorno ya viene
# configurado y sobrescribirlo no resuelve nada.
#
# Solo poner una ruta aquí si el diagnóstico muestra un desajuste entre la
# librería PROJ cargada y el proj.db que encuentra (warning
# "DATABASE.LAYOUT.VERSION.MINOR"), y se conoce el share/proj que SÍ
# corresponde a esa librería. Ese warning indica un proj.db obsoleto respecto
# a la DLL en uso: la solución de fondo es actualizar los paquetes proj /
# proj-data / gdal en OSGeo4W, o alinear el PATH.
PROJ_DIR = None

JPEG_QUALITY  = "75"    # 60 es agresivo para un entregable; 75-85 es lo habitual
GDAL_CACHE_MB = "4096"  # subir si la máquina tiene RAM de sobra
NIVELES_OVERVIEW = ["2", "4", "8", "16", "32", "64", "128", "256"]

# True  -> genera un Cloud Optimized GeoTIFF (recomendado para 63 Gpx)
# False -> BigTIFF clásico + gdaladdo
USAR_COG = True


# =============================================================================
# UTILIDADES
# =============================================================================

def diagnosticar_proj(env):
    """
    Informa qué instalación de PROJ/GDAL se está usando realmente.
    Útil cuando aparece el warning DATABASE.LAYOUT.VERSION.MINOR: significa
    que el proj.db encontrado es más antiguo que la librería PROJ cargada.
    """
    print("\n--- Diagnóstico de entorno ---")
    print(f"  Python           : {sys.executable}")
    for var in ("PROJ_DATA", "PROJ_LIB", "GDAL_DATA"):
        print(f"  {var:<17}: {env.get(var, '(no definida)')}")
    for cmd in (["gdalinfo", "--version"], ["projinfo", "--version"]):
        try:
            out = subprocess.run(cmd, check=True, capture_output=True,
                                 text=True, env=env).stdout.strip()
            print(f"  {cmd[0]:<17}: {out.splitlines()[0]}")
        except Exception:
            print(f"  {cmd[0]:<17}: no disponible")
    print("--- fin diagnóstico ---")


def verificar_proj_db(env):
    """
    Aborta si PROJ no encuentra su base de datos. Sin proj.db, GDAL no puede
    resolver códigos EPSG y el archivo de salida puede quedar sin un CRS
    válido: es preferible fallar en 2 segundos que a las 3 horas.
    """
    try:
        r = subprocess.run(["gdalsrsinfo", "-o", "proj4", "EPSG:4326"],
                           capture_output=True, text=True, env=env)
        salida = (r.stdout + r.stderr).lower()
    except FileNotFoundError:
        print("[AVISO] gdalsrsinfo no disponible; no se pudo verificar proj.db.")
        return

    if "cannot find proj.db" in salida or "no database context" in salida:
        sys.exit(
            "[ERROR] PROJ no encuentra proj.db. GDAL no podrá resolver el CRS "
            "y la salida quedaría sin proyección válida.\n"
            "        Restaura o reinstala share/proj (paquetes proj y "
            "proj-data de OSGeo4W) antes de continuar."
        )
    if "database.layout.version" in salida:
        sys.exit(
            "[ERROR] El proj.db encontrado es incompatible con la librería PROJ "
            "en uso (layout desactualizado).\n"
            "        GDAL no puede resolver códigos EPSG en este estado. "
            "Reemplaza proj.db por uno compatible antes de continuar."
        )
    if "+proj=longlat" not in salida:
        sys.exit(
            "[ERROR] gdalsrsinfo no devolvió la definición esperada para "
            "EPSG:4326; la instalación de PROJ no está operativa.\n"
            f"        Salida recibida: {salida.strip()[:300]}"
        )
    print("[OK] proj.db accesible (EPSG:4326 resuelto correctamente).")


def preparar_entorno() -> dict:
    """Devuelve un entorno con GDAL configurado para este trabajo."""
    env = os.environ.copy()

    # Solo se toca PROJ si hay un override explícito y válido. Si el script
    # corre en la OSGeo4W Shell, el entorno heredado ya es el correcto.
    if PROJ_DIR:
        if Path(PROJ_DIR).is_dir():
            env["PROJ_LIB"] = PROJ_DIR   # PROJ < 3.5
            env["PROJ_DATA"] = PROJ_DIR  # PROJ >= 3.5
            print(f"[INFO] PROJ_DATA forzado a: {PROJ_DIR}")
        else:
            print(f"[AVISO] PROJ_DIR no existe ({PROJ_DIR}); se ignora y se "
                  "usa el entorno heredado.")

    env["GDAL_CACHEMAX"] = GDAL_CACHE_MB
    env["GTIFF_SRS_SOURCE"] = "EPSG"
    env["GDAL_TIFF_INTERNAL_MASK"] = "YES"
    env["GDAL_NUM_THREADS"] = "ALL_CPUS"
    return env


def ejecutar(cmd, env, etiqueta):
    """Ejecuta un comando y aborta con mensaje claro si falla."""
    print(f"\n--- {etiqueta} ---")
    print(" ".join(f'"{c}"' if " " in str(c) else str(c) for c in cmd))
    try:
        subprocess.run([str(c) for c in cmd], check=True, env=env)
    except FileNotFoundError:
        sys.exit(f"[ERROR] No se encontró el ejecutable '{cmd[0]}'. "
                 "Ejecuta el script desde la OSGeo4W Shell.")
    except subprocess.CalledProcessError as e:
        sys.exit(f"[ERROR] {etiqueta} falló con código {e.returncode}.")
    print(f"--- {etiqueta}: OK ---")


def validar_entradas(rasters):
    """Comprueba que todas las teselas existan antes de procesar."""
    faltantes = [r for r in rasters if not r.is_file()]
    if faltantes:
        print("[ERROR] No se encontraron estas teselas:")
        for f in faltantes:
            print("   ", f)
        sys.exit(1)
    print(f"[OK] {len(rasters)} teselas verificadas en disco.")


def inspeccionar_raster(ruta, env):
    """Devuelve (n_bandas, lista_de_colorinterp) del raster indicado."""
    try:
        salida = subprocess.run(
            ["gdalinfo", "-json", str(ruta)],
            check=True, capture_output=True, text=True, env=env,
        ).stdout
        info = json.loads(salida)
        bandas = info.get("bands", [])
        interps = [b.get("colorInterpretation", "Undefined") for b in bandas]
        return len(bandas), interps
    except Exception as e:
        print(f"[AVISO] No se pudo inspeccionar {ruta.name} ({e}). "
              "Se asumirá RGB de 3 bandas.")
        return 3, ["Red", "Green", "Blue"]


def decidir_estrategia(n_bandas, interps):
    """
    Decide banda-selección y perfil de compresión según la estructura del raster.
    Devuelve (args_bandas, perfil, descripcion), donde 'perfil' es un dict
    independiente del driver; las opciones concretas las emiten
    opciones_gtiff() / opciones_cog().
    """
    tiene_alpha = any(i.lower() == "alpha" for i in interps)

    if n_bandas == 3:
        desc = "RGB de 3 bandas -> JPEG + YCbCr"
        bandas = []
        perfil = {"compress": "JPEG", "quality": JPEG_QUALITY}

    elif n_bandas == 4 and tiene_alpha:
        idx_alpha = next(i + 1 for i, v in enumerate(interps)
                         if v.lower() == "alpha")
        rgb = [i + 1 for i, v in enumerate(interps) if v.lower() != "alpha"]
        desc = (f"RGB + Alpha (banda {idx_alpha}) -> 3 bandas + máscara interna "
                "de 1 bit, JPEG + YCbCr")
        bandas = []
        for b in rgb:
            bandas += ["-b", str(b)]
        bandas += ["-mask", str(idx_alpha)]
        perfil = {"compress": "JPEG", "quality": JPEG_QUALITY}

    elif n_bandas == 4:
        desc = ("4 bandas SIN alpha (posible RGBN): se conservan las 4 bandas "
                "-> DEFLATE (JPEG/YCbCr no es aplicable)")
        bandas = []
        perfil = {"compress": "DEFLATE", "predictor": "2", "level": "9"}

    elif n_bandas == 1:
        desc = "1 banda -> DEFLATE"
        bandas = []
        perfil = {"compress": "DEFLATE", "predictor": "2", "level": "9"}

    else:
        desc = f"{n_bandas} bandas -> DEFLATE (caso genérico)"
        bandas = []
        perfil = {"compress": "DEFLATE", "predictor": "2", "level": "9"}

    return bandas, perfil, desc


def opciones_gtiff(perfil):
    """Opciones de creación válidas para el driver GTiff."""
    opts = ["-co", f"COMPRESS={perfil['compress']}"]
    if perfil["compress"] == "JPEG":
        opts += ["-co", f"JPEG_QUALITY={perfil['quality']}",
                 "-co", "PHOTOMETRIC=YCBCR",
                 "-co", "INTERLEAVE=PIXEL"]
    else:
        if "predictor" in perfil:
            opts += ["-co", f"PREDICTOR={perfil['predictor']}"]
        if "level" in perfil:
            opts += ["-co", f"ZLEVEL={perfil['level']}"]
    opts += ["-co", "BIGTIFF=YES",
             "-co", "TILED=YES",
             "-co", "BLOCKXSIZE=512",
             "-co", "BLOCKYSIZE=512",
             "-co", "NUM_THREADS=ALL_CPUS"]
    return opts


def opciones_cog(perfil):
    """
    Opciones de creación válidas para el driver COG.
    Ojo: COG usa QUALITY (no JPEG_QUALITY) y aplica YCbCr automáticamente
    con COMPRESS=JPEG sobre 3 bandas; PHOTOMETRIC no es una opción del driver.
    """
    opts = ["-co", f"COMPRESS={perfil['compress']}"]
    if perfil["compress"] == "JPEG":
        opts += ["-co", f"QUALITY={perfil['quality']}"]
    else:
        if "level" in perfil:
            opts += ["-co", f"LEVEL={perfil['level']}"]
        if "predictor" in perfil:
            opts += ["-co", "PREDICTOR=YES"]
    opts += ["-co", "BIGTIFF=YES",
             "-co", "BLOCKSIZE=512",
             "-co", "OVERVIEWS=IGNORE_EXISTING",
             "-co", "OVERVIEW_RESAMPLING=AVERAGE",
             "-co", "NUM_THREADS=ALL_CPUS"]
    return opts


# =============================================================================
# PROCESO PRINCIPAL
# =============================================================================

def main():
    env = preparar_entorno()
    diagnosticar_proj(env)
    verificar_proj_db(env)

    validar_entradas(LISTA_RASTERS)

    # ---- Inspección: define compresión y manejo del alpha -------------------
    n_bandas, interps = inspeccionar_raster(LISTA_RASTERS[0], env)
    print(f"[INFO] Estructura detectada: {n_bandas} bandas -> {interps}")

    args_bandas, perfil, desc = decidir_estrategia(n_bandas, interps)
    print(f"[INFO] Estrategia: {desc}")

    usa_jpeg = perfil["compress"] == "JPEG"
    usa_mask = "-mask" in args_bandas

    # ---- PASO 1: VRT --------------------------------------------------------
    # La lista va en archivo: 43 rutas largas superan el límite de longitud
    # de la línea de comandos de Windows (~8191 caracteres).
    FILE_LIST_OUTPUT.write_text(
        "\n".join(str(r) for r in LISTA_RASTERS), encoding="utf-8"
    )

    cmd_vrt = [
        "gdalbuildvrt",
        "-resolution", "highest",
        "-input_file_list", FILE_LIST_OUTPUT,
        VRT_OUTPUT,
    ]
    ejecutar(cmd_vrt, env, "PASO 1/3: Mosaico virtual (VRT)")

    # ---- PASO 2: Traducción a BigTIFF / COG ---------------------------------
    cmd_translate = ["gdal_translate", VRT_OUTPUT, TIF_OUTPUT]
    cmd_translate += args_bandas

    if USAR_COG:
        # El driver COG crea las pirámides y la estructura optimizada de una vez.
        cmd_translate += ["-of", "COG"] + opciones_cog(perfil)
    else:
        cmd_translate += ["-of", "GTiff"] + opciones_gtiff(perfil)

    ejecutar(cmd_translate, env,
             "PASO 2/3: Ortomosaico final (puede tardar horas)")

    # ---- PASO 3: Pirámides --------------------------------------------------
    if USAR_COG:
        print("\n[INFO] PASO 3/3: pirámides ya incluidas por el driver COG.")
    else:
        cmd_addo = ["gdaladdo", "-r", "average"]
        if usa_jpeg:
            cmd_addo += [
                "--config", "COMPRESS_OVERVIEW", "JPEG",
                "--config", "JPEG_QUALITY_OVERVIEW", JPEG_QUALITY,
                "--config", "PHOTOMETRIC_OVERVIEW", "YCBCR",
                "--config", "INTERLEAVE_OVERVIEW", "PIXEL",
            ]
        else:
            cmd_addo += ["--config", "COMPRESS_OVERVIEW", "DEFLATE"]
        if usa_mask:
            # Necesario para que las máscaras también tengan pirámides.
            cmd_addo += ["--config", "GDAL_TIFF_INTERNAL_MASK", "YES"]
        cmd_addo += [TIF_OUTPUT] + NIVELES_OVERVIEW

        ejecutar(cmd_addo, env, "PASO 3/3: Pirámides (overviews)")

    # ---- Resumen ------------------------------------------------------------
    tam_gb = TIF_OUTPUT.stat().st_size / (1024 ** 3) if TIF_OUTPUT.is_file() else 0
    print("\n" + "=" * 70)
    print("PROCESO COMPLETADO")
    print(f"  Salida : {TIF_OUTPUT}")
    print(f"  Tamaño : {tam_gb:.2f} GB")
    print(f"  Modo   : {'COG' if USAR_COG else 'BigTIFF + gdaladdo'}")
    print(f"  Bandas : {desc}")
    print("=" * 70)
    print("\nVerifica el resultado con:")
    print(f'  gdalinfo -stats "{TIF_OUTPUT}"')
    print("Revisa que el CRS informado sea el correcto para la Región del "
          "Biobío antes de entregar.")


if __name__ == "__main__":
    main()
