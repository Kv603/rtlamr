#!/usr/bin/env python3
"""Print each meter ID heard by rtlamr, then list counts from least to most frequent."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import sys

from amr.reader import stop_child


def meter_ids(value):
    ids = [item.strip() for item in value.split(",")]
    if not all(s.isascii() and s.isdecimal() and 0 < int(s) < 2**32 for s in ids):
        raise argparse.ArgumentTypeError("expected comma-separated meter IDs from 1 to 4294967295")
    return list(map(int, ids))


def meter_id(line):
    try:
        message = json.loads(line)["Message"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    if isinstance(message, dict):
        for field in ("EndpointID", "ERTSerialNumber", "ID"):
            ident = message.get(field)
            if type(ident) is int and 0 < ident < 2**32:
                return ident
    return None


def main(argv=None):
    local = Path(__file__).resolve().parent / "bin" / ("rtlamr.exe" if os.name == "nt" else "rtlamr")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-filterid", "--filterid", "--filter-id", type=meter_ids, action="extend",
                        default=[], metavar="IDS", help="only these IDs, comma-separated or repeated")
    parser.add_argument("-msgtype", "--msgtype", default="scm,scm+,idm",
                        help="message types passed to rtlamr (default: %(default)s)")
    parser.add_argument("--seconds", type=int, default=120, help="watch duration (default: 120)")
    parser.add_argument("--reader", default=str(local) if local.is_file() else "rtlamr",
                        help="rtlamr executable (default: local bin directory, then PATH)")
    parser.add_argument("-server", "--server", default="127.0.0.1:1234",
                        help="rtl_tcp host:port (default: %(default)s)")
    args = parser.parse_args(argv)
    if args.seconds <= 0:
        parser.error("--seconds must be positive")

    ids = set(args.filterid)
    command = [args.reader, "-format=json", f"-duration={args.seconds}s",
               f"-msgtype={args.msgtype}", f"-server={args.server}"]
    if ids:
        command.append("-filterid=" + ",".join(map(str, sorted(ids))))
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("RTLAMR_")}
    counts = Counter()
    try:
        child = subprocess.Popen(command, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, env=env)
    except OSError as exc:
        parser.error(f"cannot start {args.reader}: {exc}")

    with child:
        try:
            for line in child.stdout:
                ident = meter_id(line)
                if ident is not None and (not ids or ident in ids):
                    counts[ident] += 1
                    print(ident, flush=True)
            status = child.wait()
        except KeyboardInterrupt:
            status = 130
        finally:
            stop_child(child)

    print("\nCount\tMeter ID")
    for count, ident in sorted((n, i) for i, n in counts.items()):
        print(f"{count}\t{ident}")
    return status


if __name__ == "__main__":
    sys.exit(main())
