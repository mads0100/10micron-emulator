# Protocol coverage

The table describes this simulator, not an authoritative firmware specification. All state, site, identity and weather values are synthetic. Commands end in `#` unless otherwise noted. Unsupported commands are logged and close the client. Return values and timing are model assumptions; they must not be used as evidence of real equipment behavior.

| Function | Implemented subset | Model behavior and limits |
| --- | --- | --- |
| Identity | `:GVP#`, `:GVN#`, `:GVZ#`, `:GVD#`, `:GVT#` | Configurable product, firmware and controller; fixed synthetic date/time. |
| Site/weather | `:Gt#`, `:Gg#`, `:St…#`, `:Sg…#`, `:Gev#`, `:GRTMP#`, `:GRPRS#` | Synthetic configurable latitude and west-positive protocol longitude (including validated setters), temperature and pressure; elevation is fixed. MW4 4.0.0b33 maps positive protocol longitude to west. |
| State | `:Ginfo#`, `:GR#`, `:GD#`, `:GT#`, `:Gmte#`, `:GTsid#` | Synthetic combined position/state, current RA/declination in ultra-precision format, a fixed 60.0 Hz synthetic tracking value, and integer tracking-end minutes; not a physical mount or complete sky model. |
| Synthetic clock | `:GG#`, `:GL#`, `:GC#`, `:SG…#`, `:SL…#`, `:SC…#` | Synthetic local time/date and mutable offset derived from the controller Julian date; setters validate input and reply with raw `1`/`0`. No physical clock accuracy claim. |
| Pointing poll helpers | `:GS#`, `:GDUT#`, `:TLESCK#`, `:GaE#` | Fixed synthetic sidereal time, UT1 offset and no-satellite state; encoder-like fields derive from simulated RA/Dec with zero placeholder errors. No physical encoder, time or accuracy claim. |
| Meridian settings | `:Glms#`, `:Glmt#`, `:Slms…#`, `:Slmt…#`, `:Guaf#`, `:Suaf…#` | Simplified in-memory limits and unattended flag. |
| Target/slew | `:Sr…#`, `:Sd…#`, `:MS#`, `:MSfs2#` | Coordinates checked for range; ordinary target slew completes immediately. |
| Flip | `:FLIP#` | Deterministic motion/settling model and selectable fault scenarios; values and timing are fixture assumptions. |
| Park/tracking | `:hP#`, `:PO#`, `:AP#`, `:AL#`, `:STOP#` | Immediate synthetic state changes; mechanical timing and safety interlocks are not modeled. |
| Discovery/no-op | `:U2#`, `:WSG#`, `:Ggui#`, `:GMF#`, `:GMAC#`, `:GWOL#`, `:GAPO#`, `:RG#`, `:RC#`, `:RM#`, `:RS#`, `:RT0#`, `:RT1#`, `:RT2#` | Fixed synthetic responses or no-reply no-op; no network discovery, power control or real transport. |
| Alignment counts | `:modelcnt#`, `:getalst#` | Both return zero for the synthetic empty model; no model or alignment management. |

Alignment and model management, GPS, actual weather acquisition, many MW4 commands, and firmware behavior are incomplete. A bare `#` is ignored as an LX200 stream resynchronization marker. A standalone ACK byte (`0x06`) returns `P` for the synthetic polar mount; these behaviors have loopback regression coverage. Broader native INDI driver compatibility remains unqualified.
