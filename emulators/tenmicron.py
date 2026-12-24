#!/usr/bin/env python3
"""Independent, stateful 10Micron protocol emulator.

This models controller-visible physical state, not the driver's definition of
success.  It defaults to loopback and never opens an outbound connection.
"""

from __future__ import annotations

import argparse
import signal
import re
import json
import math
import socket
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional


SIDEREAL_DAY_SECONDS = 86164.0905
CONTROLLER_HOURS_TO_UTC = 5
UNIX_EPOCH_JULIAN_DATE = 2440587.5
# One degree of right-ascension axis travel is four minutes of tracking.
# Measured on one GM2000HPS (firmware 3.1.16); see PROTOCOL.md.
SECONDS_PER_AXIS_DEGREE = 240.0
HALF_TURN_SECONDS = 180.0 * SECONDS_PER_AXIS_DEGREE


def format_degrees(value: float) -> str:
    """Format a synthetic site coordinate in the fixture's degree convention."""
    tenths = round(abs(value) * 36000)
    degrees, remainder = divmod(tenths, 36000)
    minutes, seconds = divmod(remainder, 600)
    sign = "-" if value < 0 else "+"
    return f"{sign}{degrees:03d}:{minutes:02d}:{seconds / 10:04.1f}#"


@dataclass
class ManualClock:
    value: float = 0.0

    def now(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("time cannot move backwards")
        self.value += seconds


@dataclass
class ControllerState:
    ra_hours: float = 3.0
    dec_degrees: float = 42.0
    pier_side: str = "W"
    az_degrees: float = 180.0
    alt_degrees: float = 45.0
    julian_date: float = 2461318.0
    hours_to_utc: float = CONTROLLER_HOURS_TO_UTC
    status: int = 0
    slew_or_settling: int = 0
    slew_limit_degrees: int = 3
    tracking_limit_degrees: int = 4
    unattended_flip: int = 0
    target_side: int = 2
    # What-if time to the flip limit from the present axis position.  It is
    # the model's right-ascension axis angle, four minutes per degree, and it
    # stays directly settable for fixtures.
    tracking_end_seconds: float = 711.0 * 60.0
    # Fixture value for the park position (the single measured park reading).
    park_tracking_end_seconds: float = 83.0 * 60.0
    low_limit_degrees: int = -5
    high_limit_degrees: int = 90
    # Fixture: altitude change of the target while tracking.  There is no sky
    # model; a negative rate makes the target sink toward the low limit.
    altitude_rate_degrees_per_hour: float = 0.0
    # Tracking stopped this far above the low limit in the one measurement.
    low_limit_stop_margin_degrees: float = 0.16
    # Assumption: the status after that stop was not reported.
    low_limit_stop_status: int = 7
    latitude_degrees: float = 0.0
    longitude_degrees: float = 0.0
    temperature_c: float = 8.5
    pressure_hpa: float = 980.2
    product: str = "10micron GM1000HPS"
    firmware: str = "3.4"
    controller: str = "Q-TYPE2016"
    mac: str = "02:11:22:33:44:55"
    wol: str = "1"
    apo: str = "N"
    scenario: str = "complete"
    operation_started: Optional[float] = None
    operation_target_pier: Optional[str] = None
    motion_seconds: float = 2.0
    settle_seconds: float = 1.0
    command_count: int = 0
    target_ra_hours: float = 3.0
    target_dec_degrees: float = 42.0
    unsupported: list[str] = field(default_factory=list)


class TenMicronModel:
    """Controller state machine with explicitly selectable physical outcomes."""

    SCENARIOS = {
        "complete", "refuse", "refuse_changed", "lost_reply_complete",
        "lost_reply_unchanged", "stall", "same_side_complete",
        "wrong_target_complete", "tracking_off_complete",
        "pier_change_while_settling",
    }

    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 logger: Optional[Callable[[dict], None]] = None):
        self.clock = clock
        self.state = ControllerState()
        self.logger = logger or (lambda event: None)
        self.lock = threading.RLock()
        self._last_update = clock()

    def set_scenario(self, name: str) -> None:
        if name not in self.SCENARIOS:
            raise ValueError(f"unsupported scenario: {name}")
        with self.lock:
            self.state.scenario = name

    def snapshot(self) -> dict:
        with self.lock:
            self._advance()
            return asdict(self.state)

    def _advance(self) -> None:
        now = self.clock()
        elapsed = max(0.0, now - self._last_update)
        self._last_update = now
        s = self.state
        if s.status == 0:
            s.julian_date += elapsed / 86400.0
            tracked = elapsed
            if s.operation_started is None:
                # The altitude limits are independent of :Gmte#: tracking
                # stops at the low limit while the flip-limit time is large.
                floor = self._low_limit_stop_altitude()
                rate = s.altitude_rate_degrees_per_hour / 3600.0
                if s.alt_degrees <= floor:
                    tracked = 0.0
                elif rate < 0:
                    tracked = min(elapsed, (s.alt_degrees - floor) / -rate)
                s.alt_degrees += rate * tracked
                if tracked < elapsed:
                    s.alt_degrees = min(s.alt_degrees, floor)
                    s.status = s.low_limit_stop_status
                    self.logger({"kind": "physical", "event": "low_limit_tracking_stop",
                                 "state": asdict(s)})
            s.tracking_end_seconds = max(0.0, s.tracking_end_seconds - tracked)
        if s.operation_started is None or s.scenario == "stall":
            return
        age = now - s.operation_started
        if age < s.motion_seconds:
            s.status, s.slew_or_settling = 6, 1
            return
        if age < s.motion_seconds + s.settle_seconds:
            if s.scenario == "pier_change_while_settling":
                s.pier_side = s.operation_target_pier or s.pier_side
            s.status, s.slew_or_settling = 0, 1
            return
        if s.scenario not in {"same_side_complete", "lost_reply_unchanged"}:
            s.pier_side = s.operation_target_pier or s.pier_side
        if s.scenario == "wrong_target_complete":
            s.ra_hours = (s.ra_hours + 1.0) % 24.0
        s.status = 7 if s.scenario == "tracking_off_complete" else 0
        if s.status == 0:
            # Model assumption: a successful flip establishes a fresh,
            # comfortably valid post-flip boundary. 711 minutes is a test
            # fixture value, not a claim about firmware's exact calculation.
            s.tracking_end_seconds = 711.0 * 60.0
        s.slew_or_settling = 0
        s.operation_started = None
        s.operation_target_pier = None
        self.logger({"kind": "physical", "event": "operation_finished", "state": asdict(s)})

    def _low_limit_stop_altitude(self) -> float:
        s = self.state
        return s.low_limit_degrees + s.low_limit_stop_margin_degrees

    def _move_axis(self, seconds: float) -> None:
        """Shift the what-if flip-limit time by an axis movement.

        Assumption: a position past either end of the axis range is reached
        on the other pier side, half a turn away.  Which side real firmware
        prefers where both are possible is not modeled.
        """
        s = self.state
        value = s.tracking_end_seconds + seconds
        longest = HALF_TURN_SECONDS + s.tracking_limit_degrees * SECONDS_PER_AXIS_DEGREE
        if value < 0 or value > longest:
            value += HALF_TURN_SECONDS if value < 0 else -HALF_TURN_SECONDS
            s.pier_side = "E" if s.pier_side == "W" else "W"
        s.tracking_end_seconds = min(max(value, 0.0), longest)

    def handle(self, command: bytes) -> tuple[Optional[bytes], bool]:
        """Return (reply, close_connection). None means deliberately no reply."""
        text = command.decode("ascii", errors="strict")
        with self.lock:
            self._advance()
            s = self.state
            s.command_count += 1
            if text == ":U2#":
                return b"", False
            if text == ":GR#":
                # Synthetic right ascension in 10Micron ultra-precision LX200 format.
                centiseconds = round((s.ra_hours % 24.0) * 360000) % 8640000
                hours, remainder = divmod(centiseconds, 360000)
                minutes, remainder = divmod(remainder, 6000)
                seconds, fraction = divmod(remainder, 100)
                return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{fraction:02d}#".encode(), False
            if text == ":GD#":
                # Synthetic declination, high precision, in LX200-compatible format.
                centiseconds = round(abs(s.dec_degrees) * 360000)
                degrees, remainder = divmod(centiseconds, 360000)
                minutes, remainder = divmod(remainder, 6000)
                seconds, fraction = divmod(remainder, 100)
                sign = "-" if s.dec_degrees < 0 else "+"
                return f"{sign}{degrees:02d}*{minutes:02d}:{seconds:02d}.{fraction:02d}#".encode(), False
            if text.startswith((":Sg", ":St")):
                match = re.fullmatch(r":S([gt])([+-]?)(\d{2,3})\*(\d{2})(?::(\d{2})(?:\.(\d))?)?#", text)
                if not match:
                    return b"0", False
                axis, sign, degrees, minutes, seconds, tenths = match.groups()
                degrees, minutes = int(degrees), int(minutes)
                seconds = int(seconds or 0) + int(tenths or 0) / 10
                limit = 180 if axis == "g" else 90
                if degrees > limit or minutes >= 60 or seconds >= 60 or (degrees == limit and (minutes or seconds)):
                    return b"0", False
                value = degrees + minutes / 60 + seconds / 3600
                if sign == "-":
                    value = -value
                if axis == "g":
                    s.longitude_degrees = value  # protocol longitude: west-positive
                else:
                    s.latitude_degrees = value
                return b"1", False
            if text.startswith(":SG"):
                match = re.fullmatch(r":SG([+-]\d{1,2}(?:\.\d)?)#", text)
                if not match:
                    return b"0", False
                offset = float(match.group(1))
                if not math.isfinite(offset) or not -14 <= offset <= 14:
                    return b"0", False
                s.hours_to_utc = offset
                return b"1", False
            if text == ":GG#":
                minutes = round(abs(s.hours_to_utc) * 60)
                hours, minutes = divmod(minutes, 60)
                sign = "-" if s.hours_to_utc < 0 else "+"
                return f"{sign}{hours:02d}:{minutes:02d}:00.0#".encode(), False
            if text in {":GL#", ":GC#"} or text.startswith((":SL", ":SC")):
                utc_seconds = round((s.julian_date - UNIX_EPOCH_JULIAN_DATE) * 86400)
                local_time = datetime.fromtimestamp(
                    utc_seconds, timezone(timedelta(hours=-s.hours_to_utc)))
                if text in {":GL#", ":GC#"}:
                    value = local_time.strftime("%H:%M:%S" if text == ":GL#" else "%Y-%m-%d")
                    return f"{value}#".encode(), False
                try:
                    if text.startswith(":SL"):
                        match = re.fullmatch(r":SL(\d{2}):(\d{2}):(\d{2})#", text)
                        if not match:
                            return b"0", False
                        hour, minute, second = map(int, match.groups())
                        local_time = local_time.replace(hour=hour, minute=minute, second=second)
                    else:
                        match = re.fullmatch(r":SC(\d{4})-(\d{2})-(\d{2})#", text)
                        if not match:
                            return b"0", False
                        year, month, day = map(int, match.groups())
                        local_time = local_time.replace(year=year, month=month, day=day)
                except ValueError:
                    return b"0", False
                s.julian_date = local_time.timestamp() / 86400 + UNIX_EPOCH_JULIAN_DATE
                return b"1", False
            fixed = {
                ":GT#": "60.0#",  # fixed synthetic tracking frequency
                ":modelcnt#": "0#", ":getalst#": "0#",  # no modeled alignment data
                ":GVP#": f"{s.product}#", ":GVN#": f"{s.firmware}#",
                ":GVZ#": f"{s.controller}#", ":GVD#": "Jan 01 2020#",
                ":GVT#": "00:00:00#", ":WSG#": "0#",
                ":Ggui#": "7.5#",
                ":GRTMP#": f"{s.temperature_c:+.1f}#", ":GRPRS#": f"{s.pressure_hpa:.1f}#",
                ":Gt#": format_degrees(s.latitude_degrees), ":Gg#": format_degrees(s.longitude_degrees),
                ":Gev#": "+300.0#", ":GMF#": "1#",
                ":GMAC#": f"{s.mac}#", ":GWOL#": f"{s.wol}#",
                ":GAPO#": f"{s.apo}#",
                # Fixed synthetic values for client parsing, not measured time or satellite state.
                ":GS#": "00:00:00#", ":GDUT#": "+0.0#", ":TLESCK#": "E#",
                # Encoder-like fields are placeholders derived from synthetic pointing;
                # zero errors are not a physical pointing-accuracy claim.
                ":GaE#": f"0,{s.ra_hours * 15:.6f},0.0,{s.dec_degrees:.6f},0.0#",
            }
            if text in fixed:
                return fixed[text].encode(), False
            if text == ":Ginfo#":
                payload = (f"{s.ra_hours:.8f},{s.dec_degrees:.8f},{s.pier_side},"
                           f"{s.az_degrees:.3f},{s.alt_degrees:.3f},"
                           f"{s.julian_date:.8f},{s.status},{s.slew_or_settling}#")
                return payload.encode(), False
            if text == ":Glms#":
                return f"{s.slew_limit_degrees}#".encode(), False
            if text == ":Glmt#":
                return f"{s.tracking_limit_degrees}#".encode(), False
            if text == ":Gmte#":
                # Whole minutes, four digits.  Rounding down is an assumption.
                # The value is reported in every state, parked included, and
                # takes no account of the altitude limits.
                return f"{int(s.tracking_end_seconds // 60):04d}#".encode(), False
            if text == ":GA#":
                tenths = round(abs(s.alt_degrees) * 36000)
                degrees, remainder = divmod(tenths, 36000)
                minutes, seconds = divmod(remainder, 600)
                sign = "-" if s.alt_degrees < 0 else "+"
                return f"{sign}{degrees:02d}*{minutes:02d}:{seconds / 10:04.1f}#".encode(), False
            if text == ":Go#":
                return f"{s.low_limit_degrees:+03d}#".encode(), False
            if text == ":Gh#":
                return f"{s.high_limit_degrees:+03d}#".encode(), False
            if text.startswith((":So", ":Sh")):
                match = re.fullmatch(r":S([oh])([+-]?\d{1,2})#", text)
                if not match:
                    return b"0", False
                value = int(match.group(2))
                if match.group(1) == "o":
                    if not -5 <= value <= 45:
                        return b"0", False
                    s.low_limit_degrees = value
                else:
                    # Stored only: no effect on :Gmte# (measured) and no
                    # tracking stop at the high limit (not measured).
                    if not 0 <= value <= 90:
                        return b"0", False
                    s.high_limit_degrees = value
                return b"1", False
            if text == ":Guaf#":
                return str(s.unattended_flip).encode(), False
            if text == ":GTsid#":
                return str(s.target_side).encode(), False
            if text.startswith(":Slms") and text.endswith("#"):
                value = int(text[5:-1])
                if not 0 <= value <= 30:
                    return b"0", False
                s.slew_limit_degrees = value
                if value > s.tracking_limit_degrees:
                    s.tracking_end_seconds += (value - s.tracking_limit_degrees) * SECONDS_PER_AXIS_DEGREE
                    s.tracking_limit_degrees = value
                return b"1", False
            if text.startswith(":Slmt") and text.endswith("#"):
                value = int(text[5:-1])
                if not 1 <= value <= 30 or value < s.slew_limit_degrees:
                    return b"0", False
                # The count runs to the flip-limit angle, so moving that
                # angle moves the value by four minutes per degree.
                s.tracking_end_seconds = max(0.0, s.tracking_end_seconds +
                                             (value - s.tracking_limit_degrees) * SECONDS_PER_AXIS_DEGREE)
                s.tracking_limit_degrees = value
                return b"1", False
            if text.startswith(":Suaf") and text.endswith("#"):
                s.unattended_flip = int(text[5:-1])
                return b"", False
            if text.startswith(":Sr") and text.endswith("#"):
                match = re.fullmatch(r":Sr(\d\d):(\d\d):(\d\d(?:\.\d+)?)#", text)
                if not match: return b"0", False
                h, m, sec = map(float, match.groups())
                if h >= 24 or m >= 60 or sec >= 60: return b"0", False
                s.target_ra_hours = h + m / 60 + sec / 3600
                return b"1", False
            if text.startswith(":Sd") and text.endswith("#"):
                match = re.fullmatch(r":Sd([+-])(\d\d)\*(\d\d):(\d\d(?:\.\d+)?)#", text)
                if not match: return b"0", False
                sign, d, m, sec = match.groups()
                if int(d) > 90 or int(m) >= 60 or float(sec) >= 60 or (int(d) == 90 and (int(m) or float(sec))): return b"0", False
                value = float(d) + float(m) / 60 + float(sec) / 3600
                s.target_dec_degrees = -value if sign == "-" else value
                return b"1", False
            if text in {":MS#", ":MSfs2#"}:
                # A same-pointing target-establishment slew settles immediately
                # in this model; it is distinct from native flip behavior.
                # The value follows the axis: one hour of right ascension
                # eastward is 15 degrees further from the flip limit.
                delta_hours = (s.target_ra_hours - s.ra_hours + 12.0) % 24.0 - 12.0
                self._move_axis(delta_hours * 15.0 * SECONDS_PER_AXIS_DEGREE)
                s.ra_hours, s.dec_degrees = s.target_ra_hours, s.target_dec_degrees
                s.status, s.slew_or_settling = 0, 0
                return b"0", False
            if text == ":FLIP#":
                if s.scenario == "refuse":
                    return b"0", False
                if s.scenario == "refuse_changed":
                    s.status, s.slew_or_settling = 6, 1
                    return b"0", False
                s.operation_started = self.clock()
                s.operation_target_pier = "E" if s.pier_side == "W" else "W"
                s.status, s.slew_or_settling = 6, 1
                if s.scenario.startswith("lost_reply"):
                    return None, True
                return b"1", False
            if text == ":STOP#":
                s.operation_started = None
                s.status, s.slew_or_settling = 1, 0
                return b"", False
            if text == ":hP#":
                s.operation_started = None
                s.status, s.slew_or_settling = 5, 0  # synthetic immediate park
                # Parked, the value is the park position's own what-if time.
                # It is not zero and it does not count down.
                s.tracking_end_seconds = s.park_tracking_end_seconds
                return b"", False
            if text == ":PO#":
                if s.status == 5:
                    s.status, s.slew_or_settling = 7, 0  # synthetic unpark, tracking off
                return b"", False
            if text == ":AP#":
                # Tracking does not restart while the target is at the low
                # limit; the limit has to be lowered first.
                if s.status != 5 and s.alt_degrees > self._low_limit_stop_altitude():
                    s.status = 0
                return b"", False
            if text == ":AL#":
                if s.status != 5:
                    s.status = 7
                return b"", False
            if text in {":RG#", ":RC#", ":RM#", ":RS#", ":RT0#", ":RT1#", ":RT2#"}:
                return b"", False
            s.unsupported.append(text)
            self.logger({"kind": "unsupported", "command": text})
            return None, True


class JsonlLogger:
    def __init__(self, path: Optional[Path]):
        self.path = path
        self.lock = threading.Lock()

    def __call__(self, event: dict) -> None:
        event = {"utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                 "monotonic": time.monotonic(), **event}
        line = json.dumps(event, sort_keys=True)
        with self.lock:
            if self.path:
                with self.path.open("a", encoding="utf-8") as stream:
                    stream.write(line + "\n")
            else:
                print(line, flush=True)


class TenMicronServer:
    def __init__(self, model: TenMicronModel, port: int = 0,
                 logger: Optional[Callable[[dict], None]] = None,
                 idle_timeout: float = 60.0, max_clients: int = 8,
                 host: str = "127.0.0.1", frame_timeout: float = 30.0):
        if (not math.isfinite(idle_timeout) or idle_timeout <= 0 or max_clients < 1 or
                not math.isfinite(frame_timeout) or frame_timeout <= 0):
            raise ValueError("idle_timeout and max_clients must be positive")
        self.model = model
        self.idle_timeout = idle_timeout
        self.frame_timeout = frame_timeout
        self.max_clients = max_clients
        self.clients = set()
        # Retain handler references until the threads have actually exited,
        # including the final connection log after the socket closes.
        self.workers = set()
        self.clients_lock = threading.Lock()
        self.logger = logger or (lambda event: None)
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind((host, port))
        self.socket.listen(8)
        self.socket.settimeout(0.2)
        self.port = self.socket.getsockname()[1]
        self.running = True

    def serve_forever(self) -> None:
        while self.running:
            try:
                client, peer = self.socket.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with self.clients_lock:
                self.workers = {worker for worker in self.workers if worker.is_alive()}
                if not self.running or len(self.workers) >= self.max_clients:
                    client.close()
                    continue
                worker = threading.Thread(target=self._serve_client, args=(client, peer), daemon=True)
                self.clients.add(client)
                # Admission, registration and start are serialized with close().
                self.workers.add(worker)
                try:
                    worker.start()
                except RuntimeError:
                    self.workers.discard(worker)
                    self.clients.discard(client)
                    client.close()
                    raise

    def _serve_client(self, client: socket.socket, peer) -> None:
        buffer = b""
        frame_started = None
        last_received = time.monotonic()
        try:
            with client:
                self.logger({"kind": "connection", "event": "accepted", "peer": list(peer)})
                while self.running:
                    remaining = self.idle_timeout - (time.monotonic() - last_received)
                    if remaining <= 0:
                        return
                    if frame_started is not None:
                        remaining = min(remaining, self.frame_timeout - (time.monotonic() - frame_started))
                        if remaining <= 0:
                            self.logger({"kind": "frame_timeout"})
                            return
                    # Some Windows timed receives do not wake on another thread's
                    # shutdown(). Poll stop state without extending protocol deadlines.
                    client.settimeout(min(remaining, 0.2))
                    try:
                        data = client.recv(4096)
                    except socket.timeout:
                        continue
                    if not data:
                        break
                    received_at = time.monotonic()
                    last_received = received_at
                    if frame_started is None:
                        frame_started = received_at
                    buffer += data
                    while buffer:
                        # LX200 ACK is a standalone byte requesting the mount mode.
                        if buffer.startswith(b"\x06"):
                            buffer = buffer[1:]
                            client.sendall(b"P")
                            self.logger({"kind": "protocol", "command": "ACK", "reply": "P", "close": False})
                            frame_started = received_at if buffer else None
                            continue
                        if b"#" in buffer:
                            raw, buffer = buffer.split(b"#", 1)
                            # LX200 clients may send a bare terminator to resynchronize.
                            if not raw:
                                frame_started = received_at if buffer else None
                                continue
                            if len(raw) > 256:
                                self.logger({"kind": "invalid_frame"})
                                return
                            command = raw + b"#"
                        else:
                            if len(buffer) > 256:
                                self.logger({"kind": "invalid_frame"})
                                return
                            break
                        try:
                            reply, close = self.model.handle(command)
                        except (UnicodeDecodeError, ValueError):
                            self.logger({"kind": "invalid_command", "command_hex": command.hex()})
                            return
                        self.logger({"kind": "protocol", "command": command.decode("ascii"),
                                     "reply": None if reply is None else reply.decode(),
                                     "close": close, "state": self.model.snapshot()})
                        if reply:
                            client.sendall(reply)
                        if close:
                            return
                        # Any remaining frame starts in this received chunk.
                        frame_started = received_at if buffer else None
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with self.clients_lock:
                self.clients.discard(client)
            self.logger({"kind": "connection", "event": "closed", "peer": list(peer)})

    def close(self) -> None:
        with self.clients_lock:
            self.running = False
            self.socket.close()
            clients = list(self.clients)
            workers = list(self.workers)
        for client in clients:
            try:
                client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        # Never hold clients_lock while joining: handlers acquire it on exit.
        # A wedged custom logger must not be reported as a clean shutdown.
        deadline = time.monotonic() + 3.0
        current = threading.current_thread()
        for worker in workers:
            if worker is not current:
                worker.join(max(0.0, deadline - time.monotonic()))
        if any(worker is not current and worker.is_alive() for worker in workers):
            raise TimeoutError("emulator client handlers did not stop within 3 seconds")
        with self.clients_lock:
            self.workers = {worker for worker in self.workers if worker.is_alive()}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1", help="local listen address (default: loopback)")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--idle-timeout", type=float, default=60.0)
    parser.add_argument("--max-clients", type=int, default=8)
    parser.add_argument("--latitude", type=float, default=0.0)
    parser.add_argument("--longitude", type=float, default=0.0)
    parser.add_argument("--temperature", type=float, default=8.5)
    parser.add_argument("--pressure", type=float, default=980.2)
    parser.add_argument("--product", default="10micron GM1000HPS")
    parser.add_argument("--firmware", default="3.4")
    parser.add_argument("--controller", default="Q-TYPE2016")
    parser.add_argument("--scenario", choices=sorted(TenMicronModel.SCENARIOS), default="complete")
    parser.add_argument("--log", type=Path)
    parser.add_argument("--ready-file", type=Path)
    args = parser.parse_args()
    if (not all(math.isfinite(v) for v in (args.latitude, args.longitude, args.temperature, args.pressure)) or
            not -90 <= args.latitude <= 90 or not -180 <= args.longitude <= 180 or args.pressure <= 0 or
            any(not value or any(ord(c) < 32 or ord(c) > 126 or c == "#" for c in value)
                for value in (args.product, args.firmware, args.controller))):
        parser.error("invalid synthetic site, weather or product")
    logger = JsonlLogger(args.log)
    model = TenMicronModel(logger=logger)
    model.state.latitude_degrees = args.latitude
    model.state.longitude_degrees = args.longitude
    model.state.temperature_c = args.temperature
    model.state.pressure_hpa = args.pressure
    model.state.product = args.product
    model.state.firmware = args.firmware
    model.state.controller = args.controller
    model.set_scenario(args.scenario)
    server = TenMicronServer(model, args.port, logger, args.idle_timeout, args.max_clients, args.host)
    # Signal handlers request a stop without throwing KeyboardInterrupt into
    # the listener's thread-start critical section. accept() polls every 0.2s.
    def request_stop(signum, frame):
        server.running = False

    signal.signal(signal.SIGINT, request_stop)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, request_stop)
    if args.ready_file:
        args.ready_file.write_text(json.dumps({"host": args.host, "port": server.port}) + "\n")
    logger({"kind": "server", "event": "ready", "port": server.port, "scenario": args.scenario})
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
