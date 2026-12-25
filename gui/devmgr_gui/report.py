# SPDX-License-Identifier: LGPL-2.1-only
"""Relatório de hardware e drivers em HTML, Markdown, texto ou JSON."""
from __future__ import annotations

import html
import json
import os
import time

from devmgr_core import __version__, health, licenses

from .i18n import tr

FORMATS = ("html", "md", "txt", "json")


def _driver_info(state, d) -> tuple[str, str]:
    """(versão, licença) do módulo em uso, pelo modinfo."""
    info = state.modinfo.get(d.module or d.driver or "", {})
    if not info:
        return "", ""
    version = (info.get("version") or info.get("vermagic") or [""])[0].split(" ")[0]
    return version, tr(licenses.label(licenses.of_module(info.get("license", []))))


def sections(state) -> list[tuple[str, list[str], list[list[str]]]]:
    """[(título, colunas, linhas)]: a mesma base para todos os formatos."""
    when = lambda ts: time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))  # noqa: E731
    u = os.uname()
    system = [[tr("Distribuição"), state.distro.label], ["Kernel", u.release],
              [tr("Arquitetura"), u.machine],
              ["Secure Boot", tr("Ativo" if state.secure_boot else "Desativado")],
              [tr("Headers do kernel"), tr("Instalado" if state.headers else "não instalado")]]
    devices = [[tr(d.category), d.name or d.ids, d.location, d.ids, d.driver or tr("sem driver"),
                *_driver_info(state, d)] for d in state.devices]
    errors = [[x.name or tr("Sistema"), tr(x.title), str(x.count), when(x.last), x.sample]
              for x in state.diagnostics]
    tips = [[tr(x.title), tr(x.detail)] for x in state.suggestions]
    dkms = [[e.name, e.version, tr(e.status), tr(e.origin), tr(licenses.label(e.license))]
            for e in state.dkms]
    repos = [[x.name, x.detail] for x in state.sources if x.enabled]
    history = [[when(e["time"]), tr(e["summary"]), tr("Desfeita") if e["undone"] else ""]
               for e in reversed(state.history[-50:])]
    disks = [[d["device"], d["model"], str(d.get("temperature") or ""), str(d.get("hours") or ""),
              " ".join(map(tr, health.problems(d))) or tr("Sem alertas")] for d in state.disks]
    temps = [[f"{t['chip']} · {t['label']}", f"{t['celsius']} °C"] for t in state.temperatures]
    all_ = [
        ("Saúde dos discos", ["Dispositivo", "Nome", "°C", "Horas", "Situação"], disks),
        ("Temperaturas", ["Sensor", "Valor"], temps),
        ("Sistema", ["Item", "Valor"], system),
        ("Dispositivos e drivers", ["Categoria", "Nome", "Local", "ID", "Driver", "Versão",
                                    "Licença"], devices),
        ("Erros nos registros", ["Dispositivo", "Problema", "Vezes", "Última", "Registro"], errors),
        ("Sugestões", ["Título", "Detalhe"], tips),
        ("Drivers DKMS", ["Nome", "Versão", "Estado", "Origem", "Licença"], dkms),
        ("Repositórios", ["Nome", "Detalhe"], repos),
        ("Histórico", ["Data", "Alteração", "Situação"], history),
    ]
    return [(tr(t), [tr(c) for c in cols], rows) for t, cols, rows in all_]


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def build(state, fmt: str) -> str:
    title = tr("Relatório de hardware e drivers")
    stamp = f"devmgr {__version__} · {time.strftime('%Y-%m-%d %H:%M')}"
    data = sections(state)
    if fmt == "json":
        return json.dumps({"title": title, "generated": stamp, "sections": [
            {"title": t, "rows": [dict(zip(cols, row)) for row in rows]}
            for t, cols, rows in data]}, ensure_ascii=False, indent=2) + "\n"
    if fmt == "md":
        out = [f"# {title}", "", stamp]
        for t, cols, rows in data:
            if not rows:
                continue
            out += ["", f"## {t}", "", "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
            out += ["| " + " | ".join(map(_cell, r)) + " |" for r in rows]
        return "\n".join(out) + "\n"
    if fmt == "html":
        e = html.escape
        out = ["<!DOCTYPE html>", '<html><head><meta charset="utf-8">', f"<title>{e(title)}</title>",
               "<style>body{font:14px sans-serif;margin:2em}table{border-collapse:collapse;"
               "width:100%}th,td{border:1px solid #ccc;padding:4px 8px;text-align:left;"
               "vertical-align:top}th{background:#eee}</style></head><body>",
               f"<h1>{e(title)}</h1><p>{e(stamp)}</p>"]
        for t, cols, rows in data:
            if not rows:
                continue
            out.append(f"<h2>{e(t)}</h2><table><tr>" + "".join(f"<th>{e(c)}</th>" for c in cols)
                       + "</tr>")
            out += ["<tr>" + "".join(f"<td>{e(str(c))}</td>" for c in r) + "</tr>" for r in rows]
            out.append("</table>")
        return "\n".join([*out, "</body></html>"]) + "\n"
    out = [title, stamp]
    for t, _cols, rows in data:
        if rows:
            out += ["", t.upper()] + [" | ".join(str(c) or "-" for c in r) for r in rows]
    return "\n".join(out) + "\n"
