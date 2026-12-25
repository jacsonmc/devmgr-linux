# SPDX-License-Identifier: LGPL-2.1-only
"""Cliente D-Bus para o helper privilegiado (org.devmgr.Helper)."""
from __future__ import annotations

import glob
import json
import os
import re

from gi.repository import Gio, GLib

BUS_NAME = "org.devmgr.Helper"
OBJ_PATH = "/org/devmgr/Helper"


def bus_address(name: str) -> str:
    """Endereço PCI ou USB de um nome do registro do kernel (hci0, wlan0, 1-14:1.0)."""
    path = next(iter(glob.glob(f"/sys/class/*/{glob.escape(name)}/device")), "")
    parts = os.path.realpath(path).split("/") if path else [name]
    for part in reversed(parts):
        part = part.split(":")[0] if re.fullmatch(r"\d+-[\d.]+:\d+\.\d+", part) else part
        if re.fullmatch(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]|\d+-[\d.]+", part):
            return part
    return name


class HelperClient:
    def __init__(self):
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error:
            self.bus = None

    def available(self) -> bool:
        """Instalado? (o serviço só sobe quando é chamado)"""
        if not self.bus:
            return False
        try:
            names = self.bus.call_sync(
                "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                "ListActivatableNames", None, None, Gio.DBusCallFlags.NONE, 5000, None)
            return BUS_NAME in names.unpack()[0]
        except GLib.Error:
            return False

    def firmware_errors(self) -> list[dict]:
        """Firmware que o kernel não achou; o helper lê o registro, sem senha."""
        return [{"device": bus_address(x["device"]), "file": x["file"]}
                for x in self._read_only("FirmwareErrors")]

    def kernel_events(self) -> list[dict]:
        """Erros de hardware nos registros do sistema (também sem senha)."""
        out = []
        for x in self._read_only("KernelEvents"):
            name = x.get("device", "")
            if re.fullmatch(r"nvme\d+n\d+|sd[a-z]|mmcblk\d+", name):
                name = f"/dev/{name}"
            elif re.fullmatch(r"nvme\d+", name):
                name = f"/dev/{name}n1"
            elif name:
                name = bus_address(name)
            out.append({**x, "device": name})
        return out

    def disk_health(self) -> list[dict]:
        return self._read_only("DiskHealth")

    def _read_only(self, method: str) -> list[dict]:
        if not self.available():
            return []
        try:
            res = self.bus.call_sync(BUS_NAME, OBJ_PATH, BUS_NAME, method, None,
                                     GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, 90000, None)
            return json.loads(res.unpack()[0])
        except (GLib.Error, ValueError):
            return []

    def call(self, method: str, signature: str, args: tuple, on_progress, on_done) -> None:
        """Chama sem travar a janela. on_done(resultado, erro)."""
        if not self.bus:
            on_done(None, "Sem acesso ao D-Bus do sistema.")
            return
        sub = self.bus.signal_subscribe(
            BUS_NAME, BUS_NAME, "Progress", OBJ_PATH, None, Gio.DBusSignalFlags.NONE,
            lambda _c, _s, _p, _i, _n, params: on_progress(params.unpack()[0]))

        def finished(bus, res):
            bus.signal_unsubscribe(sub)
            try:
                on_done(bus.call_finish(res).unpack()[0], None)
            except GLib.Error as e:
                if e.matches(Gio.dbus_error_quark(), Gio.DBusError.SERVICE_UNKNOWN):
                    on_done(None, "O pacote devmgr-helper não está instalado.")
                    return
                on_done(None, re.sub(r"^GDBus\.Error:[\w.]+: ", "", e.message))

        # O Polkit pede a senha; compilar ou baixar pacotes pode levar muito tempo.
        self.bus.call(BUS_NAME, OBJ_PATH, BUS_NAME, method, GLib.Variant(signature, args),
                      GLib.VariantType("(s)"), Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION,
                      GLib.MAXINT, None, finished)
