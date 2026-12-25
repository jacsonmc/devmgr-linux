# SPDX-License-Identifier: LGPL-2.1-only
"""Detecção de hardware sem privilégios, lendo /sys e /proc."""
from __future__ import annotations

import fnmatch
import glob
import os
import re
import subprocess
from dataclasses import dataclass, field

SYS_PCI = "/sys/bus/pci/devices"
SYS_USB = "/sys/bus/usb/devices"
DISABLED = "devmgr-desativado"      # driver_override que nenhum driver atende
# No Debian, /usr/sbin fica fora do PATH de usuários comuns.
SBIN_ENV = {**os.environ, "PATH": "/usr/sbin:/sbin:/usr/bin:/bin", "LC_ALL": "C.UTF-8",
            "LANGUAGE": "C"}

CATEGORIES = ("Vídeo", "Rede", "Áudio", "Armazenamento", "USB", "Outros")
PCI_CATEGORY = {"01": "Armazenamento", "02": "Rede", "03": "Vídeo", "04": "Áudio", "0d": "Rede"}


@dataclass
class Device:
    # "pci", "usb", "disk", "system", "input", "sdio", "monitor", "battery", "tpm" ou "thunderbolt"
    bus: str
    address: str           # ex.: 0000:00:02.0
    vendor_id: str = ""
    device_id: str = ""
    name: str = ""
    dev_class: str = ""
    driver: str | None = None      # nome do driver no kernel
    module: str | None = None      # módulo que fornece o driver
    modalias: str = ""
    category: str = "Outros"
    candidates: list[str] = field(default_factory=list)
    bind_address: str = ""         # endereço usado na troca (interface, no USB)
    sysfs: str = ""
    extra: dict[str, str] = field(default_factory=dict)
    classes: set[str] = field(default_factory=set)     # classes das interfaces USB
    disabled: bool = False         # desligado pela pessoa

    @property
    def ids(self) -> str:
        return f"{self.vendor_id}:{self.device_id}" if self.vendor_id else ""

    @property
    def location(self) -> str:
        return {"pci": "PCI ", "usb": "USB "}.get(self.bus, "") + self.address


def run(args: list[str], timeout: int = 20) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, errors="replace",
                              timeout=timeout, env=SBIN_ENV).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _read(path: str) -> str:
    try:
        with open(path, errors="replace") as f:
            return f.read().strip()
    except OSError:
        return ""


def _link(path: str) -> str | None:
    return os.path.basename(os.readlink(path)) if os.path.islink(path) else None


def candidate_modules(modaliases: list[str]) -> dict[str, list[str]]:
    """Módulos do kernel que declaram suporte a cada modalias."""
    out = {}
    for alias in dict.fromkeys(filter(None, modaliases)):
        text = run(["modprobe", "--resolve-alias", alias])
        out[alias] = list(dict.fromkeys(m.replace("-", "_") for m in text.split()))
    return out


def parse_lspci(text: str) -> dict[str, dict[str, str]]:
    """Saída de 'lspci -D -vmm'."""
    out = {}
    for block in text.split("\n\n"):
        item = dict(line.split(":\t", 1) for line in block.splitlines() if ":\t" in line)
        if "Slot" in item:
            out[item["Slot"]] = item
    return out


def short_name(vendor: str, device: str) -> str:
    """'NVIDIA Corporation' + 'GA106 [GeForce RTX 3060]' vira 'NVIDIA GeForce RTX 3060'."""
    vendor = re.sub(r"\s*\[.*?\]", "", vendor)
    vendor = re.sub(r",? (Corporation|Corp\.?|Semiconductor|Technology|Technologies|Electronics"
                    r"|Co\.?|Ltd\.?|Inc\.?|LLC|Limited)(?=[ ,]|$)", "", vendor).strip(" ,")
    vendor = {"Advanced Micro Devices": "AMD"}.get(vendor, vendor)
    m = re.search(r"\[([^\]]+)\]\s*$", device)
    if m and not re.fullmatch(r"\w{4}:\w{4}", m[1]):
        device = m[1]
    return device if device.startswith(vendor) else f"{vendor} {device}".strip()


def list_pci() -> list[Device]:
    if not os.path.isdir(SYS_PCI):
        return []
    info = parse_lspci(run(["lspci", "-D", "-vmm"]))
    devices = []
    for addr in sorted(os.listdir(SYS_PCI)):
        base = os.path.join(SYS_PCI, addr)
        meta = info.get(addr, {})
        cls = _read(f"{base}/class")
        devices.append(Device(
            bus="pci", address=addr, bind_address=addr, sysfs=os.path.realpath(base),
            vendor_id=_read(f"{base}/vendor").removeprefix("0x"),
            device_id=_read(f"{base}/device").removeprefix("0x"),
            name=short_name(meta.get("Vendor", ""), meta.get("Device", "")),
            dev_class=cls, driver=_link(f"{base}/driver"),
            module=_link(f"{base}/driver/module"), modalias=_read(f"{base}/modalias"),
            category=PCI_CATEGORY.get(cls.removeprefix("0x")[:2], "Outros"),
            disabled=_read(f"{base}/driver_override") == DISABLED,
            extra={k: x for k, x in {
                "Classe": meta.get("Class", ""), "Fabricante da placa": meta.get("SVendor", ""),
                "Revisão do chip": meta.get("Rev", ""),
                "IRQ": _read(f"{base}/irq").replace("0", "") and _read(f"{base}/irq"),
                "Grupo IOMMU": _link(f"{base}/iommu_group") or ""}.items() if x}))
    return devices


def _usb_category(interfaces: list[str]) -> str:
    classes = {_read(f"{i}/bInterfaceClass") for i in interfaces}
    if any(os.path.isdir(f"{i}/net") or os.path.isdir(f"{i}/ieee80211") for i in interfaces) \
            or classes & {"e0", "02"}:
        return "Rede"
    if "01" in classes and "0e" not in classes:
        return "Áudio"
    return "Armazenamento" if "08" in classes else "USB"


def list_usb() -> list[Device]:
    if not os.path.isdir(SYS_USB):
        return []
    entries = sorted(os.listdir(SYS_USB))
    names = {}
    for line in run(["lsusb"]).splitlines():
        if m := re.match(r"Bus (\d+) Device (\d+): ID \S+ ?(.*)", line):
            names[(int(m[1]), int(m[2]))] = m[3]
    devices = []
    for addr in entries:
        base = os.path.join(SYS_USB, addr)
        vendor = _read(f"{base}/idVendor")
        # Só dispositivos; interfaces não têm idVendor e "usbN" é o hub interno.
        if not vendor or addr.startswith("usb"):
            continue
        interfaces = [os.path.join(SYS_USB, e) for e in entries if e.startswith(addr + ":")]
        # A interface principal é a primeira com driver, ou a primeira de todas.
        main = next((i for i in interfaces if os.path.islink(f"{i}/driver")),
                    interfaces[0] if interfaces else base)
        own = " ".join(filter(None, [_read(f"{base}/manufacturer"), _read(f"{base}/product")]))
        try:
            known = names.get((int(_read(f"{base}/busnum")), int(_read(f"{base}/devnum"))), "")
        except ValueError:
            known = ""
        drivers = {os.path.basename(i): _link(f"{i}/driver") or "nenhum" for i in interfaces}
        devices.append(Device(
            bus="usb", address=addr, bind_address=os.path.basename(main),
            sysfs=os.path.realpath(base), vendor_id=vendor,
            device_id=_read(f"{base}/idProduct"), name=own or known or "Dispositivo USB",
            dev_class=_read(f"{base}/bDeviceClass"),
            driver=_link(f"{main}/driver") if main != base else None,
            module=_link(f"{main}/driver/module"), modalias=_read(f"{main}/modalias"),
            category=_usb_category(interfaces), disabled=_read(f"{base}/authorized") == "0",
            classes={_read(f"{i}/bInterfaceClass") for i in interfaces},
            extra={"Velocidade": _read(f"{base}/speed") + " Mbit/s",
                   "Drivers por interface": ", ".join(f"{k}: {x}" for k, x in drivers.items())}))
    return devices


def list_disks() -> list[Device]:
    devices = []
    for name in sorted(os.listdir("/sys/block") if os.path.isdir("/sys/block") else []):
        base = f"/sys/block/{name}"
        real = os.path.realpath(base)
        if "/virtual/" in real and not name.startswith("nvme"):
            continue
        size = int(_read(f"{base}/size") or 0) * 512
        if not size:
            continue
        model = " ".join(_read(f"{base}/device/{x}") for x in ("vendor", "model")).strip()
        if name.startswith("nvme"):
            model = _read(f"{base}/device/model") or model
        kind = "HD" if _read(f"{base}/queue/rotational") == "1" else "SSD"
        devices.append(Device(
            bus="disk", address=f"/dev/{name}", category="Armazenamento", sysfs=real,
            name=f"{model or 'Disco'} · {size / 1e9:.0f} GB",
            driver=_link(f"{base}/device/driver") or ("nvme" if name.startswith("nvme") else None),
            extra={"Tipo": kind, "Capacidade": f"{size / 1e9:.1f} GB"}))
    return devices


def list_system() -> list[Device]:
    devices = []
    cpu = _read("/proc/cpuinfo")
    fields = dict(re.findall(r"^([\w ]+?)\s*: (.*)$", cpu.split("\n\n")[0], re.M))
    if fields.get("model name"):
        devices.append(Device(
            bus="system", address="Processador", name=fields["model name"],
            vendor_id="", driver=_read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_driver") or None,
            extra={"Fabricante": fields.get("vendor_id", ""), "Microcódigo": fields.get("microcode", ""),
                   "Processadores lógicos": str(len(re.findall(r"^processor\s*:", cpu, re.M)))}))
    if m := re.search(r"MemTotal:\s+(\d+)", _read("/proc/meminfo")):
        devices.append(Device(bus="system", address="Memória",
                              name=f"Memória RAM · {int(m[1]) / 1048576:.1f} GiB"))
    dmi = "/sys/class/dmi/id"
    board = " ".join(filter(None, [_read(f"{dmi}/board_vendor"), _read(f"{dmi}/board_name")]))
    if board:
        devices.append(Device(bus="system", address="Placa-mãe", name=board, extra={
            "Modelo do computador": _read(f"{dmi}/product_name"),
            "Versão do BIOS": _read(f"{dmi}/bios_version"),
            "Data do BIOS": _read(f"{dmi}/bios_date")}))
    return devices


def edid_name(data: bytes) -> str:
    """Nome do monitor no EDID: descritor 0xFC, ou o código do fabricante."""
    if len(data) < 128:
        return ""
    for i in range(54, 126, 18):
        if data[i:i + 5] == b"\0\0\0\xfc\0":
            return data[i + 5:i + 18].split(b"\n")[0].decode("ascii", "replace").strip()
    code = int.from_bytes(data[8:10], "big")
    letters = "".join(chr(64 + (code >> shift & 31)) for shift in (10, 5, 0))
    return f"Monitor {letters}"


def _bound(path: str) -> tuple[str | None, str | None, str]:
    """(driver, módulo, modalias) do ancestral mais próximo que tem driver."""
    while path.startswith("/sys/devices/"):
        if os.path.islink(f"{path}/driver"):
            return _link(f"{path}/driver"), _link(f"{path}/driver/module"), _read(f"{path}/modalias")
        path = os.path.dirname(path)
    return None, None, ""


def list_monitors() -> list[Device]:
    devices = []
    for path in sorted(glob.glob("/sys/class/drm/card*-*")):
        if _read(f"{path}/status") != "connected":
            continue
        try:
            with open(f"{path}/edid", "rb") as f:
                name = edid_name(f.read())
        except OSError:
            name = ""
        port = os.path.basename(path).split("-", 1)[1]
        devices.append(Device(bus="monitor", address=port, name=name or "Monitor", category="Vídeo",
                              sysfs=os.path.realpath(path),
                              extra={"Resolução": (_read(f"{path}/modes").split() or [""])[0]}))
    return devices


def list_inputs() -> list[Device]:
    """Teclado, touchpad e tela de toque internos, e aparelhos Bluetooth de entrada."""
    devices = {}
    for path in sorted(glob.glob("/sys/class/input/input*")):
        real = os.path.realpath(path)
        m = re.search(r"/(serio\d+|i2c-[^/]+:\d+|0005:[0-9A-F:.]+)/", real)
        if not m or "/usb" in real and not m[1].startswith("0005:"):
            continue
        driver, module, alias = _bound(real)
        devices.setdefault(m[1], Device(
            bus="input", address=m[1], name=_read(f"{path}/name") or "Entrada", driver=driver,
            module=module, modalias=alias, category="Outros", sysfs=real))
    return list(devices.values())


def list_others() -> list[Device]:
    devices = []
    for path in sorted(glob.glob("/sys/class/power_supply/*")):
        if _read(f"{path}/type") != "Battery" or _read(f"{path}/scope") == "Device":
            continue
        now, new = (next((x for x in (_read(f"{path}/{k}_full{s}") for k in ("energy", "charge"))
                          if x.isdigit()), "") for s in ("", "_design"))
        health = f"{min(100, round(100 * int(now) / int(new)))}%" if now and new and int(new) else ""
        name = " ".join(filter(None, [_read(f"{path}/manufacturer"), _read(f"{path}/model_name")]))
        devices.append(Device(bus="battery", address=os.path.basename(path), name=name or "Bateria",
                              sysfs=os.path.realpath(path), extra={k: x for k, x in {
                                  "Carga": _read(f"{path}/capacity") + "%", "Saúde": health,
                                  "Ciclos": _read(f"{path}/cycle_count")}.items() if x not in ("", "%")}))
    for path in sorted(glob.glob("/sys/class/tpm/tpm[0-9]")):
        driver, module, alias = _bound(os.path.dirname(os.path.dirname(os.path.realpath(path))))
        devices.append(Device(
            bus="tpm", address=os.path.basename(path), driver=driver, module=module, modalias=alias,
            name=f"Chip de segurança TPM {_read(f'{path}/tpm_version_major')}".strip(),
            sysfs=os.path.realpath(path)))
    for path in sorted(glob.glob("/sys/bus/sdio/devices/*")):
        cls = _read(f"{path}/class")
        devices.append(Device(
            bus="sdio", address=os.path.basename(path), driver=_link(f"{path}/driver"),
            module=_link(f"{path}/driver/module"), modalias=_read(f"{path}/modalias"),
            vendor_id=_read(f"{path}/vendor").removeprefix("0x"),
            device_id=_read(f"{path}/device").removeprefix("0x"), sysfs=os.path.realpath(path),
            name="Placa SDIO", category="Rede" if cls in ("0x07", "0x02", "0x03") else "Outros"))
    for path in sorted(glob.glob("/sys/bus/thunderbolt/devices/*")):
        name = " ".join(filter(None, [_read(f"{path}/vendor_name"), _read(f"{path}/device_name")]))
        if name and not os.path.basename(path).endswith("-0"):      # "-0" é o próprio computador
            devices.append(Device(
                bus="thunderbolt", address=os.path.basename(path), name=name,
                sysfs=os.path.realpath(path),
                extra={"Autorizado": "não" if _read(f"{path}/authorized") == "0" else "sim"}))
    return devices


def list_all() -> list[Device]:
    devices = (list_pci() + list_usb() + list_monitors() + list_inputs() + list_disks()
               + list_others() + list_system())
    resolved = candidate_modules([d.modalias for d in devices])
    for d in devices:
        d.candidates = list(resolved.get(d.modalias, []))
    return devices


# ---------------------------------------------------------------- módulos

def parse_modinfo(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep and re.fullmatch(r"\w+", key):
            out.setdefault(key, []).append(value.strip())
    return out


def module_params(info: dict) -> list[tuple[str, str, str]]:
    """(nome, tipo, descrição) das linhas 'parm' do modinfo."""
    out: dict[str, tuple[str, str]] = {}
    for line in info.get("parm", []):
        name, _sep, text = line.partition(":")
        m = re.search(r"\s*\(([\w ]+)\)$", text)
        kind = m[1] if m else ""
        text = text[:m.start()] if m else text
        old = out.get(name, ("", ""))
        out[name] = (kind or old[0], text.strip() or old[1])
    return [(n, k, t) for n, (k, t) in sorted(out.items())]


def modinfo(modules: list[str]) -> dict[str, dict[str, list[str]]]:
    """Informações de cada módulo; módulos embutidos no kernel não aparecem."""
    out = {}
    for m in dict.fromkeys(modules):
        info = parse_modinfo(run(["modinfo", m]))
        if info.get("filename"):
            out[m] = info
    return out


def matching_devices(aliases: list[str], devices: list[Device]) -> list[Device]:
    """Dispositivos deste computador que um módulo compilado atenderia."""
    return [d for d in devices if d.modalias and any(
        fnmatch.fnmatchcase(d.modalias, a) for a in aliases)]


if __name__ == "__main__":
    for d in list_all():
        print(f"[{d.category}] {d.location} {d.ids} {d.name or '?'} -> "
              f"{d.driver or '(sem driver)'} candidatos={d.candidates}")
