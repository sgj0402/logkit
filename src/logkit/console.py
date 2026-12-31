"""Terminal output: a logging handler that prints records for a person watching the run.

Ordinary records are only a time and a message, so that warnings and errors, marked with
a colored bar, stand out. An exception is cut down to the user's own code when the log
file has the full traceback.

On a terminal, a record is inserted above the current line instead of being written over
it. Whatever the running program draws there, such as a progress bar or text without a
line end, moves down intact.
"""

import logging
import os
import shutil
import sys
from datetime import date
from typing import TextIO

from .crash import describe, frame_lines
from .records import created_at, exception_of, message_lines, traceback_lines
from .text import Line, cut, paint, wrap

_WEEKDAYS = "월화수목금토일"

# Width of the time column, "HH:MM:SS" and two spaces.
_TIME_WIDTH = 10
_MIN_MESSAGE_WIDTH = 20
# Rows kept free below the cursor, for programs that draw more than one progress bar.
_SPARE_ROWS = 2

# Control codes that move the cursor of a terminal.
_SAVE_CURSOR = "\x1b7"
_RESTORE_CURSOR = "\x1b8"
_ROW_START = "\r"
_ROW_DOWN = "\x1b[B"
_ROWS_UP = "\x1b[{}A"
# Unlike a line feed, this keeps the column. At the bottom of the screen it scrolls.
_ROW_DOWN_OR_SCROLL = "\x1bD"
# The row of the cursor and the rows below it move down by one.
_INSERT_ROW = "\x1b[L"


class ConsoleHandler(logging.StreamHandler):
    """Print records to stderr.

    ``file_handler`` is the handler that writes the log file, or None without one. An
    exception is shortened only if this handler accepts its record as well.
    """

    def __init__(self, rank: int = 0) -> None:
        super().__init__()
        self.rank = rank
        self.file_handler: logging.FileHandler | None = None
        self._is_terminal = _is_terminal(self.stream)
        self._colored = self._is_terminal and not os.environ.get("NO_COLOR")
        self._last_day: date | None = None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            rows = [paint(row, self._colored) for row in self._layout(record, self._columns())]
            self.stream.write(self._insertion(rows))
            self.flush()
        except RecursionError:
            raise
        except Exception:  # noqa: BLE001 - logging reports handler errors this way
            self.handleError(record)

    # ---- content ----

    def _layout(self, record: logging.LogRecord, columns: int | None) -> list[Line]:
        """Arrange a record in rows that fit in ``columns``, or in unlimited ones if None.

        Only the first row of the text has the time, even if the record before has the same
        one. A row of text without a time therefore always continues the record above.
        """
        color = _bar_color(record.levelno)
        bar: Line = [(color, "▌"), ("", " ")] if color else []
        limit = None
        if columns is not None:
            bar_width = sum(len(text) for _, text in bar)
            limit = max(_MIN_MESSAGE_WIDTH, columns - _TIME_WIDTH - bar_width)

        when = created_at(record)
        rows: list[Line] = []
        # Other ranks share the terminal with rank 0, which already prints the date.
        if self.rank == 0 and when.date() != self._last_day:
            self._last_day = when.date()
            rows.append([("muted", f"{when:%Y-%m-%d} ({_WEEKDAYS[when.weekday()]})")])
        if _is_uncaught(record):
            rows.append([])  # an empty row sets a crash apart from the records above it

        shown_time = f"{when:%H:%M:%S}"
        for line in self._body(record, color, limit):
            for row in wrap(line, limit):
                rows.append([("muted", shown_time.ljust(_TIME_WIDTH)), *bar, *row])
                shown_time = ""
        return rows

    def _body(self, record: logging.LogRecord, color: str, limit: int | None) -> list[Line]:
        """Return the lines right of the time: the headline, then any exception."""
        exc = exception_of(record)
        uncaught = _is_uncaught(record)
        lines = self._headline(record, color)
        notes = [f"{_duration(record.relativeCreated / 1000)} 실행"] if uncaught else []

        view = self._short_view(record, limit) if exc is not None else None
        if view is None:
            lines += _plain(traceback_lines(record))
        else:
            if not uncaught:  # the headline of an uncaught exception already names it
                message = describe(exc).splitlines() or [""]
                lines.append([("bold", type(exc).__name__), ("", f" {message[0]}")])
                lines += _plain(message[1:])
            lines += [[], *view, []]
            notes.append(f"전체 traceback은 {os.path.basename(self.file_handler.baseFilename)}")
        if notes:
            lines.append([("muted", " · ".join(notes))])
        return lines

    def _headline(self, record: logging.LogRecord, color: str) -> list[Line]:
        """Return the message, after the level name if the record has a bar, and the rank.

        The headline of an uncaught exception is the exception itself: its name, then its
        message.
        """
        uncaught = _is_uncaught(record)
        title: Line = []
        if color:
            title += [(f"bold {color}", "CRASHED" if uncaught else record.levelname), ("", " ")]
        if self.rank != 0:
            title.append(("", f"[rank {self.rank}] "))

        if uncaught:
            exc = exception_of(record)
            return [[*title, ("bold", type(exc).__name__)], *_plain(describe(exc).splitlines())]
        # A DEBUG message is gray in every line, a warning or error after its first line.
        is_debug = record.levelno < logging.INFO
        first_style = "muted" if is_debug else ""
        other_style = "muted" if is_debug or color else ""
        first, *others = message_lines(record)
        lines = [[*title, (first_style, first)]]
        lines += [[(other_style, text)] for text in others]
        return lines

    def _short_view(self, record: logging.LogRecord, limit: int | None) -> list[Line] | None:
        """Shorten the exception of a record; None if the full traceback must be printed."""
        if self.file_handler is None or not self.file_handler.filter(record):
            return None
        try:
            view = [cut(line, limit) for line in frame_lines(exception_of(record))]
        except Exception:  # noqa: BLE001 - never lose a crash to a problem in its short view
            return None
        # An exception that was never raised has no calls to show, and the file has no more.
        return view or None

    # ---- terminal ----

    def _columns(self) -> int | None:
        """Return the width of the terminal, or None if the stream is not one."""
        if not self._is_terminal:
            return None
        try:
            size = os.get_terminal_size(self.stream.fileno())
        except (AttributeError, OSError, ValueError):
            size = shutil.get_terminal_size()
        return size.columns or 80  # some containers report a size of 0

    def _insertion(self, rows: list[str]) -> str:
        """Return the text that puts ``rows`` above the current line of the terminal."""
        if not self._is_terminal:
            return "".join(f"{row}\n" for row in rows)
        # Scroll if needed, so that there is room below the cursor for the current line to
        # move down, and come back.
        room = 1 + _SPARE_ROWS
        make_room = _ROW_DOWN_OR_SCROLL * room + _ROWS_UP.format(room)
        # Put an empty row where the current line is and write there. Then follow the current
        # line down to the column where the cursor was, so that text printed without a line
        # end can go on.
        return "".join(
            f"{make_room}{_SAVE_CURSOR}{_ROW_START}{_INSERT_ROW}{row}{_RESTORE_CURSOR}{_ROW_DOWN}"
            for row in rows
        )


def _plain(texts: list[str]) -> list[Line]:
    """Return one line without a style for each text."""
    return [[("", text)] for text in texts]


def _is_uncaught(record: logging.LogRecord) -> bool:
    """Whether logkit's excepthook created the record."""
    return getattr(record, "uncaught", False) and exception_of(record) is not None


def _bar_color(level: int) -> str:
    if level >= logging.ERROR:
        return "red"
    return "yellow" if level >= logging.WARNING else ""


def _duration(seconds: float) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}시간 {minutes}분"
    return f"{minutes}분 {seconds}초" if minutes else f"{seconds}초"


def _is_terminal(stream: TextIO) -> bool:
    """Whether the stream is a terminal that understands ANSI codes."""
    try:
        if not stream.isatty() or os.environ.get("TERM") == "dumb":
            return False
        return sys.platform != "win32" or _enable_windows_ansi(stream.fileno())
    except (AttributeError, OSError, ValueError):
        return False


def _enable_windows_ansi(fileno: int) -> bool:
    """Let a Windows console interpret ANSI codes, which older ones do not do by default."""
    import ctypes
    import msvcrt

    enable_virtual_terminal = 0x0004
    kernel32 = ctypes.WinDLL("kernel32")
    handle = ctypes.c_void_p(msvcrt.get_osfhandle(fileno))
    mode = ctypes.c_uint32()
    if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        return False
    return bool(kernel32.SetConsoleMode(handle, mode.value | enable_virtual_terminal))
