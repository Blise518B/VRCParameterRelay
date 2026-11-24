"""Hermetic test: the windowed build's log file is capped.

1.6.0 could log a line per grey control every 10 s, and one user's log
grew to 59 MB. The log now moves to .log.1 past LOG_MAX_BYTES (one older
part kept), is written as UTF-8, and Export debug log still shows the
lead-up right after a roll-over. Runs in a throwaway data folder; safe to
run while VRChat is open. Exits 0 on success.
"""
from __future__ import annotations

import logging
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
DATA = Path(tempfile.mkdtemp(prefix="vrcpr-logcap-"))
os.environ["VRC_PARAMETER_RELAY_DATA_DIR"] = str(DATA)

from vrc_parameter_relay import debug_export  # noqa: E402
from vrc_parameter_relay.__main__ import LOG_FILE, LOG_MAX_BYTES, setup_logging  # noqa: E402

LINE = "x" * 200


def check(desc: str, cond: bool, detail: str = "") -> None:
    if not cond:
        print(f"FAIL {desc}" + (f" ({detail})" if detail else ""))
        sys.exit(1)
    print(f"OK   {desc}")


def main() -> None:
    check("the export reads the same file the app writes", LOG_FILE == debug_export.LOG_FILE)
    log_path, older = DATA / LOG_FILE, DATA / (LOG_FILE + ".1")

    # an old, oversized log from 1.6.0 is already there
    log_path.write_bytes(b"old line\n" * ((LOG_MAX_BYTES + 100_000) // 9))

    real_stderr = sys.stderr
    sys.stderr = None  # what the windowed build has
    try:
        setup_logging()
    finally:
        sys.stderr = real_stderr
    log = logging.getLogger("vrc_parameter_relay.test")

    log.info("first line after start — with a dash")
    check("an oversized old log is moved aside at once",
          older.is_file() and log_path.stat().st_size < 1000,
          f"{log_path.stat().st_size} bytes")
    check("written as UTF-8", "with a dash".encode() in log_path.read_bytes()
          and "—".encode("utf-8") in log_path.read_bytes())

    # about 2.5 x the cap of chatter
    per_line = len(LINE) + 60
    for i in range(int(LOG_MAX_BYTES * 2.5) // per_line):
        log.info("%06d %s", i, LINE)
    log.info("the last line")
    for h in logging.getLogger().handlers:
        h.flush()
    sizes = (log_path.stat().st_size, older.stat().st_size)
    check("the log stays under the cap", sizes[0] <= LOG_MAX_BYTES, str(sizes))
    check("one older part, also under the cap", sizes[1] <= LOG_MAX_BYTES, str(sizes))
    check("no third part", not (DATA / (LOG_FILE + ".2")).exists())
    check("the old 1.6.0 log is gone by now", b"old line" not in older.read_bytes())

    # force a roll-over right now: the current part holds only a few lines
    for h in logging.getLogger().handlers:
        h.doRollover()
    log.info("just after the roll-over")
    for h in logging.getLogger().handlers:
        h.flush()
    tail = debug_export._log_tail(DATA)
    lines = tail["lines"]
    check("export: the lead-up comes from the older part",
          "from_older_part" in tail and any("the last line" in ln for ln in lines),
          str({k: v for k, v in tail.items() if k != "lines"}))
    check("export: the newest line is last", lines and "just after the roll-over" in lines[-1])
    check("export: about a tail's worth, not both whole files",
          sum(len(ln) + 1 for ln in lines) <= debug_export.LOG_TAIL_BYTES + 1000)

    logging.shutdown()
    print("\nall log cap checks passed")


if __name__ == "__main__":
    main()
