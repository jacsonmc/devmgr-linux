# SPDX-License-Identifier: LGPL-2.1-only
"""Drivers e firmware que o Debian 13 distribui em pacotes, por dispositivo.

Os nomes foram conferidos nos índices do trixie. Os drivers do próprio kernel
não entram aqui: esses são descobertos pelos aliases dos módulos.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .licenses import CLOSED, MIXED, OPEN
from .nvidia_ids import SUPPORTED as NVIDIA_IDS

BROADCOM_STA = frozenset(
    "4311 4312 4313 4315 4727 4328 4329 432a 432b 432c 432d 4331 4353 4357 "
    "4358 4359 4365 43a0 43b1".split())


@dataclass(frozen=True)
class Package:
    name: str
    title: str
    component: str              # main, contrib, non-free ou non-free-firmware
    kind: str = "driver"        # driver, component ou firmware
    modules: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()  # pacotes instalados junto
    requires: tuple[str, ...] = ()  # componentes extras necessários
    reboot: bool = False
    dkms: bool = False
    license: tuple[str, str] = (CLOSED, "")
    note: str = ""              # para que serve ou a quem atende
    vendor: str = ""            # fabricante que também publica versões
    need: str = ""              # o que falta sem ele; vira sugestão

    @property
    def install(self) -> list[str]:
        return [self.name, *self.extra]

    @property
    def components(self) -> list[str]:
        return [c for c in (self.component, *self.requires) if c != "main"]


NVIDIA = Package("nvidia-driver", "nvidia (proprietário)", "non-free",
                 modules=("nvidia", "nvidia_current", "nvidia_drm"), extra=("nvidia-kernel-dkms",),
                 requires=("contrib", "non-free-firmware"), reboot=True, dkms=True,
                 license=(CLOSED, "NVIDIA"), vendor="nvidia-closed")
NVIDIA_OPEN = Package("nvidia-open-kernel-dkms", "nvidia-open (DKMS)", "contrib",
                      modules=("nvidia", "nvidia_current_open"), extra=("nvidia-driver",),
                      requires=("non-free", "non-free-firmware"), reboot=True, dkms=True,
                      license=(MIXED, "módulo do kernel aberto, bibliotecas proprietárias"),
                      vendor="nvidia-open")
# Série antiga da NVIDIA, oferecida como versão do nvidia-driver.
NVIDIA_535 = "nvidia-tesla-535-driver"
# Módulos do kernel da NVIDIA. O APT deixa mais de um instalado, mas só um pode valer.
NVIDIA_KERNELS = ("nvidia-kernel-dkms", "nvidia-open-kernel-dkms", "nvidia-kernel-open-dkms",
                  "nvidia-tesla-535-kernel-dkms")
# Versões do Debian que não compilam no kernel 6.12.122 do próprio Debian 13, que mudou a
# função pci_resize_resource. Uma correção terá outro número e volta a aparecer.
BROKEN = {("nvidia-open-kernel-dkms", "550.163.01-2"),
          ("nvidia-open-kernel-dkms", "550.163.01-4~bpo13+1")}
AMD_DKMS = Package("amdgpu-dkms", "amdgpu da AMD (DKMS)", "main", modules=("amdgpu",),
                   reboot=True, dkms=True, license=(OPEN, "GPL e MIT"), vendor="amd",
                   note="Feito pela AMD para o kernel 6.12; compila por vários minutos e usa muita memória")
R8168 = Package("r8168-dkms", "r8168 (Realtek)", "non-free", modules=("r8168",), dkms=True,
                license=(OPEN, "GPL"))
R8125 = Package("r8125-dkms", "r8125 (Realtek)", "non-free", modules=("r8125",), dkms=True,
                license=(OPEN, "GPL"))
BROADCOM = Package("broadcom-sta-dkms", "wl (Broadcom STA)", "non-free",
                   modules=("wl",), reboot=True, dkms=True, license=(CLOSED, "Broadcom"))

MESA = Package("libgl1-mesa-dri", "Mesa (OpenGL e Vulkan)", "main", "component",
               extra=("mesa-vulkan-drivers", "mesa-va-drivers"), license=(OPEN, "MIT"),
               note="Gráficos 3D")
INTEL_VA = (
    Package("intel-media-va-driver", "Intel Media", "main", "component",
            license=(OPEN, "MIT"), note="Vídeo · Intel de 2014 em diante"),
    Package("intel-media-va-driver-non-free", "Intel Media completo", "non-free", "component",
            license=(MIXED, "driver aberto, partes da GPU sem código"),
            note="Vídeo, mais formatos · 2014 em diante"),
    Package("i965-va-driver", "Intel i965", "main", "component", license=(OPEN, "MIT"),
            note="Vídeo · Intel até 2019"),
    Package("i965-va-driver-shaders", "Intel i965 completo", "non-free", "component",
            license=(MIXED, "driver aberto, partes da GPU sem código"),
            note="Vídeo, mais formatos · até 2019"))


def _open(name: str, title: str, note: str, need: str = "", extra: tuple[str, ...] = (),
          license_: str = "") -> Package:
    return Package(name, title, "main", "component", extra=extra, license=(OPEN, license_),
                   note=note, need=need)


# Programas de apoio: a parte do suporte a um aparelho que não fica no kernel.
SUPPORT = {x.name: x for x in (
    _open("bluez", "BlueZ", "Bluetooth", "o Bluetooth não funciona sem o BlueZ"),
    _open("wpasupplicant", "WPA Supplicant", "Senhas de Wi-Fi"),
    _open("wireless-regdb", "Regras de rádio", "Canais e potência por país",
          "sem as regras de rádio do país, o Wi-Fi usa menos canais"),
    _open("modemmanager", "ModemManager", "Internet móvel", "o modem não conecta sem o ModemManager",
          ("usb-modeswitch",)),
    _open("pipewire-audio", "PipeWire", "Servidor de som"),
    _open("alsa-ucm-conf", "Perfis ALSA", "Entradas e saídas de som"),
    _open("cups", "CUPS", "Impressão", "não há serviço de impressão instalado"),
    _open("ipp-usb", "IPP por USB", "Impressoras e scanners sem driver próprio"),
    _open("hplip", "HPLIP", "Impressoras HP", "o suporte da HP não está instalado"),
    _open("printer-driver-brlaser", "brlaser", "Impressoras laser Brother"),
    _open("printer-driver-splix", "SpliX", "Impressoras laser Samsung e Xerox"),
    _open("printer-driver-escpr", "ESC/P-R", "Impressoras Epson"),
    _open("printer-driver-gutenprint", "Gutenprint", "Várias marcas de impressora"),
    _open("sane-airscan", "SANE AirScan", "Scanner de multifuncionais"),
    _open("fprintd", "fprintd", "Leitor de digital", "o leitor de digital não tem programa instalado",
          ("libpam-fprintd",)),
    _open("pcscd", "PC/SC", "Leitor de cartão", "o leitor de cartão não tem serviço instalado",
          ("libccid",)),
    _open("v4l-utils", "Ferramentas V4L", "Ajustes da câmera"),
    _open("solaar", "Solaar", "Aparelhos Logitech sem fio"),
    _open("ratbagd", "ratbagd", "Botões e DPI de mouses", extra=("piper",)),
    _open("steam-devices", "Regras de controles", "Controles de jogo"),
    _open("libwacom-bin", "libwacom", "Mesas digitalizadoras"),
    _open("nvme-cli", "nvme-cli", "Saúde e firmware de SSD NVMe"),
    _open("smartmontools", "smartmontools", "Saúde dos discos (SMART)"),
    _open("thermald", "thermald", "Controle térmico Intel"),
    _open("power-profiles-daemon", "Perfis de energia", "Desempenho ou economia"),
    _open("tlp", "TLP", "Economia de bateria"),
    _open("lm-sensors", "lm-sensors", "Temperatura e ventoinhas"),
    _open("fwupd", "fwupd", "Atualiza BIOS, SSD e docks"),
    _open("tpm2-tools", "Ferramentas TPM", "Chip de segurança"),
    _open("bolt", "bolt", "Autoriza aparelhos Thunderbolt",
          "aparelhos Thunderbolt não são autorizados sem o bolt"),
    _open("ddcutil", "ddcutil", "Brilho e ajustes do monitor"))}
RAZER = Package("openrazer-driver-dkms", "openrazer (DKMS)", "main", modules=("razerkbd", "razermouse"),
                dkms=True, license=(OPEN, "GPL"), note="Luzes e teclas de aparelhos Razer")

_BLUETOOTH_FIRMWARE = {"8087": "firmware-iwlwifi", "0bda": "firmware-realtek",
                       "0e8d": "firmware-mediatek", "0cf3": "firmware-atheros",
                       "0a5c": "firmware-brcm80211"}
_FINGERPRINT = ("138a", "27c6", "1c7a", "06cb", "147e")
_PRINTER = {"03f0": "hplip", "04f9": "printer-driver-brlaser", "04e8": "printer-driver-splix",
            "0924": "printer-driver-splix", "04b8": "printer-driver-escpr"}


def components_for(d, modules: list[str]) -> list[Package]:
    """Parte do suporte a um dispositivo (hardware.Device) que roda fora do kernel."""
    names: list[str] = []
    cls = d.dev_class.removeprefix("0x")
    text = d.name.lower()
    if d.bus == "pci" and cls.startswith("03"):
        if d.vendor_id == "8086":
            return [MESA, *INTEL_VA]
        return [MESA] if {"amdgpu", "radeon", "nouveau"} & set(modules) else []
    if d.bus == "monitor":
        names = ["ddcutil"]
    elif d.bus == "battery":
        names = ["power-profiles-daemon", "tlp"]
    elif d.bus == "tpm":
        names = ["tpm2-tools"]
    elif d.bus == "disk":
        names = ["nvme-cli", "smartmontools"] if "nvme" in d.address else ["smartmontools"]
    elif d.address == "Processador":
        names = (["thermald"] if d.extra.get("Fabricante") == "GenuineIntel" else []) \
            + ["power-profiles-daemon", "lm-sensors"]
    elif d.address == "Placa-mãe":
        names = ["fwupd", "lm-sensors"]
    elif d.bus == "pci" and cls.startswith("0280"):
        names = ["wireless-regdb", "wpasupplicant"]
    elif d.bus == "pci" and cls.startswith("0c0340") or d.bus == "thunderbolt":
        names = ["bolt"]
    elif d.category == "Áudio":
        names = ["pipewire-audio", "alsa-ucm-conf"]
    elif d.bus == "usb":
        kinds = d.classes
        if "bluetooth" in text or "btusb" in modules:
            names.append("bluez")
        if {"qmi_wwan", "cdc_mbim", "option"} & set(modules):
            names.append("modemmanager")
        if "07" in kinds:
            names += ["cups", _PRINTER.get(d.vendor_id, "printer-driver-gutenprint"), "ipp-usb",
                      "sane-airscan"]
        if "fingerprint" in text or d.vendor_id in _FINGERPRINT and kinds <= {"ff"}:
            names.append("fprintd")
        if "0b" in kinds:
            names.append("pcscd")
        if "0e" in kinds:
            names.append("v4l-utils")
        if "03" in kinds:
            names += {"046d": ["solaar", "ratbagd"], "1038": ["ratbagd"], "1532": ["ratbagd"],
                      "056a": ["libwacom-bin"]}.get(d.vendor_id, [])
        if re.search("gamepad|controller|joystick|xbox|dualsense|dualshock", text):
            names.append("steam-devices")
    return [SUPPORT[n] for n in names]


def drivers_for(vendor: str, device: str, dev_class: str,
                modules: list[str] = (), bus: str = "pci") -> list[Package]:
    """Pacotes de driver do Debian que atendem um dispositivo PCI ou USB."""
    if bus != "pci":
        return [RAZER] if bus == "usb" and vendor == "1532" else []
    cls = dev_class.removeprefix("0x")[:2]
    if vendor == "10de" and cls == "03" and device in NVIDIA_IDS:
        # O módulo aberto só atende Turing (IDs a partir de 1e00) em diante.
        return [NVIDIA, NVIDIA_OPEN] if int(device, 16) >= 0x1E00 else [NVIDIA]
    if vendor == "1002" and cls == "03" and "amdgpu" in modules:
        return [AMD_DKMS]
    if vendor == "10ec" and device in ("8168", "8161"):
        return [R8168]
    if vendor == "10ec" and device in ("8125", "8162", "3000"):
        return [R8125]
    if vendor == "14e4" and cls == "02" and device in BROADCOM_STA:
        return [BROADCOM]
    return []


_FIRMWARE = {
    "firmware-iwlwifi": "iwlwifi",
    "firmware-realtek": "r8169 r8152 rtl8xxxu rtl8192ce rtl8192cu rtl8192se rtl8723be "
                        "rtl8821ae rtw88 rtw89 btrtl",
    "firmware-amd-graphics": "amdgpu radeon",
    "firmware-intel-graphics": "i915 xe",
    "firmware-nvidia-graphics": "nouveau",
    "firmware-mediatek": "mt7601u mt76 mt7615e mt7915e mt7921e mt7921u mt7925e btmtk",
    "firmware-atheros": "ath10k_pci ath11k_pci ath12k ath6kl_sdio ar5523 ath3k",
    "firmware-brcm80211": "brcmfmac brcmsmac",
    "firmware-bnx2": "bnx2",
    "firmware-bnx2x": "bnx2x",
    "firmware-libertas": "libertas mwifiex mwl8k",
    "firmware-qlogic": "qla2xxx qed",
    "firmware-sof-signed": "snd_sof",
}


def firmware_license(name: str) -> tuple[str, str]:
    return (OPEN, "") if name in ("wireless-regdb", "firmware-ath9k-htc") \
        else (CLOSED, "binário do fabricante")


def _firmware_package(name: str, modules: tuple[str, ...] = ()) -> Package:
    license_ = firmware_license(name)
    return Package(name, name, "main" if license_[0] == OPEN else "non-free-firmware", "firmware",
                   modules, reboot=True, license=license_)


def firmware_for(modules: list[str], modinfo: dict | None = None,
                 bluetooth_vendor: str = "") -> list[Package]:
    """Firmware do Debian usado pelos módulos dados.

    Junta a lista abaixo com os arquivos que cada módulo declara no modinfo, o que
    cobre qualquer tipo de hardware.
    """
    found: dict[str, tuple[str, ...]] = {}
    for pkg, names in _FIRMWARE.items():
        prefixes = names.split()
        used = [m for m in modules if any(
            m == p or m.startswith(p + "_") or (p in ("mt76", "rtw88", "rtw89") and m.startswith(p))
            for p in prefixes)]
        if used:
            found[pkg] = tuple(used)
    for m in modules:
        if m.startswith("nvidia"):       # o driver proprietário traz o próprio firmware
            continue
        for path in (modinfo or {}).get(m, {}).get("firmware", []):
            if name := firmware_package(path):
                found.setdefault(name, (m,))
    if name := _BLUETOOTH_FIRMWARE.get(bluetooth_vendor):
        found.setdefault(name, ("btusb",))
    return [_firmware_package(n, mods) for n, mods in found.items()]


def microcode_for(vendor: str) -> list[Package]:
    name = {"GenuineIntel": "intel-microcode", "AuthenticAMD": "amd64-microcode"}.get(vendor)
    if not name:
        return []
    return [Package(name, name, "non-free-firmware", "firmware", reboot=True,
                    license=(CLOSED, "binário do fabricante"))]


KERNEL = ("linux-image-amd64", "linux-headers-amd64")
ALL = {p.name: p for p in (NVIDIA, NVIDIA_OPEN, AMD_DKMS, R8168, R8125, BROADCOM, RAZER, MESA, *INTEL_VA,
                           *SUPPORT.values())}
# Tudo o que a interface consulta no APT.
NAMES = {*ALL, *KERNEL, NVIDIA_535, *_FIRMWARE, "intel-microcode", "amd64-microcode",
         *(x for p in ALL.values() for x in p.extra)}


# Início do caminho em /lib/firmware -> pacote, conferido no índice do Debian 13.
# Vale o prefixo mais longo.
_FIRMWARE_FILES = {
    "regulatory.db": "wireless-regdb",
    "iwlwifi": "firmware-iwlwifi", "intel/ibt": "firmware-iwlwifi",
    "intel/fw_sst": "firmware-intel-sound", "intel/IntcSST": "firmware-intel-sound",
    "rtl_nic/": "firmware-realtek", "rtl_bt/": "firmware-realtek", "rtlwifi/": "firmware-realtek",
    "rtw88/": "firmware-realtek", "rtw89/": "firmware-realtek",
    "amdgpu/": "firmware-amd-graphics", "radeon/": "firmware-amd-graphics",
    "amdnpu/": "firmware-amd-graphics",
    "i915/": "firmware-intel-graphics", "xe/": "firmware-intel-graphics",
    "intel/ipu": "firmware-intel-graphics", "intel/vsc": "firmware-intel-graphics",
    "intel/ice": "firmware-intel-misc", "intel/vpu": "firmware-intel-misc",
    "intel/ish": "firmware-intel-misc", "qat_": "firmware-intel-misc",
    "intel/sof": "firmware-sof-signed", "intel/avs": "firmware-intel-sound",
    "intel/catpt": "firmware-intel-sound", "intel/dsp_fw": "firmware-intel-sound",
    "nvidia/": "firmware-nvidia-graphics", "nvidia/tegra": "firmware-misc-nonfree",
    "mediatek/": "firmware-mediatek", "mt76": "firmware-mediatek",
    "ath10k/": "firmware-atheros", "ath11k/": "firmware-atheros", "ath12k/": "firmware-atheros",
    "ath6k/": "firmware-atheros", "ar3k/": "firmware-atheros", "qca/": "firmware-atheros",
    "ath9k_htc/": "firmware-ath9k-htc",
    "brcm/": "firmware-brcm80211", "cypress/": "firmware-brcm80211",
    "bnx2/": "firmware-bnx2", "bnx2x/": "firmware-bnx2x", "cirrus/": "firmware-cirrus",
    "mrvl/": "firmware-libertas", "libertas/": "firmware-libertas", "mwl8k/": "firmware-libertas",
    "qed/": "firmware-qlogic", "ql2": "firmware-qlogic",
    "ti-connectivity/": "firmware-ti-connectivity", "TAS": "firmware-misc-nonfree",
    "ti/tas": "firmware-misc-nonfree", "tigon/": "firmware-misc-nonfree",
    "cxgb4/": "firmware-misc-nonfree", "nxp/": "firmware-misc-nonfree",
}


def firmware_package(path: str) -> str:
    """Pacote do Debian que traz um arquivo de /lib/firmware, ou ''."""
    found = max((x for x in _FIRMWARE_FILES if path.startswith(x)), key=len, default="")
    return _FIRMWARE_FILES.get(found, "")


NAMES |= set(_FIRMWARE_FILES.values())
