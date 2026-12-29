# SPDX-License-Identifier: LGPL-2.1-only
"""Operações privilegiadas do helper. Só o serviço root usa este módulo.

Cada operação grava no histórico o necessário para ser desfeita.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from typing import Callable

from . import __version__, diagnose, distro, health, net, update
from . import validate as v
from . import vendor as vd

ROOT = ""            # os testes trocam por um diretório temporário
STATE = "/var/lib/devmgr"
APT = ["apt-get", "-y", "-o", "DPkg::Lock::Timeout=120", "-o", "Dpkg::Use-Pty=0",
       "-o", "Dpkg::Options::=--force-confold"]
DEB_URI = "http://deb.debian.org/debian"
DEB_SEC = "http://security.debian.org/debian-security"
DEB_KEY = "/usr/share/keyrings/debian-archive-keyring.gpg"

Log = Callable[[str], None]


def p(path: str) -> str:
    return ROOT + path


# ---------------------------------------------------------------- utilidades

def _oom_kills() -> int:
    """Quantos processos o kernel já encerrou por falta de memória."""
    m = re.search(r"^oom_kill (\d+)", read("/proc/vmstat") or "", re.M)
    return int(m[1]) if m else 0


def run(args: list[str], log: Log, check: bool = True, cwd: str | None = None) -> str:
    """Executa sem shell, repassando cada linha para a interface."""
    env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
           "LC_ALL": "C.UTF-8", "HOME": "/root", "DEBIAN_FRONTEND": "noninteractive",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
           "GIT_TERMINAL_PROMPT": "0"}
    log("$ " + " ".join(args))
    proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, errors="replace",
                            env=env, cwd=cwd)
    lines, killed = [], _oom_kills()
    for line in proc.stdout:
        lines.append(line)
        log(line.rstrip())
    if proc.wait() and check:
        if _oom_kills() > killed:
            raise RuntimeError("Faltou memória, provavelmente ao compilar o driver. Feche outros "
                               "programas ou aumente a memória de troca (swap) e tente de novo.")
        if m := re.search(r"Bad return status for module build on kernel: (\S+)", "".join(lines)):
            raise RuntimeError(f"Esta versão do driver não compila no kernel {m[1]}. "
                               "Escolha outra versão.")
        tail = " / ".join(x.strip() for x in lines[-4:] if x.strip())
        raise RuntimeError(f"'{os.path.basename(args[0])} {args[1] if len(args) > 1 else ''}' "
                           f"falhou: {tail or 'código ' + str(proc.returncode)}")
    return "".join(lines)


def read(path: str) -> str | None:
    try:
        with open(p(path)) as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def write(path: str, content: str | None) -> None:
    """Grava de forma atômica; None apaga."""
    full = p(path)
    if content is None:
        if os.path.lexists(full):
            os.unlink(full)
        return
    os.makedirs(os.path.dirname(full), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(full), prefix=".devmgr-")
    with os.fdopen(fd, "w") as f:
        f.write(content)
    os.chmod(tmp, 0o644)
    os.replace(tmp, full)


def sysfs_write(path: str, content: str) -> None:
    with open(p(path), "w") as f:
        f.write(content)


# ----------------------------------------------------------------- histórico

def history() -> list[dict]:
    try:
        return json.loads(read(f"{STATE}/history.json") or "[]")
    except ValueError:
        return []


def _save_history(items: list[dict]) -> None:
    write(f"{STATE}/history.json", json.dumps(items[-300:], ensure_ascii=False, indent=1))


def record(kind: str, summary: str, touches: list[str], undo: dict | None) -> str:
    items = history()
    entry = {"id": uuid.uuid4().hex[:12], "time": int(time.time()), "kind": kind,
             "summary": summary, "touches": touches, "undo": undo, "undone": False}
    _save_history(items + [entry])
    return entry["id"]


def blocking_entry(items: list[dict], entry: dict) -> dict | None:
    """Alteração mais nova, ainda ativa, que mexeu nas mesmas coisas."""
    later = items[items.index(entry) + 1:]
    for other in later:
        if not other["undone"] and set(other["touches"]) & set(entry["touches"]):
            return other
    return None


def undo(entry_id: str, log: Log) -> str:
    items = history()
    entry = next((e for e in items if e["id"] == entry_id), None)
    if not entry:
        raise ValueError("Alteração não encontrada no histórico.")
    if entry["undone"]:
        raise ValueError("Esta alteração já foi desfeita.")
    steps = entry.get("undo")
    if not steps:
        raise ValueError("Esta alteração não pode ser desfeita automaticamente.")
    if other := blocking_entry(items, entry):
        raise ValueError(f"Desfaça antes a alteração mais recente: {other['summary']}")

    if "remove_packages" in steps:
        pkgs = [x for x in steps["remove_packages"] if _installed(x)]
        if pkgs:
            _remove_packages(pkgs, pkgs, log)
    if "apt" in steps:
        _apt_restore(steps["apt"], log)
    if "install_packages" in steps:
        _apt_install(steps["install_packages"], log)
    if "dkms_remove" in steps:
        _dkms_remove(*steps["dkms_remove"], log)
    if "dkms_install" in steps:
        url, commit, modules, *folder = steps["dkms_install"]
        _dkms_install(url, commit, modules, log, *folder)
    for path, content in steps.get("files", {}).items():
        write(path, content)
    if steps.get("udev"):
        run(["udevadm", "control", "--reload"], log, check=False)
    if "device_enabled" in steps:
        _undo_device(*steps["device_enabled"])
    if "bind" in steps:
        bus, address, driver = steps["bind"]
        if driver:
            _switch(bus, address, driver, log)
        elif current_driver(bus, address):
            sysfs_write(f"/sys/bus/{bus}/devices/{address}/driver/unbind", address)
        if bus == "pci" and not steps.get("files", {}).get(_rule(address)):
            sysfs_write(f"/sys/bus/pci/devices/{address}/driver_override", "\n")
    if steps.get("initramfs"):
        _initramfs(log)
    if steps.get("apt_update"):
        run([*APT, "update"], log, check=False)

    items = history()
    for e in items:
        if e["id"] == entry_id:
            e["undone"] = True
    _save_history(items)
    return f"Desfeito: {entry['summary']}"


# --------------------------------------------------------- troca de driver

def _rule(address: str) -> str:
    return f"/etc/udev/rules.d/60-devmgr-{address.replace(':', '-')}.rules"


def _load(address: str) -> str:
    return f"/etc/modules-load.d/devmgr-{address.replace(':', '-')}.conf"


def _select(address: str) -> str:
    return f"/etc/modprobe.d/devmgr-select-{address.replace(':', '-')}.conf"


def _block(module: str) -> str:
    return f"/etc/modprobe.d/devmgr-blacklist-{module.replace('-', '_')}.conf"


def _gpu_options(address: str, old: str, new: str) -> str | None:
    """Parâmetros que passam uma GPU de um driver do kernel para outro.

    amdgpu/radeon dividem as placas GCN 1 e 2; i915/xe dividem as Intel recentes.
    Nesses pares basta o parâmetro, sem bloquear o módulo para outras placas.
    """
    if {old, new} == {"radeon", "amdgpu"}:
        amd = int(new == "amdgpu")
        return (f"options radeon si_support={1 - amd} cik_support={1 - amd}\n"
                f"options amdgpu si_support={amd} cik_support={amd}\n")
    if {old, new} == {"i915", "xe"}:
        device = (read(f"/sys/bus/pci/devices/{address}/device") or "").strip().removeprefix("0x")
        if not re.fullmatch(r"[0-9a-f]{4}", device):
            raise RuntimeError("Não consegui ler o ID do dispositivo.")
        for path in glob.glob(p("/etc/modprobe.d/devmgr-select-*.conf")):
            path = path.removeprefix(ROOT)
            if path != _select(address) and "force_probe" in (read(path) or ""):
                raise RuntimeError("Outra placa já usa esta escolha. Desfaça a dela antes.")
        return f"options {old} force_probe=!{device}\noptions {new} force_probe={device}\n"
    return None


def _shares_module(address: str, module: str) -> bool:
    """Outro dispositivo PCI usa o mesmo módulo?"""
    for name in driver_names("pci", module):
        for dev in glob.glob(p(f"/sys/bus/pci/drivers/{name}/*:*")):
            if os.path.basename(dev) != address:
                return True
    return False


def _initramfs(log: Log) -> None:
    if ROOT:
        return
    if shutil.which("update-initramfs", path="/usr/sbin:/usr/bin"):
        run(["update-initramfs", "-u"], log)


def _link_name(path: str) -> str | None:
    full = p(path)
    return os.path.basename(os.readlink(full)) if os.path.islink(full) else None


def current_driver(bus: str, address: str) -> str | None:
    return _link_name(f"/sys/bus/{bus}/devices/{address}/driver")


def driver_names(bus: str, module: str) -> list[str]:
    """O nome do driver pode diferir do módulo (xhci_pci registra xhci_hcd)."""
    folder = p(f"/sys/module/{module.replace('-', '_')}/drivers")
    try:
        return sorted(x.split(":", 1)[1] for x in os.listdir(folder) if x.startswith(bus + ":"))
    except OSError:
        return []


def _disk_paths() -> list[str]:
    """Caminhos no sysfs de todo disco montado, em swap, em RAID, LVM ou btrfs."""
    sources = set()
    for line in (read("/proc/self/mountinfo") or "").splitlines():
        tail = line.split(" - ", 1)[-1].split()
        if len(tail) > 1 and tail[1].startswith("/dev/"):
            sources.add(tail[1])
    for line in (read("/proc/swaps") or "").splitlines()[1:]:
        if line.startswith("/dev/"):
            sources.add(line.split()[0])
    todo = [f"/sys/class/block/{os.path.basename(os.path.realpath(s))}" for s in sources]
    todo += [x.removeprefix(ROOT) for x in glob.glob(p("/sys/fs/btrfs/*/devices/*"))]
    seen: set[str] = set()
    while todo:
        real = os.path.realpath(p(todo.pop()))
        if real in seen:
            continue
        seen.add(real)
        # partição -> disco; dm/md -> discos de baixo
        for folder in (real, os.path.dirname(real)):
            slaves = os.path.join(folder, "slaves")
            if os.path.isdir(slaves):
                todo += [os.path.join(slaves, x).removeprefix(ROOT) for x in os.listdir(slaves)]
    return sorted(seen)


def device_in_use_by_disk(bus: str, address: str) -> bool:
    """Verdadeiro se algum disco em uso depende deste dispositivo."""
    real = os.path.realpath(p(f"/sys/bus/{bus}/devices/{address}"))
    disks = _disk_paths()
    if any(d.startswith(real + os.sep) for d in disks):
        return True
    cls = (read(f"/sys/bus/{bus}/devices/{address}/class") or "").strip()
    # NVMe multipath e ZFS escondem o controlador; na dúvida, protege.
    if cls.startswith("0x0108"):
        return any(os.path.basename(d).startswith("nvme") for d in disks)
    if cls.startswith("0x01"):
        return " - zfs " in (read("/proc/self/mountinfo") or "")
    return False


def _switch(bus: str, address: str, driver: str, log: Log) -> None:
    """Desliga o driver atual e liga o novo; se falhar, volta ao anterior."""
    dev = f"/sys/bus/{bus}/devices/{address}"
    old = current_driver(bus, address)
    if old == driver:
        return

    def attach(name: str) -> None:
        if bus == "pci":
            sysfs_write(f"{dev}/driver_override", name)
            sysfs_write("/sys/bus/pci/drivers_probe", address)
        else:
            sysfs_write(f"/sys/bus/usb/drivers/{name}/bind", address)

    error = ""
    if old:
        log(f"Desligando {old} de {address}")
        sysfs_write(f"{dev}/driver/unbind", address)
    log(f"Ligando {driver} em {address}")
    try:
        attach(driver)
    except OSError as e:
        error = f" ({e.strerror})"
    for _ in range(20):
        if current_driver(bus, address) == driver:
            return
        time.sleep(0.1)
    if bus == "pci":
        sysfs_write(f"{dev}/driver_override", "\n")
    if old:
        log(f"{driver} não aceitou o dispositivo; voltando para {old}")
        try:
            attach(old)
        except OSError:
            pass
        if bus == "pci":
            sysfs_write(f"{dev}/driver_override", "\n")
    back = current_driver(bus, address)
    raise RuntimeError(f"{driver} não aceitou o dispositivo{error}. "
                       f"Driver em uso agora: {back or 'nenhum'}.")


def reset_device(address: str, log: Log) -> str:
    """Desliga e religa o driver atual: recupera um aparelho travado sem reiniciar."""
    bus = "pci" if v.ok(v.RE_PCI, address) else "usb"
    if bus == "usb":
        v.need(v.RE_USB_IF, address, "Endereço")
    driver = current_driver(bus, address)
    if not driver:
        raise ValueError("O dispositivo está sem driver.")
    if (read(f"/sys/bus/{bus}/devices/{address}/class") or "").startswith("0x03"):
        raise ValueError("O driver de vídeo não pode ser reiniciado com o sistema em uso.")
    if device_in_use_by_disk(bus, address):
        raise ValueError("Há um disco em uso neste dispositivo. Reiniciá-lo derrubaria o sistema.")
    log(f"Desligando {driver} de {address}")
    sysfs_write(f"/sys/bus/{bus}/devices/{address}/driver/unbind", address)
    time.sleep(1)
    log(f"Ligando {driver} em {address}")
    try:
        sysfs_write(f"/sys/bus/{bus}/drivers/{driver}/bind", address)
    except OSError:
        if bus == "pci":
            sysfs_write("/sys/bus/pci/drivers_probe", address)
    for _ in range(50):
        if current_driver(bus, address) == driver:
            record("reset", f"driver {driver} reiniciado em {address}", [], None)
            return f"Driver {driver} reiniciado."
        time.sleep(0.1)
    raise RuntimeError(f"O driver {driver} não voltou. Reinicie o computador.")


def bind_driver(address: str, module: str, log: Log) -> str:
    bus = "pci" if v.ok(v.RE_PCI, address) else "usb"
    if bus == "usb":
        v.need(v.RE_USB_IF, address, "Endereço")
    v.need(v.RE_MOD, module, "Módulo")
    module = module.replace("-", "_")
    dev = f"/sys/bus/{bus}/devices/{address}"
    if not os.path.isdir(p(dev)):
        raise ValueError(f"Dispositivo {address} não encontrado.")
    if device_in_use_by_disk(bus, address):
        raise RuntimeError("Há um disco em uso neste dispositivo. A troca foi recusada "
                           "porque derrubaria o sistema.")
    old = current_driver(bus, address)
    old_module = _link_name(f"{dev}/driver/module")
    if old_module == module:
        raise ValueError(f"{module} já está em uso.")
    cls = (read(f"{dev}/class") or "").strip()

    if bus == "pci" and cls.startswith("0x03") and old:
        # Trocar o driver de vídeo com a tela ligada trava a sessão gráfica.
        if not old_module:
            raise RuntimeError(f"{old} faz parte do kernel e não pode ser bloqueado.")
        content = _gpu_options(address, old_module, module)
        if content is None:
            if _shares_module(address, old_module):
                raise RuntimeError(f"Outra placa também usa {old_module}, e bloqueá-lo "
                                   "deixaria essa placa sem driver.")
            content = f"blacklist {old_module}\n"
        paths = [_select(address), _block(module)]
        files = {x: read(x) for x in paths}
        write(_select(address), f"# Gerado pelo devmgr: {address} usa {module}\n"
                                + content)
        write(_block(module), None)
        try:
            _initramfs(log)
        except Exception:
            for path, content in files.items():
                write(path, content)
            raise
        record("driver", f"{address}: {old} → {module} (ao reiniciar)",
               [f"dev:{address}", *paths], {"files": files, "initramfs": True})
        return f"{module} será usado após reiniciar."

    run(["modprobe", module], log)
    names = driver_names(bus, module)
    if not names:
        raise RuntimeError(f"{module} não registra um driver {bus.upper()}.")
    undo_steps: dict = {"bind": [bus, address, old]}
    last = None
    for name in names:
        try:
            _switch(bus, address, name, log)
            break
        except RuntimeError as e:
            last = e
    else:
        raise last
    touches = [f"dev:{address}"]
    note = ""
    if bus == "pci":
        paths = [_rule(address), _load(address), _block(module)]
        undo_steps.update(files={x: read(x) for x in paths}, udev=True, initramfs=True)
        touches += paths
        write(_rule(address), "# Gerado pelo devmgr\n"
              f'ACTION=="add", SUBSYSTEM=="pci", KERNEL=="{address}", '
              f'ATTR{{driver_override}}="{name}"\n')
        write(_load(address), f"# Gerado pelo devmgr\n{module}\n")
        write(_block(module), None)
        record("driver", f"{address}: {old or 'sem driver'} → {name}", touches, undo_steps)
        run(["udevadm", "control", "--reload"], log, check=False)
        _initramfs(log)
    else:
        note = " Vale até reconectar o dispositivo ou reiniciar."
        record("driver", f"{address}: {old or 'sem driver'} → {name}", touches,
               undo_steps)
    return f"{address} agora usa {name}.{note}"


def _drop_stale_choices(log: Log) -> None:
    """Esquece escolhas cujo módulo foi desinstalado, para o padrão voltar no boot."""
    if ROOT:
        return
    for conf in glob.glob("/etc/modules-load.d/devmgr-*.conf"):
        module = next((x for x in (read(conf) or "").split("\n") if x and x[0] != "#"), "")
        if subprocess.run(["modinfo", module], capture_output=True).returncode == 0:
            continue
        tag = os.path.basename(conf)[len("devmgr-"):-len(".conf")]
        address = tag.replace("-", ":")
        log(f"{module} foi removido; {address} volta ao driver padrão ao reiniciar")
        write(_rule(address), None)
        write(conf, None)
        try:
            sysfs_write(f"/sys/bus/pci/devices/{address}/driver_override", "\n")
        except OSError:
            pass
        _initramfs(log)


def blacklist(module: str, log: Log) -> str:
    v.need(v.RE_MOD, module, "Módulo")
    path = _block(module)
    if read(path) is not None:
        raise ValueError(f"{module} já está bloqueado.")
    root_disks = _disk_paths()
    for bus in ("pci", "usb"):
        for name in driver_names(bus, module):
            for dev in glob.glob(p(f"/sys/bus/{bus}/drivers/{name}/*:*")):
                real = os.path.realpath(dev) + os.sep
                if any(d.startswith(real) for d in root_disks) or \
                        device_in_use_by_disk(bus, os.path.basename(dev)):
                    raise RuntimeError(f"{module} controla um disco em uso e não pode ser bloqueado.")
    write(path, f"# Gerado pelo devmgr\nblacklist {module}\n")
    record("blacklist", f"blacklist do módulo {module}", [path],
           {"files": {path: None}, "initramfs": True})
    _initramfs(log)
    return f"{module} bloqueado. Reinicie para aplicar."


def set_device_enabled(address: str, enabled: bool, log: Log) -> str:
    """Desliga ou religa um dispositivo PCI ou USB, também após reiniciar."""
    bus = "pci" if v.ok(v.RE_PCI, address) else "usb"
    if bus == "usb":
        v.need(v.RE_USB, address, "Endereço")
    dev = f"/sys/bus/{bus}/devices/{address}"
    if not os.path.isdir(p(dev)):
        raise ValueError(f"Dispositivo {address} não encontrado.")
    switch = f"{dev}/driver_override" if bus == "pci" else f"{dev}/authorized"
    now = (read(switch) or "").strip()
    is_off = now == (v.DISABLED if bus == "pci" else "0")
    if is_off != enabled:
        raise ValueError(f"{address} já está {'ativo' if enabled else 'desativado'}.")
    paths = [_rule(address)]
    files = {x: read(x) for x in paths}
    if enabled:
        write(_rule(address), None)
        run(["udevadm", "control", "--reload"], log, check=False)
        if bus == "pci":
            sysfs_write(switch, "\n")
            sysfs_write("/sys/bus/pci/drivers_probe", address)
        else:
            sysfs_write(switch, "1")
    else:
        cls = (read(f"{dev}/class") or "").strip()
        if device_in_use_by_disk(bus, address):
            raise RuntimeError("Há um disco em uso neste dispositivo. Desativá-lo derrubaria o sistema.")
        if bus == "pci" and cls.startswith(v.PROTECTED_PCI):
            raise RuntimeError("Vídeo e partes básicas da placa-mãe não podem ser desativados aqui.")
        if bus == "usb" and (read(f"{dev}/bDeviceClass") or "").strip() == "09":
            raise RuntimeError("Desativar um hub desligaria tudo o que está ligado nele.")
        if bus == "pci":
            # Se o dispositivo reaparecer com o computador ligado, o kernel dá um driver a
            # ele antes desta regra; por isso ela também o solta.
            rule = (f'ACTION=="add", SUBSYSTEM=="pci", KERNEL=="{address}", '
                    f'ATTR{{driver_override}}="{v.DISABLED}", '
                    f"RUN+=\"/bin/sh -c 'echo {address} > /sys/bus/pci/devices/{address}/driver/unbind'\"\n")
        else:
            ids = [(read(f"{dev}/{x}") or "").strip() for x in ("idVendor", "idProduct")]
            if not all(re.fullmatch(r"[0-9a-f]{4}", x) for x in ids):
                raise RuntimeError("Não consegui ler o ID do dispositivo.")
            # Porta e ID juntos: outro aparelho na mesma porta continua funcionando.
            rule = (f'ACTION=="add", SUBSYSTEM=="usb", KERNEL=="{address}", ATTR{{idVendor}}=="{ids[0]}", '
                    f'ATTR{{idProduct}}=="{ids[1]}", ATTR{{authorized}}="0"\n')
        write(_rule(address), "# Gerado pelo devmgr\n" + rule)
        run(["udevadm", "control", "--reload"], log, check=False)
        try:
            if bus == "pci":
                sysfs_write(switch, v.DISABLED)
                if current_driver(bus, address):
                    sysfs_write(f"{dev}/driver/unbind", address)
            else:
                sysfs_write(switch, "0")
        except OSError as e:
            for x, content in files.items():
                write(x, content)
            raise RuntimeError(f"O kernel recusou: {e.strerror}") from None
    if bus == "pci":
        _initramfs(log)
    word = "reativado" if enabled else "desativado"
    record("device", f"{address} {word}", [f"dev:{address}", *paths],
           {"device_enabled": [address, not enabled], "files": files, "udev": True,
            "initramfs": bus == "pci"})
    return f"{address} {word}."


def _undo_device(address: str, enabled: bool) -> None:
    bus = "pci" if v.ok(v.RE_PCI, address) else "usb"
    dev = f"/sys/bus/{bus}/devices/{address}"
    if not os.path.isdir(p(dev)):
        return                      # retirado: basta a regra
    if bus == "usb":
        sysfs_write(f"{dev}/authorized", "1" if enabled else "0")
        return
    rule = re.search(r'driver_override\}="([^"]+)"', read(_rule(address)) or "")
    sysfs_write(f"{dev}/driver_override", rule[1] if rule else "\n")
    if enabled:
        sysfs_write("/sys/bus/pci/drivers_probe", address)
    elif current_driver(bus, address):
        sysfs_write(f"{dev}/driver/unbind", address)


def _options(module: str) -> str:
    return f"/etc/modprobe.d/devmgr-options-{module.replace('-', '_')}.conf"


def set_module_options(module: str, options: list[str], log: Log) -> str:
    """Define os parâmetros de um módulo ('nome=valor'); lista vazia volta ao padrão."""
    v.need(v.RE_MOD, module, "Módulo")
    known = {x.split(":", 1)[0].strip() for x in
             run(["modinfo", "-p", module], lambda _l: None).splitlines()}
    for o in options:
        v.need(v.RE_PARAM, o, "Parâmetro")
        if o.split("=", 1)[0] not in known:
            raise ValueError(f"{module} não tem o parâmetro {o.split('=', 1)[0]}.")
    path = _options(module)
    old = read(path)
    text = f"# Gerado pelo devmgr\noptions {module} {' '.join(options)}\n" if options else None
    if text == old:
        raise ValueError("Os parâmetros já estão assim.")
    write(path, text)
    try:
        _initramfs(log)
    except Exception:
        write(path, old)
        raise
    record("options", f"parâmetros de {module}: {' '.join(options) or 'padrão'}", [path],
           {"files": {path: old}, "initramfs": True})
    return f"Parâmetros de {module} salvos. Reinicie para aplicar."


# -------------------------------------------------------------- pacotes APT

def _installed(package: str) -> bool:
    r = subprocess.run(["dpkg-query", "-W", "-f=${db:Status-Status}", package],
                       capture_output=True, text=True)
    return r.stdout.strip() == "installed"


def _apt_install(names: list[str], log: Log) -> None:
    run([*APT, "--no-remove", "install", "--", *names], log)


def _version_of(package: str) -> str:
    r = subprocess.run(["dpkg-query", "-W", "-f=${db:Status-Status} ${Version}", package],
                       capture_output=True, text=True)
    status, _sep, version = r.stdout.strip().partition(" ")
    return version if status == "installed" else ""


def _finish_dpkg(log: Log) -> None:
    """Conclui uma instalação interrompida (queda de energia, processo morto)."""
    try:
        pending = os.listdir(p("/var/lib/dpkg/updates"))
    except OSError:
        return
    if pending:
        log("Concluindo uma instalação de pacotes interrompida")
        run(["dpkg", "--configure", "-a"], log, check=False)


def _in_repository(name: str, version: str) -> bool:
    """Se algum repositório ativo ainda oferece esta versão."""
    text = run(["apt-cache", "madison", name], lambda _l: None, check=False)
    return any(len(c) > 1 and c[1].strip() == version
               for c in (line.split("|") for line in text.splitlines()))


def _cached_deb(name: str, version: str) -> str:
    """Pacote que o APT já baixou e conferiu, ou ''. Os repositórios da AMD só têm uma versão."""
    base, _sep, arch = name.partition(":")
    found = glob.glob(p("/var/cache/apt/archives/")
                      + glob.escape(f"{base}_{version.replace(':', '%3a')}_") + f"{arch or '*'}.deb")
    return found[0] if len(found) == 1 else ""


def _apt_restore(state: dict, log: Log) -> None:
    """Volta os pacotes às versões anteriores em uma só transação."""
    _finish_dpkg(log)
    kernel = f"linux-image-{os.uname().release}"
    remove = [n for n in state["remove"] if _version_of(n)]
    if kernel in remove:
        raise RuntimeError("O kernel a remover está em uso. Reinicie, escolha o kernel anterior "
                           "em 'Opções avançadas' no menu de inicialização e desfaça de novo.")
    args = []
    for spec in state["install"]:
        name, _sep, version = spec.partition("=")
        if _in_repository(name, version):
            args.append(spec)
        elif deb := _cached_deb(name, version):
            log(f"{name} {version} saiu do repositório; usando a cópia baixada antes")
            args.append(deb)
        else:
            log(f"{name} {version} saiu do repositório; usando a versão atual dele")
            args.append(name)
    args += [n + "-" for n in remove]
    if args:
        # A lista já é completa. Um recomendado novo poderia até ser outro driver.
        run([*APT, "--no-install-recommends", "--allow-downgrades", "install", "--", *args], log)
    if state.get("auto"):
        run(["apt-mark", "auto", *state["auto"]], lambda _l: None, check=False)


def _pin(key: str) -> str:
    return f"/etc/apt/preferences.d/devmgr-pin-{key}"


def change_packages(specs: list[str], removals: list[str], auto: list[str], pin: list[str],
                    log: Log) -> str:
    """Instala exatamente as versões que a pessoa confirmou.

    specs: 'pacote=versão' para tudo o que muda. removals: o que sai. auto: os que
    entram só como dependência. pin: [] ou [nome, versão*] para ficar na série.
    """
    if not specs:
        raise ValueError("Nenhum pacote informado.")
    wanted = {}
    for spec in specs:
        name, _sep, version = spec.partition("=")
        v.need(v.RE_PACKAGE, name, "Pacote")
        wanted[name] = v.need(v.RE_PKG_VERSION, version, "Versão")
    for n in [*removals, *auto]:
        v.need(v.RE_PACKAGE, n, "Pacote")
    if pin:
        if len(pin) != 2:
            raise ValueError("Fixação de versão inválida.")
        v.need(v.RE_REPO, pin[0], "Nome")
        v.need(v.RE_PIN, pin[1], "Versão")
    if f"linux-image-{os.uname().release}" in removals:
        raise RuntimeError("O kernel em uso não pode ser removido.")

    _finish_dpkg(log)
    args = [*specs, *(n + "-" for n in removals)]
    plan = run([*APT, "-s", "--allow-downgrades", "install", "--", *args], lambda _l: None)
    changes, removed = v.parse_apt_changes(plan)
    if any(wanted.get(n) != new for n, (_old, new) in changes.items()) \
            or not removed <= set(removals):
        raise RuntimeError("A lista de pacotes mudou desde a confirmação. Tente de novo.")
    if not changes and not removed:
        raise RuntimeError("Os pacotes já estão nessas versões.")

    before = {n: old for n, (old, _new) in changes.items() if old}
    before |= {n: _version_of(n) for n in removed}
    marked = set(run(["apt-mark", "showauto"], lambda _l: None).split())
    state = {"install": [f"{n}={ver}" for n, ver in sorted(before.items()) if ver],
             "remove": sorted(set(changes) - set(before)),
             "auto": sorted(marked & set(before))}
    # Uma versão nova substitui a fixação antiga dos mesmos pacotes.
    files: dict[str, str | None] = {}
    for path in glob.glob(p(_pin("*"))):
        path = path.removeprefix(ROOT)
        text = read(path) or ""
        if set(text.partition("Package: ")[2].partition("\n")[0].split()) & \
                (set(changes) | removed):
            files[path] = text
    if pin:
        files.setdefault(_pin(pin[0]), read(_pin(pin[0])))
    try:
        run([*APT, "--allow-downgrades", "install", "--", *args], log)
    except RuntimeError as e:
        log("A instalação falhou; voltando aos pacotes anteriores")
        try:
            _apt_restore(state, log)
        except RuntimeError as again:
            raise RuntimeError(f"{e} A volta automática também falhou: {again}") from None
        raise RuntimeError(f"{e} Os pacotes anteriores foram restaurados.") from None
    if auto_marks := [n for n in auto if n in changes and not changes[n][0]] + state["auto"]:
        run(["apt-mark", "auto", *auto_marks], lambda _l: None, check=False)
    for path in files:
        write(path, None)
    if pin:
        write(_pin(pin[0]), f"# Gerado pelo devmgr\nPackage: {' '.join(sorted(changes))}\n"
                            f"Pin: version {pin[1]}\nPin-Priority: 990\n")
    title = " ".join(specs[0].split("="))
    names = {*changes, *removed}
    record("apt", f"instalação de {title}", [f"pkg:{x}" for x in sorted(names)] + list(files),
           {"apt": state, "files": files})
    _drop_stale_choices(log)
    return f"{title} instalado."


def _remove_packages(names: list[str], expected: list[str], log: Log) -> list[str]:
    _finish_dpkg(log)
    plan = run([*APT, "-s", "remove", "--", *names], lambda _l: None)
    new, _upgraded, removed = v.parse_apt_plan(plan)
    if new or not removed <= set(expected):
        extra = ", ".join(sorted(new | (removed - set(expected))))
        raise RuntimeError(f"A remoção afetaria outros pacotes ({extra}) e foi cancelada.")
    run([*APT, "remove", "--", *names], log)
    _drop_stale_choices(log)
    return sorted(removed)


def brief(names: list[str]) -> str:
    """Lista curta para títulos; o APT pode envolver dezenas de pacotes."""
    main = [n for n in names if n.endswith("-driver")] or names
    shown = sorted(main)[:3] if len(names) > 4 else names
    rest = len(names) - len(shown)
    return ", ".join(shown) + (f" e mais {rest} pacotes" if rest else "")


def remove_packages(names: list[str], expected: list[str], log: Log) -> str:
    if not names:
        raise ValueError("Nenhum pacote informado.")
    for n in [*names, *expected]:
        v.need(v.RE_PACKAGE, n, "Pacote")
    removed = _remove_packages(names, expected, log)
    title = brief(names)
    record("apt", f"remoção de {title}", [f"pkg:{x}" for x in removed],
           {"install_packages": removed})
    return f"Removido: {title}."


# ------------------------------------------------------------- repositórios

def _require_debian() -> None:
    if not distro.detect(ROOT).is_debian:
        raise RuntimeError("Componentes e repositórios de fabricantes só são alterados no Debian.")


def _codename() -> str:
    m = re.search(r"^VERSION_CODENAME=(\w+)$", read("/etc/os-release") or "", re.M)
    if not m:
        raise RuntimeError("Não consegui identificar a versão do Debian.")
    return m[1]


def _update_source(path: str, log: Log) -> None:
    if ROOT:
        return
    run([*APT, "update", "-o", f"Dir::Etc::sourcelist={path}", "-o", "Dir::Etc::sourceparts=-",
         "-o", "APT::Get::List-Cleanup=0", "-o", "APT::Update::Error-Mode=any"], log)


def _add_source(files: dict[str, str], source: str, log: Log) -> None:
    try:
        for path, content in files.items():
            write(path, content)
        _update_source(source, log)
    except Exception:
        for path in files:
            write(path, None)
        raise


def _component_path(component: str) -> str:
    return f"/etc/apt/sources.list.d/devmgr-{component}.sources"


def _stanza(uri: str, suites: str, components: str) -> str:
    return (f"Types: deb\nURIs: {uri}\nSuites: {suites}\nComponents: {components}\n"
            f"Signed-By: {DEB_KEY}\n")


def _active_components() -> set[str]:
    text = run(["apt-get", "indextargets", "--format", "$(COMPONENT)", "Origin: Debian"],
               lambda _l: None, check=False)
    return set(text.split()) & set(v.COMPONENTS)


def set_component(component: str, enabled: bool, log: Log) -> str:
    """Liga ou desliga um componente do Debian, ou o backports."""
    if component not in (*v.COMPONENTS, v.BACKPORTS):
        raise ValueError("Componente desconhecido.")
    _require_debian()
    path, back = _component_path(component), _component_path(v.BACKPORTS)
    before = read(path)
    if enabled and before is not None:
        raise ValueError(f"{component} já está ativo.")
    if not enabled and before is None:
        raise ValueError(f"{component} não foi ativado por este aplicativo; "
                         "edite os arquivos em /etc/apt para desativá-lo.")
    code = _codename()
    active = _active_components()
    active = active | {component} if enabled else active - {component}
    # O backports acompanha os componentes ativos, sem ligar outros por conta própria.
    back_text = "# Gerado pelo devmgr\n" + _stanza(
        DEB_URI, f"{code}-backports", " ".join(["main", *(c for c in v.COMPONENTS if c in active)]))
    files: dict[str, str | None] = {}
    if component == v.BACKPORTS:
        files[path] = back_text if enabled else None
    else:
        files[path] = ("# Gerado pelo devmgr\n"
                       + _stanza(DEB_URI, f"{code} {code}-updates", component) + "\n"
                       + _stanza(DEB_SEC, f"{code}-security", component)) if enabled else None
        if read(back) is not None:
            files[back] = back_text
    old = {x: read(x) for x in files}
    try:
        for x, content in files.items():
            write(x, content)
        for x, content in files.items():
            if content:
                _update_source(x, log)
    except Exception:
        for x, content in old.items():
            write(x, content)
        raise
    record("repo", f"componente {component} {'ativado' if enabled else 'desativado'}",
           list(files), {"files": old, "apt_update": True})
    return f"{component} {'ativado' if enabled else 'desativado'}."


def set_vendor(name: str, version: str, enabled: bool, log: Log) -> str:
    """Ativa, troca a versão ou desativa o repositório oficial de um fabricante."""
    vendor = vd.VENDORS.get(name)
    if not vendor:
        raise ValueError("Fabricante desconhecido.")
    if enabled and (version not in vendor.versions if vendor.versions else version):
        raise ValueError("Versão desconhecida.")
    _require_debian()
    if enabled and _codename() != "trixie":
        raise RuntimeError("Este repositório só foi conferido no Debian 13.")
    source, keyring, pref = vd.files(vendor)
    old = {x: read(x) for x in (keyring, pref, source)}
    if not enabled and old[source] is None:
        raise ValueError(f"O repositório da {vendor.title} não está ativo.")
    if enabled:
        try:
            write(keyring, vd.key_text(vendor))
            write(pref, vd.preference_text(vendor))
            write(source, vd.source_text(vendor, version))
            _update_source(source, log)
        except Exception:
            for x, content in old.items():
                write(x, content)
            raise
    else:
        for x in old:
            write(x, None)
    label = f"repositório da {vendor.title}{' ' + version if version else ''}"
    record("repo", f"{label} {'ativado' if enabled else 'desativado'}", [source],
           {"files": old, "apt_update": True})
    return f"{label[0].upper()}{label[1:]} {'ativado' if enabled else 'desativado'}."


def _repo_files(name: str) -> tuple[str, str]:
    return (f"/etc/apt/sources.list.d/devmgr-repo-{name}.sources",
            f"/etc/apt/keyrings/devmgr-repo-{name}.asc")


def add_repository(name: str, uri: str, suite: str, components: str, key: str, log: Log) -> str:
    v.need(v.RE_REPO, name, "Nome")
    v.need(v.RE_URI, uri, "Endereço (use https)")
    v.need(v.RE_SUITE, suite, "Suite")
    comps = components.split()
    for c in comps:
        v.need(v.RE_COMPONENT, c, "Componente")
    if bool(comps) == suite.endswith("/"):
        raise ValueError("Informe os componentes, ou uma suite terminada em '/' sem componentes.")
    key = key.strip() + "\n"
    if len(key) > 1_000_000 or not re.fullmatch(
            r"-----BEGIN PGP PUBLIC KEY BLOCK-----\n[\x20-\x7e\r\n]+"
            r"-----END PGP PUBLIC KEY BLOCK-----\n", key):
        raise ValueError("A chave deve ser uma chave pública PGP em formato texto (.asc).")
    source, keyring = _repo_files(name)
    if read(source) is not None:
        raise ValueError(f"Já existe um repositório chamado {name}.")
    text = (f"# Gerado pelo devmgr\nTypes: deb\nURIs: {uri}\nSuites: {suite}\n"
            + (f"Components: {' '.join(comps)}\n" if comps else "")
            + f"Signed-By: {keyring}\n")
    _add_source({keyring: key, source: text}, source, log)
    record("repo", f"repositório {name} adicionado", [source],
           {"files": {source: None, keyring: None}, "apt_update": True})
    return f"Repositório {name} adicionado."


def remove_repository(name: str, log: Log) -> str:
    v.need(v.RE_REPO, name, "Nome")
    source, keyring = _repo_files(name)
    if read(source) is None:
        raise ValueError(f"{name} não foi adicionado por este aplicativo.")
    files = {keyring: read(keyring), source: read(source)}
    write(source, None)
    write(keyring, None)
    record("repo", f"repositório {name} removido", [source], {"files": files, "apt_update": True})
    return f"Repositório {name} removido."


# --------------------------------------------------------------------- DKMS

def _dkms_meta(name: str) -> str:
    return f"{STATE}/dkms/{name}.json"


def _fetch(url: str, commit: str, work: str, log: Log) -> None:
    git = ["git", "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
           "-c", "core.hooksPath=/dev/null", "-C", work]
    run([*git, "init", "-q"], log)
    try:
        run([*git, "fetch", "-q", "--depth", "1", "--no-tags", url, commit], log)
    except RuntimeError as e:
        raise RuntimeError(f"{e}{net.hint(url)}") from None
    run([*git, "checkout", "-q", "--detach", "FETCH_HEAD"], log)
    head = run([*git, "rev-parse", "HEAD"], lambda _l: None).strip()
    if head != commit:
        raise RuntimeError("O código baixado não corresponde ao commit pedido.")
    shutil.rmtree(os.path.join(work, ".git"))


def _dkms_install(url: str, commit: str, modules: list[str], log: Log,
                  folder: str = "") -> tuple[str, str]:
    url = v.normalize_git_url(url)
    v.need(v.RE_COMMIT, commit, "Commit")
    kernel = os.uname().release
    if not os.path.isdir(f"/lib/modules/{kernel}/build"):
        raise RuntimeError(f"Instale os headers do kernel (linux-headers-{kernel}).")
    if folder:
        v.need(v.RE_FOLDER, folder, "Pasta")
    checkout = tempfile.mkdtemp(prefix="devmgr-")
    try:
        _fetch(url, commit, checkout, log)
        if bad := v.unsafe_symlinks(checkout):
            raise RuntimeError(f"O repositório tem links para fora dele: {', '.join(bad[:3])}")
        work = os.path.join(checkout, folder) if folder else checkout
        if os.path.islink(work) or not os.path.isdir(work):
            raise RuntimeError(f"A pasta {folder} não existe no repositório.")
        conf = os.path.join(work, "dkms.conf")
        if os.path.isfile(conf):
            with open(conf, errors="replace") as f:
                meta = v.parse_dkms_conf(f.read())
            name, version = meta.name, meta.version
        elif modules:
            name, version = v.generated_name(url, commit)
            with open(conf, "w") as f:
                f.write(v.generate_dkms_conf(name, version, modules))
        else:
            raise RuntimeError("Repositório sem dkms.conf e sem lista de módulos.")
        dest = f"/usr/src/{name}-{version}"
        if os.path.exists(dest) or os.path.exists(f"/var/lib/dkms/{name}/{version}"):
            raise RuntimeError(f"{name} {version} já está instalado. Remova-o antes.")
        if old := read(_dkms_meta(name)):
            raise RuntimeError(f"{name} {json.loads(old)['version']} já foi importado. "
                               "Remova essa versão em Drivers DKMS antes.")
        try:
            shutil.copytree(work, dest, symlinks=True)
            run(["dkms", "add", f"{name}/{version}"], log)
            # O código de terceiros compila sem acesso à rede.
            run(["unshare", "--net", "dkms", "build", f"{name}/{version}", "-k", kernel], log)
            run(["dkms", "install", f"{name}/{version}", "-k", kernel], log)
        except Exception:
            _show_make_log(name, version, log)
            run(["dkms", "remove", f"{name}/{version}", "--all"], log, check=False)
            shutil.rmtree(dest, ignore_errors=True)
            raise
        write(_dkms_meta(name), json.dumps(
            {"name": name, "version": version, "url": url, "commit": commit, "modules": modules,
             "folder": folder}))
        return name, version
    finally:
        shutil.rmtree(checkout, ignore_errors=True)


def _show_make_log(name: str, version: str, log: Log) -> None:
    text = read(f"/var/lib/dkms/{name}/{version}/build/make.log") or ""
    for line in text.splitlines()[-40:]:
        log(line)


def _dkms_remove(name: str, version: str, log: Log) -> None:
    run(["dkms", "remove", f"{name}/{version}", "--all"], log)
    shutil.rmtree(p(f"/usr/src/{name}-{version}"), ignore_errors=True)
    write(_dkms_meta(name), None)
    _drop_stale_choices(log)


def install_dkms_from_git(url: str, commit: str, modules: list[str], folder: str,
                          log: Log) -> str:
    name, version = _dkms_install(url, commit, modules, log, folder)
    record("dkms", f"{name} {version} importado de {url.split('//')[-1]}", [f"dkms:{name}"],
           {"dkms_remove": [name, version], "initramfs": True})
    _initramfs(log)
    return f"{name} {version} instalado via DKMS."


def remove_dkms(name: str, version: str, log: Log) -> str:
    v.need(v.RE_MOD, name, "Nome")
    v.need(v.RE_VERSION, version, "Versão")
    source = f"/usr/src/{name}-{version}"
    if not os.path.isdir(p(f"/var/lib/dkms/{name}/{version}")):
        raise ValueError(f"{name} {version} não está no DKMS.")
    if subprocess.run(["dpkg-query", "-S", f"{source}/dkms.conf"],
                      capture_output=True).returncode == 0:
        raise ValueError("Este driver veio de um pacote do APT. Remova o pacote.")
    meta = json.loads(read(_dkms_meta(name)) or "{}")
    _dkms_remove(name, version, log)
    undo_steps = None
    if meta.get("version") == version:
        undo_steps = {"dkms_install": [meta["url"], meta["commit"], meta["modules"],
                                       meta.get("folder", "")],
                      "initramfs": True}
    record("dkms", f"{name} {version} removido do DKMS", [f"dkms:{name}"], undo_steps)
    _initramfs(log)
    return f"{name} {version} removido."


def rebuild_dkms(name: str, version: str, log: Log) -> str:
    """Compila e instala, para o kernel em uso, um driver que já está no DKMS."""
    v.need(v.RE_MOD, name, "Nome")
    v.need(v.RE_VERSION, version, "Versão")
    if not os.path.isdir(p(f"/var/lib/dkms/{name}/{version}")):
        raise ValueError(f"{name} {version} não está no DKMS.")
    try:
        run(["dkms", "install", f"{name}/{version}", "-k", os.uname().release], log)
    except RuntimeError:
        _show_make_log(name, version, log)
        raise
    _initramfs(log)
    return f"{name} {version} compilado para o kernel em uso."


# -------------------------------------------------------- atualização própria

SELF_UPDATE_FLAG = "/run/devmgr-self-update"     # o postinst não derruba o helper


def self_update(version: str, log: Log) -> str:
    """Baixa do GitHub e instala uma versão mais nova deste aplicativo."""
    if not update.is_newer(version, __version__):
        raise ValueError(f"A versão {version} não é mais nova que a instalada ({__version__}).")
    log(f"Baixando a versão {version} de github.com/{update.REPO}")
    files = update.download(version)
    folder = p(f"{STATE}/update")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder, mode=0o755)
    try:
        paths = []
        for package in update.PACKAGES:
            name = update.package_file(package, version)
            path = os.path.join(folder, name)
            with open(path, "wb") as f:
                f.write(files[name])
            os.chmod(path, 0o644)
            fields = run(["dpkg-deb", "--show", "--showformat=${Package} ${Version}", path],
                         lambda _l: None).strip()
            if fields != f"{package} {version}":
                raise RuntimeError(f"{name} não é o pacote esperado. Nada foi instalado.")
            paths.append(path)
        _finish_dpkg(log)
        write(SELF_UPDATE_FLAG, "")
        try:
            run([*APT, "--no-remove", "install", "--", *paths], log)
        finally:
            write(SELF_UPDATE_FLAG, None)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    record("update", f"atualização do devmgr para {version}", ["self"], None)
    return f"devmgr {version} instalado."


# --------------------------------------------------------------- diagnóstico

def firmware_errors(_log: Log) -> str:
    """Só leitura: firmware que faltou nesta inicialização, em JSON.

    O registro do kernel é restrito a administradores; daqui saem apenas o nome do
    dispositivo e o do arquivo.
    """
    text = subprocess.run(["journalctl", "-k", "-b", "-o", "cat", "--no-pager"],
                          capture_output=True, text=True, errors="replace", timeout=20).stdout
    if not text.strip():
        text = subprocess.run(["dmesg", "--notime"], capture_output=True, text=True,
                              errors="replace", timeout=20).stdout
    return json.dumps(v.parse_firmware_errors(text))


def _journal(*args: str) -> str:
    try:
        return subprocess.run(["journalctl", "-o", "json", "--no-pager", "-q", *args],
                              capture_output=True, text=True, errors="replace", timeout=25).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def kernel_events(_log: Log) -> str:
    """Só leitura: erros de hardware desta inicialização e da anterior, em JSON."""
    entries = []
    identifiers = [x for name in diagnose.SERVICES for x in ("-t", name)]
    for boot, previous in (("0", False), ("-1", True)):
        entries += diagnose.parse_journal(_journal("-k", "-b", boot, "-n", "20000"), previous)
        entries += diagnose.parse_journal(
            _journal("-b", boot, "-p", "warning", "-n", "3000", *identifiers), previous)
    return json.dumps(diagnose.analyze(entries))


def disk_health(_log: Log) -> str:
    """Só leitura: SMART de cada disco físico, em JSON, sem números de série."""
    out = []
    smartctl = shutil.which("smartctl", path="/usr/sbin:/usr/bin")
    for path in sorted(glob.glob("/sys/block/*")) if smartctl else []:
        name = os.path.basename(path)
        if not re.fullmatch(r"sd[a-z]+|nvme\d+n\d+", name):
            continue
        try:                      # -n standby: não acorda um disco parado
            text = subprocess.run([smartctl, "-j", "-n", "standby", "-H", "-A", "-i",
                                   f"/dev/{name}"], capture_output=True, text=True,
                                  errors="replace", timeout=15).stdout
        except (OSError, subprocess.TimeoutExpired):
            continue
        if found := health.parse_smart_output(text, f"/dev/{name}"):
            out.append(found)
    return json.dumps(out)


# ---------------------------------------------------------------------- MOK

def setup_mok(password: str, log: Log) -> str:
    """Cria a chave de assinatura do DKMS e agenda o registro no próximo boot."""
    if not re.fullmatch(r"[\x21-\x7e]{8,64}", password):
        raise ValueError("Use de 8 a 64 caracteres, sem espaços nem acentos.")
    if not os.path.isdir("/sys/firmware/efi"):
        raise RuntimeError("Este computador não iniciou em modo UEFI.")
    cert = "/var/lib/dkms/mok.pub"
    if not os.path.exists(cert):
        run(["dkms", "generate_mok"], log)
    hashed = subprocess.run(["openssl", "passwd", "-6", "-stdin"], input=password + "\n",
                            capture_output=True, text=True, check=True).stdout
    with tempfile.NamedTemporaryFile("w", prefix="devmgr-") as f:   # modo 0600
        f.write(hashed.strip())
        f.flush()
        run(["mokutil", "--import", cert, "--hash-file", f.name], log)
    record("mok", "registro da chave MOK agendado", ["mok"], None)
    return "Chave agendada. Reinicie e escolha 'Enroll MOK' na tela azul."
