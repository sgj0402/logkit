"""Styled text for the terminal: lines of spans, with their colors, width and wrapping.

A line is a list of (style, text) spans. console.py and crash.py build lines out of the
styles below, and ``paint`` turns a finished line into the text that is printed.
"""

import sys
import unicodedata
from functools import lru_cache
from itertools import groupby

Line = list[tuple[str, str]]

# Styles of a span, as ANSI color codes. The terminal's theme decides the exact color. A
# span without a style has "" in place of a name.
_STYLES = {
    "muted": "90",
    "bold": "1",
    "cyan": "36",
    "yellow": "33",
    "red": "31",
    "bold yellow": "1;33",
    "bold red": "1;31",
    "fault": "4;31",
}

# Symbols such as "…" and "→" have no fixed width. Windows consoles in Korean draw them two
# columns wide. Counting too many columns only wraps a line early, so assume that there.
_WIDE_CLASSES = "WFA" if sys.platform == "win32" else "WF"


def paint(line: Line, colored: bool) -> str:
    """Return a line as text, with the color codes of its styles if ``colored``."""
    if not colored:
        return "".join(text for _, text in line).rstrip()
    # Wrapped rows hold one span per character, so join those of the same style.
    spans = [
        (style, "".join(text for _, text in group))
        for style, group in groupby(line, key=lambda span: span[0])
    ]
    painted = ""
    for style, text in spans:
        if style and text.strip():  # text of only spaces gets no codes
            text = f"\x1b[{_STYLES[style]}m{text}\x1b[0m"
        painted += text
    return painted


def wrap(line: Line, limit: int | None) -> list[Line]:
    """Split a line into rows of at most ``limit`` columns, at spaces where possible."""
    if _fits(line, limit):
        return [line]
    chars = _chars(line)
    while chars and chars[-1][1] == " ":  # spaces at the end would get a row of their own
        del chars[-1]
    rows: list[Line] = []
    start = 0
    while True:
        end = _fitting_end(chars, start, limit)
        if end == len(chars):
            rows.append(chars[start:])
            return rows
        # The character at ``end`` is the first that does not fit. The row ends at the last
        # space up to there, and that space is dropped. Without a space, a word is split.
        space = _last_space(chars, start + 1, end)
        if space is None:
            rows.append(chars[start:end])
            start = end
        else:
            rows.append(chars[start:space])
            start = space + 1


def cut(line: Line, limit: int | None) -> Line:
    """Shorten a line to ``limit`` columns, marking the cut with an ellipsis."""
    if _fits(line, limit):
        return line
    ellipsis = "…"
    chars = _chars(line)
    kept = _fitting_end(chars, 0, limit - _char_width(ellipsis))
    return [*chars[:kept], ("muted", ellipsis)]


def _fits(line: Line, limit: int | None) -> bool:
    """Whether a line takes at most ``limit`` columns; any line does if that is None."""
    return limit is None or sum(_text_width(text) for _, text in line) <= limit


def _chars(line: Line) -> Line:
    """Return a line with one span for each character."""
    return [(style, char) for style, text in line for char in text]


def _fitting_end(chars: Line, start: int, limit: int) -> int:
    """Return where the characters from ``start`` stop fitting in ``limit`` columns.

    This is the position of the first character that does not fit, or the number of
    characters if all of them do.
    """
    used = 0
    for position in range(start, len(chars)):
        used += _char_width(chars[position][1])
        if used > limit:
            return position
    return len(chars)


def _last_space(chars: Line, first: int, last: int) -> int | None:
    """Return the position of the last space from ``first`` to ``last``, or None."""
    for position in range(last, first - 1, -1):
        if chars[position][1] == " ":
            return position
    return None


@lru_cache(maxsize=4096)
def _char_width(char: str) -> int:
    """Return how many columns a character takes; Korean and most emoji take two."""
    # Vowels and final consonants of decomposed Korean, as in macOS file names, are drawn
    # into the syllable before them.
    if unicodedata.category(char) in ("Mn", "Me", "Cf") or "\u1160" <= char <= "\u11ff":
        return 0
    if "\u2500" <= char <= "\u259f":  # lines and blocks, as in tables and progress bars
        return 1
    return 2 if unicodedata.east_asian_width(char) in _WIDE_CLASSES else 1


def _text_width(text: str) -> int:
    return len(text) if text.isascii() else sum(map(_char_width, text))
