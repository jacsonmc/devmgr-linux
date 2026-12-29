#!/bin/sh
# SPDX-License-Identifier: LGPL-2.1-only
# Gera devmgr-VERSÃO.run na pasta dos pacotes (padrão: build/).
set -eu
cd "$(dirname "$0")/.."
VER=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' core/devmgr_core/__init__.py)
DIR=${1:-build}
payload=$(mktemp)
trap 'rm -f "$payload"' EXIT
tar -C "$DIR" --owner=0 --group=0 --mode=0644 -czf "$payload" \
    "devmgr-helper_${VER}_all.deb" "devmgr_${VER}_all.deb"
sum=$(sha256sum "$payload" | cut -d' ' -f1)
sed -e "s/@VER@/$VER/g" -e "s/@SUM@/$sum/g" packaging/run-header.sh | cat - "$payload" > "$DIR/devmgr-${VER}.run"
chmod 755 "$DIR/devmgr-${VER}.run"
echo "Instalador pronto: $DIR/devmgr-${VER}.run"
