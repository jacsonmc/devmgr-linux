# SPDX-License-Identifier: LGPL-2.1-only
"""Modo de demonstração (--demo): hardware fictício, nada é alterado."""
from __future__ import annotations

import time

from gi.repository import GLib

from devmgr_core import catalog, licenses

from . import advice, fwupd
from . import options as opt
from .aptinfo import COMPONENT_TEXT, PkgInfo, PkgVersion, Plan, Source
from .backend import DkmsEntry, State
from .hardware import Device


def _info(name: str, *versions: tuple[str, str], installed: str = "") -> PkgInfo:
    items = [PkgVersion(v, "trixie-backports" if o == "backports" else "", o) for v, o in versions]
    stable = next((x.version for x in items if x.origin == "Debian 13"), items[0].version)
    return PkgInfo(name, installed, stable, "", items)


class _Apt:
    debian = True
    components = {"main", "contrib", "non-free", "non-free-firmware"}
    modalias: dict = {}
    nvidia: list = []
    mesa: list = []
    vendors = {"nvidia": None, "amd": None}
    packages = {i.name: i for i in (
        _info("nvidia-driver", ("550.163.01-2", "Debian 13"), ("550.163.01-4~bpo13+1", "backports")),
        _info("nvidia-tesla-535-driver", ("535.274.02-1", "Debian 13")),
        _info("linux-image-amd64", ("7.3.4-1", "backports"), ("6.12.48-1", "Debian 13"),
              installed="6.12.48-1"),
        _info("libgl1-mesa-dri", ("26.1.6-1", "backports"), ("25.0.7-2", "Debian 13"),
              installed="25.0.7-2"),
        _info("intel-media-va-driver", ("25.2.3-1", "Debian 13"), installed="25.2.3-1"),
        _info("intel-media-va-driver-non-free", ("25.2.3-1", "Debian 13")),
        *(_info(n, ("20261019-1", "backports"), ("20250410-2", "Debian 13"), installed="20250410-2")
          for n in ("firmware-realtek", "firmware-intel-graphics", "firmware-amd-graphics")))}


def _pci(addr, ids, name, cat, cls, driver=None, module=None, cands=()):
    vendor, device = ids.split(":")
    return Device("pci", addr, vendor, device, name, cls, driver, module or driver, "", cat,
                  list(cands or ([module or driver] if driver else [])), addr)


def _usb(addr, ids, name, cat="USB", driver="usbhid"):
    vendor, device = ids.split(":")
    return Device("usb", addr, vendor, device, name, "00", driver, driver, "", cat, [driver],
                  addr + ":1.0")


class DemoBackend:
    demo = True

    def __init__(self):
        now = int(time.time())
        self.history = [
            {"id": str(i), "time": now - age, "kind": kind, "summary": text, "touches": [str(i)],
             "undo": {}, "undone": undone} for i, (age, kind, text, undone) in enumerate([
                 (400000, "repo", "componente non-free ativado", False),
                 (300000, "dkms", "nvidia-open 580.95 importado de github.com/NVIDIA/"
                                  "open-gpu-kernel-modules", False),
                 (90000, "driver", "0000:00:1f.3: snd_hda_intel → sof-audio-pci-intel-cnl", True),
                 (900, "blacklist", "blacklist do módulo r8169", False)])]

    def load(self) -> State:
        devices = [
            _pci("0000:01:00.0", "10de:2504", "NVIDIA GeForce RTX 3060", "Vídeo", "0x030000",
                 "nouveau", cands=["nouveau", "nvidia_open"]),
            _pci("0000:00:02.0", "8086:4680", "Intel UHD Graphics 770", "Vídeo", "0x030000", "i915",
                 cands=["i915", "xe"]),
            _pci("0000:0a:00.0", "1002:1638", "AMD Radeon Vega (integrada)", "Vídeo", "0x030000",
                 "amdgpu"),
            _pci("0000:03:00.0", "10ec:b852", "Realtek RTL8852BE Wi-Fi 6", "Rede", "0x028000",
                 cands=["rtw89_8852be"]),
            _pci("0000:00:1f.6", "8086:15bc", "Intel Ethernet I219-V", "Rede", "0x020000", "e1000e"),
            _usb("1-14", "8087:0aaa", "Intel Bluetooth", "Rede", "btusb"),
            _pci("0000:00:1f.3", "8086:a348", "Intel Cannon Lake PCH cAVS", "Áudio", "0x040300",
                 "snd_hda_intel", cands=["snd_hda_intel", "snd_sof_pci_intel_cnl"]),
            _pci("0000:02:00.0", "144d:a80a", "Samsung 980 PRO", "Armazenamento", "0x010802", "nvme"),
            _usb("1-7", "046d:c31c", "Logitech Keyboard K120"),
            _usb("1-8", "046d:c077", "Logitech Mouse M105"),
            Device("monitor", "DP-1", name="Dell U2723QE", category="Vídeo",
                   extra={"Resolução": "3840x2160"}),
            _pci("0000:00:1f.0", "8086:7a84", "Intel LPC/eSPI Controller", "Outros", "0x060100"),
        ]
        s = State(devices=devices, secure_boot=True, headers=True, helper=True, backports=True,
                  system="Debian 13 · kernel 6.12.48", history=self.history)
        gpl = {"license": ["GPL"], "filename": ["/lib/modules/6.12.48/kernel/x.ko.xz"],
               "description": ["Módulo de demonstração"]}
        s.modinfo = {m: {**gpl, "filename": [f"/lib/modules/6.12.48/kernel/{m}.ko.xz"]} for d in devices for m in [*d.candidates, d.module] if m}
        s.modinfo["nvidia_open"] = {**gpl, "filename": ["/lib/modules/6.12.48/updates/dkms/n.ko.xz"]}
        git = {"nvidia_open": {"url": "https://github.com/NVIDIA/open-gpu-kernel-modules",
                               "commit": "3f9a1c2" + "0" * 33}}
        for d in devices:
            s.options[d.address] = [
                o for o in opt.build(d, s.modinfo, _Apt, git, True, False, "6.12.48")
                if o.key not in (f"package:{catalog.NVIDIA_OPEN.name}", "firmware:firmware-nvidia-graphics")]
        s.options["0000:01:00.0"].sort(key=lambda o: (not o.recommended, not o.current))
        s.dkms = [DkmsEntry("nvidia-open", "580.95", "instalado", "GitHub · commit 3f9a1c2",
                            signed=False, license=catalog.NVIDIA_OPEN.license)]
        s.sources = [Source(c, "component", True, c == "non-free", t) for c, t in COMPONENT_TEXT.items()]
        s.sources += [Source("backports", "component", True, True, "Versões mais novas"),
                      Source("nvidia", "vendor", False, True, "Repositório oficial da NVIDIA"),
                      Source("amd", "vendor", False, True, "Repositório oficial da AMD")]
        gone = (licenses.CLOSED, "")
        s.fwupd, s.firmware = True, [
            fwupd.Firmware("a", "BIOS do computador", "Fabricante", "1.21.0", True, True, [
                fwupd.Release("1.24.0", gone, "Correções de segurança", True),
                fwupd.Release("1.21.0", gone), fwupd.Release("1.18.0", gone)]),
            fwupd.Firmware("b", "Samsung SSD 980 PRO", "Samsung", "5B2QGXA7", True, True)]
        facts = advice.Facts("6.12.48+deb13-amd64", [
            {"device": "0000:03:00.0", "file": "rtw89/rtw8852b_fw-1.bin"}])
        now = int(time.time())
        facts.events = [
            {"rule": "net_timeout", "device": "0000:00:1f.6", "driver": "e1000e", "count": 3,
             "last": now - 600, "previous": False,
             "sample": "e1000e 0000:00:1f.6 eno1: Detected Hardware Unit Hang"},
            {"rule": "usb_reset", "device": "1-8", "driver": "", "count": 7,
             "last": now - 3600, "previous": False,
             "sample": "usb 1-8: reset low-speed USB device number 4 using xhci_hcd"},
            {"rule": "acpi", "device": "", "driver": "", "count": 14,
             "last": now - 90000, "previous": True,
             "sample": "ACPI Error: Aborting method due to previous error"}]
        s.diagnostics = advice.diagnostics(s, facts)
        s.suggestions = advice.advise(s, _Apt, facts)
        s.disks = [{"device": "/dev/nvme0n1", "model": "Samsung SSD 980 PRO", "passed": True,
                    "temperature": 41, "hours": 5120, "wear": 6, "media_errors": 0,
                    "reallocated": 0, "pending": 0, "critical": 0}]
        s.temperatures = [{"chip": "coretemp", "label": "Package id 0", "celsius": 52,
                           "limit": 100}]
        s.sources.append(Source("exemplo", "repo", True, True, "https://drivers.example.org/debian"))
        return s

    def simulate(self, _action, names, _release="", version="") -> Plan:
        return Plan({n: ("", version or "1.0") for n in names})

    @staticmethod
    def from_origin(names, _origin) -> list[str]:
        return names

    @staticmethod
    def newest(_package, branch) -> str:
        return branch + ".0"

    def call(self, method, _signature, args, on_progress, on_done) -> None:
        on_progress(f"[demonstração] {method}{args}")
        GLib.timeout_add(700, lambda: on_done("Demonstração: nada foi alterado.", None) or False)

    @staticmethod
    def reboot() -> None:
        pass
