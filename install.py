#!/usr/bin/env python3
"""Install the launcher for the current user, configure it, or remove its files.

Does not download software, start a viewer, edit Hyprland, or install services.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
from dataclasses import dataclass

import viewer_core as core


APP_ID = "io.github.BrokenPax.JumpViewer"
SOURCE = Path(__file__).resolve().parent
FILES = ("viewer.py", "viewer_core.py", "viewer_app.py", "launch-desktop.sh",
         "launch-viewer.sh", "jump-remote-keyboard.lua", "viewer-icon.svg", "install.py", "LICENSE")
MARKER = ".jump-viewer-install.json"


@dataclass(frozen=True)
class Locations:
    app: Path
    command: Path
    desktop: Path

    @classmethod
    def current(cls):
        share = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")).expanduser().resolve()
        return cls(share / "jump-viewer-launcher", Path.home() / ".local/bin/jump-viewer",
                   share / "applications" / (APP_ID + ".desktop"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def desktop_value(value):
    return str(value).replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")


def desktop_argument(value):
    # Desktop Entry string escaping is applied after Exec argument escaping.
    value = str(value).replace("%", "%%")
    for character in ('\\', '"', '`', '$'):
        value = value.replace(character, "\\" + character)
    return '"' + desktop_value(value) + '"'


def desktop_text(app):
    command = "/usr/bin/python3 " + desktop_argument(app / "viewer.py")
    return f"""[Desktop Entry]
Type=Application
Name=Jump Viewer
Comment=Unofficial Jump Desktop launcher for Omarchy and Hyprland
Exec={command}
Icon={desktop_value(app / 'viewer-icon.svg')}
Terminal=false
Categories=Network;RemoteAccess;
StartupNotify=true
StartupWMClass={APP_ID}
Keywords=Jump;Desktop;Remote;
Actions=Direct;
X-JumpViewer-Managed=true

[Desktop Action Direct]
Name=Open viewer directly
Exec={command} client
"""


def install(locations=None):
    locations = locations or Locations.current()
    app, command, desktop = locations.app, locations.command, locations.desktop
    # Check every destination before the first write. Never replace an unrelated app.
    manifest = core.read_json(app / MARKER, {})
    if app.is_symlink() or (app.exists() and (not isinstance(manifest, dict) or manifest.get("app_id") != APP_ID)):
        raise ValueError(f"Refusing to replace an unmanaged installation: {app}")
    for path, marker in ((command, "# Managed by jump-viewer installer."), (desktop, "X-JumpViewer-Managed=true")):
        if path.is_symlink() or (path.exists() and marker not in path.read_text()):
            raise ValueError(f"Refusing to replace an unrelated file: {path}")
    for name in FILES:
        if not (SOURCE / name).is_file():
            raise ValueError(f"Source file missing: {name}")
        if (app / name).is_symlink():
            raise ValueError(f"Refusing to overwrite a symbolic link: {app / name}")
    app.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        if (SOURCE / name).resolve() != (app / name).resolve():
            shutil.copyfile(SOURCE / name, app / name)
        (app / name).chmod(0o755 if name.endswith(".sh") else 0o644)
    command.parent.mkdir(parents=True, exist_ok=True)
    command.write_text("#!/usr/bin/env bash\n# Managed by jump-viewer installer.\nexec /usr/bin/python3 "
                       + shlex.quote(str(app / "viewer.py")) + ' "$@"\n')
    command.chmod(0o755)
    desktop.parent.mkdir(parents=True, exist_ok=True)
    desktop.write_text(desktop_text(app))
    desktop.chmod(0o644)
    core.private_json(app / MARKER, {"app_id": APP_ID, "files": {name: digest(app / name) for name in FILES},
                                  "command": digest(command), "desktop": digest(desktop)})
    return locations


def uninstall(locations=None):
    locations = locations or Locations.current()
    app = locations.app
    manifest = core.read_json(app / MARKER, {})
    if app.is_symlink() or not isinstance(manifest, dict) or manifest.get("app_id") != APP_ID:
        raise ValueError("No managed installation found. Nothing removed.")
    kept = []
    candidates = [(app / name, manifest.get("files", {}).get(name)) for name in FILES]
    candidates += [(locations.command, manifest.get("command")), (locations.desktop, manifest.get("desktop"))]
    for path, expected in candidates:
        if path.is_symlink() or (path.exists() and (not path.is_file() or digest(path) != expected)):
            kept.append(str(path))
        elif path.is_file():
            path.unlink()
    # Keep unknown/locally edited files and the manifest when anything remains.
    cache = app / "__pycache__"
    if cache.is_dir() and not cache.is_symlink():
        module_names = {Path(name).stem for name in FILES if name.endswith(".py")}
        for path in cache.iterdir():
            if path.is_file() and path.name.split(".")[0] in module_names and path.suffix == ".pyc":
                path.unlink()
        if not any(cache.iterdir()):
            cache.rmdir()
    if not kept and set(app.iterdir()) == {app / MARKER}:
        (app / MARKER).unlink()
        app.rmdir()
    return kept


def configure(args, layout=None):
    layout = layout or core.Layout()
    settings = core.preferences(layout)
    for option, key in (("client", "client_path"), ("proton", "proton_path"), ("steam", "steam_path")):
        raw = getattr(args, option, None)
        if raw is None:
            continue
        path = Path(raw).expanduser().resolve()
        if any(ord(c) < 32 for c in str(path)):
            raise ValueError("Paths cannot contain control characters.")
        valid = path.is_dir() if option == "steam" else path.is_file()
        if not valid:
            raise ValueError(f"{option} path not found: {path}")
        if option == "client" and path.name != "JumpClient.exe":
            raise ValueError("Choose JumpClient.exe from your Windows viewer installation.")
        settings[key] = str(path)
    for option, key in (("primary_monitor", "session_monitor"), ("secondary_monitor", "secondary_monitor")):
        value = getattr(args, option, None)
        if value is not None:
            if not value or len(value) > 4096 or any(ord(c) < 32 for c in value):
                raise ValueError("A monitor identity must be a nonempty single line.")
            settings[key] = value
    if getattr(args, "clear_secondary", False):
        settings.pop("secondary_monitor", None)
    if getattr(args, "scale", None):
        settings["ui_scale"] = args.scale
    path = layout.root / "viewer-preferences.json"
    core.private_json(path, settings)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("install", help="Install only this user's launcher files")
    actions.add_parser("uninstall", help="Remove launcher files; preserve all connection data")
    actions.add_parser("monitors", help="Print identities from Omarchy's workspace map")
    config = actions.add_parser("configure", help="Save paths and physical monitor choices")
    config.add_argument("--client", help="Absolute path to your JumpClient.exe; keep its adjacent files")
    config.add_argument("--proton", help="Path to the Proton entry script")
    config.add_argument("--steam", help="Steam installation directory")
    config.add_argument("--primary-monitor", help="Exact identity printed by the monitors command")
    secondary = config.add_mutually_exclusive_group()
    secondary.add_argument("--secondary-monitor", help="Exact identity for remote Display 2")
    secondary.add_argument("--clear-secondary", action="store_true")
    config.add_argument("--scale", choices=["1", "1.25", "1.5", "1.75", "2"])
    args = parser.parse_args()
    try:
        if args.action == "install":
            locations = install()
            print(f"Installed {locations.command}\nDesktop entry: {locations.desktop}")
            print("Next: configure your own Windows client and Proton, then enable the optional keyboard module. See README.md.")
        elif args.action == "uninstall":
            kept = uninstall()
            print("Removed unmodified launcher files. Runtime data and saved connections were preserved.")
            if kept:
                print("Kept locally modified files:\n" + "\n".join(kept))
        elif args.action == "configure":
            print("Saved " + str(configure(args)) + ". Changes apply at the next launcher start.")
        else:
            print(core.WORKSPACE_STATE.read_text(), end="")
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
