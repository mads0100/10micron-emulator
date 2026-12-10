# 0.1.0-preview.1 — developer preview

An unofficial, independent, synthetic TCP endpoint for mount-software development. Python 3.11+ standard library only; no real mount, KStars, INDI or MW4 required. See [README.md](README.md) for Linux/WSL and Windows startup and [PROTOCOL.md](PROTOCOL.md) for the supported subset.

Features include configurable synthetic identity and site, simplified pointing and clock, timed flip and settling, selectable adverse outcomes, bounded TCP framing and idle handling, and joined client-handler shutdown. The packaging tool rejects symlink and Windows reparse-point inputs and writes a deterministic allowlisted ZIP from a trusted, unmodified checkout.

The underlying implementation and test suite have been exercised on Linux and Windows with Python 3.11 and 3.13; the POSIX symlink and Windows junction fixtures are platform-specific. Selected MW4 4.0.0b33 firmware, location and pointing components have been exercised against synthetic loopback motion and negative controls. A limited native INDI startup and polling experiment is not general driver qualification. Full MW4 desktop connectivity, model building, GPS, actual weather, physical accuracy and real hardware safety are not established. Optional MW4/PySide6 and native probe software must be obtained separately.

This preview is intended for feedback, particularly around abnormal command sequences and state transitions. Report issues at https://github.com/mads0100/10micron-emulator/issues with sanitized synthetic traces. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
