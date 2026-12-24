# Changes

## Unreleased

- `:Gmte#` follows a published measurement on one GM2000HPS (firmware 3.1.16): time to the flip limit only, four digits, a what-if value when parked or with tracking off, four minutes per degree of right-ascension axis travel. [PROTOCOL.md](PROTOCOL.md) separates measured, stated and assumed behavior.
- A goto now moves the value with the change in right ascension and can land on the other pier side. Parking sets the value to a fixture value for the park position. Changing the tracking limit moves the value.
- New: altitude limits (`:Go#`, `:Gh#`, `:So…#`, `:Sh…#`) and `:GA#`. Tracking stops by itself at the low limit and `:AP#` does not restart it there.
- The released 0.1.0-preview.1 archive is unchanged. A release of this state needs a new version and archive checksum.

## 0.1.0-preview.1

- Initial standalone developer preview with a standard-library TCP simulator, simplified controller state, deterministic fault scenarios and protocol coverage documentation.
- Bound connections, idle time and incomplete frame age; contain malformed input and validate coordinates. Handle LX200 ACK and leading-terminator resynchronization.
- Join client handlers through final logging and stop timed receives promptly across Windows and Linux.
- Include synthetic controller clock/site setters and selected client startup queries; no real-device fidelity claim.
- Build an explicit, reproducible ZIP; reject symlink and Windows reparse-point inputs, including in-tree junctions.
- Provide a standard-library regression suite, optional separately installed client component harnesses, and compatibility limitations.

See [PROTOCOL.md](PROTOCOL.md), [SCENARIOS.md](SCENARIOS.md) and [RELEASE-NOTES.md](RELEASE-NOTES.md).
