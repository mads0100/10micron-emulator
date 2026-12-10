"""Exercise a separately supplied read-only native protocol probe over loopback."""
import argparse
from pathlib import Path
import subprocess
import sys
import threading

# Permit running this file by path from the candidate root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from emulators.tenmicron import TenMicronModel, TenMicronServer


def valid_probe_result(result):
    """Require this probe's expected output for the default synthetic model."""
    expected = {
        "Product: 10micron GM1000HPS", "Firmware: 3.4", "Controller: Q-TYPE2016",
        "RA hours: 3", "Dec degrees: 42", "Native pier: W",
        "Native status: 0 (tracking)", "Slew or settling: 0", "Leap second: 0",
    }
    return result.returncode == 0 and expected.issubset(set(result.stdout.splitlines()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", type=Path, required=True,
                        help="existing probe executable accepting HOST PORT TIMEOUT_MS")
    args = parser.parse_args()
    server = TenMicronServer(TenMicronModel())
    worker = threading.Thread(target=server.serve_forever)
    worker.start()
    try:
        result = subprocess.run([str(args.probe.resolve()), "127.0.0.1", str(server.port), "2000"],
                                capture_output=True, text=True, timeout=15)
        print(result.stdout, end="")
        print(result.stderr, end="", file=sys.stderr)
        if not valid_probe_result(result):
            print("Probe failed or returned unexpected synthetic identity/status", file=sys.stderr)
            return 1
        return 0
    finally:
        server.close()
        worker.join(timeout=3)


if __name__ == "__main__":
    raise SystemExit(main())
