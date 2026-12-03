# Configuration and troubleshooting

Start with `jump-viewer health`. It reports local state and historical log markers;
it does not measure current latency, video quality, or playback speed. An updater
exception count is not a count of main-viewer crashes. Missing access to the
systemd bus is reported as unknown. Incoming-access checks cover the two named
Jump systemd services, not every possible remote-access service.

## Files are missing

Run `python3 install.py configure --client ... --proton ... --steam ...` from the
repository, choosing existing paths. Keep all files beside `JumpClient.exe` intact.
Proton is the `proton` entry script, not `wine` or `wineserver`. The Steam path is
the installation directory, including when Proton is in a separate Steam library.

The prefix is created on first client launch, so a missing prefix is expected
before then. This release does not import an existing prefix or its credentials.
Sign in normally inside Jump Desktop. The launcher keeps profile files read-only.

The preferences file is `viewer-preferences.json` in the private data directory.
The configure command preserves supported settings when changing individual fields.
Restart the launcher/client for runtime and interface-scale changes to apply.
Optional `viewer_sha256` accepts a 64-character SHA-256 baseline for your own client;
a match means only that it agrees with that baseline, not that a vendor signature
was authenticated. Without a baseline, integrity is reported as not verified.

## Wrong monitor, sleep, or reconnect

1. Check `python3 install.py monitors` against `hyprctl -j monitors`.
2. Configure exact physical identities, including any disambiguating suffix.
3. Turn on both chosen monitors. A missing or sleeping selected display causes
   placement to wait; the launcher does not substitute another monitor.
4. Confirm Jump is creating separate `Display 1` and `Display 2` windows. Save
   the virtual-display count in Jump's connection editor as well as selecting it
   during a live session.

Omarchy maps local workspace 5 to different global IDs on different monitors.
Do not hardcode a global workspace ID. Manual window moves are left alone after
initial placement. The manager watches title changes because reconnecting windows
can receive their numbered display title late.

The computer list is intentionally parked in `special:jump-controls` during a
remote session. `jump-viewer focus` returns to the primary remote window, or
recovers the computer list after disconnect. Do not kill all Wine processes to
recover a window; other applications may also use Wine.

If Omarchy's monitor map or Lua API is unavailable, automatic placement may not
work. This project does not currently support other compositors.

## Keyboard shortcuts or focus stop working

Use **Ctrl+Alt+Escape** to switch between remote keys and local shortcuts. Check
that the optional keyboard module was loaded once, after normal bindings, and
that `hyprctl configerrors` is empty. It applies `allows_input=true` only to
tagged `steam_app_0` remote windows to address Wine focus recovery after workspace
switches. Computer-list and helper windows are excluded.

Jump has its own keyboard profile and shortcut settings. Preserve any profile
already working for your remote Mac/editor. The integration never changes those
settings or your global NumLock/numpad configuration. NumLock affected Wine input
in the originating setup; investigate it only if you reproduce that symptom.

## Performance and codec persistence

Use Jump's live connection statistics when assessing network transport, packet
loss, codec, frame rate, and decode behavior. A low idle frame rate is not a motion
benchmark. Compare the same scene, resolution, monitor count, and network conditions.

The tested Proton runtime used software decoding, including Fluid 2/AV1 paths.
Trying **Remote → Codec → Fluid** produced a subjective improvement in one setup.
Neither hardware decoding nor lower latency than the browser is guaranteed.

A codec preference that was written and checked on disk later returned to `auto`.
The writer and lifecycle trigger have not been identified. Check the live codec
after reconnecting; do not assume a saved file establishes the active codec.
This launcher does not patch those fields, change your FPS limit, or alter virtual
display settings to hide the issue.

## Reporting an issue

Include launcher commit, Omarchy/Hyprland versions, Proton version, client version,
number of displays, and reproduction steps. Describe what you actually observed
separately from health-check output. Review the structured health report before
sharing it. Do not attach `.jump` profiles, Wine registries, full prefixes, raw
client logs, or screenshots of private remote work.
