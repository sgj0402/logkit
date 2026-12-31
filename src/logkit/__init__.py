"""Logging setup for experiments: call two functions once, then use ``logging`` as usual.

This docstring is the whole guide to using logkit::

    import logging

    from logkit import setup_console_logging, setup_file_logging

    logger = logging.getLogger(__name__)


    def main():
        setup_console_logging()
        setup_file_logging("results/run1/logs")
        logger.info("training started")


    if __name__ == "__main__":
        main()

Setting up
----------
* Call the two functions once, at the start of the function that the program runs. Do not
  call them at import time or in code that other programs import. Either one can be left
  out. Records logged before the setup do not reach the file.
* ``setup_console_logging()`` prints records to the terminal (stderr).
  ``setup_file_logging(log_dir)`` writes them to ``{log_dir}/rank0.log`` and returns that
  path. It creates the folder, and it appends to a file that already exists.
* In every other file, write ``logger = logging.getLogger(__name__)`` and log with it.
  logkit has no other function to call.
* Do not call ``logging.basicConfig()`` and do not add handlers: records can then be
  printed twice.
* Calling a setup function again replaces what the same function set up before. Use this
  to continue in another ``log_dir``.
* A wrong argument raises ``TypeError`` or ``ValueError`` before anything changes. A
  ``log_dir`` that is a file raises ``NotADirectoryError``.

Logging
-------
* Log with ``logger.info()``, ``logger.warning()`` and ``logger.error()``, not with
  ``print()``. Printed text is not written to the file, and it lands on the line of a
  progress bar.
* A progress bar such as tqdm's needs no extra code: records are inserted above the bar.
  Do not add ``tqdm.write()`` or a redirect helper.
* In an ``except`` block, call ``logger.exception("what failed")``. If file logging is set
  up, the terminal shows the error and the line of the program's own code that failed, and
  the file gets the full traceback. Do not put a traceback into the message yourself.
* An exception that nothing catches is logged in the same way, at CRITICAL. Do not wrap
  ``main()`` in ``try`` only to log it. This covers the main thread only: in another
  thread, catch the exception and call ``logger.exception()``.
* Ctrl+C is logged as a WARNING without a traceback.
* Messages of ``warnings.warn()`` are logged as WARNING records of the logger
  ``"py.warnings"``.

Levels
------
* The terminal and the file both show INFO and above. ``logger_levels`` changes the level
  of the loggers it names, for the terminal and for the file separately::

      setup_console_logging(logger_levels={"mylib": "WARNING"})
      setup_file_logging("results/run1/logs", logger_levels={"__main__": "DEBUG"})

* A level is an uppercase name (``"DEBUG"``, ``"INFO"``, ``"WARNING"``, ``"ERROR"``,
  ``"CRITICAL"``) or a number such as ``logging.DEBUG``. ``"debug"`` raises ``ValueError``.
* The logger of the script that is run is named ``"__main__"``, not after its file.
* A name also covers its child loggers: ``"PIL"`` covers ``"PIL.PngImagePlugin"``. If a
  library gave a child logger a higher level of its own, name that child as well to see
  its DEBUG records.
* ``"root"`` covers every logger that is not named. ``{"root": "WARNING", "__main__": "INFO"}``
  shows INFO and above from the script and WARNING and above from everything else.
* Loggers that are not named create no DEBUG records. The debug logs of a library are kept
  only if the library or ``"root"`` is set to ``"DEBUG"``.
* Do not call ``setLevel()`` on a logger named in ``logger_levels``. logkit sets its level.
* To hide warnings on the terminal, pass ``logger_levels={"py.warnings": "ERROR"}``.

Reading the output
------------------
* Terminal: ``14:30:00  training started``. A row without a time continues the record
  above it. WARNING and above have a colored bar and the level name. If stderr is not a
  terminal (a pipe or a file), the same text is written without colors or cursor codes.
* File: every line that starts with a date is a new record. Further lines of a message and
  tracebacks are indented by four spaces::

      2026-09-21 14:30:00 INFO     🟢 training started  [__main__ train.py:11]
      2026-09-21 14:34:52 ERROR    🔴 evaluation failed  [__main__ train.py:27]
          Traceback (most recent call last):
            ...
          ValueError: no labels

  The third word is the level, and the brackets at the end hold the logger, the file and
  the line of the call. To find problems, look for ``WARNING``, ``ERROR`` and ``CRITICAL``
  as the third word.
* Times are in KST (UTC+9) on every machine.
* A run that uses the same file again continues after a blank line. At 20 MB the file is
  renamed to ``rank0.log.1`` and a new ``rank0.log`` is started; a higher number is older.

Distributed runs
----------------
* Every process passes its rank as an ``int`` and the same ``log_dir``::

      rank = int(os.environ.get("RANK", 0))  # e.g. set by torchrun
      setup_console_logging(rank=rank)
      setup_file_logging("results/run1/logs", rank=rank)

* Each rank writes its own ``rank{N}.log``. On the terminal, rank 0 prints INFO and above.
  The other ranks print only ERROR and above, as ``ERROR [rank 1] ...``, whatever
  ``logger_levels`` says.
* ``rank="1"`` raises ``TypeError``. An environment variable is a string, so convert it
  with ``int()``.
"""

from .logger import setup_console_logging, setup_file_logging

__all__ = ["setup_console_logging", "setup_file_logging"]
