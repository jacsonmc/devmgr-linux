#!/bin/sh
# SPDX-License-Identifier: LGPL-2.1-only
# Monta em build/apt um repositório APT assinado com os pacotes da versão atual.
# Publique o conteúdo de build/apt em um servidor https (GitHub Pages, por exemplo).
set -eu
cd "$(dirname "$0")/.."
VER=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' core/devmgr_core/__init__.py)
KEY=${DEVMGR_KEY:-devmgr releases}
if ! gpg --list-secret-keys "$KEY" >/dev/null 2>&1; then
    echo "Não há chave de assinatura. Rode antes: sh packaging/make-key.sh" >&2
    exit 1
fi
rm -rf build/apt
mkdir -p build/apt
cp "build/devmgr-helper_${VER}_all.deb" "build/devmgr_${VER}_all.deb" build/apt/
cd build/apt
: > Packages
for deb in *.deb; do
    dpkg-deb --field "$deb" >> Packages
    printf 'Filename: ./%s\nSize: %s\nSHA256: %s\n\n' \
        "$deb" "$(stat -c %s "$deb")" "$(sha256sum "$deb" | cut -d' ' -f1)" >> Packages
done
gzip -9nk Packages
{
    printf 'Origin: devmgr\nLabel: devmgr\nSuite: stable\nArchitectures: all amd64\n'
    printf 'Date: %s\nSHA256:\n' "$(LC_ALL=C date -Ru)"
    for f in Packages Packages.gz; do
        printf ' %s %s %s\n' "$(sha256sum "$f" | cut -d' ' -f1)" "$(stat -c %s "$f")" "$f"
    done
} > Release
gpg --local-user "$KEY" --clearsign -o InRelease Release
gpg --export "$KEY" > devmgr-archive-keyring.gpg
echo "Repositório pronto em build/apt"
