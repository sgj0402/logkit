"""Logging setup for experiments, with terminal logging and file logging configured separately.

- ``setup_console_logging(rank, logger_levels)`` prints logs to the terminal.
- ``setup_file_logging(log_dir, rank, logger_levels)`` writes logs to ``{log_dir}/rank{rank}.log``.

Both destinations pass records of INFO and up. ``logger_levels`` gives chosen loggers a
different level for that destination only, so the same library can, for example, write
DEBUG records to the file while printing only warnings to the terminal.

The terminal output (console.py) is for watching a run, the file output (file.py) for
searching it later. This module checks the arguments, installs the handlers of the two on
the root logger, and sets the level of the loggers that ``logger_levels`` lists.

Both setup functions also put the root logger at INFO, route ``warnings`` messages into
logging, and log uncaught exceptions. Calling a setup function again replaces the
handler it installed before instead of adding a second one.

The guide for callers, with an example, is the package docstring in ``__init__.py``.
"""

import logging
import operator
import sys
from pathlib import Path
from types import TracebackType
from typing import NamedTuple

from .console import ConsoleHandler
from .crash import describe
from .file import open_log_file

__all__ = ["setup_console_logging", "setup_file_logging"]

# Level of every logger not covered by logger_levels, for both destinations.
_DEFAULT_LEVEL = logging.INFO

logger = logging.getLogger(__name__)


class _LevelFilter(logging.Filter):
    """Pass a record if its level reaches the threshold of its logger.

    The threshold comes from the most specific entry of ``levels`` that matches the
    record's logger (``"PIL"`` also covers ``"PIL.PngImagePlugin"``, and ``"root"``
    covers every logger), or the default level when no entry matches.
    """

    def __init__(self, levels: dict[str, int]) -> None:
        super().__init__()
        self.levels = levels

    def threshold(self, name: str) -> int:
        """Return the lowest level that passes for the logger ``name``."""
        # Look for the logger itself, then for its parents: "a.b.c", "a.b", "a".
        while name:
            if name in self.levels:
                return self.levels[name]
            name = name.rpartition(".")[0]
        return self.levels.get("root", _DEFAULT_LEVEL)

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= self.threshold(record.name)


class _Destination(NamedTuple):
    """A handler that this module installed, with the filter that holds its levels."""

    handler: logging.Handler
    level_filter: _LevelFilter

    def lowest_level(self, name: str) -> int:
        """Return the lowest level of the records that the handler accepts from a logger."""
        return max(self.handler.level, self.level_filter.threshold(name))


# What the setup functions installed, as "console" and "file", kept so that a repeated
# setup replaces its handler and logger levels can use both.
_installed: dict[str, _Destination] = {}
# Loggers whose level this module has set, with the level they had before, so that they can
# be restored once no longer listed.
_original_levels: dict[str, int] = {}


def setup_console_logging(rank: int = 0, logger_levels: dict[str, int | str] | None = None) -> None:
    """Print logs to the terminal (stderr).

    Records of INFO and up are printed; loggers in ``logger_levels`` use their own
    level instead. Ranks other than 0 print only ERROR and up regardless of these
    levels, tagged with their rank, so a crash on any rank shows up without every
    rank repeating the same messages.

    Args:
        rank: Process rank in distributed runs.
        logger_levels: Logger name to level for the terminal, given as a name
            (``"DEBUG"``) or a number (``logging.DEBUG``). A name also covers its
            child loggers, and ``"root"`` covers every logger not listed.

    Raises:
        TypeError: ``rank`` or a level has the wrong type, e.g. a rank read from an
            environment variable without ``int()``.
        ValueError: A logger name is empty or a level name is unknown.
    """
    rank = _parse_rank(rank)
    levels = _parse_levels(logger_levels)

    handler = ConsoleHandler(rank)
    if rank != 0:
        handler.setLevel(logging.ERROR)
    _install("console", handler, _LevelFilter(levels))


def setup_file_logging(
    log_dir: str | Path, rank: int = 0, logger_levels: dict[str, int | str] | None = None
) -> Path:
    """Write this process's logs to ``{log_dir}/rank{rank}.log``.

    ``log_dir`` is created if it does not exist; an existing folder is used as it is,
    and an existing log file is appended to. Records of INFO and up are written;
    loggers in ``logger_levels`` use their own level instead. The file rolls over at
    20 MB into numbered backups (``rank0.log.1`` is the most recent one).

    Args:
        log_dir: Folder for the log files; ``~`` is expanded.
        rank: Process rank in distributed runs; each rank gets its own file.
        logger_levels: Logger name to level for the file, given as a name
            (``"DEBUG"``) or a number (``logging.DEBUG``). A name also covers its
            child loggers, and ``"root"`` covers every logger not listed.

    Returns:
        Path of the log file.

    Raises:
        TypeError: ``rank`` or a level has the wrong type, e.g. a rank read from an
            environment variable without ``int()``.
        ValueError: ``log_dir`` is empty, a logger name is empty, or a level name
            is unknown.
        NotADirectoryError: ``log_dir`` exists but is not a folder.
    """
    rank = _parse_rank(rank)
    levels = _parse_levels(logger_levels)
    log_file = _prepare_log_dir(log_dir) / f"rank{rank}.log"

    _install("file", open_log_file(log_file), _LevelFilter(levels))

    in_cwd = log_file.is_relative_to(Path.cwd())
    logger.info("Logging to %s", log_file.relative_to(Path.cwd()) if in_cwd else log_file)
    return log_file


def _parse_rank(rank: int) -> int:
    """Check that ``rank`` is an integer; "0" would silently count as another rank than 0."""
    try:
        return operator.index(rank)
    except TypeError:
        raise TypeError(f"rank must be an integer, got {rank!r}") from None


def _parse_levels(logger_levels: dict[str, int | str] | None) -> dict[str, int]:
    """Validate ``logger_levels`` and turn level names into numbers."""
    names_to_numbers = logging.getLevelNamesMapping()
    levels: dict[str, int] = {}
    for name, level in (logger_levels or {}).items():
        if not isinstance(name, str):
            raise TypeError(f"logger_levels: logger names must be strings, got {name!r}")
        if not name:
            raise ValueError("logger_levels: logger names must not be empty")
        if isinstance(level, str):
            if level not in names_to_numbers:
                raise ValueError(f"logger_levels: unknown level {level!r} for {name!r}")
            level = names_to_numbers[level]
        elif not isinstance(level, int) or isinstance(level, bool):
            raise TypeError(f"logger_levels: {name!r} needs a level name or number, got {level!r}")
        levels[name] = level
    return levels


def _prepare_log_dir(log_dir: str | Path) -> Path:
    """Check ``log_dir`` and create it if it does not exist yet."""
    if log_dir == "":
        raise ValueError("log_dir must not be empty")
    path = Path(log_dir).expanduser().resolve()
    if path.exists() and not path.is_dir():
        raise NotADirectoryError(f"log_dir exists but is not a folder: {path}")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _install(kind: str, handler: logging.Handler, level_filter: _LevelFilter) -> None:
    """Attach ``handler`` to the root logger in place of the previous one of the same kind."""
    handler.addFilter(level_filter)
    root = logging.getLogger()
    if kind in _installed:
        old_handler = _installed.pop(kind).handler
        root.removeHandler(old_handler)
        old_handler.close()
    root.addHandler(handler)
    _installed[kind] = _Destination(handler, level_filter)

    # The terminal shortens an exception only if the file gets its full traceback.
    if "console" in _installed:
        file = _installed.get("file")
        _installed["console"].handler.file_handler = file.handler if file else None

    # Route warnings.warn() messages (e.g. UserWarning, RuntimeWarning) into the logs.
    logging.captureWarnings(True)
    sys.excepthook = _log_uncaught_exception
    _sync_logger_levels()


def _sync_logger_levels() -> None:
    """Set every listed logger to the lowest level any installed handler accepts from it.

    A logger only creates records at or above its own level, so a logger listed as
    DEBUG for the file must itself be at DEBUG even if the terminal shows only its
    warnings. Each handler's _LevelFilter then drops the records it does not want.
    Unlisted loggers inherit from the root logger, which is at INFO unless it is listed.
    """
    destinations = _installed.values()
    listed = {name for destination in destinations for name in destination.level_filter.levels}

    # A logger that is no longer listed gets back the level it had.
    for name in _original_levels.keys() - listed:
        logging.getLogger(name).setLevel(_original_levels.pop(name))

    logging.getLogger().setLevel(_DEFAULT_LEVEL)
    for name in listed:
        listed_logger = logging.getLogger(name)
        _original_levels.setdefault(name, listed_logger.level)
        listed_logger.setLevel(min(destination.lowest_level(name) for destination in destinations))


def _log_uncaught_exception(
    exc_type: type[BaseException], exc_value: BaseException, exc_traceback: TracebackType | None
) -> None:
    """Log an uncaught exception of the main thread, as ``sys.excepthook``.

    A KeyboardInterrupt (user-initiated stop) is logged as a WARNING without a
    traceback, to tell an intentional stop from a crash. Any other exception is
    logged as CRITICAL with its traceback. Worker threads are not covered.
    """
    if issubclass(exc_type, KeyboardInterrupt):
        logger.warning("Interrupted by user (KeyboardInterrupt)")
    else:
        logger.critical(
            "Uncaught %s: %s",
            exc_type.__name__,
            describe(exc_value),
            exc_info=(exc_type, exc_value, exc_traceback),
            extra={"uncaught": True},
        )
    # Without console logging the record above reaches no terminal, so keep
    # Python's default traceback output as well.
    if "console" not in _installed:
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
