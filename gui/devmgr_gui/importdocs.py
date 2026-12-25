# SPDX-License-Identifier: LGPL-2.1-only
"""Lê a documentação de um repositório importado e explica falhas de compilação.

Nada do que está escrito no repositório é executado: daqui saem só nomes de pacotes,
o trecho de instalação para a pessoa ler e avisos.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from devmgr_core import validate as v

LIMIT = 200_000


@dataclass
class Analysis:
    documents: list[str] = field(default_factory=list)
    packages: list[str] = field(default_factory=list)     # citados em "apt install"
    instructions: str = ""                                # trecho sobre instalação
    scripts: list[str] = field(default_factory=list)      # instaladores próprios, não executados
    depends: list[str] = field(default_factory=list)      # BUILD_DEPENDS do dkms.conf
    subfolders: list[str] = field(default_factory=list)   # onde há outro módulo


def _read(path: str) -> str:
    if os.path.islink(path):
        return ""
    try:
        with open(path, errors="replace") as f:
            return f.read(LIMIT)
    except OSError:
        return ""


def apt_packages(text: str, kernel: str) -> list[str]:
    out: dict[str, None] = {}
    text = re.sub(r"\\\r?\n", " ", text)
    text = re.sub(r"\$\(\s*uname\s+-r\s*\)|`\s*uname\s+-r\s*`|\$\{?KVER\}?", kernel, text)
    for m in re.finditer(r"\b(?:apt|apt-get|aptitude)\s+(?:-\S+\s+)*install\s+([^\n#;&|`<>]+)",
                         text):
        for word in m[1].split():
            word = word.strip("\"',()")
            if word.startswith("-"):
                continue
            if not v.ok(v.RE_PACKAGE, word):
                break                       # começou o texto em volta do comando
            out.setdefault(word)
    return list(out)


def install_section(text: str, lines: int = 40) -> str:
    """O trecho sob um título sobre instalação ou requisitos."""
    out: list[str] = []
    level = 0
    for line in text.splitlines():
        head = re.match(r"^(#+)\s+(.*)", line)
        if head and level and len(head[1]) <= level:
            level = 0
        if head and not level and re.search(
                r"install|instala|build|compil|depend|requi|prereq", head[2], re.I):
            level = len(head[1])
        if level:
            out.append(line)
        if len(out) >= lines:
            break
    return "\n".join(out).strip()


def analyze(path: str, kernel: str) -> Analysis:
    a = Analysis()
    names = sorted(os.listdir(path))
    docs = [n for n in names if re.match(r"(readme|install|building)[\w\-]*(\.(md|txt|rst|markdown))?$", n, re.I)]
    if os.path.isdir(f"{path}/docs") and not os.path.islink(f"{path}/docs"):
        docs += [f"docs/{n}" for n in sorted(os.listdir(f"{path}/docs"))
                 if re.match(r"(readme|install|build).*\.(md|txt|rst)$", n, re.I)]
    for name in docs:
        text = _read(os.path.join(path, name))
        if not text:
            continue
        a.documents.append(name)
        a.packages += [x for x in apt_packages(text, kernel) if x not in a.packages]
        a.instructions = a.instructions or install_section(text)
    a.scripts = [n for n in names if re.match(r".*(install|setup|build).*\.(sh|run|py)$", n, re.I)]
    for m in re.finditer(r'^BUILD_DEPENDS\[\d+\]="?([\w\-]+)', _read(f"{path}/dkms.conf"), re.M):
        a.depends.append(m[1])
    for name in names:
        sub = os.path.join(path, name)
        if os.path.isdir(sub) and not os.path.islink(sub) and (
                os.path.isfile(f"{sub}/dkms.conf")
                or re.search(r"^\s*obj-", _read(f"{sub}/Makefile"), re.M)):
            a.subfolders.append(name)
    return a


HEADERS = {"openssl/": "libssl-dev", "libelf.h": "libelf-dev", "gelf.h": "libelf-dev",
           "ncurses.h": "libncurses-dev", "libudev.h": "libudev-dev",
           "libusb": "libusb-1.0-0-dev", "usb.h": "libusb-1.0-0-dev", "pci/pci.h": "libpci-dev",
           "zlib.h": "zlib1g-dev", "dwarf.h": "libdw-dev"}
COMMANDS = {"gcc": "build-essential", "make": "build-essential", "cc": "build-essential",
            "flex": "flex", "bison": "bison", "bc": "bc", "pahole": "dwarves", "rsync": "rsync",
            "xxd": "xxd", "perl": "perl", "python3": "python3", "zstd": "zstd", "lz4": "lz4",
            "wget": "wget", "curl": "curl", "patch": "patch"}


@dataclass
class Problem:
    text: str
    packages: list[str] = field(default_factory=list)
    other_version: bool = False       # vale procurar outro ramo ou tag


def diagnose_build(log: str) -> list[Problem]:
    """Explica um registro de compilação que falhou."""
    out: list[Problem] = []
    packages: dict[str, None] = {}
    for m in re.finditer(r"fatal error: ([\w./\-]+): No such file", log):
        header = m[1]
        found = next((p for k, p in HEADERS.items() if header == k or header.startswith(k)), "")
        if found:
            packages.setdefault(found)
        elif re.match(r"(linux|asm|net|media|drm|sound|uapi|crypto)/", header):
            out.append(Problem(f"O kernel em uso não tem o arquivo {header}: o código foi feito "
                               "para outra versão do kernel.", other_version=True))
        else:
            out.append(Problem(f"Falta o arquivo {header}, que não vem de um pacote conhecido."))
    for m in re.finditer(r"(?:^|: )([\w.\-]+): (?:command )?not found", log, re.M):
        if m[1] in COMMANDS:
            packages.setdefault(COMMANDS[m[1]])
    if packages:
        out.insert(0, Problem("Faltam programas ou bibliotecas para compilar.", list(packages)))
    if re.search(r"implicit declaration of function|has no member named|incompatible pointer "
                 r"type|too (few|many) arguments to function|unknown type name|"
                 r"undeclared \(first use", log):
        out.append(Problem("O código não acompanha as mudanças deste kernel. Outra versão do "
                           "repositório pode compilar.", other_version=True))
    if "unrecognized command-line option" in log or "unrecognized command line option" in log:
        out.append(Problem("O compilador é diferente do usado para compilar o kernel.",
                           ["build-essential"]))
    if not out:
        out.append(Problem("A causa não foi reconhecida. Leia o registro acima e a documentação "
                           "do repositório.", other_version=True))
    unique = {p.text: p for p in out}
    return list(unique.values())
