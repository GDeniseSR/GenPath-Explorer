import { useEffect, useRef, useState } from "react";
import { useApp } from "../AppContext.jsx";
import Help from "../components/Help.jsx";
import { METRICS } from "../lib/metrics.js";

// ---------------------------------------------------------------------------
// Pestana Guia: manual completo de la aplicacion. Cada seccion tiene un id al que
// enlazan los "?" de la ayuda ("Ver en la guia completa").
// ---------------------------------------------------------------------------

const K = ({ children }) => <kbd>{children}</kbd>;

function Sec({ id, title, children }) {
  return (
    <section className="gsec" id={"g-" + id}>
      <h2>{title}</h2>
      {children}
    </section>
  );
}

const Item = ({ name, children }) => (
  <div className="gitem">
    <b>{name}</b>
    <span>{children}</span>
  </div>
);

const TOC = [
  ["inicio", "Qué es y cómo empezar"],
  ["datos-tab", "Cargar y gestionar datos"],
  ["filtros", "La barra de filtros"],
  ["cabecera", "La barra superior"],
  ["panorama", "Panorama"],
  ["comparar", "Comparar tipos"],
  ["ruta", "Ruta"],
  ["genes", "Genes y ficha de gen"],
  ["tabla", "Tabla"],
  ["interp", "Interpretación"],
  ["vista-parcial", "Vistas parciales y Ver todo"],
  ["ayuda", "Ayuda ? y recorrido"],
  ["atajos", "Atajos de teclado"],
  ["conceptos", "Conceptos y métricas"],
  ["guardado", "Qué se guarda y dónde"],
  ["problemas", "Si algo no sale"],
];

export default function Guia() {
  const { guideSection, goTab, setTourStep } = useApp();
  const [active, setActive] = useState(TOC[0][0]);
  const root = useRef(null);

  const jump = (id) => {
    const el = document.getElementById("g-" + id);
    if (el) {
      el.scrollIntoView({ block: "start", behavior: "auto" });
      setActive(id);
    }
  };

  // Al llegar desde un "?" se baja a su seccion
  useEffect(() => {
    if (guideSection) {
      const t = setTimeout(() => jump(guideSection), 30);
      return () => clearTimeout(t);
    }
    return undefined;
  }, [guideSection]);

  // Resalta en el indice la seccion que se esta leyendo
  useEffect(() => {
    const els = TOC.map(([id]) => document.getElementById("g-" + id)).filter(Boolean);
    if (!("IntersectionObserver" in window)) return undefined;
    const io = new IntersectionObserver(
      (list) => {
        const vis = list.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
        if (vis.length) setActive(vis[0].target.id.replace(/^g-/, ""));
      },
      { rootMargin: "0px 0px -70% 0px", threshold: 0 }
    );
    els.forEach((e) => io.observe(e));
    return () => io.disconnect();
  }, []);

  return (
    <section className="view active guide" ref={root}>
      <div className="guidehead">
        <div>
          <h2 className="guidetitle">Guía de GenPath Explorer</h2>
          <p className="abstract">
            Todo lo que hace la aplicación, explicado por apartados. Si solo quieres una explicación rápida de una parte concreta, pulsa el pequeño <Help id="demo" inline /> que hay junto a ella.
          </p>
        </div>
        <div className="guideactions">
          <button className="primary" onClick={() => setTourStep(0)}>
            Iniciar el recorrido interactivo
          </button>
          <button className="ghost" onClick={() => goTab("panorama")}>
            Volver a Panorama
          </button>
        </div>
      </div>

      <div className="guidegrid">
        <nav className="guidetoc" aria-label="Índice de la guía">
          <div className="small">Contenido</div>
          {TOC.map(([id, label]) => (
            <button key={id} className={active === id ? "on" : ""} onClick={() => jump(id)}>
              {label}
            </button>
          ))}
        </nav>

        <div className="guidebody">
          <Sec id="inicio" title="Qué es y cómo empezar">
            <p>
              GenPath Explorer compara resultados de un análisis GSEA entre tipos celulares. Cada archivo que cargas corresponde a un tipo celular y contiene, para cada ruta biológica, su resultado de enriquecimiento en ese tipo.
              La aplicación te ayuda a ver qué rutas se repiten en varios tipos, cuáles cambian de sentido y qué genes las sostienen.
            </p>
            <p>
              <b>Cómo leer un resultado.</b> El NES es el puntaje normalizado de enriquecimiento. Un NES positivo (rojo) significa que la ruta está enriquecida; uno negativo (azul), que está suprimida. Una ruta es significativa si pasa el umbral de significación que fijes en los filtros.
              Que una ruta no aparezca no significa que no cambie: solo que no pasa los filtros o que ese tipo no la tiene.
            </p>
            <p>El trabajo normal tiene cuatro pasos:</p>
            <ol>
              <li>
                <b>Cargar datos</b> en la pestaña Datos (o usar un dataset de ejemplo si ya lo hay).
              </li>
              <li>
                <b>Filtrar</b> con la barra de la izquierda: colección, tipos celulares, significación, NES, sentido y nombre.
              </li>
              <li>
                <b>Explorar</b> con las pestañas: de la visión general (Panorama) al detalle de una ruta o de un gen.
              </li>
              <li>
                <b>Guardar y compartir</b>: favoritos con la estrella, copiar el enlace de la vista, descargar el CSV de la tabla, exportar gráficos en SVG o PNG e imprimir.
              </li>
            </ol>
            <p>Las pestañas son: Panorama, Comparar tipos, Ruta, Genes, Tabla, Datos e Interpretación. Se cambia de una a otra con el ratón o con las teclas 1 a 7. Esta Guía no es una pestaña: se abre con el botón Guía de la barra superior (o con la tecla ?).</p>
          </Sec>

          <Sec id="datos-tab" title="Cargar y gestionar datos">
            <p>Todo se hace en la pestaña Datos.</p>
            <Item name="Formatos admitidos">
              .xlsx, .xlsm, .csv, .tsv y .json. Como mínimo, cada archivo necesita una columna con el nombre de la ruta, el NES y una columna de significación (p ajustado, q valor o p valor). Son opcionales el tamaño de la ruta y los genes (core_enrichment). El botón «Descargar plantilla CSV» da un ejemplo del formato.
            </Item>
            <Item name="Dataset nuevo o añadir">
              «Dataset nuevo» crea un conjunto con los archivos que subas (puedes ponerle nombre y descripción). «Añadir al dataset activo» suma los archivos a uno que ya existe. Se puede arrastrar y soltar o elegir los archivos con el botón.
            </Item>
            <Item name="Tipo celular y colección">
              Se deducen del nombre de cada archivo. Revísalos en la tabla «Archivos» y corrígelos si hace falta. Si subes un archivo válido de un tipo y colección que ya tienen uno, el nuevo sustituye al anterior en el análisis y el anterior queda como «Reemplazado». Un archivo con errores nunca sustituye a otro.
            </Item>
            <Item name="Archivos con errores">
              Se guardan igualmente para que puedas indicar a mano qué columna es cada cosa. El estado de cada archivo y sus avisos aparecen en la tabla.
            </Item>
            <Item name="Datasets">
              Activar usa un dataset en todo el análisis, Renombrar cambia su nombre y descripción, y Eliminar lo borra con todos sus archivos (siempre pide confirmación). «Eliminar todos» vacía la lista.
            </Item>
            <Item name="Borrar todos los datos">
              Al final de la pestaña Datos. Deja la aplicación como recién instalada: borra todos los datasets y archivos, las interpretaciones guardadas, los filtros guardados, los favoritos y las preferencias, y vacía la memoria de la ventana. Úsalo si después de actualizar la aplicación ves datos o ajustes antiguos que no se han actualizado. Las claves de API no se borran. Al volver a abrir la aplicación se cargan de nuevo los datos de ejemplo.
            </Item>
            <Item name="Métricas mostradas">
              Al final de la pestaña se definen todas las métricas de la aplicación y se puede ver la configuración actual en formato JSON, útil para anotar cómo se obtuvo un resultado.
            </Item>
          </Sec>

          <Sec id="filtros" title="La barra de filtros">
            <p>La barra de la izquierda afecta a todas las pestañas. Se puede ocultar con «Ocultar filtros» (arriba) para ganar espacio.</p>
            <Item name="Dataset y colección">Eliges qué conjunto de archivos se analiza y qué familia de rutas (por ejemplo, Hallmark). Solo se analiza una colección a la vez.</Item>
            <Item name="Tipos celulares">
              Marca o desmarca los tipos que quieres incluir (siempre debe quedar uno). El número entre paréntesis es cuántas rutas significativas tiene cada tipo con los filtros actuales. Comparar tipos e Interpretación necesitan al menos dos.
            </Item>
            <Item name="Significación máxima">
              Solo cuentan las rutas con significación igual o menor que este valor (por defecto, 0.05). Cada archivo usa su propia columna (p ajustado, q valor o p valor). Se puede mover el deslizable o <b>escribir el número en la caja de al lado</b>: acepta de 0.001 a 0.25, con punto o coma y también notación como 1e-3. Las flechas arriba y abajo suben o bajan 0.001 (con <K>Mayús</K>, 0.01) e <K>Intro</K> confirma. Si el valor se sale del rango, se ajusta al límite y se avisa.
            </Item>
            <Item name="|NES| mínimo">
              Descarta las rutas con efecto pequeño. Se mueve con el deslizable o se escribe el valor (de 0 a 3). Las flechas ajustan 0.1 por pulsación (con <K>Mayús</K>, 1).
            </Item>
            <Item name="Sentido">Todas, solo enriquecidas (NES positivo) o solo suprimidas (NES negativo).</Item>
            <Item name="Filtrar rutas por nombre">Escribe parte del nombre de una ruta (por ejemplo, interferón). No distingue mayúsculas.</Item>
            <Item name="Rutas en el mapa">
              Limita cuántas rutas dibuja el mapa de calor de Panorama (20, 40, 80 o todas). Solo afecta a ese gráfico. «Incluir rutas no significativas» añade también las rutas que están en los datos pero no pasan los filtros.
            </Item>
            <Item name="Filtros guardados">
              Guarda los filtros actuales con un nombre, aplícalos más tarde, cámbiales el nombre o bórralos. Aplicar un filtro guardado solo cambia significación, NES, sentido y nombre: no toca la colección ni los tipos celulares. Si guardas con un nombre que ya existe, se pide confirmación.
            </Item>
            <Item name="Comparar filtros guardados">
              Pulsa «Comparar filtros...» y elige dos cualesquiera entre tus filtros guardados (o uno guardado y los filtros actuales) para ver qué rutas son significativas solo con el primero, solo con el segundo o con ambos. Los dos lados usan la colección y los tipos celulares marcados en ese momento; solo cambian los filtros. Haz clic en una ruta para abrirla.
            </Item>
            <Item name="Etiquetas de filtros activos">
              Sobre el contenido aparecen etiquetas con lo que has cambiado respecto a los valores por defecto. La x de cada etiqueta quita solo ese filtro; «Restablecer filtros» los quita todos.
            </Item>
            <p>
              Cuando los tipos seleccionados no usan la misma columna de significación (por ejemplo, uno tiene p ajustado y otro solo p valor), aparece un aviso amarillo: los filtros y comparaciones mezclan valores que no son equivalentes y hay que interpretarlos con cautela.
            </p>
          </Sec>

          <Sec id="cabecera" title="La barra superior">
            <Item name="Atrás y Adelante">Recorren las vistas que has abierto (pestañas, rutas, parejas y genes). También funcionan <K>Alt</K> + flechas.</Item>
            <Item name="Buscar">
              Abre el buscador (<K>Ctrl</K> + <K>K</K> o la tecla <K>/</K>). Busca tipos celulares, rutas y genes de toda la colección, aunque no pasen los filtros. Flechas para moverse, <K>Intro</K> para abrir, <K>Esc</K> para cerrar.
            </Item>
            <Item name="Favoritos">Reúne las rutas y genes que marcaste con la estrella. Se guardan en el programa.</Item>
            <Item name="Copiar enlace">Copia una dirección que reproduce la vista exacta: pestaña, filtros, colección, ruta, pareja y gen.</Item>
            <Item name="Imprimir">Abre la impresión del navegador (o guardar en PDF). Se oculta lo que no hace falta y se usa siempre el tema claro.</Item>
            <Item name="Ajustes">Elige los modelos de la interpretación y guarda las claves de API (ver Interpretación).</Item>
            <Item name="Guía">Abre esta guía. No es una pestaña: solo se abre desde este botón (o con la tecla ?).</Item>
            <Item name="Ocultar o mostrar filtros y Modo claro u oscuro">Ocultan la barra lateral y cambian el tema. El tema se recuerda; si no eliges, se usa el del sistema.</Item>
            <Item name="Zoom">
              <K>Ctrl</K> + <K>+</K> acerca la interfaz, <K>Ctrl</K> + <K>-</K> la aleja y <K>Ctrl</K> + <K>0</K> vuelve al 100 % (en Mac, <K>Cmd</K>). El nivel se recuerda al cerrar la aplicación y al imprimir se usa siempre el 100 %.
            </Item>
          </Sec>

          <Sec id="panorama" title="Panorama">
            <p>
              La visión general. El párrafo de arriba resume con los filtros actuales cuántos tipos celulares tienen rutas significativas y cuántas rutas se repiten con el mismo sentido, cambian de sentido, son mixtas o son específicas de un tipo.
            </p>
            <Item name="Mapa de calor">
              Una fila por ruta y una columna por tipo. El color es el NES (rojo, enriquecida; azul, suprimida) y los asteriscos la significación (* menor de 0.05, ** menor de 0.01, *** menor de 0.001). Las celdas pálidas están en la tabla de ese tipo pero no son significativas; las rayadas no existen en ese tipo. Las rutas se agrupan por patrón. Clic en el nombre de una fila abre la ruta. El selector «Ordenar» cambia el orden dentro de cada grupo.
            </Item>
            <Item name="Rutas significativas por tipo">Barras con las rutas enriquecidas (rojo) y suprimidas (azul) de cada tipo.</Item>
            <Item name="Exportar gráficos">Bajo cada gráfico hay «Descargar SVG», «Descargar PNG» y «Cómo leerlo».</Item>
            <Item name="Cuando no sale nada">
              Si ninguna ruta cumple los filtros, la aplicación calcula qué filtro conviene relajar y lo ofrece con un botón, además de «Restablecer filtros».
            </Item>
            <p>
              <b>Los cuatro patrones.</b> Mismo sentido: significativa en 2 o más tipos y siempre con el mismo signo. Sentido opuesto: significativa en 2 tipos con signos distintos. Mixta: en 3 o más tipos con ambos signos. Específica: significativa en un solo tipo.
            </p>
          </Sec>

          <Sec id="comparar" title="Comparar tipos">
            <p>Necesita al menos dos tipos celulares marcados.</p>
            <Item name="Similitud entre tipos">
              Matriz con la similitud de cada pareja según la métrica elegida (Jaccard con signo o Coincidencia sobre el menor). La diagonal es el número de rutas significativas de cada tipo. Clic en una celda para ver esa pareja.
            </Item>
            <Item name="Pareja a comparar">Elige el tipo A y el tipo B. Se resume cuántas rutas coinciden en sentido, cuántas van en sentido opuesto, cuántas son exclusivas de cada uno y el valor de la métrica.</Item>
            <Item name="NES en A y en B">
              Una línea por ruta compartida que une su NES en A y en B. Si cruza el cero, la ruta cambia de sentido; esas aparecen marcadas «opuesta». Clic en una ruta para abrirla.
            </Item>
            <Item name="Listas">
              Mismo sentido, sentido opuesto, solo en A y solo en B. En las exclusivas se indica qué NES tiene el otro tipo aunque no pase los filtros. Las listas largas se cortan y tienen su botón Ver todo.
            </Item>
            <Item name="Genes comunes en las rutas compartidas">
              Para cada ruta compartida, cuántos genes del core_enrichment tiene cada tipo, cuántos son comunes y dos porcentajes descriptivos (no son un test estadístico). Se ordena pulsando las cabeceras y los genes comunes se pueden pulsar para abrir su ficha.
            </Item>
            <p>Si las dos columnas de significación de la pareja son distintas, se avisa encima.</p>
          </Sec>

          <Sec id="ruta" title="Ruta">
            <p>El detalle de una ruta. Se elige con el desplegable o con las flechas <K>Izquierda</K> y <K>Derecha</K> del teclado, o llegando desde cualquier otra pestaña con un clic en su nombre.</p>
            <Item name="Cabecera">Nombre de la ruta, su patrón, un resumen de los tipos donde es significativa y el botón de favorito.</Item>
            <Item name="NES en cada tipo celular">Una barra por tipo. Las barras claras indican que la ruta está en la tabla de ese tipo pero no pasa los filtros.</Item>
            <Item name="Estadísticas por tipo">Los valores tal como vienen en el archivo (NES, significación, p ajustado, q, tamaño y genes core). No se recalculan.</Item>
            <Item name="Genes comunes entre tipos">
              Con la ruta significativa en 2 o más tipos: los genes comunes a todos, el solapamiento por parejas y una tabla con la presencia de cada gen por tipo. Por defecto solo salen los genes presentes en 2 o más tipos, con un aviso y un botón para ver todos. Las listas largas de genes se despliegan con «+N más».
            </Item>
          </Sec>

          <Sec id="genes" title="Genes y ficha de gen">
            <Item name="Genes recurrentes">
              Los genes del core_enrichment de las rutas significativas, ordenados por en cuántos tipos aparecen. Se puede ordenar por cualquier columna y buscar por símbolo. «Detalle» muestra las rutas donde aparece cada gen con los tipos y el signo del NES; las rutas que no caben se despliegan con «+N más».
            </Item>
            <Item name="Solo genes en 2 o más tipos">
              En colecciones grandes (más de 100 rutas) viene marcada por defecto para no mostrar miles de genes de un único tipo. Un aviso lo explica y un botón permite incluirlos.
            </Item>
            <Item name="Ficha de gen">
              Se abre al hacer clic en cualquier gen (en Genes, Ruta, Comparar, Interpretación o desde el buscador). Muestra el nombre oficial, alias y símbolos anteriores (base HGNC), en cuántos tipos y rutas aparece, enlaces a NCBI Gene y GeneCards y una tabla con cada aparición. Con Anterior y Siguiente (o las flechas del teclado) recorres la lista desde la que la abriste; con la estrella lo guardas en favoritos. Se cierra con <K>Esc</K> o con Cerrar.
            </Item>
          </Sec>

          <Sec id="tabla" title="Tabla">
            <p>Todas las filas del análisis: una por ruta y tipo celular, con NES, p ajustado, q, tamaño, genes core y patrón.</p>
            <Item name="Ordenar">Pulsa una cabecera para ordenar por esa columna; otra vez para invertir. Los valores vacíos van siempre al final.</Item>
            <Item name="Incluir filas no significativas">Añade las filas que no pasan los filtros, marcadas como «no significativa».</Item>
            <Item name="Columnas">Elige qué columnas ver y si la primera se queda fija al desplazarte. Se recuerda entre sesiones.</Item>
            <Item name="Descargar CSV">Guarda todas las filas del análisis actual, no solo las visibles.</Item>
            <Item name="Abrir una ruta">Clic en una fila abre la ruta en la pestaña Ruta.</Item>
          </Sec>

          <Sec id="interp" title="Interpretación">
            <p>
              Un modelo de lenguaje redacta un resumen de los resultados con los filtros y tipos actuales. Es texto generado por IA: hay que revisarlo antes de usarlo.
            </p>
            <Item name="Generar">
              Necesita al menos dos tipos marcados y un modelo generador configurado. Si ya hay una interpretación guardada para estos datos, filtros y ajustes, se muestra sin llamar al modelo. «Generar de nuevo» escribe otra. Mientras se genera se ve el progreso y se puede cancelar.
            </Item>
            <Item name="Verificación">
              El texto se comprueba contra los datos. Arriba se ven los avisos y el estado de la interpretación: verificada o no, si se agotó el tiempo y si hubo cambios de modelo. Los fragmentos con problemas se subrayan, y los errores se listan debajo de la sección a la que pertenecen, por gravedad (los que no son de ninguna sección van arriba, como errores generales). Si quedan errores graves tras las correcciones automáticas, el texto se marca como «No verificada: requiere revisión manual».
            </Item>
            <Item name="Ajustes">
              Se abren desde Ajustes (barra superior) o «Ajustes del modelo». Eliges el modelo generador y, opcionalmente, un modelo juez que revisa el texto; si se usa un modelo de respaldo cuando el elegido falla; cuántas correcciones automáticas se permiten (0 a 2); y las claves de API de cada proveedor, que se guardan en el almacén seguro del sistema.
            </Item>
            <Item name="Datos que usó el modelo">Tabla con las rutas, patrones y genes comunes que el modelo tenía permitido citar. Clic en una fila abre la ruta.</Item>
            <Item name="Modelos usados">Junto a los botones se ven el modelo generador y el modelo juez que se usarán (o «sin juez»).</Item>
            <Item name="Enlaces del texto">
              Los nombres de rutas, genes y tipos celulares del texto son enlaces: una ruta abre la pestaña Ruta, un gen abre su ficha y un tipo celular abre Comparar tipos con ese tipo como A. Si estás seleccionando texto para copiarlo, el clic no navega.
            </Item>
            <Item name="Copiar texto">Lleva la interpretación al portapapeles sin etiquetas; «Copiar sección» copia solo esa parte. También se puede seleccionar y copiar el texto con el ratón.</Item>
            <Item name="Clave de Google">Los términos de uso de Google exigen utilizar una clave de API de pago con sus modelos (Gemini). Comprueba que la clave de Google guardada en Ajustes es de pago. El aviso aparece solo en Ajustes.</Item>
          </Sec>

          <Sec id="vista-parcial" title="Vistas parciales y Ver todo">
            <p>
              Cuando una tabla, lista o gráfico no muestra todos los elementos implicados, la aplicación lo dice con un aviso como el siguiente y ofrece un botón para completar la vista:
            </p>
            <div className="trunc" role="presentation" style={{ marginBottom: 14 }}>
              <span>
                <b>Vista parcial:</b> se muestran 80 de 412 genes. Faltan 332.
              </span>
              <button type="button" className="ghost tbtn" tabIndex={-1}>
                Ver todo (412)
              </button>
            </div>
            <p>Dónde puede ocurrir y cómo ver todo:</p>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th className="l">Dónde</th>
                    <th className="l">Qué se recorta</th>
                    <th className="l">Cómo verlo todo</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td className="l">Panorama, mapa de calor</td>
                    <td className="l">Rutas por encima del ajuste «Rutas en el mapa»</td>
                    <td className="l">Botón Ver todo bajo el gráfico</td>
                  </tr>
                  <tr>
                    <td className="l">Genes</td>
                    <td className="l">Más de 80 genes; y, en colecciones grandes, los genes de un único tipo</td>
                    <td className="l">Ver todo; y «Incluir genes de un solo tipo»</td>
                  </tr>
                  <tr>
                    <td className="l">Genes, columna Detalle</td>
                    <td className="l">Más de 5 rutas por gen</td>
                    <td className="l">Botón +N más en esa fila</td>
                  </tr>
                  <tr>
                    <td className="l">Tabla</td>
                    <td className="l">Más de 300 filas</td>
                    <td className="l">Ver todo (el CSV ya incluye todas)</td>
                  </tr>
                  <tr>
                    <td className="l">Comparar, listas de la pareja</td>
                    <td className="l">Más de 40 rutas por lista</td>
                    <td className="l">Ver todo en cada lista</td>
                  </tr>
                  <tr>
                    <td className="l">Comparar, genes comunes</td>
                    <td className="l">Más de 40 rutas compartidas</td>
                    <td className="l">Ver todo bajo la tabla</td>
                  </tr>
                  <tr>
                    <td className="l">Ruta, presencia de genes</td>
                    <td className="l">Genes presentes en un solo tipo</td>
                    <td className="l">Ver todo (o desmarcar la casilla)</td>
                  </tr>
                  <tr>
                    <td className="l">Listas de genes (chips)</td>
                    <td className="l">Los genes que no caben en la fila</td>
                    <td className="l">Botón +N más (ver todos)</td>
                  </tr>
                  <tr>
                    <td className="l">Ficha de gen</td>
                    <td className="l">Más de 60 apariciones</td>
                    <td className="l">Ver todo bajo la tabla</td>
                  </tr>
                  <tr>
                    <td className="l">Buscador</td>
                    <td className="l">Más de 8 rutas o 8 genes por búsqueda</td>
                    <td className="l">Ver más resultados</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p>
              En los gráficos, los nombres largos de ruta se abrevian con un punto; pasa el ratón por la fila para ver el nombre completo. Ver todo no cambia tus filtros: solo amplía lo que se dibuja, y puedes volver a la vista reducida con el mismo botón.
            </p>
          </Sec>

          <Sec id="ayuda" title="Ayuda ? y recorrido">
            <p>
              <b>El símbolo ? de cada apartado.</b> Junto a casi cada filtro, gráfico, tabla y botón importante hay un pequeño <Help id="demo" inline />. Al pulsarlo se abre una explicación solo de ese apartado. Se cierra con <K>Esc</K>, con Cerrar o pulsando fuera, y su enlace «Ver en la guía completa» te trae a la sección correspondiente de esta página.
            </p>
            <p>
              <b>El recorrido interactivo.</b> Se abre solo la primera vez que se ejecuta la aplicación. Sombrea la pantalla y señala una por una las zonas de las que habla: filtros, pestañas, mapa de calor, avisos de vista parcial, buscador y demás. Se avanza con Siguiente o con las flechas del teclado, y se puede saltar en cualquier momento con <K>Esc</K> o con «Saltar». Después ya no vuelve a abrirse solo; para repetirlo, pulsa «Iniciar el recorrido interactivo» al principio de esta guía.
            </p>
            <div className="guideactions" style={{ justifyContent: "flex-start" }}>
              <button className="primary" onClick={() => setTourStep(0)}>
                Iniciar el recorrido interactivo
              </button>
            </div>
          </Sec>

          <Sec id="atajos" title="Atajos de teclado">
            <p>Los atajos de una sola tecla no funcionan mientras escribes en una caja de texto. <K>Ctrl</K> + <K>K</K> y <K>Esc</K> funcionan siempre.</p>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th className="l">Tecla</th>
                    <th className="l">Qué hace</th>
                  </tr>
                </thead>
                <tbody>
                  {[
                    ["Ctrl + K  o  /", "Abrir el buscador de rutas, genes y tipos"],
                    ["1 a 7", "Cambiar de pestaña (Panorama, Comparar, Ruta, Genes, Tabla, Datos, Interpretación)"],
                    ["?", "Abrir esta guía"],
                    ["Ctrl + y Ctrl -  (Cmd en Mac)", "Acercar y alejar la interfaz"],
                    ["Ctrl 0  (Cmd 0 en Mac)", "Volver al zoom del 100 %"],
                    ["Izquierda y Derecha", "En la pestaña Ruta, ruta anterior o siguiente; con la ficha de gen abierta, gen anterior o siguiente"],
                    ["Alt + Izquierda / Derecha", "Atrás y adelante por las vistas visitadas"],
                    ["Flecha arriba y abajo", "En los campos de significación y NES, subir o bajar el valor (con Mayús, diez pasos)"],
                    ["Intro", "En un campo numérico, confirmar el valor; en el buscador, abrir el resultado"],
                    ["Esc", "Cerrar la ayuda ?, el recorrido, el buscador, una ventana o la ficha de gen"],
                  ].map(([k, d]) => (
                    <tr key={k}>
                      <td className="l">
                        <b>{k}</b>
                      </td>
                      <td className="l">{d}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Sec>

          <Sec id="conceptos" title="Conceptos y métricas">
            <Item name="GSEA">Análisis de enriquecimiento de conjuntos de genes: dice si las rutas (conjuntos de genes) están más activas o más apagadas en un grupo que en otro.</Item>
            <Item name="NES">Puntaje normalizado de enriquecimiento. El signo da el sentido (positivo, enriquecida; negativo, suprimida) y el valor absoluto la fuerza.</Item>
            <Item name="Significación">Según el archivo, p ajustado, q valor o p valor. Los filtros, los asteriscos y el color usan la columna que el servidor eligió para cada tipo.</Item>
            <Item name="core_enrichment">Los genes que más aportan a la señal de una ruta. Con ellos se calculan los genes comunes y la pestaña Genes.</Item>
            <Item name="Concordantes">Rutas significativas en los dos tipos y con el mismo sentido.</Item>
            {METRICS.similarity.map((m) => (
              <Item key={m.id} name={m.label}>
                {m.desc}
              </Item>
            ))}
            {METRICS.geneOverlap.map((m) => (
              <Item key={m.id} name={m.label}>
                {m.desc}
              </Item>
            ))}
            <Item name="Ausente">Que una ruta no aparezca en un tipo no significa «sin cambio»: puede no estar en su tabla o no pasar los filtros.</Item>
          </Sec>

          <Sec id="guardado" title="Qué se guarda y dónde">
            <ul>
              <li>Las preferencias (tema, zoom, favoritos, columnas de la tabla, primera columna fija, último dataset, si ya viste el recorrido inicial) y los filtros guardados se conservan en el programa, aunque lo cierres.</li>
              <li>Los datasets y sus archivos están en la base de datos local del programa. La interpretación es la única función que habla con un servicio externo: envía al proveedor del modelo que elijas el resumen de datos que debe redactar.</li>
              <li>Las claves de API se guardan en el almacén seguro del sistema, no dentro de la aplicación.</li>
              <li>Las interpretaciones generadas se guardan para no repetir la llamada al modelo si los datos, filtros y ajustes no cambian.</li>
              <li>La aplicación ya no guarda nada en la memoria de la ventana del navegador: todo está en el programa. «Borrar todos los datos» (pestaña Datos) lo vacía todo.</li>
            </ul>
          </Sec>

          <Sec id="problemas" title="Si algo no sale">
            <Item name="No hay datos">Ve a la pestaña Datos, crea un dataset subiendo archivos o activa uno existente.</Item>
            <Item name="Ninguna ruta cumple los filtros">Relaja la significación, baja el |NES|, quita el filtro por nombre o añade tipos celulares. Panorama te sugiere cuál relajar.</Item>
            <Item name="«Se necesitan al menos 2 tipos»">Comparar tipos e Interpretación comparan tipos entre sí: marca más tipos en la barra lateral o sube más archivos.</Item>
            <Item name="Un tipo no aparece o aparece en la colección equivocada">Corrige su tipo celular o su colección en la tabla de archivos de la pestaña Datos.</Item>
            <Item name="No se genera la interpretación">Abre Ajustes, elige un modelo generador y comprueba que la clave de API de su proveedor está guardada.</Item>
            <Item name="No se pudo cargar la aplicación">Comprueba que el servidor está en marcha y pulsa Reintentar.</Item>
            <Item name="Tras actualizar la aplicación veo datos o ajustes antiguos">Ve a la pestaña Datos y pulsa «Borrar todos los datos» (al final). Se vacían la base de datos del programa y la memoria de la ventana y la aplicación se recarga.</Item>
          </Sec>
        </div>
      </div>
    </section>
  );
}
