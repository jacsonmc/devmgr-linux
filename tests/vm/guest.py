# SPDX-License-Identifier: LGPL-2.1-only
"""Verificações feitas dentro da máquina virtual, como root. Nunca rode no computador real."""
import glob, json, os, shutil, subprocess, sys, time, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = json.load(open(f"{HERE}/config.json"))       # escrito pelo run.py
phase = "2" if os.path.exists("/root/devmgr-fase1") else "1"
out = open(f"{HERE}/result{phase}.log", "w", buffering=1)


def say(*a):
    print(*a, file=out)


def sh(cmd, t=900):
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t, errors="replace")
    return p.returncode, (p.stdout + p.stderr).strip()


def check(name, ok, detail=""):
    say("OK " if ok else "FALHA", name, "" if ok else str(detail)[-1200:])


def helper(method, *args):
    a = " ".join(f"'{x}'" for x in args)
    return sh("gdbus call --system --timeout 800 -d org.devmgr.Helper -o /org/devmgr/Helper "
              f"-m org.devmgr.Helper.{method} {a}")


def section(fn):
    try:
        fn()
    except Exception:
        say("EXCECAO em", fn.__name__, traceback.format_exc()[-1800:])


os.environ["DEBIAN_FRONTEND"] = "noninteractive"
APT = "apt-get -o DPkg::Lock::Timeout=600 -y "


def os_id():
    return sh(". /etc/os-release; echo $ID")[1]


def prepare():
    """Deixa a sessão live parecida com um sistema instalado."""
    sh("systemctl start systemd-udevd dbus.socket dbus.service systemd-journald polkit NetworkManager; "
       "systemctl start systemd-resolved; udevadm trigger; sleep 3; nm-online -q -t 90")
    sh("modprobe -a e1000e snd_hda_intel ahci sd_mod; sleep 3")
    if os_id() == "deepin":
        # A ISO 25.3 desvia github.com no /etc/hosts e a sessão live não traz o repositório principal.
        open("/etc/apt/sources.list.d/deepin-principal.list", "w").write(
            "deb https://community-packages.deepin.com/beige crimson main commercial community\n")


def install():
    say("sistema", sh(". /etc/os-release; echo $ID $VERSION_ID; uname -r; python3 -V")[1])
    say("apt update", sh("apt-get update 2>&1 | tail -3")[1])
    installer = f"{HERE}/devmgr-{CONFIG['version']}.run"
    run_as_user(installer)
    code, text = sh(f"sh {installer} -y </dev/null")
    check("o .run instala os pacotes", code == 0, text)


def run_as_user(installer):
    """Sem root, o .run precisa pedir o sudo ou o su. Comandos falsos anotam o pedido."""
    sh("id tester || useradd -m -s /bin/bash tester")
    folder = "/tmp/pasta com 'aspas' e espaço"
    os.makedirs(folder, exist_ok=True)
    copy = f"{folder}/{os.path.basename(installer)}"
    shutil.copy(installer, copy)
    stub = "/tmp/falsos"
    os.makedirs(stub, exist_ok=True)
    for name in ("sudo", "su"):
        open(f"{stub}/{name}", "w").write(
            f'#!/bin/sh\necho {name} > /tmp/pedido\nfor a; do printf "%s\\n" "$a" >> /tmp/pedido; done\n')
        os.chmod(f"{stub}/{name}", 0o755)
    # O script fixa o PATH; a cópia de teste põe os comandos falsos na frente.
    data = open(copy, "rb").read().replace(b"PATH=/usr/local/sbin:", b"PATH=/tmp/falsos:/usr/local/sbin:", 1)
    open(copy, "wb").write(data)
    for group, expected in ((None, "su"), ("sudo", "sudo")):
        if group:
            sh(f"groupadd -f {group}; usermod -aG {group} tester")
        sh("rm -f /tmp/pedido")
        p = subprocess.run(["runuser", "-u", "tester", "--", "sh", copy], input="s\n",
                           capture_output=True, text=True, timeout=60)
        asked = open("/tmp/pedido").read().splitlines() if os.path.exists("/tmp/pedido") else []
        ok = asked[:1] == [expected]
        if ok and expected == "su":
            # O comando entregue ao su precisa sobreviver ao shell, com aspas e espaços no caminho.
            listed = subprocess.run(["sh", "-c", asked[-1].replace("--confirmed", "--list")],
                                    capture_output=True, text=True)
            ok = "--confirmed" in asked[-1] and ".deb" in listed.stdout
        elif ok:
            ok = asked[1:] == ["sh", copy, "--confirmed"]
        check(f".run como usuário comum pede {expected}", ok, f"{asked} {p.stdout} {p.stderr}")
    sh("gpasswd -d tester sudo")


def bad_hosts():
    """A ISO do Deepin desvia o GitHub: o erro precisa dizer por quê. Depois, corrige."""
    from devmgr_core import update
    lines = open("/etc/hosts").read().splitlines(True)
    bad = [l for l in lines if l.startswith("10.") and "github.com" in l]
    if not bad:
        return
    say("hosts da ISO:", [l.strip() for l in bad])
    try:
        update.download("0.6.1")
        message = "o download funcionou"
    except RuntimeError as e:
        message = str(e)
    check("o erro de rede aponta o /etc/hosts", "/etc/hosts" in message, message)
    open("/etc/hosts", "w").write("".join(l for l in lines if l not in bad))


def base():
    code, text = helper("Version")
    check("helper responde", code == 0 and CONFIG["version"] in text, text)


def state_and_diag():
    from devmgr_gui.backend import Backend
    from devmgr_gui import report
    name = os.path.basename(glob.glob("/sys/class/net/en*")[0])
    nic = os.path.basename(os.path.realpath(f"/sys/class/net/{name}/device"))
    if phase == "1":
        sh(f"echo '<3>e1000e {nic} {name}: Detected Hardware Unit Hang: aa:bb:cc:dd:ee:ff' > /dev/kmsg")
        sh("echo '<3>iwlwifi 0000:02:00.0: Microcode SW error detected.' > /dev/kmsg")
        time.sleep(3)
    code, text = helper("KernelEvents")
    check("lê os registros e esconde MAC", code == 0 and "net_timeout" in text and "aa:bb" not in text, text)
    state = Backend().load()
    say("sistema", state.system, "| dispositivos", len(state.devices), "| apt", state.apt_error or "ok")
    say("  fontes", [(s.name, s.kind, len(s.drivers)) for s in state.sources])
    check("lê o APT", not state.apt_error, state.apt_error)
    check("saúde de disco (SMART emulado)", any(d["passed"] is True for d in state.disks), state.disks)
    own = [s.name for s in state.sources if not any(x in s.name for x in CONFIG["third_party"])]
    check("repositórios da distribuição não são listados como extras", not own, own)
    check("disquete vazio não vira alerta de disco",
          not any("disk_io" in x.key for x in state.diagnostics), [x.key for x in state.diagnostics])
    for f in report.FORMATS:
        open(f"{HERE}/relatorio{phase}.{f}", "w").write(report.build(state, f))
    check("derivada: sem componentes nem backports",
          not any(s.kind != "repo" for s in state.sources), state.sources)


def vendor_drivers():
    """Nas derivadas do Ubuntu, com uma placa NVIDIA simulada: as opções e o plano do APT."""
    from devmgr_core import distro
    from devmgr_gui import aptinfo, options as opt, ubuntudrivers
    from devmgr_gui.hardware import Device
    if distro.detect().base != "ubuntu":
        return
    modalias = "pci:v000010DEd00002504sv00001458sd00004096bc03sc00i00"
    folder = "/tmp/fake-sys/devices/pci0000:00/0000:00:10.0"
    os.makedirs(folder, exist_ok=True)
    open(f"{folder}/modalias", "w").write(modalias + "\n")
    sh(APT + "install ubuntu-drivers-common </dev/null")
    ubuntudrivers.SBIN_ENV["UBUNTU_DRIVERS_SYS_DIR"] = "/tmp/fake-sys"
    found = ubuntudrivers.detect(distro.detect()).get(modalias, [])
    say("indicados", [(x.package, x.recommended) for x in found])
    check("ubuntu-drivers indica um driver recomendado", any(x.recommended for x in found), found)
    apt = aptinfo.AptInfo([x.package for x in found], [])
    device = Device("pci", "0000:00:10.0", "10de", "2504", "RTX 3060", "0x030000", "nouveau",
                    "nouveau", modalias, "Vídeo")
    built = opt.build(device, {}, apt, {}, False, indicated=found)
    best = next((o for o in built if o.kind == "package" and o.recommended), None)
    say("opções", [(o.title, o.badge[0]) for o in built])
    check("o driver recomendado aparece como opção", best is not None, built)
    if best:
        plan = aptinfo.simulate("install", best.packages, "", best.versions[0].version)
        check("o APT monta o plano de instalação", not plan.error and best.title in plan.changes,
              plan.error)


def changes():
    from devmgr_gui.backend import Backend
    pci = {d.address: d for d in Backend().load().devices if d.bus == "pci"}
    net = next(d for d in pci.values() if d.driver == "e1000e")
    code, text = helper("ResetDevice", net.address)
    time.sleep(8)
    check("reinicia o driver de rede e a rede volta",
          code == 0 and glob.glob(f"/sys/bus/pci/devices/{net.address}/net/*")
          and sh("ping -c1 -W5 10.0.2.2")[0] == 0, text)
    conf = "/etc/modprobe.d/devmgr-options-snd_hda_intel.conf"
    code, text = helper("SetModuleOptions", "snd_hda_intel", '["power_save=0"]')
    check("aplica parâmetro", code == 0 and os.path.exists(conf), text)
    code, text = sh("devmgr-recover undo")
    check("devmgr-recover undo", code == 0 and not os.path.exists(conf), text)
    helper("SetModuleOptions", "snd_hda_intel", '["power_save=0"]')
    code, text = sh("devmgr-recover safe")
    check("devmgr-recover safe", code == 0 and not glob.glob("/etc/modprobe.d/devmgr-*"), text)
    for component in ("universe", "non-free"):
        code, text = helper("SetComponent", component, "true")
        check(f"derivada: recusa {component}", code != 0, text)


def dkms():
    from devmgr_core import ops
    source = '#include <linux/module.h>\nMODULE_LICENSE("GPL");\n'
    for name, sub in (("bom", ""), ("sub", "src")):
        folder = os.path.join(f"/opt/repo-{name}", sub)
        os.makedirs(folder, exist_ok=True)
        open(f"{folder}/m.c", "w").write(source)
        open(f"{folder}/Makefile", "w").write(
            "obj-m += m.o\n" if not sub else "obj-m += sub.o\nsub-objs := m.o\n")

    def fake(url, commit, work, log):
        shutil.copytree(f"/opt/repo-{url.rsplit('/', 1)[-1]}", work, dirs_exist_ok=True)

    ops._fetch = fake
    log = []
    for name, sub, modules in (("bom", "", ["m"]), ("sub", "src", ["sub"])):
        try:
            msg = ops.install_dkms_from_git(f"https://github.com/teste/{name}", "c" * 40,
                                            modules, sub, log.append)
        except Exception as e:
            msg = f"{e}\n" + "\n".join(log[-20:])
        check(f"instala via DKMS ({name})", name in sh("dkms status")[1], msg)
        entry = [e for e in ops.history() if e["kind"] == "dkms"][-1]
        code, text = helper("Undo", entry["id"])
        check(f"rollback ({name})", code == 0 and name not in sh("dkms status")[1], text)


def user_side():
    sh("id tester || useradd -m -s /bin/bash tester")
    say(sh(f"runuser -u tester -- python3 {HERE}/user.py 2>&1")[1])
    code, text = sh("runuser -u tester -- gdbus call --system --timeout 30 -d org.devmgr.Helper "
                    "-o /org/devmgr/Helper -m org.devmgr.Helper.SetModuleOptions snd_hda_intel "
                    "'[\"power_save=0\"]'")
    check("polkit: usuário comum sem senha não altera",
          code != 0 and not glob.glob("/etc/modprobe.d/devmgr-options-*"), text)


def gui():
    code, text = sh(APT + "install xvfb xauth imagemagick dbus-x11 </dev/null")
    check("instala ferramentas de captura", code == 0, text)
    for page in ("diag", "all", "repo"):
        code, text = sh(f"runuser -u tester -- xvfb-run -a -s '-screen 0 1100x1000x24' "
                        f"dbus-run-session python3 {HERE}/gui.py {page} 2>&1", 240)
        sh(f"cp /tmp/gui-{page}.png {HERE}/")
        check(f"janela abre ({page})", "ERRORS 0" in text and os.path.exists(f"/tmp/gui-{page}.png"), text)


def real_update():
    from devmgr_core import update
    release = update.latest()
    files = update.download(release.version)
    check("baixa o release do GitHub e confere a assinatura", len(files) == 2, list(files))


sys.path.insert(0, "/usr/share/devmgr")
if phase == "1":
    for step in (prepare, install, bad_hosts, base, state_and_diag, vendor_drivers, changes, dkms, user_side, real_update, gui):
        section(step)
    open("/root/devmgr-fase1", "w").write("1")
else:
    for step in (base, state_and_diag):
        section(step)
say("FIM")
