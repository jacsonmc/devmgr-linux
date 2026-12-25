# SPDX-License-Identifier: LGPL-2.1-only
"""Extrai do código os textos que aparecem na janela (modelos com {} nos valores)."""
import ast
import glob
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ("gui/devmgr_gui/*.py", "core/devmgr_core/*.py", "helper/devmgr-helper")
SKIP_FILES = ("i18n.py", "nvidia_ids.py", "recover.py")   # recover.py tem os próprios textos


def _docstrings(tree):
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef)) and body \
                and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            yield id(body[0].value)


def extract() -> dict[str, str]:
    """{modelo: 'arquivo:linha'} de toda frase em português (com espaço ou acento)."""
    out = {}
    for pattern in FILES:
        for path in sorted(glob.glob(os.path.join(ROOT, pattern))):
            if path.endswith(SKIP_FILES):
                continue
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            skip = set(_docstrings(tree))
            for node in ast.walk(tree):
                if isinstance(node, ast.JoinedStr):
                    skip.update(id(c) for c in ast.walk(node) if c is not node)
            for node in ast.walk(tree):
                if id(node) in skip:
                    continue
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    text = node.value
                elif isinstance(node, ast.JoinedStr):
                    text = "".join(v.value if isinstance(v, ast.Constant) else "{}"
                                   for v in node.values)
                else:
                    continue
                if len(re.sub(r"\{\}|[\W\d_]", "", text)) >= 3:
                    out.setdefault(text, f"{os.path.relpath(path, ROOT)}:{node.lineno}")
    return out


if __name__ == "__main__":
    for text, where in extract().items():
        if re.search(r"[À-ú]| |^[A-ZÀ-Ú][a-zà-ú]{2,}", text):
            print(repr(text))
