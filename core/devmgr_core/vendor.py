# SPDX-License-Identifier: LGPL-2.1-only
"""Repositórios oficiais de fabricantes que o aplicativo sabe ativar.

As chaves vêm no pacote (data/keys) e foram baixadas dos sites dos fabricantes.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

KEY_DIR = "/usr/share/devmgr/keys"


@dataclass(frozen=True)
class Vendor:
    key: str
    title: str
    uri: str                 # {version} é trocado pela versão, quando existe
    suite: str
    components: str
    origin: str              # campo Origin do Release, usado na prioridade
    versions: tuple[str, ...] = ()


VENDORS = {
    "nvidia": Vendor("nvidia", "NVIDIA",
                     "https://developer.download.nvidia.com/compute/cuda/repos/debian13/x86_64",
                     "/", "", "NVIDIA"),
    # A AMD orienta o Debian 13 a usar o repositório do Ubuntu noble. Cada versão
    # do driver fica em um endereço próprio. As anteriores à 31.20 não compilam no kernel
    # 6.12.122 do Debian 13, que mudou a função pci_resize_resource.
    "amd": Vendor("amd", "AMD", "https://repo.radeon.com/amdgpu/{version}/ubuntu",
                  "noble", "main", "repo.radeon.com",
                  ("31.70.1", "31.60", "31.50", "31.40.1", "31.30", "31.20")),
}

# Séries que a NVIDIA publica para o Debian 13. A partir da 615, só existe o
# módulo aberto do kernel.
NVIDIA_OPEN_BRANCHES = ("620", "615", "610", "595", "590")
NVIDIA_CLOSED_BRANCHES = ("610", "595", "590")


def files(vendor: Vendor) -> tuple[str, str, str]:
    """(fonte, chave, prioridade)"""
    return (f"/etc/apt/sources.list.d/devmgr-vendor-{vendor.key}.sources",
            f"/etc/apt/keyrings/devmgr-vendor-{vendor.key}.asc",
            f"/etc/apt/preferences.d/devmgr-vendor-{vendor.key}")


def source_text(vendor: Vendor, version: str) -> str:
    text = (f"# Gerado pelo devmgr\nTypes: deb\nURIs: {vendor.uri.format(version=version)}\n"
            f"Suites: {vendor.suite}\n")
    if vendor.components:
        text += f"Components: {vendor.components}\n"
    return text + f"Architectures: amd64\nSigned-By: {files(vendor)[1]}\n"


def preference_text(vendor: Vendor) -> str:
    # Abaixo do Debian: nada troca de origem sem uma escolha explícita.
    return (f"# Gerado pelo devmgr\nPackage: *\nPin: release o={vendor.origin}\n"
            "Pin-Priority: 50\n")


def active_version(vendor: Vendor, root: str = "") -> str | None:
    """Versão ativa ('' quando o repositório não separa por versão), ou None."""
    try:
        with open(root + files(vendor)[0]) as f:
            text = f.read()
    except OSError:
        return None
    if not vendor.versions:
        return ""
    m = re.search(re.escape(vendor.uri).replace(r"\{version\}", r"([\d.]+)"), text)
    return m[1] if m else None


def key_text(vendor: Vendor) -> str:
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../data/keys")
    for folder in (KEY_DIR, here):
        path = os.path.join(folder, f"{vendor.key}.asc")
        if os.path.exists(path):
            with open(path) as f:
                return f.read()
    raise RuntimeError(f"Chave do repositório {vendor.title} não encontrada.")
