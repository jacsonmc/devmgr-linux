# SPDX-License-Identifier: LGPL-2.1-only
"""Junta hardware, APT, DKMS e histórico em um estado para a janela."""
from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field

from gi.repository import GLib

from devmgr_core import catalog, distro, health, licenses

from . import advice, fwupd, ubuntudrivers, watch
from . import options as opt
from .aptinfo import AptInfo, Plan, Source, simulate
from .client import HelperClient
from .hardware import Device, list_all, modinfo, run

STATE = "/var/lib/devmgr"
RUN = "@comando"        # método que roda um comando sem o helper


@dataclass
class DkmsEntry:
    name: str
    version: str
    status: str
    origin: str = ""
    package: str = ""          # pacote APT dono, se houver
    signed: bool = True
    license: tuple[str, str] = (licenses.UNKNOWN, "")


@dataclass
class State:
    devices: list[Device] = field(default_factory=list)
    options: dict[str, list[opt.Option]] = field(default_factory=dict)   # por endereço
    modinfo: dict = field(default_factory=dict)
    history: list[dict] = field(default_factory=list)
    dkms: list[DkmsEntry] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)
    secure_boot: bool = False
    mok_enrolled: bool = False
    headers: bool = False
    backports: bool = False
    vendors: dict = field(default_factory=dict)      # fabricante -> versão ativa ou None
    helper: bool = False
    system: str = ""
    apt_error: str = ""
    firmware: list = field(default_factory=list)         # fwupd.Firmware
    fwupd: bool = False
    suggestions: list = field(default_factory=list)      # advice.Suggestion
    diagnostics: list = field(default_factory=list)      # advice.Diagnosis
    distro: distro.Distro = field(default_factory=lambda: distro.Distro("debian", "Debian"))
    disks: list = field(default_factory=list)            # health.parse_smart
    temperatures: list = field(default_factory=list)     # health.temperatures

    @property
    def last_change(self) -> dict | None:
        return next((e for e in reversed(self.history) if not e["undone"]), None)


def _json(path: str, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def secure_boot_active() -> bool:
    for path in glob.glob("/sys/firmware/efi/efivars/SecureBoot-*"):
        try:
            with open(path, "rb") as f:
                return f.read()[4:5] == b"\x01"
        except OSError:
            pass
    return False


def mok_enrolled() -> bool:
    cert = "/var/lib/dkms/mok.pub"
    return os.path.exists(cert) and "already enrolled" in run(["mokutil", "--test-key", cert])


def boot_time() -> float:
    try:
        with open("/proc/uptime") as f:
            return time.time() - float(f.read().split()[0])
    except (OSError, ValueError):
        return 0.0


def _system_label(found: distro.Distro) -> str:
    return f"{found.label} · kernel {os.uname().release.split('+')[0]}"


def _dkms_entries() -> list[DkmsEntry]:
    git = {e["name"]: e for e in (_json(x, {}) for x in glob.glob(f"{STATE}/dkms/*.json")) if e}
    out: dict[tuple[str, str], DkmsEntry] = {}
    kernel = os.uname().release
    for line in run(["dkms", "status"]).splitlines():
        m = re.match(r"([^/,]+)/([^,:]+)(?:, ([^,]+), [^:]+)?: (\w+)", line)
        if not m:
            continue
        name, version, kver, status = m.groups()
        entry = out.setdefault((name, version), DkmsEntry(name, version, "não compilado"))
        if kver == kernel and status == "installed":
            entry.status = "instalado"
        elif kver == kernel and entry.status != "instalado":
            entry.status = "compilado"
        origin = git.get(name)
        if origin and origin["version"] == version:
            entry.origin = f"{opt.host(origin['url'])} · commit {origin['commit'][:7]}"
        elif not entry.package:
            owner = run(["dpkg-query", "-S", f"/usr/src/{name}-{version}/dkms.conf"])
            entry.package = owner.split(":", 1)[0] if owner else ""
            entry.origin = f"APT · {entry.package}" if entry.package else "Instalado manualmente"
    for e in out.values():
        built = glob.glob(f"/var/lib/dkms/{e.name}/{e.version}/{kernel}/*/module/*.ko*")
        texts = [run(["modinfo", "-F", "license", x]).strip() for x in built]
        e.license = licenses.of_module(texts)
    return list(out.values())


def _git_modules() -> dict[str, dict]:
    """módulo -> origem, para os drivers importados."""
    out = {}
    for path in glob.glob(f"{STATE}/dkms/*.json"):
        meta = _json(path, None)
        if meta:
            built = glob.glob(f"/var/lib/dkms/{meta['name']}/{meta['version']}/*/*/module/*.ko*")
            for ko in built:
                out[os.path.basename(ko).split(".ko")[0].replace("-", "_")] = meta
    return out


def _run_command(command: list[str], on_progress, on_done) -> None:
    """Comando da própria pessoa (fwupdmgr), com a saída na janela."""
    lines = []
    try:
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, text=True, errors="replace")
        for raw in proc.stdout:
            line = re.sub(r"\x1b\[[\d;?]*\w", "", raw).strip().split("\r")[-1].strip()
            if line and (not lines or line != lines[-1]):
                lines.append(line)
                GLib.idle_add(lambda x=line: on_progress(x) and False)
        code = proc.wait()
    except OSError as e:
        code, lines = 1, [str(e)]
    text = lines[-1] if lines else ""
    if not code and re.search(r": \d+%$", text):       # barra de progresso do fwupdmgr
        text = "Concluído."
    GLib.idle_add(lambda: on_done(None, text or f"código {code}") if code
                  else on_done(text or "Concluído.", None))


class Backend:
    """Estado real do computador."""
    demo = False

    def __init__(self):
        self.client = HelperClient()

    def load(self) -> State:
        s = State(devices=list_all())
        modules = [m for d in s.devices for m in [*d.candidates, d.module] if m]
        s.modinfo = modinfo(modules)
        wanted = {*catalog.NAMES, "nvidia-kernel-dkms", "nvidia-kernel-open-dkms", "nvidia-open"}
        indicated = ubuntudrivers.detect(distro.detect())
        wanted |= {x.package for drivers in indicated.values() for x in drivers}
        apt = AptInfo(sorted(wanted), [d.modalias for d in s.devices if d.modalias])
        s.apt_error, s.backports, s.vendors = apt.error, apt.backports, apt.vendors
        s.secure_boot = secure_boot_active()
        s.mok_enrolled = s.secure_boot and mok_enrolled()
        s.headers = os.path.isdir(f"/lib/modules/{os.uname().release}/build")
        git = _git_modules()
        for d in s.devices:
            s.options[d.address] = opt.build(d, s.modinfo, apt, git, s.secure_boot,
                                             s.mok_enrolled, os.uname().release.split("+")[0],
                                             indicated.get(d.modalias, []))
        s.history = _json(f"{STATE}/history.json", [])
        s.dkms = _dkms_entries()
        s.sources = apt.sources() if not apt.error else []
        s.helper = self.client.available()
        s.distro = distro.detect()
        s.system = _system_label(s.distro)
        s.fwupd, s.firmware = fwupd.installed(), fwupd.load()
        facts = advice.gather(self.client)
        s.diagnostics = advice.assess(advice.diagnostics(s, facts), watch.load_repairs(),
                                      s.history, boot_time())
        s.disks = self.client.disk_health()
        s.temperatures = health.temperatures()
        s.suggestions = advice.advise(s, apt, facts) + advice.disk_suggestions(s.disks)
        return s

    def simulate(self, action: str, names: list[str], release: str = "",
                 version: str = "") -> Plan:
        return simulate(action, names, release, version)

    @staticmethod
    def from_origin(names: list[str], origin: str) -> list[str]:
        """'nome=versão' do repositório de um fabricante, que tem versões próprias."""
        packages = AptInfo(names, []).packages
        out = []
        for n in names:
            found = [x.version for x in packages[n].versions if x.origin == origin] \
                if n in packages else []
            if not found:
                raise RuntimeError(f"{n} não está no repositório.")
            out.append(f"{n}={found[0]}")
        return out

    @staticmethod
    def newest(package: str, branch: str) -> str:
        """Versão mais nova de uma série no repositório do fabricante."""
        info = AptInfo([package], []).packages.get(package)
        return next((x.version for x in info.versions if x.version.startswith(branch + ".")),
                    "") if info else ""

    def call(self, method: str, signature: str, args: tuple, on_progress, on_done) -> None:
        if method == RUN:
            threading.Thread(target=_run_command, args=(list(args), on_progress, on_done),
                             daemon=True).start()
            return
        self.client.call(method, signature, args, on_progress, on_done)

    @staticmethod
    def reboot() -> None:
        subprocess.Popen(["systemctl", "reboot"])
