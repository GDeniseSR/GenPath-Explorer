"""General error groups: the fine-grained error types of the catalog, put into the families of mistakes that matter."""

GROUPS: dict[str, tuple[str, ...]] = {
    "Invented entity, tagged": ("tagged_unknown_pathway", "tagged_unknown_gene", "tagged_unknown_cell_type"),
    "Invented entity, untagged": ("untagged_unknown_pathway", "untagged_unknown_gene", "untagged_unknown_cell_type"),
    "Wrong numbers": ("fabricated_number", "swapped_summary_number", "swapped_nes", "swapped_significance"),
    "Wrong direction or relation": (
        "inverted_direction",
        "wrong_gene_pathway_link",
        "wrong_cell_type_link",
        "misrepresented_pathway_description",
        "fabricated_pattern_classification",
    ),
    "Unsupported claims": ("causal_biological_claim", "activation_inhibition_claim", "unsupported_functional_extrapolation"),
    "Overgeneralisation and contradiction": ("internal_contradiction", "false_universal_scope", "false_global_trend_or_comparison"),
    "Omitted entities": (
        "serious_pathway_omission",
        "top_gene_omission",
        "coverage_below_threshold",
        "specific_pathway_omission",
        "secondary_gene_omission",
    ),
    "Omitted details": ("partial_pathway_direction_omission", "secondary_stat_omission"),
    "Imprecision and style": ("imprecise_terminology", "redundancy_repetition", "misleading_qualitative_nuance"),
}

GROUP_OF = {error_type: group for group, types in GROUPS.items() for error_type in types}

