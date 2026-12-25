# SPDX-License-Identifier: LGPL-2.1-only
"""Traduções e atualização pelo GitHub, sem rede."""
import hashlib
import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "../core"), os.path.join(HERE, "../gui"), HERE]

import msgids  # noqa: E402
from devmgr_core import __version__, ops, update  # noqa: E402
from devmgr_gui import i18n  # noqa: E402


@pytest.fixture(params=["en", "es"])
def lang(request):
    i18n.set_language(request.param)
    yield request.param
    i18n.set_language("pt")


def test_every_text_is_translated():
    with open(os.path.join(HERE, "ignored_msgids.json"), encoding="utf-8") as f:
        ignored = set(json.load(f))
    missing = {k: where for k, where in msgids.extract().items()
               if re.search(r"[À-ú]| |^[A-ZÀ-Ú][a-zà-ú]{2,}", k)
               and k not in i18n.TABLE and k.strip() not in i18n.TABLE and k not in ignored}
    assert not missing


def test_placeholders_match():
    for key, translations in i18n.TABLE.items():
        assert len(translations) == 2, key
        assert [x.count("{}") for x in translations] == [key.count("{}")] * 2, key


@pytest.mark.parametrize("text,en", [
    ("Cancelar", "Cancel"),
    ("Desfeito: blacklist do módulo r8169", "Undone: blacklist of module r8169"),
    ("0000:01:00.0: sem driver → nvidia", "0000:01:00.0: no driver → nvidia"),
    ("Código aberto · GPL", "Open source · GPL"),
    ("O kernel procurou a.bin e não encontrou. O firmware-realtek instalado pode ser antigo "
     "para este hardware.", "The kernel looked for a.bin and did not find it. The installed "
     "firmware-realtek may be too old for this hardware."),
    ("O Bluetooth não funciona sem o BlueZ. Licença: Código aberto.",
     "Bluetooth does not work without BlueZ. License: Open source."),
    ("NVIDIA GeForce RTX 3060", "NVIDIA GeForce RTX 3060"),
])
def test_english(text, en):
    i18n.set_language("en")
    try:
        assert i18n.tr(text) == en
    finally:
        i18n.set_language("pt")


def test_portuguese_is_untouched():
    i18n.set_language("pt")
    assert i18n.tr("Cancelar") == "Cancelar"


def test_other_languages_change_text(lang):
    assert i18n.tr("Preferências") != "Preferências"


def test_language_follows_system():
    assert i18n.resolve("auto", {"LANG": "pt_BR.UTF-8"}) == "pt"
    assert i18n.resolve("auto", {"LANG": "es_AR.UTF-8"}) == "es"
    assert i18n.resolve("auto", {"LANG": "de_DE.UTF-8"}) == "en"
    assert i18n.resolve("es", {"LANG": "pt_BR.UTF-8"}) == "es"


def test_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(i18n, "CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(i18n, "SETTINGS", str(tmp_path / "settings.json"))
    assert i18n.load_settings() == i18n.DEFAULTS
    i18n.save_setting("language", "es")
    i18n.save_setting("check_updates", False)
    assert i18n.load_settings() == {"language": "es", "check_updates": False}
    (tmp_path / "settings.json").write_text('{"language": 5}')
    assert i18n.load_settings() == i18n.DEFAULTS


def release(version, data=b"deb", wrong=False):
    sums = "".join(f"{hashlib.sha256(b'x' if wrong else data).hexdigest()}  "
                   f"{update.package_file(p, version)}\n" for p in update.PACKAGES)

    def fetch(url, limit=0):
        return sums.encode() if url.endswith(update.SUMS) else data
    return fetch


def test_versions_and_urls():
    assert update.is_newer("0.10.0", "0.9.9")
    assert not update.is_newer("v0.4.0", "0.4.0")
    for bad in ("1.0", "1.0.0-rc1", "../1.0.0", ""):
        with pytest.raises(ValueError):
            update.parse_version(bad)
    assert update.allowed("https://objects.githubusercontent.com/x")
    for url in ("http://github.com/x", "https://github.com.example.org/x", "file:///etc/passwd"):
        assert not update.allowed(url)


def test_latest():
    found = update.latest(lambda _u, _l: json.dumps({"tag_name": "v9.0.1", "body": "n"}))
    assert (found.version, found.notes) == ("9.0.1", "n")


def test_download_checks_sums():
    assert len(update.download("9.0.0", release("9.0.0"))) == 2
    with pytest.raises(RuntimeError, match="não confere"):
        update.download("9.0.0", release("9.0.0", wrong=True))


def test_self_update_refuses_same_or_older():
    for version in (__version__, "0.0.1"):
        with pytest.raises(ValueError):
            ops.self_update(version, lambda _l: None)
