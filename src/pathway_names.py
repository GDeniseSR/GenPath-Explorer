"""Readable pathway names for the final text. The frontend does the same in its `pretty`.

`prettify_pathways` is used only by finalize, after the checks, the judge and the corrections: all of
them work with the raw ids (HALLMARK_IL6_JAK_STAT3_SIGNALING), which are the names in the facts.
The judge is the exception in what it *reads*: `strip_collection_prefixes` shows it IL6_JAK_STAT3_SIGNALING.
"""

import re
from collections import Counter
from collections.abc import Iterable

COLLECTION_PREFIXES = "HALLMARK|KEGG|REACTOME|GOBP|GOCC|GOMF|WP|BIOCARTA|PID"
COLLECTION_PREFIX_PATTERN = re.compile(rf"^(?:{COLLECTION_PREFIXES})_")

# Keep in sync with TOK in the frontend.
TOKENS = {
    "tnfa": "TNFA", "nfkb": "NFKB", "il2": "IL2", "il6": "IL6", "stat5": "STAT5", "stat3": "STAT3",
    "jak": "JAK", "myc": "MYC", "v1": "V1", "v2": "V2", "uv": "UV", "dn": "DN", "kras": "KRAS",
    "up": "UP", "pi3k": "PI3K", "akt": "AKT", "mtor": "mTOR", "mtorc1": "mTORC1", "p53": "p53",
    "dna": "DNA", "e2f": "E2F", "g2m": "G2M", "tgf": "TGF", "wnt": "WNT",
}


def pretty_pathway(pathway_id: str) -> str:
    """HALLMARK_INTERFERON_ALPHA_RESPONSE -> "Interferon alpha response"."""

    words = COLLECTION_PREFIX_PATTERN.sub("", str(pathway_id)).lower().split("_")

    return " ".join(
        TOKENS.get(word) or (word[:1].upper() + word[1:] if position == 0 else word)
        for position, word in enumerate(words)
    )


def prettify_pathways(text: str, pathway_ids: Iterable[str]) -> str:
    """The text with each of the given ids replaced by its readable name.

    Only the exact ids are replaced, and not when they are part of a longer name. The
    longest go first, so an id that contains another one is not broken.
    """

    ids = sorted(set(pathway_ids), key=len, reverse=True)
    if not ids:  # An empty alternation would match everywhere.
        return text

    # The same limits as the checks (checks._name_pattern): "_" is already part of \w.
    pattern = re.compile(rf"(?<![\w-])(?:{'|'.join(re.escape(id_) for id_ in ids)})(?![\w-])")

    return pattern.sub(lambda match: pretty_pathway(match.group()), text)


def strip_collection_prefixes(text: str, pathway_ids: Iterable[str]) -> str:
    """The text with the collection prefix removed from each of the given ids (HALLMARK_E2F_TARGETS -> E2F_TARGETS).

    Only the exact ids are changed, with the same limits as prettify_pathways. If two ids would become the
    same name (HALLMARK_X and KEGG_X), both keep their prefix: the reader could not tell them apart.
    """

    short = {id_: COLLECTION_PREFIX_PATTERN.sub("", id_) for id_ in set(pathway_ids)}
    counts = Counter(short.values())
    short = {id_: name for id_, name in short.items() if name != id_ and counts[name] == 1}
    if not short:
        return text

    ids = sorted(short, key=len, reverse=True)
    pattern = re.compile(rf"(?<![\w-])(?:{'|'.join(re.escape(id_) for id_ in ids)})(?![\w-])")

    return pattern.sub(lambda match: short[match.group()], text)


def restore_collection_prefixes(text: str, pathway_ids: Iterable[str]) -> str:
    """The inverse of strip_collection_prefixes, for what the judge wrote about the names it read.

    Its messages talk about E2F_TARGETS, but the generator and the interface know HALLMARK_E2F_TARGETS.
    Only the names that strip_collection_prefixes changed (the unambiguous ones) are restored, and
    a name that already has its prefix is left alone.
    """

    short = {id_: COLLECTION_PREFIX_PATTERN.sub("", id_) for id_ in set(pathway_ids)}
    counts = Counter(short.values())
    full = {name: id_ for id_, name in short.items() if name != id_ and counts[name] == 1}
    if not full:
        return text

    names = sorted(full, key=len, reverse=True)
    pattern = re.compile(rf"(?<![\w-])(?:{'|'.join(re.escape(n) for n in names)})(?![\w-])")

    return pattern.sub(lambda match: full[match.group()], text)