# SPDX-License-Identifier: LGPL-2.1-only
"""Diagnóstico, distribuição, análise de importação e relatórios."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "../core"), os.path.join(HERE, "../gui")]

from devmgr_core import diagnose, distro, ops  # noqa: E402
from devmgr_gui import advice, demo, importdocs, report  # noqa: E402

LOG = lambda _l: None  # noqa: E731


@pytest.mark.parametrize("line,rule,device", [
    ("i915 0000:00:02.0: [drm] GPU HANG: ecode 9:1:85dffffb", "gpu_hang", "0000:00:02.0"),
    ("NVRM: Xid (PCI:0000:01:00): 79, GPU has fallen off the bus", "gpu_hang", "0000:01:00.0"),
    ("iwlwifi 0000:02:00.0: Microcode SW error detected. Restarting", "firmware_crash",
     "0000:02:00.0"),
    ("r8169 0000:03:00.0 enp3s0: NETDEV WATCHDOG: CPU: 1: transmit queue 0 timed out",
     "net_timeout", "0000:03:00.0"),
    ("Bluetooth: hci0: command 0x0c03 tx timeout", "bluetooth", "hci0"),
    ("snd_hda_intel 0000:00:1f.3: azx_get_response timeout", "audio", "0000:00:1f.3"),
    ("I/O error, dev sda, sector 1234", "disk_io", "sda"),
    ("foo 0000:05:00.0: probe with driver foo failed with error -12", "probe", "0000:05:00.0"),
    ("usb 1-4: device descriptor read/64, error -71", "usb", "1-4"),
    ("mce: [Hardware Error]: Machine check events logged", "hardware_error", ""),
])
def test_rules(line, rule, device):
    event, = diagnose.analyze([(10, line, False)])
    assert (event["rule"], event["device"], event["count"]) == (rule, device, 1)


def test_noise_is_ignored():
    assert not diagnose.analyze([(1, "usb 1-4: new high-speed USB device number 3", False),
                                 (2, "foo: probe of 1-1 failed with error -517", False),
                                 *[(3, "usb 1-4: reset high-speed USB device number 3", False)] * 4])
    assert diagnose.analyze([(3, "usb 1-4: reset high-speed USB device number 3", False)] * 5)


def test_redaction():
    text = diagnose.redact("wlp2s0: deauth aa:bb:cc:dd:ee:ff 192.168.0.7 SSID casa /home/ana/x "
                           "SerialNumber: ABC123 comm firefox")
    for secret in ("aa:bb", "192.168", "casa", "ana", "ABC123", "firefox"):
        assert secret not in text
    assert "0000:02:00.0" in diagnose.redact("iwlwifi 0000:02:00.0: erro")


def test_journal_and_helper(monkeypatch):
    lines = "\n".join(json.dumps(x) for x in (
        {"MESSAGE": "Bluetooth: hci0: command tx timeout", "SYSLOG_IDENTIFIER": "kernel",
         "__REALTIME_TIMESTAMP": "5000000"}, {"MESSAGE": [1, 2]}, {"x": 1}))
    assert diagnose.parse_journal(lines + "\nlixo") == [
        (5, "Bluetooth: hci0: command tx timeout", False)]
    monkeypatch.setattr(ops, "_journal", lambda *a: lines if "-k" in a else "")
    events = json.loads(ops.kernel_events(LOG))
    assert [e["previous"] for e in events] == [False, True]


@pytest.mark.parametrize("text,label,base,debian", [
    ('ID=debian\nNAME="Debian GNU/Linux"\nVERSION_ID="13"\n', "Debian 13", "debian", True),
    ('ID=ubuntu\nID_LIKE=debian\nNAME="Ubuntu"\nVERSION_ID="24.04"\n', "Ubuntu 24.04", "ubuntu",
     False),
    ('ID=linuxmint\nID_LIKE="ubuntu debian"\nNAME="Linux Mint"\nVERSION_ID="22"\n',
     "Linux Mint 22", "ubuntu", False),
    ('ID=kali\nID_LIKE=debian\nNAME="Kali GNU/Linux"\n', "Kali", "debian", False),
    ('ID=fedora\nNAME="Fedora"\n', "Fedora", "", False),
])
def test_distro(text, label, base, debian):
    found = distro.parse(text)
    assert (found.label, found.base, found.is_debian) == (label, base, debian)


@pytest.mark.parametrize("call", [lambda: ops.set_component("non-free", True, LOG),
                                  lambda: ops.set_vendor("amd", "31.70.1", True, LOG)])
def test_derivatives_keep_their_repositories(tmp_path, monkeypatch, call):
    (tmp_path / "etc").mkdir()
    (tmp_path / "etc/os-release").write_text("ID=ubuntu\nID_LIKE=debian\nVERSION_CODENAME=noble\n")
    monkeypatch.setattr(ops, "ROOT", str(tmp_path))
    with pytest.raises(RuntimeError, match="só são alterados no Debian"):
        call()
    assert not (tmp_path / "etc/apt").exists()


def test_diagnosis_offers_repairs():
    s = demo.DemoBackend().load()
    by_key = {x.key: x for x in s.diagnostics}
    ethernet = by_key["log:net_timeout:0000:00:1f.6"]
    assert ("reset", "0000:00:1f.6") in [fix for _t, fix in ethernet.actions]
    assert any(x.key == ethernet.key for x in s.suggestions)
    assert not any(x.key.startswith("log:acpi") for x in s.suggestions)


def test_workaround():
    s = demo.DemoBackend().load()
    s.diagnostics = advice.diagnostics(s, advice.Facts(events=[
        {"rule": "audio", "device": "0000:00:1f.3", "driver": "snd_hda_intel", "count": 1,
         "last": 0, "previous": False, "sample": ""}]))
    assert s.diagnostics[0].actions[0][1] == ("params", "snd_hda_intel", ["power_save=0"])


@pytest.mark.parametrize("fmt", report.FORMATS)
def test_report(fmt):
    s = demo.DemoBackend().load()
    s.devices[0].name = "Placa <x|y>"
    text = report.build(s, fmt)
    assert "0000:01:00.0" in text
    if fmt == "html":
        assert "<x|y>" not in text and "&lt;x|y&gt;" in text
    if fmt == "json":
        assert json.loads(text)["sections"]
    if fmt == "md":
        assert "Placa <x\\|y>" in text


def test_import_documentation(tmp_path):
    (tmp_path / "README.md").write_text(
        "# Driver\n## Installation\n```\nsudo apt install -y dkms \\\n  linux-headers-$(uname -r)"
        " libelf-dev\nsudo apt-get install bc; rm -rf /\n```\n## License\nGPL\n")
    (tmp_path / "install.sh").write_text("rm -rf /\n")
    (tmp_path / "dkms.conf").write_text('BUILD_DEPENDS[0]="mac80211"\n')
    (tmp_path / "src").mkdir()
    (tmp_path / "src/Makefile").write_text("obj-m += x.o\n")
    (tmp_path / "INSTALL").symlink_to("/etc/passwd")
    a = importdocs.analyze(str(tmp_path), "6.12.0")
    assert a.packages == ["dkms", "linux-headers-6.12.0", "libelf-dev", "bc"]
    assert a.documents == ["README.md"] and "GPL" not in a.instructions
    assert (a.scripts, a.depends, a.subfolders) == (["install.sh"], ["mac80211"], ["src"])


def test_build_failures():
    missing, = importdocs.diagnose_build("x.c:1: fatal error: openssl/sha.h: No such file\n"
                                         "/bin/sh: 1: flex: not found")
    assert missing.packages == ["libssl-dev", "flex"]
    api, = importdocs.diagnose_build("error: implicit declaration of function 'foo'")
    assert api.other_version and not api.packages
    header, = importdocs.diagnose_build("fatal error: linux/old.h: No such file")
    assert header.other_version
    assert importdocs.diagnose_build("???")[0].other_version


def test_reset_refuses_video_and_disks(monkeypatch):
    monkeypatch.setattr(ops, "current_driver", lambda *a: "i915")
    monkeypatch.setattr(ops, "read", lambda _p: "0x030000\n")
    with pytest.raises(ValueError, match="vídeo"):
        ops.reset_device("0000:00:02.0", LOG)
    monkeypatch.setattr(ops, "read", lambda _p: "0x010802\n")
    monkeypatch.setattr(ops, "device_in_use_by_disk", lambda *a: True)
    with pytest.raises(ValueError, match="disco"):
        ops.reset_device("0000:02:00.0", LOG)


def test_debug_is_not_a_bug():
    """Visto na máquina virtual: 'scsi_debug: version' não é falha do kernel."""
    assert not diagnose.analyze([(1, "scsi host2: scsi_debug: version 0191\n  dev_size_mb=8", False)])
    assert diagnose.analyze([(1, "BUG: unable to handle page fault", False)])
