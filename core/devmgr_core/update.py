# SPDX-License-Identifier: LGPL-2.1-only
"""Atualização do próprio aplicativo pelas versões publicadas no GitHub.

Os endereços são montados aqui: nada do que vem da resposta do GitHub vira URL.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import json
import re
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

from . import net

REPO = "jacsonmc/devmgr-linux"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGE = f"https://github.com/{REPO}/releases/latest"
PACKAGES = ("devmgr-helper", "devmgr")
SUMS = "SHA256SUMS"
SIGNATURE = "SHA256SUMS.asc"
# Chave pública dos releases. Quando instalada, só se aceita release assinado por ela.
KEYRING = "/usr/share/devmgr/release/devmgr-release.gpg"
LIMIT = 50 * 1024 * 1024


@dataclass
class Release:
    version: str
    notes: str = ""


def parse_version(text: str) -> tuple[int, int, int]:
    m = re.fullmatch(r"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})", text or "")
    if not m:
        raise ValueError(f"Versão inválida: {text!r}")
    return int(m[1]), int(m[2]), int(m[3])


def is_newer(candidate: str, current: str) -> bool:
    return parse_version(candidate) > parse_version(current)


def package_file(package: str, version: str) -> str:
    return f"{package}_{version}_all.deb"


def asset_url(version: str, name: str) -> str:
    return f"https://github.com/{REPO}/releases/download/v{version}/{name}"


def allowed(url: str) -> bool:
    parts = urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and (host in ("github.com", "api.github.com")
                                        or host.endswith(".githubusercontent.com"))


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl):
            raise RuntimeError("O download foi redirecionado para um endereço não permitido.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def get(url: str, limit: int = LIMIT, timeout: int = 30) -> bytes:
    if not allowed(url):
        raise RuntimeError("Endereço de atualização não permitido.")
    request = urllib.request.Request(url, headers={"User-Agent": "devmgr"})
    try:
        with urllib.request.build_opener(_Redirect).open(request, timeout=timeout) as response:
            data = response.read(limit + 1)
    except OSError as e:
        raise RuntimeError(f"Não consegui acessar o GitHub: {e}" + net.hint(url)) from None
    if len(data) > limit:
        raise RuntimeError("O arquivo de atualização é grande demais.")
    return data


def latest(fetch=get) -> Release:
    """A versão publicada mais recente (rascunhos e prévias ficam de fora)."""
    data = json.loads(fetch(API, 1024 * 1024))
    tag = data.get("tag_name", "")
    parse_version(tag)
    return Release(tag.removeprefix("v"), str(data.get("body") or ""))


def parse_sums(text: str) -> dict[str, str]:
    return {m[2]: m[1] for m in re.finditer(r"^([0-9a-f]{64})[ \t]+\*?([\w.+~\-]+)$", text, re.M)}


def verify_signature(data: bytes, signature: bytes, keyring: str) -> None:
    # O Debian 13 traz o sqv (usado pelo APT); as demais, o gpgv. Os argumentos são iguais.
    tool = shutil.which("sqv") or shutil.which("gpgv")
    if not tool:
        raise RuntimeError("Instale o pacote sqv ou gpgv para conferir a assinatura.")
    with tempfile.TemporaryDirectory() as folder:
        files = []
        for name, content in (("sig", signature), ("data", data)):
            files.append(os.path.join(folder, name))
            with open(files[-1], "wb") as f:
                f.write(content)
        result = subprocess.run([tool, "--keyring", keyring, *files], capture_output=True,
                                timeout=60)
    if result.returncode:
        raise RuntimeError("A assinatura do release não confere. Nada foi instalado.")


def download(version: str, fetch=get) -> dict[str, bytes]:
    """{arquivo: conteúdo} dos dois pacotes, já conferidos com o SHA256SUMS."""
    parse_version(version)
    listing = fetch(asset_url(version, SUMS), 64 * 1024)
    if os.path.exists(KEYRING):
        verify_signature(listing, fetch(asset_url(version, SIGNATURE), 64 * 1024), KEYRING)
    sums = parse_sums(listing.decode("ascii", "replace"))
    out = {}
    for package in PACKAGES:
        name = package_file(package, version)
        if name not in sums:
            raise RuntimeError(f"A versão {version} não publica a soma de {name}.")
        data = fetch(asset_url(version, name), LIMIT)
        if hashlib.sha256(data).hexdigest() != sums[name]:
            raise RuntimeError(f"A soma SHA-256 de {name} não confere. Nada foi instalado.")
        out[name] = data
    return out
