// Textos de la ayuda "?" de cada apartado. Formato: clave: [titulo, texto (o lista de parrafos), seccion de la guia]
// La seccion indica a que parte de la pestana Guia lleva el enlace "Ver en la guía completa".
export const HELP = {
  demo: [
    "Así funciona la ayuda",
    "Este es un ejemplo. Junto a casi cada filtro, gráfico, tabla o botón importante hay un símbolo ? igual que este. Al pulsarlo se abre una explicación solo de ese apartado. Se cierra con Esc, con Cerrar o pulsando fuera.",
    "ayuda",
  ],

  // ------------------------------------------------------------ cabecera
  header: [
    "Barra superior",
    [
      "Atrás y Adelante recorren las vistas que has ido abriendo (también Alt + flechas).",
      "Buscar (Ctrl + K) encuentra rutas, genes y tipos celulares. Favoritos lista lo que marcaste con la estrella. Copiar enlace guarda la vista exacta con sus filtros. Imprimir crea un PDF limpio.",
      "Ajustes es para elegir los modelos de la interpretación y guardar las claves de API. Guía abre esta ayuda completa. Ocultar filtros libera espacio y Modo oscuro cambia el tema. Con Ctrl (o Cmd) y + o - se acerca y se aleja la interfaz, y con Ctrl 0 vuelve al 100 %.",
    ],
    "cabecera",
  ],
  tabs: [
    "Pestañas",
    [
      "Cada pestaña es una forma de mirar los mismos datos: Panorama (visión general), Comparar tipos (dos a dos), Ruta (una ruta concreta), Genes (los genes que más se repiten), Tabla (todas las filas), Datos (cargar y gestionar archivos) e Interpretación (texto redactado por un modelo).",
      "Se cambia con el ratón o con las teclas 1 a 7. Los filtros de la izquierda se aplican a todas. La Guía no es una pestaña: se abre con el botón Guía de la barra superior.",
    ],
    "inicio",
  ],
  chips: [
    "Filtros activos",
    "Cada etiqueta es un filtro que has cambiado respecto a los valores por defecto. Pulsa la x de una etiqueta para quitar solo ese filtro, o «Restablecer filtros» para quitarlos todos.",
    "filtros",
  ],

  // ------------------------------------------------------------ barra lateral
  dataset: [
    "Dataset",
    "Un dataset es un conjunto de archivos GSEA que se analizan juntos (por ejemplo, un estudio). Aquí eliges cuál se usa. Se crean y se borran en la pestaña Datos.",
    "datos-tab",
  ],
  coll: [
    "Colección de rutas",
    "Las rutas se agrupan en colecciones (por ejemplo, Hallmark). Solo se analiza una a la vez, porque mezclar colecciones repetiría rutas. La colección sale del nombre del archivo.",
    "filtros",
  ],
  celltypes: [
    "Tipos celulares",
    [
      "Cada tipo celular es un archivo con los resultados de ese tipo. Desmarca los que no quieras incluir; siempre debe quedar al menos uno.",
      "El número entre paréntesis es cuántas rutas significativas tiene ese tipo con los filtros actuales. Varias pestañas necesitan 2 o más tipos marcados.",
    ],
    "filtros",
  ],
  padj: [
    "Significación máxima",
    [
      "Solo cuentan las rutas cuya significación sea igual o menor que este valor. Cuanto más bajo, más estricto. El valor por defecto es 0.05.",
      "Puedes mover el deslizable o escribir el número con el teclado (de 0.001 a 0.25). Con las flechas arriba y abajo subes o bajas 0.001; con Mayús, 0.01. Admite punto o coma y notación como 1e-3.",
      "Cada archivo usa su propia columna: p ajustado, q valor o p valor, según cuál tenga.",
    ],
    "filtros",
  ],
  nes: [
    "|NES| mínimo",
    [
      "NES es el puntaje normalizado de enriquecimiento. Su valor absoluto mide la fuerza del efecto, sin importar el sentido. Con este filtro se descartan las rutas con efecto pequeño.",
      "Mueve el deslizable o escribe el valor (de 0 a 3). Flechas arriba y abajo: 0.1 por pulsación; con Mayús, 1.",
    ],
    "filtros",
  ],
  dir: [
    "Sentido",
    "NES positivo significa ruta enriquecida, y NES negativo, suprimida. Aquí puedes quedarte con las dos, solo las enriquecidas o solo las suprimidas.",
    "filtros",
  ],
  q: [
    "Filtrar rutas por nombre",
    "Escribe parte del nombre de una ruta (por ejemplo, interferón o hypoxia) para quedarte solo con las que lo contengan. Es un filtro de texto, no distingue mayúsculas.",
    "filtros",
  ],
  maxRows: [
    "Rutas en el mapa",
    [
      "Limita cuántas rutas dibuja el mapa de calor de Panorama (20, 40, 80 o todas). Solo afecta a ese gráfico: los recuentos, la tabla y los genes usan todas las rutas.",
      "Si el mapa no muestra todo aparece un aviso con el botón Ver todo, que lo completa sin cambiar este ajuste.",
      "Incluir rutas no significativas añade al mapa las rutas que están en los datos pero no pasan los filtros.",
    ],
    "panorama",
  ],
  presets: [
    "Filtros guardados",
    "Guarda los filtros actuales (significación, NES, sentido y nombre) con un nombre para volver a usarlos. Se conservan en el programa aunque lo cierres. Aplicar los carga, Renombrar les cambia el nombre y Eliminar los borra. Guardar con un nombre existente pide confirmación.",
    "filtros",
  ],
  ab: [
    "Comparar filtros guardados",
    "Elige dos filtros guardados cualesquiera (o uno guardado y los filtros actuales) y mira qué rutas son significativas solo con el primero, solo con el segundo o con ambos. Los dos usan la colección y los tipos celulares marcados ahora. Sirve para ver cuánto cambia el resultado al endurecer o relajar un filtro.",
    "filtros",
  ],

  // ------------------------------------------------------------ Panorama
  panorama: [
    "Panorama",
    "Visión general con los filtros actuales: cuántos tipos celulares tienen rutas significativas, cuántas rutas se repiten con el mismo sentido, cuáles cambian de sentido y cuáles son específicas de un tipo.",
    "panorama",
  ],
  heat: [
    "Mapa de calor",
    [
      "Cada fila es una ruta y cada columna un tipo celular. El color es el NES: rojo, enriquecida; azul, suprimida. Las celdas pálidas están en la tabla pero no son significativas, y las rayadas no existen en ese tipo.",
      "Los asteriscos indican la significación: * menor de 0.05, ** menor de 0.01, *** menor de 0.001. Clic en una fila abre la ruta. Las rutas se agrupan por patrón.",
      "Si hay más rutas de las que se dibujan, un aviso lo dice y el botón Ver todo las muestra todas.",
    ],
    "panorama",
  ],
  heatSort: [
    "Ordenar el mapa",
    "Cambia el orden dentro de cada grupo de patrón: por defecto, por mayor |NES|, por significación o por tipo celular.",
    "panorama",
  ],
  bars: [
    "Rutas significativas por tipo",
    "Cuenta las rutas enriquecidas (rojo) y suprimidas (azul) de cada tipo celular con los filtros actuales. Sirve para ver de un vistazo qué tipos responden más.",
    "panorama",
  ],
  patterns: [
    "Patrones de ruta",
    "Mismo sentido: significativa en 2 o más tipos y siempre con el mismo signo. Sentido opuesto: en 2 tipos con signos distintos. Mixto: en 3 o más tipos con ambos signos. Específica: significativa en un solo tipo. «No significativa» es una ruta presente en los datos que no pasa los filtros.",
    "conceptos",
  ],

  // ------------------------------------------------------------ Comparar
  comparar: [
    "Comparar tipos",
    "Pone dos tipos celulares frente a frente: cuánto se parecen, qué rutas comparten y con qué sentido, y qué genes tienen en común en esas rutas. Necesita al menos 2 tipos marcados.",
    "comparar",
  ],
  sim: [
    "Similitud entre tipos",
    "Matriz con la similitud de cada pareja de tipos según la métrica elegida arriba a la derecha. La diagonal es el número de rutas significativas de cada tipo. Clic en una celda para ver esa pareja abajo.",
    "comparar",
  ],
  simMetric: [
    "Métrica de similitud",
    "Jaccard con signo divide las rutas concordantes entre las rutas distintas de los dos tipos. Coincidencia sobre el menor las divide entre las del tipo más pequeño. Una ruta es concordante si es significativa con el mismo sentido en ambos.",
    "conceptos",
  ],
  pair: [
    "Pareja a comparar",
    "Elige el tipo A y el tipo B. Debajo se resume cuántas rutas coinciden en sentido, cuántas van en sentido opuesto, cuántas son exclusivas de cada uno y el valor de la métrica.",
    "comparar",
  ],
  dumb: [
    "NES en A y en B",
    "Cada línea une el NES de una ruta compartida en el tipo A (azul) y en el B (ocre). Si la línea cruza el cero, la ruta cambia de sentido entre los dos tipos. Clic en una ruta para abrirla. Los nombres largos se abrevian; pasa el ratón para verlos enteros.",
    "comparar",
  ],
  pairLists: [
    "Listas de la pareja",
    "Rutas con el mismo sentido, con sentido opuesto, y las que solo son significativas en A o solo en B. En las exclusivas se indica qué NES tiene el otro tipo, aunque no pase los filtros. Si una lista es larga se corta y aparece Ver todo.",
    "comparar",
  ],
  pairGenes: [
    "Genes comunes en rutas compartidas",
    "Para cada ruta compartida, cuántos genes del core_enrichment tiene cada tipo y cuántos son comunes, con dos porcentajes descriptivos (no son un test estadístico). Se puede ordenar pulsando la cabecera de cada columna.",
    "comparar",
  ],

  // ------------------------------------------------------------ Ruta
  ruta: [
    "Ruta",
    "Detalle de una ruta: qué NES y qué significación tiene en cada tipo, de qué tipo de patrón se trata y qué genes comparten los tipos donde es significativa. Se elige con el desplegable o con las flechas del teclado.",
    "ruta",
  ],
  pwBars: [
    "NES por tipo",
    "Una barra por tipo celular con el NES de la ruta elegida. Rojo, enriquecida; azul, suprimida. Las barras claras indican que la ruta está en la tabla de ese tipo pero no pasa los filtros.",
    "ruta",
  ],
  pwStats: [
    "Estadísticas por tipo",
    "Valores tal como vienen en cada archivo: NES, significación, p ajustado, q, tamaño de la ruta y número de genes core. No se recalculan. Pulsa una cabecera para ordenar.",
    "ruta",
  ],
  pwGenes: [
    "Genes comunes entre tipos",
    [
      "Los genes del core_enrichment son los que más aportan a la señal de la ruta. Aquí se ven los que comparten los tipos donde la ruta es significativa: los comunes a todos, el solapamiento por parejas y la presencia de cada gen por tipo.",
      "Las listas largas de genes muestran los primeros y un botón «+N más» para desplegar el resto.",
    ],
    "ruta",
  ],
  onlyShared: [
    "Solo genes en 2 o más tipos",
    "Con la casilla marcada la tabla de presencia solo incluye genes que aparecen en al menos dos tipos. Desmárcala para ver también los que aparecen en un único tipo.",
    "ruta",
  ],

  // ------------------------------------------------------------ Genes
  genes: [
    "Genes recurrentes",
    [
      "Lista los genes del core_enrichment de las rutas significativas, ordenados por en cuántos tipos aparecen. Clic en un gen abre su ficha. Pulsa una cabecera para ordenar por esa columna.",
      "Se muestran los primeros 80; el botón Ver todo despliega la lista completa. En colecciones grandes (más de 100 rutas) se parte de los genes que están en 2 o más tipos, para no mostrar miles de filas.",
    ],
    "genes",
  ],
  genesMulti: [
    "Solo genes en 2 o más tipos",
    "Quita los genes que aparecen en un único tipo, que son la mayoría en colecciones grandes. Requiere 2 o más tipos marcados. Desmárcala para verlos todos.",
    "genes",
  ],
  genesSearch: [
    "Buscar gen",
    "Filtra la tabla por el símbolo del gen. No distingue mayúsculas. Para buscar en todas las rutas, incluso las no significativas, usa Buscar (Ctrl + K).",
    "genes",
  ],
  geneDrawer: [
    "Ficha de gen",
    "Muestra el nombre oficial y los alias del gen (base HGNC), en cuántos tipos y rutas aparece y una tabla con cada aparición. Con Anterior y Siguiente (o las flechas del teclado) recorres la lista desde la que la abriste. Se cierra con Esc.",
    "genes",
  ],

  // ------------------------------------------------------------ Tabla
  tabla: [
    "Tabla de resultados",
    [
      "Todas las filas del análisis: una por ruta y tipo celular. Pulsa una cabecera para ordenar (otra vez para invertir) y clic en una fila para abrir esa ruta.",
      "Se muestran las primeras 300 filas y el botón Ver todas las filas carga el resto. El CSV siempre incluye todas.",
    ],
    "tabla",
  ],
  tablaNS: [
    "Incluir filas no significativas",
    "Añade a la tabla las filas que no pasan los filtros de significación y NES. Se marcan como «no significativa» en la columna Patrón.",
    "tabla",
  ],
  tablaCols: [
    "Columnas",
    "Elige qué columnas ver y si la primera queda fija al desplazarte en horizontal. Se recuerda entre sesiones.",
    "tabla",
  ],
  tablaCsv: [
    "Descargar CSV",
    "Guarda en un archivo todas las filas del análisis actual (con los filtros aplicados), no solo las que se ven en pantalla.",
    "tabla",
  ],

  // ------------------------------------------------------------ Datos
  datasets: [
    "Datasets",
    "Lista de conjuntos de datos guardados. Activar lo usa para el análisis, Renombrar cambia su nombre y descripción, y Eliminar lo borra con todos sus archivos (pide confirmación).",
    "datos-tab",
  ],
  upload: [
    "Cargar datos",
    [
      "Arrastra archivos .xlsx, .xlsm, .csv, .tsv o .json (o elígelos con el botón). Hace falta como mínimo ruta, NES y una columna de significación; opcionales son el tamaño y los genes (core_enrichment).",
      "Dataset nuevo crea uno con los archivos; Añadir al dataset activo los suma a uno que ya existe. La plantilla CSV muestra el formato esperado.",
    ],
    "datos-tab",
  ],
  files: [
    "Archivos del dataset",
    "Cada archivo es un tipo celular dentro de una colección. El tipo y la colección se deducen del nombre del archivo: revísalos y corrígelos aquí si hace falta. Si dos archivos tienen el mismo tipo y colección, el último sustituye al anterior. Si un archivo trae errores, puedes asignar sus columnas a mano.",
    "datos-tab",
  ],
  metrics: [
    "Métricas mostradas",
    "Definición de cada métrica que aparece en la aplicación y dónde se ve. Los valores los calcula el servidor. Al final está la configuración actual en JSON, útil para anotar cómo se obtuvo un resultado.",
    "conceptos",
  ],

  // ------------------------------------------------------------ Interpretación
  interp: [
    "Interpretación",
    [
      "Un modelo de lenguaje redacta un resumen de los resultados con los filtros actuales. Un verificador automático comprueba que solo cite datos reales y marca en el texto lo que no cuadra.",
      "Necesita 2 o más tipos marcados y un modelo configurado en Ajustes. Si ya hay una interpretación guardada para estos datos y filtros, se muestra sin volver a llamar al modelo.",
      "Arriba se ven los avisos y el estado (verificación, tiempo, cambios de modelo); cada sección lleva debajo sus propios errores. Los nombres de rutas, genes y tipos celulares son enlaces.",
    ],
    "interp",
  ],
  interpButtons: [
    "Generar, copiar y ajustes",
    "Generar interpretación escribe el texto; Generar de nuevo hace otro aunque haya uno guardado. Copiar texto lo lleva al portapapeles (sin etiquetas) y cada sección tiene su propio Copiar sección. Ajustes del modelo abre la elección de modelos y claves. Mientras se genera puedes cancelar.",
    "interp",
  ],
  interpFacts: [
    "Datos que usó el modelo",
    "Las rutas, patrones y genes comunes que el modelo tenía permitido citar. Si el texto menciona algo que no está aquí, el verificador lo marca. Clic en una fila abre la ruta.",
    "interp",
  ],
  settings: [
    "Ajustes de la interpretación",
    "Elige el modelo que redacta, si se usa otro como juez que revisa el texto, si se prueban modelos de respaldo cuando uno falla y cuántas correcciones automáticas se permiten. Las claves de API se guardan en el almacén seguro del sistema.",
    "interp",
  ],

  resetAll: [
    "Borrar todos los datos",
    "Deja la aplicación como recién instalada: borra datasets, archivos, interpretaciones guardadas, filtros guardados, favoritos y preferencias, y vacía la memoria de la ventana. Las claves de API no se borran. Úsalo si tras actualizar ves datos o ajustes antiguos.",
    "guardado",
  ],

  // ------------------------------------------------------------ otros
  search: [
    "Buscador",
    "Escribe para buscar rutas, genes o tipos celulares de toda la colección, aunque no pasen los filtros. Flechas para moverse, Intro para abrir, Esc para cerrar. Si hay más coincidencias de las que caben, aparece Ver más resultados.",
    "cabecera",
  ],
  tableSort: [
    "Ordenar",
    "Pulsa la cabecera de una columna para ordenar por ella; otra pulsación invierte el orden. Los valores vacíos van siempre al final.",
    "tabla",
  ],
};
