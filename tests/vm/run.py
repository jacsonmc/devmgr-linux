#!/usr/bin/python3
# SPDX-License-Identifier: LGPL-2.1-only
"""Testa os pacotes de build/ numa máquina virtual descartável.

    python3 tests/vm/run.py mint   linuxmint-....iso
    python3 tests/vm/run.py ubuntu ubuntu-....-server-cloudimg-amd64.img

Precisa de KVM, qemu-system-x86_64, qemu-img e 7z. As imagens você baixa (e confere) no site
de cada distribuição. Cada execução usa uma pasta nova em ~/.cache/devmgr-vm-tests; nada é
apagado.
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
# Sistemas live: pasta do kernel na ISO, initrd, opções de boot, CPUs e repositórios de
# terceiros que já vêm nela (e que devem mesmo aparecer como extras).
LIVE = {
    "mint": ("casper", "initrd.lz", "boot=casper noprompt username=mint hostname=mint", 4, []),
    "zorin": ("casper", "initrd.zstd", "boot=casper noprompt username=zorin hostname=zorin", 2, ["brave"]),
    "deepin": ("live", "initrd", "boot=live union=overlay", 4, []),
}
GUEST = ("modprobe 9pnet_virtio; mkdir -p /mnt/h; "
         "mount -t 9p -o trans=virtio,msize=262144 host /mnt/h && "
         "python3 -u /mnt/h/guest.py > /mnt/h/console.log 2>&1")


def qemu(work: str, cpus: int, memory: int, extra: list[str]) -> None:
    args = [
        "qemu-system-x86_64", "-enable-kvm", "-cpu", "host", "-smp", str(cpus), "-m", str(memory),
        "-display", "none", "-no-reboot",
        "-device", "ahci,id=ahci",
        "-drive", f"file={work}/sata.img,if=none,id=sata,format=raw",
        "-device", "ide-hd,drive=sata,bus=ahci.0",
        "-virtfs", f"local,path={work}/share,mount_tag=host,security_model=none",
        "-netdev", "user,id=n0", "-device", "e1000e,netdev=n0",
        "-audiodev", "none,id=a0", "-device", "intel-hda", "-device", "hda-duplex,audiodev=a0",
        "-vga", "std", "-serial", f"file:{work}/serial.log", *extra]
    subprocess.run(args, timeout=2700, check=True)


def report(work: str, phase: int) -> int:
    path = f"{work}/share/result{phase}.log"
    lines = open(path, errors="replace").read().splitlines() if os.path.exists(path) else []
    ok = sum(x.startswith("OK ") for x in lines)
    bad = [x for x in lines if x.startswith(("FALHA", "EXCECAO"))]
    done = "FIM" in lines
    print(f"boot {phase}: {ok} OK, {len(bad)} falha(s){'' if done else ', NÃO TERMINOU'}")
    for line in bad:
        print(" ", line[:300])
    return len(bad) + (not done)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("system", choices=[*LIVE, "ubuntu"])
    parser.add_argument("image")
    args = parser.parse_args()
    image = os.path.abspath(args.image)
    with open(f"{ROOT}/core/devmgr_core/__init__.py") as f:
        version = f.read().split('__version__ = "')[1].split('"')[0]
    debs = [f"{ROOT}/build/{n}_{version}_all.deb" for n in ("devmgr-helper", "devmgr")]
    installer = f"{ROOT}/build/devmgr-{version}.run"
    if not all(map(os.path.exists, [image, installer, *debs])):
        sys.exit("Falta a imagem ou os pacotes (rode: sh packaging/build-deb.sh).")

    base = os.path.expanduser("~/.cache/devmgr-vm-tests")
    os.makedirs(base, exist_ok=True)
    work = tempfile.mkdtemp(prefix=f"{args.system}-", dir=base)
    os.makedirs(f"{work}/share")
    for path in [installer, *debs, *(f"{HERE}/{n}" for n in ("guest.py", "user.py", "gui.py"))]:
        shutil.copy(path, f"{work}/share/")
    third = LIVE[args.system][4] if args.system in LIVE else []
    with open(f"{work}/share/config.json", "w") as f:
        json.dump({"version": version, "third_party": third}, f)
    with open(f"{work}/sata.img", "wb") as f:
        f.truncate(64 * 1024 * 1024)
    print("Pasta deste teste:", work, flush=True)

    if args.system in LIVE:
        folder, initrd, options, cpus, _third = LIVE[args.system]
        os.makedirs(f"{work}/boot")
        subprocess.run(["7z", "e", "-y", f"-o{work}/boot", image, f"{folder}/vmlinuz",
                        f"{folder}/{initrd}"], check=True, stdout=subprocess.DEVNULL)
        append = (f"{options} console=ttyS0 systemd.run=\"/bin/sh -c '{GUEST}'\" "
                  "systemd.run_success_action=poweroff systemd.run_failure_action=poweroff")
        qemu(work, cpus, 6144, ["-kernel", f"{work}/boot/vmlinuz", "-initrd", f"{work}/boot/{initrd}",
                                "-append", append, "-cdrom", image])
        return 1 if report(work, 1) else 0

    # Ubuntu: imagem de nuvem instalada, com um segundo boot para os registros do anterior.
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2", "-b", image,
                    f"{work}/system.qcow2", "20G"], check=True)
    os.makedirs(f"{work}/seed")
    # O script per-boot do cloud-init roda nos dois boots.
    with open(f"{work}/seed/user-data", "w") as f:
        f.write("#cloud-config\nwrite_files:\n"
                "  - path: /var/lib/cloud/scripts/per-boot/devmgr.sh\n"
                "    permissions: '0755'\n"
                f"    content: |\n      #!/bin/sh\n      {GUEST}\n      poweroff\n")
    with open(f"{work}/seed/meta-data", "w") as f:
        f.write("instance-id: devmgr\nlocal-hostname: teste\n")
    drives = ["-drive", f"file={work}/system.qcow2,if=none,id=root",
              "-device", "virtio-blk-pci,drive=root,bootindex=1",
              "-blockdev", f"driver=vvfat,node-name=seed,dir={work}/seed,label=CIDATA,read-only=on",
              "-device", "virtio-blk-pci,drive=seed"]
    failures = 0
    for phase in (1, 2):
        qemu(work, 4, 4096, drives)
        failures += report(work, phase)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
