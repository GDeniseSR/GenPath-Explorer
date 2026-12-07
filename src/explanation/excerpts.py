"""Locating judge excerpts back in the tagged section text."""

import re
from difflib import SequenceMatcher

from src.explanation.tags import TAG_PATTERN, TAG_TOKEN_PATTERN
from src.pathway_names import COLLECTION_PREFIXES

MIN_FUZZY_EXCERPT_LENGTH = 20
FUZZY_EXCERPT_THRESHOLD = 0.85
MAX_ELLIPSIS_GAP = 150

MARKDOWN_FORMAT_PATTERN = re.compile(r"\*\*|__|`|(?<!\w)\*(?!\w)")
EDGE_ELLIPSIS_PATTERN = re.compile(r"^(?:\.{3,}|…)\s*|\s*(?:\.{3,}|…)$")
INNER_ELLIPSIS_PATTERN = re.compile(r"\s*(?:\.{3,}|…)\s*")
FUZZY_TOKEN_PATTERN = re.compile(r"[^\W_]+|[^\w\s]|_")


# HALLMARK_ in front of a name: not read by the judge, so not part of what it can quote.
COLLECTION_PREFIX_ANYWHERE = re.compile(rf"(?<![\w-])(?:{COLLECTION_PREFIXES})_")


def _flatten(text: str) -> tuple[str, list[int]]:
    """The text without tags, markdown marks and collection prefixes (the judge does not see them),
    with the whitespace collapsed.

    Also the position in the original text of each character of the result.
    """

    skipped = [False] * len(text)
    for pattern in (TAG_TOKEN_PATTERN, MARKDOWN_FORMAT_PATTERN, COLLECTION_PREFIX_ANYWHERE):
        for match in pattern.finditer(text):
            skipped[match.start():match.end()] = [True] * (match.end() - match.start())

    chars: list[str] = []
    positions: list[int] = []
    for index, char in enumerate(text):
        if skipped[index]:
            continue
        if char.isspace():
            if not chars or chars[-1] == " ":
                continue
            char = " "
        chars.append(char)
        positions.append(index)

    return "".join(chars), positions


def _slice_with_whole_tags(text: str, positions: list[int], start: int, end: int) -> str:
    first = positions[start]
    last = positions[end - 1] + 1

    # An edge inside a tag (the excerpt starts or ends in the name) takes the whole tag.
    for match in TAG_PATTERN.finditer(text):
        if match.start() < first < match.end():
            first = match.start()
        if match.start() < last < match.end():
            last = match.end()

    return text[first:last]


def _locate_with_ellipsis(text: str, haystack: str, positions: list[int], needle: str) -> tuple[int, int] | None:
    """Match 'part1 ... part2' in order within a bounded gap inside the same paragraph."""

    parts = [part.strip() for part in INNER_ELLIPSIS_PATTERN.split(needle) if part.strip()]
    if len(parts) < 2 or sum(len(part) for part in parts) < MIN_FUZZY_EXCERPT_LENGTH:
        return None

    first_pos = 0
    while (start := haystack.find(parts[0], first_pos)) >= 0:
        cursor = start + len(parts[0])
        matched = True

        for part in parts[1:]:
            next_start = haystack.find(part, cursor)
            if (
                next_start < 0
                or next_start - cursor > MAX_ELLIPSIS_GAP
                or "\n\n" in text[positions[cursor - 1] + 1 : positions[next_start]]
            ):
                matched = False
                break
            cursor = next_start + len(part)

        if matched:
            return start, cursor
        first_pos = start + 1

    return None


def _locate_fuzzy(haystack: str, needle: str) -> tuple[int, int] | None:
    """Best-matching contiguous slice of haystack for needle (semi-global token alignment)."""

    h_matches = list(FUZZY_TOKEN_PATTERN.finditer(haystack))
    n_matches = list(FUZZY_TOKEN_PATTERN.finditer(needle))
    if not h_matches or not n_matches:
        return None

    h_tokens = [m.group().casefold() for m in h_matches]
    n_tokens = [m.group().casefold() for m in n_matches]

    cols = len(h_tokens)
    costs = [0] * (cols + 1)
    starts = list(range(cols + 1))

    for n_tok in n_tokens:
        new_costs = [costs[0] + 1]
        new_starts = [starts[0]]
        for c, h_tok in enumerate(h_tokens, start=1):
            diag = (costs[c - 1] + (0 if n_tok == h_tok else 1), starts[c - 1])
            up = (costs[c] + 1, starts[c])
            left = (new_costs[c - 1] + 1, new_starts[c - 1])
            best_cost, best_start = min(
                (diag, up, left), key=lambda item: (item[0], c - item[1])
            )
            new_costs.append(best_cost)
            new_starts.append(best_start)
        costs, starts = new_costs, new_starts

    best_end = min(range(1, cols + 1), key=lambda c: (costs[c], c - starts[c]))
    best_start = starts[best_end]
    if best_start >= best_end:
        return None

    char_start = h_matches[best_start].start()
    char_end = h_matches[best_end - 1].end()
    ratio = SequenceMatcher(None, needle.casefold(), haystack[char_start:char_end].casefold()).ratio()

    if ratio < FUZZY_EXCERPT_THRESHOLD:
        return None

    return char_start, char_end


def locate_excerpt(text: str, excerpt: str, *, allow_fuzzy: bool = True) -> str | None:
    """The part of the tagged text that the excerpt quotes, tags included. None if it is not there.

    The judge reads the text without tags and quotes it that way, so the excerpt is found
    ignoring tags and markdown, and returned as it is in the text. Tries an exact match first,
    and when allow_fuzzy is True (and length >= MIN_FUZZY_EXCERPT_LENGTH), falls back to
    ellipsis matching and fuzzy substring alignment.
    """

    haystack, positions = _flatten(text)
    needle = EDGE_ELLIPSIS_PATTERN.sub("", _flatten(excerpt)[0].strip()).strip()
    if not needle:
        return None

    start = haystack.find(needle)
    if start >= 0:
        return _slice_with_whole_tags(text, positions, start, start + len(needle))

    if not allow_fuzzy:
        return None

    if (
        INNER_ELLIPSIS_PATTERN.search(needle)
        and
        (span := _locate_with_ellipsis(text, haystack, positions, needle)) is not None
    ):
        return _slice_with_whole_tags(text, positions, *span)


    if (
        len(needle) >= MIN_FUZZY_EXCERPT_LENGTH
        and
        (span := _locate_fuzzy(haystack, needle)) is not None
    ):
        return _slice_with_whole_tags(text, positions, *span)

    return None