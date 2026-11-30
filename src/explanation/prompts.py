"""The messages sent to the models."""

from typing import get_args

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from src.explanation.sections import Section, describe_section
from src.facts import Facts

BASE_WORDS = 40
WORDS_PER_FACT = 10

GENERATOR_RULES = """\
Explicas en español los resultados de un análisis GSEA. Usa únicamente los datos recibidos.\n
1. Escribe los nombres de rutas, genes y tipos celulares exactamente como aparecen.
2. Expresa la dirección solo con "enriquecida" o "suprimida".
3. Copia las cifras tal como aparecen, con coma decimal. No calcules cifras nuevas.
4. No atribuyas causas, activación, inhibición ni conclusiones biológicas.
5. Utiliza formato markdown.
6. Escribe el título de cada sección (H2).
7. Escribe párrafos breves, con subtítulos H3 o más pequeños. Utiliza listas con guiones en lugar de listas numeradas.
8. Evita repetir información redundante. 
"""

SECTION_TASKS: dict[Section, str] = {
    "similarities": (
        "Escribe la sección de similitudes: parecido entre tipos celulares y rutas con el mismo "
        "sentido. Menciona todas las rutas."
    ),
    "differences": (
        "Escribe la sección de diferencias: rutas con sentido opuesto o mezclado y rutas "
        "específicas. Menciona todas las rutas. Puedes agrupar las específicas por tipo celular."
    ),
    "common_genes": (
        "Escribe la sección de genes comunes, de forma breve. Menciona todos los genes recurrentes "
        "con su número de rutas y tipos celulares; puedes agrupar los que coincidan. No copies las "
        "listas de los datos: cita como máximo dos rutas por gen recurrente y tres genes por ruta. "
        "Un gen solo pertenece a las rutas y tipos celulares con los que aparece en los datos."
    ),
}

JUDGE_RULES = """\
Revisas una explicación de resultados GSEA comparándola con los datos. Solo los datos son válidos.
Busca:
- groundedness: afirmaciones que los datos no respaldan.
- consistency: afirmaciones que se contradicen entre sí o con los datos.
- completeness: datos relevantes que faltan.
Gravedad:
- critical: invenciones, dirección del enriquecimiento invertida, genes asociados a otra ruta.
- serious: activación, inhibición, causas o conclusiones no respaldadas; contradicciones.
- minor: imprecisiones, repeticiones u omisiones secundarias.
Indica la sección afectada: summary (RESUMEN), similarities (SIMILITUDES), differences (DIFERENCIAS) o common_genes (GENES COMUNES).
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


def judge_messages(facts: Facts, text: str) -> list[BaseMessage]:
    lines = [line for section in get_args(Section) for line in describe_section(facts, section)]

    return [
        SystemMessage(JUDGE_RULES),
        HumanMessage(f"Datos:\n{_join(lines)}\n\nExplicación:\n{text}"),
    ]


def _join(lines: list[str]) -> str:
    return "\n".join(lines)
