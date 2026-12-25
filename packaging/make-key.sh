#!/bin/sh
# SPDX-License-Identifier: LGPL-2.1-only
# Cria a chave que assina os releases. Rode você mesmo: a senha é sua.
# A chave privada fica no seu chaveiro do GnuPG; só a pública entra no repositório.
set -eu
cd "$(dirname "$0")/.."
ID="devmgr releases"
if ! gpg --list-secret-keys "$ID" >/dev/null 2>&1; then
    gpg --quick-generate-key "$ID" ed25519 sign 3y
fi
gpg --export "$ID" > data/release/devmgr-release.gpg
gpg --fingerprint "$ID"
echo "Chave pública gravada em data/release/devmgr-release.gpg."
echo "Guarde uma cópia da chave privada fora deste computador:"
echo "  gpg --export-secret-keys --armor \"$ID\" > devmgr-chave-privada.asc"
