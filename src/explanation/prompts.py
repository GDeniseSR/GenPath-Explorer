"""The messages sent to the models."""

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from src.api.models.explanation_models import ExplanationError
from src.explanation import config
from src.explanation.facts import Facts
from src.explanation.sections import (
    MARKED_SECTIONS,
    SECTION_TITLES,
    Section,
    describe_for_judge,
    describe_section,
    marker,
)
from src.explanation.tags import KINDS, KnownNames, cell_type_tag, strip_tags
from src.pathway_names import strip_collection_prefixes

BASE_WORDS = 45
WORDS_PER_FACT = 8

GENERATOR_RULES = """\
Explicas en español los resultados de un análisis GSEA. Usa únicamente los datos recibidos.

1. Escribe los nombres de rutas, genes y tipos celulares IDÉNTICOS a los datos, carácter por carácter, incluso en el resumen. No elimines ningún prefijo ni carácter, no los traduzcas, no los abrevies, no cambies mayúsculas o minúsculas y no inventes nombres. Por ejemplo: HALLMARK_IL6_JAK_STAT3_SIGNALING -> <pw>HALLMARK_IL6_JAK_STAT3_SIGNALING</pw>.
2. Envuelve siempre cada ruta, gen y tipo celular con sus etiquetas (<pw>...</pw>, <g>...</g>, <c>...</c>). Por ejemplo: <pw>HALLMARK_IL6_JAK_STAT3_SIGNALING</pw>, <g>STAT3</g>, <c>CD4 T</c>. Incluye siempre la etiqueta de apertura y la de cierre. Dentro de las etiquetas solo va el nombre exacto, sin texto adicional ni formato. No uses otras etiquetas.
3. Expresa la dirección solo con "enriquecida" o "suprimida".
4. Copia las cifras tal como aparecen, con coma decimal. No calcules cifras nuevas.
5. No atribuyas causas, activación, inhibición ni conclusiones biológicas.
6. Utiliza formato Markdown.
7. No escribas los títulos principales de las secciones ("Resumen", "Similitudes", "Diferencias", "Genes comunes"): los añade el sistema. Si la tarea pide marcadores de sección, empieza directamente con el primer marcador y no añadas texto previo; si no, empieza directamente con el contenido.
8. Escribe párrafos breves y conectados. Utiliza subtítulos H3 (###) o H4 (####) cuando ayuden a organizar; nunca uses H1 ni H2. Usa listas con guiones solo cuando la tarea no pida prosa continua y ayuden a resumir grupos; nunca uses listas numeradas.
9. Agrupa las rutas que compartan exactamente el mismo sentido y tipos celulares en lugar de enumerarlas una a una con sus valores; evita repetir cifras de NES tras cada ruta (inclúyelas solo puntualmente si aportan contexto y la sección no las restringe).
10. Evita repetir información redundante entre frases o secciones.
"""

CELL_TYPE_EXAMPLE = "CD4 T"  # The cell type of the example in the rules.


def generator_rules(facts: Facts) -> str:
    """The rules of the generator, with a cell type of this analysis as the example and the list of them.

    The cell types are the names that the models tag least. Listing them once, tagged, costs a few
    tokens per call, instead of tagging every mention in the facts (config.TAGS_IN_DATA).
    """

    names = [cell_type["name"] for cell_type in facts["cell_types"]]
    if not names:
        return GENERATOR_RULES

    # The tag is built like the code does, so the example follows the tags of tags.py.
    rules = GENERATOR_RULES.replace(cell_type_tag(CELL_TYPE_EXAMPLE), cell_type_tag(names[0]))
    if config.TAGS_IN_DATA.get("cell_type", False):  # The data already shows them.
        return rules

    listed = ", ".join(cell_type_tag(name) for name in names)
    return f"{rules}\nTipos celulares de estos datos, escritos como debes escribirlos: {listed}.\n"


# The last thing the model reads in every task: small models forget the first rules.
NAMES_REMINDER = (
    "Recuerda: escribe las rutas, genes y tipos celulares idénticos a los datos, y "
    "cada uno entre sus etiquetas (<pw>, <g>, <c>), con apertura y cierre. "
    "Fíjate especialmente en siempre etiquetar los tipos celulares."
)


# For the answers with several sections: each starts with its marker, alone in a line.
def _marker_format(for_correction: bool = False) -> str:
    body = "<texto de la sección o vacío si no se reescribe>" if for_correction else "<texto de la sección>"
    lines = "\n".join(f"{marker(section)}\n{body}" for section in MARKED_SECTIONS)
    return (
        "Formato de la respuesta: texto en Markdown, no JSON. Cada sección empieza con su marcador, "
        "solo en una línea, en este orden exacto:\n"
        f"{lines}\n"
        "Escribe los cuatro marcadores, cada uno una sola vez y exactamente como aparecen. "
        "Los marcadores no son títulos: no escribas ningún otro título principal de sección. "
        "No escribas nada antes del primer marcador."
    )


SECTION_TASKS: dict[Section, str] = {
    "similarities": (
        "Escribe el contenido de \"Similitudes\" (sin título). Empieza con un párrafo breve "
        "que cite solo las 2-4 parejas de tipos celulares con mayor o menor similitud. "
        "Presenta a continuación las rutas con el mismo sentido, agrupadas por sentido y cantidad de tipos. "
        "Menciona todas las rutas."
    ),
    "differences": (
        "Escribe el contenido de \"Diferencias\" (sin título) en prosa con subtítulos H3: "
        "describe las rutas con sentido opuesto o mezclado —agrupando las que compartan "
        "los mismos tipos enriquecidos y suprimidos— y las rutas específicas agrupadas por tipo celular y sentido. "
        "Menciona todas las rutas y no incluyas cifras de NES."
    ),
    "common_genes": (
        "Escribe el contenido de \"Genes comunes\" (sin el título principal de la sección) "
        "en prosa, organizado en dos subsecciones H3: "
        "«### Resumen de rutas y genes comunes» y «### Genes recurrentes» (omite una subsección "
        "solo si no hay datos para ella). Redacta cada una en párrafos breves de 2-3 frases separados "
        "por una línea en blanco, ajustados al volumen de datos. "
        "En la primera, agrupa las rutas según sus genes compartidos o temática (máx. 3 genes por ruta). "
        "En la segunda, menciona todos los genes recurrentes con su número exacto de rutas y tipos "
        "celulares (máx. 2 rutas de ejemplo por gen; agrupa los que coincidan en cifras). "
        "Asigna cada ruta solo a su tipo celular exacto: nunca escribas «ruta A y ruta B en tipo 1 y tipo 2» "
        "si el gen no aparece en ambas rutas en ambos tipos."
    ),
    "summary": (
        "Escribe el contenido de la sección \"Resumen\" (sin título): 80 a 120 palabras con lo más destacado, "
        "coherente con las demás secciones. Resalta patrones globales (grupos de tipos celulares similares, "
        "genes o rutas más frecuentes), sin extrapolar conclusiones biológicas o médicas. "
        "No enumeres todas las rutas."
    ),
}

JUDGE_RULES = """\
Revisas una explicación de resultados GSEA comparándola con los datos. Solo los datos son válidos.
En los genes recurrentes, las rutas se citan con un alias entre corchetes (por ejemplo "[P3]") definido en la línea "Alias de rutas". La explicación usa siempre los nombres completos. En "message" escribe siempre el nombre completo de la ruta, nunca el alias.
Los datos omiten intencionadamente las cifras de NES (y p-valores), ya que se verifican aparte por código: NO marques como error la presencia, ausencia ni el valor exacto de cifras de NES.
Busca:
- groundedness: afirmaciones que los datos no respaldan (ignora los valores numéricos de NES).
- consistency: afirmaciones que se contradicen entre sí o con el resto del texto; redacción incorrecta o artefactos de formato en el texto.
- completeness: datos relevantes que faltan (ten en cuenta que el resumen es selectivo, que las cifras de NES son opcionales y no deben repetirse, y que en genes comunes se limitan los ejemplos por gen o ruta).
Gravedad:
- critical: invenciones de datos, rutas, células o genes (sin contar cifras de NES); dirección del enriquecimiento invertida; genes asociados a otra ruta o tipo celular.
- serious: activación, inhibición, causas o conclusiones no respaldadas; contradicciones; ambigüedades en la asociación entre genes, rutas y tipos celulares.
- minor: imprecisiones, repeticiones, errores de redacción u omisiones secundarias.
Indica la sección afectada: summary (Resumen), similarities (Similitudes), differences (Diferencias) o common_genes (Genes comunes).
Indica el fragmento de texto en el que está el error. Debes copiarlo literalmente sin interrupciones ni omisiones, idéntico al texto carácter por carácter. Dejar como nulo si el error es una omisión.
Si no hay problemas, devuelve una lista vacía."""


def section_messages(facts: Facts, section: Section) -> list[BaseMessage]:
    lines = describe_section(facts, section)
    words = BASE_WORDS + WORDS_PER_FACT * len(lines)

    return [
        SystemMessage(generator_rules(facts)),
        HumanMessage(
            f"{SECTION_TASKS[section]}\nExtensión aproximada: {words} palabras.\n\n"
            f"Datos:\n{_join(lines)}\n\n{NAMES_REMINDER}"
        ),
    ]


def summary_messages(facts: Facts, written: dict[Section, str]) -> list[BaseMessage]:
    """The summary is written last and reads the other sections, so they agree."""

    other_sections = "\n\n".join(
        f"Sección {SECTION_TITLES[section]}:\n{body}" for section, body in written.items()
    )

    return [
        SystemMessage(generator_rules(facts)),
        HumanMessage(
            f"{SECTION_TASKS['summary']}\n\n"
            f"Datos generales:\n{_join(describe_section(facts, 'summary'))}\n\n"
            f"Secciones ya escritas:\n{other_sections}\n\n{NAMES_REMINDER}"
        ),
    ]


def full_messages(facts: Facts) -> list[BaseMessage]:
    """All four sections in a single prompt (for single_call providers)."""

    formatted_data = _all_data(facts)
    tasks = "\n".join(f"- {section}: {SECTION_TASKS[section]}" for section in MARKED_SECTIONS)

    return [
        SystemMessage(generator_rules(facts)),
        HumanMessage(
            "Genera las cuatro secciones de la explicación.\n\n"
            f"Instrucciones por sección:\n{tasks}\n\n"
            f"{_marker_format(for_correction=False)}\n\n"
            f"Datos:\n{formatted_data}\n\n{NAMES_REMINDER}"
        ),
    ]


DATA_TITLES: dict[Section, str] = {
    "summary": "Resumen (datos generales)",
    "similarities": "Similitudes",
    "differences": "Diferencias",
    "common_genes": "Genes comunes",
}
SEVERITY_ORDER = {"critical": 0, "serious": 1, "minor": 2}
SEVERITY_NAMES = {"critical": "crítico", "serious": "grave", "minor": "menor"}


def correction_messages(
    facts: Facts, written: dict[Section, str], errors: list[ExplanationError]
) -> list[BaseMessage]:
    """The data, the explanation and its errors. Only the sections with errors are rewritten."""

    blocking = [error for error in errors if error.severity != "minor"]
    # The overall coverage error has no section: it comes from the omissions of every severity,
    # so the sections of all of them are rewritten. Without any section, everything is.
    to_fix = {error.section for error in blocking if error.section}
    if any(error.section is None for error in blocking):
        to_fix |= {error.section for error in errors if error.check == "omission" and error.section}
    sections_to_fix = [s for s in SECTION_TITLES if s in to_fix or not to_fix]

    # Full generated text so the model has context (especially to decide on summary),
    # but only the raw data and errors for the sections it actually needs to rewrite.
    data_sections = {*sections_to_fix, "summary"}  # summary data is only 3 short lines

    explanation = "\n\n".join(
        f"{marker(section)}\n{written[section]}"
        for section in MARKED_SECTIONS
        if written.get(section)
    )
    data = "\n\n".join(
        f"### {title}\n{_join(lines) if lines else 'Sin datos.'}"
        for section, title in DATA_TITLES.items()
        if section in data_sections
        for lines in [describe_section(facts, section)]
    )
    own_errors = [e for e in errors if e.section is None or e.section in sections_to_fix]
    
    error_lines = "\n".join(
        _describe_error(error)
        for error in sorted(own_errors, key=lambda error: SEVERITY_ORDER[error.severity])
    )
    names = ", ".join(f"{SECTION_TITLES[s]} ({marker(s)})" for s in sections_to_fix)

    return [
        SystemMessage(generator_rules(facts)),
        HumanMessage(
            "Una revisión encontró errores en la explicación. Corrígelos usando únicamente los datos.\n"
            f"- Secciones con errores críticos o graves, que debes reescribir: {names}.\n"
            "- Escribe SIEMPRE los cuatro marcadores. "
            "Para toda sección que no reescribas, escribe su marcador sin contenido debajo; "
            "nunca omitas un marcador.\n"
            "- Excepción: si el resumen (summary) ya no coincide con las secciones corregidas, "
            "reescríbelo; si sigue siendo correcto, deja vacío el marcador de summary. Evita "
            "modificarlo de forma innecesaria.\n"
            "- Al reescribir una sección, escribe solo su contenido, sin título, "
            "mantén lo que ya es correcto y corrige también sus errores menores.\n\n"
            f"{_marker_format(for_correction=True)}\n\n"
            f"Datos:\n{data}\n\n"
            f"Explicación actual (cada sección tras su marcador):\n{explanation}\n\n"
            f"Errores:\n{error_lines}\n\n"
            "Al corregir, escribe todas las rutas, genes y tipos celulares entre sus etiquetas, también en el texto que conserves. "
            f"{NAMES_REMINDER}"
        ),
    ]


def _describe_error(error: ExplanationError) -> str:
    where = f" en {error.section}" if error.section else ""
    quote = f' Fragmento: "{error.excerpt}"' if error.excerpt else ""
    return f"- [{SEVERITY_NAMES[error.severity]}]{where}: {error.message}{quote}"


def _all_data(facts: Facts) -> str:
    data_blocks = [
        ("Resumen (datos generales)", describe_section(facts, "summary")),
        ("Similitudes", describe_section(facts, "similarities")),
        ("Diferencias", describe_section(facts, "differences")),
        ("Genes comunes", describe_section(facts, "common_genes")),
    ]
    return "\n\n".join(
        f"### {title}\n{_join(lines) if lines else 'Sin datos.'}" for title, lines in data_blocks
    )


def judge_messages(facts: Facts, text: str) -> list[BaseMessage]:
    lines = describe_for_judge(facts)
    pathways = KnownNames.from_facts(facts).pathways

    def plain(value: str) -> str:
        # The judge reads plain text: the tags and the collection prefix (HALLMARK_) are for the code.
        # It quotes what it reads, so locate_excerpt ignores the prefixes when it looks for a quote.
        return strip_collection_prefixes(value, pathways)

    return [
        SystemMessage(JUDGE_RULES),
        HumanMessage(f"Datos:\n{plain(_join(lines))}\n\nExplicación:\n{plain(strip_tags(text))}"),
    ]


def _join(lines: list[str]) -> str:
    """The facts as the prompts show them: with the tags of the kinds that config.TAGS_IN_DATA turns on.

    Only the facts. The text that the models wrote always keeps its tags.
    """

    untagged = [kind for kind in KINDS if not config.TAGS_IN_DATA.get(kind, False)]
    return strip_tags("\n".join(lines), untagged)