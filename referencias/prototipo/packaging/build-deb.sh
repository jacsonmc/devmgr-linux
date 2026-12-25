#!/bin/sh
# Gera devmgr-helper_<versão>_all.deb (o componente privilegiado).
set -e
cd "$(dirname "$0")/.."
VER=0.1.0
ROOT=build/devmgr-helper
rm -rf "$ROOT" && mkdir -p "$ROOT/DEBIAN"

install -Dm755 helper/devmgr-helper              "$ROOT/usr/libexec/devmgr-helper"
install -Dm644 data/org.devmgr.Helper.conf       "$ROOT/usr/share/dbus-1/system.d/org.devmgr.Helper.conf"
install -Dm644 data/org.devmgr.Helper.service    "$ROOT/usr/share/dbus-1/system-services/org.devmgr.Helper.service"
install -Dm644 data/devmgr-helper.service        "$ROOT/usr/lib/systemd/system/devmgr-helper.service"
install -Dm644 data/org.devmgr.policy            "$ROOT/usr/share/polkit-1/actions/org.devmgr.policy"

cat > "$ROOT/DEBIAN/control" <<EOF
Package: devmgr-helper
Version: $VER
Architecture: all
Maintainer: devmgr <devmgr@example.org>
Depends: python3, python3-gi, polkitd, dkms, git, kmod, pciutils
Recommends: build-essential, linux-headers-amd64
Section: admin
Priority: optional
Description: Privileged helper for the devmgr device and driver manager
 D-Bus system service, protected by Polkit, that changes device
 drivers, blocks modules and installs DKMS drivers from Git.
EOF

cat > "$ROOT/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
systemctl daemon-reload >/dev/null 2>&1 || true
systemctl reload dbus >/dev/null 2>&1 || true
EOF
chmod 755 "$ROOT/DEBIAN/postinst"

dpkg-deb --build --root-owner-group "$ROOT" "build/devmgr-helper_${VER}_all.deb"
echo "Pacote gerado em build/devmgr-helper_${VER}_all.deb"
