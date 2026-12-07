"""The sections of an explanation and everything about them that is written by code."""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from typing import Literal, get_args

from src.explanation.config import MAX_PATHWAYS
from src.explanation.facts import Facts, PathwayFacts
from src.explanation.tags import (
    TAG_NAMES,
    cell_type_tag,
    gene_tag,
    pathway_tag,
    strip_tags,
)

Section = Literal["summary", "similarities", "differences", "common_genes"]

# The H2 title of each section. The models write bodies only: render_text adds these.
SECTION_TITLES: dict[Section, str] = {
    "summary": "Resumen",
    "similarities": "Similitudes",
    "differences": "Diferencias",
    "common_genes": "Genes comunes",
}

# The order of the sections in the answers of the models that write several at once.
MARKED_SECTIONS: tuple[Section, ...] = ("similarities", "differences", "common_genes", "summary")


def marker(section: Section) -> str:
    """The line that starts a section in the plain-text answers: [[similarities]]."""

    return f"[[{section}]]"


PATTERN_NAMES = {
    "same": "mismo sentido",
    "opposite": "sentido opuesto",
    "mixed": "sentidos mezclados",
    "specific": "específica de un tipo",
}
DIRECTION_NAMES = {"enriched": "enriquecida", "suppressed": "suprimida"}
EMPTY_SECTION = "No hay datos para esta sección."


def format_number(value: float | None) -> str:
    """The values in the facts are already rounded. Only the decimal separator changes."""

    return "no calculable" if value is None else str(value).replace(".", ",")


def pattern_counts(facts: Facts) -> Counter[str]:
    return Counter(pathway["pattern"] for pathway in facts["pathways"])


def describe_section(facts: Facts, section: Section) -> list[str]:
    """The facts of a section as Spanish sentences.

    The model receives these sentences, and they replace its text when it
    cannot write the section. Pathways, genes and cell types are tagged (see tags.py).
    """

    match section:
        case "summary":
            return _describe_overview(facts)
        case "similarities":
            return _describe_similarity(facts) + _describe_same_pathways(facts)
        case "differences":
            return _describe_difference_pathways(facts)
        case "common_genes":
            return _describe_common_genes(facts) + _describe_recurring_genes(facts)


PATHWAY_TAG_PATTERN = re.compile(rf"<{TAG_NAMES['pathway']}>([^<>\n]*)</{TAG_NAMES['pathway']}>")
PATHWAY_ALIAS_PATTERN = re.compile(r"\[P(\d+)\]")


def describe_for_judge(facts: Facts) -> list[str]:
    """Compact facts for the judge, without NES or p-values (verified by code) and without tags.

    The pathways keep their full names everywhere the judge checks associations (same direction,
    differences, common genes). Only the recurring genes, which repeat the same long names for
    every gene and cell type, cite them by alias ("[P3]"), defined once in a legend line just before.
    The aliases follow the order of facts["pathways"], so restore_pathway_aliases can turn them
    back into names. No fact is dropped: only the repetition of the long names.
    """

    aliases = {
        pathway["pathway_id"]: f"[P{index}]"
        for index, pathway in enumerate(facts["pathways"], start=1)
    }
    recurring = [_alias_pathways(line, aliases) for line in _describe_recurring_genes(facts)]

    # Only the pathways that the recurring genes mention need a definition.
    used = sorted(
        {int(match) for line in recurring for match in PATHWAY_ALIAS_PATTERN.findall(line)}
    )
    ids = [pathway["pathway_id"] for pathway in facts["pathways"]]
    legend = (
        [
            "Alias de rutas (usados solo en los genes recurrentes): "
            + "; ".join(f"[P{index}] = {strip_tags(pathway_tag(ids[index - 1]))}" for index in used)
            + "."
        ]
        if used
        else []
    )

    return [
        strip_tags(line)
        for line in (
            *_describe_overview(facts),
            *_describe_similarity(facts),
            *_describe_same_pathways(facts, include_stats=False),
            *_describe_difference_pathways(facts, include_stats=False),
            *_describe_common_genes(facts),
            *legend,
            *recurring,
        )
    ]


def _alias_pathways(line: str, aliases: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        return aliases.get(match.group(1), match.group(1))

    return PATHWAY_TAG_PATTERN.sub(replace, line)


def restore_pathway_aliases(text: str, pathway_ids: Iterable[str]) -> str:
    """Replaces the [P3] aliases that the judge may copy into its messages with the pathway ids.

    pathway_ids must be in the order of facts["pathways"]. An unknown alias is left as it is.
    """

    ids = list(pathway_ids)

    def replace(match: re.Match[str]) -> str:
        index = int(match.group(1))
        return ids[index - 1] if 1 <= index <= len(ids) else match.group(0)

    return PATHWAY_ALIAS_PATTERN.sub(replace, text)


def _fallback_text(facts: Facts, section: Section) -> str:
    lines = describe_section(facts, section)
    if not lines:
        return EMPTY_SECTION
    return "\n".join(line if section == "summary" else f"- {line}" for line in lines)


def complete_sections(facts: Facts, written: dict[Section, str]) -> dict[Section, str]:
    return {
        section: written.get(section) or _fallback_text(facts, section)
        for section in get_args(Section)
    }


def limitations_text(facts: Facts) -> str:
    return "\n".join(f"- {line}" for line in _limitations(facts))


def render_text(facts: Facts, sections: dict[Section, str], include_limitations: bool = True) -> str:
    """The final markdown. The section titles are added here: the bodies never have them."""

    blocks = [f"## {SECTION_TITLES[section]}\n{body.strip()}" for section, body in sections.items()]
    if include_limitations:
        blocks.append(f"## Limitaciones\n{limitations_text(facts)}")
    return "\n\n".join(blocks)


def _describe_overview(facts: Facts) -> list[str]:
    counts = pattern_counts(facts)
    cell_types = "; ".join(
        f"{cell_type_tag(cell_type['name'])} ({cell_type['significant_pathways']} rutas significativas)"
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
        f"{cell_type_tag(pair['cell_type_a'])} y {cell_type_tag(pair['cell_type_b'])}: "
        f"{pair['concordant_pathways']} rutas concordantes y {pair['opposite_pathways']} opuestas; "
        f"Jaccard con signo {format_number(pair['jaccard_signed'])}; "
        f"solapamiento con signo {format_number(pair['overlap_signed'])}."
        for pair in facts["similarity"]
    ]


def _describe_same_pathways(facts: Facts, *, include_stats: bool = True) -> list[str]:
    groups: dict[tuple[str, tuple[str, ...]], list[PathwayFacts]] = defaultdict(list)

    for pathway in facts["pathways"]:
        if pathway["pattern"] != "same":
            continue
        direction = pathway["cell_types"][0]["direction"]
        cell_types = tuple(entry["name"] for entry in pathway["cell_types"])
        groups[(direction, cell_types)].append(pathway)

    lines: list[str] = []
    for (direction, cell_types), group in groups.items():
        if include_stats:
            items = "; ".join(
                f"{pathway_tag(p['pathway_id'])} (NES {' / '.join(format_number(c['nes']) for c in p['cell_types'])})"
                for p in group
            )
        else:
            items = "; ".join(pathway_tag(p["pathway_id"]) for p in group)

        lines.append(
            f"Mismo sentido, {DIRECTION_NAMES[direction]} en {', '.join(cell_type_tag(c) for c in cell_types)} "
            f"({len(cell_types)} tipos): {items}."
        )

    return lines


def _describe_difference_pathways(facts: Facts, *, include_stats: bool = True) -> list[str]:
    lines: list[str] = []
    specific_groups: dict[tuple[str, str], list[PathwayFacts]] = defaultdict(list)

    for pathway in facts["pathways"]:
        pattern = pathway["pattern"]
        if pattern in ("opposite", "mixed"):
            enriched = [c for c in pathway["cell_types"] if c["direction"] == "enriched"]
            suppressed = [c for c in pathway["cell_types"] if c["direction"] == "suppressed"]
            parts: list[str] = []

            if enriched:
                names = (
                    ", ".join(f"{cell_type_tag(c['name'])} (NES {format_number(c['nes'])})" for c in enriched)
                    if include_stats
                    else ", ".join(cell_type_tag(c["name"]) for c in enriched)
                )
                parts.append(f"enriquecida en {names}")

            if suppressed:
                names = (
                    ", ".join(f"{cell_type_tag(c['name'])} (NES {format_number(c['nes'])})" for c in suppressed)
                    if include_stats
                    else ", ".join(cell_type_tag(c["name"]) for c in suppressed)
                )
                parts.append(f"suprimida en {names}")

            lines.append(
                f"{pathway_tag(pathway['pathway_id'])} ({PATTERN_NAMES[pattern]}): {'; '.join(parts)}."
            )
        elif pattern == "specific":
            entry = pathway["cell_types"][0]
            specific_groups[(entry["name"], entry["direction"])].append(pathway)

    for (cell_type, direction), group in specific_groups.items():
        items = (
            "; ".join(
                f"{pathway_tag(p['pathway_id'])} (NES {format_number(p['cell_types'][0]['nes'])})"
                for p in group
            )
            if include_stats
            else "; ".join(pathway_tag(p["pathway_id"]) for p in group)
        )
        lines.append(
            f"Específica de {cell_type_tag(cell_type)} ({DIRECTION_NAMES[direction]}): {items}."
        )

    return lines


def _describe_common_genes(facts: Facts) -> list[str]:
    return [
        f"{pathway_tag(pathway['pathway_id'])}, genes comunes ({pathway['common_gene_count']}, "
        f"{pathway['pct_common_over_union']} % sobre la unión): "
        f"{', '.join(gene_tag(gene) for gene in pathway['common_genes'])}."
        for pathway in facts["pathways"]
        if pathway["common_genes"]
    ]


def _describe_recurring_genes(facts: Facts) -> list[str]:
    def describe(gene: dict) -> str:
        places = "; ".join(
            f"en {cell_type_tag(cell_type)}: {', '.join(pathway_tag(p) for p in pathways)}"
            for cell_type, pathways in gene["appears_in"].items()
        )
        return (
            f"{gene_tag(gene['gene'])}: aparece en {gene['pathway_count']} rutas y "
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
            f"Solo se consideran hasta {MAX_PATHWAYS} rutas con significancia máxima "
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
            f"En {', '.join(cell_type_tag(name) for name in nominal)} se usa el p-valor nominal, "
            "que puede no estar corregido por tests múltiples."
        )

    omitted = facts["omitted"]
    if omitted["pathways"] or omitted["recurring_genes"]:
        limitations.append(
            f"Por extensión se han omitido {omitted['pathways']} rutas "
            f"y {omitted['recurring_genes']} genes recurrentes."
        )

    return limitations
