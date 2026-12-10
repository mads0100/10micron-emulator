"""Optional loopback smoke for separately installed MW4 and PySide6 components."""
from pathlib import Path
import argparse
import socket
import sys
import tempfile
from threading import Thread
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PySide6.QtCore import QCoreApplication
from mw4.mountcontrol.firmware import Firmware
from mw4.mountcontrol.obsSite import ObsSite
from emulators.tenmicron import ManualClock, TenMicronModel, TenMicronServer
from pointing_check import pointing_matches


class PointingModel(TenMicronModel):
    def __init__(self, clock, inject_wrong_pointing):
        super().__init__(clock.now)
        self.inject_wrong_pointing = inject_wrong_pointing

    def handle(self, command):
        reply, close = super().handle(command)
        if self.inject_wrong_pointing and command == b":Ginfo#" and reply:
            fields = reply.split(b",")
            fields[0] = b"9.0"  # Deliberate, plausible wrong RA for the negative control.
            reply = b",".join(fields)
        return reply, close


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inject-wrong-pointing", action="store_true", help="negative test only")
    parser.add_argument("--scenario", choices=("complete", "pier_change_while_settling", "refuse",
                                              "same_side_complete", "stall", "wrong_target_complete"),
                        default="complete", help="flip scenario; non-default values are negative controls")
    args = parser.parse_args()
    app = QCoreApplication([])
    clock = ManualClock()
    model = PointingModel(clock, args.inject_wrong_pointing)
    model.set_scenario(args.scenario)
    model.state.latitude_degrees = -12.5
    model.state.longitude_degrees = 45.25
    server = TenMicronServer(model)
    worker = Thread(target=server.serve_forever)
    worker.start()
    try:
        with tempfile.TemporaryDirectory(prefix="mw4-emulator-smoke-") as temporary:
            parent = SimpleNamespace(config=SimpleNamespace(hostAddress="127.0.0.1", port=server.port),
                                     loggingTrace=False, mountIsUp=True, pathToData=Path(temporary))
            firmware, site = Firmware(parent), ObsSite(parent)
            firmware_ok, location_ok, pointing_ok = firmware.poll(), site.getLocation(), site.pollPointing()
            good = (firmware_ok and location_ok and pointing_ok and pointing_matches(site, 3.0, 42.0, "W") and
                    abs(site.location.latitude.degrees + 12.5) < 1e-6 and
                    abs(site.location.longitude.degrees + 45.25) < 1e-6)
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as client:
                client.settimeout(2)
                for command, expected in ((b":Sr08:30:00#", b"1"), (b":Sd-20*00:00#", b"1"),
                                          (b":MS#", b"0")):
                    client.sendall(command)
                    good = (client.recv(1) == expected) and good
                good = bool(site.pollPointing() and pointing_matches(site, 8.5, -20.0, "W") and good)
                client.sendall(b":FLIP#")
                reply = client.recv(1)
                if args.scenario == "pier_change_while_settling" and reply == b"1":
                    for advance, expected in ((1.0, ("W", 6, 1)), (1.5, ("E", 0, 1))):
                        clock.advance(advance)
                        client.sendall(b":Ginfo#")
                        data = b""
                        while not data.endswith(b"#") and len(data) < 4096:
                            chunk = client.recv(4096)
                            if not chunk:
                                break
                            data += chunk
                        fields = data.decode("ascii").rstrip("#").split(",")
                        raw = (fields[2], int(fields[6]), int(fields[7])) if len(fields) >= 8 else None
                        polled = site.pollPointing()
                        parsed = (site.pierside, site.status, int(site.statusSlew)) if polled else None
                        good = bool(good and raw == expected and parsed == expected and
                                    not pointing_matches(site, 8.5, -20.0, "E"))
                    clock.advance(1.5)
                else:
                    clock.advance(4.0)
                good = bool(reply == b"1" and site.pollPointing() and
                            pointing_matches(site, 8.5, -20.0, "E") and good)
            print(f"firmware={firmware_ok} location={location_ok} pointing={pointing_ok} verified={good}")
            return 0 if good else 1
    finally:
        server.close()
        worker.join(3)
        app.quit()


if __name__ == "__main__":
    raise SystemExit(main())
