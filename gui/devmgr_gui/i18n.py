# SPDX-License-Identifier: LGPL-2.1-only
"""Idiomas da interface: português (texto de origem), inglês e espanhol.

A tradução acontece só na hora de exibir. Os textos que chegam prontos do helper ou do
histórico são reconhecidos pelos modelos de translations.json ("Desfeito: {}").
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache

LANGUAGES = {"auto": "Automático", "pt": "Português", "en": "English", "es": "Español"}
CONFIG_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME")
                          or os.path.expanduser("~/.config"), "devmgr")
SETTINGS = os.path.join(CONFIG_DIR, "settings.json")
DEFAULTS = {"language": "auto", "check_updates": True}
CATALOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "translations.json")


def load_settings() -> dict:
    try:
        with open(SETTINGS) as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    return {k: data[k] if type(data.get(k)) is type(d) else d for k, d in DEFAULTS.items()}


def save_setting(key: str, value) -> None:
    data = {**load_settings(), key: value}
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(SETTINGS, "w") as f:
        json.dump(data, f)


def resolve(choice: str, env=os.environ) -> str:
    """'pt', 'en' ou 'es'. Em 'auto', segue o idioma do sistema."""
    if choice in ("pt", "en", "es"):
        return choice
    system = env.get("LC_ALL") or env.get("LC_MESSAGES") or env.get("LANG") or ""
    return system[:2] if system[:2] in ("pt", "es") else "en"


with open(CATALOG, encoding="utf-8") as _f:
    TABLE: dict[str, list[str]] = json.load(_f)

language = resolve(load_settings()["language"])


def set_language(code: str) -> None:
    global language
    language = code
    _translate.cache_clear()


def _literal(template: str) -> int:
    return len(re.sub(r"\{\}|\W", "", template))


# Os modelos mais específicos primeiro.
_PATTERNS = [(re.compile("(.*?)".join(map(re.escape, k.split("{}"))), re.S), k)
             for k in sorted((k for k in TABLE if "{}" in k), key=_literal, reverse=True)]
_SPLIT = (r"(\n\n)", r"(\n)", r"( · )", r"((?<=\.) (?=[A-ZÀ-Ú]))")


@lru_cache(maxsize=4096)
def _translate(text: str, depth: int) -> str:
    column = 0 if language == "en" else 1
    if text in TABLE:
        return TABLE[text][column]
    if depth > 4:
        return text
    lower = text[:1].lower() + text[1:]  # frase do catálogo com a inicial em maiúscula
    if lower in TABLE:
        out = TABLE[lower][column]
        return out[:1].upper() + out[1:]
    for separator in _SPLIT[:2]:
        parts = re.split(separator, text)
        if len(parts) > 1:
            return "".join(_translate(p, depth + 1) for p in parts)
    for pattern, key in _PATTERNS:
        if m := pattern.fullmatch(text):
            out = TABLE[key][column].split("{}")
            values = [_translate(g, depth + 1) for g in m.groups()]
            # Um valor com várias frases sem tradução é sinal de modelo errado.
            if any(g == v and re.search(_SPLIT[3], g) for g, v in zip(m.groups(), values)):
                continue
            return "".join(x + y for x, y in zip(out, values + [""]))
    for separator in _SPLIT[2:]:
        parts = re.split(separator, text)
        if len(parts) > 1:
            return "".join(_translate(p, depth + 1) for p in parts)
    return text


def tr(text: str) -> str:
    """Texto em português -> idioma escolhido. O que não for reconhecido fica como está."""
    if not text or language == "pt":
        return text
    return _translate(text, 0)
