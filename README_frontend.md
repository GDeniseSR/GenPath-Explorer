GENPATH EXPLORER - COMO ABRIR LA APP
====================================

La carpeta "frontend" ya contiene la app React compilada, asi que para usarla
solo hace falta arrancar el backend como siempre:

  1. Instalar dependencias (una vez):   uv sync
     (o, sin uv:  pip install -r requirements.txt  con las de pyproject.toml)
  2. Arrancar:                           uv run main.py
     Se abre la ventana de GenPath Explorer.
  3. Tambien se puede abrir en el navegador:  http://127.0.0.1:28473
     Documentacion de la API:                 http://127.0.0.1:28473/docs

MODIFICAR EL FRONTEND (carpeta "web")
-------------------------------------
Hace falta Node 18 o superior.

  cd web
  npm install          (una vez)
  npm run dev          abre http://localhost:5173 con recarga en vivo
                       (las llamadas a /api van al backend, que debe estar
                       arrancado en el puerto 28473)
  npm run build        compila y deja el resultado en ../frontend, que es
                       lo que sirve FastAPI. Hay que hacerlo antes de empaquetar.

ESTRUCTURA DE web/src
---------------------
  api/client.js          todas las llamadas al backend (un solo sitio)
  hooks/useQuery.js      peticiones con cancelacion, cache y retraso (debounce)
  hooks/useData.js       datasets y archivos del dataset activo
  hooks/usePreferences.js        tema, favoritos, columnas de la tabla, ultimo dataset
  hooks/useExplanation.js        generar / cancelar la interpretacion
  hooks/useExplanationSettings.js  modelos de la interpretacion
  lib/filters.js         filtros de la interfaz <-> nombres del backend
  lib/shape.js           adapta las respuestas para las vistas (no calcula)
  lib/messages.js        traduce avisos y errores del backend a castellano
  views/                 una pestana por archivo
  components/            cabecera, filtros, graficos, ficha de gen, buscador, ajustes

QUE HACE EL BACKEND Y QUE EL FRONTEND
-------------------------------------
Todo el analisis lo calcula el backend (filas significativas, patrones, similitud,
genes comunes y recurrentes, ficha de gen). El frontend solo pide y dibuja:
  POST /api/dataset/{id}/analysis | /pair | /pathway | /genes | /gene-appearances
  GET  /api/dataset/{id}  (recuentos por archivo con los filtros activos)
Las preferencias (tema, favoritos, columnas) y los filtros guardados viven en el
backend (/api/preferences, /api/filter-presets). La interpretacion usa
/api/explanation (ajustes, claves de API y generacion).
En el navegador solo queda el estado de la interfaz (por ejemplo, si ya se vio la guia).

Para cada tipo celular, la "significacion" es la columna que eligio el backend
(p ajustado, q valor o p valor): los filtros, los asteriscos y el color usan esa.

El prototipo original queda en prototipo/ por si hace falta compararlo.

DISEÑO VISUAL (EDICIÓN EDITORIAL)
---------------------------------
Tipografías: Newsreader (títulos y texto) y Source Sans 3 (tablas y controles).
Se instalan con npm (@fontsource-variable/...) y quedan empaquetadas dentro de
../frontend/assets al hacer "npm run build", así que la app funciona sin internet.
Los colores y la tipografía están como variables CSS al principio de web/src/styles.css
(modo claro en :root, modo oscuro en [data-theme="dark"]).

INTERPRETACION (flujo por eventos)
----------------------------------
POST /api/explanation/{id} no devuelve un JSON: responde con eventos (SSE).
  progress   un paso empieza (generating | judging | correcting, con section y correction)
  fallback   un modelo fallo y se pasa al siguiente (se muestra al momento)
  result     hay una interpretacion (ExplanationResponse); si viene de la cache trae cached_at
  failure    fallo de modelo sin respaldo: error, errors y partial
  cancelled  cancelada
Cada ejecucion acaba con exactamente uno de result, failure o cancelled.
POST /api/explanation/{id}/cached devuelve la guardada sin llamar a ningun modelo (se usa al abrir la pestana).
?refresh=true escribe una nueva ("Generar de nuevo").
La lectura del stream esta en api/client.js (streamExplanation) y el estado en hooks/useExplanation.js.
Los ajustes incluyen use_fallback y max_corrections; cambiarlos, o cambiar modelos o filtros, da otra entrada de cache.
