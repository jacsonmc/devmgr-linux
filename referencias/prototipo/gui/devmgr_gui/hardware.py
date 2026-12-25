"""Detecção de hardware sem privilégios, lendo /sys (PCI e USB)."""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field

SYS_PCI = "/sys/bus/pci/devices"
SYS_USB = "/sys/bus/usb/devices"


@dataclass
class Device:
    bus: str               # "pci" ou "usb"
    address: str           # ex.: 0000:00:02.0
    vendor_id: str
    device_id: str
    name: str = ""
    dev_class: str = ""
    driver: str | None = None
    modalias: str = ""
    candidates: list[str] = field(default_factory=list)


def _read(path: str) -> str:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def _candidate_modules(modalias: str) -> list[str]:
    """Módulos do kernel que declaram suporte a este modalias."""
    if not modalias:
        return []
    try:
        out = subprocess.run(
            ["modprobe", "--resolve-alias", modalias],
            capture_output=True, text=True, timeout=5,
        ).stdout
        return sorted({m for m in out.split() if m})
    except (OSError, subprocess.SubprocessError):
        return []


def _lspci_names() -> dict[str, str]:
    """Nomes legíveis via lspci (opcional, pacote pciutils)."""
    names: dict[str, str] = {}
    try:
        out = subprocess.run(["lspci", "-D", "-mm"], capture_output=True,
                             text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return names
    for line in out.splitlines():
        parts = line.split('"')
        if len(parts) >= 6:
            names[parts[0].strip()] = f"{parts[3]} {parts[5]}"
    return names


def list_pci() -> list[Device]:
    devices: list[Device] = []
    if not os.path.isdir(SYS_PCI):
        return devices
    names = _lspci_names()
    for addr in sorted(os.listdir(SYS_PCI)):
        base = os.path.join(SYS_PCI, addr)
        drv = os.path.join(base, "driver")
        modalias = _read(os.path.join(base, "modalias"))
        devices.append(Device(
            bus="pci",
            address=addr,
            vendor_id=_read(os.path.join(base, "vendor")).removeprefix("0x"),
            device_id=_read(os.path.join(base, "device")).removeprefix("0x"),
            name=names.get(addr, ""),
            dev_class=_read(os.path.join(base, "class")),
            driver=os.path.basename(os.readlink(drv)) if os.path.islink(drv) else None,
            modalias=modalias,
            candidates=_candidate_modules(modalias),
        ))
    return devices


def list_usb() -> list[Device]:
    devices: list[Device] = []
    if not os.path.isdir(SYS_USB):
        return devices
    for addr in sorted(os.listdir(SYS_USB)):
        base = os.path.join(SYS_USB, addr)
        vendor = _read(os.path.join(base, "idVendor"))
        if not vendor:          # interfaces não têm idVendor; só dispositivos
            continue
        name = " ".join(filter(None, [_read(os.path.join(base, "manufacturer")),
                                      _read(os.path.join(base, "product"))]))
        devices.append(Device(
            bus="usb", address=addr, vendor_id=vendor,
            device_id=_read(os.path.join(base, "idProduct")),
            name=name, dev_class=_read(os.path.join(base, "bDeviceClass")),
        ))
    return devices


def list_all() -> list[Device]:
    return list_pci() + list_usb()


if __name__ == "__main__":
    for d in list_all():
        print(f"[{d.bus}] {d.address} {d.vendor_id}:{d.device_id} "
              f"{d.name or '?'} -> {d.driver or '(sem driver)'} "
              f"candidatos={d.candidates}")
