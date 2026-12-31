"""Tests for logkit's terminal and file logging setup."""

import logging
import re
import sys
import warnings
from pathlib import Path

import pytest

from logkit import file as file_module
from logkit import setup_console_logging, setup_file_logging

# Unknown level names (level names are case-sensitive), an empty logger name, wrong types.
BAD_LEVELS = [{"mylib": "debug"}, {"mylib": "LOUD"}, {"": "DEBUG"}, {"mylib": None}, {1: "INFO"}]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _log_all_levels(name: str) -> None:
    """Emit one DEBUG, INFO, WARNING and ERROR record from logger ``name``."""
    log = logging.getLogger(name)
    log.debug("%s debug", name)
    log.info("%s info", name)
    log.warning("%s warning", name)
    log.error("%s error", name)


def _exc_info(exc: BaseException):
    """Raise ``exc`` and return its exc_info triple, as the interpreter passes to excepthook."""
    try:
        raise exc
    except BaseException:
        return sys.exc_info()


# --------------------------------------------------------------------------- #
# Log folder
# --------------------------------------------------------------------------- #


def test_creates_missing_folder_and_returns_rank_file(tmp_path):
    log_dir = tmp_path / "run" / "logs"
    log_file = setup_file_logging(log_dir, rank=3)
    assert log_file == (log_dir / "rank3.log").resolve()
    assert log_file.is_file()


def test_existing_folder_is_reused_and_log_is_appended(tmp_path):
    log_file = setup_file_logging(tmp_path)
    logging.getLogger("app").info("first run")
    assert setup_file_logging(tmp_path) == log_file
    logging.getLogger("app").info("second run")
    text = _read(log_file)
    assert text.count("first run") == 1
    assert text.count("second run") == 1


def test_tilde_expands_to_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    # expanduser() reads HOME on POSIX and USERPROFILE on Windows.
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.chdir(tmp_path)
    log_file = setup_file_logging("~/logs")
    assert log_file == (home / "logs" / "rank0.log").resolve()
    assert not (tmp_path / "~").exists()


def test_empty_log_dir_is_rejected():
    with pytest.raises(ValueError, match="log_dir"):
        setup_file_logging("")


def test_file_in_place_of_log_dir_is_rejected(tmp_path):
    not_a_folder = tmp_path / "logs"
    not_a_folder.write_text("not a folder")
    with pytest.raises(NotADirectoryError):
        setup_file_logging(not_a_folder)


# --------------------------------------------------------------------------- #
# Default levels
# --------------------------------------------------------------------------- #


def test_both_destinations_default_to_info(tmp_path, capsys):
    setup_console_logging()
    log_file = setup_file_logging(tmp_path)
    _log_all_levels("app")
    for text in (_read(log_file), capsys.readouterr().err):
        assert "app debug" not in text
        assert "app info" in text
        assert "app warning" in text


def test_unlisted_loggers_do_not_even_create_debug_records(tmp_path):
    setup_console_logging(logger_levels={"mylib": "DEBUG"})
    setup_file_logging(tmp_path, logger_levels={"mylib": "DEBUG"})
    assert logging.getLogger("mylib").isEnabledFor(logging.DEBUG)
    assert not logging.getLogger("thirdparty.module").isEnabledFor(logging.DEBUG)


# --------------------------------------------------------------------------- #
# Levels per destination
# --------------------------------------------------------------------------- #


def test_same_logger_gets_different_levels_per_destination(tmp_path, capsys):
    setup_console_logging(logger_levels={"mylib": "WARNING"})
    log_file = setup_file_logging(tmp_path, logger_levels={"mylib": "DEBUG"})
    _log_all_levels("mylib")
    file_text, console_text = _read(log_file), capsys.readouterr().err

    assert "mylib debug" in file_text
    assert "mylib info" in file_text
    assert "mylib warning" in file_text

    assert "mylib debug" not in console_text
    assert "mylib info" not in console_text
    assert "mylib warning" in console_text


def test_listed_level_covers_child_loggers(tmp_path):
    log_file = setup_file_logging(tmp_path, logger_levels={"mylib": "DEBUG"})
    logging.getLogger("mylib.sub.module").debug("child debug")
    assert "child debug" in _read(log_file)


def test_listed_level_can_quiet_a_logger_everywhere(tmp_path, capsys):
    setup_console_logging(logger_levels={"noisy": logging.WARNING})
    log_file = setup_file_logging(tmp_path, logger_levels={"noisy": logging.WARNING})
    _log_all_levels("noisy")
    for text in (_read(log_file), capsys.readouterr().err):
        assert "noisy info" not in text
        assert "noisy warning" in text
    assert not logging.getLogger("noisy").isEnabledFor(logging.INFO)


@pytest.mark.parametrize("original", [logging.NOTSET, logging.ERROR])
def test_levels_are_restored_when_no_longer_listed(tmp_path, monkeypatch, original):
    mylib = logging.getLogger("mylib")
    monkeypatch.setattr(mylib, "level", original)
    setup_file_logging(tmp_path, logger_levels={"mylib": "DEBUG"})
    setup_file_logging(tmp_path, logger_levels={"mylib": "INFO"})
    assert mylib.level == logging.INFO
    setup_file_logging(tmp_path)
    assert mylib.level == original


def test_root_covers_every_unlisted_logger_of_one_destination(tmp_path, capsys):
    setup_console_logging(logger_levels={"root": "WARNING"})
    log_file = setup_file_logging(tmp_path, logger_levels={"root": "DEBUG", "mylib": "ERROR"})
    _log_all_levels("app")
    _log_all_levels("mylib")
    file_text, console_text = _read(log_file), capsys.readouterr().err
    assert "app debug" in file_text
    assert "mylib warning" not in file_text
    assert "app info" not in console_text
    assert "app warning" in console_text

    setup_console_logging()
    setup_file_logging(tmp_path)
    assert logging.getLogger().level == logging.INFO


@pytest.mark.parametrize("levels", BAD_LEVELS)
def test_invalid_levels_fail_before_creating_the_folder(tmp_path, levels):
    log_dir = tmp_path / "logs"
    with pytest.raises((TypeError, ValueError), match="logger_levels"):
        setup_file_logging(log_dir, logger_levels=levels)
    assert not log_dir.exists()


@pytest.mark.parametrize("levels", BAD_LEVELS)
def test_invalid_levels_keep_the_current_console_setup(capsys, levels):
    setup_console_logging()
    with pytest.raises((TypeError, ValueError), match="logger_levels"):
        setup_console_logging(logger_levels=levels)
    logging.getLogger("app").info("still here")
    assert capsys.readouterr().err.count("still here") == 1


@pytest.mark.parametrize("rank", ["0", None, 1.0])
def test_rank_that_is_not_an_integer_is_rejected(tmp_path, rank):
    with pytest.raises(TypeError, match="rank"):
        setup_console_logging(rank=rank)
    with pytest.raises(TypeError, match="rank"):
        setup_file_logging(tmp_path / "logs", rank=rank)
    assert not (tmp_path / "logs").exists()


# --------------------------------------------------------------------------- #
# Repeated setup
# --------------------------------------------------------------------------- #


def test_repeated_file_setup_moves_to_the_new_file(tmp_path):
    old_file = setup_file_logging(tmp_path / "old")
    new_file = setup_file_logging(tmp_path / "new")
    logging.getLogger("app").info("after switch")
    assert "after switch" in _read(new_file)
    assert "after switch" not in _read(old_file)


def test_repeated_console_setup_prints_once(capsys):
    setup_console_logging()
    setup_console_logging()
    logging.getLogger("app").info("hello")
    assert capsys.readouterr().err.count("hello") == 1


# --------------------------------------------------------------------------- #
# Console per rank
# --------------------------------------------------------------------------- #


def test_rank0_console_has_no_rank_tag(capsys):
    setup_console_logging()
    logging.getLogger("app").info("hello")
    assert "[rank" not in capsys.readouterr().err


def test_other_ranks_print_only_errors_with_rank_tag(capsys):
    setup_console_logging(rank=1, logger_levels={"app": "DEBUG"})
    _log_all_levels("app")
    lines = capsys.readouterr().err.splitlines()
    assert not any("app info" in line or "app warning" in line for line in lines)
    error_line = next(line for line in lines if "app error" in line)
    assert "[rank 1]" in error_line


# --------------------------------------------------------------------------- #
# Line format and rotation
# --------------------------------------------------------------------------- #


def test_file_line_format(tmp_path):
    log_file = setup_file_logging(tmp_path)
    record = logging.LogRecord("app", logging.INFO, "train.py", 12, "epoch zero", None, None)
    record.created = 0  # 1970-01-01 00:00:00 UTC
    logging.getLogger("app").handle(record)
    record.processName = "SpawnProcess-1"
    logging.getLogger("app").handle(record)
    assert _read(log_file).splitlines()[-2:] == [
        "1970-01-01 09:00:00 INFO     🟢 epoch zero  [app train.py:12]",
        "1970-01-01 09:00:00 INFO     🟢 epoch zero  [app train.py:12 SpawnProcess-1]",
    ]


def test_only_new_records_start_at_the_margin_of_the_file(tmp_path):
    log_file = setup_file_logging(tmp_path)
    logging.getLogger("app").warning("\nfirst\nsecond\n")
    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("app").exception("failed")
    lines = _read(log_file).splitlines()
    assert [line for line in lines if not line.startswith("    ")] == [
        line for line in lines if re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [A-Z]", line)
    ]
    assert "🟡 first  [app" in lines[1]
    assert lines[2] == "    second"
    assert lines[-1] == "    ValueError: boom"


def test_text_that_utf8_cannot_encode_is_escaped_in_the_file(tmp_path, capsys):
    log_file = setup_file_logging(tmp_path)
    # os.listdir() on Linux returns such a name for a file whose name has a broken byte.
    logging.getLogger("app").info("skipping img_\udcff.png")
    assert r"skipping img_\udcff.png" in _read(log_file)
    assert "Logging error" not in capsys.readouterr().err


def test_runs_in_the_same_file_are_separated_by_a_blank_line(tmp_path):
    setup_file_logging(tmp_path)
    text = _read(setup_file_logging(tmp_path))
    assert not text.startswith("\n")
    assert text.count("\n\n") == 1


def test_file_rolls_over_without_losing_lines(tmp_path, monkeypatch):
    # A tiny rollover size makes the file roll over many times within the test.
    monkeypatch.setattr(file_module, "_MAX_BYTES", 500)
    setup_file_logging(tmp_path)
    for i in range(30):
        logging.getLogger("app").info("line %02d", i)
    files = list(tmp_path.glob("rank0.log*"))
    assert len(files) > 3
    all_text = "".join(_read(f) for f in files)
    assert set(re.findall(r"line (\d\d)", all_text)) == {f"{i:02d}" for i in range(30)}


# --------------------------------------------------------------------------- #
# Warnings and uncaught exceptions
# --------------------------------------------------------------------------- #


def test_warnings_are_logged(tmp_path):
    log_file = setup_file_logging(tmp_path)
    with warnings.catch_warnings():
        warnings.simplefilter("always")
        warnings.warn("odd value", UserWarning, stacklevel=1)
    assert "UserWarning: odd value" in _read(log_file)


def test_uncaught_exception_is_short_in_the_terminal_and_complete_in_the_file(tmp_path, capsys):
    setup_console_logging()
    log_file = setup_file_logging(tmp_path)
    sys.excepthook(*_exc_info(ValueError("boom")))
    err = capsys.readouterr().err
    assert "CRASHED ValueError" in err
    assert err.count("boom") == 1
    assert "raise exc" in err
    assert "rank0.log" in err.splitlines()[-1]
    assert "Traceback (most recent call last)" not in err
    text = _read(log_file)
    assert "CRITICAL 🟣 Uncaught ValueError: boom" in text
    assert text.count("Traceback (most recent call last)") == 1


@pytest.mark.parametrize("with_file", [False, True])
def test_full_traceback_is_printed_if_no_log_file_has_it(tmp_path, capsys, with_file):
    setup_console_logging(rank=2)
    if with_file:
        setup_file_logging(tmp_path, rank=2, logger_levels={"logkit": logging.CRITICAL + 1})
    sys.excepthook(*_exc_info(ValueError("boom")))
    err = capsys.readouterr().err
    assert "CRASHED [rank 2] ValueError" in err
    assert err.count("Traceback (most recent call last)") == 1
    assert "rank2.log" not in err


def test_without_console_logging_python_still_prints_the_traceback(tmp_path, capsys):
    log_file = setup_file_logging(tmp_path)
    sys.excepthook(*_exc_info(ValueError("boom")))
    err = capsys.readouterr().err
    assert err.count("Traceback") == 1
    assert "ValueError: boom" in err
    assert "ValueError: boom" in _read(log_file)


def test_keyboard_interrupt_is_a_warning_without_traceback(tmp_path):
    log_file = setup_file_logging(tmp_path)
    sys.excepthook(*_exc_info(KeyboardInterrupt()))
    text = _read(log_file)
    line = next(line for line in text.splitlines() if "Interrupted by user" in line)
    assert "WARNING" in line
    assert "Traceback" not in text
