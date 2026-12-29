#!/bin/sh
# SPDX-License-Identifier: LGPL-2.1-only
# Gera build/SHA256SUMS dos pacotes e do .run da versão atual e, se houver chave, a assinatura.
set -eu
cd "$(dirname "$0")/.."
VER=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' core/devmgr_core/__init__.py)
cd build
sha256sum "devmgr-helper_${VER}_all.deb" "devmgr_${VER}_all.deb" \
    "devmgr-${VER}.run" > SHA256SUMS
rm -f SHA256SUMS.asc
if [ -f ../data/release/devmgr-release.gpg ]; then
    gpg --local-user "devmgr releases" --armor --detach-sign SHA256SUMS
    "$(command -v sqv || command -v gpgv)" --keyring ../data/release/devmgr-release.gpg SHA256SUMS.asc SHA256SUMS
    echo "Publique também build/SHA256SUMS.asc."
else
    echo "Sem chave (packaging/make-key.sh): release sem assinatura."
fi
