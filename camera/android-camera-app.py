#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Unprivileged touch UI. The launcher supplies this script on stdin."""
from datetime import datetime
import json
import os
from pathlib import Path
import secrets
import socket
import stat
import subprocess
import sys

CAMERAS = {"Posteriore": "rear", "Frontale": "front", "Frontale ampia": "front:2"}
ANGLES = {"Automatico": "auto", "Destro": "270", "Superiore": "0", "Sinistro": "90", "Inferiore": "180"}
OUTPUT = {"Sinopia · automatica": "auto", "Sinopia · senza filtro": "plain", "JPEG Samsung": "jpeg"}
EV = {"Automatica": None, "0 EV": 0, "−0,5 EV": -5, "−1 EV": -10, "−1,5 EV": -15, "−2 EV": -20, "+0,5 EV": 5, "+1 EV": 10}


if "SINOPIA_CAMERA_EV" in os.environ:
    forced = int(os.environ["SINOPIA_CAMERA_EV"])
    EV = {f"{forced/10:+.1f} EV · da terminale": forced}


def save(photo):
    extension, data = photo
    if extension not in ("jpg", "png") or not data:
        raise ValueError("Foto non disponibile")
    raw = subprocess.check_output(["xdg-user-dir", "PICTURES"], text=True, timeout=3).rstrip("\n")
    pictures = Path(raw)
    if not pictures.is_absolute() or pictures.resolve() == Path.home().resolve():
        raise ValueError("Cartella Immagini disabilitata")
    pictures.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = pictures / "Sinopia"
    folder.mkdir(mode=0o700, exist_ok=True)
    directory = os.open(folder, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("La cartella Sinopia deve essere privata")
        name = datetime.now().strftime("Sinopia-%Y%m%d-%H%M%S-") + secrets.token_hex(4) + "." + extension
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        return folder / name
    finally:
        os.close(directory)


CSS = b"""
window {background: #10191c; color: #f3f6f7;}
.title {font-size: 24px; font-weight: 750;}
.subtle {color: #b7c8ce;}
.status {padding: 10px 18px; border-radius: 24px; color: #cef2e9; background: #25423e;}
.status.live {color: #ffe1c1; background: #783414;}
.review {background: #070d10; border-radius: 20px; padding: 14px;}
.settings {background: #1c292f; border-radius: 20px; padding: 18px;}
button {border-radius: 14px; padding: 10px 15px; font-weight: bold; min-height: 28px;}
button.stop {background: #a23535; color: white; border: 0;}
button.shoot {background: #94f0d7; color: #102a24; min-height: 62px; font-size: 21px;}
button:disabled {opacity: 0.52;}
button:active {opacity: 0.75;}
switch {min-width: 62px; min-height: 34px;}
"""


def run(channel, video=False, calls=False):
    video = video or calls
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Gdk", "4.0")
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk

    def button(text, cb, style=None):
        b = Gtk.Button(label=text)
        if style:
            b.add_css_class(style)
        b.connect("clicked", lambda *_: cb())
        return b

    def label(text, style=None):
        item = Gtk.Label(label=text, wrap=True, xalign=0, max_width_chars=42)
        if style:
            item.add_css_class(style)
        return item

    class Window(Gtk.ApplicationWindow):
        def __init__(self, app):
            super().__init__(application=app, title="Sinopia · Fotocamera", default_width=980, default_height=690)
            css = Gtk.CssProvider()
            css.load_from_data(CSS)
            Gtk.StyleContext.add_provider_for_display(self.get_display(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self.state = "mapping"
            self.photo = self.config = self.challenge = None
            self.painted = False
            self.remaining = 0
            self.saved = False
            self.failed = False
            self.modes = None
            self.controls = []
            outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
            for edge in ("top", "bottom", "start", "end"):
                getattr(outer, "set_margin_" + edge)(20)
            self.set_child(outer)
            top = Gtk.Box(spacing=16)
            outer.append(top)
            title = label("Sinopia", "title")
            title.set_hexpand(True)
            top.append(title)
            self.status = label("Connessione", "status")
            top.append(self.status)
            self.stop = button("Arresta", lambda: self.command("close"), "stop")
            top.append(self.stop)

            body = Gtk.Box(spacing=16, vexpand=True)
            outer.append(body)
            left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, hexpand=True)
            body.append(left)
            self.stack = Gtk.Stack(vexpand=True)
            self.stack.add_css_class("review")
            placeholder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                                  valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER)
            placeholder.append(Gtk.Image(icon_name="camera-photo-symbolic", pixel_size=68))
            placeholder.append(label("Chiamate" if calls else "Prova video" if video else "Qui vedrai la foto", "title"))
            self.stack.add_named(placeholder, "empty")
            self.picture = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN)
            self.stack.add_named(self.picture, "photo")
            left.append(self.stack)
            left.append(label("Nessuna anteprima sullo schermo" if video else
                              "Ultima foto  ·  Nessuna anteprima dal vivo", "subtle"))
            self.keep = button("Salva in Immagini / Sinopia", self.store)
            left.append(self.keep)
            self.keep.set_visible(not video)
            self.note = label("Le foto restano in memoria finché non scegli Salva.", "subtle")
            left.append(self.note)
            if calls:
                self.note.set_text("Video condiviso con i client PipeWire locali. Nessun salvataggio.")
            elif video:
                self.note.set_text("Tre fotogrammi privati in memoria temporanea.")

            panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, width_request=320)
            body.append(panel)
            panel.add_css_class("settings")
            scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
            panel.append(scroll)
            options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            scroll.set_child(options)

            def menu(caption, values, show=True):
                title = label(caption, "subtle")
                title.set_visible(show)
                options.append(title)
                item = Gtk.DropDown.new_from_strings(list(values))
                item.set_visible(show)
                item.connect("notify::selected", lambda *_: self.refresh())
                options.append(item)
                self.controls.append(item)
                return item

            self.side = menu("Fotocamera", CAMERAS)
            self.ev = menu("Esposizione", EV, not video)
            self.angle = menu("Bordo in alto alla preparazione", ANGLES)
            self.output = menu("Foto singola", OUTPUT, not video)
            row = Gtk.Box(spacing=10)
            row.set_visible(not video)
            options.append(row)
            text = label("Raffica · scena ferma")
            text.set_hexpand(True)
            row.append(text)
            self.dark = Gtk.Switch()
            row.append(self.dark)
            self.controls.append(self.dark)
            self.dark.connect("notify::active", lambda *_: self.refresh())
            self.hint = label("", "subtle")
            options.append(self.hint)
            self.info = label("")
            panel.append(self.info)
            self.action = button("Prepara", self.action_clicked, "shoot")
            panel.append(self.action)
            self.connect("map", self.on_map)
            self.connect("unmap", lambda *_: channel.close())
            self.connect("close-request", lambda *_: channel.close())
            if calls:
                self.side.set_selected(list(CAMERAS.values()).index("front"))
            self.refresh()
            GLib.io_add_watch(channel.fileno(), GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, self.message)
            GLib.timeout_add(100, self.confirm_map)
            bus = Gio.bus_get_sync(Gio.BusType.SESSION)
            bus.signal_subscribe("org.gnome.ScreenSaver", "org.gnome.ScreenSaver", "ActiveChanged",
                                 "/org/gnome/ScreenSaver", None, Gio.DBusSignalFlags.NONE,
                                 lambda *args: self.close() if args[5].unpack()[0] else None)

        def on_map(self, *_):
            def painted(clock):
                self.painted = True
                clock.disconnect(handler)
            handler = self.get_frame_clock().connect("after-paint", painted)
            self.queue_draw()

        def confirm_map(self):
            if self.painted and self.get_mapped() and self.is_active():
                self.command("mapped")
                return False
            return True

        def command(self, *packet):
            try:
                channel.sendall(json.dumps(packet).encode())
                self.action.set_sensitive(False)
            except OSError:
                self.close()

        def options(self):
            def selected(menu, values):
                return list(values.values())[menu.get_selected()]
            if video:
                return [selected(self.side, CAMERAS), None, "FAST", "FAST", "video", selected(self.angle, ANGLES)]
            return [selected(self.side, CAMERAS), selected(self.ev, EV), self.modes[-1], self.modes[-1],
                    "yuv" if self.dark.get_active() else selected(self.output, OUTPUT), selected(self.angle, ANGLES)]

        def action_clicked(self):
            if not self.get_mapped() or not self.is_active():
                return
            if self.state == "ready":
                self.command("approve", self.challenge)
            elif self.state == "active" and self.options() == self.config:
                if video:
                    self.command("record")
                elif self.dark.get_active():
                    self.command("burst", 4)
                else:
                    self.command("shoot")
            elif self.state in ("idle", "active"):
                self.config = self.options()
                self.failed = False
                self.command("switch" if self.state == "active" else "open", *self.config)

        def refresh(self):
            dark = self.dark.get_active()
            self.hint.set_text("4 foto fuse in PNG. Tieni fermo il tablet." if dark else "Una foto JPEG a piena risoluzione.")
            if calls:
                self.hint.set_text("Orientamento fisso per la chiamata. Video frontale a specchio.")
            elif video:
                self.hint.set_text("Misura del flusso per le chiamate. Tre campioni per consenso.")
            state = self.state
            busy = state in ("opening", "active", "capturing", "closing")
            if busy:
                self.status.add_css_class("live")
            else:
                self.status.remove_css_class("live")
            caption = dict(mapping="Connessione", idle="Fotocamera spenta", preparing="Preparazione",
                           ready="In attesa di consenso", opening="● Attivazione", active="● Fotocamera attiva",
                           capturing="● Scatto in corso", closing="Arresto in corso")
            if calls:
                caption.update(listening="In attesa di un client · sensore spento",
                               capturing="● Video in condivisione", closing="● Spegnimento fotocamera")
            current = caption[state]
            if busy and self.config:
                side = next(k for k, v in CAMERAS.items() if v == self.config[0])
                current += "  ·  " + side
            self.status.set_text(current)
            self.stop.set_sensitive(state not in ("mapping", "idle"))
            for item in self.controls:
                item.set_sensitive(state in ("idle", "active"))
            self.ev.set_sensitive(len(EV) > 1 and state in ("idle", "active"))
            self.output.set_sensitive(not dark and state in ("idle", "active"))
            self.keep.set_sensitive(bool(self.photo and not self.saved and state != "capturing"))
            action = "Attendi…"
            info = ""
            if state == "idle":
                action = "Prepara"
                info = "Prova non riuscita. Controlla il terminale." if self.failed else "Scegli le impostazioni e prepara la fotocamera."
            elif state == "preparing":
                info = "Avvio in corso. Ci vorrà circa un minuto."
            elif state == "ready":
                action = "Consenti e attiva"
                info = (f"Attivare il sensore? Fino a {self.limit} foto in {self.window_seconds} s. "
                        f"Arresto dopo {self.idle} s di inattività.")
            elif state == "active":
                action = "Scatta" if self.config == self.options() else "Cambia e prepara"
                info = f"Scatti disponibili  {self.remaining}"
                if action == "Scatta" and dark and self.remaining < 4:
                    action = "Nuova sessione"
                    info = "Servono altri 4 scatti. Arresta e riapri."
            if video and state == "ready":
                info = f"Misurare il flusso per massimo {self.video_seconds} secondi?"
            if video and state == "active":
                action = "Misura" if self.config == self.options() else "Cambia e prepara"
                info = "Inizio, metà e fine. Nessun audio."
            if calls and state == "ready":
                action = "Consenti condivisione"
                info = (f"Ogni client locale autorizzato può ricevere il video. "
                        f"Attivazione al collegamento, massimo {self.video_seconds} s.")
            self.action.set_label(action)
            self.action.set_sensitive(action not in ("Attendi…", "Nuova sessione"))

        def review(self, extension, data):
            loader = GdkPixbuf.PixbufLoader.new_with_type("jpeg" if extension == "jpg" else "png")
            def resize(loader, w, h):
                factor = max(1, max(w, h) / 1600)
                loader.set_size(round(w / factor), round(h / factor))
            loader.connect("size-prepared", resize)
            loader.write(data)
            loader.close()
            # Apply EXIF only to the displayed copy. PNG pixels are already upright.
            frame = loader.get_pixbuf()
            if extension == "jpg":
                frame = frame.apply_embedded_orientation()
            self.picture.set_paintable(Gdk.Texture.new_for_pixbuf(frame))
            self.stack.set_visible_child_name("photo")
            self.photo = (extension, data)
            self.saved = False
            self.note.set_text("Foto in memoria. Il prossimo scatto sostituirà questa revisione.")

        def message(self, fd, condition):
            try:
                data, rights, flags, _ = socket.recv_fds(channel, 1024, 1)
                if not data:
                    self.close()
                    return False
                state, *args = json.loads(data)
                if state == "photo":
                    with os.fdopen(rights[0], "rb") as file:
                        self.review(args[0], file.read())
                elif state == "recorded":
                    self.note.set_text("Tre campioni in RAM. Percorso e misure nel terminale.")
                elif state == "failed":
                    self.failed = True
                else:
                    self.state = state
                    if state == "idle":
                        limits, self.modes = args
                        self.video_seconds = limits["session_call_seconds" if calls else "session_video_seconds"]
                        self.limit, self.idle, self.window_seconds = (limits[k] for k in (
                            "session_max_shots", "session_idle_seconds", "session_max_seconds"))
                    elif state == "ready":
                        self.challenge = args[0]
                    elif state == "active":
                        self.remaining = args[0]
                self.refresh()
                return True
            except Exception:
                print("Sinopia: impossibile ricevere o visualizzare la foto", file=sys.stderr)
                self.close()
                return False

        def store(self):
            try:
                path = save(self.photo)
                self.note.set_text("Salvata in Immagini / Sinopia / " + path.name)
                self.saved = True
                self.refresh()
            except (OSError, ValueError, subprocess.SubprocessError):
                self.note.set_text("Salvataggio non riuscito. Controlla la cartella Immagini.")

    app = Gtk.Application(application_id="org.sinopia.Camera", flags=Gio.ApplicationFlags.NON_UNIQUE)
    def activate(application):
        window = Window(application)
        window.maximize()
        window.present()
    app.connect("activate", activate)
    return app.run([])


if __name__ == "__main__":
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as channel:
        channel.connect(sys.argv[1])
        sys.exit(run(channel, sys.argv[2:] == ["--video"], sys.argv[2:3] == ["--calls"]))
