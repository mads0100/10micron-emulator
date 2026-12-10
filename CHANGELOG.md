# Changes

## 0.1.0-preview.1

- Initial standalone developer preview with a standard-library TCP simulator, simplified controller state, deterministic fault scenarios and protocol coverage documentation.
- Bound connections, idle time and incomplete frame age; contain malformed input and validate coordinates. Handle LX200 ACK and leading-terminator resynchronization.
- Join client handlers through final logging and stop timed receives promptly across Windows and Linux.
- Include synthetic controller clock/site setters and selected client startup queries; no real-device fidelity claim.
- Build an explicit, reproducible ZIP; reject symlink and Windows reparse-point inputs, including in-tree junctions.
- Provide a standard-library regression suite, optional separately installed client component harnesses, and compatibility limitations.

See [PROTOCOL.md](PROTOCOL.md), [SCENARIOS.md](SCENARIOS.md) and [RELEASE-NOTES.md](RELEASE-NOTES.md).
