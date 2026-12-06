"""Text helpers: tags, sentence units, diffs and numbers, all built on the project's own patterns."""

import hashlib
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher

from src.explanation.checks import LIST_PREFIX_PATTERN, NUMBER_PATTERN
from src.explanation.sections import Section
from src.explanation.tags import TAG_PATTERN, TAG_TOKEN_PATTERN, TagKind, find_tags

# <pw id="HALLMARK_X">X</pw> (what the interface gets) -> <pw>HALLMARK_X</pw> (what the checks read).
DISPLAY_PATHWAY_PATTERN = re.compile(r'<pw id="([^"]*)">[^<]*</pw>')
# A sentence or a line: starts at a non-space and ends after . ! ? (followed by space) or at the line end.
UNIT_PATTERN = re.compile(r"\S[^\n]*?(?:(?<=[.!?])(?=\s|$)|$)", re.MULTILINE)
DIRECTION_PATTERN = re.compile(r"\b(enriquecid\w*|suprimid\w*)", re.IGNORECASE)


def display_to_raw(text: str) -> str:
    return DISPLAY_PATHWAY_PATTERN.sub(lambda match: f"<pw>{match.group(1)}</pw>", text)


def canon(text: str) -> str:
    """Trailing whitespace is not a change."""

    return "\n".join(line.rstrip() for line in text.strip().splitlines())


def squeeze(text: str) -> str:
    return " ".join(text.split())


def sections_sha(sections: dict[Section, str]) -> str:
    payload = "\n\x00".join(f"{name}\x01{canon(text)}" for name, text in sorted(sections.items()))
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


# ------------------------------------------------------------------ units and diffs


@dataclass(frozen=True)
class Unit:
    start: int
    end: int
    text: str

    @property
    def key(self) -> str:
        return squeeze(self.text)


@dataclass(frozen=True)
class Hunk:
    """A change between two texts: units of the old one replaced by units of the new one."""

    old: tuple[Unit, ...]
    new: tuple[Unit, ...]

    @property
    def old_text(self) -> str:
        return "\n".join(unit.text for unit in self.old)

    @property
    def new_text(self) -> str:
        return "\n".join(unit.text for unit in self.new)

    def overlaps(self, start: int, end: int) -> bool:
        """Whether a span of the new text touches a unit of this hunk."""

        return any(unit.start < end and start < unit.end for unit in self.new)


def split_units(text: str) -> list[Unit]:
    return [Unit(match.start(), match.end(), match.group()) for match in UNIT_PATTERN.finditer(text)]


def diff_units(old_text: str, new_text: str) -> list[Hunk]:
    old, new = split_units(old_text), split_units(new_text)
    matcher = SequenceMatcher(None, [u.key for u in old], [u.key for u in new], autojunk=False)
    return [
        Hunk(tuple(old[i1:i2]), tuple(new[j1:j2]))
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    ]


def revert_hunks(old_text: str, new_text: str, should_revert: Callable[[Hunk], bool]) -> tuple[str, list[Hunk]]:
    """new_text, with the changes that should_revert accepts put back as they were in old_text."""

    old, new = split_units(old_text), split_units(new_text)
    matcher = SequenceMatcher(None, [u.key for u in old], [u.key for u in new], autojunk=False)
    pieces: list[str] = []
    cursor = 0
    reverted: list[Hunk] = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        hunk = Hunk(tuple(old[i1:i2]), tuple(new[j1:j2]))
        if not should_revert(hunk):
            continue
        reverted.append(hunk)
        start = new[j1].start if j1 < j2 else (new[j1].start if j1 < len(new) else len(new_text))
        end = new[j2 - 1].end if j1 < j2 else start
        before = new_text[cursor:start]
        if i1 == i2:  # An inserted sentence is removed together with the space or line break before it.
            before = before.rstrip(" \t")
            if before.endswith("\n") and (end >= len(new_text) or new_text[end] == "\n"):
                before = before[:-1]
        pieces.append(before)
        if i1 < i2:
            restored = old_text[old[i1].start : old[i2 - 1].end]
            at_line_start = old[i1].start == 0 or old_text[old[i1].start - 1] == "\n"
            if j1 == j2 and pieces and pieces[-1] and not pieces[-1].endswith(("\n", " ")):
                restored = ("\n" if at_line_start else " ") + restored
            elif j1 == j2 and j1 < len(new):
                restored += "\n" if at_line_start else " "
            pieces.append(restored)
        cursor = end

    pieces.append(new_text[cursor:])
    return "".join(pieces), reverted


def find_spans(text: str, fragment: str) -> list[tuple[int, int]]:
    """Every place where the fragment appears in the text."""

    spans, start = [], text.find(fragment)
    while fragment and start >= 0:
        spans.append((start, start + len(fragment)))
        start = text.find(fragment, start + 1)
    return spans


# ------------------------------------------------------------------ what the text mentions


def tag_counts(text: str) -> Counter[tuple[TagKind, str]]:
    return Counter(find_tags(text))


def number_counts(text: str) -> Counter[float]:
    """The numbers of the text as the checks see them: no tags, no list markers, no ids."""

    counts: Counter[float] = Counter()
    for line in text.splitlines():
        cleaned = LIST_PREFIX_PATTERN.sub("", line).replace("−", "-")
        cleaned = TAG_TOKEN_PATTERN.sub(" ", TAG_PATTERN.sub(" ", cleaned))
        counts.update(float(number.replace(",", ".")) for number in NUMBER_PATTERN.findall(cleaned))
    return counts


def direction_words(text: str) -> Counter[str]:
    return Counter(word.lower() for word in DIRECTION_PATTERN.findall(text))
