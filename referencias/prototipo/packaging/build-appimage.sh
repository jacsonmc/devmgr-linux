#!/bin/sh
# Gera o AppImage da GUI (sem privilégios). Rode em um Debian estável.
# Requer: appimagetool (https://github.com/AppImage/appimagetool/releases)
# A GUI usa python3-gi, GTK4 e libadwaita do sistema hospedeiro; para um
# AppImage totalmente autocontido, troque por um bundle com python-appimage.
set -e
cd "$(dirname "$0")/.."
APPDIR=build/DevMgr.AppDir
rm -rf "$APPDIR" && mkdir -p "$APPDIR/usr/lib/devmgr"

cp -r gui/devmgr_gui "$APPDIR/usr/lib/devmgr/"

cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
export PYTHONPATH="$HERE/usr/lib/devmgr:$PYTHONPATH"
if ! busctl --system status org.devmgr.Helper >/dev/null 2>&1; then
  echo "Aviso: devmgr-helper não instalado; apenas visualização disponível." >&2
fi
exec /usr/bin/python3 -m devmgr_gui "$@"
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
