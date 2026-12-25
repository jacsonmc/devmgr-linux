# SPDX-License-Identifier: LGPL-2.1-only
"""Qual distribuição é esta: o Debian ou uma derivada dele."""
from __future__ import annotations

import os
import shlex
from dataclasses import dataclass


@dataclass(frozen=True)
class Distro:
    id: str = ""
    name: str = "Linux"
    version: str = ""
    codename: str = ""
    like: tuple[str, ...] = ()

    @property
    def is_debian(self) -> bool:
        """Só no próprio Debian o aplicativo mexe em componentes e repositórios de fabricantes."""
        return self.id == "debian"

    @property
    def base(self) -> str:
        """'debian', 'ubuntu' ou '' (fora da família)."""
        if self.id == "ubuntu" or "ubuntu" in self.like:
            return "ubuntu"
        return "debian" if self.id == "debian" or "debian" in self.like else ""

    @property
    def label(self) -> str:
        return f"{self.name} {self.version}".strip()


def parse(text: str) -> Distro:
    values: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, raw = line.partition("=")
        if sep and key.isidentifier():
            try:
                values[key] = " ".join(shlex.split(raw))
            except ValueError:
                values[key] = raw.strip("\"'")
    ident = values.get("ID", "").lower()
    name = values.get("NAME", "").removesuffix(" GNU/Linux") or ident.capitalize() or "Linux"
    return Distro(ident, name, values.get("VERSION_ID", ""), values.get("VERSION_CODENAME", ""),
                  tuple(values.get("ID_LIKE", "").lower().split()))


def detect(root: str = "") -> Distro:
    for path in ("/etc/os-release", "/usr/lib/os-release"):
        if os.path.exists(root + path):
            with open(root + path, errors="replace") as f:
                return parse(f.read())
    return Distro()
