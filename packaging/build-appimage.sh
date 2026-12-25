#!/bin/sh
# SPDX-License-Identifier: LGPL-2.1-only
# Gera o AppImage da GUI (sem privilégios). Rode em um Debian estável.
# Requer: appimagetool (https://github.com/AppImage/appimagetool/releases)
# A GUI usa python3-gi, GTK4 e libadwaita do sistema hospedeiro; para um
# AppImage totalmente autocontido, troque por um bundle com python-appimage.
set -e
cd "$(dirname "$0")/.."
APPDIR=build/DevMgr.AppDir
rm -rf "$APPDIR" && mkdir -p "$APPDIR/usr/lib/devmgr"

cp -r gui/devmgr_gui core/devmgr_core "$APPDIR/usr/lib/devmgr/"
find "$APPDIR" -name __pycache__ -prune -exec rm -rf {} +

cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
export PYTHONPATH="$HERE/usr/lib/devmgr:$PYTHONPATH"
exec /usr/bin/python3 -P -m devmgr_gui "$@"
EOF
chmod 755 "$APPDIR/AppRun"

cat > "$APPDIR/devmgr.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Gerenciador de Dispositivos
Exec=AppRun
Icon=devmgr
Categories=System;Settings;HardwareSettings;
EOF
cp packaging/appimage/devmgr.svg "$APPDIR/devmgr.svg"

ARCH=x86_64 appimagetool "$APPDIR" build/DevMgr-x86_64.AppImage
