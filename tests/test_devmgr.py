# SPDX-License-Identifier: LGPL-2.1-only
"""Testes sem privilégios: python3 -m pytest tests"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "../core"), os.path.join(HERE, "../gui")]

from devmgr_core import catalog, ops, validate as v  # noqa: E402
from devmgr_gui import gitimport, hardware, options  # noqa: E402
from devmgr_gui.aptinfo import PkgInfo, PkgVersion  # noqa: E402

LOG = lambda _line: None  # noqa: E731


# ---------------------------------------------------------------- validação

@pytest.mark.parametrize("text", ["dono/repo", "https://github.com/dono/repo.git",
                                  "http://www.github.com/dono/repo/tree/main/src",
                                  "https://github.com/dono/repo/"])
def test_url_normalizada(text):
    assert v.normalize_git_url(text) == "https://github.com/dono/repo"


@pytest.mark.parametrize("text", ["", "ssh://github.com/a/b", "https://evil.com/a/b", "--upload-pack=x",
                                  "https://github.com/../..", "https://github.com/a/b\n--x",
                                  "file:///etc/passwd", "https://github.com@evil.com/a/b"])
def test_url_recusada(text):
    with pytest.raises(ValueError):
        v.normalize_git_url(text)


@pytest.mark.parametrize("regex,bad", [
    (v.RE_PCI, "0000:01:00.0\n"), (v.RE_PCI, "../0000:01:00.0"), (v.RE_MOD, "-r"),
    (v.RE_MOD, "a/b"), (v.RE_PACKAGE, "-o"), (v.RE_COMMIT, "abc"), (v.RE_REPO, "a/b"),
    (v.RE_URI, "http://x.org/"), (v.RE_URI, "https://x.org/ y"), (v.RE_MOD_PATH, "../x")])
def test_entradas_recusadas(regex, bad):
    assert not v.ok(regex, bad)


def test_dkms_conf():
    conf = v.parse_dkms_conf('PACKAGE_NAME="rtl"\nPACKAGE_VERSION=5.1\n'
                             'BUILT_MODULE_NAME[0]="${PACKAGE_NAME}_x"\n'
                             "POST_INSTALL='run.sh'\nAUTOINSTALL=yes\n")
    assert (conf.name, conf.version, conf.modules) == ("rtl", "5.1", ["rtl_x"])
    assert conf.hooks == {"POST_INSTALL": "run.sh"} and conf.autoinstall


@pytest.mark.parametrize("version", ["../../etc", "1/2", "#MODULE_VERSION#", "$(id)", ""])
def test_dkms_versao_perigosa(version):
    with pytest.raises(ValueError):
        v.parse_dkms_conf(f'PACKAGE_NAME="x"\nPACKAGE_VERSION="{version}"\n')


def test_dkms_conf_gerado_e_legivel():
    name, version = v.generated_name("https://github.com/a/meu.driver", "a" * 40)
    conf = v.parse_dkms_conf(v.generate_dkms_conf(name, version, ["sub/mod"]))
    assert (conf.name, conf.version, conf.modules) == ("meu-driver", "0.git" + "a" * 12, ["mod"])


def test_links_para_fora(tmp_path):
    (tmp_path / "a").write_text("x")
    (tmp_path / "ok").symlink_to("a")
    (tmp_path / "ruim").symlink_to("/etc/passwd")
    assert v.unsafe_symlinks(str(tmp_path)) == ["ruim"]


def test_plano_apt():
    text = ("Inst libx:i386 (1 Debian [i386])\nInst b [1.0] (2.0 Debian [amd64])\n"
            "Remv c [1.0]\nPurg d [1]\nConf b (2.0)\n")
    assert v.parse_apt_plan(text) == ({"libx:i386"}, {"b"}, {"c", "d"})


# --------------------------------------------------------- detecção e opções

def test_refs_priorizam_ramo_padrao():
    a, b, c = "a" * 40, "b" * 40, "c" * 40
    text = (f"ref: refs/heads/main\tHEAD\n{a}\tHEAD\n{b}\trefs/heads/dev\n{a}\trefs/heads/main\n"
            f"{b}\trefs/tags/v1\n{c}\trefs/tags/v1^{{}}\n")
    assert gitimport.parse_refs(text) == [("ramo main", a), ("ramo dev", b), ("tag v1", c)]


def test_modulos_do_makefile(tmp_path):
    (tmp_path / "Makefile").write_text("obj-m := a.o \\\n  sub/b.o\nobj-$(CONFIG_X) += c.o\n")
    assert gitimport.find_modules(str(tmp_path)) == ["a", "sub/b", "c"]


def test_nomes_curtos():
    assert hardware.short_name("NVIDIA Corporation", "GA106 [GeForce RTX 3060]") == \
        "NVIDIA GeForce RTX 3060"
    assert hardware.short_name("Realtek Semiconductor Co., Ltd.", "RTL8852BE") == "Realtek RTL8852BE"


def test_catalogo():
    names = [p.name for p in catalog.drivers_for("10de", "2504", "0x030000")]
    assert names == ["nvidia-driver", "nvidia-open-kernel-dkms"]
    assert catalog.drivers_for("10de", "2504", "0x040300") == []      # áudio HDMI da placa
    assert catalog.drivers_for("8086", "3e91", "0x030000") == []
    assert [p.name for p in catalog.firmware_for(["iwlwifi"])] == ["firmware-iwlwifi"]


class Apt:
    debian = True
    vendors = {"nvidia": None, "amd": None}
    mesa: list = []
    components = {"main"}
    packages: dict = {}
    modalias: dict = {}
    nvidia: list = []


def gpu(driver="nouveau"):
    return hardware.Device("pci", "0000:01:00.0", "10de", "2504", "x", "0x030000", driver, driver,
                           "pci:x", "Vídeo", ["nouveau", "ext"], "0000:01:00.0")


INFO = {"nouveau": {"filename": ["/lib/modules/k/kernel/n.ko"], "license": ["GPL"]},
        "ext": {"filename": ["/lib/modules/k/updates/dkms/e.ko"], "signer": ["DKMS"]}}


def test_opcoes_de_video():
    opts = {o.key: o for o in options.build(gpu(), INFO, Apt, {}, False)}
    nv = opts["package:nvidia-driver"]
    assert nv.recommended and nv.reboot
    assert nv.components == ["non-free", "contrib", "non-free-firmware"]
    assert opts["module:nouveau"].current and not opts["module:ext"].unsigned


@pytest.mark.parametrize("mok,badge", [(False, "Chave MOK não registrada"), (True, "Disponível")])
def test_secure_boot_depende_da_chave(mok, badge):
    opts = {o.key: o for o in options.build(gpu(), INFO, Apt, {}, True, mok)}
    assert opts["module:ext"].badge[0] == badge


class AptNvidia(Apt):
    nvidia = ["nvidia-driver", "nvidia-alternative"]
    packages = {n: PkgInfo(n, "550-1", "550-1", "non-free")
                for n in ("nvidia-driver", "nvidia-kernel-dkms", "nvidia-alternative")}


NVIDIA_INFO = {**INFO, **{m: {"filename": ["/lib/modules/k/updates/dkms/nvidia-current.ko"]}
                          for m in ("nvidia", "nvidia_current")}}


def test_nvidia_instalado_espera_reiniciar():
    d = gpu()
    d.candidates = ["nouveau", "nvidia_current"]
    opts = {o.key: o for o in options.build(d, NVIDIA_INFO, AptNvidia, {}, False)}
    assert opts["module:nvidia_current"].badge[0] == "Ativo ao reiniciar"
    assert opts["module:nouveau"].current


def test_voltar_do_nvidia_remove_os_pacotes():
    d = gpu("nvidia")
    d.candidates = ["nouveau", "nvidia_current"]
    opts = {o.key: o for o in options.build(d, NVIDIA_INFO, AptNvidia, {}, False)}
    assert "module:nvidia_current" not in opts and opts["module:nvidia"].current
    assert opts["module:nouveau"].remove == ["nvidia-alternative", "nvidia-driver"]


def test_licencas():
    from devmgr_core import licenses
    assert licenses.of_module(["Dual MIT/GPL"])[0] == "open"
    assert licenses.of_module(["NVIDIA"])[0] == "closed"
    assert licenses.of_module([])[0] == "unknown"
    assert licenses.of_module(["Dual MIT/GPL", "NVIDIA"]) == ("closed", "NVIDIA")
    opts = {o.key: o for o in options.build(gpu(), INFO, Apt, {}, False)}
    assert opts["package:nvidia-driver"].license[0] == "closed"
    assert opts["package:nvidia-open-kernel-dkms"].license[0] == "mixed"
    assert opts["module:nouveau"].license[0] == "open"


def test_versoes_da_nvidia():
    opts = {o.key: o for o in options.build(gpu(), INFO, Apt, {}, False)}
    closed = [x.branch for x in opts["package:nvidia-driver"].versions if x.branch]
    assert closed == ["610", "595", "590"]          # 615 em diante só tem o módulo aberto
    assert "620" in [x.branch for x in opts["package:nvidia-open-kernel-dkms"].versions]


def igpu(vendor, driver, *cands):
    return hardware.Device("pci", "0000:00:02.0", vendor, "9a49", "x", "0x030000", driver, driver,
                           "pci:x", "Vídeo", list(cands), "0000:00:02.0")


GPL = {"filename": ["/lib/modules/k/kernel/%s.ko"], "license": ["GPL"]}


class AptFull(Apt):
    components = {"main", "non-free", "non-free-firmware"}
    packages = {n: PkgInfo(n, inst, "1-1", "main", [PkgVersion("2-1~bpo13+1", "trixie-backports", "backports"),
                                                    PkgVersion("1-1", "", "Debian 13")])
                for n, inst in (("linux-image-amd64", "1-1"), ("libgl1-mesa-dri", "1-1"),
                                ("intel-media-va-driver-non-free", ""), ("firmware-amd-graphics", "1-1"))}


@pytest.mark.parametrize("vendor,mods,keys", [
    ("8086", ("i915", "xe"), {"module:i915", "module:xe", "component:libgl1-mesa-dri",
                              "component:intel-media-va-driver-non-free"}),
    ("1002", ("amdgpu", "radeon"), {"module:amdgpu", "module:radeon", "package:amdgpu-dkms",
                                    "component:libgl1-mesa-dri", "firmware:firmware-amd-graphics"})])
def test_video_integrado(vendor, mods, keys):
    info = {m: {**GPL, "filename": [f"/lib/modules/k/kernel/{m}.ko"]} for m in mods}
    opts = {o.key: o for o in options.build(igpu(vendor, mods[0], *mods), info, AptFull, {}, False,
                                            False, "1")}
    assert keys <= set(opts)
    assert [x.release for x in opts["component:libgl1-mesa-dri"].versions] == ["trixie-backports", ""]
    kernel = opts[f"module:{mods[0]}"].versions
    assert kernel[0].active and kernel[1].packages[0] == "linux-image-amd64"
    assert all(o.license[0] != "unknown" for o in opts.values())


def test_voltar_do_amdgpu_da_amd():
    class A(AptFull):
        packages = {**AptFull.packages, "amdgpu-dkms": PkgInfo(
            "amdgpu-dkms", "1:7.2.3.31700100-2437916.24.04", "1", "main", [])}
    info = {"amdgpu": {**GPL, "filename": ["/lib/modules/k/updates/dkms/amdgpu.ko"]}}
    opts = {o.key: o for o in options.build(igpu("1002", "amdgpu", "amdgpu"), info, A, {}, False,
                                            False, "1")}
    assert [x.vendor_version for x in opts["module:amdgpu"].versions if x.active] == ["31.70.1"]
    assert "amdgpu-dkms" in opts["module:amdgpu:kernel"].remove


# -------------------------------------------------------------- sugestões

KLOG = """iwlwifi 0000:00:14.3: firmware: failed to load iwlwifi-9000-pu-b0-jf-b0-59.ucode (-2)
iwlwifi 0000:00:14.3: firmware: direct-loading firmware iwlwifi-9000-pu-b0-jf-b0-46.ucode
r8169 0000:04:00.0: firmware: failed to load rtl_nic/rtl8168h-2.fw (-2)
r8169 0000:04:00.0: Direct firmware load for rtl_nic/rtl8168h-2.fw failed with error -2
i915 0000:00:02.0: firmware: direct-loading firmware i915/kbl_dmc_ver1_04.bin
i915 0000:00:02.0: Direct firmware load for i915/kbl_huc_4.0.0.bin failed with error -2
foo 0000:00:09.0: Direct firmware load for foo.bin failed with error -12
"""


def test_firmware_no_registro_do_kernel():
    assert v.parse_firmware_errors(KLOG) == [
        {"device": "0000:04:00.0", "file": "rtl_nic/rtl8168h-2.fw"},
        {"device": "0000:00:02.0", "file": "i915/kbl_huc_4.0.0.bin"}]


@pytest.mark.parametrize("path,package", [
    ("rtl_nic/rtl8168h-2.fw", "firmware-realtek"), ("intel/sof/sof-cnl.ri", "firmware-sof-signed"),
    ("nvidia/ga106/gsp.bin", "firmware-nvidia-graphics"), ("nvidia/tegra210/x", "firmware-misc-nonfree"),
    ("nada.bin", "")])
def test_pacote_do_firmware(path, package):
    assert catalog.firmware_package(path) == package


def suggest(device, info=None, apt=Apt, facts=None, **state):
    from devmgr_gui import advice, backend
    s = backend.State(devices=[device], headers=True, **state)
    s.options[device.address] = options.build(device, info or {}, apt, {}, s.secure_boot, False, "1")
    return {x.key: x for x in advice.advise(s, apt, facts or advice.Facts("k"))}


def net(driver=None, *cands):
    return hardware.Device("pci", "0000:04:00.0", "10ec", "8168", "Placa", "0x020000", driver, driver,
                           "pci:x", "Rede", list(cands), "0000:04:00.0")


def test_sugere_firmware_que_faltou():
    from devmgr_gui import advice
    facts = advice.Facts("k", [{"device": "0000:04:00.0", "file": "rtl_nic/x.fw"}])
    tip = suggest(net("r8169", "r8169"), facts=facts)["firmware:0000:04:00.0:firmware-realtek"]
    assert tip.fix[:3] == ("install", "firmware-realtek", ["firmware-realtek"])
    assert tip.level == "improve"          # funciona, mas limitado


def test_sugere_desbloquear_driver():
    entry = {"id": "1", "kind": "blacklist", "summary": "blacklist do módulo r8169", "undone": False}
    tip = suggest(net(None, "r8169"), history=[entry])["driver:10ec:8168"]
    assert tip.fix == ("undo", entry) and tip.level == "problem"


def test_dispositivo_ok_nao_gera_sugestao():
    assert not suggest(net("r8169", "r8169"), {"r8169": GPL})


def test_sugere_atualizacao_da_mesma_origem():
    class A(Apt):
        components = {"main", "non-free-firmware"}
        packages = {"firmware-realtek": PkgInfo("firmware-realtek", "1-1", "2-1", "", [
            PkgVersion("3-1~bpo13+1", "trixie-backports", "backports"), PkgVersion("2-1", "", "Debian 13"),
            PkgVersion("1-1", "", "instalada")])}
    tips = suggest(net("r8169", "r8169"), {"r8169": GPL}, A)
    assert list(tips) == ["update:firmware-realtek:2-1"]


def test_firmware_sem_componente_e_dkms():
    from devmgr_gui import backend

    class A(Apt):
        packages = {"firmware-realtek": PkgInfo("firmware-realtek", "1-1", "1-1", "", [
            PkgVersion("1-1", "", "instalada")])}
    dkms = [backend.DkmsEntry("x", "1", "não compilado")]
    tips = suggest(net("r8169", "r8169"), {"r8169": GPL}, A, dkms=dkms)
    assert set(tips) == {"component:non-free-firmware", "dkms:x:k"}


def usb(name, vendor, module, *classes):
    return hardware.Device("usb", "1-2", vendor, "0001", name, "00", module, module, "", "USB",
                           [module] if module else [], "1-2:1.0", classes=set(classes))


@pytest.mark.parametrize("device,names", [
    (usb("Bluetooth", "8087", "btusb", "e0"), {"bluez"}),
    (usb("HP LaserJet", "03f0", "usblp", "07"), {"cups", "hplip", "ipp-usb", "sane-airscan"}),
    (usb("Leitor", "138a", None, "ff"), {"fprintd"}),
    (usb("Webcam", "046d", "uvcvideo", "0e", "01"), {"v4l-utils"}),
    (usb("Token", "1050", None, "0b"), {"pcscd"}),
    (hardware.Device("disk", "/dev/nvme0n1", category="Armazenamento"), {"nvme-cli", "smartmontools"}),
    (hardware.Device("monitor", "DP-1", category="Vídeo"), {"ddcutil"})])
def test_programas_de_apoio(device, names):
    found = {p.name for p in catalog.components_for(device, device.candidates)}
    assert found == names
    assert names <= catalog.NAMES


def test_firmware_vem_do_modinfo():
    info = {"qla": {"firmware": ["cirrus/x.wmfw"]}, "nvidia": {"firmware": ["nvidia/550/gsp.bin"]}}
    assert [p.name for p in catalog.firmware_for(["qla", "nvidia"], info)] == ["firmware-cirrus"]


def test_edid():
    data = bytearray(128)
    data[72:90] = b"\0\0\0\xfc\0Dell U27\n    "
    assert hardware.edid_name(bytes(data)) == "Dell U27"
    assert hardware.edid_name(b"") == ""


def test_fwupd():
    from devmgr_gui import fwupd
    base = {"DeviceId": "a", "Name": "BIOS", "Version": "2", "Plugin": "uefi_capsule",
            "Flags": ["updatable", "supported", "needs-reboot"]}
    rel = {"Releases": [{"Version": "3", "License": "LicenseRef-proprietary", "Flags": ["is-upgrade"]},
                        {"Version": "2"}, {"Version": "1", "Flags": ["is-downgrade"]}]}
    fw, = fwupd.parse({"Devices": [base, {**base, "Plugin": "uefi_kek"}]}, lambda _i: rel)
    assert fw.update.version == "3" and fw.update.license[0] == "closed"
    assert [r.version for r in fw.releases] == ["3", "2", "1"]
    locked = {**base, "Flags": [*base["Flags"], "only-version-upgrade"]}
    fw, = fwupd.parse({"Devices": [locked]}, lambda _i: rel)
    assert [r.version for r in fw.releases] == ["3", "2"]


def test_parametros_do_modulo():
    info = {"parm": ["power_save:Tempo (s): 0 = nunca (int)", "nada:sem tipo"]}
    assert hardware.module_params(info) == [("nada", "", "sem tipo"),
                                           ("power_save", "int", "Tempo (s): 0 = nunca")]


def test_diferenca_de_hardware():
    from devmgr_gui import watch
    a, b = net("r8169"), igpu("8086", "i915")
    assert watch.difference([a], [b]) == ([b], [a])


# --------------------------------------------------------------- operações

@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(ops, "ROOT", str(tmp_path))
    monkeypatch.setattr(ops, "run", lambda *a, **k: "")
    (tmp_path / "proc/self").mkdir(parents=True)
    (tmp_path / "proc/self/mountinfo").write_text("")
    (tmp_path / "proc/swaps").write_text("Filename\n")
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/os-release").write_text("ID=debian\nVERSION_CODENAME=trixie\n")
    return tmp_path


def test_blacklist_e_desfazer(root):
    ops.blacklist("floppy", LOG)
    path = root / "etc/modprobe.d/devmgr-blacklist-floppy.conf"
    assert "blacklist floppy" in path.read_text()
    ops.undo(ops.history()[0]["id"], LOG)
    assert not path.exists() and ops.history()[0]["undone"]
    with pytest.raises(ValueError):
        ops.undo(ops.history()[0]["id"], LOG)


def test_desfazer_respeita_a_ordem(root):
    ops.set_component("contrib", True, LOG)
    ops.set_component("contrib", False, LOG)
    first, second = ops.history()
    with pytest.raises(ValueError, match="Desfaça antes"):
        ops.undo(first["id"], LOG)
    ops.undo(second["id"], LOG)
    ops.undo(first["id"], LOG)
    assert not (root / "etc/apt/sources.list.d/devmgr-contrib.sources").exists()


KEY = "-----BEGIN PGP PUBLIC KEY BLOCK-----\n\nabc\n-----END PGP PUBLIC KEY BLOCK-----"


def test_repositorio(root):
    ops.add_repository("x", "https://x.org/debian", "trixie", "main", KEY, LOG)
    source = root / "etc/apt/sources.list.d/devmgr-repo-x.sources"
    assert "Signed-By: /etc/apt/keyrings/devmgr-repo-x.asc" in source.read_text()
    ops.remove_repository("x", LOG)
    assert not source.exists()


@pytest.mark.parametrize("args", [
    ("x", "https://x.org", "trixie\nTrusted: yes", "main", KEY),
    ("x", "https://x.org", "trixie", "main\nTrusted:", KEY),
    ("x", "https://x.org", "trixie", "", KEY), ("x", "https://x.org", "trixie", "main", "nada")])
def test_repositorio_recusa(root, args):
    with pytest.raises(ValueError):
        ops.add_repository(*args, LOG)
    assert ops.history() == []


def test_repositorio_com_falha_nao_deixa_sobras(root, monkeypatch):
    def fail(*_a):
        raise RuntimeError("sem rede")
    monkeypatch.setattr(ops, "_update_source", fail)
    with pytest.raises(RuntimeError):
        ops.add_repository("x", "https://x.org", "trixie", "main", KEY, LOG)
    assert not list(root.glob("etc/apt/**/devmgr-*"))


def test_disco_btrfs_em_uso_e_protegido(root):
    pci = root / "sys/devices/pci0/0000:00:17.0"
    disk = pci / "ata1/block/sda/sda1"
    disk.mkdir(parents=True)
    (pci / "class").write_text("0x010601\n")
    for link, target in (("sys/bus/pci/devices/0000:00:17.0", pci),
                         ("sys/fs/btrfs/uuid/devices/sda1", disk)):
        path = root / link
        path.parent.mkdir(parents=True)
        path.symlink_to(target)
    assert ops.device_in_use_by_disk("pci", "0000:00:17.0")
    with pytest.raises(RuntimeError, match="disco em uso"):
        ops.bind_driver("0000:00:17.0", "vfio_pci", LOG)


def display(root, driver, module, device="0x9a49"):
    dev = root / "sys/devices/pci0/0000:00:02.0"
    drv = root / f"sys/bus/pci/drivers/{driver}"
    mod = root / f"sys/module/{module}"
    for x in (dev, drv, mod):
        x.mkdir(parents=True)
    (dev / "class").write_text("0x030000\n")
    (dev / "device").write_text(device + "\n")
    (dev / "driver").symlink_to(drv)
    (drv / "module").symlink_to(mod)
    link = root / "sys/bus/pci/devices/0000:00:02.0"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(dev)
    return root / "etc/modprobe.d/devmgr-select-0000-00-02.0.conf"


def test_i915_para_xe_nao_bloqueia_o_modulo(root):
    conf = display(root, "i915", "i915")
    ops.bind_driver("0000:00:02.0", "xe", LOG)
    text = conf.read_text()
    assert "options i915 force_probe=!9a49" in text and "options xe force_probe=9a49" in text
    assert "blacklist" not in text
    ops.undo(ops.history()[0]["id"], LOG)
    assert not conf.exists()


def test_radeon_para_amdgpu(root):
    conf = display(root, "radeon", "radeon")
    ops.bind_driver("0000:00:02.0", "amdgpu", LOG)
    assert "options radeon si_support=0 cik_support=0" in conf.read_text()
    assert "options amdgpu si_support=1 cik_support=1" in conf.read_text()


@pytest.mark.parametrize("name,version", [("nvidia", ""), ("amd", "31.70.1")])
def test_fabricante(root, name, version):
    from devmgr_core import vendor as vd
    ops.set_vendor(name, version, True, LOG)
    source, key, pref = (root / x.lstrip("/") for x in vd.files(vd.VENDORS[name]))
    assert "BEGIN PGP" in key.read_text() and "Pin-Priority: 50" in pref.read_text()
    assert vd.active_version(vd.VENDORS[name], str(root)) == version
    ops.undo(ops.history()[0]["id"], LOG)
    assert not source.exists() and not key.exists() and not pref.exists()


def test_fabricante_versao_desconhecida(root):
    with pytest.raises(ValueError):
        ops.set_vendor("amd", "../x", True, LOG)


def test_backports_acompanha_componentes(root, monkeypatch):
    ops.set_component("backports", True, LOG)
    path = root / "etc/apt/sources.list.d/devmgr-backports.sources"
    assert "Components: main\n" in path.read_text()
    ops.set_component("non-free", True, LOG)
    assert "Components: main non-free\n" in path.read_text()
    ops.undo(ops.history()[1]["id"], LOG)
    assert "Components: main\n" in path.read_text()


@pytest.mark.parametrize("args", [
    ([], [], [], []), (["a b=1"], [], [], []), (["pkg=1 2"], [], [], []), (["pkg"], [], [], []),
    (["pkg=1"], ["-x"], [], []), (["pkg=1"], [], [], ["x", "1\nPin: *"]), (["pkg=1"], [], [], ["x"])])
def test_pacotes_recusa_entradas(root, args):
    with pytest.raises(ValueError):
        ops.change_packages(*args, LOG)


def usb_device(root, cls="00"):
    dev = root / "sys/bus/usb/devices/1-2"
    dev.mkdir(parents=True)
    for name, text in (("idVendor", "046d"), ("idProduct", "c31c"), ("authorized", "1"),
                       ("bDeviceClass", cls)):
        (dev / name).write_text(text)
    return dev


def test_desativar_e_reativar_usb(root):
    dev = usb_device(root)
    rule = root / "etc/udev/rules.d/60-devmgr-1-2.rules"
    ops.set_device_enabled("1-2", False, LOG)
    assert (dev / "authorized").read_text() == "0" and 'ATTR{idVendor}=="046d"' in rule.read_text()
    with pytest.raises(ValueError):
        ops.set_device_enabled("1-2", False, LOG)
    ops.undo(ops.history()[0]["id"], LOG)
    assert (dev / "authorized").read_text() == "1" and not rule.exists()


def test_desativar_pci(root):
    dev = root / "sys/bus/pci/devices/0000:00:04.0"
    dev.mkdir(parents=True)
    (dev / "class").write_text("0x020000")
    (dev / "driver_override").write_text("(null)")
    rule = root / ops._rule("0000:00:04.0").lstrip("/")
    ops.set_device_enabled("0000:00:04.0", False, LOG)
    text = rule.read_text()
    assert f'ATTR{{driver_override}}="{v.DISABLED}", RUN+="/bin/sh -c \'echo 0000:00:04.0 > ' in text
    assert text.endswith("/driver/unbind'\"\n") and text.count('"') % 2 == 0
    assert (dev / "driver_override").read_text() == v.DISABLED


def test_nao_desativa_hub_nem_video(root):
    usb_device(root, "09")
    display(root, "i915", "i915")
    for address in ("1-2", "0000:00:02.0", "../x"):
        with pytest.raises((RuntimeError, ValueError)):
            ops.set_device_enabled(address, False, LOG)


def test_parametros(root, monkeypatch):
    monkeypatch.setattr(ops, "run", lambda *a, **k: "power_save:Tempo (int)\nid:Nome (charp)\n")
    path = root / "etc/modprobe.d/devmgr-options-snd_hda_intel.conf"
    ops.set_module_options("snd-hda-intel", ["power_save=1"], LOG)
    assert "options snd-hda-intel power_save=1" in path.read_text()
    for bad in (["nada=1"], ["id=a b"], ["id=a\ninstall x /bin/sh"], ["power_save"]):
        with pytest.raises(ValueError):
            ops.set_module_options("snd-hda-intel", bad, LOG)
    ops.undo(ops.history()[0]["id"], LOG)
    assert not path.exists()


def test_volta_usa_o_pacote_baixado(root, monkeypatch):
    calls = []

    def fake(cmd, *_a, **_k):
        calls.append(cmd)
        return "novo | 2 | http://x stable/main amd64 Packages\n" if "madison" in cmd else ""
    monkeypatch.setattr(ops, "run", fake)
    monkeypatch.setattr(ops, "_version_of", lambda _n: "9")
    deb = root / "var/cache/apt/archives/velho_1%3a1.0_all.deb"
    deb.parent.mkdir(parents=True)
    deb.touch()
    ops._apt_restore({"install": ["novo=2", "velho=1:1.0", "sumiu=3"], "remove": ["extra"]}, LOG)
    install = next(c for c in calls if "install" in c)
    assert install[install.index("--") + 1:] == ["novo=2", str(deb), "sumiu", "extra-"]


def test_avisa_falta_de_memoria(monkeypatch):
    kills = iter([3, 4])
    monkeypatch.setattr(ops, "_oom_kills", lambda: next(kills))
    with pytest.raises(RuntimeError, match="Faltou memória"):
        ops.run(["false"], LOG)


def test_avisa_driver_incompativel():
    text = "Error! Bad return status for module build on kernel: 6.12.122+deb13-amd64 (x86_64)"
    with pytest.raises(RuntimeError, match="não compila no kernel 6.12.122"):
        ops.run(["sh", "-c", f"echo '{text}'; exit 1"], LOG)


def test_lista_curta():
    assert ops.brief(["a", "b"]) == "a, b"
    assert ops.brief(["libx", "a", "b", "c", "nvidia-driver"]) == "nvidia-driver e mais 4 pacotes"


def test_um_so_modulo_da_nvidia():
    from devmgr_gui import aptinfo
    both = ["nvidia-kernel-dkms", "nvidia-open-kernel-dkms"]
    assert aptinfo.rivals(["nvidia-driver", "nvidia-kernel-dkms"], both) == ["nvidia-open-kernel-dkms-"]
    assert aptinfo.rivals(["bluez"], both) == []


def test_dependencias_que_faltam():
    from devmgr_gui import aptinfo
    text = "Falhou\n nvidia-opencl-icd : Depends: nvidia-opencl-common\nE: AutoRemover broke stuff"
    assert aptinfo.missing_dependencies(text) == ["nvidia-opencl-common"]


def test_historico_corrompido_nao_trava(root):
    (root / "var/lib/devmgr").mkdir(parents=True)
    (root / "var/lib/devmgr/history.json").write_text("{quebrado")
    assert ops.history() == []
    ops.blacklist("floppy", LOG)
    assert len(json.loads((root / "var/lib/devmgr/history.json").read_text())) == 1
