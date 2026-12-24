# 10Micron Emulator

> **Developer preview (0.1.0-preview.1).** An experimental simulator for isolated software tests, not an authoritative mount implementation or a substitute for real-equipment qualification.

An independent, unofficial TCP simulator for developers of astronomical mount software. It is intended as a **complementary test target** alongside other emulators, including MW4's scripted fake mount tests. It is not affiliated with or endorsed by 10Micron or MountWizzard4. It is designed to make selected normal responses and abnormal sequences repeatable; no comparison of feature coverage or superiority is claimed.

MW4's [public mount-link tests](https://github.com/mworion/MountWizzard4/blob/9d88dc53f528818c07af4b6481ed8a635a1015d2/tests/unit_tests/mountcontrol/test_mountLink.py) already use a scripted loopback fake mount and exercise protocol behavior including timeouts and grouped replies. This project offers a separate stateful endpoint that different clients can drive through repeatable synthetic state transitions; it does not claim to replace those tests or to cover unpublished tools.

## Quick start

Install Python 3.11 or newer, extract the release archive and open a terminal in the extracted project directory. The emulator itself uses only the Python standard library; it does not require KStars, Ekos, INDI or a physical mount.

```sh
# Linux or WSL: generic TCP client example
python3 -m emulators.tenmicron --host 127.0.0.1 --port 10001
```

```bat
rem Windows Command Prompt: generic TCP client example
py -3 -m emulators.tenmicron --host 127.0.0.1 --port 10001
```

Connect a generic TCP client to 127.0.0.1:10001. Ctrl-C stops the server; restart resets in-memory state. Change `--host` and `--port` when needed. The protocol has no authentication: expose it only on an isolated, trusted network. The server logs client addresses and command/state data; sanitize logs before sharing.

The MW4 4.0.0b33 desktop settings present 3490/3492. A desktop experiment requires an unused matched emulator port and a disposable MW4 profile; **the full desktop connection procedure is not yet verified**. The tested optional component harness starts its own emulator on a dynamic loopback port. Separately installed MW4 4.0.0b33 declares Python >=3.12,<3.15; it is not included or required to run the emulator.

## What is modeled

| Function / selected commands | Classification | Scope |
| --- | --- | --- |
| `:GVP#`, `:GVN#`, `:GVZ#`, `:GVD#`, `:GVT#` | Synthetic | Configurable identity and fixed synthetic firmware date/time. |
| `:Gt#`, `:Gg#`, `:Gev#`, `:GRTMP#`, `:GRPRS#` | Synthetic | Configurable site/weather, fixed elevation; no sensor or GPS input. |
| `:Ginfo#`, `:Gmte#`, `:GTsid#`, `:Glms#`, `:Glmt#`, `:Guaf#`, `:Go#`, `:Gh#`, `:GA#` | Basic | In-memory status, timing and limits; not an astronomical tracking model. `:Gmte#` follows one published measurement, see PROTOCOL.md. |
| `:Sr...#`, `:Sd...#`, `:MS#`, `:MSfs2#`, `:FLIP#` | Behavioral | Range-checked synthetic target; immediate basic slew; deterministic timed flip/fault model. |
| `:hP#`, `:PO#`, `:AP#`, `:AL#`, `:STOP#` | Basic | Immediate synthetic park/tracking/stop changes; no physical interlocks or mechanical timing. |
| `:GS#`, `:GDUT#`, `:TLESCK#`, `:GaE#` | Synthetic | Fixed sidereal time/UT1 and no-satellite state; encoder-like values and zero errors are placeholders, not measurements. |
| `:U2#`, `:WSG#`, `:Ggui#`, `:GMF#`, `:GMAC#`, `:GWOL#`, `:GAPO#` | Basic / no-op | Selected fixed replies or acknowledged no-op; no discovery or power control. |
| Standalone ACK byte and bare terminator | Basic | Synthetic polar mode reply and stream resynchronization; not a complete LX200 implementation. |
| `:GR#`, `:GD#`, `:GT#`, `:GG#`, `:GL#`, `:GC#`, `:SG…#`, `:SL…#`, `:SC…#`, `:St…#`, `:Sg…#` | Synthetic | Pointing, tracking value, mutable clock and site; no physical accuracy claim. |
| `:modelcnt#`, `:getalst#` | Synthetic | Empty model counts only. |
| GPS, alignment/model management, satellite tracking, actual weather | Unsupported | Not implemented. Unsupported commands are logged and close the connection. |

See [PROTOCOL.md](PROTOCOL.md) for the detailed command list and response limitations; the table is not a firmware specification. Coordinates, time, encoder errors and behavior are synthetic.

## Fault scenarios

For example, add `--scenario pier_change_while_settling` to the startup command to expose an early pier change before settling completes, or use `--scenario refuse`, `stall`, `wrong_target_complete` or `same_side_complete`. Other scenarios include lost replies and tracking-off completion. [SCENARIOS.md](SCENARIOS.md) maps each to tests and notes whether coverage is at model or TCP level. These adversarial cases are informed by operational lessons and simulator experiments; they are not assertions that each failure occurred on real hardware. A pier change or successful pointing poll alone does not prove a mount has settled.

In the tested synthetic early-pier scenario, the side changes and motion status returns zero at 2.5 simulated seconds while the settling flag remains set; it clears at 4 seconds. Selected MW4 components parsed those fields in an isolated Pi test, and the test harness separately checked the settling flag. This is an emulator result, not a measurement or fidelity claim about a physical mount.

## Compatibility and feedback

The Python test suite has been exercised on Linux and Windows CI, including the unchanged evaluation ZIP. Native Windows junction-input rejection, bounded shutdown and repeated CLI interrupt tests pass. The POSIX symlink fixture is skipped on Windows, and the Windows junction fixture is skipped on Linux. Packaging still requires a trusted normal source directory; other reparse-point and filesystem behavior is unqualified. On an isolated Pi, separately installed MW4 4.0.0b33 firmware, location and pointing components were exercised against the emulator, including wire-driven synthetic motion and negative controls. The full MW4 desktop application, model building and physical equipment are unverified. A short isolated native INDI startup and polling scenario was demonstrated separately; it does not establish general native driver compatibility or qualify this archive. Ask users to report client/version, platform, synthetic commands and expected/actual replies; sanitize logs and identifiers. Report reproducible findings at the [project issue tracker](https://github.com/mads0100/10micron-emulator/issues).

With MW4 and PySide6 separately installed, `python compat/mw4_components_smoke.py` runs the optional loopback component smoke; add `--scenario pier_change_while_settling` for the early-pier timeline. These dependencies are not bundled. For a separately supplied read-only native probe, use `python compat/native_probe_smoke.py --probe /path/to/tenmicron-probe`; this is not a full INDI driver test. Run `python -B -m unittest discover -v -s tests` (or `py -3 -B` on Windows) for the standard-library suite.

Project-owned contributions are licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE) for acknowledgements and the scope of third-party references. No manufacturer manual, mount firmware, MW4 implementation, or native probe executable is distributed here.
