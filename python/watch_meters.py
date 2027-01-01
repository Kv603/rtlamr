#!/usr/bin/env python3
"""Print meter IDs, message types and checksum status, then summarize counts by type."""
import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import subprocess
import sys

from amr.reader import stop_child

# The bundled parsers discard failed checksums (or R900 parity) before emitting JSON.
CHECKED_TYPES = {name.lower(): name for name in ("SCM", "SCM+", "IDM", "NetIDM", "R900", "R900BCD")}


def summary_types(selection):
    # Match rtlamr's expansion of -msgtype=all, preserving explicit selection order.
    if selection.lower() == "all":
        return ["SCM", "SCM+", "IDM", "R900"]
    return list(dict.fromkeys(CHECKED_TYPES.get(s.lower(), s) for s in selection.split(",")))


def checksum_status(packet, kind):
    # Some readers can supply an explicit verdict. A numeric CRC is not a verdict.
    valid = packet.get("ChecksumValid", packet["Message"].get("ChecksumValid"))
    if isinstance(valid, bool):
        return "valid" if valid else "invalid"
    return "valid" if kind in CHECKED_TYPES.values() else "unknown"


def meter_ids(value):
    ids = [item.strip() for item in value.split(",")]
    if not all(s.isascii() and s.isdecimal() and 0 < int(s) < 2**32 for s in ids):
        raise argparse.ArgumentTypeError("expected comma-separated meter IDs from 1 to 4294967295")
    return list(map(int, ids))


def reading(line):
    try:
        packet = json.loads(line)
        kind, message = packet["Type"], packet["Message"]
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    if not isinstance(kind, str) or not kind or not isinstance(message, dict):
        return None
    kind = CHECKED_TYPES.get(kind.lower(), kind)
    for field in ("EndpointID", "ERTSerialNumber", "ID"):
        ident = message.get(field)
        if type(ident) is int and 0 < ident < 2**32:
            return ident, kind, checksum_status(packet, kind)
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
    columns = summary_types(args.msgtype)
    counts = defaultdict(Counter)
    try:
        child = subprocess.Popen(command, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, env=env)
    except OSError as exc:
        parser.error(f"cannot start {args.reader}: {exc}")

    with child:
        try:
            for line in child.stdout:
                record = reading(line)
                if record is None:
                    continue
                ident, kind, checksum = record
                if ids and ident not in ids:
                    continue
                if kind not in columns:
                    columns.append(kind)
                counts[ident][kind] += 1
                print(ident, kind, f"checksum={checksum}", sep="\t", flush=True)
            status = child.wait()
        except KeyboardInterrupt:
            status = 130
        finally:
            stop_child(child)

    print("\nCount", "Meter ID", *columns, sep="\t")
    for total, ident in sorted((by_type.total(), i) for i, by_type in counts.items()):
        print(total, ident, *(counts[ident][kind] for kind in columns), sep="\t")
    return status


if __name__ == "__main__":
    sys.exit(main())
