"""The messages sent to the models."""

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from src.api.models.explanation_models import ExplanationError
from src.explanation.sections import (
    MARKED_SECTIONS,
    SECTION_TITLES,
    Section,
    describe_for_judge,
    describe_section,
    marker,
)
from src.explanation.facts import Facts

BASE_WORDS = 40
WORDS_PER_FACT = 10

GENERATOR_RULES = """\
Explicas en español los resultados de un análisis GSEA. Usa únicamente los datos recibidos.

1. Escribe los nombres de rutas, genes y tipos celulares exactamente como aparecen. No elimines ningun prefijo o caracter. Por ejemplo, mantener: HALLMARK_IL6_JAK_STAT3_SIGNALING.
2. Expresa la dirección solo con "enriquecida" o "suprimida".
3. Copia las cifras tal como aparecen, con coma decimal. No calcules cifras nuevas.
4. No atribuyas causas, activación, inhibición ni conclusiones biológicas.
5. Utiliza formato markdown.
6. No escribas los títulos de las secciones ("Resumen", "Similitudes", "Diferencias", "Genes comunes"): los añade el sistema. Escribe los marcadores sólo si se piden explícitamente. Empieza directamente con el contenido.
7. Escribe párrafos breves. Si usas subtítulos, empiézalos en H3 (###) o más pequeños; nunca uses títulos H1 ni H2. Utiliza listas con guiones en lugar de listas numeradas.
8. Agrupa las rutas por sentido, amplitud (número de tipos celulares) y tipo celular en lugar de enumerarlas una a una con su NES y p-valor repetidos; incluye cifras de NES solo cuando aporten contexto.
9. Evita repetir información redundante.
"""

# For the answers with several sections: each starts with its marker, alone in a line.
MARKER_FORMAT = (
    "Formato de la respuesta: texto plano, no JSON. Cada sección empieza con su marcador, "
    "solo en una línea, en este orden:\n"
    + "\n".join(f"{marker(section)}\n<texto de la sección>" for section in MARKED_SECTIONS)
    + "\nEscribe los cuatro marcadores, cada uno una sola vez y exactamente como aparecen. "
    "Los marcadores no son títulos: no escribas ningún otro título de sección. "
    "No escribas nada antes del primer marcador."
)

SECTION_TASKS: dict[Section, str] = {
    "similarities": (
        "Escribe el contenido de la sección \"Similitudes\" (sin título): parecido entre tipos celulares y rutas con el mismo "
        "sentido, agrupadas por sentido, amplitud y tipos celulares. Menciona todas las rutas."
    ),
    "differences": (
        "Escribe el contenido de la sección \"Diferencias\" (sin título): rutas con sentido opuesto o mezclado (indicando en "
        "qué tipos está enriquecida y en cuáles suprimida) y rutas específicas agrupadas por "
        "tipo celular y sentido. Menciona todas las rutas."
    ),
    "common_genes": (
        "Escribe el contenido de la sección \"Genes comunes\" (sin título), de forma breve. Menciona todos los genes recurrentes "
        "con su número de rutas y tipos celulares; puedes agrupar los que coincidan. No copies las "
        "listas de los datos: cita como máximo dos rutas por gen recurrente y tres genes por ruta. "
        "Un gen solo pertenece a las rutas y tipos celulares con los que aparece en los datos."
    ),
}

JUDGE_RULES = """\
Revisas una explicación de resultados GSEA comparándola con los datos. Solo los datos son válidos.
Las cifras exactas de NES y p-valores ya se validan por código, no marques como errores de groundness o consistency valores numéricos de NES o significancia.
Busca:
- groundedness: afirmaciones que los datos no respaldan.
- consistency: afirmaciones que se contradicen entre sí o con los datos.
- completeness: datos relevantes que faltan.
Gravedad:
- critical: invenciones, dirección del enriquecimiento invertida, genes asociados a otra ruta.
- serious: activación, inhibición, causas o conclusiones no respaldadas; contradicciones.
- minor: imprecisiones, repeticiones u omisiones secundarias.
Indica la sección afectada: summary (Resumen), similarities (Similitudes), differences (Diferencias) o common_genes (Genes comunes).
Si no hay problemas, devuelve una lista vacía."""


def section_messages(facts: Facts, section: Section) -> list[BaseMessage]:
    lines = describe_section(facts, section)
    words = BASE_WORDS + WORDS_PER_FACT * len(lines)

    return [
        SystemMessage(GENERATOR_RULES),
        HumanMessage(
            f"{SECTION_TASKS[section]}\nExtensión aproximada: {words} palabras.\n\n"
            f"Datos:\n{_join(lines)}"
        ),
    ]


def summary_messages(facts: Facts, written: dict[Section, str]) -> list[BaseMessage]:
    """The summary is written last and reads the other sections, so they agree."""

    other_sections = "\n\n".join(
        f"Sección {SECTION_TITLES[section]}:\n{body}" for section, body in written.items()
    )

    return [
        SystemMessage(GENERATOR_RULES),
        HumanMessage(
            "Escribe el contenido de la sección \"Resumen\" (sin título): 80 a 120 palabras, con lo más destacado. "
            "No enumeres todas las rutas.\n\n"
            f"Datos generales:\n{_join(describe_section(facts, 'summary'))}\n\n"
            f"Secciones ya escritas:\n{other_sections}"
        ),
    ]


def full_messages(facts: Facts) -> list[BaseMessage]:
    """All four sections in a single prompt (for single_call providers)."""

    formatted_data = _all_data(facts)

    tasks = "\n".join([
        f"- similarities: {SECTION_TASKS['similarities']}",
        f"- differences: {SECTION_TASKS['differences']}",
        f"- common_genes: {SECTION_TASKS['common_genes']}",
        "- summary: Escribe el contenido de la sección \"Resumen\" (sin título): 80 a 120 palabras con lo más destacado, coherente con las demás secciones. No enumeres todas las rutas.",
    ])

    return [
        SystemMessage(GENERATOR_RULES),
        HumanMessage(
            "Genera las cuatro secciones de la explicación.\n\n"
            f"Instrucciones por sección:\n{tasks}\n\n"
            f"{MARKER_FORMAT}\n\n"
            f"Datos:\n{formatted_data}"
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

    # Only what the correction needs: the limits of some providers count the input tokens.
    # The summary is always shown, because it is the one the model decides on.
    shown = list(SECTION_TITLES.keys())
    # In the same format as the answer. The bodies have no titles: the system adds them.
    explanation = "\n\n".join(
        f"{marker(section)}\n{written[section]}"
        for section in MARKED_SECTIONS
        if section in shown and written.get(section)
    )
    data = "\n\n".join(
        f"### {title}\n{_join(lines) if lines else 'Sin datos.'}"
        for section, title in DATA_TITLES.items()
        if section in shown
        for lines in [describe_section(facts, section)]
    )
    own_errors = [e for e in errors if e.section is None or e.section in shown]
    error_lines = "\n".join(
        _describe_error(error)
        for error in sorted(own_errors, key=lambda error: SEVERITY_ORDER[error.severity])
    )
    names = ", ".join(sections_to_fix)

    return [
        SystemMessage(GENERATOR_RULES),
        HumanMessage(
            "Una revisión encontró errores en la explicación. Corrígelos usando únicamente los datos.\n"
            f"- Secciones con errores críticos o graves, que debes reescribir: {names}.\n"
            "- Escribe SIEMPRE los cuatro marcadores. "
            "Para toda sección que no reescribas, escribe su marcador sin contenido debajo; "
            "nunca omitas un marcador.\n"
            "- Las secciones que no se muestran no se reescriben: deja su marcador vacío.\n"
            "- Excepción: si el resumen (summary) ya no coincide con las secciones corregidas, "
            "reescríbelo; si sigue siendo correcto, deja vacío el marcador de summary. Evita "
            "modificarlo de forma innecesaria.\n"
            "- Al reescribir una sección, escribe solo su contenido, sin título, "
            "mantén lo que ya es correcto y corrige también sus errores menores.\n\n"
            f"{MARKER_FORMAT}\n\n"
            f"Datos:\n{data}\n\n"
            f"Explicación actual (cada sección tras su marcador):\n{explanation}\n\n"
            f"Errores:\n{error_lines}"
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

    return [
        SystemMessage(JUDGE_RULES),
        HumanMessage(f"Datos:\n{_join(lines)}\n\nExplicación:\n{text}"),
    ]


def _join(lines: list[str]) -> str:
    return "\n".join(lines)
