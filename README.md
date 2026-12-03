# Jump Viewer

[![Tests](https://github.com/BrokenPax/jump-viewer/actions/workflows/tests.yml/badge.svg)](https://github.com/BrokenPax/jump-viewer/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

An **experimental, unofficial Jump Desktop launcher for Omarchy and Hyprland**.
It runs your separately installed Windows Jump Desktop viewer through Proton,
with a GTK launcher, physical-monitor placement, keyboard passthrough, and local
health checks. It grew out of a Linux-to-Mac video-editing workflow.

This repository contains the launcher and desktop integration. Jump Desktop's
client, streaming protocol, account service, and codecs are provided by Jump
Desktop. This project is not affiliated with or endorsed by Phase Five Systems.

## What it does

- Opens saved computers from a native GTK 4 / libadwaita panel.
- Places remote Display 1 on your primary monitor's local workspace 5 and Display
  2 fullscreen on your chosen second monitor's workspace 5.
- Tracks physical monitor identities across connector changes and waits for a
  sleeping monitor instead of sending its session to the wrong screen.
- Recovers the computer list after disconnect and handles late display-title changes.
- Offers scoped keyboard passthrough with **Ctrl+Alt+Escape** to restore local shortcuts.
- Checks local files, processes, window placement, and dated log observations.

The installer installs only the launcher. It does not install incoming remote
access services, modify your keyboard settings, or download proprietary software.

## Requirements

- Linux x86-64, **Omarchy with its monitor-workspace map and Hyprland Lua API**.
  Other desktops and older Hyprland configurations are untested.
- Python 3.12+, GTK 4.12+, libadwaita 1.x, Python GObject, XWayland, and `xprop`.
- Steam and an installed Proton runtime. Proton Experimental is the default.
- Your own complete Windows Jump Desktop viewer installation containing
  `JumpClient.exe` and its accompanying files, plus access to your remote computer.
  Obtain the viewer from [Jump Desktop](https://docs.jumpdesktop.com/viewer/install/)
  and follow its [license terms](https://jumpdesktop.com/terms.html).

**The Windows viewer payload is a prerequisite.** This alpha does not download,
extract, or run Jump's installer for you. Copying only `JumpClient.exe` without its
supporting files is insufficient. A new vendor-installer workflow under Proton
has not been validated.

On an existing Omarchy installation, the launcher dependencies can be installed with:

```bash
omarchy pkg add python python-gobject gtk4 libadwaita xorg-xprop desktop-file-utils
```

Install Steam and your chosen Proton version separately before continuing.

## Setup

1. Clone and install the launcher for your user; no `sudo` is needed for this step:

   ```bash
   git clone https://github.com/BrokenPax/jump-viewer.git
   cd jump-viewer
   python3 install.py install
   ```

2. Point it at your client and runtime. Replace these example paths with real ones:

   ```bash
   python3 install.py configure \
     --client "/absolute/path/to/your/Jump Desktop/Client/JumpClient.exe" \
     --proton "$HOME/.local/share/Steam/steamapps/common/Proton - Experimental/proton" \
     --steam "$HOME/.local/share/Steam"
   ```

3. Choose physical monitors using the identity in the **third tab-separated column**:

   ```bash
   python3 install.py monitors
   python3 install.py configure \
     --primary-monitor "Exact primary identity" \
     --secondary-monitor "Exact secondary identity"
   ```

   For a single display, omit `--secondary-monitor`. To remove a previous second
   display choice, use `python3 install.py configure --clear-secondary`.
   Without a primary choice, placement uses the focused monitor when arranging.
   Selecting a primary explicitly is recommended for a stable layout.

4. Optionally enable remote shortcut handling. Add this once to
   `~/.config/hypr/hyprland.lua`, **after Omarchy's normal bindings are loaded**:

   ```lua
   dofile((os.getenv("XDG_DATA_HOME") or os.getenv("HOME") .. "/.local/share")
     .. "/jump-viewer-launcher/jump-remote-keyboard.lua")
   ```

   Validate the change:

   ```bash
   hyprctl reload
   hyprctl configerrors
   ```

   While a remote window is focused, **Ctrl+Alt+Escape** toggles local shortcuts.
   Leaving the remote window restores local shortcuts; returning enables remote
   mode again. The module targets only the viewer's tagged remote windows.
   It uses Hyprland's documented [Lua window rules](https://wiki.hypr.land/configuring/core/rules/window-rules/).

5. Open **Jump Viewer** from the application launcher, or run:

   ```bash
   ~/.local/bin/jump-viewer
   ```

   Open the computer list and sign in through Jump Desktop. The first run creates
   an isolated Proton prefix. Saved computers appear after refreshing the panel.
   The remote computer must already be configured for access through Jump Desktop.

For two remote displays, select **two virtual displays** and **a separate window
per display** in Jump's connection settings, then save them there. The launcher
places the resulting windows; it does not rewrite Jump connection profiles.
Jump's own View → Fullscreen may also be needed on Display 2 to hide its menu bar.

## Commands and data

```bash
jump-viewer health          # Local diagnostic report; no connection attempt
jump-viewer health --save   # Save the report privately
jump-viewer client         # Open the Windows computer list directly
jump-viewer focus          # Return to an existing viewer window
```

Use `~/.local/bin/jump-viewer` if that directory is not on your `PATH`.

| Location | Contents |
| --- | --- |
| `~/.local/share/jump-viewer-launcher/` | Installed open-source launcher files |
| `~/.local/bin/jump-viewer` | Command-line entry point |
| `~/.local/share/applications/io.github.BrokenPax.JumpViewer.desktop` | Application launcher entry |
| `~/.local/share/jump-viewer/` | Private preferences, logs, reports, and Proton prefix |
| `~/.local/share/jump-viewer/proton-data/pfx/` | Windows client settings and credentials |

`XDG_DATA_HOME` changes the share-directory base. `JUMP_VIEWER_HOME` overrides the
private data directory; set it consistently for configuration and launch commands.
`JUMP_VIEWER_PROTON` overrides the configured Proton script. Use absolute paths.
Preferences are written with mode `0600`. Raw client/runtime logs can contain
private information; review any diagnostic material before posting it.

See [configuration and troubleshooting](docs/troubleshooting.md) for display,
keyboard, codec, and recovery details.

## Status and limits

This is an **alpha for an experienced Omarchy user**, with a deliberately narrow
tested configuration. Automatic placement handles remote displays 1 and 2.
Local workspace slot 5 is currently fixed on each selected monitor.

The originating setup used Omarchy 4.5, Hyprland 0.56, Windows Jump Desktop
10.15.53.0, Proton Experimental 11.0, and a remote Mac. Those live troubleshooting
results predate this portable packaging. Tests cover launcher behavior and clean
installation/removal; a fresh end-to-end remote session with this packaging still
needs acceptance testing.

Software decoding was observed in that setup. A Fluid codec trial felt somewhat
better, but no measured advantage over the browser viewer was established. A
saved codec preference later reverted to `auto`; its persistence remains
unresolved. No automatic codec or connection-profile changes are included here.
The [browser viewer](https://app.jumpdesktop.com) remains an alternative.

## Development

```bash
python3 -m unittest discover -v
lua test_keyboard.lua
bash -n launch-desktop.sh launch-viewer.sh
```

Core and installer tests need no proprietary binaries, accounts, or remote Mac.
`desktop-file-validate` enables the desktop-entry validation test. GitHub Actions
also builds the GTK home and health pages in an isolated Xvfb display.
See [contributing](CONTRIBUTING.md) for architecture and live acceptance checks.

## Update and uninstall

Close this launcher's viewer before updating, then run `git pull --ff-only` and
`python3 install.py install` from the clone. The installer keeps runtime data and
refuses to replace unrelated launcher files.

To uninstall, first remove the optional `dofile(...)` line from Hyprland and run
`hyprctl reload` followed by `hyprctl configerrors`. Then:

```bash
python3 install.py uninstall
```

Uninstall removes unmodified installed launcher files. It preserves locally
edited files, the private data directory, client payload, and saved connections.

## License

The launcher, integration code, tests, and original icon are under the [MIT license](LICENSE).
Jump Desktop, Proton, Steam, and their components retain their own licenses and
are not redistributed here. Jump Desktop is a trademark of its respective owner.
