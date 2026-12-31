"""Tests for the terminal output: layout, exceptions, and records above progress bars."""

import json
import logging
import re
import runpy
import sys
import unicodedata
from contextlib import redirect_stderr

import pytest

from logkit import console as console_module
from logkit import setup_console_logging, setup_file_logging
from logkit import text as text_module
from logkit.crash import frame_lines

COLUMNS, HEIGHT = 60, 12


class FakeTerminal:
    """A stream that applies the control codes logkit and progress bars use, with history."""

    def __init__(self):
        self.history = []
        self.screen = [[] for _ in range(HEIGHT)]
        self.row = self.col = 0
        self.raw = ""

    def set_up_logging(self, **options):
        # pytest replaces sys.stderr between fixtures and tests, so set it only here.
        with redirect_stderr(self):
            setup_console_logging(**options)

    def isatty(self):
        return True

    def fileno(self):
        raise OSError("not a real terminal")

    def flush(self):
        pass

    def write(self, text):
        self.raw += text
        for number, code, char in re.findall(
            r"\x1b\[?([\d;]*)([A-Za-z])|(\x1b[78]|.)", text, re.DOTALL
        ):
            count = int(number) if number.isdigit() else 1
            if code == "A":
                self.row = max(0, self.row - count)
            elif code == "B":
                self.row = min(HEIGHT - 1, self.row + count)
            elif code == "D":
                self._next_line()
            elif char == "\x1b7":
                self.saved = self.row, self.col
            elif char == "\x1b8":
                self.row, self.col = self.saved
            elif code == "L":
                self.screen[self.row : self.row] = [[] for _ in range(count)]
                del self.screen[HEIGHT:]
            elif char == "\r":
                self.col = 0
            elif char == "\n":
                self.col = 0
                self._next_line()
            elif char:
                self._put(char)

    def _next_line(self):
        self.row += 1
        if self.row == HEIGHT:
            self.history.append(self.screen.pop(0))
            self.screen.append([])
            self.row -= 1

    def _put(self, char):
        cells = [char, ""] if unicodedata.east_asian_width(char) in "WF" else [char]
        if self.col + len(cells) > COLUMNS:
            self.col = 0
            self._next_line()
        line = self.screen[self.row]
        line += [" "] * (self.col - len(line))
        line[self.col : self.col + len(cells)] = cells
        self.col += len(cells)

    def draw_bars(self, *bars):
        """Draw bars the way tqdm does: the cursor stays on the line of the first one."""
        self.write("\r" + "\n".join(bars) + f"\x1b[{len(bars) - 1}A" * (len(bars) > 1))

    def lines(self):
        """Return everything printed so far, scrolled-out lines included."""
        return ["".join(line).rstrip() for line in self.history + self.screen if line]


@pytest.fixture
def terminal(monkeypatch):
    fake = FakeTerminal()
    monkeypatch.setattr(console_module, "_is_terminal", lambda stream: stream is fake)
    monkeypatch.setenv("COLUMNS", str(COLUMNS))
    monkeypatch.setenv("LINES", str(HEIGHT))
    monkeypatch.delenv("NO_COLOR", raising=False)
    return fake


def _log(message, level=logging.INFO, seconds=0):
    """Log a message ``seconds`` after 2026-09-21 23:59:58 KST."""
    record = logging.LogRecord("app", level, "train.py", 1, message, None, None)
    record.created = 1790002798 + seconds
    logging.getLogger("app").handle(record)


# ---- layout ----


def test_layout_of_dates_times_and_levels(capsys):
    setup_console_logging()
    _log("start")
    _log("same second\nsecond line")
    _log("careful\ndetails", logging.WARNING, seconds=1)
    _log("next day", seconds=2)
    assert capsys.readouterr().err.splitlines() == [
        "2026-09-21 (월)",
        "23:59:58  start",
        "23:59:58  same second",
        "          second line",
        "23:59:59  ▌ WARNING careful",
        "          ▌ details",
        "2026-09-22 (화)",
        "00:00:00  next day",
    ]


def test_output_that_is_not_a_terminal_has_no_control_codes(tmp_path, capsys):
    setup_console_logging()
    log_file = setup_file_logging(tmp_path)
    _log("\x1b[31mred from a library\x1b[0m " + "long " * 100, logging.ERROR)
    err = capsys.readouterr().err
    assert "\x1b" not in err + log_file.read_text(encoding="utf-8")
    assert "red from a library" in err.splitlines()[-1]
    assert err.splitlines()[-1].endswith("long")


def test_no_color_keeps_the_text_plain(terminal, monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    terminal.set_up_logging()
    _log("careful", logging.WARNING)
    assert not re.search(r"\x1b\[[\d;]*m", terminal.raw)
    assert "▌ WARNING careful" in terminal.lines()[-1]


def test_every_line_of_a_debug_message_is_gray(terminal):
    terminal.set_up_logging(logger_levels={"app": "DEBUG"})
    _log("first\nsecond", logging.DEBUG)
    for text in ("first", "second"):
        assert re.search(rf"\x1b\[90m[^\x1b]*{text}\x1b\[0m", terminal.raw)


def test_long_korean_messages_wrap_inside_the_message_column(terminal):
    terminal.set_up_logging()
    message = " ".join(["손상된 이미지를 건너뜁니다 img_0231.png"] * 5) + " " + "가" * 60
    _log(message, logging.WARNING)
    _, *rows = terminal.lines()
    assert len(rows) > 4
    assert all(row[8:12] == "  ▌ " for row in rows)
    text = "".join(row[12:] for row in rows).removeprefix("WARNING")
    assert text.replace(" ", "") == message.replace(" ", "")


def test_spaces_at_the_end_of_a_full_row_add_no_empty_row(terminal):
    terminal.set_up_logging()
    full_row = "a" * (COLUMNS - 10)
    _log(f"{full_row}  \nnext")
    assert [row[10:] for row in terminal.lines()[1:]] == [full_row, "next"]


@pytest.mark.parametrize(("classes", "columns"), [("WF", 3), ("WFA", 5)])
def test_width_of_text(monkeypatch, classes, columns):
    monkeypatch.setattr(text_module, "_WIDE_CLASSES", classes)
    text_module._char_width.cache_clear()
    assert text_module._text_width("한글 abc") == 8
    assert text_module._text_width(unicodedata.normalize("NFD", "한글")) == 4
    assert text_module._text_width("→…─") == columns
    text_module._char_width.cache_clear()


# ---- records above progress bars ----


@pytest.mark.parametrize("bars", [["epochs 1/9"], ["epochs 1/9", "steps 3/9"]])
def test_bars_stay_below_the_records(terminal, bars):
    terminal.set_up_logging()
    terminal.draw_bars(*bars)
    expected = []
    for i in range(20):
        lines = [f"record {i} line {j}" for j in range(i % 4 + 1)]
        expected += lines
        _log("\n".join(lines))
        shown = terminal.lines()
        assert shown[-len(bars) :] == bars
        assert [line[10:] for line in shown[1 : -len(bars)]] == expected


def test_record_longer_than_the_screen_is_complete(terminal):
    terminal.set_up_logging()
    terminal.draw_bars("epochs 1/9")
    lines = [f"line {i}" for i in range(HEIGHT * 2)]
    _log("\n".join(lines))
    *rows, last = terminal.lines()[1:]
    assert [row[10:] for row in rows] == lines
    assert last == "epochs 1/9"


def test_text_without_a_line_end_can_go_on(terminal):
    terminal.set_up_logging()
    for i in range(HEIGHT):
        terminal.write(f"loading {i}... ")
        _log("first\nsecond")
        terminal.write("done\n")
        assert terminal.lines()[-1] == f"loading {i}... done"


# ---- exceptions ----


def _run_script(folder, source):
    """Run a script that fails, and return its exception without the frames of this test."""
    script = folder / "script.py"
    script.write_text(source, encoding="utf-8")
    try:
        runpy.run_path(str(script), run_name="__main__")
    except Exception as exc:  # noqa: BLE001
        while exc.__traceback__.tb_frame.f_code.co_filename != str(script):
            exc.__traceback__ = exc.__traceback__.tb_next
        return exc
    raise AssertionError("the script did not fail")


def _texts(lines):
    return ["".join(text for _, text in line) for line in lines]


SCRIPT = """\
import json

def load(이름):

    return "라벨: " + json.loads(이름)

load("{")
"""


def test_short_view_points_at_the_failing_expression(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    lines = frame_lines(_run_script(tmp_path, SCRIPT))
    assert _texts(lines) == [
        "script.py:5  load",
        "  3 def load(이름):",
        "  4 ",
        '❱ 5     return "라벨: " + json.loads(이름)',
        "  라이브러리 내부 3단계 숨김",
    ]
    assert ("fault", "json.loads(이름)") in lines[3]


def test_short_view_limits_deep_recursion(tmp_path):
    lines = _texts(frame_lines(_run_script(tmp_path, "def f():\n    f()\nf()\n")))
    assert len(lines) < 12
    assert "단계 생략" in lines[0]


def test_short_view_names_the_cause(tmp_path):
    source = "try:\n    {}['lr']\nexcept KeyError as e:\n    raise ValueError('bad') from e\n"
    last = _texts(frame_lines(_run_script(tmp_path, source)))[-1]
    assert "script.py:2" in last
    assert "KeyError: 'lr'" in last


def test_short_view_of_an_exception_that_was_never_raised():
    assert frame_lines(ValueError("boom")) == []


def test_exception_that_was_never_raised_is_printed_in_full(tmp_path, capsys):
    setup_console_logging()
    setup_file_logging(tmp_path)
    logging.getLogger("app").error("could not load", exc_info=ValueError("boom"))
    assert [line[10:] for line in capsys.readouterr().err.splitlines()[-2:]] == [
        "▌ ERROR could not load",
        "▌ ValueError: boom",
    ]


def test_logged_exception_is_shortened_and_code_is_cut_not_wrapped(terminal, tmp_path):
    terminal.set_up_logging()
    setup_file_logging(tmp_path / "logs")
    try:
        json.loads("{")  # a comment that makes this line much too long for the narrow screen
    except ValueError:
        logging.getLogger("app").exception("evaluation failed")
    text = "\n".join(terminal.lines())
    assert "ERROR evaluation failed" in text
    assert "▌ JSONDecodeError Expecting property name" in text
    assert re.search(r'❱ \d+ +json\.loads\("\{"\).*…\n', text)
    assert "전체 traceback은 rank0.log" in text


def test_exception_with_a_broken_message_is_still_logged(tmp_path, capsys):
    class BrokenError(Exception):
        def __str__(self):
            raise RuntimeError

    setup_console_logging()
    log_file = setup_file_logging(tmp_path)
    try:
        raise BrokenError
    except BrokenError:
        sys.excepthook(*sys.exc_info())
    assert "CRASHED BrokenError" in capsys.readouterr().err
    assert "Uncaught BrokenError" in log_file.read_text(encoding="utf-8")
