# SPDX-License-Identifier: LGPL-2.1-only
"""Validação de entrada e leitura estática de dkms.conf.

O helper roda como root: tudo o que chega da interface passa por aqui.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

RE_PCI = re.compile(r"[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]")
RE_USB_IF = re.compile(r"\d{1,3}-\d{1,3}(\.\d{1,3}){0,6}:\d{1,3}\.\d{1,3}")
RE_MOD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-]{0,63}")
RE_FOLDER = re.compile(r"(?!\.)[A-Za-z0-9_][A-Za-z0-9_.\-]{0,63}")
RE_MOD_PATH = re.compile(r"(?:[A-Za-z0-9_][\w\-]*/){0,8}[A-Za-z0-9][\w\-]{0,63}")
RE_COMMIT = re.compile(r"[0-9a-f]{40}")
RE_GIT = re.compile(
    r"https://(github\.com|gitlab\.com|codeberg\.org)/"
    r"([A-Za-z0-9][\w.\-]*(?:/[A-Za-z0-9][\w.\-]*)+?)(?:\.git)?/?")
RE_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+~_:\-]{0,63}")
RE_PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.\-]{1,127}(?::[a-z0-9]{2,12})?")
RE_PKG_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+~:\-]{0,127}")
RE_PIN = re.compile(r"[0-9][A-Za-z0-9.+~:\-]{0,127}\*?")
RE_REPO = re.compile(r"[a-z0-9][a-z0-9\-]{0,39}")
RE_URI = re.compile(r"https://[A-Za-z0-9][A-Za-z0-9.\-]*(:\d{1,5})?(/[\w.~+%\-]+)*/?")
RE_SUITE = re.compile(r"[A-Za-z0-9.][\w.\-]*(/[\w.\-]+)*/?")
RE_COMPONENT = re.compile(r"[a-z0-9][\w.\-]*(/[\w.\-]+)*")

RE_USB = re.compile(r"\d{1,3}-\d{1,3}(\.\d{1,3}){0,6}")
RE_PARAM = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}=[A-Za-z0-9_.,:;+/@%!*-]{1,200}")
# Vídeo, memória, pontes e outras partes sem as quais o computador para.
PROTECTED_PCI = ("0x03", "0x05", "0x06", "0x08", "0x0b")
DISABLED = "devmgr-desativado"      # driver_override que nenhum driver atende
COMPONENTS = ("contrib", "non-free", "non-free-firmware")
BACKPORTS = "backports"


def ok(regex: re.Pattern, value: str) -> bool:
    """Casa a string inteira ('$' aceitaria uma quebra de linha no final)."""
    return isinstance(value, str) and regex.fullmatch(value) is not None


def need(regex: re.Pattern, value: str, what: str) -> str:
    if not ok(regex, value) or ".." in value:
        raise ValueError(f"{what} inválido: {value!r}")
    return value


def normalize_git_url(text: str) -> str:
    """Aceita 'dono/repo', URL com ou sem .git e links para /tree/<ramo>."""
    text = text.strip()
    if re.fullmatch(r"[\w.\-]+/[\w.\-]+", text):
        text = "https://github.com/" + text
    text = re.sub(r"^http://", "https://", text)
    text = re.sub(r"^https://www\.", "https://", text)
    text = re.sub(r"^(https://github\.com/[^/]+/[^/#?]+).*$", r"\1", text)
    text = re.sub(r"/-/.*$", "", text).rstrip("/")
    text = re.sub(r"\.git$", "", text)
    if not ok(RE_GIT, text) or ".." in text:
        raise ValueError("Use um endereço https do GitHub, GitLab ou Codeberg.")
    return text


def valid_name(name: str) -> bool:
    return ok(RE_MOD, name)


@dataclass
class DkmsConf:
    name: str
    version: str
    modules: list[str] = field(default_factory=list)
    hooks: dict[str, str] = field(default_factory=dict)
    autoinstall: bool = False


HOOKS = ("PRE_BUILD", "POST_BUILD", "PRE_INSTALL", "POST_INSTALL", "POST_ADD", "POST_REMOVE")


def parse_dkms_conf(text: str) -> DkmsConf:
    """Lê os campos sem executar o arquivo (que é um script de shell)."""
    values: dict[str, str] = {}
    for m in re.finditer(
            r'^[ \t]*([A-Z_]+(?:\[\d+\])?)=("(?:[^"\\]|\\.)*"|\'[^\']*\'|[^\s#]*)', text, re.M):
        values[m[1]] = m[2].strip("\"'")

    def expand(s: str) -> str:
        for _ in range(3):
            s = re.sub(r"\$\{?([A-Z_]+)\}?", lambda m: values.get(m[1], m[0]), s)
        return s

    name, version = expand(values.get("PACKAGE_NAME", "")), expand(values.get("PACKAGE_VERSION", ""))
    if not ok(RE_MOD, name):
        raise ValueError("dkms.conf sem PACKAGE_NAME válido.")
    if not ok(RE_VERSION, version) or ".." in version:
        raise ValueError("dkms.conf sem PACKAGE_VERSION fixo e válido.")
    modules = [expand(v) for k, v in sorted(values.items())
               if k.startswith("BUILT_MODULE_NAME") and v]
    return DkmsConf(name, version, modules or [name],
                    {h: values[h] for h in HOOKS if values.get(h)},
                    values.get("AUTOINSTALL", "").lower() in ("yes", "y", "true", "1"))


def generated_name(url: str, commit: str) -> tuple[str, str]:
    """Nome e versão DKMS para um repositório que não traz dkms.conf."""
    repo = re.sub(r"[^A-Za-z0-9_\-]", "-", url.rstrip("/").rsplit("/", 1)[-1]).strip("-_")[:48]
    return repo or "driver", f"0.git{commit[:12]}"


def generate_dkms_conf(name: str, version: str, modules: list[str]) -> str:
    """dkms.conf mínimo para um módulo que usa o kbuild padrão."""
    out = [f'PACKAGE_NAME="{name}"', f'PACKAGE_VERSION="{version}"',
           'MAKE[0]="make -C ${kernel_source_dir} '
           'M=${dkms_tree}/${PACKAGE_NAME}/${PACKAGE_VERSION}/build modules"',
           'CLEAN="true"', 'AUTOINSTALL="yes"']
    for i, path in enumerate(modules):
        need(RE_MOD_PATH, path, "Módulo")
        folder, mod = os.path.split(path)
        out.append(f'BUILT_MODULE_NAME[{i}]="{mod}"')
        if folder:
            out.append(f'BUILT_MODULE_LOCATION[{i}]="{folder}/"')
        out.append(f'DEST_MODULE_LOCATION[{i}]="/updates/dkms"')
    return "\n".join(out) + "\n"


def unsafe_symlinks(root: str) -> list[str]:
    """Links que apontam para fora da árvore (poderiam vazar arquivos do sistema)."""
    base = os.path.realpath(root)
    bad = []
    for folder, dirs, files in os.walk(root):
        for item in dirs + files:
            path = os.path.join(folder, item)
            if os.path.islink(path):
                target = os.path.realpath(path)
                if target != base and not target.startswith(base + os.sep):
                    bad.append(os.path.relpath(path, root))
    return bad


def parse_apt_changes(text: str) -> tuple[dict[str, tuple[str, str]], set[str]]:
    """Saída de 'apt-get -s': ({pacote: (versão antiga ou '', nova)}, removidos).

    Pacotes de outra arquitetura mantêm o sufixo (libx:i386).
    """
    changes: dict[str, tuple[str, str]] = {}
    removed: set[str] = set()
    for line in text.splitlines():
        if m := re.match(r"Inst (\S+)(?: \[([^\]]*)\])? \((\S+)", line):
            changes[m[1]] = (m[2] or "", m[3])
        elif m := re.match(r"(?:Remv|Purg) (\S+)", line):
            removed.add(m[1])
    return changes, removed - set(changes)


def parse_apt_plan(text: str) -> tuple[set[str], set[str], set[str]]:
    """(novos, atualizados, removidos)."""
    changes, removed = parse_apt_changes(text)
    new = {n for n, (old, _new) in changes.items() if not old}
    return new, set(changes) - new, removed


_FW_FAIL = re.compile(r"(\S+) (\S+?): (?:firmware: failed to load|Direct firmware load for) "
                      r"(\S+)(?: \((-?\d+)\)| failed with error (-?\d+))")
_FW_OK = re.compile(r"\S+ (\S+?): (?:firmware: direct-loading firmware (\S+)"
                    r"|.*loaded firmware version|.*[Ff]inished loading)")


def _fw_family(path: str) -> str:
    """Nome sem a versão final: iwlwifi-x-46.ucode e iwlwifi-x-59.ucode são o mesmo."""
    return re.sub(r"(_ver)?[-_.]?\d[\d_.]*(\.\w+)?$", "", path)


def parse_firmware_errors(text: str) -> list[dict[str, str]]:
    """Arquivos de firmware que o kernel pediu e não achou, por dispositivo.

    Drivers tentam várias versões do mesmo arquivo; se uma delas carregou, as
    tentativas que falharam não são problema.
    """
    failed: dict[tuple[str, str], str] = {}
    loaded: set[tuple[str, str]] = set()
    for line in text.splitlines():
        if m := _FW_FAIL.search(line):
            if (m[4] or m[5]) == "-2":
                failed.setdefault((m[2], _fw_family(m[3])), m[3])
        elif m := _FW_OK.search(line):
            # Sem o nome do arquivo, o sucesso vale para tudo o que o dispositivo pediu.
            loaded.add((m[1], _fw_family(m[2]) if m[2] else "*"))
    return [{"device": dev, "file": path} for (dev, fam), path in failed.items()
            if (dev, fam) not in loaded and (dev, "*") not in loaded]
