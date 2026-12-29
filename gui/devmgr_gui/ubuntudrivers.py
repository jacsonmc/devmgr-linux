# SPDX-License-Identifier: LGPL-2.1-only
"""Drivers que o Ubuntu e as derivadas indicam, pela ferramenta ubuntu-drivers.

Só consulta, sem privilégios. A instalação segue o mesmo caminho dos demais pacotes.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass

from devmgr_core import distro

from .hardware import SBIN_ENV

# driver   : nvidia-driver-620-open - distro non-free recommended
_DRIVER = re.compile(r"^driver\s*: ([a-z0-9][a-z0-9+.\-]+) - (.+)$")


@dataclass(frozen=True)
class Driver:
    package: str
    free: bool = False
    recommended: bool = False


def parse(text: str) -> dict[str, list[Driver]]:
    """{modalias: drivers}. Os que já vêm no kernel (builtin) ficam de fora."""
    out: dict[str, list[Driver]] = {}
    modalias = ""
    for line in text.splitlines():
        if line.startswith("== "):
            modalias = ""
        elif line.startswith("modalias :"):
            modalias = line.partition(":")[2].strip()
        elif modalias and (m := _DRIVER.match(line)):
            flags = m[2].split()
            if "builtin" not in flags and not m[1].startswith("xserver-"):
                out.setdefault(modalias, []).append(
                    Driver(m[1], "free" in flags, "recommended" in flags))
    return out


def detect(system: distro.Distro) -> dict[str, list[Driver]]:
    tool = shutil.which("ubuntu-drivers", path=SBIN_ENV["PATH"])
    if system.base != "ubuntu" or not tool:
        return {}
    try:
        result = subprocess.run([tool, "devices"], capture_output=True, text=True,
                                env=SBIN_ENV, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return {}
    return parse(result.stdout) if result.returncode == 0 else {}
