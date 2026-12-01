"""The messages sent to the models."""

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from src.explanation.sections import Section, describe_for_judge, describe_section
from src.facts import Facts

BASE_WORDS = 40
WORDS_PER_FACT = 10

GENERATOR_RULES = """\
Explicas en español los resultados de un análisis GSEA. Usa únicamente los datos recibidos.

1. Escribe los nombres de rutas, genes y tipos celulares exactamente como aparecen. No elimines ningun prefijo o caracter. Por ejemplo, mantener: HALLMARK_IL6_JAK_STAT3_SIGNALING.
2. Expresa la dirección solo con "enriquecida" o "suprimida".
3. Copia las cifras tal como aparecen, con coma decimal. No calcules cifras nuevas.
4. No atribuyas causas, activación, inhibición ni conclusiones biológicas.
5. Utiliza formato markdown.
6. Escribe el título de cada sección en título H2 ("Resumen", "Similitudes", "Diferencias" o "Genes comunes")
7. Escribe párrafos breves, con subtítulos H3 o más pequeños. Utiliza listas con guiones en lugar de listas numeradas.
8. Agrupa las rutas por sentido, amplitud (número de tipos celulares) y tipo celular en lugar de enumerarlas una a una con su NES y p-valor repetidos; incluye cifras de NES solo cuando aporten contexto.
9. Evita repetir información redundante.
"""

SECTION_TASKS: dict[Section, str] = {
    "similarities": (
        "Escribe la sección \"Similitudes\": parecido entre tipos celulares y rutas con el mismo "
        "sentido, agrupadas por sentido, amplitud y tipos celulares. Menciona todas las rutas."
    ),
    "differences": (
        "Escribe la sección \"Diferencias\": rutas con sentido opuesto o mezclado (indicando en "
        "qué tipos está enriquecida y en cuáles suprimida) y rutas específicas agrupadas por "
        "tipo celular y sentido. Menciona todas las rutas."
    ),
    "common_genes": (
        "Escribe la sección \"Genes comunes\", de forma breve. Menciona todos los genes recurrentes "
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
        f"{body}" for body in written.values()
    )

    return [
        SystemMessage(GENERATOR_RULES),
        HumanMessage(
            "Escribe un resumen de 80 a 120 palabras, con lo más destacado. "
            "No enumeres todas las rutas.\n\n"
            f"Datos generales:\n{_join(describe_section(facts, 'summary'))}\n\n"
            f"Secciones ya escritas:\n{other_sections}"
        ),
    ]


def full_messages(facts: Facts) -> list[BaseMessage]:
    """All four sections in a single prompt (for single_call providers)."""

    data_blocks = [
        ("Resumen (datos generales)", describe_section(facts, "summary")),
        ("Similitudes", describe_section(facts, "similarities")),
        ("Diferencias", describe_section(facts, "differences")),
        ("Genes comunes", describe_section(facts, "common_genes")),
    ]
    formatted_data = "\n\n".join(
        f"### {title}\n{_join(lines) if lines else 'Sin datos.'}"
        for title, lines in data_blocks
    )

    tasks = "\n".join([
        f"- similarities: {SECTION_TASKS['similarities']}",
        f"- differences: {SECTION_TASKS['differences']}",
        f"- common_genes: {SECTION_TASKS['common_genes']}",
        "- summary: Escribe un resumen de 80 a 120 palabras con lo más destacado, coherente con las demás secciones. No enumeres todas las rutas.",
    ])

    return [
        SystemMessage(GENERATOR_RULES),
        HumanMessage(
            "Genera las cuatro secciones de la explicación en el esquema estructurado.\n\n"
            f"Instrucciones por sección:\n{tasks}\n\n"
            f"Datos:\n{formatted_data}"
        ),
    ]


def judge_messages(facts: Facts, text: str) -> list[BaseMessage]:
    lines = describe_for_judge(facts)

    return [
        SystemMessage(JUDGE_RULES),
        HumanMessage(f"Datos:\n{_join(lines)}\n\nExplicación:\n{text}"),
    ]


def _join(lines: list[str]) -> str:
    return "\n".join(lines)
