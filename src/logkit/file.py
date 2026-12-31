"""File output: the handler that writes a log file, and the format of its lines.

The file is for searching a run later: one record per line that starts with a date, with
every detail and full tracebacks.
"""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .records import created_at, message_lines, traceback_lines

# Available colors: 🔴🟠🟡🟢🔵🟣🟤⚫⚪
LOG_EMOJI = {"DEBUG": "🔵", "INFO": "🟢", "WARNING": "🟡", "ERROR": "🔴", "CRITICAL": "🟣"}

# A log file rolls over at 20 MB; the backup count is high enough that old logs are
# practically never deleted.
_MAX_BYTES = 20 * 1024 * 1024
_BACKUP_COUNT = 9999


def open_log_file(log_file: Path) -> RotatingFileHandler:
    """Return a handler that appends records to ``log_file``, which is created if missing.

    If the file already has records, a blank line separates them from those of this run.
    The file rolls over at 20 MB into numbered backups (``rank0.log.1`` is the most recent
    one).
    """
    # Text that UTF-8 cannot encode, such as a file name with a broken byte, is written with
    # escapes. Without them the whole record would be lost.
    handler = RotatingFileHandler(
        log_file,
        maxBytes=_MAX_BYTES,
        backupCount=_BACKUP_COUNT,
        encoding="utf-8",
        errors="backslashreplace",
    )
    handler.setFormatter(_FileFormatter())
    if log_file.stat().st_size > 0:
        handler.stream.write("\n")
    return handler


class _FileFormatter(logging.Formatter):
    """Format ``{time} {level} {emoji} {message}  [{logger} {file}:{line}]``.

    Further lines of a message and tracebacks are indented, so that every line starting
    with a date is a new record. The process is named only if it is not the main one.
    """

    def format(self, record: logging.LogRecord) -> str:
        first, *others = message_lines(record)
        source = f"{record.name} {record.filename}:{record.lineno}"
        if record.processName != "MainProcess":
            source += f" {record.processName}"
        emoji = LOG_EMOJI.get(record.levelname, "⚪")
        when = f"{created_at(record):%Y-%m-%d %H:%M:%S}"
        lines = [f"{when} {record.levelname:<8} {emoji} {first}  [{source}]"]
        lines += [f"    {line}".rstrip() for line in [*others, *traceback_lines(record)]]
        return "\n".join(lines)
