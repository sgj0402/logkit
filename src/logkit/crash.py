"""Short view of an exception for the terminal: where the user's own code failed.

The view is made of styled lines (text.py), which console.py prints.
"""

import linecache
import sysconfig
import traceback
from pathlib import Path

from .text import Line

# Lines of code shown before the failing one, and calls shown above it.
_CONTEXT_LINES = 2
_MAX_CALLERS = 5
_MAX_CAUSES = 3

_STDLIB = Path(sysconfig.get_path("stdlib")).resolve()
_PACKAGE_FOLDERS = {"site-packages", "dist-packages"}


def frame_lines(exc: BaseException) -> list[Line]:
    """Show the calls in the user's code, the failing line, and the causes of ``exc``.

    Frames inside installed packages and the standard library are only counted. When
    there are no others, the innermost of them is shown.
    """
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return _cause_lines(exc)
    own = _own_frames(frames)
    *callers, last = own
    callers = [frame for frame in callers if frame.name != "<module>"]

    skipped_callers = len(callers) - _MAX_CALLERS
    hidden_frames = len(frames) - len(own)

    lines: list[Line] = []
    if skipped_callers > 0:
        lines.append([("muted", f"앞의 호출 {skipped_callers}단계 생략")])
    for frame in callers[-_MAX_CALLERS:]:
        lines.append([("muted", f"{_location(frame)}  {frame.name}")])
    name = "" if last.name == "<module>" else f"  {last.name}"
    lines.append([("cyan", _location(last)), ("", name)])
    lines += _source_lines(last)
    if hidden_frames > 0:
        lines.append([("muted", f"  라이브러리 내부 {hidden_frames}단계 숨김")])
    return lines + _cause_lines(exc)


def describe(exc: BaseException) -> str:
    """Return the message of an exception, even if its ``__str__`` fails."""
    try:
        return str(exc)
    except Exception:  # noqa: BLE001 - a broken __str__ must not hide the crash
        return "<message unavailable>"


def _own_frames(frames: list[traceback.FrameSummary]) -> list[traceback.FrameSummary]:
    """Return the frames of the user's code, or the innermost frame if there are none."""
    return [frame for frame in frames if not _is_library(frame.filename)] or frames[-1:]


def _is_library(filename: str) -> bool:
    if filename.startswith("<"):  # e.g. <frozen importlib._bootstrap>
        return True
    path = Path(filename).resolve()
    return bool(_PACKAGE_FOLDERS & set(path.parts)) or path.is_relative_to(_STDLIB)


def _location(frame: traceback.FrameSummary) -> str:
    path = Path(frame.filename)
    if path.is_relative_to(Path.cwd()):
        path = path.relative_to(Path.cwd())
    return f"{path}:{frame.lineno}"


def _source_lines(frame: traceback.FrameSummary) -> list[Line]:
    """Show the failing line below a few lines of context, without common indentation."""
    failing = _source(frame, frame.lineno)
    if not failing:  # the file of the code cannot be read
        return []
    first = max(1, frame.lineno - _CONTEXT_LINES)
    context = [(number, _source(frame, number)) for number in range(first, frame.lineno)]
    while context and not context[0][1]:  # the context does not start with empty lines
        del context[0]
    shown = [*(text for _, text in context), failing]
    indent = min(len(text) - len(text.lstrip()) for text in shown if text)

    width = len(str(frame.lineno))
    lines: list[Line] = [
        [("muted", f"  {number:>{width}} {text[indent:]}")] for number, text in context
    ]
    start, end = _failing_part(frame, failing)
    lines.append(
        [
            ("red", "❱ "),
            ("bold", f"{frame.lineno} "),
            ("", failing[indent:start]),
            ("fault", failing[start:end]),
            ("", failing[end:]),
        ]
    )
    return lines


def _source(frame: traceback.FrameSummary, number: int) -> str:
    """Return a line of the file of ``frame``; empty if there is no such line."""
    return linecache.getline(frame.filename, number).rstrip()


def _failing_part(frame: traceback.FrameSummary, source: str) -> tuple[int, int]:
    """Return the range of the expression that failed; empty at the end if unknown."""
    if frame.colno is None or frame.end_colno is None or frame.end_lineno != frame.lineno:
        return len(source), len(source)
    return _char_offset(source, frame.colno), _char_offset(source, frame.end_colno)


def _char_offset(text: str, byte_offset: int) -> int:
    """Return the position in ``text`` of an offset into its UTF-8 bytes.

    Python reports the columns of an expression as such offsets.
    """
    return len(text.encode()[:byte_offset].decode(errors="replace"))


def _earlier(exc: BaseException) -> BaseException | None:
    """Return the exception that led to ``exc``, by the rules of Python's own traceback."""
    if exc.__cause__:  # raise ... from cause
        return exc.__cause__
    if exc.__suppress_context__:  # raise ... from None
        return None
    return exc.__context__  # raised while another exception was handled


def _cause_lines(exc: BaseException) -> list[Line]:
    """Show the exceptions that led to ``exc`` in one line each, the nearest first."""
    lines: list[Line] = []
    seen = {id(exc)}
    while len(lines) < _MAX_CAUSES:
        exc = _earlier(exc)
        if exc is None or id(exc) in seen:
            break
        seen.add(id(exc))
        message = " ".join(describe(exc).split())
        own = _own_frames(traceback.extract_tb(exc.__traceback__))
        where = f"{_location(own[-1])}  " if own else ""
        lines.append([("muted", f"앞선 에러  {where}{type(exc).__name__}: {message}")])
    return lines
