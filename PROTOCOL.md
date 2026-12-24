# Protocol coverage

The table describes this simulator, not an authoritative firmware specification. All state, site, identity and weather values are synthetic. Commands end in `#` unless otherwise noted. Unsupported commands are logged and close the client. Return values and timing are model assumptions; they must not be used as evidence of real equipment behavior.

| Function | Implemented subset | Model behavior and limits |
| --- | --- | --- |
| Identity | `:GVP#`, `:GVN#`, `:GVZ#`, `:GVD#`, `:GVT#` | Configurable product, firmware and controller; fixed synthetic date/time. |
| Site/weather | `:Gt#`, `:Gg#`, `:St…#`, `:Sg…#`, `:Gev#`, `:GRTMP#`, `:GRPRS#` | Synthetic configurable latitude and west-positive protocol longitude (including validated setters), temperature and pressure; elevation is fixed. MW4 4.0.0b33 maps positive protocol longitude to west. |
| State | `:Ginfo#`, `:GR#`, `:GD#`, `:GT#`, `:Gmte#`, `:GTsid#`, `:GA#` | Synthetic combined position/state, current RA/declination in ultra-precision format, a fixed 60.0 Hz synthetic tracking value, four-digit tracking-end minutes and the synthetic altitude; not a physical mount or complete sky model. See "Tracking-end time" below. |
| Synthetic clock | `:GG#`, `:GL#`, `:GC#`, `:SG…#`, `:SL…#`, `:SC…#` | Synthetic local time/date and mutable offset derived from the controller Julian date; setters validate input and reply with raw `1`/`0`. No physical clock accuracy claim. |
| Pointing poll helpers | `:GS#`, `:GDUT#`, `:TLESCK#`, `:GaE#` | Fixed synthetic sidereal time, UT1 offset and no-satellite state; encoder-like fields derive from simulated RA/Dec with zero placeholder errors. No physical encoder, time or accuracy claim. |
| Meridian settings | `:Glms#`, `:Glmt#`, `:Slms…#`, `:Slmt…#`, `:Guaf#`, `:Suaf…#` | Simplified in-memory limits and unattended flag. Changing the tracking limit moves the tracking-end time by four minutes per degree. |
| Altitude limits | `:Go#`, `:Gh#`, `:So…#`, `:Sh…#` | Low limit −5 to +45 and high limit 0 to +90, in whole degrees; setters reply raw `1`/`0`. The low limit stops tracking; the high limit is stored only. |
| Target/slew | `:Sr…#`, `:Sd…#`, `:MS#`, `:MSfs2#` | Coordinates checked for range; ordinary target slew completes immediately and moves the tracking-end time with the right-ascension change. |
| Flip | `:FLIP#` | Deterministic motion/settling model and selectable fault scenarios; values and timing are fixture assumptions. |
| Park/tracking | `:hP#`, `:PO#`, `:AP#`, `:AL#`, `:STOP#` | Immediate synthetic state changes; mechanical timing and safety interlocks are not modeled. Parking sets the tracking-end time to the park position's fixture value. `:AP#` is ignored while the target is at the low limit. |
| Discovery/no-op | `:U2#`, `:WSG#`, `:Ggui#`, `:GMF#`, `:GMAC#`, `:GWOL#`, `:GAPO#`, `:RG#`, `:RC#`, `:RM#`, `:RS#`, `:RT0#`, `:RT1#`, `:RT2#` | Fixed synthetic responses or no-reply no-op; no network discovery, power control or real transport. |
| Alignment counts | `:modelcnt#`, `:getalst#` | Both return zero for the synthetic empty model; no model or alignment management. |

Alignment and model management, GPS, actual weather acquisition, many MW4 commands, and firmware behavior are incomplete. A bare `#` is ignored as an LX200 stream resynchronization marker. A standalone ACK byte (`0x06`) returns `P` for the synthetic polar mount; these behaviors have loopback regression coverage. Broader native INDI driver compatibility remains unqualified.

## Tracking-end time (`:Gmte#`)

The model follows one published set of measurements: Hans Lambermont's [comment of 23 December 2026](https://invent.kde.org/education/kstars/-/merge_requests/1852#note_1765375) on KStars merge request 1852. He read `:Gmte#` every 15 seconds on one GM2000HPS with firmware 3.1.16, a tracking limit of 20° and unattended flip off. Nothing here is shown for another mount model or firmware version. The emulator's default product string and firmware number are synthetic and do not change that.

The protocol manual says `:Gmte#` returns the estimated time to tracking end "due to horizon / flip limits reached", as `NNNN#` in minutes. The measurement agrees with the flip limit and contradicts the horizon part.

| Behavior in the emulator | Basis | Test |
| --- | --- | --- |
| Counts down one per minute while tracking. | Measured (83 to 76). | `test_counts_down_one_per_minute_while_tracking` |
| Reply is four digits. | Measured reading `0083`; manual `NNNN#`. | `test_reply_is_four_digits` |
| Parked, the value is not zero and does not count. | Measured (0083 throughout). | `test_parked_value_is_the_park_position_and_does_not_count` |
| Tracking started at the park position counts from the parked value. | Measured. | `test_tracking_from_park_position_starts_at_the_parked_value` |
| Frozen while tracking is off. | Measured (76 for 3 minutes). | `test_tracking_off_freezes_the_value` |
| Moving the right-ascension axis with tracking off changes it by four minutes per degree. | Measured (14.2° took 83 to 139). | `test_axis_move_with_tracking_off_changes_the_value_four_minutes_per_degree` |
| The altitude limits do not change it. | Measured for a low limit of +2 and a high limit of +2. | `test_altitude_limits_do_not_change_the_value` |
| At the low limit the mount stops tracking by itself while the value is still large, 0.16° above the limit as `:GA#` reports it. | Measured once (135 minutes left; target sinking at 1.8° per hour). | `test_tracking_stops_at_the_low_limit_while_the_value_stays_large` |
| Tracking does not restart until the low limit is lowered. | Measured. | `test_tracking_does_not_restart_until_the_low_limit_is_lowered` |
| Turning unattended flip on while parked does not change it. | Measured. | `test_unattended_flip_setting_does_not_change_the_parked_value` |
| Never more than 12 hours plus the tracking limit; no "no limit" value. | Stated in the comment, not listed as a measurement. | `test_value_never_exceeds_half_a_day_plus_the_limit` |
| Changing the tracking limit moves the value by four minutes per degree. | Inferred from "four minutes per degree to the flip-limit angle"; MountWizzard4 computes time to meridian as the value minus four times the tracking limit. | `test_tracking_limit_moves_the_value_four_minutes_per_degree` |

Simulator assumptions, not measured:

- The value rounds down to the whole minute. The measurement does not show where within a minute the reading changes.
- The direction of an axis move. The comment says a move "west" raised the value. The emulator raises it for a goto to a larger right ascension and lowers it for a smaller one, which is the direction tracking takes it.
- A goto past either end of the axis range lands on the other pier side, half a turn away (`test_goto_past_the_axis_range_lands_on_the_other_pier_side`). Which side real firmware prefers where both are possible is not modeled.
- The parked value is a fixture (`park_tracking_end_seconds`, 83 minutes, the one measured reading). A real park position gives its own value.
- The status after the low-limit stop is `low_limit_stop_status`, default 7. The comment does not give the status.
- The 0.16° margin (`low_limit_stop_margin_degrees`) is one reading. Which altitude firmware compares, and how refraction or a pointing model enter, is unknown.
- The same threshold blocks `:AP#`. A low limit raised above a tracking target stops tracking at the next poll.
- Reply formats of `:Go#`, `:Gh#` and `:GA#`, and the accepted `:So…#` and `:Sh…#` forms.
- Altitude does not come from a sky model. It stays where the fixture puts it unless `altitude_rate_degrees_per_hour` is set, and then changes only while tracking.
- Right ascension does not drift while tracking is off, so a later goto accounts only for the difference in right ascension.
- The 711 minutes after a completed `:FLIP#`, as before.

Not measured and not modeled: what happens when the value reaches zero while tracking (the emulator keeps tracking at `0000`), a flip at the limit with unattended flip on, a tracking stop at the high limit, and the timing of park and unpark.

Fixtures may still write `tracking_end_seconds`, `alt_degrees`, the limits, `status` and `pier_side` on the model state directly.
