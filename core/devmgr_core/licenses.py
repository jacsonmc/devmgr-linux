# SPDX-License-Identifier: LGPL-2.1-only
"""Classificação de licenças: aberto, proprietário ou misto."""
from __future__ import annotations

OPEN, CLOSED, MIXED, UNKNOWN = "open", "closed", "mixed", "unknown"
LABEL = {OPEN: "Código aberto", CLOSED: "Proprietário", MIXED: "Misto",
         UNKNOWN: "Licença não informada"}


def of_module(texts: list[str]) -> tuple[str, str]:
    """Licença declarada pelo módulo do kernel (campo license do modinfo)."""
    text = ", ".join(dict.fromkeys(x for x in texts if x))
    if not text:
        return UNKNOWN, ""
    if "NVIDIA" in texts:            # parte dos módulos dela é aberta, o principal não
        return CLOSED, "NVIDIA"
    if all(any(x in t for x in ("GPL", "BSD", "MIT", "MPL")) for t in texts if t):
        return OPEN, text.replace("GPL and additional rights", "GPL e outras")
    if any("GPL" in t for t in texts):
        return MIXED, text
    return CLOSED, text if text != "Proprietary" else ""


def of_section(section: str) -> tuple[str, str]:
    """Palpite pela área do Debian, para pacotes fora do catálogo."""
    area = section.split("/")[0] if "/" in section else "main"
    return (OPEN, "") if area == "main" else (UNKNOWN, "")


def label(license_: tuple[str, str]) -> str:
    kind, detail = license_
    return LABEL[kind] + (f" · {detail}" if detail else "")
