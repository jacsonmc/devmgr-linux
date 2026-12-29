# SPDX-License-Identifier: LGPL-2.1-only
"""Importação de código-fonte: baixar, revisar e compilar como teste.

Tudo aqui roda como o usuário comum. O helper baixa de novo o mesmo commit por
conta própria; nada desta cópia é instalado.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field

from devmgr_core import licenses, net, validate as v

from .hardware import Device, matching_devices, parse_modinfo, run

CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"),
                     "devmgr", "src")
GIT = ["git", "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
       "-c", "core.hooksPath=/dev/null", "-c", "credential.helper="]


def _run(args: list[str], log=lambda _l: None, timeout: int = 900) -> str:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C.UTF-8", "LANGUAGE": "C",
           "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}
    proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, errors="replace", env=env)
    lines = []
    for line in proc.stdout:
        lines.append(line)
        log(line.rstrip())
    if proc.wait(timeout):
        raise RuntimeError("".join(lines[-4:]).strip() or f"{args[0]} falhou")
    return "".join(lines)


def list_refs(url: str) -> list[tuple[str, str]]:
    """[(nome, commit)] com o ramo padrão primeiro, depois ramos e tags recentes."""
    try:
        text = _run([*GIT, "ls-remote", "--symref", url, "HEAD", "refs/heads/*", "refs/tags/*"])
    except RuntimeError as e:
        raise RuntimeError(f"Não consegui ler o repositório. {e}" + net.hint(url)) from None
    return parse_refs(text)


def parse_refs(text: str) -> list[tuple[str, str]]:
    default, heads, tags = "", {}, {}
    for line in text.splitlines():
        if m := re.match(r"ref: refs/heads/(\S+)\tHEAD$", line):
            default = m[1]
        elif m := re.match(r"([0-9a-f]{40})\trefs/heads/(\S+)$", line):
            heads[m[2]] = m[1]
        elif m := re.match(r"([0-9a-f]{40})\trefs/tags/(\S+?)(\^\{\})?$", line):
            tags[m[2]] = m[1]      # a linha ^{} vem depois e aponta para o commit
    names = sorted(heads, key=lambda n: (n != default, n))
    out = [(f"ramo {n}", heads[n]) for n in names]
    return out + [(f"tag {n}", tags[n]) for n in reversed(list(tags))][:40]


@dataclass
class Review:
    url: str
    commit: str
    path: str
    name: str = ""
    version: str = ""
    modules: list[str] = field(default_factory=list)
    generated: bool = False          # o dkms.conf será criado pelo helper
    hooks: dict[str, str] = field(default_factory=dict)
    license: str = ""
    files: int = 0
    warnings: list[str] = field(default_factory=list)
    error: str = ""


def fetch(url: str, commit: str, log=lambda _l: None) -> str:
    v.need(v.RE_COMMIT, commit, "Commit")
    dest = os.path.join(CACHE, commit)
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    git = [*GIT, "-C", dest]
    _run([*git, "init", "-q"], log)
    try:
        _run([*git, "fetch", "-q", "--depth", "1", "--no-tags", url, commit], log)
    except RuntimeError as e:
        raise RuntimeError(f"{e}{net.hint(url)}") from None
    _run([*git, "checkout", "-q", "--detach", "FETCH_HEAD"], log)
    shutil.rmtree(os.path.join(dest, ".git"))
    return dest


def _read(path: str) -> str:
    try:
        with open(path, errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def find_modules(path: str) -> list[str]:
    """Módulos declarados com obj-m no Makefile ou Kbuild da raiz."""
    text = (_read(f"{path}/Kbuild") + "\n" + _read(f"{path}/Makefile")).replace("\\\n", " ")
    out = []
    for m in re.finditer(r"^\s*obj-(?:m|\$\([A-Z0-9_]+\))\s*[:+]?=\s*(.+)$", text, re.M):
        for item in m[1].split("#")[0].split():
            if item.endswith(".o") and v.ok(v.RE_MOD_PATH, item[:-2]) and item[:-2] not in out:
                out.append(item[:-2])
    return out


def review(url: str, commit: str, path: str) -> Review:
    r = Review(url, commit, path)
    r.files = sum(len(f) for _d, _s, f in os.walk(path))
    for name in ("LICENSE", "COPYING", "LICENSE.txt", "LICENSE.md"):
        text = _read(f"{path}/{name}")
        if text:
            r.license = next((label for key, label in (
                ("GNU GENERAL PUBLIC", "GPL"), ("MIT License", "MIT"),
                ("Redistribution and use", "BSD")) if key.lower() in text.lower()), "ver " + name)
            break
    conf = _read(f"{path}/dkms.conf")
    try:
        if conf:
            meta = v.parse_dkms_conf(conf)
            r.name, r.version, r.modules, r.hooks = meta.name, meta.version, meta.modules, meta.hooks
            if not meta.autoinstall:
                r.warnings.append("O dkms.conf não ativa AUTOINSTALL: o driver não será "
                                  "recompilado sozinho em kernels novos.")
        else:
            r.modules = find_modules(path)
            if not r.modules:
                r.error = ("O repositório não tem dkms.conf nem um Makefile de módulo do kernel "
                           "na raiz, então não dá para instalá-lo automaticamente.")
            r.name, r.version = v.generated_name(url, commit)
            r.generated = True
    except ValueError as e:
        r.error = str(e)
    if r.hooks:
        r.warnings.append("Executa scripts próprios como root: " +
                          ", ".join(f"{k} ({x})" for k, x in r.hooks.items()))
    if bad := v.unsafe_symlinks(path):
        r.error = f"O repositório tem links para fora dele: {', '.join(bad[:3])}"
    if os.path.exists(f"{path}/.gitmodules"):
        r.warnings.append("Usa submódulos do Git, que não são baixados.")
    return r


BUILD = r"""
set -e
cd /build
kernelver="$1"; arch="$(uname -m)"; dkms_tree=/var/lib/dkms; source_tree=/usr/src
kernel_source_dir="/lib/modules/$kernelver/build"
if [ -f dkms.conf ]; then
    . ./dkms.conf
    [ -z "$PRE_BUILD" ] || sh -c "./$PRE_BUILD"
    cmd="${MAKE[0]:-make -C $kernel_source_dir M=/build}"
    cmd="${cmd//\/var\/lib\/dkms\/$PACKAGE_NAME\/$PACKAGE_VERSION\/build//build}"
else
    cmd="make -C $kernel_source_dir M=/build modules"
fi
# Como o dkms: só um "make" sem aspas recebe KERNELRELEASE.
case "$cmd" in make*) cmd="make KERNELRELEASE=$kernelver${cmd#make}" ;; esac
echo "\$ $cmd"
eval "$cmd" 2>&1
"""


@dataclass
class BuildResult:
    modules: list[str]
    devices: list[Device]
    license: tuple[str, str] = (licenses.UNKNOWN, "")


def trial_build(path: str, devices: list[Device], log) -> BuildResult:
    """Compila isolado: sem rede, sem a pasta pessoal e sem privilégios."""
    kernel = os.uname().release
    if not os.path.isdir(f"/lib/modules/{kernel}/build"):
        raise RuntimeError(f"Faltam os headers do kernel (pacote linux-headers-{kernel}).")
    work = path + "-build"
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(path, work, symlinks=True)
    args = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session",
            "--ro-bind", "/usr", "/usr", "--ro-bind", "/etc", "/etc",
            "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--bind", work, "/build", "--clearenv", "--setenv", "HOME", "/tmp",
            "--setenv", "LC_ALL", "C.UTF-8", "--setenv", "PATH", "/usr/sbin:/usr/bin",
            "bash", "-c", BUILD, "devmgr", kernel]
    try:
        try:
            _run(args, log)
        except FileNotFoundError:
            raise RuntimeError("Instale o pacote bubblewrap para compilar com isolamento.") from None
        except RuntimeError as e:
            raise RuntimeError(f"A compilação falhou. {e}") from None
        built = [os.path.join(d, f) for d, _s, files in os.walk(work)
                 for f in files if f.endswith(".ko")]
        if not built:
            raise RuntimeError("A compilação terminou sem gerar nenhum módulo.")
        aliases, texts = [], []
        for ko in built:
            info = parse_modinfo(run(["modinfo", ko]))
            aliases += info.get("alias", [])
            texts += info.get("license", [])
        names = sorted(os.path.basename(k)[:-3] for k in built)
        return BuildResult(names, matching_devices(aliases, devices),
                           licenses.of_module(texts))
    finally:
        shutil.rmtree(work, ignore_errors=True)
