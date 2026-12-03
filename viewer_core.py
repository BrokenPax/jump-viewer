"""Local lifecycle and diagnostics for the isolated Jump Desktop viewer.

No host installation, network API, credential store, or profile writes.
"""
from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass


ROOT = Path(__file__).resolve().parent
DATA_ROOT = Path(os.environ.get("JUMP_VIEWER_HOME", str(Path(os.environ.get(
    "XDG_DATA_HOME", Path.home() / ".local/share")) / "jump-viewer"))).expanduser().resolve()
STEAM = Path.home() / ".local/share/Steam"
PROTON = STEAM / "steamapps/common/Proton - Experimental/proton"
WORKSPACE_STATE = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "omarchy/monitor-workspaces"


def settings_at(root):
    """Read only supported launcher settings; never read connection secrets here."""
    try:
        value = json.loads((root / "viewer-preferences.json").read_text())
    except (OSError, UnicodeError, ValueError):
        value = {}
    if not isinstance(value, dict):
        value = {}
    scale = value.get("ui_scale", "1.5")
    result = {"ui_scale": scale if isinstance(scale, str) and scale in {"1", "1.25", "1.5", "1.75", "2"} else "1.5"}
    for key in ("session_monitor", "secondary_monitor", "client_path", "proton_path", "steam_path"):
        item = value.get(key)
        if not isinstance(item, str) or not 0 < len(item) <= 4096 or any(ord(c) < 32 for c in item):
            continue
        if key.endswith("_path"):
            path = Path(item).expanduser()
            if not path.is_absolute():
                continue
            item = str(path)
        result[key] = item
    checksum = value.get("viewer_sha256")
    if isinstance(checksum, str) and re.fullmatch(r"[0-9a-fA-F]{64}", checksum):
        result["viewer_sha256"] = checksum.lower()
    return result


@dataclass(frozen=True)
class Layout:
    root: Path = DATA_ROOT
    proton: Path | None = None
    workspace_state: Path = WORKSPACE_STATE

    def __post_init__(self):
        if self.proton is None:
            selected = os.environ.get("JUMP_VIEWER_PROTON") or settings_at(self.root).get("proton_path") or PROTON
            object.__setattr__(self, "proton", Path(selected).expanduser().resolve())

    @property
    def app(self):
        configured = settings_at(self.root).get("client_path")
        return Path(configured) if configured else self.root / "windows/app/JumpClient.exe"

    @property
    def steam(self):
        return Path(settings_at(self.root).get("steam_path", STEAM))

    @property
    def prefix(self):
        return self.root / "proton-data/pfx"

    @property
    def client_data(self):
        return self.prefix / "drive_c/users/steamuser/AppData/Local/Jump Desktop/Client"


def run(command, timeout=4):
    try:
        return subprocess.run(command, text=True, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def read_json(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, UnicodeError, ValueError):
        return default


def private_json(path, value):
    """Atomic private writes; never truncate a live or partially written file."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix="." + path.name, dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(value, stream, indent=2)
            stream.write("\n")
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def preferences(layout=Layout()):
    return settings_at(layout.root)


def save_scale(scale, layout=Layout()):
    if scale not in {"1", "1.25", "1.5", "1.75", "2"}:
        raise ValueError("Unsupported interface scale")
    value = preferences(layout)
    value["ui_scale"] = scale
    private_json(layout.root / "viewer-preferences.json", value)


def session_destination(layout=Layout(), display_number=1):
    """Resolve local slot 5 through Omarchy's persistent physical-monitor map.

    Monitor IDs and connector order can change after display power-off. If the
    preferred monitor is absent or asleep, wait rather than route to another.
    """
    settings = preferences(layout)
    if display_number not in (1, 2):
        return None
    preferred = settings.get("session_monitor" if display_number == 1 else "secondary_monitor")
    if display_number == 2 and not preferred:
        return None
    response = run(["hyprctl", "-j", "monitors"])
    if response is None or response.returncode:
        return None
    try:
        monitors = json.loads(response.stdout)
        if not isinstance(monitors, list):
            return None
        rows = layout.workspace_state.read_text().splitlines()
    except (OSError, UnicodeError, ValueError):
        return None
    for line in rows:
        fields = line.split("\t", 2)
        if len(fields) != 3 or not fields[0].isdigit():
            continue
        block, connector, identity = fields
        if int(block) > 9999 or not re.fullmatch(r"[A-Za-z0-9_.:-]+", connector):
            continue
        monitor = next((m for m in monitors if isinstance(m, dict) and m.get("name") == connector), None)
        if monitor is None or monitor.get("disabled") or monitor.get("dpmsStatus") is False:
            continue
        if re.sub(r" #\d+$", "", identity) != (monitor.get("description") or connector):
            continue
        if (preferred and identity == preferred) or (not preferred and monitor.get("focused")):
            return {"monitor": connector, "workspace": str(int(block) * 10 + 5)}
    return None


def prepare_session_workspace(destination):
    """Have Omarchy create/reclaim slot 5 on its owning monitor before moving."""
    monitor = destination.get("monitor", "")
    if not isinstance(monitor, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]+", monitor):
        return False
    response = run(["hyprctl", "dispatch", f'o.workspaces.focus(5, "{monitor}")'])
    return response is not None and response.returncode == 0


def computers(layout=Layout()):
    result = []
    for path in sorted((layout.client_data / "Servers").glob("*.jump")):
        data = read_json(path)
        if not isinstance(data, dict) or data.get("TypeCode") != 1:
            continue
        uid = data.get("UniqueId")
        if not isinstance(uid, str) or not uid or len(uid) > 160:
            continue
        # Only these fields leave this function. Never expose the full profile.
        result.append({
            "id": uid, "path": path,
            "name": str(data.get("DisplayName") or "Saved computer"),
            "fps": data.get("MaxFrameRate"),
            "virtual_displays": data.get("NumberOfVirtualMonitors") if data.get("UseVirtualMonitors") else 0,
            "match_resolution": bool(data.get("MatchScreenResolution")),
            "color": data.get("ColorQuality"),
        })
    return result


def client_pids(layout=Layout(), proc=Path("/proc")):
    expected = str(layout.app).casefold()
    result = []
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            command = (entry / "cmdline").read_bytes().split(b"\0")
            first = command[0].decode(errors="replace").replace("\\", "/").casefold()
            if first.startswith("z:"):
                first = first[2:]
            if first == expected:
                result.append(int(entry.name))
        except (OSError, IndexError):
            continue
    return result


def windows(layout=Layout()):
    pids = set(client_pids(layout))
    response = run(["hyprctl", "-j", "clients"])
    if response is None or response.returncode:
        return []
    try:
        return [c for c in json.loads(response.stdout)
                if c.get("pid") in pids and c.get("mapped") and not c.get("hidden")]
    except (ValueError, TypeError):
        return []


def active_normal_workspace():
    """Use the desktop's actual workspace ID, including Omarchy monitor blocks."""
    for query in ("activeworkspace", "monitors"):
        response = run(["hyprctl", "-j", query])
        if response is None or response.returncode:
            continue
        try:
            data = json.loads(response.stdout)
            if query == "monitors":
                data = next((m.get("activeWorkspace", {}) for m in data if m.get("focused")), {})
            number = data.get("id")
            if type(number) is int and number > 0:
                return str(number)
        except (ValueError, TypeError, AttributeError):
            continue
    return None


def parked_computer_lists(choices):
    return [c for c in choices if c.get("title") == "Jump Desktop"
            and c.get("workspace", {}).get("name") == "special:jump-controls"]


def focus_client(layout=Layout()):
    choices = windows(layout)
    if not choices:
        return False
    # The large Wine "Client" surface is not the remote desktop. Never select it
    # ahead of a named session, even if it most recently held keyboard focus.
    saved = computers(layout)
    sessions = remote_windows(choices, saved)
    candidates = sessions or [c for c in choices if c.get("title") == "Jump Desktop"] or choices
    chosen = min(candidates, key=lambda c: (remote_display_number(c, saved) or 99,
                                          c.get("focusHistoryID", 999)))
    if chosen.get("workspace", {}).get("name") == "special:jump-controls":
        workspace = active_normal_workspace()
        if not workspace or not move_window(chosen["address"], workspace):
            return False
    return window_action("focus", chosen.get("address", ""))


def window_action(action, address):
    if not re.fullmatch(r"0x[0-9a-fA-F]+", address):
        return False
    if action not in {"focus", "close"}:
        return False
    if action == "focus":
        clients = run(["hyprctl", "-j", "clients"])
        if clients is not None and not clients.returncode:
            try:
                target = next((c for c in json.loads(clients.stdout) if c.get("address") == address), {})
                workspace = target.get("workspace", {}).get("name", "")
                if workspace.isdigit():
                    run(["hyprctl", "dispatch", 'hl.dsp.focus({ workspace = "' + workspace + '" })'])
            except (ValueError, TypeError):
                pass
    function = "hl.dsp.focus" if action == "focus" else "hl.dsp.window.close"
    response = run(["hyprctl", "dispatch", function + '({ window = "address:' + address + '" })'])
    if response is not None and response.returncode:
        legacy = "focuswindow" if action == "focus" else "closewindow"
        response = run(["hyprctl", "dispatch", legacy, "address:" + address])
    return response is not None and response.returncode == 0


def move_window(address, workspace):
    if not re.fullmatch(r"0x[0-9a-fA-F]+", address) or not re.fullmatch(r"\d+|special:jump-controls", workspace):
        return False
    expression = 'hl.dsp.window.move({ window = "address:' + address + '", workspace = "' + workspace + '", follow = false })'
    response = run(["hyprctl", "dispatch", expression])
    if response is not None and response.returncode:
        response = run(["hyprctl", "dispatch", "movetoworkspacesilent", workspace + ",address:" + address])
    return response is not None and response.returncode == 0


def tag_remote(address):
    if not re.fullmatch(r"0x[0-9a-fA-F]+", address):
        return False
    result = run(["hyprctl", "dispatch", 'hl.dsp.window.tag({ window = "address:' + address + '", tag = "+jump-remote" })'])
    return result is not None and result.returncode == 0


def fullscreen_window(address):
    if not re.fullmatch(r"0x[0-9a-fA-F]+", address):
        return False
    expression = ('hl.dsp.window.fullscreen({ window = "address:' + address
                  + '", mode = "fullscreen", action = "set" })')
    response = run(["hyprctl", "dispatch", expression])
    return response is not None and response.returncode == 0


def remote_display_number(client, saved):
    """Match only a saved computer name or Jump's numbered display suffix."""
    title = client.get("title", "")
    names = {c["name"] for c in saved}
    if title in names:
        return 1
    match = re.fullmatch(r"(.+) - Display ([1-4])", title)
    if match and match[1] in names:
        return int(match[2])
    return None


def remote_windows(choices, saved):
    return [c for c in choices if remote_display_number(c, saved) is not None]


def is_large_client_surface(client, sessions):
    """Recognize the verified full-size Wine overlay, not small login dialogs."""
    if client.get("title") != "Client" or not client.get("xwayland"):
        return False
    width, height = client.get("size", [0, 0])
    return any(parent.get("pid") == client.get("pid")
               and width >= parent.get("size", [1, 1])[0] * 0.9
               and height >= parent.get("size", [1, 1])[1] * 0.9
               and width > 500 and height > 400 for parent in sessions)


def x11_window_size(xid):
    """Read native X11 dimensions to disambiguate same-named Wine dialogs."""
    import ctypes as c
    import ctypes.util
    try:
        library = ctypes.util.find_library("X11")
        if not library:
            return None
        x11 = c.CDLL(library)
        x11.XOpenDisplay.argtypes = [c.c_char_p]
        x11.XOpenDisplay.restype = c.c_void_p
        x11.XCloseDisplay.argtypes = [c.c_void_p]
        x11.XSetErrorHandler.argtypes = [c.c_void_p]
        x11.XSetErrorHandler.restype = c.c_void_p
        x11.XGetGeometry.argtypes = [c.c_void_p, c.c_ulong, c.POINTER(c.c_ulong),
                                    c.POINTER(c.c_int), c.POINTER(c.c_int),
                                    c.POINTER(c.c_uint), c.POINTER(c.c_uint),
                                    c.POINTER(c.c_uint), c.POINTER(c.c_uint)]
        display = x11.XOpenDisplay(None)
        if not display:
            return None
        # A window may close between xprop and this query. Xlib's default
        # BadWindow handler would otherwise terminate the layout manager.
        on_error = c.CFUNCTYPE(c.c_int, c.c_void_p, c.c_void_p)(lambda *_: 0)
        previous_handler = x11.XSetErrorHandler(c.cast(on_error, c.c_void_p))
        try:
            root, x, y = c.c_ulong(), c.c_int(), c.c_int()
            width, height, border, depth = (c.c_uint() for _ in range(4))
            ok = x11.XGetGeometry(display, int(xid, 16), c.byref(root), c.byref(x),
                                 c.byref(y), c.byref(width), c.byref(height),
                                 c.byref(border), c.byref(depth))
            return (width.value, height.value) if ok else None
        finally:
            x11.XCloseDisplay(display)
            x11.XSetErrorHandler(previous_handler)
    except (OSError, AttributeError, ValueError):
        return None


def detach_client_surface(client, sessions):
    """Detach only the verified full-size X11 helper from its remote parent.

    Otherwise Hyprland brings this transient surface back with its parent after
    a display-scale/layout change. The application's windows remain alive.
    """
    if not is_large_client_surface(client, sessions):
        return False
    listing = run(["xprop", "-root", "_NET_CLIENT_LIST"])
    if listing is None or listing.returncode:
        return False
    names = {c["title"] for c in sessions if c.get("pid") == client.get("pid")}
    for xid in re.findall(r"0x[0-9a-fA-F]+", listing.stdout):
        props = run(["xprop", "-id", xid, "_NET_WM_PID", "WM_NAME", "WM_TRANSIENT_FOR", "_NET_WM_WINDOW_TYPE"])
        if props is None or props.returncode:
            continue
        text = props.stdout
        if not re.search(r"_NET_WM_PID\(CARDINAL\) = " + str(client["pid"]) + r"\b", text):
            continue
        if 'WM_NAME(STRING) = "Client"' not in text or "_NET_WM_WINDOW_TYPE_DIALOG" not in text:
            continue
        parent_match = re.search(r"WM_TRANSIENT_FOR\(WINDOW\): window id # (0x[0-9a-fA-F]+)", text)
        if not parent_match:
            continue
        parent = run(["xprop", "-id", parent_match[1], "WM_NAME", "_NET_WM_PID"])
        if parent is None or parent.returncode:
            continue
        if not re.search(r"_NET_WM_PID\(CARDINAL\) = " + str(client["pid"]) + r"\b", parent.stdout):
            continue
        if not any('WM_NAME(STRING) = "' + name + '"' in parent.stdout for name in names):
            continue
        # Verify the exact X11 candidate too: another small dialog can share
        # the same title, process, type, and parent as the large helper.
        child_size = x11_window_size(xid)
        parent_size = x11_window_size(parent_match[1])
        if (not child_size or not parent_size
                or child_size[0] < parent_size[0] * 0.9
                or child_size[1] < parent_size[1] * 0.9
                or child_size[0] <= 500 or child_size[1] <= 400):
            continue
        removed = run(["xprop", "-id", xid, "-remove", "WM_TRANSIENT_FOR"])
        return removed is not None and removed.returncode == 0
    return False


def arrange_session(seen, layout=Layout(), display_roles=None):
    """Route each display role once; leave later manual window moves alone.

    Jump can map a reconnecting window with the plain computer name and only
    later rename it to Display 2. Track that role change separately from the
    window address, which stays the same during the rename.
    """
    if display_roles is None:
        display_roles = {}
    choices = windows(layout)
    saved = computers(layout)
    sessions = remote_windows(choices, saved)
    if not sessions:
        # The native panel may have been closed while the client stayed alive.
        # Return its computer list to a normal workspace after disconnect,
        # without focusing it or revealing Wine's unrelated helper surfaces.
        parked = parked_computer_lists(choices)
        workspace = active_normal_workspace() if parked else None
        if workspace:
            for client in parked:
                move_window(client["address"], workspace)
        seen.clear()
        display_roles.clear()
        return False
    addresses = {c["address"] for c in choices}
    seen.intersection_update(addresses)
    for address in list(display_roles):
        if address not in addresses:
            del display_roles[address]
    for client in sessions:
        address = client["address"]
        number = remote_display_number(client, saved)
        if address in display_roles and display_roles[address] != number:
            seen.discard(address)
        display_roles[address] = number
    destination = session_destination(layout)
    secondary = session_destination(layout, 2) if any(remote_display_number(c, saved) == 2 for c in sessions) else None
    arranged = False
    for client in choices:
        address = client["address"]
        helper = is_large_client_surface(client, sessions)
        # Keep a known helper hidden if Wine remaps it after a monitor change.
        # This does not pull the user's remote desktop back if they move it.
        if helper:
            if address not in seen or client.get("workspace", {}).get("name") != "special:jump-controls":
                detach_client_surface(client, sessions)
                if move_window(address, "special:jump-controls"):
                    seen.add(address)
            continue
        if client.get("title") == "Jump Desktop" and (destination or secondary):
            if address not in seen or client.get("workspace", {}).get("name") != "special:jump-controls":
                if move_window(address, "special:jump-controls"):
                    seen.add(address)
            continue
        if address in seen:
            continue
        if client in sessions:
            number = remote_display_number(client, saved)
            target = destination if number == 1 else secondary if number == 2 else None
            if not target or not prepare_session_workspace(target):
                continue
            tag_remote(address)
            if move_window(address, target["workspace"]):
                if number == 2 and not fullscreen_window(address):
                    continue
                seen.add(address)
                arranged = True
    if arranged:
        primary = next((c for c in sessions if remote_display_number(c, saved) == 1), None)
        if primary and primary["address"] in seen:
            window_action("focus", primary["address"])
    return True


def ensure_layout_manager(layout=Layout()):
    layout.root.mkdir(mode=0o700, parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment.update(JUMP_VIEWER_HOME=str(layout.root), JUMP_VIEWER_PROTON=str(layout.proton))
    with (layout.root / "window-layout.log").open("ab") as log:
        subprocess.Popen([sys.executable, str(ROOT / "viewer_core.py"), "manage"],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         env=environment, start_new_session=True)


def manage_layout(layout=Layout()):
    os.umask(0o077)
    layout.root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (layout.root / "window-layout.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        deadline = time.monotonic() + 30
        seen = set()
        display_roles = {}
        while time.monotonic() < deadline:
            if client_pids(layout):
                deadline = time.monotonic() + 3
                arrange_session(seen, layout, display_roles)
            time.sleep(0.7)
    return 0


def service_state(name, user=False):
    command = ["systemctl"] + (["--user"] if user else [])
    command += ["show", name, "-p", "LoadState", "-p", "ActiveState"]
    result = run(command)
    if result is None or result.returncode:
        return {"load": "unknown", "active": "unknown"}
    data = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    return {"load": data.get("LoadState", "unknown"), "active": data.get("ActiveState", "unknown")}


def tail(path, limit=2_000_000):
    try:
        with path.open("rb") as stream:
            stream.seek(0, 2)
            stream.seek(max(0, stream.tell() - limit))
            return stream.read().decode(errors="replace")
    except OSError:
        return ""


def log_evidence(layout=Layout()):
    """Structured facts only, with dates. Never return raw log lines."""
    result = {"latest_log_date": None, "software_decode_date": None,
              "last_disconnect": None, "updater_exception_count": 0}
    files = sorted((layout.client_data / "Logs").glob("Viewer_*.log"))
    for path in files[-7:]:
        text = tail(path)
        date_match = re.fullmatch(r"Viewer_(\d{4})_(\d{2})_(\d{2})\.log", path.name)
        date = "-".join(date_match.groups()) if date_match else None
        if date:
            result["latest_log_date"] = date
        for line in text.splitlines():
            if "nvdec not available" in line or "rtc.vdec_dav1d" in line:
                result["software_decode_date"] = date
            if "Disconnected: user initiated:true" in line:
                result["last_disconnect"] = {"date": date, "kind": "user initiated"}
    # This is an exception signature, not proof that the main viewer crashed.
    launch_log = tail(layout.root / "proton-viewer.log")
    result["updater_exception_count"] = launch_log.count("Unhandled exception code c0000409")
    return result


def expected_viewer_hash(layout):
    # Optional user-supplied baseline; this is not vendor signature verification.
    return preferences(layout).get("viewer_sha256")


def health(layout=Layout()):
    expected = expected_viewer_hash(layout)
    actual = hashlib.sha256(layout.app.read_bytes()).hexdigest() if layout.app.is_file() else None
    services = {
        "connect": service_state("jump-connect.service"),
        "agent": service_state("jump-agent.service", user=True),
    }
    # Unknown bus access stays unknown. Missing packages alone do not prove inactivity.
    states = [v["active"] for v in services.values()]
    incoming = "disabled" if all(s == "inactive" for s in states) else (
        "unknown" if "unknown" in states else "check required")
    desktop = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "applications/io.github.BrokenPax.JumpViewer.desktop"
    desktop_result = run(["desktop-file-validate", str(desktop)]) if desktop.exists() else None
    found = computers(layout)
    client_windows = windows(layout)
    sessions = remote_windows(client_windows, found)
    runtime_version = tail(layout.proton.parent / "version", 500).strip()
    return {
        "checked_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "viewer_present": layout.app.is_file(), "runtime_present": layout.proton.is_file(),
        "prefix_present": layout.prefix.is_dir(),
        "viewer_integrity": "matches configured checksum" if actual and expected and actual == expected else (
            "changed" if actual and expected else "not verified"),
        "runtime_version": runtime_version,
        "desktop_entry_valid": desktop_result is not None and desktop_result.returncode == 0,
        "viewer_process_count": len(client_pids(layout)),
        "window_layout": {
            "remote_session_windows": len(sessions),
            "remote_session_workspaces": sorted({c.get("workspace", {}).get("id") for c in sessions
                                                  if type(c.get("workspace", {}).get("id")) is int}),
            "auxiliary_windows_with_remote_session": sum(
                any(c.get("workspace") == s.get("workspace") for s in sessions) and
                (c.get("title") == "Jump Desktop" or is_large_client_surface(c, sessions))
                for c in client_windows),
            "parked_computer_lists": len(parked_computer_lists(client_windows)),
            "stranded_computer_lists": len(parked_computer_lists(client_windows)) if not sessions else 0,
        },
        "incoming_jump_access": incoming, "services": services,
        "saved_computers": [{k: c[k] for k in ("fps", "virtual_displays", "match_resolution", "color")} for c in found],
        "evidence": log_evidence(layout),
        "live_remote_playback_tested": False,
    }


def health_rows(report):
    ready = all(report[k] for k in ("viewer_present", "runtime_present", "prefix_present"))
    evidence = report["evidence"]
    return [
        ("Viewer and runtime", "Available" if ready else "Missing files", "ok" if ready else "error"),
        ("Viewer integrity", report["viewer_integrity"].capitalize(),
         "ok" if report["viewer_integrity"] == "matches configured checksum" else "note"),
        ("Desktop shortcut", "Valid" if report["desktop_entry_valid"] else "Needs attention",
         "ok" if report["desktop_entry_valid"] else "note"),
        ("Viewer process", "Open" if report["viewer_process_count"] else "Closed", "neutral"),
        ("Window access", "Computer list stranded after disconnect"
         if report["window_layout"]["stranded_computer_lists"] else "No stranded computer-list windows",
         "note" if report["window_layout"]["stranded_computer_lists"] else "ok"),
        ("Incoming Jump access", report["incoming_jump_access"].capitalize(),
         "ok" if report["incoming_jump_access"] == "disabled" else "note"),
        ("Video decoding", "CPU decoding recorded on " + evidence["software_decode_date"]
         if evidence["software_decode_date"] else "No recent decoding evidence", "note"),
        ("Past compatibility errors", str(evidence["updater_exception_count"]) + " exception entries in launcher log",
         "note" if evidence["updater_exception_count"] else "neutral"),
    ]


def make_environment(layout=Layout()):
    env = os.environ.copy()
    env.update({
        "STEAM_COMPAT_DATA_PATH": str(layout.root / "proton-data"),
        "STEAM_COMPAT_CLIENT_INSTALL_PATH": str(layout.steam),
        "STEAM_COMPAT_APP_ID": "0", "SteamAppId": "0", "SteamGameId": "0",
        "PROTON_LOG": "1" if env.get("JUMP_VIEWER_DEBUG") == "1" else "0",
        "PROTON_LOG_DIR": str(layout.root),
        "WINEDLLOVERRIDES": "winemenubuilder.exe=d",
        "QT_SCALE_FACTOR": preferences(layout)["ui_scale"],
    })
    if env["PROTON_LOG"] == "0":
        env["WINEDEBUG"] = "-all,err+all"
    return env


def profile_argument(uid, layout=Layout()):
    target = next((c for c in computers(layout) if c["id"] == uid), None)
    if target is None:
        raise ValueError("That saved computer is no longer available. Refresh the list.")
    # Use the existing file and its identity; never make duplicate computer records.
    if (layout.prefix / "dosdevices/z:").resolve() != Path("/"):
        raise ValueError("The viewer's Windows path mapping is unavailable.")
    return "Z:" + str(target["path"]).replace("/", "\\")


def run_client(uid=None, extra=(), layout=Layout()):
    """Single runtime owner; subsequent requests focus or hand off a saved file."""
    if not layout.app.is_file() or not layout.proton.is_file():
        raise ValueError("The viewer or Proton runtime is missing. Open Health check for details.")
    os.umask(0o077)
    layout.root.mkdir(mode=0o700, parents=True, exist_ok=True)
    args = [profile_argument(uid, layout)] if uid else list(extra)
    lock = (layout.root / "viewer.lock").open("a")
    owner = False
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            owner = True
        except BlockingIOError:
            pass
        running = client_pids(layout)
        if running and not args:
            if focus_client(layout):
                return 0
            raise ValueError("The viewer is running, but its window is not available yet. Try again shortly.")
        if not owner and not running:
            raise ValueError("The viewer is still starting or closing. Try again in a few seconds.")
        if not running and not os.environ.get("DISPLAY"):
            raise ValueError("No desktop display is available. Launch Jump Viewer from your desktop.")
        # Proton takes pfx.lock inside this directory before creating the prefix.
        (layout.root / "proton-data").mkdir(mode=0o700, parents=True, exist_ok=True)
        log_path = layout.root / "proton-viewer.log"
        if owner and not running and log_path.exists() and log_path.stat().st_size > 5_000_000:
            os.replace(log_path, layout.root / "proton-viewer.previous.log")
        command = [sys.executable, str(layout.proton), "run", str(layout.app), *args]
        with log_path.open("ab") as stream:
            # A running client accepts the .jump file through its own single-instance IPC.
            process = subprocess.Popen(command, cwd=layout.app.parent, env=make_environment(layout),
                                       stdout=stream, stderr=subprocess.STDOUT)
            if not running:
                ensure_layout_manager(layout)
            code = process.wait()
        if code:
            raise ValueError(f"The viewer exited with code {code}. Open Health check for the latest details.")
        return code
    finally:
        lock.close()


def cli():
    import argparse
    parser = argparse.ArgumentParser(description="Jump Viewer local launcher and diagnostics")
    parser.add_argument("action", choices=["health", "client", "focus", "manage"])
    parser.add_argument("--connect", metavar="SAVED_ID")
    parser.add_argument("--save", action="store_true")
    args, extra = parser.parse_known_args()
    try:
        if args.action == "health":
            report = health()
            if args.save:
                private_json(DATA_ROOT / "reports/latest-health.json", report)
            print(json.dumps(report, indent=2))
        elif args.action == "focus":
            return 0 if focus_client() else 1
        elif args.action == "manage":
            return manage_layout()
        else:
            return run_client(args.connect, extra)
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
