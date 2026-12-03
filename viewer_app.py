#!/usr/bin/env python3
"""Native start panel. The existing Windows client owns remote sessions."""
import json
import subprocess
import sys
import threading

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

import viewer_core as core


CSS = """
.workspace { background: #141a20; color: #edf2f5; }
.workspace headerbar { background: #141a20; box-shadow: none; }
.eyebrow { color: #86cdbb; font-size: 11px; font-weight: 700; letter-spacing: 2px; }
.hero-title { font-size: 30px; font-weight: 700; letter-spacing: -1px; }
.muted { color: #a7b4bf; }
.computer { background: #202932; border: 1px solid #35424d; border-radius: 18px; padding: 24px; }
.computer-title { font-size: 21px; font-weight: 650; }
.computer-icon { color: #8de0c8; background: #2b3e42; padding: 18px; border-radius: 14px; }
.tag { color: #bdcbd4; background: #2c3842; padding: 5px 10px; border-radius: 6px; font-size: 12px; }
.connect-button { background: #91ddc5; color: #112820; font-weight: 700; padding: 12px 25px; border-radius: 10px; }
.connect-button:hover { background: #abead6; }
.connect-button:disabled { background: #3a514a; color: #a8bdb7; }
.secondary { background: #26313a; border: 1px solid #3a4853; padding: 10px 16px; border-radius: 10px; }
.section-title { font-size: 15px; font-weight: 650; }
.notice { background: #202932; border-radius: 12px; padding: 18px; }
.error-note { color: #ffb4a9; }
.success-note { color: #91ddc5; }
.fine-print { color: #8e9da9; font-size: 12px; }
.health-row { padding: 14px 0; border-bottom: 1px solid #303d47; }
"""


def label(text, css=None, wrap=False):
    widget = Gtk.Label(label=text, xalign=0)
    widget.set_wrap(wrap)
    widget.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    if css:
        widget.add_css_class(css)
    return widget


def button(text, callback, css="secondary"):
    widget = Gtk.Button(label=text)
    widget.add_css_class(css)
    widget.connect("clicked", callback)
    return widget


def clear(box):
    while box.get_first_child():
        box.remove(box.get_first_child())


class Viewer(Adw.Application):
    def __init__(self):
        super().__init__(application_id="io.github.BrokenPax.JumpViewer", flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.window = None
        self.pending = []
        self.report = None
        self.checking = False
        self.session_active = False
        action = Gio.SimpleAction.new("quit", None)
        action.connect("activate", lambda *_: self.quit())
        self.add_action(action)
        self.set_accels_for_action("app.quit", ["<Primary>q"])
        connect = Gio.SimpleAction.new("connect-saved", GLib.VariantType.new("s"))
        connect.connect("activate", lambda _, parameter: self.launch(parameter.get_string()))
        self.add_action(connect)
        for name, callback, keys in [
            ("health", lambda *_: self.show_health(), ["<Primary>h"]),
            ("home", lambda *_: self.stack.set_visible_child_name("home"), ["Escape"]),
            ("refresh", lambda *_: self.build_home(), ["F5"]),
            ("open-viewer", lambda *_: self.launch(), ["<Primary>Return"]),
            ("save-report", lambda *_: self.save_report(), []),
        ]:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
            self.set_accels_for_action("app." + name, keys)

    def do_activate(self):
        if core.remote_windows(core.windows(), core.computers()):
            core.ensure_layout_manager()
            core.focus_client()
            if not self.window:
                self.quit()
            return
        if self.window:
            self.window.present()
            return
        self.get_style_manager().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        provider = Gtk.CssProvider()
        provider.load_from_string(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.window = Adw.ApplicationWindow(application=self, title="Jump Viewer")
        self.window.set_default_size(760, 800)
        self.window.add_css_class("workspace")
        layout = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        header = Adw.HeaderBar()
        header.set_title_widget(label("Jump Viewer", "section-title"))
        self.status = label("Ready to launch", "fine-print")
        header.pack_start(self.status)
        layout.append(header)
        self.toast = Adw.ToastOverlay()
        layout.append(self.toast)
        self.toast.set_vexpand(True)
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.toast.set_child(scroller)
        clamp = Adw.Clamp(maximum_size=760, tightening_threshold=600)
        scroller.set_child(clamp)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        for side in ("top", "bottom", "start", "end"):
            getattr(self.body, "set_margin_" + side)(28)
        clamp.set_child(self.body)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.body.append(self.stack)
        self.home = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        self.health_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.stack.add_named(self.home, "home")
        self.stack.add_named(self.health_page, "health")
        self.build_home()
        self.build_health()
        self.window.set_content(layout)
        self.window.present()
        self.refresh_process()
        GLib.timeout_add_seconds(2, self.refresh_process)

    def build_home(self):
        clear(self.home)
        intro = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        intro.append(label("REMOTE WORKSPACE", "eyebrow"))
        intro.append(label("Pick up where you left off.", "hero-title", True))
        intro.append(label("Connect on workspace 5. Just your remote desktop.", "muted", True))
        self.home.append(intro)
        self.connect_buttons = []
        saved = core.computers()
        for computer in saved:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
            card.add_css_class("computer")
            top = Gtk.Box(spacing=18)
            icon = Gtk.Image.new_from_icon_name("computer-symbolic")
            icon.set_pixel_size(32)
            icon.add_css_class("computer-icon")
            icon.set_valign(Gtk.Align.START)
            top.append(icon)
            names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
            names.set_hexpand(True)
            name = computer["name"]
            parts = name.split(" - ", 1)
            names.append(label(parts[0], "computer-title", True))
            if len(parts) == 2:
                names.append(label(parts[1], "muted", True))
            names.append(label("Saved computer · availability checked when you connect", "fine-print", True))
            top.append(names)
            card.append(top)
            tags = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=7, row_spacing=7)
            tags.set_max_children_per_line(3)
            tags.set_min_children_per_line(1)
            tags.set_focusable(False)
            fps = computer["fps"]
            if isinstance(fps, (float, int)) and fps > 0:
                tags.insert(label(f"{fps:g} FPS limit", "tag"), -1)
            displays = computer["virtual_displays"]
            tags.insert(label(f"{displays} virtual display" if displays == 1 else "Saved display layout", "tag"), -1)
            tags.insert(label("Matches window" if computer["match_resolution"] else "Saved resolution", "tag"), -1)
            child = tags.get_first_child()
            while child:
                child.set_focusable(False)
                child = child.get_next_sibling()
            card.append(tags)
            connect = button("Connect", lambda _, uid=computer["id"]: self.launch(uid), "connect-button")
            connect.set_halign(Gtk.Align.END)
            card.append(connect)
            self.connect_buttons.append(connect)
            self.home.append(card)
        if not saved:
            empty = label("No saved computers yet. Open the computer list to sign in to Jump.", "notice", True)
            self.home.append(empty)
        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, homogeneous=True)
        self.open_button = button("Open computer list", lambda _: self.launch())
        controls.append(self.open_button)
        controls.append(button("Health check", lambda _: self.show_health()))
        self.home.append(controls)
        self.error = label("", "error-note", True)
        self.error.set_visible(False)
        self.home.append(self.error)
        settings = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        settings.append(label("Make yourself comfortable", "section-title"))
        row = Gtk.Box(spacing=18)
        description = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        description.set_hexpand(True)
        description.append(label("Viewer interface size"))
        description.append(label("Menu and control sizing. Applies next time the viewer starts.", "fine-print", True))
        row.append(description)
        self.scales = ["1", "1.25", "1.5", "1.75", "2"]
        dropdown = Gtk.DropDown.new_from_strings(["100%", "125%", "150%", "175%", "200%"])
        dropdown.set_selected(self.scales.index(core.preferences()["ui_scale"]))
        dropdown.set_valign(Gtk.Align.CENTER)
        dropdown.connect("notify::selected", self.change_scale)
        row.append(dropdown)
        settings.append(row)
        self.home.append(settings)
        note = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        note.add_css_class("notice")
        note.append(label("For a smoother edit", "section-title"))
        note.append(label("A smaller remote display can reduce the work needed to stream each frame. Keep the 60 FPS limit while comparing playback.", "muted", True))
        link = Gtk.LinkButton.new_with_label("https://docs.jumpdesktop.com/viewer/performance/high-performance/", "Display and performance guide ↗")
        link.set_halign(Gtk.Align.START)
        note.append(link)
        self.home.append(note)
        footer = Gtk.Box(spacing=12)
        browser = Gtk.LinkButton.new_with_label("https://app.jumpdesktop.com", "Open browser viewer ↗")
        browser.set_halign(Gtk.Align.START)
        browser.set_hexpand(True)
        footer.append(browser)
        footer.append(button("Refresh", lambda _: self.build_home(), "flat"))
        self.home.append(footer)

    def change_scale(self, dropdown, _):
        try:
            core.save_scale(self.scales[dropdown.get_selected()])
            self.message("Interface size saved for the next viewer launch.")
        except OSError:
            self.message("Could not save the interface size.")

    def build_health(self):
        back = button("← Your workspace", lambda _: self.stack.set_visible_child_name("home"), "flat")
        back.set_halign(Gtk.Align.START)
        self.health_page.append(back)
        self.health_page.append(label("HEALTH CHECK", "eyebrow"))
        self.health_page.append(label("Know what’s working.", "hero-title", True))
        self.checked = label("Local checks only. Remote playback is measured during a session.", "muted", True)
        self.health_page.append(self.checked)
        self.health_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.health_page.append(self.health_list)
        explanation = label("Decoding observations and compatibility errors come from saved logs. They describe past sessions, not a live performance measurement.", "fine-print", True)
        self.health_page.append(explanation)
        actions = Gtk.Box(spacing=10)
        self.check_button = button("Run again", lambda _: self.run_health())
        self.copy_button = button("Copy report", lambda _: self.copy_report())
        self.save_button = button("Save report", lambda _: self.save_report())
        for widget in (self.check_button, self.copy_button, self.save_button):
            actions.append(widget)
        self.health_page.append(actions)

    def message(self, text):
        self.toast.add_toast(Adw.Toast.new(text))

    def show_health(self):
        self.stack.set_visible_child_name("health")
        self.run_health()

    def run_health(self):
        if self.checking:
            return
        self.checking = True
        self.check_button.set_sensitive(False)
        self.checked.set_text("Checking local files, services, and recent logs…")
        def task():
            try:
                report = core.health()
                GLib.idle_add(self.health_done, report, None)
            except Exception as error:
                GLib.idle_add(self.health_done, None, str(error))
        threading.Thread(target=task, daemon=True).start()

    def health_done(self, report, error):
        self.checking = False
        self.check_button.set_sensitive(True)
        if error:
            self.checked.set_text("Could not finish the health check: " + error)
            return False
        self.report = report
        self.checked.set_text("Checked " + report["checked_at"].replace("T", " · "))
        clear(self.health_list)
        for title, detail, kind in core.health_rows(report):
            row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            row.add_css_class("health-row")
            row.append(label(title, "section-title"))
            row.append(label(detail, "success-note" if kind == "ok" else "muted", True))
            self.health_list.append(row)
        return False

    def copy_report(self):
        if self.report is not None:
            Gdk.Display.get_default().get_clipboard().set(json.dumps(self.report, indent=2))
            self.message("Report copied. Account credentials and computer identities are excluded.")

    def save_report(self):
        if self.report is None:
            return
        try:
            core.private_json(core.DATA_ROOT / "reports/latest-health.json", self.report)
            self.message("Saved to reports/latest-health.json in your Jump Viewer data folder.")
        except OSError:
            self.message("Could not save the health report.")

    def launch(self, uid=None):
        if self.pending:
            return
        self.error.set_visible(False)
        command = [sys.executable, str(core.ROOT / "viewer_core.py"), "client"]
        if uid:
            command += ["--connect", uid]
        try:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, start_new_session=True)
            self.pending.append(process)
            for widget in self.connect_buttons + [self.open_button]:
                widget.set_sensitive(False)
            self.message("Opening your saved computer…" if uid else "Opening the viewer…")
            GLib.timeout_add(300, self.check_launch, process, 0)
        except OSError:
            self.error.set_text("Could not start the viewer. Open Health check for details.")
            self.error.set_visible(True)

    def check_launch(self, process, ticks):
        code = process.poll()
        if code is not None:
            text = process.communicate()[0].strip()
            if code:
                self.error.set_text(text or "The viewer could not start. Open Health check for details.")
                self.error.set_visible(True)
        elif ticks < 15:
            GLib.timeout_add(300, self.check_launch, process, ticks + 1)
            return False
        if process in self.pending:
            self.pending.remove(process)
        for widget in self.connect_buttons + [self.open_button]:
            widget.set_sensitive(True)
        # The runtime can outlive the start panel. Watch later failures while it is open.
        if code is None:
            GLib.timeout_add_seconds(2, self.watch_process, process)
        return False

    def watch_process(self, process):
        code = process.poll()
        if code is None:
            return True
        output = process.communicate()[0].strip()
        if code:
            self.error.set_text(output or "The viewer stopped unexpectedly. Open Health check for details.")
            self.error.set_visible(True)
        return False

    def refresh_process(self):
        running = bool(core.client_pids())
        active = bool(core.remote_windows(core.windows(), core.computers())) if running else False
        if active and not self.session_active:
            self.hold()
            self.window.set_visible(False)
        elif self.session_active and not active:
            self.window.present()
            self.release()
        self.session_active = active
        self.status.set_text("Viewer open" if running else "Ready to launch")
        self.open_button.set_label("Return to viewer" if running else "Open computer list")
        return True


if __name__ == "__main__":
    raise SystemExit(Viewer().run(sys.argv))
