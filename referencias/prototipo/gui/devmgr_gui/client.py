"""Cliente D-Bus para o helper privilegiado (org.devmgr.Helper)."""
from gi.repository import Gio, GLib

BUS_NAME = "org.devmgr.Helper"
OBJ_PATH = "/org/devmgr/Helper"
IFACE = "org.devmgr.Helper"


class HelperClient:
    def __init__(self):
        try:
            self.proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SYSTEM, Gio.DBusProxyFlags.NONE, None,
                BUS_NAME, OBJ_PATH, IFACE, None)
            self.available = self.proxy.get_name_owner() is not None or True
        except GLib.Error:
            self.proxy, self.available = None, False

    def _call(self, method: str, sig: str, *args) -> str:
        if not self.proxy:
            raise RuntimeError("Helper não instalado (pacote devmgr-helper).")
        # Flag ALLOW_INTERACTIVE_AUTHORIZATION: deixa o Polkit pedir a senha.
        res = self.proxy.call_sync(
            method, GLib.Variant(sig, args),
            Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION, 600_000, None)
        return res.unpack()[0]

    def version(self) -> str:
        return self._call("Version", "()")

    def bind_driver(self, address: str, driver: str) -> str:
        return self._call("BindDriver", "(ss)", address, driver)

    def blacklist(self, module: str) -> str:
        return self._call("Blacklist", "(s)", module)

    def install_dkms_from_git(self, url: str, commit: str) -> str:
        return self._call("InstallDkmsFromGit", "(ss)", url, commit)
