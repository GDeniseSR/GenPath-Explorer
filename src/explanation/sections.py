"""The sections of an explanation and everything about them that is written by code."""

from collections import Counter
from typing import Literal

from src.facts import Facts, PathwayFacts

Section = Literal["summary", "similarities", "differences", "common_genes"]

SECTION_HEADINGS: dict[Section, str] = {
    "summary": "RESUMEN",
    "similarities": "SIMILITUDES",
    "differences": "DIFERENCIAS",
    "common_genes": "GENES COMUNES",
}

PATTERN_NAMES = {
    "same": "mismo sentido",
    "opposite": "sentido opuesto",
    "mixed": "sentidos mezclados",
    "specific": "específica de un tipo",
}
DIRECTION_NAMES = {"enriched": "enriquecida", "suppressed": "suprimida"}
SIGNIFICANCE_NAMES = {"padj": "p ajustado", "qvalue": "q-valor", "pvalue": "p-valor"}
EMPTY_SECTION = "No hay datos para esta sección."


def format_number(value: float | None) -> str:
    """The values in the facts are already rounded. Only the decimal separator changes."""

    return "no calculable" if value is None else str(value).replace(".", ",")


def pattern_counts(facts: Facts) -> Counter[str]:
    return Counter(pathway["pattern"] for pathway in facts["pathways"])


def describe_section(facts: Facts, section: Section) -> list[str]:
    """The facts of a section as Spanish sentences.

    The model receives these sentences, and they replace its text when it
    cannot write the section.
    """

    match section:
        case "summary":
            return _describe_overview(facts)
        case "similarities":
            return _describe_similarity(facts) + _describe_pathways(facts, ("same",))
        case "differences":
            return _describe_pathways(facts, ("opposite", "mixed", "specific"))
        case "common_genes":
            return _describe_common_genes(facts) + _describe_recurring_genes(facts)


def complete_sections(facts: Facts, written: dict[Section, list[str]]) -> dict[Section, list[str]]:
    """All the sections in order. Those the model did not write are filled by code."""

    return {
        section: written.get(section) or describe_section(facts, section) or [EMPTY_SECTION]
        for section in SECTION_HEADINGS
    }


def render_text(facts: Facts, sections: dict[Section, list[str]]) -> str:
    blocks = []

    for section, items in sections.items():
        lines = items if section == "summary" else [f"- {item}" for item in items]
        blocks.append("\n".join([SECTION_HEADINGS[section], *lines]))

    blocks.append("\n".join(["LIMITACIONES", *(f"- {line}" for line in _limitations(facts))]))

    return "\n\n".join(blocks)


def _describe_overview(facts: Facts) -> list[str]:
    counts = pattern_counts(facts)
    cell_types = "; ".join(
        f"{cell_type['name']} ({cell_type['significant_pathways']} rutas significativas)"
        for cell_type in facts["cell_types"]
    )
    patterns = ". ".join(
        f"{name.capitalize()}: {counts[key]}" for key, name in PATTERN_NAMES.items()
    )

    return [
        f"Colección analizada: {facts['collection']}.",
        f"Tipos celulares comparados: {cell_types}.",
        f"Rutas descritas: {len(facts['pathways'])}. {patterns}.",
    ]


def _describe_similarity(facts: Facts) -> list[str]:
    return [
        f"{pair['cell_type_a']} y {pair['cell_type_b']}: "
        f"{pair['concordant_pathways']} rutas concordantes y {pair['opposite_pathways']} opuestas; "
        f"Jaccard con signo {format_number(pair['jaccard_signed'])}; "
        f"solapamiento con signo {format_number(pair['overlap_signed'])}."
        for pair in facts["similarity"]
    ]


def _describe_pathways(facts: Facts, patterns: tuple[str, ...]) -> list[str]:
    significance_names = {
        cell_type["name"]: SIGNIFICANCE_NAMES[cell_type["significance_source"]]
        for cell_type in facts["cell_types"]
    }

    def describe(pathway: PathwayFacts) -> str:
        results = "; ".join(
            f"{DIRECTION_NAMES[result['direction']]} en {result['name']} "
            f"(NES {format_number(result['nes'])}, "
            f"{significance_names[result['name']]} {format_number(result['significance'])})"
            for result in pathway["cell_types"]
        )
        return f"{pathway['pathway_id']} ({PATTERN_NAMES[pathway['pattern']]}): {results}."

    return [describe(pathway) for pathway in facts["pathways"] if pathway["pattern"] in patterns]


def _describe_common_genes(facts: Facts) -> list[str]:
    return [
        f"{pathway['pathway_id']}, genes comunes ({pathway['common_gene_count']}, "
        f"{pathway['pct_common_over_union']} % sobre la unión): "
        f"{', '.join(pathway['common_genes'])}."
        for pathway in facts["pathways"]
        if pathway["common_genes"]
    ]


def _describe_recurring_genes(facts: Facts) -> list[str]:
    def describe(gene: dict) -> str:
        places = "; ".join(
            f"en {cell_type}: {', '.join(pathways)}"
            for cell_type, pathways in gene["appears_in"].items()
        )
        return (
            f"{gene['gene']}: aparece en {gene['pathway_count']} rutas y "
            f"{gene['cell_type_count']} tipos celulares ({places})."
        )

    return [describe(gene) for gene in facts["recurring_genes"]]


def _limitations(facts: Facts) -> list[str]:
    filters = facts["filters"]
    limitations = [
        "El análisis es descriptivo: una asociación no implica causalidad.",
        "Los porcentajes de genes comunes no representan un test estadístico.",
    ]

    if filters["max_significance_value"] is not None:
        limitations.append(
            "Solo se consideran las rutas con significancia máxima "
            f"{format_number(filters['max_significance_value'])}."
        )

    if (
        filters["min_abs_enrichment_score"] > 0
        or filters["direction"] != "all"
        or filters["name_query"]
    ):
        limitations.append("Hay filtros adicionales activos que restringen las rutas analizadas.")

    nominal = [c["name"] for c in facts["cell_types"] if c["significance_source"] == "pvalue"]
    if nominal:
        limitations.append(
            f"En {', '.join(nominal)} se usa el p-valor nominal, "
            "que puede no estar corregido por tests múltiples."
        )

    omitted = facts["omitted"]
    if omitted["pathways"] or omitted["recurring_genes"]:
        limitations.append(
            f"Por extensión se han omitido {omitted['pathways']} rutas "
            f"y {omitted['recurring_genes']} genes recurrentes."
        )

    return limitations
