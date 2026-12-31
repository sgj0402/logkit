# logkit

Logging setup for experiments. Terminal output and file output are configured separately, and in distributed training each rank writes its own log file.

## Requirements

Python 3.11 or later. There are no external dependencies.

## Installation

```bash
pip install "git+https://github.com/sgj0402/logkit.git"
```

## Quick start

```python
import logging

from logkit import setup_console_logging, setup_file_logging

logger = logging.getLogger(__name__)


def main():
    setup_console_logging()
    setup_file_logging("results/run1/logs")
    logger.info("training started")


if __name__ == "__main__":
    main()
```

After the setup, use `logging` as usual. Running the code above as `train.py` gives the following output.

Terminal:

```
2026-09-21 (월)
14:30:00  Logging to results/run1/logs/rank0.log
14:30:00  training started
```

`results/run1/logs/rank0.log`:

```
2026-09-21 14:30:00 INFO     🟢 Logging to results/run1/logs/rank0.log  [logkit.logger logger.py:146]
2026-09-21 14:30:00 INFO     🟢 training started  [__main__ train.py:11]
```

## Log format

The terminal output is for watching a run, and the file is for searching it later. Both show times in KST (UTC+9), whatever the time zone of the server is.

### Terminal

```
2026-09-21 (월)
14:31:12  epoch 1 loss=2.3145 acc=41.2
14:32:52  ▌ WARNING skipping 3 damaged images
          ▌ img_0231.png, img_0498.png, img_1127.png
```

- The date is printed at the start and whenever it changes. The weekday is in Korean: `월` is Monday.
- A row with a time starts a new record. A row without a time continues the record above it.
- WARNING gets a yellow bar and the level name, and ERROR and CRITICAL get a red bar and the level name. INFO prints only the message, and DEBUG prints only the message in gray.
- A long message wraps at the width of the terminal.
- While a progress bar such as tqdm's is on the screen, records are inserted above it. The bar stays at the bottom of the screen.
- `print` can be used alongside logging, but what it prints is not written to the log file. While a progress bar is on the screen, printed text lands on the line of the bar, so use `logger.info` there.
- When the output goes to a file or to another program, only the text is printed, without colors or wrapping. To turn off colors in a terminal as well, set the environment variable `NO_COLOR=1`.

### File

```
{date} {time} {level} {emoji} {message}  [{logger} {file}:{line}]
```

- A line that starts with a date is a new record. The other lines of a multi-line message and the lines of a traceback are indented by four spaces.
- A record from a child process also names the process, as in `[train train.py:12 SpawnProcess-1]`.

| Level | DEBUG | INFO | WARNING | ERROR | CRITICAL |
|---|---|---|---|---|---|
| Emoji | 🔵 | 🟢 | 🟡 | 🔴 | 🟣 |

## Log levels

Both the terminal and the file show INFO and above by default. To show a logger at a different level, list it in `logger_levels`. Each function takes its own `logger_levels`, so the same logger can have one level on the terminal and another in the file.

```python
setup_console_logging(logger_levels={"mylib": "WARNING"})
setup_file_logging("results/run1/logs", logger_levels={"__main__": "DEBUG", "mylib": "DEBUG"})
```

With this setup, each logger is shown as follows.

| Logger | Terminal | File |
|---|---|---|
| `__main__` | INFO and above | DEBUG and above |
| `mylib` and its child loggers | WARNING and above | DEBUG and above |
| Every other logger | INFO and above | INFO and above |

- Write a level as an uppercase name such as `"DEBUG"` or as a number such as `logging.DEBUG`. A lowercase name such as `"debug"` raises `ValueError`.
- A logger name also covers its child loggers. For example, `"PIL"` also covers `"PIL.PngImagePlugin"`.
- In the script that you run, a logger made with `logging.getLogger(__name__)` is named `"__main__"`.
- `"root"` applies to every logger that is not listed. For example, `{"root": "WARNING", "__main__": "INFO"}` shows INFO and above for `__main__` only, and WARNING and above for all other loggers.
- Unless you change `"root"`, loggers that are not listed do not create DEBUG records, so the debug logs of third-party libraries are not kept.
- logkit manages the level of every logger listed in `logger_levels`. Do not change the level of these loggers with `setLevel()`.

## Distributed training

```python
import os

rank = int(os.environ.get("RANK", 0))  # e.g. set by torchrun
setup_console_logging(rank=rank)
setup_file_logging("results/run1/logs", rank=rank)
```

Every rank writes its own `rank{N}.log` file in the same folder. On the terminal, rank 0 prints INFO and above. The other ranks print only ERROR and above, tagged with their rank, whatever `logger_levels` says.

```
14:30:00  ▌ ERROR [rank 1] something failed
```

`rank` must be an integer. Environment variables are strings, so convert the value with `int()` as shown above. Passing the string itself raises `TypeError`.

## Exceptions and warnings

### Uncaught exceptions

An uncaught exception in the main thread is logged at the CRITICAL level. The terminal shows the error message and the place where your own code failed, and the log file gets the full traceback.

```
14:34:52  ▌ CRASHED JSONDecodeError
          ▌ Expecting ',' delimiter: line 3 column 2 (char 32)
          ▌
          ▌ train.py:44  main
          ▌ train.py:23  evaluate
          ▌   21 def evaluate(label_file):
          ▌   22     text = Path(label_file).read_text(encoding="utf-8")
          ▌ ❱ 23     labels = json.loads(text)
          ▌   라이브러리 내부 3단계 숨김
          ▌
          ▌ 4분 52초 실행 · 전체 traceback은 rank0.log
```

- The notes that logkit adds are in Korean. `라이브러리 내부 3단계 숨김` means that 3 calls inside libraries are hidden. `4분 52초 실행 · 전체 traceback은 rank0.log` means that the program ran for 4 minutes 52 seconds and that the full traceback is in `rank0.log`.
- Code of the standard library and of installed packages is hidden.
- If an earlier error led to this one, as with `raise ... from ...`, the location and message of the earlier error are also printed, in one line that starts with `앞선 에러` (earlier error).
- An exception logged with `logger.exception()` is shortened in the same way.
- If file logging is not set up, or if `logger_levels` keeps the exception out of the file, the terminal prints the full traceback.

A KeyboardInterrupt, for example from Ctrl+C, is an intentional stop, so it is logged as a WARNING without a traceback.

```
14:34:52  ▌ WARNING Interrupted by user (KeyboardInterrupt)
```

If only file logging is set up, without terminal logging, the exception is written to the file and Python's default traceback is also printed on the terminal. Exceptions raised in threads other than the main thread are not logged.

### Warnings from `warnings`

Warnings raised with `warnings.warn()`, such as `UserWarning` and `RuntimeWarning`, are logged as WARNING records of the `py.warnings` logger. To hide them on the terminal, raise the level of this logger.

```python
setup_console_logging(logger_levels={"py.warnings": "ERROR"})
```

## Log files

`log_dir` is handled as follows.

- If it does not exist, it is created together with its parent folders.
- If it exists, it is used as it is. If the log file of the same rank already exists, a blank line is added and the new records follow it.
- `~` becomes the home folder, and a relative path becomes an absolute path based on the current working directory.

When a log file reaches 20 MB, logging continues in a new file. The current file is `rank0.log`, and the earlier files are `rank0.log.1`, `rank0.log.2`, and so on; a higher number means older records. Up to 9999 earlier files are kept.

## API

### `setup_console_logging(rank=0, logger_levels=None)`

Prints logs to the terminal (stderr).

| Argument | Type | Default | Description |
|---|---|---|---|
| `rank` | `int` | `0` | Rank of the process in distributed training. A rank other than 0 prints only ERROR and above, tagged with the rank. |
| `logger_levels` | `dict[str, int \| str] \| None` | `None` | Level of each listed logger on the terminal. |

### `setup_file_logging(log_dir, rank=0, logger_levels=None) -> Path`

Writes logs to `{log_dir}/rank{rank}.log` and returns the path of the log file.

| Argument | Type | Default | Description |
|---|---|---|---|
| `log_dir` | `str \| Path` | required | Folder for the log files. |
| `rank` | `int` | `0` | Rank of the process in distributed training. Each rank gets its own file. |
| `logger_levels` | `dict[str, int \| str] \| None` | `None` | Level of each listed logger in the file. |

### Common behavior

- Both functions set the root logger to INFO (or to the level given for `"root"`), and send `warnings` messages and uncaught exceptions to the logs.
- Calling the same function again replaces its earlier setup, so no record is printed twice. A logger that is no longer in `logger_levels` goes back to the level it had before.
- If an argument is invalid, the error is raised before the setup changes.

## Errors

| Situation | Exception |
|---|---|
| `log_dir` is an empty string | `ValueError` |
| The `log_dir` path is a file, not a folder | `NotADirectoryError` |
| A logger name in `logger_levels` is an empty string | `ValueError` |
| A level name in `logger_levels` is unknown (e.g. `"debug"`) | `ValueError` |
| A level in `logger_levels` is neither a name nor an integer (e.g. `None`) | `TypeError` |
| `rank` is not an integer (e.g. `"0"`) | `TypeError` |
