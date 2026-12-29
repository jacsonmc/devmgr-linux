#!/bin/sh
# SPDX-License-Identifier: LGPL-2.1-only
# Instalador do devmgr @VER@: este script seguido de um tar.gz com os dois pacotes .deb.
set -eu
VER='@VER@'
SUM='@SUM@'
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PATH

case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in
    pt*) say() { printf '%s\n' "$1"; } ;;
    es*) say() { printf '%s\n' "$3"; } ;;
    *)   say() { printf '%s\n' "$2"; } ;;
esac

die() { say "$@" >&2; exit 1; }

usage() {
    say "Uso: sh devmgr-$VER.run [-y | --list | --extract PASTA | --help]" \
        "Usage: sh devmgr-$VER.run [-y | --list | --extract DIR | --help]" \
        "Uso: sh devmgr-$VER.run [-y | --list | --extract CARPETA | --help]"
}

payload() {
    tail -n +"$(awk '/^__DADOS__$/ { print NR + 1; exit }' "$SELF")" "$SELF"
}

check() {
    [ "$(payload | sha256sum | cut -d' ' -f1)" = "$SUM" ] || die \
        "Arquivo incompleto ou corrompido. Baixe de novo." \
        "The file is incomplete or corrupted. Download it again." \
        "Archivo incompleto o dañado. Descárguelo de nuevo."
}

SELF=$(readlink -f -- "$0")
YES=
CONFIRMED=
while [ $# -gt 0 ]; do
    case "$1" in
        -y|--yes) YES=-y ;;
        --confirmed) CONFIRMED=1 ;;
        --list) check; payload | tar -tzf -; exit 0 ;;
        --extract)
            [ $# -ge 2 ] || { usage >&2; exit 2; }
            check; mkdir -p -- "$2"; payload | tar -xzf - -C "$2" --no-same-owner; exit 0 ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
    shift
done

command -v apt-get >/dev/null 2>&1 || die \
    "Este instalador é para Debian e derivados (precisa do apt-get)." \
    "This installer is for Debian and derivatives (it needs apt-get)." \
    "Este instalador es para Debian y derivados (necesita apt-get)."
check

if [ -z "$YES$CONFIRMED" ]; then
    say "Instalar o devmgr $VER (pacotes devmgr e devmgr-helper)? [s/N]" \
        "Install devmgr $VER (packages devmgr and devmgr-helper)? [y/N]" \
        "¿Instalar devmgr $VER (paquetes devmgr y devmgr-helper)? [s/N]"
    read -r answer || answer=
    case "$answer" in
        [sSyY]*) ;;
        *) die "Nada foi instalado." "Nothing was installed." "No se instaló nada." ;;
    esac
fi

if [ "$(id -u)" -ne 0 ]; then
    # sudo para quem é do grupo de administradores; senão su, com a senha do root.
    if command -v sudo >/dev/null 2>&1 && id -nG | tr ' ' '\n' | grep -qxE 'sudo|wheel|admin'; then
        exec sudo sh "$SELF" --confirmed $YES
    fi
    say "Digite a senha do root." "Enter the root password." "Escriba la contraseña de root."
    quoted=$(printf '%s' "$SELF" | sed "s/'/'\\\\''/g")
    exec su root -c "sh '$quoted' --confirmed $YES"
fi

# Como root: extrai numa pasta nova em que só o root escreve.
umask 022
tmp=$(mktemp -d /tmp/devmgr-run.XXXXXX)
trap 'rm -rf "$tmp"' EXIT
trap 'exit 1' HUP INT TERM
chmod 755 "$tmp"
payload | tar -xzf - -C "$tmp" --no-same-owner
if ! apt-get install $YES "$tmp/devmgr-helper_${VER}_all.deb" "$tmp/devmgr_${VER}_all.deb"; then
    die "A instalação falhou. Se faltaram dependências, rode 'apt-get update' e tente de novo." \
        "Installation failed. If dependencies were missing, run 'apt-get update' and try again." \
        "La instalación falló. Si faltaron dependencias, ejecute 'apt-get update' e inténtelo de nuevo."
fi
say "devmgr $VER instalado. Abra-o pelo menu ou com o comando: devmgr" \
    "devmgr $VER installed. Open it from the menu or with the command: devmgr" \
    "devmgr $VER instalado. Ábralo desde el menú o con el comando: devmgr"
exit 0
__DADOS__
