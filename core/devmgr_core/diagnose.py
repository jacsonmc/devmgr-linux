# SPDX-License-Identifier: LGPL-2.1-only
"""Erros de hardware nos registros do sistema, classificados por regras fixas.

O helper lê o registro (restrito a administradores) e devolve apenas as linhas que casam
com uma regra, sem endereços de rede, números de série nem caminhos pessoais.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

PROBLEM, INFO = "problem", "info"


@dataclass(frozen=True)
class Rule:
    key: str
    level: str
    pattern: re.Pattern
    title: str
    advice: str
    minimum: int = 1        # menos ocorrências que isso é ruído normal


def _rule(key, level, pattern, title, advice, minimum=1) -> Rule:
    return Rule(key, level, re.compile(pattern, re.I), title, advice, minimum)


# A primeira que casar vale.
RULES = (
    _rule("gpu_hang", PROBLEM, r"GPU HANG|amdgpu.*ring \S+ timeout|NVRM: Xid|nouveau.*(fifo|gr): .*"
          r"(fault|error)|GPU reset begin|flip_done timed out", "A placa de vídeo travou",
          "O driver de vídeo parou de responder. Uma versão mais nova do kernel, do firmware ou "
          "do Mesa costuma corrigir; outro driver é a alternativa."),
    _rule("firmware_crash", PROBLEM, r"Microcode SW error|firmware (has )?crashed|fw crash|"
          r"firmware error detected|Firmware error", "O firmware do aparelho falhou",
          "O programa gravado que o driver carrega no aparelho parou. Reiniciar o driver recupera "
          "na hora; uma versão mais nova do firmware ou do kernel costuma evitar a repetição."),
    _rule("net_timeout", PROBLEM, r"NETDEV WATCHDOG|transmit queue \d+ timed out|tx hang|"
          r"Detected Hardware Unit Hang|Reset adapter", "A placa de rede parou de transmitir",
          "A conexão cai quando isso acontece. Reinicie o driver; se repetir, experimente outro "
          "driver ou uma versão mais nova."),
    _rule("bluetooth", PROBLEM, r"Bluetooth: hci\d+: .*(timeout|tx timeout|failed to|Reading "
          r"\S+ failed)", "O Bluetooth não respondeu",
          "Reiniciar o driver costuma recuperar. Se repetir, atualize o firmware do adaptador."),
    _rule("audio", PROBLEM, r"azx_get_response timeout|no codecs found|snd\S*.*(DSP|codec).*"
          r"(failed|timeout)|sof-audio.*(error|failed)", "O dispositivo de áudio não respondeu",
          "Sem resposta do codec não há som. Reinicie o driver; para placas Intel, o driver SOF e "
          "o pacote firmware-sof-signed são a alternativa."),
    _rule("suspend", PROBLEM, r"PM: .*failed to (suspend|resume|freeze)|PM: dpm_run_callback\(\): "
          r".* returns -|Some devices failed to suspend", "Falha ao suspender ou retomar",
          "Este dispositivo atrapalhou a suspensão. Atualize o driver e o firmware; um BIOS mais "
          "novo também pode corrigir."),
    _rule("probe", PROBLEM, r"probe (of \S+ )?(with driver \S+ )?failed with error -(?!517\b)\d+",
          "O driver não conseguiu iniciar o dispositivo",
          "O driver foi carregado mas recusou o aparelho. Verifique o firmware e experimente outro "
          "driver ou uma versão mais nova do kernel."),
    _rule("disk_io", PROBLEM, r"I/O error, dev |critical (medium|target) error|Unrecovered read "
          r"error|ata\d+(\.\d+)?: (failed command|exception Emask)|nvme\d+: I/O .*timeout|"
          r"EXT4-fs error|BTRFS error|XFS.*(corruption|I/O error)", "Erros de leitura ou gravação",
          "Faça backup agora. Erros assim vêm de disco, cabo ou controlador com defeito: nenhum "
          "driver conserta um disco que está falhando."),
    _rule("usb", PROBLEM, r"device descriptor read/\S+, error|unable to enumerate USB device|"
          r"over-current (condition|change)|device not accepting address",
          "Falhas de comunicação USB",
          "Costuma ser cabo, porta ou falta de energia. Troque de porta ou de cabo; um hub com "
          "fonte própria ajuda em aparelhos que consomem muito."),
    _rule("usb_reset", PROBLEM, r"usb \S+: reset \S+-speed USB device",
          "O aparelho USB está sendo reiniciado repetidamente",
          "Uma ou outra reinicialização é normal; muitas indicam cabo, porta ou energia "
          "insuficiente.", 5),
    _rule("crash", PROBLEM, r"\bBUG: |\bOops: |general protection fault|kernel panic|"
          r"WARNING: CPU: \d+ PID: \d+ at drivers/|soft lockup|hard LOCKUP", "Falha dentro do kernel",
          "Um erro de programação no kernel ou em um módulo. Se for de um driver instalado por "
          "fora (DKMS), volte ao driver do kernel ou atualize-o."),
    _rule("thermal", PROBLEM, r"temperature above threshold|critical temperature|cpu clock "
          r"throttled|thermal.*shutting down", "Superaquecimento",
          "Limpe as ventoinhas e saídas de ar e confira a refrigeração. O sistema reduz a "
          "velocidade ou desliga para se proteger."),
    _rule("hardware_error", PROBLEM, r"\[Hardware Error\]|mce: .*Machine Check|EDAC .*(UE|CE) ",
          "O hardware relatou um erro",
          "Processador, memória ou placa-mãe registraram uma falha. Teste a memória, retire "
          "overclock e, se repetir, procure assistência."),
    _rule("pcie", INFO, r"PCIe Bus Error|AER: .*(Uncorrect|Correct)\w* error",
          "Erros no barramento PCIe",
          "Erros corrigidos esporádicos não afetam o uso. Muitos indicam encaixe, riser ou "
          "economia de energia do PCIe.", 5),
    _rule("acpi", INFO, r"ACPI (BIOS )?Error", "Erros do BIOS (ACPI)",
          "Vêm das tabelas do BIOS e quase sempre são inofensivos. Uma atualização do BIOS pode "
          "eliminá-los.", 10),
    _rule("udev", INFO, r"systemd-udevd.*(timeout|killed|failed)|Spawned process .* timed out",
          "A detecção de um dispositivo demorou ou falhou",
          "Se algum aparelho não aparece, reconecte-o ou reinicie o computador."),
    _rule("service", INFO, r"(bluetoothd|ModemManager|wpa_supplicant|NetworkManager|fwupd|"
          r"thermald|smartd)(\[\d+\])?: .*(failed to|error).*(adapter|device|firmware|hci\d|"
          r"wl\w+|sd[a-z])", "Um serviço de hardware relatou erro",
          "Veja a linha registrada em Detalhes. Reiniciar o computador resolve falhas "
          "passageiras.", 3),
)
BY_KEY = {r.key: r for r in RULES}

# Identificadores de registro lidos além do kernel.
SERVICES = ("bluetoothd", "NetworkManager", "wpa_supplicant", "ModemManager", "systemd-udevd",
            "fwupd", "thermald", "smartd")

_PCI = re.compile(r"\b([0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7])\b")
_XID = re.compile(r"PCI:([0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2})")
_USB = re.compile(r"\busb (\d+-\d+(?:\.\d+)*)")
_NAME = re.compile(r"\b(nvme\d+(?:n\d+)?|sd[a-z]|mmcblk\d+|hci\d+|wl[a-z0-9]+\d|"
                   r"en[pso][a-z0-9]+|eth\d+|wlan\d+)\b")
# Unidade de disquete sem disco (ou que nem existe) gera erros de leitura a cada boot.
_FLOPPY = re.compile(r"\bfd\d\b")
_DRIVER = re.compile(r"^\W*([A-Za-z][\w\-]+)[ :] ?(?:\[drm\] )?(?=[0-9a-f]{4}:|\d+-[\d.]+)")
_REDACT = (
    (re.compile(r"\b[0-9a-f]{2}(?::[0-9a-f]{2}){5}\b", re.I), "xx:xx:xx:xx:xx:xx"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "x.x.x.x"),
    (re.compile(r"\b(?:[0-9a-f]{1,4}:){3,7}:?[0-9a-f]{0,4}\b(?!\.)", re.I), "x::x"),
    (re.compile(r"(SerialNumber:?\s*|serial[= ])\S+", re.I), r"\1***"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "***"),
    (re.compile(r"/home/[^/\s]+"), "~"),
    (re.compile(r"\bcomm:? \S+", re.I), "comm ***"),
    (re.compile(r"\bSSID\b.*"), "SSID ***"),
)


def redact(text: str) -> str:
    for pattern, replacement in _REDACT:
        text = pattern.sub(replacement, text)
    return text.split("\n", 1)[0][:300]


def device_of(line: str) -> tuple[str, str]:
    """(endereço ou nome no kernel, driver) citados em uma linha."""
    driver = m[1] if (m := _DRIVER.match(line)) else ""
    if driver.lower() in ("usb", "pci", "pcieport", "pm"):
        driver = ""
    if m := _PCI.search(line):
        return m[1], driver
    if m := _XID.search(line):
        return m[1] + ".0", "nvidia"
    if m := _USB.search(line):
        return m[1], driver
    if m := _NAME.search(line):
        return m[1], driver
    return "", driver


def analyze(entries: list[tuple[int, str, bool]]) -> list[dict]:
    """[(segundos, linha, é da inicialização anterior)] em eventos agrupados."""
    found: dict[tuple[str, str, bool], dict] = {}
    for when, line, previous in entries:
        rule = next((r for r in RULES if r.pattern.search(line)), None)
        if not rule or (rule.key == "disk_io" and _FLOPPY.search(line)):
            continue
        device, driver = device_of(line)
        event = found.setdefault((rule.key, device, previous), {
            "rule": rule.key, "device": device, "driver": driver, "count": 0, "last": 0,
            "previous": previous, "sample": ""})
        event["count"] += 1
        event["driver"] = event["driver"] or driver
        if when >= event["last"]:
            event["last"], event["sample"] = when, redact(line)
    out = [e for e in found.values() if e["count"] >= BY_KEY[e["rule"]].minimum]
    return sorted(out, key=lambda e: (e["previous"], BY_KEY[e["rule"]].level != PROBLEM, -e["last"]))


def parse_journal(text: str, previous: bool = False) -> list[tuple[int, str, bool]]:
    """Saída de 'journalctl -o json'. Linhas de serviços ganham o nome do serviço na frente."""
    out = []
    for raw in text.splitlines():
        try:
            item = json.loads(raw)
            message = item["MESSAGE"]
            when = int(item.get("__REALTIME_TIMESTAMP", 0)) // 1_000_000
        except (ValueError, KeyError, TypeError):
            continue
        if not isinstance(message, str):
            continue
        ident = item.get("SYSLOG_IDENTIFIER", "")
        if ident and ident != "kernel":
            message = f"{ident}: {message}"
        out.append((when, message, previous))
    return out
