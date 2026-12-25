# SPDX-License-Identifier: LGPL-2.1-only
"""Firmware gravado nos aparelhos (BIOS, SSD, docks), pelo fwupd e o catálogo LVFS.

O fwupd confere a assinatura e pede a senha por conta própria; este módulo só lê o
estado e monta os comandos.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field

from devmgr_core import licenses

from .hardware import SBIN_ENV

# Chaves do Secure Boot: o fwupd as lista, mas não são firmware de um aparelho.
HIDDEN = ("uefi_pk", "uefi_kek", "uefi_db", "linux_display", "cpu")


@dataclass
class Release:
    version: str
    license: tuple[str, str]
    summary: str = ""
    newer: bool = False
    urgent: bool = False


@dataclass
class Firmware:
    id: str
    name: str
    vendor: str
    version: str
    updatable: bool
    reboot: bool
    releases: list[Release] = field(default_factory=list)     # da mais nova à mais antiga

    @property
    def update(self) -> Release | None:
        return next((r for r in self.releases if r.newer), None)


def installed() -> bool:
    return shutil.which("fwupdmgr", path=SBIN_ENV["PATH"]) is not None


def _json(*args: str) -> dict:
    try:
        text = subprocess.run(["fwupdmgr", *args, "--json"], capture_output=True, text=True,
                              timeout=60, env=SBIN_ENV, stdin=subprocess.DEVNULL).stdout
        return json.loads(text[text.index("{"):])
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def _license(text: str) -> tuple[str, str]:
    if not text:
        return licenses.UNKNOWN, ""
    if "proprietary" in text.lower():
        return licenses.CLOSED, ""
    return licenses.OPEN, text


def _releases(items: list[dict]) -> list[Release]:
    out = {}
    for r in items:
        flags = r.get("Flags", [])
        out.setdefault(r["Version"], Release(
            r["Version"], _license(r.get("License", "")), r.get("Summary", ""),
            "is-upgrade" in flags, r.get("Urgency") in ("high", "critical")))
    return list(out.values())


def parse(devices: dict, releases) -> list[Firmware]:
    """releases(id) devolve a resposta de get-releases de um aparelho."""
    out = []
    for d in devices.get("Devices", []):
        if d.get("Plugin") in HIDDEN or not d.get("Name") or not d.get("Version"):
            continue
        flags = d.get("Flags", [])
        fw = Firmware(d["DeviceId"], d["Name"], d.get("Vendor", ""), d["Version"],
                      "updatable" in flags, "needs-reboot" in flags)
        if fw.updatable and "supported" in flags:
            fw.releases = _releases(releases(fw.id).get("Releases", []))
            if "only-version-upgrade" in flags:      # o aparelho recusa versões antigas
                fw.releases = [r for r in fw.releases if r.newer or r.version == fw.version]
        out.append(fw)
    return sorted(out, key=lambda f: (not f.update, not f.updatable, f.name))


def load() -> list[Firmware]:
    if not installed():
        return []
    return parse(_json("get-devices"), lambda i: _json("get-releases", i))


def install_command(fw: Firmware, version: str) -> list[str]:
    return ["fwupdmgr", "install", fw.id, version, "--assume-yes", "--no-reboot-check",
            "--allow-older", "--allow-reinstall"]


REFRESH = ["fwupdmgr", "refresh", "--force", "--assume-yes"]
