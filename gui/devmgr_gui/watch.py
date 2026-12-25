# SPDX-License-Identifier: LGPL-2.1-only
"""Detecção automática: avisa quando o hardware muda."""
from __future__ import annotations

import json
import os
import subprocess
import sys

from gi.repository import Gio, GLib

from .hardware import SBIN_ENV
from .i18n import tr

CONFIG = os.path.join(GLib.get_user_config_dir(), "devmgr")
AUTOSTART = os.path.join(GLib.get_user_config_dir(), "autostart", "org.devmgr.Watch.desktop")


class HardwareMonitor:
    """Chama on_change() pouco depois de um dispositivo PCI ou USB entrar ou sair."""

    def __init__(self, on_change, delay_ms: int = 2500):
        self.on_change, self.delay, self.timer, self.proc = on_change, delay_ms, 0, None
        try:
            self.proc = Gio.SubprocessLauncher.new(
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
            self.proc.set_environ([f"{k}={x}" for k, x in SBIN_ENV.items()])
            self.proc = self.proc.spawnv(["udevadm", "monitor", "--udev", "--subsystem-match=pci",
                                          "--subsystem-match=usb/usb_device"])
        except GLib.Error:
            self.proc = None         # sem o udevadm, resta o botão Atualizar
            return
        self.stream = Gio.DataInputStream.new(self.proc.get_stdout_pipe())
        self._next()

    def _next(self) -> None:
        self.stream.read_line_async(GLib.PRIORITY_LOW, None, self._line)

    def _line(self, stream, res) -> None:
        try:
            line, _size = stream.read_line_finish_utf8(res)
        except GLib.Error:
            return
        if line is None or not self.proc:
            return
        # Trocar um driver gera bind/unbind; só entrada e saída interessam.
        if len(line.split()) > 2 and line.split()[2] in ("add", "remove"):
            if self.timer:
                GLib.source_remove(self.timer)
            self.timer = GLib.timeout_add(self.delay, self._fire)
        self._next()

    def _fire(self) -> bool:
        self.timer = 0
        self.on_change()
        return False

    def stop(self) -> None:
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if self.proc:
            self.proc.force_exit()
            self.proc = None


def difference(old: list, new: list) -> tuple[list, list]:
    """(entraram, saíram), só em PCI e USB."""
    def ids(items):
        return {(d.bus, d.address, d.ids): d for d in items if d.bus in ("pci", "usb")}
    a, b = ids(old), ids(new)
    return [b[k] for k in b if k not in a], [a[k] for k in a if k not in b]


# ----------------------------------------------------- preferências do usuário

def load_list(name: str) -> list[str]:
    try:
        with open(os.path.join(CONFIG, name)) as f:
            data = json.load(f)
        return [x for x in data if isinstance(x, str)] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def save_list(name: str, items: list[str]) -> None:
    os.makedirs(CONFIG, exist_ok=True)
    with open(os.path.join(CONFIG, name), "w") as f:
        json.dump(sorted(set(items)), f)


REPAIRS = "reparos.json"


def load_repairs() -> list[dict]:
    """Reparos aplicados a partir do diagnóstico, para conferir se resolveram."""
    try:
        with open(os.path.join(CONFIG, REPAIRS)) as f:
            data = json.load(f)
        return [x for x in data if {"key", "name", "title", "time", "reboot"} <= set(x)]
    except (OSError, ValueError, TypeError):
        return []


def save_repair(entry: dict) -> None:
    items = [x for x in load_repairs() if x["key"] != entry["key"]]
    os.makedirs(CONFIG, exist_ok=True)
    with open(os.path.join(CONFIG, REPAIRS), "w") as f:
        json.dump([*items, entry][-30:], f)


def autostart_enabled() -> bool:
    return os.path.exists(AUTOSTART)


def set_autostart(enabled: bool) -> None:
    if not enabled:
        if autostart_enabled():
            os.remove(AUTOSTART)
        return
    os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
    with open(AUTOSTART, "w") as f:
        f.write(f"[Desktop Entry]\nType=Application\nName={tr('Avisos de hardware')}\n"
                "Exec=devmgr --watch\nIcon=org.devmgr.Gui\nX-GNOME-Autostart-enabled=true\n")


# ------------------------------------------------------- aviso em segundo plano

class Watcher(Gio.Application):
    """'devmgr --watch': sem janela; notifica e abre o aplicativo se a pessoa clicar."""

    def __init__(self):
        super().__init__(application_id="org.devmgr.Watch")
        self.devices, self.monitor = [], None

    def do_startup(self):
        Gio.Application.do_startup(self)
        action = Gio.SimpleAction.new("open", None)
        action.connect("activate", lambda *_: subprocess.Popen(
            ["devmgr", "--sugestoes"], start_new_session=True))
        self.add_action(action)
        self.hold()

    def do_activate(self):
        if self.monitor:
            return
        self.monitor = HardwareMonitor(self.check)
        self.check(first=True)

    def check(self, first: bool = False) -> None:
        from .backend import Backend
        try:
            state = Backend().load()
        except Exception as e:  # noqa: BLE001 - o próximo evento tenta de novo
            print(e, file=sys.stderr)
            return
        added, _gone = ([], []) if first else difference(self.devices, state.devices)
        self.devices = state.devices
        for d in added:
            tip = next((x for x in state.suggestions if x.address == d.address), None)
            body = tip.title if tip else f"Driver em uso: {d.driver}" if d.driver else "Sem driver"
            self.notify(f"hw-{d.address}", f"Conectado: {d.name}", body)
        # Cada problema é avisado uma vez.
        told = load_list("avisados.json")
        quiet = {*told, *load_list("ignorados.json")}
        fresh = [x for x in state.suggestions if x.level == "problem" and x.key not in quiet]
        if fresh:
            self.notify("problemas", "Há correções sugeridas para o hardware",
                        "\n".join(x.title for x in fresh[:3]))
            save_list("avisados.json", [*told, *(x.key for x in fresh)])

    def notify(self, key: str, title: str, body: str) -> None:
        n = Gio.Notification.new(tr(title))
        n.set_body(tr(body))
        n.set_icon(Gio.ThemedIcon.new("org.devmgr.Gui"))
        n.set_default_action("app.open")
        self.send_notification(key, n)
