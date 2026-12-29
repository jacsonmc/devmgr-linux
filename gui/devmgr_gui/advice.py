# SPDX-License-Identifier: LGPL-2.1-only
"""Diagnóstico: compara o hardware com o sistema e sugere correções.

Cada regra parte de um fato lido no sistema e aponta uma correção que o aplicativo
já sabe aplicar e desfazer. Nada é aplicado sem confirmação.
"""
from __future__ import annotations

import glob
import os
import shutil
import re
from dataclasses import dataclass, field

from devmgr_core import catalog, diagnose, distro, health, licenses

from . import options as opt
from .aptinfo import AptInfo
from .hardware import Device, _read

PROBLEM, IMPROVE, INFO = "problem", "improve", "info"
ORDER = (PROBLEM, IMPROVE, INFO)
TITLES = {PROBLEM: "Problemas", IMPROVE: "Melhorias", INFO: "Para verificar"}

# IDs das gerações Intel (Broadwell, 2014, em diante) atendidas pelo Intel Media.
INTEL_GEN8 = re.compile(r"16|19|22b|31|3e|45|46|49|4c|4e|56|59|5a|64|7d|87|8a|9a|9b|a7|b0|e2")


@dataclass
class Suggestion:
    key: str                 # estável, para lembrar o que foi ignorado ou avisado
    level: str
    title: str
    detail: str
    address: str = ""        # dispositivo relacionado
    button: str = ""
    # ("option", chave, rótulo da versão) · ("install", título, pacotes, reinicia)
    # ("component", nome) · ("mok",) · ("reboot",) · ("dkms", nome, versão)
    # ("undo", registro) · ("import",) · ("fwupd", id) · ("enable", endereço)
    # ("reset", endereço) · ("params", módulo, [nome=valor]) · ("device",)
    fix: tuple = ()


@dataclass
class Diagnosis:
    """Um erro dos registros do sistema, ligado a um dispositivo e ao que tentar."""
    key: str
    level: str
    name: str                # dispositivo, ou "" quando o registro não diz qual
    title: str
    advice: str
    address: str = ""
    count: int = 1
    last: int = 0
    previous: bool = False
    sample: str = ""
    actions: list[tuple[str, tuple]] = field(default_factory=list)    # (botão, correção)
    repair: str = ""         # "", "voltou", "ok" ou "reiniciar": o que houve após o reparo
    undo: str = ""           # id no histórico, para desfazer um reparo que não resolveu


# (regra, driver) -> parâmetros que costumam contornar o erro. O helper confere se existem.
WORKAROUNDS = {
    ("firmware_crash", "iwlwifi"): ("iwlwifi", ["power_save=0"]),
    ("net_timeout", "iwlwifi"): ("iwlwifi", ["power_save=0"]),
    ("firmware_crash", "rtw89_pci"): ("rtw89_pci", ["disable_aspm_l1=y", "disable_aspm_l1ss=y"]),
    ("gpu_hang", "i915"): ("i915", ["enable_psr=0"]),
    ("audio", "snd_hda_intel"): ("snd_hda_intel", ["power_save=0"]),
}
RESETTABLE = ("firmware_crash", "net_timeout", "bluetooth", "audio", "probe", "usb", "usb_reset",
              "crash")
UPDATABLE = ("gpu_hang", "firmware_crash", "net_timeout", "bluetooth", "audio", "suspend", "probe")


@dataclass
class Facts:
    """O que não vem do State; separado para os testes."""
    kernel: str = ""
    firmware_errors: list[dict] = field(default_factory=list)   # {"device", "file"}
    cmdline: str = ""
    virtual: bool = False
    reboot_required: bool = False
    rfkill: list[tuple[str, str]] = field(default_factory=list)  # (nome, "hard"/"soft")
    events: list[dict] = field(default_factory=list)             # diagnose.analyze
    distro: distro.Distro = field(default_factory=lambda: distro.Distro("debian", "Debian"))
    smartctl: bool = False


def gather(client) -> Facts:
    rfkill = []
    for path in glob.glob("/sys/class/rfkill/rfkill*"):
        kind = "hard" if _read(f"{path}/hard") == "1" else "soft" if _read(f"{path}/soft") == "1" else ""
        if kind:
            rfkill.append(({"wlan": "Wi-Fi", "bluetooth": "Bluetooth"}.get(
                _read(f"{path}/type"), _read(f"{path}/type")), kind))
    return Facts(os.uname().release, client.firmware_errors(), _read("/proc/cmdline"),
                 " hypervisor" in _read("/proc/cpuinfo"), os.path.exists("/run/reboot-required"),
                 sorted(set(rfkill)), client.kernel_events(), distro.detect(),
                 bool(shutil.which("smartctl", path="/usr/sbin:/usr/bin")))


def diagnostics(s, facts: Facts) -> list[Diagnosis]:
    out = []
    for e in facts.events:
        rule = diagnose.BY_KEY.get(e["rule"])
        if not rule:
            continue
        d = next((d for d in s.devices
                  if e["device"] and e["device"] in (d.address, d.bind_address)), None)
        item = Diagnosis(f"log:{rule.key}:{d.address if d else e['device']}", rule.level,
                         (d.name if d else e["device"]) or "", rule.title, rule.advice,
                         d.address if d else "", e["count"], e["last"], e["previous"], e["sample"])
        if d and not d.disabled:
            _actions(s, facts, rule.key, d, e, item)
        elif rule.key == "disk_io":
            _smart(item)
        out.append(item)
    return out


def _smart(item: Diagnosis) -> None:
    item.actions.append(("Instalar smartmontools",
                         ("install", "smartmontools", ["smartmontools"], False)))


def _actions(s, facts: Facts, rule: str, d: Device, e: dict, item: Diagnosis) -> None:
    driver = d.driver or e["driver"]
    if found := WORKAROUNDS.get((rule, driver)) or WORKAROUNDS.get((rule, e["driver"])):
        item.actions.append(("Aplicar ajuste", ("params", *found)))
    if rule in RESETTABLE and d.driver and d.bus in ("pci", "usb") \
            and d.category not in ("Vídeo", "Armazenamento"):
        item.actions.append(("Reiniciar driver", ("reset", d.address)))
    if rule in UPDATABLE and facts.distro.is_debian and not s.backports:
        item.actions.append(("Ativar backports", ("component", "backports")))
    if any(not o.current for o in s.options.get(d.address, [])):
        item.actions.append(("Ver opções", ("device",)))
    if rule == "disk_io" and not facts.smartctl:
        _smart(item)


def assess(items: list[Diagnosis], repairs: list[dict], history: list[dict],
           boot_time: float) -> list[Diagnosis]:
    """Compara cada reparo feito com o que os registros mostram depois dele.

    Devolve os diagnósticos, mais uma linha para cada reparo cujo erro sumiu dos registros.
    """
    out = list(items)
    by_key: dict[str, list[Diagnosis]] = {}
    for x in items:
        by_key.setdefault(x.key, []).append(x)
    for r in repairs:
        # Um ajuste de parâmetro só vale depois de reiniciar.
        waiting = r["reboot"] and boot_time <= r["time"]
        since = boot_time if r["reboot"] else r["time"]
        entry = next((e for e in history if r["reboot"] and e["kind"] == "options"
                      and not e["undone"] and e.get("undo") is not None
                      and e["time"] >= r["time"] - 5), None)
        targets = by_key.get(r["key"], [])
        again = any(x.last > since for x in targets)
        state = "reiniciar" if waiting else "voltou" if again else "ok"
        if not targets:
            targets = [Diagnosis(r["key"], diagnose.INFO, r["name"], r["title"],
                                 "Os registros não mostram mais este erro.", last=int(r["time"]))]
            out += targets
        for x in targets:
            x.repair = state
            x.undo = entry["id"] if entry and state != "ok" else ""
    return out


def disk_suggestions(disks: list[dict]) -> list[Suggestion]:
    return [Suggestion(f"smart:{d['device']}", PROBLEM,
                       f"{d['model'] or d['device']}: disco com alerta",
                       " ".join(health.problems(d)), d["device"])
            for d in disks if health.problems(d)]


def advise(s, apt: AptInfo, facts: Facts) -> list[Suggestion]:
    """s é o backend.State já preenchido."""
    out: list[Suggestion] = []
    devices = {d.address: d for d in s.devices}
    covered = _firmware(s, apt, facts, devices, out)
    _system(s, apt, facts, out)
    for x in s.diagnostics:
        # Avisos informativos ficam só na página Diagnóstico; da inicialização anterior,
        # só o que costuma obrigar a reiniciar.
        rule = x.key.split(":")[1]
        if x.level == diagnose.PROBLEM and x.repair not in ("ok", "reiniciar") and (not x.previous
                                            or rule in ("crash", "gpu_hang", "suspend")):
            button, fix = x.actions[0] if x.actions else ("", ())
            out.append(Suggestion(x.key, PROBLEM, f"{x.name or 'Sistema'}: {x.title}", x.advice,
                                  x.address, button, fix))
    for d in s.devices:
        options = s.options.get(d.address, [])
        if d.disabled:
            out.append(Suggestion(f"off:{d.address}", INFO, f"{d.name}: desativado",
                                  "Este dispositivo foi desligado aqui.", d.address, "Reativar",
                                  ("enable", d.address)))
            continue
        _support(d, options, out)
        if d.address not in covered:
            _driver(s, d, options, out)
        _updates(d, options, out)
        if d.category == "Vídeo" and d.driver:
            _video(d, options, out)
        _hints(d, out)
    if not facts.distro.is_debian:
        # Fora do Debian o aplicativo não altera os repositórios do sistema.
        for x in out:
            if x.fix[:1] == ("component",):
                x.button, x.fix = "", ()
    seen, unique = set(), []
    for x in out:
        if x.key not in seen:
            seen.add(x.key)
            unique.append(x)
    return sorted(unique, key=lambda x: ORDER.index(x.level))


def _firmware(s, apt, facts, devices, out) -> set[str]:
    """Firmware que o kernel pediu e não encontrou. Devolve os dispositivos afetados."""
    covered = set()
    for item in facts.firmware_errors:
        d = devices.get(item["device"])
        package = catalog.firmware_package(item["file"])
        # Nas derivadas do Ubuntu o firmware vem quase todo em um pacote só.
        if package and facts.distro.base == "ubuntu" and package != "wireless-regdb":
            package = "linux-firmware"
        name = d.name if d else "Wi-Fi" if package == "wireless-regdb" else "Um dispositivo"
        kind = licenses.LABEL[catalog.firmware_license(package)[0]].lower()
        detail = f"O kernel procurou {item['file']} e não encontrou."
        key = f"firmware:{item['device']}:{package or item['file']}"
        # Sem driver, a falta do firmware impede o uso; com driver, costuma limitar.
        level = IMPROVE if d and d.driver else PROBLEM
        if d:
            covered.add(d.address)
        if not package:
            out.append(Suggestion(key, INFO, f"{name}: falta firmware", detail + " Nenhum pacote do "
                                  "Debian 13 conhecido traz este arquivo.", item["device"]))
            continue
        info = apt.packages.get(package)
        if not (info and info.installed):
            out.append(Suggestion(key, level, f"{name}: falta firmware", f"{detail} Ele vem no pacote "
                                  f"{package} ({kind}).", item["device"], "Instalar firmware",
                                  ("install", package, [package], True)))
            continue
        newer = next((x for x in info.versions if x.origin == "backports"
                      and x.version != info.installed), None)
        detail += f" O {package} instalado pode ser antigo para este hardware."
        if newer:
            out.append(Suggestion(key, level, f"{name}: firmware antigo", detail, item["device"],
                                  "Usar versão nova", ("install", package, [package], True, newer.version)))
        elif not s.backports:
            out.append(Suggestion(key, level, f"{name}: firmware antigo", detail, item["device"],
                                  "Ativar backports", ("component", "backports")))
        else:
            out.append(Suggestion(key, INFO, f"{name}: falta firmware", detail, item["device"]))
    return covered


def _system(s, apt, facts, out) -> None:
    for fw in s.firmware:
        if r := fw.update:
            out.append(Suggestion(
                f"fwupd:{fw.id}:{r.version}", PROBLEM if r.urgent else IMPROVE,
                f"{fw.name}: firmware novo", f"Gravado: {fw.version}. Publicado pelo fabricante: "
                f"{r.version}. Licença: {licenses.label(r.license)}.", "", "Atualizar",
                ("fwupd", fw.id)))
    firmware = [o for os_ in s.options.values() for o in os_ if o.kind == "firmware" and o.installed]
    if firmware and not s.apt_error and "non-free-firmware" not in apt.components:
        names = ", ".join(sorted({o.packages[0] for o in firmware}))
        out.append(Suggestion(
            "component:non-free-firmware", PROBLEM, "Firmware sem atualizações",
            f"O componente non-free-firmware está desativado, então estes pacotes não recebem "
            f"correções: {names}.", "", "Ativar", ("component", "non-free-firmware")))
    broken = [e for e in s.dkms if e.status != "instalado"]
    if s.dkms and not s.headers:
        out.append(Suggestion(
            f"headers:{facts.kernel}", PROBLEM, "Faltam os headers do kernel",
            f"Sem eles, {', '.join(e.name for e in s.dkms)} não compila para o kernel {facts.kernel}.",
            "", "Instalar headers", ("install", "headers do kernel",
                                     (["linux-headers-amd64"] if facts.distro.is_debian else [])
                                     + [f"linux-headers-{facts.kernel}"], False)))
    else:
        for e in broken:
            out.append(Suggestion(
                f"dkms:{e.name}:{facts.kernel}", PROBLEM, f"{e.name} não está ativo",
                f"A versão {e.version} não está instalada para o kernel {facts.kernel} em uso.", "",
                "Compilar", ("dkms", e.name, e.version)))
    if s.secure_boot and s.dkms and not s.mok_enrolled:
        out.append(Suggestion("mok", PROBLEM, "O Secure Boot recusa os drivers compilados",
                              f"Falta registrar a chave que assina {', '.join(e.name for e in s.dkms)}.",
                              "", "Configurar chave", ("mok",)))
    pending = next((o for os_ in s.options.values() for o in os_ if o.pending), None)
    if pending or facts.reboot_required:
        out.append(Suggestion("reboot", IMPROVE, "Reinicie para concluir uma mudança",
                              f"{pending.title} só vale na próxima inicialização." if pending else
                              "Uma atualização do sistema pede reinicialização.", "", "Reiniciar",
                              ("reboot",)))
    if re.search(r"(^|\s)nomodeset(\s|$)", facts.cmdline):
        out.append(Suggestion("nomodeset", PROBLEM, "Vídeo em modo básico",
                              "A opção nomodeset na inicialização desliga os drivers de vídeo. "
                              "Remova-a de /etc/default/grub e rode sudo update-grub."))
    for name, kind in facts.rfkill:
        out.append(Suggestion(f"rfkill:{name}:{kind}", INFO, f"{name} desligado",
                              "Desligado por uma tecla ou chave do computador." if kind == "hard" else
                              "Desligado nas configurações do sistema."))
    cpu = next((d for d in s.devices if d.address == "Processador"), None)
    if cpu and not facts.virtual:
        micro = next((o for o in s.options.get(cpu.address, []) if o.kind == "firmware"), None)
        if micro and not micro.installed:
            out.append(Suggestion("microcode", PROBLEM, "Processador sem microcódigo atualizado",
                                  f"O {micro.title} (proprietário) corrige falhas de segurança e de "
                                  "estabilidade do processador.", cpu.address, "Instalar",
                                  ("option", micro.key, "")))


def _driver(s, d: Device, options, out) -> None:
    if d.bus not in ("pci", "usb") or d.driver or opt.needs_no_driver(d):
        return
    key = f"driver:{d.ids}"
    title = f"{d.name}: sem driver"
    level = PROBLEM if d.category in ("Vídeo", "Rede", "Áudio", "Armazenamento") else INFO
    blocked = next((e for e in reversed(s.history) if e["kind"] == "blacklist" and not e["undone"]
                    and any(e["summary"].endswith(f" {m}") for m in d.candidates)), None)
    firmware = next((o for o in options if o.kind == "firmware" and not o.installed), None)
    package = next((o for o in options if o.kind == "package"), None)
    module = next((o for o in options if o.kind == "module"), None)
    pending = next((o for o in options if o.pending), None)
    if pending:
        return
    if blocked:
        out.append(Suggestion(key, level, title, f"O driver dele foi bloqueado aqui: "
                              f"{blocked['summary']}.", d.address, "Desbloquear", ("undo", blocked)))
    elif firmware:
        out.append(Suggestion(key, level, title, f"O driver costuma precisar do {firmware.title} "
                              "(proprietário), que não está instalado.", d.address,
                              "Instalar firmware", ("option", firmware.key, "")))
    elif module:
        out.append(Suggestion(key, level, title, f"O módulo {module.module} declara suporte a ele, "
                              "mas não está em uso.", d.address, f"Usar {module.module}",
                              ("option", module.key, "")))
    elif package:
        out.append(Suggestion(key, level, title, f"{package.title} atende este dispositivo. Licença: "
                              f"{licenses.label(package.license)}.", d.address, "Instalar driver",
                              ("option", package.key, "")))
    elif d.bus == "pci":
        out.append(Suggestion(key, level, title, f"Nenhum driver do Debian 13 declara suporte a "
                              f"{d.ids}. Procure por esse ID no GitHub.", d.address, "Importar",
                              ("import",)))
    else:
        out.append(Suggestion(key, INFO, title, "Alguns aparelhos USB funcionam assim, por um "
                              "programa próprio. Se este não funciona, procure um driver para "
                              f"{d.ids}.", d.address, "Importar", ("import",)))


def _support(d: Device, options, out) -> None:
    """Programa sem o qual o aparelho não funciona por inteiro."""
    for o in options:
        if o.need and not o.installed:
            out.append(Suggestion(f"support:{o.key}", IMPROVE, f"{d.name}: falta {o.title}",
                                  f"{o.need[0].upper()}{o.need[1:]}. Licença: "
                                  f"{licenses.label(o.license)}.", d.address, "Instalar",
                                  ("option", o.key, "")))


def _updates(d: Device, options, out) -> None:
    """Versão mais nova na mesma origem estável de um driver ou firmware instalado."""
    for o in options:
        active = next((x for x in o.versions if x.active), None)
        if not active or o.pending or not active.version:
            continue
        for x in o.versions[:o.versions.index(active)]:
            if x.label.endswith("· Debian 13") and x.packages == active.packages:
                out.append(Suggestion(
                    f"update:{o.packages[0] if o.packages else o.title}:{x.version}", IMPROVE,
                    f"Atualizar {o.title}",
                    f"Instalado: {opt.upstream(active.version)}. Disponível no Debian 13: "
                    f"{opt.upstream(x.version)}.", d.address, "Atualizar", ("option", o.key, x.label)))
                break


def _video(d: Device, options, out) -> None:
    by_key = {o.key: o for o in options}
    nvidia = by_key.get(f"package:{catalog.NVIDIA.name}") or next(
        (o for o in options if o.recommended and o.title.startswith("nvidia-driver-")), None)
    if nvidia and nvidia.recommended and d.driver == "nouveau":
        out.append(Suggestion(f"nvidia:{d.ids}", IMPROVE, f"{d.name}: driver da NVIDIA disponível",
                              "O nouveau, aberto, costuma render menos em jogos e vídeo. O da NVIDIA é "
                              "proprietário; há também uma opção com módulo aberto.", d.address,
                              "Ver opções", ("option", "", "")))
    mesa = by_key.get(f"component:{catalog.MESA.name}")
    if mesa and not mesa.installed and not d.driver.startswith("nvidia"):
        out.append(Suggestion(f"mesa:{d.ids}", PROBLEM, f"{d.name}: sem aceleração 3D",
                              "O Mesa, aberto, não está instalado.", d.address, "Instalar Mesa",
                              ("option", mesa.key, "")))
    names = [p.name for p in catalog.INTEL_VA]
    va = [by_key[f"component:{n}"] for n in names if f"component:{n}" in by_key]
    if va and not any(o.installed for o in va):
        wanted = va[0] if INTEL_GEN8.match(d.device_id) else by_key.get("component:i965-va-driver", va[0])
        out.append(Suggestion(f"vaapi:{d.ids}", IMPROVE, f"{d.name}: vídeo sem aceleração",
                              f"Com o {wanted.title}, aberto, a placa decodifica vídeo no lugar do "
                              "processador.", d.address, "Instalar", ("option", wanted.key, "")))


def _hints(d: Device, out) -> None:
    health = d.extra.get("Saúde", "") if d.bus == "battery" else ""
    if health and int(health[:-1]) < 60:
        out.append(Suggestion(f"battery:{d.address}", INFO, f"{d.name}: bateria gasta",
                              f"Ela guarda {health} da carga de quando era nova.", d.address))
    if d.bus == "thunderbolt" and d.extra.get("Autorizado") == "não":
        out.append(Suggestion(f"thunderbolt:{d.name}", INFO, f"{d.name}: aguardando autorização",
                              "Autorize o aparelho nas configurações do sistema, se ele for seu.",
                              d.address))
    if d.bus == "usb" and d.category == "Armazenamento" and d.extra.get("Velocidade") == "480 Mbit/s":
        out.append(Suggestion(f"usb2:{d.ids}", INFO, f"{d.name}: ligado em USB 2.0",
                              "Se o disco e o computador têm USB 3, outra porta ou outro cabo "
                              "aumenta a velocidade.", d.address))
    if d.bus == "pci" and d.dev_class.startswith("0x0108"):
        now, top = (_read(f"{d.sysfs}/{x}_link_width") for x in ("current", "max"))
        if now.isdigit() and top.isdigit() and 0 < int(now) < int(top):
            out.append(Suggestion(f"pcie:{d.ids}", INFO, f"{d.name}: conexão reduzida",
                                  f"O SSD usa {now} de {top} pistas PCIe. Pode ser limite do encaixe; "
                                  "outro slot M.2 pode ser mais rápido.", d.address))
