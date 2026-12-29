#!/bin/sh
# SPDX-License-Identifier: LGPL-2.1-only
# Gera devmgr (interface) e devmgr-helper (serviço privilegiado) em build/.
set -eu
cd "$(dirname "$0")/.."
VER=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' core/devmgr_core/__init__.py)
umask 022
rm -rf build/devmgr build/devmgr-helper
mkdir -p build/devmgr/DEBIAN build/devmgr-helper/DEBIAN

doc() {   # pacote: copyright e changelog exigidos pelo Debian
    d="build/$1/usr/share/doc/$1"
    install -Dm644 packaging/copyright "$d/copyright"
    printf '%s (%s) trixie; urgency=medium\n\n  * Versão %s.\n\n -- devmgr <devmgr@example.org>  %s\n' \
        "$1" "$VER" "$VER" "$(LC_ALL=C date -R)" | gzip -9n > "$d/changelog.gz"
    chmod 644 "$d/changelog.gz"
}

# --- helper
R=build/devmgr-helper
install -Dm755 helper/devmgr-helper           "$R/usr/libexec/devmgr-helper"
install -d "$R/usr/share/devmgr/devmgr_core"
install -m644 core/devmgr_core/*.py           "$R/usr/share/devmgr/devmgr_core/"
install -d "$R/usr/share/devmgr/keys"
install -m644 data/keys/*.asc                 "$R/usr/share/devmgr/keys/"
install -Dm644 data/org.devmgr.Helper.conf    "$R/usr/share/dbus-1/system.d/org.devmgr.Helper.conf"
install -Dm644 data/org.devmgr.Helper.service "$R/usr/share/dbus-1/system-services/org.devmgr.Helper.service"
install -Dm644 data/devmgr-helper.service     "$R/usr/lib/systemd/system/devmgr-helper.service"
install -Dm644 data/org.devmgr.policy         "$R/usr/share/polkit-1/actions/org.devmgr.policy"
install -Dm755 data/devmgr-initramfs-hook     "$R/usr/share/initramfs-tools/hooks/devmgr"
install -d "$R/usr/share/devmgr/release"
for key in data/release/*.gpg; do
    [ ! -f "$key" ] || install -m644 "$key" "$R/usr/share/devmgr/release/"
done
install -d "$R/usr/sbin"
cat > "$R/usr/sbin/devmgr-recover" <<'EOF'
#!/bin/sh
PYTHONPATH=/usr/share/devmgr exec /usr/bin/python3 -P -m devmgr_core.recover "$@"
EOF
chmod 755 "$R/usr/sbin/devmgr-recover"
doc devmgr-helper
cat > "$R/DEBIAN/control" <<EOF
Package: devmgr-helper
Version: $VER
Architecture: all
Maintainer: devmgr <devmgr@example.org>
Depends: python3, python3-gi, polkitd, dkms, git, ca-certificates, kmod, openssl, mokutil, udev, sqv | gpgv
Recommends: smartmontools, build-essential, linux-headers-amd64 | linux-headers-generic
Section: admin
Priority: optional
Description: privileged helper for the devmgr device and driver manager
 D-Bus system service, protected by Polkit, that changes device drivers,
 blocks modules, installs driver packages, manages APT sources and
 installs DKMS drivers from Git. Every change is recorded so it can be
 undone.
EOF
cat > "$R/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = configure ] && [ -d /run/systemd/system ]; then
    systemctl daemon-reload || true
    # Na atualização feita pelo próprio helper, ele termina sozinho depois de responder.
    [ -e /run/devmgr-self-update ] || systemctl stop devmgr-helper.service || true
    systemctl reload dbus.service || true
fi
EOF
cat > "$R/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = purge ]; then
    rm -rf /var/lib/devmgr
fi
EOF
chmod 755 "$R/DEBIAN/postinst" "$R/DEBIAN/postrm"

# --- interface
R=build/devmgr
install -d "$R/usr/share/devmgr/devmgr_gui"
install -m644 gui/devmgr_gui/*.py gui/devmgr_gui/*.css gui/devmgr_gui/*.json "$R/usr/share/devmgr/devmgr_gui/"
install -Dm644 data/org.devmgr.Gui.desktop   "$R/usr/share/applications/org.devmgr.Gui.desktop"
install -Dm644 packaging/appimage/devmgr.svg "$R/usr/share/icons/hicolor/scalable/apps/org.devmgr.Gui.svg"
install -d "$R/usr/bin"
cat > "$R/usr/bin/devmgr" <<'EOF'
#!/bin/sh
PYTHONPATH=/usr/share/devmgr exec /usr/bin/python3 -P -m devmgr_gui "$@"
EOF
chmod 755 "$R/usr/bin/devmgr"
doc devmgr
cat > "$R/DEBIAN/control" <<EOF
Package: devmgr
Version: $VER
Architecture: all
Maintainer: devmgr <devmgr@example.org>
Depends: python3, python3-gi, python3-apt, gir1.2-gtk-4.0, gir1.2-adw-1 (>= 1.5), adwaita-icon-theme, librsvg2-common, pciutils, usbutils, kmod, git, devmgr-helper (= $VER)
Recommends: bubblewrap
Section: admin
Priority: optional
Description: device and driver manager for Debian
 Shows the installed hardware and lets the user choose which driver each
 device uses: kernel modules, Debian packages, extra APT repositories or
 source code imported from GitHub.
EOF

for p in devmgr-helper devmgr; do
    dpkg-deb --build --root-owner-group "build/$p" "build/${p}_${VER}_all.deb"
    rm -rf "build/$p"
done

sh packaging/build-run.sh
