# SPDX-License-Identifier: LGPL-2.1-only
"""Monta as opções de driver de cada dispositivo."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from devmgr_core import catalog, licenses
from devmgr_core import vendor as vd

from .aptinfo import AptInfo, PkgInfo
from .hardware import Device
from .ubuntudrivers import Driver

# Classes PCI que funcionam sem um driver próprio (pontes, memória, sistema).
PASSIVE = ("05", "06", "08", "0b", "11", "0c80", "ff")


GROUPS = {"module": "Driver do kernel", "package": "Driver do kernel",
          "component": "Programas de apoio", "firmware": "Firmware e microcódigo"}


@dataclass
class Version:
    """Uma versão que a pessoa pode escolher para uma opção."""
    label: str
    version: str = ""               # versão exata no APT, quando conhecida
    release: str = ""               # suite de onde tirar também as dependências
    packages: list[str] = field(default_factory=list)
    components: list[str] = field(default_factory=list)    # a ativar antes
    vendor: str = ""                # repositório de fabricante a ativar antes
    vendor_version: str = ""
    branch: str = ""                # série; a versão exata sai do repositório
    active: bool = False            # é a que está em uso ou instalada
    pending: bool = False           # instalada, mas só vale após reiniciar


@dataclass
class Option:
    key: str
    title: str
    source: str
    kind: str                       # "module", "package", "component" ou "firmware"
    module: str = ""                # para "module"
    packages: list[str] = field(default_factory=list)
    components: list[str] = field(default_factory=list)   # precisam ser ativados
    remove: list[str] = field(default_factory=list)       # pacotes a remover antes
    current: bool = False
    installed: bool = False
    recommended: bool = False
    dkms: bool = False
    unsigned: bool = False          # o Secure Boot recusaria
    key_pending: bool = False       # assinado, mas a chave não foi registrada
    reboot: bool = False
    pending: bool = False           # pacote instalado, começa a valer no próximo boot
    license: tuple[str, str] = (licenses.UNKNOWN, "")
    note: str = ""
    need: str = ""                  # por que instalar; usado nas sugestões
    versions: list[Version] = field(default_factory=list)

    @property
    def badge(self) -> tuple[str, str]:
        """(texto, estilo) da linha de estado do cartão."""
        if self.current:
            return "Atual", "good"
        if self.kind in ("firmware", "component") and self.installed:
            return "Instalado", "good"
        if self.unsigned:
            return "Chave MOK não registrada" if self.key_pending else "Não assinado", "warn"
        if self.pending:
            return "Ativo ao reiniciar", "accent"
        if self.recommended:
            return "Recomendado", "accent"
        if self.components:
            return f"Requer {self.components[0]}", "dim"
        return "Disponível", "dim"


def needs_no_driver(d: Device) -> bool:
    if d.bus not in ("pci", "usb", "sdio"):
        return True
    cls = d.dev_class.removeprefix("0x")
    return d.bus == "pci" and not d.candidates and cls.startswith(PASSIVE)


def status(d: Device) -> tuple[str, str]:
    if d.disabled:
        return "Desativado", "bad"
    if d.driver:
        return f"Em uso: {d.driver}", "good"
    return ("Não requer driver", "dim") if needs_no_driver(d) else ("Sem driver", "bad")


def _module_option(d: Device, module: str, info: dict, git: dict[str, dict],
                   secure_boot: bool, mok: bool, debian: bool = True) -> Option:
    path = info.get("filename", [""])[0]
    version = info.get("version", [""])[0]
    external = "/updates/" in path or "/extra/" in path
    signed = bool(info.get("signer") or info.get("sig_id"))
    if external:
        origin = git.get(module)
        if origin:
            source = f"{host(origin['url'])} · commit {origin['commit'][:7]}"
        else:
            source = "DKMS" + (f" · v{version}" if version else "")
    else:
        source = "Kernel do Debian" if debian else "Kernel do sistema"
    license_ = licenses.of_module(info.get("license", []))
    if module.startswith("nvidia") and license_[0] == licenses.OPEN:
        license_ = catalog.NVIDIA_OPEN.license
    return Option(f"module:{module}", module + (" (DKMS)" if external else ""), source, "module",
                  module=module, current=module == d.module, installed=True, dkms=external,
                  unsigned=external and secure_boot and not (signed and mok),
                  key_pending=external and secure_boot and signed and not mok,
                  reboot=d.category == "Vídeo" and bool(d.driver), license=license_)


def _apt_versions(pkg: catalog.Package, apt: AptInfo) -> list[Version]:
    """Versões do Debian (estável, backports) para um pacote do catálogo."""
    info = apt.packages.get(pkg.name)
    missing = [c for c in pkg.components if c not in apt.components]
    if not apt.debian and not (info and info.versions):
        return []       # nas derivadas, só o que o repositório delas tem
    if not info or not info.versions:
        label = f"Debian 13 (ativa {', '.join(missing)})" if missing else "Debian 13"
        return [] if pkg.vendor in ("amd", "nvidia-open") else [Version(label, "", "", pkg.install, missing)]
    names = pkg.install
    if pkg is catalog.MESA:
        # Todas as partes instaladas do Mesa precisam ter a mesma versão.
        names = list(dict.fromkeys([*pkg.install, *apt.mesa]))
    return [Version(f"{upstream(x.version)} · {x.origin}", x.version, x.release, names,
                    [] if x.version == info.installed else missing,
                    active=x.version == info.installed)
            for x in info.versions if x.origin in ("Debian 13", "backports", "instalada")
            and ((pkg.name, x.version) not in catalog.BROKEN or x.version == info.installed)]


def _amd_build(release: str) -> str:
    """31.70.1 aparece como 31700100 na versão do pacote."""
    major, minor, patch = (release.split(".") + ["0"])[:3]
    return f"{major}{int(minor):02}{int(patch):02}00"


def _vendor_versions(pkg: catalog.Package, apt: AptInfo) -> list[Version]:
    if not getattr(apt, "debian", True):     # fabricantes: repositórios só conferidos no Debian
        return []
    if pkg.vendor == "amd":
        info = apt.packages.get(pkg.name)
        installed = bool(info and info.installed)
        return [Version(f"{x} · AMD", "", "", [pkg.name, "amdgpu-dkms-firmware"], [], "amd", x,
                        active=installed and _amd_build(x) in info.installed)
                for x in vd.VENDORS["amd"].versions]
    if not pkg.vendor:
        return []
    is_open = pkg.vendor == "nvidia-open"
    names = ["nvidia-open", "nvidia-driver", "nvidia-kernel-open-dkms"] if is_open \
        else ["nvidia-driver", "nvidia-kernel-dkms"]
    probe = apt.packages.get("nvidia-driver", PkgInfo(""))
    out = []
    for branch in vd.NVIDIA_OPEN_BRANCHES if is_open else vd.NVIDIA_CLOSED_BRANCHES:
        exact = next((x.version for x in probe.versions if x.origin == "NVIDIA"
                      and x.version.startswith(branch + ".")), "")
        kernel_pkg = apt.packages.get("nvidia-kernel-open-dkms" if is_open else "nvidia-kernel-dkms")
        active = bool(probe.installed.startswith(branch + ".")
                      and kernel_pkg and kernel_pkg.installed)
        out.append(Version(f"{upstream(exact) if exact else branch} · NVIDIA", exact,
                           "o=NVIDIA", names,
                           [c for c in ("contrib",) if c not in apt.components],
                           "nvidia", "", branch, active))
    return out


def versions_for(pkg: catalog.Package, apt: AptInfo) -> list[Version]:
    out = _apt_versions(pkg, apt)
    if pkg is catalog.NVIDIA:
        old = apt.packages.get(catalog.NVIDIA_535)
        for x in old.versions if old else []:
            out.append(Version(f"{upstream(x.version)} · {x.origin}", x.version, x.release,
                               [catalog.NVIDIA_535, "nvidia-tesla-535-kernel-dkms"],
                               active=x.version == old.installed))
    return out + _vendor_versions(pkg, apt)


def kernel_versions(apt: AptInfo, running: str) -> list[Version]:
    """Os drivers abertos vêm no kernel: outra versão do driver é outro kernel."""
    out = [Version(f"Kernel {running} · em uso", active=True)]
    info = apt.packages.get("linux-image-amd64")
    seen = set()
    for x in info.versions if info else []:
        number = upstream(x.version)
        if number == running or x.origin not in ("Debian 13", "backports"):
            continue
        installed = x.version == info.installed
        if x.origin in seen and not installed:      # só o mais novo de cada origem
            continue
        seen.add(x.origin)
        # Um kernel mais antigo que o atual não troca nada: o boot usa o mais novo.
        if x.origin == "Debian 13" and not installed and _older(number, running):
            continue
        headers = apt.packages.get("linux-headers-amd64")
        names = ["linux-image-amd64"]
        if headers and headers.installed:
            names.append("linux-headers-amd64")
        out.append(Version(f"Kernel {number} · {x.origin}", x.version, x.release, names,
                           pending=installed))
    return out


def _older(a: str, b: str) -> bool:
    def key(text: str) -> list[int]:
        return [int(n) for n in re.findall(r"\d+", text)]
    return key(a) < key(b)


def host(url: str) -> str:
    return {"github.com": "GitHub", "gitlab.com": "GitLab",
            "codeberg.org": "Codeberg"}.get(url.split("/")[2], url.split("/")[2])


def build(d: Device, modinfo: dict, apt: AptInfo, git: dict[str, dict],
          secure_boot: bool, mok: bool = False, running: str = "",
          indicated: list[Driver] = ()) -> list[Option]:
    modules = list(d.candidates)
    if d.module and d.module not in modules:
        modules.insert(0, d.module)
    if d.bus not in ("pci", "usb"):
        modules = [m for m in modules if m == d.module]     # nestes, o kernel não aceita troca
    # O mesmo arquivo pode ter dois nomes (nvidia e nvidia_current): fica o atual.
    files: dict[str, str] = {}
    for m in modules:
        if m in modinfo:
            path = modinfo[m]["filename"][0]
            if path not in files or m == d.module:
                files[path] = m
    modules = [m for m in modules if m not in modinfo or m in files.values()]
    options = [_module_option(d, m, modinfo[m], git, secure_boot, mok, apt.debian)
               for m in modules if m in modinfo]
    if d.driver and d.module not in modinfo and d.bus in ("pci", "usb"):
        options.insert(0, Option(f"builtin:{d.driver}", d.driver, "Embutido no kernel", "module",
                                 current=True, installed=True, license=(licenses.OPEN, "GPL")))

    packages = catalog.drivers_for(d.vendor_id, d.device_id, d.dev_class, modules, d.bus)
    current_pkg = None
    for pkg in packages:
        info = apt.packages.get(pkg.name)
        installed = bool(info and info.installed)
        versions = versions_for(pkg, apt)
        if pkg is catalog.NVIDIA:
            # O metapacote é comum às duas variantes; quem manda é o módulo.
            other = [apt.packages.get(n) for n in ("nvidia-open-kernel-dkms",
                                                   "nvidia-kernel-open-dkms")]
            old = apt.packages.get(catalog.NVIDIA_535)
            installed = (installed and not any(x and x.installed for x in other)
                         or bool(old and old.installed))
        elif pkg is catalog.NVIDIA_OPEN:
            extra = apt.packages.get("nvidia-kernel-open-dkms")
            installed = installed or bool(extra and extra.installed)
        if not installed:
            for x in versions:
                x.active = False
        elif not any(x.module in pkg.modules and (x.dkms or not pkg.dkms) for x in options):
            # Instalado sem módulo visível (compilação pendente ou outro kernel).
            installed = False
        if installed:
            # O módulo já aparece acima; o cartão dele passa a citar o pacote.
            for o in options:
                if o.module in pkg.modules and o.dkms:
                    active = next((x for x in versions if x.active), None)
                    o.title = pkg.title
                    o.source = f"APT · {active.label}" if active else "APT"
                    o.license, o.note, o.versions = pkg.license, pkg.note, versions
                    o.recommended = pkg is catalog.NVIDIA
                    o.pending = pkg.reboot and not o.current
                    if o.current:
                        current_pkg = pkg
            continue
        if not versions:
            continue
        version = f" · v{upstream(info.candidate)}" if info and info.candidate else ""
        origin = "Repositório da AMD" if pkg.vendor == "amd" else \
            "Repositório da NVIDIA" if versions[0].vendor else f"APT · {pkg.component}{version}"
        options.append(Option(
            f"package:{pkg.name}", pkg.title, origin, "package",
            packages=pkg.install, dkms=pkg.dkms, reboot=pkg.reboot,
            license=pkg.license, note=pkg.note, versions=versions,
            components=versions[0].components,
            recommended=pkg is catalog.NVIDIA or (pkg is catalog.BROADCOM and not d.driver)))
    known = {p.name for p in packages}
    for name, aliases in apt.modalias.items():
        if d.modalias in aliases and name not in known and not apt.packages[name].installed:
            options.append(Option(f"package:{name}", name,
                                  f"Repositório extra · v{upstream(apt.packages[name].candidate)}",
                                  "package", packages=[name], dkms=name.endswith("-dkms"),
                                  versions=[Version(f"{upstream(x.version)} · {x.origin}", x.version,
                                                    x.release, [name])
                                            for x in apt.packages[name].versions]))
    options += _indicated(d, indicated, apt, {x.key for x in options})
    if any(x.current and x.kind == "package" and x.title.startswith("nvidia-") for x in options):
        for x in options:
            if x.kind == "module" and not x.current and not x.dkms:
                x.remove, x.reboot = sorted(set(apt.nvidia)), True
    if current_pkg and current_pkg.reboot:
        # Sair do nvidia ou do wl exige remover o pacote, que bloqueia os demais.
        for o in options:
            if o.kind == "module" and not o.current and not o.dkms:
                # O nvidia-driver é só um metapacote; o módulo e o bloqueio do nouveau
                # estão em outros pacotes da mesma origem.
                nvidia = current_pkg.name.startswith("nvidia")
                o.remove = sorted(set(apt.nvidia)) if nvidia else [current_pkg.name]
                o.reboot = True
    if current_pkg is catalog.AMD_DKMS:
        # O módulo da AMD tem o mesmo nome e esconde o do kernel.
        options.append(Option("module:amdgpu:kernel", "amdgpu", "Kernel do Debian", "module",
                              "amdgpu", installed=True, reboot=True, license=(licenses.OPEN, "GPL e MIT"),
                              remove=[current_pkg.name, "amdgpu-dkms-firmware"]))

    kernel = kernel_versions(apt, running) if running else []
    for o in options:
        if o.kind == "module" and not o.dkms:
            o.versions = [Version(x.label, x.version, x.release, x.packages,
                                  active=x.active and o.current, pending=x.pending) for x in kernel]
    if {"i915", "xe"} <= {o.module for o in options}:
        for o in options:
            if o.module == "xe" and not o.current:
                o.note = "Driver novo da Intel; experimental nesta placa"

    others = catalog.components_for(d, modules)
    others += catalog.microcode_for(d.extra.get("Fabricante", "")) if d.address == "Processador" \
        else catalog.firmware_for([m for m in modules if m in modinfo], modinfo,
                                  d.vendor_id if "btusb" in modules else "")
    for pkg in others:
        info = apt.packages.get(pkg.name)
        installed = bool(info and info.installed)
        version = upstream(info.installed or info.candidate) if info else ""
        label = pkg.note if pkg.kind == "component" else "Firmware"
        versions = versions_for(pkg, apt)
        options.append(Option(
            f"{pkg.kind}:{pkg.name}", pkg.title, label + (f" · v{version}" if version else ""),
            pkg.kind, packages=pkg.install, installed=installed, reboot=pkg.reboot,
            license=pkg.license, versions=versions, need=pkg.need,
            components=[] if installed else [c for c in pkg.components if c not in apt.components]))

    if not any(o.recommended for o in options):
        # Sem um pacote preferido, o driver mantido pelo kernel é a recomendação.
        mods = [o for o in options if o.kind == "module"]
        if mods and not any(o.current for o in options):
            mods[0].recommended = True
    return options


def _indicated(d: Device, drivers: list[Driver], apt: AptInfo, known: set[str]) -> list[Option]:
    """Os pacotes que o ubuntu-drivers indica para este dispositivo."""
    out = []
    for drv in sorted(drivers, key=lambda x: (not x.recommended, x.package)):
        key = f"package:{drv.package}"
        info = apt.packages.get(drv.package)
        if not info or key in known:
            continue
        installed = bool(info.installed)
        # As variantes para servidor só confundem num computador de mesa.
        if "-server" in drv.package and not (installed or drv.recommended):
            continue
        versions = [Version(f"{upstream(x.version)} · {x.origin}", x.version, x.release,
                            [drv.package], active=x.version == info.installed)
                    for x in info.versions]
        if not versions:
            continue
        nvidia = drv.package.startswith("nvidia-driver-")
        current = installed and (nvidia and d.driver == "nvidia"
                                 or drv.package == "bcmwl-kernel-source" and d.driver == "wl")
        license_ = (catalog.NVIDIA_OPEN.license if nvidia and drv.package.endswith("-open")
                    else catalog.NVIDIA.license if nvidia
                    else (licenses.OPEN if drv.free else licenses.CLOSED, "pacote da distribuição"))
        out.append(Option(key, drv.package, "Indicado pelo ubuntu-drivers", "package",
                          packages=[drv.package], installed=installed, current=current,
                          recommended=drv.recommended, dkms=drv.package.endswith("-dkms"),
                          reboot=True, pending=installed and not current,
                          license=license_, versions=versions))
    return out


def upstream(version: str) -> str:
    """'1:550.163.01-2' vira '550.163.01'."""
    return re.sub(r"~deb\d+u\d+$", "", version.split(":", 1)[-1]).rsplit("-", 1)[0]
