# SPDX-License-Identifier: LGPL-2.1-only
"""Recuperação pelo terminal, saúde, assinatura, conferência de reparos e subpasta."""
import json
import os
import shutil
import socket
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "../core"), os.path.join(HERE, "../gui")]

from devmgr_core import diagnose, distro, health, ops, recover, update, validate as v  # noqa: E402
from devmgr_gui import advice  # noqa: E402

LOG = lambda _l: None  # noqa: E731


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(ops, "ROOT", str(tmp_path))
    monkeypatch.setattr(ops, "run", lambda *a, **k: "")
    monkeypatch.setattr(ops, "_initramfs", lambda _log: None)
    (tmp_path / "etc").mkdir()
    return tmp_path


def test_recover_undo(root, capsys):
    ops.blacklist("floppy", LOG)
    path = root / "etc/modprobe.d/devmgr-blacklist-floppy.conf"
    assert recover.main(["list"]) == 0 and "floppy" in capsys.readouterr().out
    assert recover.main(["undo"]) == 0
    assert not path.exists()
    assert recover.main(["undo"]) == 0          # nada mais a desfazer
    assert recover.main(["nada"]) == 2


def test_recover_safe_keeps_a_copy(root):
    ops.blacklist("floppy", LOG)
    other = root / "etc/modprobe.d/manual.conf"
    other.write_text("x")
    assert recover.main(["safe"]) == 0
    assert other.exists() and not list((root / "etc/modprobe.d").glob("devmgr-*"))
    saved = list((root / "var/lib/devmgr/recovery").glob("*/devmgr-blacklist-floppy.conf"))
    assert saved and ops.history()[0]["undone"]


def test_smart():
    nvme = health.parse_smart({"model_name": "X", "serial_number": "SEGREDO",
                               "smart_status": {"passed": True}, "temperature": {"current": 65},
                               "nvme_smart_health_information_log": {"percentage_used": 95,
                                                                     "media_errors": 2}}, "/dev/n")
    assert "SEGREDO" not in json.dumps(nvme) and len(health.problems(nvme)) == 3
    ata = health.parse_smart({"smart_status": {"passed": False}, "ata_smart_attributes": {"table": [
        {"id": 5, "raw": {"value": 8}}]}}, "/dev/sda")
    assert len(health.problems(ata)) == 2
    assert health.parse_smart({}, "/dev/sda") is None
    assert health.parse_smart_output("lixo", "/dev/sda") is None


def test_temperatures(tmp_path):
    hw = tmp_path / "hwmon0"
    hw.mkdir()
    for name, text in (("name", "coretemp"), ("temp1_input", "51000"), ("temp1_crit", "100000"),
                       ("temp2_input", "999999"), ("temp3_input", "40000"), ("temp3_max", "0")):
        (hw / name).write_text(text + "\n")
    assert health.temperatures(str(tmp_path)) == [
        {"chip": "coretemp", "label": "1", "celsius": 51, "limit": 100},
        {"chip": "coretemp", "label": "3", "celsius": 40, "limit": None}]


def diagnosis(last):
    return advice.Diagnosis("log:audio:x", "problem", "Placa", "T", "A", "x", 1, last)


@pytest.mark.parametrize("items,reboot,boot,state,undo", [
    ([diagnosis(150)], False, 0, "voltou", ""),
    ([diagnosis(50)], False, 0, "ok", ""),
    ([], False, 0, "ok", ""),
    ([diagnosis(150)], True, 90, "reiniciar", "h"),     # ainda não reiniciou
    ([diagnosis(150)], True, 200, "ok", ""),            # o erro é de antes de reiniciar
    ([diagnosis(250)], True, 200, "voltou", "h"),
])
def test_repair_is_checked(items, reboot, boot, state, undo):
    repair = {"key": "log:audio:x", "name": "Placa", "title": "T", "time": 100, "reboot": reboot}
    history = [{"id": "h", "time": 101, "kind": "options", "undone": False, "undo": {}}]
    out = advice.assess(items, [repair], history, boot)
    assert (out[0].repair, out[0].undo) == (state, undo)


@pytest.mark.parametrize("name,ok", [("src", True), ("driver-6.x", True), ("..", False),
                                     (".git", False), ("a/b", False), ("", False)])
def test_subfolder_names(name, ok):
    assert v.ok(v.RE_FOLDER, name) == ok


@pytest.mark.skipif(not (shutil.which("gpg-agent") and (shutil.which("sqv") or shutil.which("gpgv"))),
                    reason="sem gpg-agent e sqv/gpgv")
def test_signature(tmp_path):
    env = {**os.environ, "GNUPGHOME": str(tmp_path / "gpg")}
    os.mkdir(env["GNUPGHOME"], 0o700)
    gpg = lambda *a, **k: subprocess.run(["gpg", "--batch", "--pinentry-mode", "loopback",  # noqa
                                          "--passphrase", "", *a], env=env, check=True,
                                         capture_output=True, **k).stdout
    gpg("--quick-generate-key", "teste", "ed25519", "sign", "1d")
    ring = tmp_path / "ring.gpg"
    ring.write_bytes(gpg("--export", "teste"))
    signature = gpg("--armor", "--detach-sign", input=b"somas")
    update.verify_signature(b"somas", signature, str(ring))
    with pytest.raises(RuntimeError, match="não confere"):
        update.verify_signature(b"somas alteradas", signature, str(ring))


def test_unsigned_release_is_refused_when_key_is_installed(monkeypatch, tmp_path):
    ring = tmp_path / "ring.gpg"
    ring.write_bytes(b"x")
    monkeypatch.setattr(update, "KEYRING", str(ring))

    def fetch(url, _limit):
        if url.endswith(".asc"):
            raise RuntimeError("404")
        return b""
    with pytest.raises(RuntimeError, match="404"):
        update.download("9.0.0", fetch)


# Os casos abaixo foram vistos na máquina virtual com Ubuntu 26.04.
def test_own_repositories_are_not_extra():
    from devmgr_gui.aptinfo import own_origin
    ubuntu = distro.Distro("ubuntu", "Ubuntu", like=("debian",))
    mint = distro.Distro("linuxmint", "Mint", like=("ubuntu", "debian"))
    assert all(own_origin(ubuntu, x) for x in ("Ubuntu", "UbuntuESM", "Debian"))
    assert own_origin(mint, "linuxmint") and own_origin(mint, "Ubuntu")
    assert not own_origin(ubuntu, "LP-PPA-graphics-drivers") and not own_origin(ubuntu, "")
    zorin = distro.Distro("zorin", "Zorin OS", like=("ubuntu", "debian"))
    deepin = distro.Distro("deepin", "Deepin")
    assert own_origin(zorin, "Zorin OS") and own_origin(zorin, "LP-PPA-zorinos-apps")
    assert own_origin(deepin, "Linux Deepin") and own_origin(deepin, "Uos")
    assert not own_origin(ubuntu, "Uos")
    assert not own_origin(zorin, "Brave Software") and not own_origin(zorin, "LP-PPA-graphics-drivers")
    assert not own_origin(ubuntu, "LP-PPA-ubuntu-toolchain-r-test")


def test_empty_floppy_is_not_a_failing_disk():
    line = "I/O error, dev fd0, sector 0 op 0x0:(READ) flags 0x0"
    assert not diagnose.analyze([(1, line, False)])
    assert diagnose.analyze([(1, line.replace("fd0", "sda"), False)])


def test_unreadable_package_record_does_not_break_apt():
    from devmgr_gui.aptinfo import _modaliases

    class Version:
        @property
        def record(self):
            raise UnicodeDecodeError("utf-8", b"\xed", 0, 1, "invalid continuation byte")

    assert _modaliases(Version()) == ""


def test_network_hint(tmp_path):
    from devmgr_core import net

    def answers(address):
        return lambda host, *a, **k: [(2, 1, 6, "", (address, 443))]

    hosts = tmp_path / "hosts"
    hosts.write_text("127.0.0.1 localhost\n10.20.64.89 www.googleapis.com github.com # x\n")
    url = "https://github.com/dono/repo"
    text = net.hint(url, answers("10.20.64.89"), str(hosts))
    assert "github.com está apontando para 10.20.64.89" in text and "/etc/hosts" in text
    assert "VPN" in net.hint(url, answers("192.168.0.1"), str(tmp_path / "nada"))
    assert net.hint(url, answers("140.82.112.3"), str(hosts)) == ""

    def unknown(*a, **k):
        raise socket.gaierror

    assert "Não consegui encontrar o endereço de github.com" in net.hint(url, unknown, str(hosts))


# Saída real no Linux Mint 27, com uma RTX 3060 simulada.
UBUNTU_DRIVERS = """== /tmp/fake/devices/pci0000:00/0000:00:10.0 ==
modalias : pci:v000010DEd00002504sv00001458sd00004096bc03sc00i00
vendor   : NVIDIA Corporation
model    : GA106 [GeForce RTX 3060 Lite Hash Rate]
driver   : nvidia-driver-580 - distro non-free
driver   : nvidia-driver-595-server - distro non-free
driver   : nvidia-driver-620-open - distro non-free recommended
driver   : xserver-xorg-video-nouveau - distro free builtin

"""
MODALIAS = "pci:v000010DEd00002504sv00001458sd00004096bc03sc00i00"


def test_ubuntu_drivers_output():
    from devmgr_gui import ubuntudrivers as ud

    found = ud.parse(UBUNTU_DRIVERS)
    assert [x.package for x in found[MODALIAS]] == [
        "nvidia-driver-580", "nvidia-driver-595-server", "nvidia-driver-620-open"]
    assert found[MODALIAS][-1].recommended and not found[MODALIAS][0].free
    assert ud.detect(distro.Distro("debian", "Debian")) == {}


def test_indicated_drivers_become_options():
    from devmgr_gui import options as opt, ubuntudrivers as ud
    from devmgr_gui.aptinfo import PkgInfo, PkgVersion
    from devmgr_gui.hardware import Device

    class Apt:
        debian = False
        components = {"contrib", "non-free", "non-free-firmware"}
        modalias, mesa, nvidia, vendors = {}, [], [], {}
        packages = {n: PkgInfo(n, "", "620.1-0ubuntu1", "restricted",
                               [PkgVersion("620.1-0ubuntu1", "", "Ubuntu")])
                    for n in ("nvidia-driver-580", "nvidia-driver-595-server",
                              "nvidia-driver-620-open")}

    d = Device("pci", "0000:00:10.0", "10de", "2504", "RTX 3060", "0x030000", "nouveau",
               "nouveau", MODALIAS, "Vídeo")
    built = opt.build(d, {}, Apt(), {}, False, indicated=ud.parse(UBUNTU_DRIVERS)[MODALIAS])
    packages = [o for o in built if o.kind == "package"]
    assert [o.title for o in packages] == ["nvidia-driver-620-open", "nvidia-driver-580"]
    best = packages[0]
    assert best.recommended and not best.installed and best.versions[0].packages == [best.title]
    tips = []
    advice._video(d, built, tips)
    assert any("NVIDIA" in t.title for t in tips)


def test_run_installer(tmp_path):
    """O .run entrega os dois pacotes e recusa arquivo adulterado. Não instala nada."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "core/devmgr_core/__init__.py")) as f:
        version = f.read().split('__version__ = "')[1].split('"')[0]
    names = [f"devmgr-helper_{version}_all.deb", f"devmgr_{version}_all.deb"]
    for name in names:
        (tmp_path / name).write_text(name)
    subprocess.run(["sh", os.path.join(root, "packaging/build-run.sh"), str(tmp_path)],
                   check=True, capture_output=True)
    run = tmp_path / f"devmgr-{version}.run"

    def sh(*args, path=run):
        return subprocess.run(["sh", str(path), *args], capture_output=True, text=True,
                              input="n\n", env={"PATH": os.environ["PATH"], "LANG": "en_US.UTF-8"})

    assert sh("--list").stdout.split() == names
    assert sh("--extract", str(tmp_path / "out")).returncode == 0
    assert (tmp_path / "out" / names[1]).read_text() == names[1]
    refused = sh()
    assert refused.returncode == 1 and "Nothing was installed" in refused.stderr
    assert sh("--nope").returncode == 2
    broken = tmp_path / "broken.run"
    broken.write_bytes(run.read_bytes()[:-10])
    assert "corrupted" in sh("--list", path=broken).stderr
