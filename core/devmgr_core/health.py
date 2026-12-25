# SPDX-License-Identifier: LGPL-2.1-only
"""Saúde de discos (SMART, NVMe) e temperaturas. Sem números de série na saída."""
from __future__ import annotations

import glob
import json
import os
import re

HOT_DISK = 60        # °C
WORN = 90            # % da vida útil de um SSD


def parse_smart(data: dict, device: str) -> dict | None:
    """Resume a saída de 'smartctl -j -H -A -i'. None quando o disco não informa nada."""
    if not isinstance(data, dict):
        return None
    nvme = data.get("nvme_smart_health_information_log") or {}
    attrs = {a.get("id"): (a.get("raw") or {}).get("value", 0)
             for a in (data.get("ata_smart_attributes") or {}).get("table", [])}
    passed = (data.get("smart_status") or {}).get("passed")
    out = {"device": device, "model": data.get("model_name", ""), "passed": passed,
           "temperature": (data.get("temperature") or {}).get("current"),
           "hours": (data.get("power_on_time") or {}).get("hours"),
           "wear": nvme.get("percentage_used"), "media_errors": nvme.get("media_errors", 0),
           "reallocated": attrs.get(5, 0), "pending": attrs.get(197, 0),
           "critical": nvme.get("critical_warning", 0)}
    empty = passed is None and out["temperature"] is None and not nvme and not attrs
    return None if empty else out


def problems(disk: dict) -> list[str]:
    out = []
    if disk.get("passed") is False or disk.get("critical"):
        out.append("O próprio disco informa que está falhando. Faça backup agora e troque-o.")
    if disk.get("reallocated") or disk.get("pending") or disk.get("media_errors"):
        out.append(f"Há setores com defeito (realocados: {disk.get('reallocated', 0)}, "
                   f"pendentes: {disk.get('pending', 0)}, erros de mídia: "
                   f"{disk.get('media_errors', 0)}). Faça backup.")
    if (disk.get("wear") or 0) >= WORN:
        out.append(f"O SSD já usou {disk['wear']}% da vida útil prevista.")
    if (disk.get("temperature") or 0) >= HOT_DISK:
        out.append(f"O disco está a {disk['temperature']} °C. Melhore a ventilação.")
    return out


def _value(path: str) -> int | None:
    try:
        with open(path) as f:
            return int(f.read())
    except (OSError, ValueError):
        return None


def temperatures(root: str = "/sys/class/hwmon") -> list[dict]:
    """[{chip, label, celsius, limit}] dos sensores que o kernel expõe."""
    out = []
    for hw in sorted(glob.glob(f"{root}/hwmon*")):
        try:
            with open(f"{hw}/name") as f:
                chip = f.read().strip()
        except OSError:
            continue
        for path in sorted(glob.glob(f"{hw}/temp*_input")):
            base = path.removesuffix("_input")
            milli = _value(path)
            if milli is None or not -40_000 < milli < 150_000:
                continue
            try:
                with open(f"{base}_label") as f:
                    name = f.read().strip()
            except OSError:
                name = re.sub(r"\D", "", os.path.basename(base))
            # Limites zerados ou absurdos são comuns e são ignorados.
            limit = next((x // 1000 for x in (_value(f"{base}_crit"), _value(f"{base}_max"))
                          if x and 40_000 <= x < 150_000), None)
            out.append({"chip": chip, "label": name, "celsius": milli // 1000, "limit": limit})
    return out


def parse_smart_output(text: str, device: str) -> dict | None:
    try:
        return parse_smart(json.loads(text), device)
    except ValueError:
        return None
