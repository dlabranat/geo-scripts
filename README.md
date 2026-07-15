# 🌍 geo-scripts — Automatización SIG, Fotogrametría y Geomática

Colección curada de scripts y herramientas que he desarrollado para flujos de trabajo de **SIG, fotogrametría y geomática**: automatización de cartografía, procesamiento de nubes de puntos LiDAR, generación y reproyección de modelos digitales de elevación, y extracción de datos geoespaciales. Están organizados por software y lenguaje.

![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)
![GDAL](https://img.shields.io/badge/GDAL%2FPROJ-5CAE58?logo=osgeo&logoColor=white)
![ArcGIS](https://img.shields.io/badge/ArcGIS-ArcPy-2C7AC3?logo=arcgis&logoColor=white)
![QGIS](https://img.shields.io/badge/QGIS-PyQGIS-589632?logo=qgis&logoColor=white)
![Metashape](https://img.shields.io/badge/Agisoft-Metashape-orange)
![AutoCAD](https://img.shields.io/badge/AutoCAD-LISP-E51050?logo=autodesk&logoColor=white)
![JavaScript](https://img.shields.io/badge/JavaScript-F7DF1E?logo=javascript&logoColor=black)
![License](https://img.shields.io/badge/License-MIT-yellow.svg)

---

## 👤 Sobre mí

Soy **Daniel Labraña Trujillo**, especialista en SIG, teledetección y fotogrametría. Trabajo con datos satelitales y de dron, procesamiento LiDAR, geodesia aplicada y automatización de procesos cartográficos. Este repositorio reúne herramientas genéricas y reutilizables extraídas de mi trabajo — sin datos ni información propietaria de clientes.

---

## 📁 Estructura del repositorio

| Carpeta | Software / Lenguaje | Contenido |
|---|---|---|
| **`GDAL-PROJ/`** | Python · GDAL · PROJ | Reproyección auditable de DEM entre sistemas de referencia, con aplicación de geoide (elipsoidal → ortométrica) y verificaciones automáticas de calidad. |
| **`ArcGIS (ArcPy)/`** | ArcGIS Pro · ArcPy | Toolboxes `.pyt`/`.atbx` y scripts: contador de entidades, tiling de cartografía, corte de ráster por campo, herramientas de edificaciones, coordenadas extremas y conversión de herramientas QGIS↔ArcPy. |
| **`QGIS/`** | QGIS · PyQGIS · GDAL | Cálculo de densidad de nubes de puntos LAS/LAZ y verificación de sistemas de referencia (CRS SIRGAS). |
| **`Metashape/`** | Agisoft Metashape | Exportación de DEM, ortomosaicos, nubes de puntos y referencias; selección y limpieza de cámaras. |
| **`Global Mapper/`** | Global Mapper | Scripts `.gms` y Python: generación de DHM, carga múltiple de TIF, tiling y exportación de basemaps. |
| **`AutoCAD (LISP)/`** | AutoCAD · AutoLISP/VLX | Rutinas: aplanar cotas a 0, importar shapefiles e imágenes satelitales, JOIN, reticulado y exportación de tablas. |
| **`JavaScript/`** | JavaScript (navegador) | Extracción de datos geográficos desde la web interceptando peticiones de red. |
| **`Python/`** | Python | Utilidades: cálculo de tiempo de vuelo, conteo de imágenes de campañas de dron y otras. |

---

## ⭐ Destacado: reproyección de DEM con geoide (`GDAL-PROJ/`)

`reproyectar_dem_faja2.py` convierte un DEM en **UTM 19S / alturas elipsoidales WGS84** al 