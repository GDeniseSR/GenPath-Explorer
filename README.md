# CU-02: Integración de información transcriptómica para extrapolación de tendencias globales en poblaciones celulares

> **Entidad colaboradora:** CIMUS - Centro Singular de Investigación en Medicina Molecular e Enfermidades Crónicas (USC)
>
> **Tutora profesional:** Catarina Allegue Toscano, Miguel Hernández Gamarra
>
> **Asignatura:** Proyecto Integrador de IA II — Grado en Inteligencia Artificial (USC)

## ¿Qué es?

Este proyecto consiste en el desarrollo de una herramienta basada en Inteligencia Artificial diseñada para procesar e interpretar resultados de Gene Set Enrichment Analysis (GSEA), que permiten identificar y comparar el enriquecimiento de rutas biológicas en distintos tipos celulares de tumores de cabeza y cuello frente a controles sanos.

El análisis compara, para cada tipo celular, las células tumorales con las células del mismo tipo presentes en controles sanos, permitiendo identificar cambios asociados al contexto tumoral. La dirección del enriquecimiento (NES), refleja la tendencia de expresión de los genes de cada ruta: un NES positivo indica un enriquecimiento hacia genes con mayor expresión en el tumor, mientras que uno negativo indica un enriquecimiento hacia genes con mayor expresión en los controles sanos.

El proyecto aborda la dificultad que conlleva interpretar los resultados del análisis GSEA debido a su volumen y complejidad. Para facilitar esta tarea, se presentan los resultados mediante representaciones gráficas que permiten visualizar e identificar patrones de forma intuitiva. Además, mediante modelos de lenguaje (LLM), la herramienta transforma estos resultados en explicaciones en lenguaje natural, resumiendo los patrones y tendencias biológicas observados.

## Equipo

### Desarrollo

| Nombre | Rol | Correo de Contacto |
| ----- | ----- | ----- |
| *Carla Piñeiro Santamaría* | Frontend Dev, Integración, Gestión de tareas, Datos y prototipos | <carla.pineiro.santamaria@rai.usc.es> |
| *Gael Denise Soto Rodríguez* | AI Engineer, Backend, Distribución, Datos | <gaeldenise.soto@rai.usc.es> |

### Otros participantes

| Nombre | Rol | Correo de Contacto |
| ----- | ----- | ----- |
| *Clara Álvarez Rodríguez* | Coordinación de reuniones, documentación y test de usuario | <clara.alvarez0@rai.usc.es> |
| *Daniel Souto Pazó* | Documentación y test de usuario | <daniel.souto.pazo@rai.usc.es> |


## Motivación

### ¿Por qué este proyecto?

El análisis de enriquecimiento de rutas biológicas mediante GSEA genera una gran cantidad de información sobre los procesos biológicos asociados a las diferencias de expresión génica entre distintas condiciones experimentales. Aunque estos datos ofrecen un valor científico enorme, su procesamiento e interpretación biológica manual resultan un reto considerable para los investigadores sin el soporte de modelos inteligentes de análisis automatizado.

### Objetivos al finalizar

* Desarrollar un sistema capaz de integrar los datos de enriquecimiento de rutas y extraer tendencias celulares globales.

* Proporcionar una interfaz accesible mediante una interfaz web que permita explorar los análisis y las explicaciones biológicas de forma sencilla e intuitiva.

* Facilitar la labor investigadora del equipo del CIMUS acelerando el flujo de trabajo desde la secuenciación hasta la extracción de conclusiones.

## Cómo funciona

1. **Importación.** El usuario importa los ficheros de resultados de GSEA, uno por tipo celular, en un conjunto de datos. La aplicación incluye conjuntos de ejemplo y anotaciones de genes (HGNC).
2. **Análisis.** La aplicación compara los resultados entre tipos celulares (rutas compartidas, tendencias, genes recurrentes) usando únicamente los valores ya calculados en los ficheros. Nunca recalcula un p-valor, un q-valor ni un NES.
3. **Visualización.** Los resultados se muestran en la interfaz con gráficas y filtros (significación, NES, nombre de ruta).
4. **Explicación.** Un modelo de lenguaje redacta una explicación en lenguaje natural a partir de un conjunto de hechos extraídos por código. El modelo solo puede decir lo que está en esos hechos. La explicación pasa por varias etapas:
   * **Generar:** el modelo escribe la explicación, por secciones o en una sola llamada.
   * **Comprobar:** comprobaciones por código, sin modelo (por ejemplo, que las rutas, genes y tipos celulares citados existan).
   * **Revisar:** opcionalmente, un segundo modelo actúa como juez.
   * **Corregir:** si hay errores críticos o graves, el modelo reescribe la explicación (con un máximo de intentos).
   * **Finalizar:** se dan nombres legibles a las rutas y se guarda el resultado.

Las explicaciones se guardan en una caché por conjunto de datos, y la generación se puede cancelar mientras está en marcha.

## Requisitos

* [uv](https://docs.astral.sh/uv/)
* Python 3.13 (fijado en `.python-version`; `uv` lo instala si falta)
* Una clave de API de un proveedor de LLM (Google Gemini o Groq) para generar explicaciones. Las claves se guardan en el almacén de credenciales del sistema (`keyring`).

## Ejecución en desarrollo

```
uv sync
uv run python main.py
```

El servidor escucha en `127.0.0.1` en un puerto libre que se elige en cada arranque. Solo puede haber una instancia de la aplicación abierta a la vez: si se lanza una segunda, muestra un aviso y se cierra.

Las herramientas de desarrollo (tests, trazas con MLflow) están en el grupo `dev`:

```
uv run pytest
```

## Compilación

### Windows

```powershell
uv run --isolated --locked --no-dev --group build pyinstaller `
  --noconfirm --clean --name GenPathExplorer --windowed `
  --icon "icon.ico" `
  --add-data "frontend:frontend" `
  --add-data "splash:splash" `
  --add-data "data/samples:data/samples" `
  --add-data "data/gene_info_hgnc:data/gene_info_hgnc" `
  main.py
```

El resultado queda en `dist\GenPathExplorer\`. Para crear el instalador, abre `installer.iss` con Inno Setup y compílalo.

Si ejecutas una compilación descargada de internet, desbloquéala antes o la aplicación no arrancará:

```powershell
Get-ChildItem .\GenPathExplorer -Recurse | Unblock-File
```

### macOS

El mismo comando con `--icon "icon.icns"`. El resultado queda en `dist/GenPathExplorer.app`. La aplicación no está firmada: la primera vez, haz clic derecho y elige Abrir.

### Publicación de versiones

Al subir una etiqueta que empiece por `v`, GitHub Actions compila Windows (x64) y macOS (arm64 e Intel) y publica el instalador y los DMG en la sección Releases.

```
git tag v0.1.0
git push origin v0.1.0
```

## Dónde se guardan los datos

Los datos del usuario (base de datos, registros, ajustes) están en la carpeta de datos de aplicación del sistema, por ejemplo `%LOCALAPPDATA%\GenPathExplorer` en Windows. Los registros están en la subcarpeta `logs`.
