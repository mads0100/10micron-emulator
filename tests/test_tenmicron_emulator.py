#!/usr/bin/env python3
import socket
import errno
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

from emulators.tenmicron import ManualClock, TenMicronModel, TenMicronServer


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.clock = ManualClock()
        self.model = TenMicronModel(self.clock.now)

    def command(self, text):
        return self.model.handle(text.encode())

    def test_ra_query_tracks_synthetic_pointing_and_wraps(self):
        self.model.state.ra_hours = 3.5
        self.assertEqual(self.command(":GR#"), (b"03:30:00.00#", False))
        self.model.state.ra_hours = 23.9999999
        self.assertEqual(self.command(":GR#"), (b"00:00:00.00#", False))

    def test_native_driver_declination_and_tracking_queries(self):
        self.model.state.dec_degrees = -12.5
        self.assertEqual(self.command(":GD#"), (b"-12*30:00.00#", False))
        self.assertEqual(self.command(":GT#"), (b"60.0#", False))

    def test_empty_alignment_counts_are_synthetic_read_only(self):
        self.assertEqual(self.command(":modelcnt#"), (b"0#", False))
        self.assertEqual(self.command(":getalst#"), (b"0#", False))

    def test_native_clock_queries_share_date_and_offset_across_midnight(self):
        # 2026-10-05 04:59:59 UTC is still 2026-10-04 local.
        self.model.state.julian_date = 2461318.5 + (5 * 3600 - 1) / 86400
        self.assertEqual(self.command(":GG#"), (b"+05:00:00.0#", False))
        self.assertEqual(self.command(":GL#"), (b"23:59:59#", False))
        self.assertEqual(self.command(":GC#"), (b"2026-10-04#", False))
        self.clock.advance(2)
        self.assertEqual(self.command(":GL#"), (b"00:00:01#", False))
        self.assertEqual(self.command(":GC#"), (b"2026-10-05#", False))

    def test_native_clock_setters_roundtrip_across_midnight(self):
        self.assertEqual(self.command(":SG+02.0#"), (b"1", False))
        self.assertEqual(self.command(":SL23:59:59#"), (b"1", False))
        self.assertEqual(self.command(":SC2026-10-04#"), (b"1", False))
        self.assertEqual(self.command(":GG#"), (b"+02:00:00.0#", False))
        self.assertEqual(self.command(":GL#"), (b"23:59:59#", False))
        self.assertEqual(self.command(":GC#"), (b"2026-10-04#", False))
        # Local 23:59:59 plus two hours is UTC on the next day.
        expected_jd = 2461318.5 + (1 * 3600 + 59 * 60 + 59) / 86400
        self.assertAlmostEqual(self.model.state.julian_date, expected_jd, places=8)

    def test_native_clock_setters_reject_invalid_without_mutation(self):
        before = (self.model.state.julian_date, self.command(":GG#"))
        for command in (":SG+99.0#", ":SG+1.25#", ":SGnan#", ":SL24:00:00#", ":SL12:99:00#", ":SC2026-02-30#"):
            self.assertEqual(self.command(command), (b"0", False), command)
        self.assertEqual((self.model.state.julian_date, self.command(":GG#")), before)

    def test_native_site_setters_preserve_protocol_sign_and_validate(self):
        self.assertEqual(self.command(":Sg-071*30:00.0#"), (b"1", False))
        self.assertEqual(self.command(":St+42*15:30.0#"), (b"1", False))
        self.assertEqual(self.command(":Gg#"), (b"-071:30:00.0#", False))
        self.assertEqual(self.command(":Gt#"), (b"+042:15:30.0#", False))
        before = (self.model.state.longitude_degrees, self.model.state.latitude_degrees)
        for command in (":Sg181*00:00.0#", ":St+91*00:00.0#", ":St+42*60:00.0#", ":Sgmalformed#"):
            self.assertEqual(self.command(command), (b"0", False), command)
        self.assertEqual((self.model.state.longitude_degrees, self.model.state.latitude_degrees), before)

    def test_tracking_clock_and_integer_boundary(self):
        self.model.state.tracking_end_seconds = 121
        self.assertEqual(self.command(":Gmte#")[0], b"0002#")
        self.clock.advance(62)
        self.assertEqual(self.command(":Gmte#")[0], b"0000#")

    def test_complete_is_physical_and_time_driven(self):
        self.assertEqual(self.command(":FLIP#"), (b"1", False))
        self.assertEqual(self.model.snapshot()["status"], 6)
        self.clock.advance(2.5)
        self.assertEqual(self.model.snapshot()["slew_or_settling"], 1)
        self.clock.advance(0.6)
        state = self.model.snapshot()
        self.assertEqual((state["status"], state["slew_or_settling"], state["pier_side"]), (0, 0, "E"))

    def test_false_completion_variants_are_not_normalized(self):
        for scenario, expected in (("same_side_complete", (0, "W", 3.0)),
                                   ("wrong_target_complete", (0, "E", 4.0)),
                                   ("tracking_off_complete", (7, "E", 3.0))):
            model = TenMicronModel(self.clock.now)
            model.set_scenario(scenario)
            model.handle(b":FLIP#")
            self.clock.advance(4)
            state = model.snapshot()
            self.assertEqual((state["status"], state["pier_side"], state["ra_hours"]), expected)

    def test_refusal_can_leave_state_unchanged_or_changed(self):
        self.model.set_scenario("refuse")
        self.assertEqual(self.command(":FLIP#"), (b"0", False))
        self.assertEqual(self.model.snapshot()["status"], 0)
        self.model.set_scenario("refuse_changed")
        self.assertEqual(self.command(":FLIP#"), (b"0", False))
        self.assertEqual(self.model.snapshot()["status"], 6)

    def test_lost_reply_does_not_undo_physical_acceptance(self):
        self.model.set_scenario("lost_reply_complete")
        self.assertEqual(self.command(":FLIP#"), (None, True))
        self.clock.advance(4)
        self.assertEqual(self.model.snapshot()["pier_side"], "E")

    def test_pier_side_can_change_before_settling_finishes(self):
        self.model.set_scenario("pier_change_while_settling")
        self.model.handle(b":FLIP#")
        self.clock.advance(2.5)
        state = self.model.snapshot()
        self.assertEqual((state["pier_side"], state["status"], state["slew_or_settling"]),
                         ("E", 0, 1))
        self.clock.advance(0.6)
        self.assertEqual(self.model.snapshot()["slew_or_settling"], 0)

    def test_synthetic_park_unpark_and_tracking(self):
        self.command(":hP#")
        self.assertEqual(self.model.snapshot()["status"], 5)
        self.command(":AP#")
        self.assertEqual(self.model.snapshot()["status"], 5)
        self.command(":PO#")
        self.assertEqual(self.model.snapshot()["status"], 7)
        self.command(":AP#")
        self.assertEqual(self.model.snapshot()["status"], 0)
        self.command(":AL#")
        self.assertEqual(self.model.snapshot()["status"], 7)

    def test_synthetic_site_and_weather(self):
        self.model.state.latitude_degrees = -12.5
        self.model.state.longitude_degrees = 45.25
        self.model.state.temperature_c = -4.5
        self.model.state.pressure_hpa = 1012.0
        self.assertEqual(self.command(":Gt#")[0], b"-012:30:00.0#")
        self.assertEqual(self.command(":Gg#")[0], b"+045:15:00.0#")
        self.assertEqual(self.command(":GRTMP#")[0], b"-4.5#")
        self.assertEqual(self.command(":GRPRS#")[0], b"1012.0#")

    def test_coordinate_ranges(self):
        for cmd in (":Sr24:00:00#", ":Sr12:60:00#", ":Sr12:30:60#", ":Sd+91*00:00#", ":Sd-90*00:01#", ":Sd+12*60:00#"):
            self.assertEqual(self.command(cmd)[0], b"0")
        self.assertEqual(self.command(":Sr23:59:59#")[0], b"1")
        self.assertEqual(self.command(":Sd-90*00:00#")[0], b"1")

    def test_coupled_limits(self):
        self.assertEqual(self.command(":Slms08#")[0], b"1")
        self.assertEqual(self.command(":Glmt#")[0], b"8#")
        self.assertEqual(self.command(":Slmt04#")[0], b"0")


class TrackingEndTests(unittest.TestCase):
    """One test per :Gmte# behavior; PROTOCOL.md says which are measured."""

    def setUp(self):
        self.clock = ManualClock()
        self.model = TenMicronModel(self.clock.now)
        self.state = self.model.state

    def command(self, text):
        return self.model.handle(text.encode())[0]

    def minutes(self):
        reply = self.command(":Gmte#")
        self.assertRegex(reply, rb"^\d{4}#$")
        return int(reply[:-1])

    def test_counts_down_one_per_minute_while_tracking(self):
        self.state.tracking_end_seconds = 83 * 60 + 30
        readings = []
        for _ in range(8):
            readings.append(self.minutes())
            self.clock.advance(60)
        self.assertEqual(readings, [83, 82, 81, 80, 79, 78, 77, 76])

    def test_reply_is_four_digits(self):
        self.state.tracking_end_seconds = 83 * 60
        self.assertEqual(self.command(":Gmte#"), b"0083#")

    def test_parked_value_is_the_park_position_and_does_not_count(self):
        self.state.tracking_end_seconds = 0
        self.command(":hP#")
        self.assertEqual(self.model.snapshot()["status"], 5)
        self.assertEqual(self.minutes(), 83)
        self.clock.advance(3600)
        self.assertEqual(self.minutes(), 83)

    def test_tracking_from_park_position_starts_at_the_parked_value(self):
        self.command(":hP#")
        self.command(":PO#")
        self.command(":AP#")
        self.clock.advance(7 * 60 + 1)
        self.assertEqual(self.minutes(), 75)

    def test_tracking_off_freezes_the_value(self):
        self.state.tracking_end_seconds = 76 * 60 + 30
        self.command(":AL#")
        self.clock.advance(180)
        self.assertEqual(self.minutes(), 76)
        self.command(":STOP#")
        self.clock.advance(180)
        self.assertEqual(self.minutes(), 76)

    def test_axis_move_with_tracking_off_changes_the_value_four_minutes_per_degree(self):
        self.state.tracking_end_seconds = 83 * 60
        self.state.ra_hours = 3.0
        self.command(":AL#")
        # 14.2 degrees of right ascension, away from the flip limit.
        self.state.target_ra_hours = 3.0 + 14.2 / 15.0
        self.command(":MS#")
        self.assertEqual(self.minutes(), 139)
        self.state.target_ra_hours = 3.0
        self.command(":MS#")
        self.assertEqual(self.minutes(), 83)

    def test_repeating_the_same_goto_leaves_the_value(self):
        self.state.tracking_end_seconds = 121
        self.state.target_ra_hours = self.state.ra_hours
        self.command(":MS#")
        self.assertEqual(self.state.tracking_end_seconds, 121)

    def test_goto_past_the_axis_range_lands_on_the_other_pier_side(self):
        self.state.tracking_limit_degrees = 20
        self.state.tracking_end_seconds = 10 * 60
        self.state.ra_hours, self.state.target_ra_hours = 3.0, 2.0
        self.command(":MS#")
        self.assertEqual((self.minutes(), self.state.pier_side), (670, "E"))
        self.state.target_ra_hours = 5.0
        self.command(":MS#")
        self.assertEqual((self.minutes(), self.state.pier_side), (130, "W"))

    def test_value_never_exceeds_half_a_day_plus_the_limit(self):
        self.state.tracking_limit_degrees = 20
        for ra in (0.0, 5.5, 11.0, 16.5, 22.0, 3.0):
            self.state.target_ra_hours = ra
            self.command(":MS#")
            self.assertTrue(0 <= self.minutes() <= 12 * 60 + 80)

    def test_tracking_limit_moves_the_value_four_minutes_per_degree(self):
        self.state.tracking_end_seconds = 100 * 60
        self.assertEqual(self.command(":Slmt20#"), b"1")
        self.assertEqual(self.minutes(), 100 + 4 * 16)
        self.assertEqual(self.command(":Slmt10#"), b"1")
        self.assertEqual(self.minutes(), 100 + 4 * 6)

    def test_altitude_limits_do_not_change_the_value(self):
        self.state.tracking_end_seconds = 139 * 60
        self.state.alt_degrees = 10.0
        for command in (":So+02#", ":Sh+02#", ":So-05#", ":Sh+90#"):
            self.assertEqual(self.command(command), b"1")
            self.assertEqual(self.minutes(), 139)

    def test_unattended_flip_setting_does_not_change_the_parked_value(self):
        self.command(":hP#")
        before = self.minutes()
        self.command(":Suaf1#")
        self.assertEqual(self.minutes(), before)

    def test_altitude_limit_commands_roundtrip_and_validate(self):
        self.assertEqual((self.command(":Go#"), self.command(":Gh#")), (b"-05#", b"+90#"))
        self.assertEqual(self.command(":So+02#"), b"1")
        self.assertEqual(self.command(":Sh+80#"), b"1")
        self.assertEqual((self.command(":Go#"), self.command(":Gh#")), (b"+02#", b"+80#"))
        for command in (":So-06#", ":So+46#", ":Sh-01#", ":Sh+91#", ":So#", ":Sh+1x#"):
            self.assertEqual(self.command(command), b"0", command)
        self.assertEqual((self.state.low_limit_degrees, self.state.high_limit_degrees), (2, 80))

    def test_altitude_query_reports_the_synthetic_altitude(self):
        self.state.alt_degrees = 2.16
        self.assertEqual(self.command(":GA#"), b"+02*09:36.0#")
        self.state.alt_degrees = -0.5
        self.assertEqual(self.command(":GA#"), b"-00*30:00.0#")

    def test_tracking_stops_at_the_low_limit_while_the_value_stays_large(self):
        self.state.tracking_end_seconds = 139 * 60 + 30
        self.state.alt_degrees = 2.16 + 1.8 * 4 / 60
        self.state.altitude_rate_degrees_per_hour = -1.8
        self.assertEqual(self.command(":So+02#"), b"1")
        self.clock.advance(3 * 60)
        self.assertEqual((self.model.snapshot()["status"], self.minutes()), (0, 136))
        self.clock.advance(10 * 60)
        state = self.model.snapshot()
        self.assertEqual(state["status"], 7)
        # The stop comes 0.16 degrees above the limit, not at it.
        self.assertAlmostEqual(state["alt_degrees"], 2.16, places=6)
        self.assertEqual(self.minutes(), 135)
        self.clock.advance(10 * 60)
        self.assertEqual(self.minutes(), 135)

    def test_tracking_does_not_restart_until_the_low_limit_is_lowered(self):
        self.state.alt_degrees = 2.1
        self.state.low_limit_degrees = 2
        self.clock.advance(1)
        self.assertEqual(self.model.snapshot()["status"], 7)
        self.command(":AP#")
        self.assertEqual(self.model.snapshot()["status"], 7)
        self.assertEqual(self.command(":So+00#"), b"1")
        self.command(":AP#")
        self.assertEqual(self.model.snapshot()["status"], 0)

    def test_default_limits_leave_tracking_alone(self):
        self.clock.advance(3600)
        state = self.model.snapshot()
        self.assertEqual((state["status"], state["alt_degrees"]), (0, 45.0))


class ServerTests(unittest.TestCase):
    def test_documented_cli_start_query_and_clean_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            ready = Path(directory) / "ready.json"
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
            process = subprocess.Popen([sys.executable, "-B", "-m", "emulators.tenmicron",
                                        "--host", "127.0.0.1", "--port", "0", "--ready-file", str(ready)],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=flags)
            try:
                deadline = time.monotonic() + 8
                while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(ready.exists(), "documented CLI did not start")
                info = json.loads(ready.read_text())
                with socket.create_connection((info["host"], info["port"]), timeout=2) as client:
                    client.settimeout(2)
                    client.sendall(b":GVP#")
                    reply = b""
                    while not reply.endswith(b"#"):
                        block = client.recv(1024)
                        self.assertTrue(block)
                        reply += block
                    self.assertEqual(reply, b"10micron GM1000HPS#")
                process.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
                _, stderr = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0, stderr.decode(errors="replace"))
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=5)

    def test_close_waits_for_disconnected_handlers_final_log(self):
        logging_closed = threading.Event()
        release_log = threading.Event()
        close_started = threading.Event()
        close_done = threading.Event()
        errors = []

        def logger(event):
            if event.get("event") == "closed":
                logging_closed.set()
                release_log.wait(5)

        server = TenMicronServer(TenMicronModel(), logger=logger)
        listener = threading.Thread(target=server.serve_forever)
        listener.start()

        def close_server():
            close_started.set()
            try:
                server.close()
            except Exception as exc:
                errors.append(exc)
            finally:
                close_done.set()

        closer = threading.Thread(target=close_server)
        try:
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as client:
                client.sendall(b":GVP#")
                self.assertTrue(client.recv(128))
            self.assertTrue(logging_closed.wait(2), "handler did not reach final log")
            closer.start()
            self.assertTrue(close_started.wait(2))
            self.assertFalse(close_done.wait(0.2), "close returned while final log was blocked")
        finally:
            release_log.set()
            if closer.ident is not None:
                closer.join(5)
            server.close()
            listener.join(2)
        self.assertTrue(close_done.is_set())
        self.assertFalse(closer.is_alive())
        self.assertFalse(listener.is_alive())
        self.assertEqual(errors, [])

    def test_repeated_cli_signal_shutdown_with_idle_and_disconnected_clients(self):
        for disconnect in (False, True, False, True):
            with self.subTest(disconnect=disconnect), tempfile.TemporaryDirectory() as directory:
                ready = Path(directory) / "ready.json"
                flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
                process = subprocess.Popen([sys.executable, "-B", "-m", "emulators.tenmicron",
                                            "--ready-file", str(ready)],
                                           stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                           creationflags=flags)
                client = None
                try:
                    deadline = time.monotonic() + 8
                    while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.02)
                    self.assertTrue(ready.exists())
                    info = json.loads(ready.read_text())
                    client = socket.create_connection((info["host"], info["port"]), timeout=2)
                    client.sendall(b":GVP#")
                    reply = b""
                    while not reply.endswith(b"#"):
                        chunk = client.recv(128)
                        self.assertTrue(chunk)
                        reply += chunk
                    if disconnect:
                        client.close()
                    process.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
                    stdout, stderr = process.communicate(timeout=8)
                    self.assertEqual(process.returncode, 0, stderr.decode(errors="replace"))
                    events = [json.loads(line) for line in stdout.splitlines()]
                    self.assertEqual(sum(e.get("event") == "accepted" for e in events), 1)
                    self.assertEqual(sum(e.get("event") == "closed" for e in events), 1)
                finally:
                    if client is not None:
                        client.close()
                    if process.poll() is None:
                        process.kill()
                        process.communicate(timeout=5)

    def test_wire_early_pier_change_is_still_settling(self):
        clock = ManualClock()
        model = TenMicronModel(clock.now)
        model.set_scenario("pier_change_while_settling")
        server = TenMicronServer(model)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as client:
                client.settimeout(2)
                client.sendall(b":FLIP#")
                self.assertEqual(client.recv(1), b"1")
                for advance, expected in ((1.0, ("W", 6, 1)), (1.5, ("E", 0, 1)),
                                          (1.5, ("E", 0, 0))):
                    clock.advance(advance)
                    client.sendall(b":Ginfo#")
                    data = b""
                    while not data.endswith(b"#") and len(data) < 4096:
                        chunk = client.recv(4096)
                        self.assertTrue(chunk, "server closed during Ginfo")
                        data += chunk
                    fields = data.decode("ascii").rstrip("#").split(",")
                    self.assertEqual(len(fields), 8)
                    self.assertEqual((fields[2], int(fields[6]), int(fields[7])), expected)
        finally:
            server.close()
            thread.join(2)

    def test_wire_slew_and_flip_updates_pointing_frames(self):
        clock = ManualClock()
        server = TenMicronServer(TenMicronModel(clock.now))
        # Mid-range axis position, so this slew stays on the starting pier side.
        server.model.state.tracking_end_seconds = 300 * 60
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as client:
                client.settimeout(2)
                for command, ack in ((b":Sr08:30:00#", b"1"), (b":Sd-20*00:00#", b"1"),
                                     (b":MS#", b"0"), (b":FLIP#", b"1")):
                    client.sendall(command)
                    self.assertEqual(client.recv(1), ack)
                clock.advance(4.0)
                client.sendall(b":GS#:GDUT#:TLESCK#:Ginfo#:GaE#")
                data = b""
                while data.count(b"#") < 5:
                    chunk = client.recv(4096)
                    self.assertTrue(chunk, "server closed before the fifth frame")
                    data += chunk
                frames = data.decode("ascii").rstrip("#").split("#")
                self.assertEqual(len(frames), 5)
                info = frames[3].split(",")
                self.assertEqual((float(info[0]), float(info[1]), info[2], int(info[6]), int(info[7])),
                                 (8.5, -20.0, "E", 0, 0))
                self.assertEqual(frames[4], "0,127.500000,0.0,-20.000000,0.0")
        finally:
            server.close()
            thread.join(2)

    def test_mw4_pointing_queries_return_five_synthetic_frames(self):
        model = TenMicronModel()
        server = TenMicronServer(model)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as client:
                client.sendall(b":GS#:GDUT#:TLESCK#:Ginfo#:GaE#")
                data = b""
                while data.count(b"#") < 5:
                    chunk = client.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                fields = data.decode("ascii").rstrip("#").split("#")
                self.assertEqual(len(fields), 5)
                self.assertEqual(fields[:3], ["00:00:00", "+0.0", "E"])
                self.assertEqual(len(fields[3].split(",")), 8)
                self.assertEqual(fields[4], "0,45.000000,0.0,42.000000,0.0")
        finally:
            server.close()
            thread.join(2)

    def test_invalid_input_is_contained_and_server_remains_available(self):
        events = []
        server = TenMicronServer(TenMicronModel(), logger=events.append)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            for bad in (b":SlmsX#", b"\xff#"):
                with socket.create_connection(("127.0.0.1", server.port), timeout=2) as client:
                    client.settimeout(2)
                    client.sendall(bad)
                    self.assertEqual(client.recv(1), b"")
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as client:
                client.sendall(b":GVP#")
                self.assertIn(b"10micron", client.recv(128))
            self.assertEqual(sum(e["kind"] == "invalid_command" for e in events), 2)
        finally:
            server.close()
            thread.join(2)

    def test_cli_starts_and_accepts_connection(self):
        with tempfile.TemporaryDirectory() as directory:
            ready = Path(directory) / "ready.json"
            process = subprocess.Popen([sys.executable, "-B", "-m", "emulators.tenmicron",
                                        "--host", "127.0.0.1", "--port", "0",
                                        "--ready-file", str(ready), "--latitude", "-12.5",
                                        "--longitude", "45.25", "--temperature", "-4.5",
                                        "--pressure", "1012", "--product", "Synthetic Mount",
                                        "--firmware", "1.2.3", "--controller", "SYNTHETIC"],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 5
                while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(ready.exists(), "server did not publish readiness")
                info = json.loads(ready.read_text())
                self.assertEqual(info["host"], "127.0.0.1")
                with socket.create_connection((info["host"], info["port"]), timeout=2) as client:
                    client.sendall(b":GVP#:GVN#:GVZ#:Gt#:Gg#:GRTMP#:GRPRS#")
                    data = b""
                    while data.count(b"#") < 7:
                        block = client.recv(1024)
                        self.assertTrue(block)
                        data += block
                    self.assertEqual(data, b"Synthetic Mount#1.2.3#SYNTHETIC#-012:30:00.0#+045:15:00.0#-4.5#1012.0#")
            finally:
                process.terminate()
                process.communicate(timeout=5)

    def test_firmware_query_sequence(self):
        server = TenMicronServer(TenMicronModel())
        listener = threading.Thread(target=server.serve_forever)
        listener.start()
        try:
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as client:
                client.settimeout(2)
                client.sendall(b":GVD#:GVN#:GVP#:GVT#:GVZ#")
                data = b""
                while data.count(b"#") < 5:
                    block = client.recv(1024)
                    self.assertTrue(block)
                    data += block
                self.assertEqual(len(data.split(b"#")) - 1, 5)
        finally:
            server.close()
            listener.join(2)

    def test_new_frame_in_same_read_gets_its_own_deadline(self):
        # The second read completes the first frame and begins the next.
        class Socket:
            def __init__(self):
                self.reads = iter(((0.0, b":GV"), (9.0, b"P#:GV"),
                                   (11.0, b"P"), (12.0, b"#"), (12.0, b"")))
                self.now = 0.0
                self.sent = []
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def settimeout(self, value):
                self.timeout = value
            def recv(self, size):
                self.now, data = next(self.reads)
                return data
            def sendall(self, value):
                self.sent.append(value)

        client = Socket()
        server = TenMicronServer(TenMicronModel(), idle_timeout=60, frame_timeout=10)
        try:
            with patch("emulators.tenmicron.time.monotonic", side_effect=lambda: client.now):
                server._serve_client(client, ("127.0.0.1", 1))
            self.assertEqual(len(client.sent), 2)
            self.assertEqual(client.sent[0], client.sent[1])
        finally:
            server.close()

    def test_leading_lx200_sync_terminator_preserves_connection(self):
        server = TenMicronServer(TenMicronModel())
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as client:
                client.settimeout(2)
                client.sendall(b"#:GVP#")
                self.assertIn(b"10micron", client.recv(128))
                client.sendall(b"#:GVP#")
                self.assertIn(b"10micron", client.recv(128))
        finally:
            server.close()
            worker.join(2)

    def test_lx200_ack_and_command_can_share_one_read(self):
        server = TenMicronServer(TenMicronModel())
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as client:
                client.settimeout(2)
                client.sendall(b"\x06:GVP#")
                result = b""
                while not result.endswith(b"#"):
                    part = client.recv(128)
                    self.assertTrue(part)
                    result += part
                self.assertEqual(result[:1], b"P")
                self.assertIn(b"10micron", result[1:])
        finally:
            server.close()
            worker.join(2)

    def _check_partial_frame_deadline(self, frame_timeout=0.2):
        events, timeout_stamps = [], []
        accepted, expired = threading.Event(), threading.Event()
        def observe(event):
            events.append(event)
            if event.get("event") == "accepted":
                accepted.set()
            if event.get("kind") == "frame_timeout":
                timeout_stamps.append(time.monotonic())
                expired.set()
        server = TenMicronServer(TenMicronModel(), logger=observe, idle_timeout=1, frame_timeout=frame_timeout)
        listener = threading.Thread(target=server.serve_forever)
        listener.start()
        try:
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as client:
                client.settimeout(2)
                self.assertTrue(accepted.wait(1), "client was not admitted")
                started = time.monotonic()
                # No post-deadline writes: Windows may otherwise abort a close
                # with unread data. Fragment-age semantics are checked below
                # with a deterministic clock on the same production handler.
                client.sendall(b"x")
                self.assertTrue(expired.wait(0.65), "no frame_timeout within 0.65s")
                elapsed = timeout_stamps[0] - started
                self.assertGreaterEqual(elapsed, 0.15)
                self.assertLessEqual(elapsed, 0.65)  # less than idle=1/client=2
                try:
                    reply = client.recv(1)
                except OSError as error:
                    # Only recognized close semantics, after positive reason
                    # and timing checks; never accept timeout or arbitrary I/O.
                    if (error.errno not in (errno.ECONNRESET, errno.ECONNABORTED)
                            and getattr(error, "winerror", None) not in (10053, 10054)):
                        raise
                    reply = b""
                self.assertEqual(reply, b"")
                self.assertEqual(sum(e.get("kind") == "frame_timeout" for e in events), 1)
        finally:
            server.close()
            listener.join(2)
            self.assertFalse(listener.is_alive())

    def test_partial_frame_has_absolute_deadline(self):
        self._check_partial_frame_deadline()

    def test_extended_frame_deadline_fails_the_native_timing_gate(self):
        # Production server, deliberately wrong setting: the positive fixture
        # must not pass a deadline that approaches idle or client timeout.
        with self.assertRaisesRegex(AssertionError, "no frame_timeout within"):
            self._check_partial_frame_deadline(frame_timeout=0.8)

    def test_trickled_partial_frame_does_not_restart_absolute_age(self):
        class Socket:
            def __init__(self):
                self.now, self.reads = 0.0, 0
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def settimeout(self, timeout):
                self.timeout = timeout
            def recv(self, size):
                self.reads += 1
                if self.reads <= 2:
                    self.now = (self.reads - 1) * 0.15
                    return b"x"
                self.now += self.timeout
                raise socket.timeout()
        client, events = Socket(), []
        server = TenMicronServer(TenMicronModel(), idle_timeout=1, frame_timeout=0.2,
                                logger=lambda event: events.append((client.now, event)))
        try:
            with patch("emulators.tenmicron.time.monotonic", side_effect=lambda: client.now):
                server._serve_client(client, ("127.0.0.1", 1))
            stamps = [stamp for stamp, event in events if event.get("kind") == "frame_timeout"]
            self.assertEqual(len(stamps), 1)
            self.assertAlmostEqual(stamps[0], 0.2)
        finally:
            server.close()

    def test_cli_rejects_invalid_identity_and_site(self):
        for args in (("--product", "bad#value"), ("--latitude", "91"),
                     ("--longitude", "nan"), ("--pressure", "0")):
            result = subprocess.run([sys.executable, "-B", "-m", "emulators.tenmicron", *args],
                                    capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"invalid synthetic", result.stderr)

    def test_invalid_resource_limits(self):
        for seconds in (0, -1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                TenMicronServer(TenMicronModel(), idle_timeout=seconds)
        with self.assertRaises(ValueError):
            TenMicronServer(TenMicronModel(), max_clients=0)
        with self.assertRaises(ValueError):
            TenMicronServer(TenMicronModel(), frame_timeout=0)

    def test_client_limit_does_not_disrupt_existing_client(self):
        server = TenMicronServer(TenMicronModel(), max_clients=1)
        listener = threading.Thread(target=server.serve_forever)
        listener.start()
        try:
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as first:
                first.settimeout(2)
                first.sendall(b":GVP#")
                self.assertIn(b"10micron", first.recv(128))
                with socket.create_connection(("127.0.0.1", server.port), timeout=2) as second:
                    second.settimeout(2)
                    self.assertEqual(second.recv(1), b"")
                first.sendall(b":GVN#")
                self.assertEqual(first.recv(128), b"3.4#")
        finally:
            server.close()
            listener.join(2)

    def test_close_does_not_require_shutdown_to_wake_receive(self):
        # Model a timed Windows recv that cross-thread shutdown does not wake.
        server = TenMicronServer(TenMicronModel(), idle_timeout=60)
        blocked = threading.Event()
        release = threading.Event()
        calls = {}
        real_recv = socket.socket.recv

        def timed_receive(sock, *args):
            with server.clients_lock:
                accepted = sock in server.clients
            if accepted:
                calls[sock] = calls.get(sock, 0) + 1
                if calls[sock] >= 2:
                    blocked.set()
                    release.wait(sock.gettimeout())
                    raise socket.timeout()
            return real_recv(sock, *args)

        listener = threading.Thread(target=server.serve_forever)
        listener.start()
        client = socket.create_connection(("127.0.0.1", server.port), timeout=2)
        try:
            with patch.object(socket.socket, "recv", timed_receive):
                client.sendall(b":GVP#")
                self.assertTrue(client.recv(128))
                self.assertTrue(blocked.wait(2), "handler did not enter idle recv")
                with patch.object(socket.socket, "shutdown", return_value=None):
                    server.close()
                self.assertFalse(any(worker.is_alive() for worker in server.workers))
        finally:
            release.set()
            client.close()
            server.close()
            listener.join(2)
        self.assertFalse(listener.is_alive())

    def test_receive_polling_preserves_idle_deadline(self):
        server = TenMicronServer(TenMicronModel(), idle_timeout=0.45)
        listener = threading.Thread(target=server.serve_forever)
        listener.start()
        try:
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as client:
                client.sendall(b":GVP#")
                self.assertTrue(client.recv(128))
                started = time.monotonic()
                self.assertEqual(client.recv(1), b"")
                elapsed = time.monotonic() - started
                self.assertGreater(elapsed, 0.3, "poll timeout closed the idle client early")
                self.assertLess(elapsed, 1.5, "polling reset the idle deadline")
        finally:
            server.close()
            listener.join(2)
        self.assertFalse(listener.is_alive())

    def test_shutdown_closes_idle_client(self):
        server = TenMicronServer(TenMicronModel())
        listener = threading.Thread(target=server.serve_forever)
        listener.start()
        client = socket.create_connection(("127.0.0.1", server.port), timeout=2)
        client.settimeout(2)
        try:
            client.sendall(b":GVP#")
            self.assertIn(b"10micron", client.recv(128))
            server.close()
            self.assertEqual(client.recv(1), b"")
        finally:
            client.close()
            server.close()
            listener.join(2)
        self.assertFalse(listener.is_alive())

    def test_loopback_framing(self):
        model = TenMicronModel()
        server = TenMicronServer(model)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            with socket.create_connection(("127.0.0.1", server.port), timeout=2) as client:
                client.sendall(b":GVP#:Ginfo#")
                data = b""
                while data.count(b"#") < 2:
                    data += client.recv(4096)
                self.assertIn(b"10micron GM1000HPS#", data)
                self.assertIn(b",0,0#", data)
        finally:
            server.close()
            thread.join(2)


if __name__ == "__main__":
    unittest.main()
