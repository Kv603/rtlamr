"""Native, loopback-only Windows USB smoke test. Never enable publishing here."""
import argparse
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

from amr.settings import load
from amr.reader import stop_child
from amr.discovery import discover
from monitor import serve

HERE = Path(__file__).resolve().parent


def legacy_meter(path):
    # Read only a literal numeric assignment. Never run or import the Perl script.
    if path.is_file():
        with path.open("rb") as script:
            for line in script:
                match = re.match(rb"""^\s*(?:my\s+)?\$METER\s*=\s*['"]?(\d+)['"]?\s*;""", line)
                if match:
                    return int(match[1])
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--meter", type=int, help="defaults to the old script's numeric meter ID")
    mode.add_argument("--discover", nargs="?", type=int, const=120, metavar="SECONDS",
                      help="list nearby meter IDs without storing consumption (default 120 seconds)")
    parser.add_argument("--device", default="0", help="RTL-SDR device index")
    parser.add_argument("--port", type=int, default=8080, help="local web port")
    parser.add_argument("--radio-port", type=int, default=1234)
    parser.add_argument("--interval-offset", type=int, metavar="SECONDS",
                        help="test a meter's five-minute phase (0–299) in a separate database")
    parser.add_argument("--config", type=Path, default=HERE/"config/monitor.toml")
    args = parser.parse_args()
    scanning = args.discover is not None
    if scanning:
        if args.discover < 1:
            parser.error("Discovery duration must be positive")
    else:
        meter = args.meter if args.meter is not None else legacy_meter(HERE.parent.parent/"scripts/oldscript.pl")
        if not meter or not 0 < meter < 2**32:
            parser.error("Supply the meter ID with --meter")
    if not 0 < args.port < 65536 or not 0 < args.radio_port < 65536 or args.port == args.radio_port:
        parser.error("Select two different ports between 1 and 65535")
    if args.interval_offset is not None and (scanning or not 0 <= args.interval_offset < 300):
        parser.error("--interval-offset requires a live test and a value from 0 to 299")
    # Use replay settings to suppress all publishers and avoid opening secrets.toml.
    cfg, _ = load(args.config, replay=True)
    reader = HERE/"bin/rtlamr.exe"
    radio = HERE/"bin/rtl-sdr/rtl_tcp.exe"
    if not reader.is_file() or not radio.is_file():
        parser.error("See the Windows section of README.md to prepare python/bin")
    for port in ([args.radio_port] if scanning else [args.radio_port, args.port]):
        try:
            with socket.socket() as check:
                check.bind(("127.0.0.1", port))
        except OSError:
            parser.error(f"Local port {port} is busy. Close the other program or select a different port.")
    directory = HERE/"data"/"windows-test"
    directory.mkdir(parents=True, exist_ok=True)
    cfg.update(reader=str(reader), server=f"127.0.0.1:{args.radio_port}")
    if scanning:
        print(f"Discovering meters for {args.discover} seconds. Publishing OFF. No consumption saved.")
    else:
        suffix = ""
        if args.interval_offset is not None:
            cfg["interval_offset"] = args.interval_offset
            suffix = f"-offset-{args.interval_offset}"
        cfg.update(meter_id=meter, port=args.port, listen="127.0.0.1", networks=[],
                   database=str(directory/f"meter-{meter}{suffix}.sqlite3"))
        print(f"Testing meter ending in {str(meter)[-4:]} with publishing OFF. Press Ctrl+C to stop.")
        print(f"http://127.0.0.1:{args.port}/   http://127.0.0.1:{args.port}/stats.html", flush=True)
    child = subprocess.Popen([str(radio), "-a", "127.0.0.1", "-p", str(args.radio_port),
                              "-d", args.device], cwd=radio.parent)
    try:
        time.sleep(1)
        if child.poll() is not None:
            sys.exit("rtl_tcp exited. Check the USB device, WinUSB driver and other SDR applications.")
        if scanning:
            discover(cfg, args.discover, directory)
        else:
            serve(cfg, {})
    finally:
        stop_child(child)


if __name__ == "__main__":
    main()
