# Synthetic scenarios and regression coverage

Start with `--scenario NAME`; the default is `complete`. These are repeatable simulator assumptions and adversarial test cases, not claims that real firmware has precisely these outcomes or timings. Tests run locally with `python -B -m unittest discover -v -s tests`; use `py -3` on Windows. Some tests invoke the model directly and others use loopback TCP; the distinction is listed below.

| Scenario | Synthetic behavior after `:FLIP#` | Existing test evidence |
| --- | --- | --- |
| `complete` | Accept, simulate motion and settling, then tracking on the opposite pier. | `test_complete_is_physical_and_time_driven` (model), `test_wire_slew_and_flip_updates_pointing_frames` (TCP). |
| `pier_change_while_settling` | Change pier before the settling flag clears. | `test_pier_side_can_change_before_settling_finishes` (model), `test_wire_early_pier_change_is_still_settling` (TCP); optional MW4 component harness compares parsed state. |
| `refuse` / `refuse_changed` | Refuse; the latter also changes synthetic status. | `test_refusal_can_leave_state_unchanged_or_changed` (model); MW4 harness `--scenario refuse` is a negative control. |
| `lost_reply_complete` / `lost_reply_unchanged` | Drop the acknowledgement/connection after accepting; later model outcome differs by case. | `test_lost_reply_does_not_undo_physical_acceptance` (model); end-to-end client recovery is not established by this test. |
| `stall` | Remain in simulated motion without completion. | MW4 harness `--scenario stall` is a negative control; not an automatic recovery implementation. |
| `same_side_complete` / `wrong_target_complete` / `tracking_off_complete` | Report a completed-looking state with unchanged pier, changed target, or tracking off. | `test_false_completion_variants_are_not_normalized` (model); same-side and wrong-target MW4 harness cases are negative controls. |

The tracking-end time has one model test per behavior in `TrackingEndTests`; [PROTOCOL.md](PROTOCOL.md) lists them with the published measurement or the assumption behind each.

`test_loopback_framing`, `test_invalid_input_is_contained_and_server_remains_available`, and `test_partial_frame_has_absolute_deadline` exercise the base server's TCP framing and bounds. Standalone ACK and leading-clear framing are also covered by loopback tests. The low altitude limit stops tracking as described in PROTOCOL.md. Physical park interlocks, GPS, alignment and mount-model management are not implemented. Synthetic values and limits are in [PROTOCOL.md](PROTOCOL.md).

The project has historical **simulator** exercises of lost replies and recovery; they motivate fault coverage but are not proof those specific failures occurred on a physical mount. A separately observed physical behavior must be backed by a shareable, independently reviewed source before being described as a hardware fact. In particular, an early pier indication alone must not be interpreted as proof that motion or settling is complete.
