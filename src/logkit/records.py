"""Text taken from log records, shared by the terminal and the file output."""

import logging
import re
import traceback
from datetime import datetime, timedelta, timezone

# Log times are shown in Korean Standard Time regardless of the server's timezone.
KST = timezone(timedelta(hours=9))

# Color and cursor codes that some libraries put into their messages.
_ESCAPE_CODES = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def created_at(record: logging.LogRecord) -> datetime:
    """Return the time a record was created, in KST."""
    return datetime.fromtimestamp(record.created, KST)


def message_lines(record: logging.LogRecord) -> list[str]:
    """Return the message as at least one line, without color codes or blank ends."""
    text = _ESCAPE_CODES.sub("", record.getMessage()).expandtabs(4)
    return text.rstrip().lstrip("\r\n").splitlines() or [""]


def exception_of(record: logging.LogRecord) -> BaseException | None:
    """Return the exception logged with a record, if any."""
    # exc_info is (None, None, None) when exc_info=True is used outside an except block.
    return record.exc_info[1] if record.exc_info else None


def traceback_lines(record: logging.LogRecord) -> list[str]:
    """Return the full traceback logged with a record, then its stack_info."""
    lines: list[str] = []
    if exception_of(record) is not None:
        lines += "".join(traceback.format_exception(*record.exc_info)).splitlines()
    if record.stack_info:
        lines += record.stack_info.splitlines()
    return lines
