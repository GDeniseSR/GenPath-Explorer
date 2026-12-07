"""Matches the errors that the verifier reported with the errors that the dataset put in the text.

One-to-one, as the spec says (section 6). A pair is possible when:
- the section is the same;
- the predicted check is one of the expected `accepted_checks`;
- if both have an excerpt, they overlap (tags ignored), compared with the expected excerpt and its diff_hunk;
- for an omission of named things (no excerpt, with targets), a target name appears in the message.
Among the possible assignments the one with most pairs wins, and then the best pairs (see SCORE_*).
"""

import math
import re
from dataclasses import dataclass

from evaluations.judge_eval.build_dataset.models import DatasetError
from evaluations.judge_eval.build_dataset.textutil import find_spans, squeeze
from src.api.models.explanation_models import ExplanationError
from src.explanation.sections import Section
from src.explanation.tags import ID_SHAPED_PATTERN, strip_tags
from src.pathway_names import COLLECTION_PREFIX_PATTERN

# How good a possible pair is. Used to choose between assignments, never to reject a pair.
SCORE_OVERLAP = 3  # The excerpts overlap: the finding points at the error.
SCORE_NAMED = 2  # An omission whose message names the omitted thing.
SCORE_LOOSE = 1  # Right section and check, but one side has no excerpt to compare.
PAIR_BASE = 10  # More pairs always beat a better score.
MAX_SEARCH_SPACE = 200_000  # Above this the assignment is greedy.

BLOCKING = ("critical", "serious")


def plain(text: str) -> str:
    """The text as a reader sees it, to compare quotes: no tags, one space, no case."""

    return squeeze(strip_tags(text)).casefold()


# Something that is an id and not a readable name: HALLMARK_X, or E2F_TARGETS without its prefix.
ID_LIKE_PATTERN = re.compile(r"(?<![\w-])[A-Z0-9]+(?:_[A-Z0-9]+)+(?![\w-])")


def mentions(name: str, message: str) -> bool:
    """The name (a pathway id, a gene) is in the message.

    The judge reads the ids without their collection prefix, so both forms count. An id counts only as a whole
    name ("E2F_TARGETS" is not in "E2F_TARGETS_V2"). If the message has no ids at all (the judge may write
    "E2F targets"), the readable name is looked for instead.
    """

    for form in {name, COLLECTION_PREFIX_PATTERN.sub("", name)}:
        if re.search(rf"(?<![\w-]){re.escape(form)}(?![\w-])", message):
            return True
    if ID_SHAPED_PATTERN.search(message) or ID_LIKE_PATTERN.search(message):
        return False

    def key(value: str) -> str:
        return " ".join(re.sub(r"[\W_]+", " ", value).casefold().split())

    target = key(message)
    variants = {key(name), key(COLLECTION_PREFIX_PATTERN.sub("", name))} - {""}
    return any(re.search(rf"(?<!\w){re.escape(variant)}(?!\w)", target) for variant in variants)


def excerpts_overlap(section_text: str, expected: DatasetError, predicted_excerpt: str) -> bool:
    """The predicted quote is in the text where the error is: inside or across its excerpt or its changed sentences."""

    haystack = plain(section_text)
    quote = plain(predicted_excerpt)
    if not quote:
        return False

    quote_spans = find_spans(haystack, quote)
    anchors = [expected.excerpt or "", *expected.diff_hunk.splitlines()]
    for anchor in filter(None, (plain(a) for a in anchors)):
        for start, end in find_spans(haystack, anchor):
            if any(q_start < end and start < q_end for q_start, q_end in quote_spans):
                return True
        if not quote_spans and (quote in anchor or anchor in quote):  # The quote is not in this text as written.
            return True
    return False


def pair_score(sections: dict[Section, str], expected: DatasetError, predicted: ExplanationError) -> int:
    """0 if they cannot be the same error, otherwise how good the pair is."""

    if predicted.section != expected.section or predicted.check not in expected.accepted_checks:
        return 0
    if expected.excerpt is not None and predicted.excerpt is not None:
        text = sections.get(expected.section) if expected.section else None  # type: ignore[arg-type]
        return SCORE_OVERLAP if text is not None and excerpts_overlap(text, expected, predicted.excerpt) else 0
    # A coverage error has no section and no single name: section and check are all there is.
    if expected.excerpt is None and expected.targets and expected.section is not None:
        return SCORE_NAMED if any(mentions(target.name, predicted.message) for target in expected.targets) else 0
    return SCORE_LOOSE


@dataclass(frozen=True)
class Matching:
    pairs: dict[int, int]  # expected index -> predicted index
    scores: dict[int, int]  # expected index -> score of its pair
    extra: list[int]  # predicted indexes without an expected error

    def predicted_for(self, expected_index: int) -> int | None:
        return self.pairs.get(expected_index)


def match_errors(
    sections: dict[Section, str], expected: list[DatasetError], predicted: list[ExplanationError]
) -> Matching:
    table = [[pair_score(sections, e, p) for p in predicted] for e in expected]
    candidates = [[j for j, score in enumerate(row) if score] for row in table]

    space = math.prod(len(c) + 1 for c in candidates) if candidates else 1
    if space <= MAX_SEARCH_SPACE:
        chosen = _best_assignment(table, candidates)
    else:
        chosen = _greedy_assignment(table)

    pairs = dict(chosen)
    matched = set(pairs.values())
    return Matching(
        pairs=pairs,
        scores={i: table[i][j] for i, j in pairs.items()},
        extra=[j for j in range(len(predicted)) if j not in matched],
    )


def _best_assignment(table: list[list[int]], candidates: list[list[int]]) -> list[tuple[int, int]]:
    best_value, best_pairs = -1, []

    def search(i: int, used: frozenset[int], value: int, pairs: list[tuple[int, int]]) -> None:
        nonlocal best_value, best_pairs
        if i == len(table):
            if value > best_value:
                best_value, best_pairs = value, pairs
            return
        search(i + 1, used, value, pairs)
        for j in candidates[i]:
            if j not in used:
                search(i + 1, used | {j}, value + PAIR_BASE + table[i][j], [*pairs, (i, j)])

    search(0, frozenset(), 0, [])
    return best_pairs


def _greedy_assignment(table: list[list[int]]) -> list[tuple[int, int]]:
    edges = sorted(
        ((score, i, j) for i, row in enumerate(table) for j, score in enumerate(row) if score), reverse=True
    )
    used_expected: set[int] = set()
    used_predicted: set[int] = set()
    pairs = []
    for _, i, j in edges:
        if i not in used_expected and j not in used_predicted:
            used_expected.add(i)
            used_predicted.add(j)
            pairs.append((i, j))
    return pairs


# ------------------------------------------------------------------ the two views of a hit


def strict_hit(expected: DatasetError, predicted: ExplanationError) -> bool:
    """Found, with the severity that the error has."""

    return predicted.severity == expected.severity


def blocking_hit(expected: DatasetError, predicted: ExplanationError) -> bool:
    """Found, and reported as something that blocks (critical or serious) when the error blocks.
    A minor error counts with any severity."""

    return expected.severity == "minor" or predicted.severity in BLOCKING


# ------------------------------------------------------------------ statistics


def wilson(successes: float, total: int, z: float = 1.96) -> tuple[float, float] | None:
    """95 % Wilson interval of a proportion. successes may be fractional (the mean of per-error rates)."""

    if total <= 0:
        return None
    p = successes / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return max(0.0, center - half), min(1.0, center + half)
