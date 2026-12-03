# Contributing

Small reproducible fixes are welcome. This project targets the Omarchy/Hyprland
Lua environment and deliberately leaves Jump's protocol, authentication, codecs,
and remote-host configuration to the proprietary client.

## Architecture

- `viewer.py`: GUI/CLI entry point and private GUI log.
- `viewer_app.py`: GTK 4 / libadwaita panel, saved-computer cards, health page.
- `viewer_core.py`: exact viewer-process ownership, single-launch lock, existing
  profile handoff, monitor mapping, window recovery, and bounded log observations.
- `jump-remote-keyboard.lua`: tagged-window keyboard submap and focus rule.
- `install.py`: per-user installation, configuration, and conservative removal.

The layout manager polls every 0.7 seconds while the client is running. It routes
display roles once and retries sleeping monitors or incomplete title/fullscreen
transitions. It leaves later manual moves alone. Health reports omit account
credentials, saved-computer names, and identifiers; raw vendor logs are private.

## Validation

Run the commands in the README. Tests use temporary directories, fake payloads,
mocked desktop calls, and a mocked Lua API. They must not focus windows or connect
to a real computer. CI runs Python behavior tests on 3.12 and 3.14, validates a
generated desktop entry, runs Lua keyboard checks, and builds both GTK pages on
an isolated display. This does not prove live streaming compatibility.

For a change affecting runtime integration, arrange a separate live acceptance
session and record:

1. Fresh prefix and normal Jump sign-in with a user-supplied client.
2. One-display connection, disconnect, and computer-list recovery.
3. Two-display connection, primary normal geometry, secondary fullscreen.
4. Several workspace switches with typing and editor shortcuts on return.
5. Monitor sleep/wake, reconnect, and remote reboot with saved display count.
6. Active codec before/after reconnect, without assuming preference persistence.

Do not run these disruptive checks against someone's active editing session.
Record separately which checks were automated, visually inspected, or confirmed
by a person. Source packaging has automated coverage; the new installation path
does not yet have a fresh remote-session acceptance record.

## Repository boundaries

Commit source and synthetic fixtures only. Keep proprietary clients, extracted
libraries, installers, prefixes, connection files, registries, raw logs, private
screenshots, and personal configuration out of Git. The `.gitignore` blocks common
runtime artifacts; review the actual staged files before committing.

Changes to installation must preserve connection data and reject unrelated files.
Changes to window matching must exclude credential dialogs and unrelated Wine
applications. Changes to health reporting must preserve unknown states and avoid
equating historical exception signatures with verified crashes.
