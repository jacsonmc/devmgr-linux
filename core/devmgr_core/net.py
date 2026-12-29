# SPDX-License-Identifier: LGPL-2.1-only
"""Por que não deu para falar com um site: uma explicação para juntar ao erro."""
from __future__ import annotations

import ipaddress
import socket

# Para onde o GitHub redireciona os downloads.
GITHUB_DOWNLOADS = ("release-assets.githubusercontent.com", "objects.githubusercontent.com")


def _in_hosts_file(host: str, path: str) -> bool:
    try:
        with open(path, errors="replace") as f:
            return any(host in line.split("#", 1)[0].split()[1:] for line in f)
    except OSError:
        return False


def _explain(host: str, resolve, hosts_file: str) -> str:
    try:
        found = [x[4][0] for x in resolve(host, 443, type=socket.SOCK_STREAM)]
        public = any(ipaddress.ip_address(a.split("%")[0]).is_global for a in found)
    except socket.gaierror:
        return f"Não consegui encontrar o endereço de {host}. Confira a conexão com a internet e o DNS."
    except (OSError, ValueError):
        return ""
    if public or not found:
        return ""
    if _in_hosts_file(host, hosts_file):
        return (f"{host} está apontando para {found[0]}, que não é um endereço público. "
                "Há uma linha para ele no /etc/hosts: remova-a ou corrija-a.")
    return (f"{host} está apontando para {found[0]}, que não é um endereço público. "
            "Confira o DNS da rede, o proxy ou a VPN.")


def hint(url: str, resolve=socket.getaddrinfo, hosts_file: str = "/etc/hosts") -> str:
    """"\\n" + a explicação para o site de url, ou "" se o endereço dele parece certo."""
    host = url.split("/")[2] if "://" in url else url
    names = [host, *(GITHUB_DOWNLOADS if host == "github.com" else ())]
    for name in names:
        if text := _explain(name, resolve, hosts_file):
            return "\n" + text
    return ""
