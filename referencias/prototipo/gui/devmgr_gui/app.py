"""Interface GTK4/libadwaita do Gerenciador de Dispositivos."""
import sys

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from .client import HelperClient    # noqa: E402
from .hardware import list_all      # noqa: E402


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Gerenciador de Dispositivos")
        self.set_default_size(900, 600)
        self.helper = HelperClient()

        header = Adw.HeaderBar()
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Atualizar")
        refresh.connect("clicked", lambda *_: self.populate())
        header.pack_start(refresh)
        git_btn = Gtk.Button(label="Importar do GitHub")
        git_btn.connect("clicked", self.on_import_git)
        header.pack_end(git_btn)

        self.toasts = Adw.ToastOverlay()
        self.listbox = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("boxed-list")
        clamp = Adw.Clamp(maximum_size=860, child=self.listbox,
                          margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        scroller = Gtk.ScrolledWindow(child=clamp, vexpand=True)
        self.toasts.set_child(scroller)

        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(self.toasts)
        self.set_content(view)
        self.populate()

    def toast(self, msg):
        self.toasts.add_toast(Adw.Toast(title=msg, timeout=4))

    def populate(self):
        while (row := self.listbox.get_first_child()) is not None:
            self.listbox.remove(row)
        for dev in list_all():
            row = Adw.ExpanderRow(
                title=dev.name or f"{dev.vendor_id}:{dev.device_id}",
                subtitle=f"{dev.bus.upper()} {dev.address} · driver: {dev.driver or 'nenhum'}")
            if dev.bus == "pci" and dev.candidates:
                model = Gtk.StringList.new(dev.candidates)
                combo = Adw.ComboRow(title="Driver a aplicar", model=model)
                if dev.driver in dev.candidates:
                    combo.set_selected(dev.candidates.index(dev.driver))
                apply = Gtk.Button(label="Aplicar", valign=Gtk.Align.CENTER)
                apply.add_css_class("suggested-action")
                apply.connect("clicked", self.on_apply, dev, combo)
                combo.add_suffix(apply)
                row.add_row(combo)
            else:
                row.add_row(Adw.ActionRow(title="Nenhum driver alternativo encontrado"))
            self.listbox.append(row)

    def on_apply(self, _btn, dev, combo):
        driver = combo.get_selected_item().get_string()
        try:
            self.toast(self.helper.bind_driver(dev.address, driver))
            self.populate()
        except Exception as e:  # noqa: BLE001
            self.toast(f"Falha: {e}")

    def on_import_git(self, _btn):
        dlg = Adw.AlertDialog(
            heading="Importar driver do GitHub",
            body="O código será compilado como módulo do kernel (DKMS) e "
                 "executado como root. Use apenas fontes confiáveis e fixe um commit.")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        url = Gtk.Entry(placeholder_text="https://github.com/usuario/driver.git")
        commit = Gtk.Entry(placeholder_text="Hash do commit (40 caracteres)")
        box.append(url)
        box.append(commit)
        dlg.set_extra_child(box)
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("install", "Compilar e instalar")
        dlg.set_response_appearance("install", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d, resp):
            if resp != "install":
                return
            try:
                self.toast(self.helper.install_dkms_from_git(url.get_text(), commit.get_text()))
            except Exception as e:  # noqa: BLE001
                self.toast(f"Falha: {e}")
        dlg.connect("response", on_resp)
        dlg.present(self)


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id="org.devmgr.Gui")

    def do_activate(self):
        (self.props.active_window or MainWindow(self)).present()


def main():
    return App().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
