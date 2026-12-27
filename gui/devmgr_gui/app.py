# SPDX-License-Identifier: LGPL-2.1-only
"""Interface GTK4/libadwaita do Gerenciador de Dispositivos."""
from __future__ import annotations

import os
import shutil
import sys
import threading
import time

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from devmgr_core import __version__, catalog, health, licenses, update, vendor as vd  # noqa: E402

from . import advice, fwupd, i18n, report, watch   # noqa: E402
from . import options as opt         # noqa: E402
from .backend import RUN, Backend, State  # noqa: E402
from .dialogs import (ImportDialog, JobDialog, configured_params, MokDialog, RepoDialog,  # noqa: E402
                      details_dialog, label)
from .hardware import CATEGORIES, Device  # noqa: E402
from .i18n import tr                       # noqa: E402

ICONS = {"Vídeo": ("video-display-symbolic", "icon-video"),
         "Rede": ("network-wired-symbolic", "icon-net"),
         "Áudio": ("audio-speakers-symbolic", "icon-audio"),
         "Armazenamento": ("drive-harddisk-symbolic", "icon-disk"),
         "USB": ("media-removable-symbolic", "icon-usb"),
         "Outros": ("computer-symbolic", "icon-other")}
ADVICE, FIRMWARE = "Sugestões", "Firmware dos aparelhos"
DIAGNOSIS = "Diagnóstico"
HISTORY, DKMS, REPOS = "Histórico e rollback", "Drivers DKMS", "Repositórios"


def when(ts: int) -> str:
    t, now = time.localtime(ts), time.localtime()
    clock = time.strftime("%H:%M", t)
    if t[:3] == now[:3]:
        return tr(f"hoje, {clock}")
    return time.strftime("%d/%m/%Y, ", t) + clock


def icon_for(d: Device) -> tuple[str, str]:
    icon, css = ICONS[d.category]
    text = d.name.lower()
    if d.category == "Rede":
        if "bluetooth" in text:
            icon = "bluetooth-active-symbolic"
        elif d.dev_class.startswith("0x0280") or "wi-fi" in text or "wifi" in text:
            icon = "network-wireless-symbolic"
    if d.category == "USB":
        icon = ("input-keyboard-symbolic" if "keyboard" in text else
                "input-mouse-symbolic" if "mouse" in text else icon)
    return icon, css


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app, backend, page: str = "Todos"):
        super().__init__(application=app, title=tr("Gerenciador de Dispositivos"))
        self.set_default_size(1320, 840)
        self.set_size_request(760, 480)
        self.backend = backend
        self.state = State()
        self.page = page
        self.expanded: str | None = None
        self.chosen: dict[str, str] = {}
        self.chosen_version: dict[tuple[str, str], str] = {}
        self.loading = False
        self.reload_again = False
        self.first_load = True
        self.ignored = set(watch.load_list("ignorados.json"))

        header = Adw.HeaderBar()
        self.refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text=tr("Atualizar"))
        self.refresh.connect("clicked", lambda *_: self.reload())
        self.search = Gtk.SearchEntry(placeholder_text=tr("Buscar dispositivo, ID ou driver…"),
                                      width_request=300)
        self.search.connect("search-changed", self.on_search)
        header.pack_start(self.refresh)
        header.pack_start(self.search)
        menu = Gio.Menu()
        menu.append(tr("Avisar quando o hardware mudar"), "win.watch")
        menu.append(tr("Exportar relatório de hardware…"), "win.export")
        menu.append(tr("Verificar atualizações"), "win.update")
        menu.append(tr("Preferências"), "win.preferences")
        menu.append(tr("Sobre"), "win.about")
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                       tooltip_text=tr("Menu")))
        content = Adw.ButtonContent(icon_name="folder-download-symbolic", label=tr("Importar do GitHub"))
        self.import_btn = Gtk.Button(child=content)
        self.import_btn.add_css_class("raised")
        self.import_btn.connect("clicked", lambda *_: ImportDialog(self).present(self))
        header.pack_end(self.import_btn)
        for name, fn in (("about", self.on_about), ("export", self.on_export),
                         ("preferences", self.on_preferences),
                         ("update", lambda *_: self.check_update(manual=True))):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", fn)
            self.add_action(action)
        action = Gio.SimpleAction.new_stateful(
            "watch", None, GLib.Variant("b", watch.autostart_enabled()))
        action.connect("activate", self.on_watch)
        action.set_enabled(not backend.demo)
        self.add_action(action)

        # barra lateral
        self.nav = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, vexpand=True, margin_top=10)
        self.nav.add_css_class("navigation-sidebar")
        self.nav.connect("row-activated", self.on_nav)
        self.footer = label("", "footer-note", margin_start=22, margin_bottom=16, margin_end=12)
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, width_request=270)
        side.add_css_class("sidebar-pane")
        side.append(Gtk.ScrolledWindow(child=self.nav, vexpand=True,
                                       hscrollbar_policy=Gtk.PolicyType.NEVER))
        side.append(self.footer)

        # conteúdo
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_top=22,
                            margin_bottom=22, margin_start=32, margin_end=32)
        self.scroller = Gtk.ScrolledWindow(
            child=Adw.Clamp(maximum_size=1080, tightening_threshold=1000, child=self.body), vexpand=True, hexpand=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER)
        spinner = Adw.StatusPage(title=tr("Lendo o hardware…"))
        spinner.set_child(Gtk.Spinner(spinning=True, width_request=36, height_request=36))
        self.stack = Gtk.Stack(hexpand=True)
        self.stack.add_named(spinner, "loading")
        self.stack.add_named(self.scroller, "content")

        split = Gtk.Box()
        split.append(side)
        split.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        split.append(self.stack)
        self.toasts = Adw.ToastOverlay(child=split)

        # barra inferior
        self.last = label("", ellipsize=Pango.EllipsizeMode.END, hexpand=True, use_markup=True)
        self.undo_btn = Gtk.Button(label=tr("Desfazer"), visible=False)
        self.undo_btn.connect("clicked", lambda *_: self.on_undo(self.state.last_change))
        bar = Gtk.Box(spacing=12)
        bar.add_css_class("status-bar")
        bar.append(Gtk.Image(icon_name="document-open-recent-symbolic"))
        bar.append(self.last)
        bar.append(self.undo_btn)

        view = Adw.ToolbarView(top_bar_style=Adw.ToolbarStyle.RAISED_BORDER)
        view.add_top_bar(header)
        view.add_bottom_bar(bar)
        view.set_content(self.toasts)
        self.set_content(view)
        self.reload()
        # Conectar ou retirar um dispositivo atualiza a janela sozinho.
        self.monitor = None if backend.demo else watch.HardwareMonitor(self.reload)
        self.connect("close-request", lambda *_: self.monitor and self.monitor.stop())
        if not backend.demo and i18n.load_settings()["check_updates"]:
            self.check_update(manual=False)

    # ------------------------------------------------------------- estado

    def toast(self, msg: str) -> None:
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(tr(msg)), timeout=6))

    def reload(self) -> None:
        if self.loading:
            self.reload_again = True
            return
        self.loading = True
        self.refresh.set_sensitive(False)
        if self.first_load:
            self.stack.set_visible_child_name("loading")

        def work():
            try:
                state, error = self.backend.load(), None
            except Exception as e:  # noqa: BLE001
                state, error = None, str(e)
            GLib.idle_add(done, state, error)

        def done(state, error):
            self.loading = False
            self.refresh.set_sensitive(True)
            if state:
                old, self.state = self.state, state
                if not self.first_load:
                    self.announce(old, state)
                if self.first_load:
                    self.expanded = self.pick_initial(state)
                self.first_load = False
            else:
                self.toast(f"Falha ao ler o hardware: {error}")
            self.render()
            self.stack.set_visible_child_name("content")
            if self.reload_again:
                self.reload_again = False
                self.reload()
            return False
        threading.Thread(target=work, daemon=True).start()

    def announce(self, old: State, new: State) -> None:
        """Avisa o que entrou ou saiu desde a última leitura."""
        added, gone = watch.difference(old.devices, new.devices)
        for d in added[:2]:
            tip = next((x for x in self.tips() if x.address == d.address), None)
            text = f"driver {d.driver}" if d.driver else "sem driver"
            toast = Adw.Toast(title=GLib.markup_escape_text(tr(f"Conectado: {d.name} · {text}")), timeout=8)
            if tip:
                toast.set_button_label(tr("Ver sugestão"))
                toast.connect("button-clicked", lambda *_: self.go(ADVICE))
            self.toasts.add_toast(toast)
        if gone and not added:
            self.toast(f"Removido: {gone[0].name}")

    def tips(self) -> list:
        return [x for x in self.state.suggestions if x.key not in self.ignored]

    def go(self, page: str) -> None:
        self.page = page
        self.render_nav()
        self.render_body()
        self.scroller.get_vadjustment().set_value(0)

    @staticmethod
    def pick_initial(state: State) -> str | None:
        """Abre o primeiro dispositivo que tem algo a decidir."""
        for d in state.devices:
            if any(o.recommended and not o.current for o in state.options[d.address]):
                return d.address
        return next((d.address for d in state.devices if d.category == "Vídeo"), None)

    def render(self) -> None:
        self.render_nav()
        self.render_body()
        s = self.state
        helper = "demonstração" if self.backend.demo else "conectado" if s.helper else "não instalado"
        self.footer.set_label(f"{s.system}\nHelper: {tr(helper)}")
        entry = s.last_change
        self.undo_btn.set_visible(bool(entry and entry.get("undo") is not None))
        self.last.set_markup(
            f"{tr('Última alteração:')} <b>{GLib.markup_escape_text(tr(entry['summary']))}</b> · "
            f"{when(entry['time'])}" if entry else tr("Nenhuma alteração feita por este aplicativo"))

    def render_nav(self) -> None:
        self.nav.remove_all()
        s = self.state
        counts = [("Todos", len(s.devices))]
        counts += [(c, sum(d.category == c for d in s.devices)) for c in CATEGORIES]
        counts += [None, (ADVICE, len(self.tips())), (DIAGNOSIS, len(s.diagnostics)),
                   (FIRMWARE, len(s.firmware)),
                   (HISTORY, len(s.history)), (DKMS, len(s.dkms)),
                   (REPOS, sum(x.enabled for x in s.sources))]
        for item in counts:
            if item is None:
                row = Gtk.ListBoxRow(selectable=False, activatable=False,
                                     child=Gtk.Separator(valign=Gtk.Align.CENTER))
                row.add_css_class("nav-gap")
                self.nav.append(row)
                continue
            name, count = item
            box = Gtk.Box()
            box.append(label(name, hexpand=True))
            box.append(label(str(count), "count"))
            row = Gtk.ListBoxRow(child=box, name=name)
            row.add_css_class("nav-row")
            self.nav.append(row)
            if name == self.page:
                self.nav.select_row(row)

    def on_nav(self, _box, row) -> None:
        self.page = row.get_name()
        self.render_body()
        self.scroller.get_vadjustment().set_value(0)

    def on_search(self, _entry) -> None:
        if self.page in (ADVICE, DIAGNOSIS, FIRMWARE, HISTORY, DKMS, REPOS) and self.search.get_text():
            self.page = "Todos"
            self.render_nav()
        self.render_body()

    def render_body(self) -> None:
        while child := self.body.get_first_child():
            self.body.remove(child)
        {ADVICE: self.render_advice, DIAGNOSIS: self.render_diagnosis, FIRMWARE: self.render_firmware, HISTORY: self.render_history, DKMS: self.render_dkms,
         REPOS: self.render_repos}.get(self.page, self.render_devices)()

    def banner(self, title: str, text: str, button: str | None, on_click=None) -> None:
        box = Gtk.Box(spacing=16)
        box.add_css_class("mok-banner")
        box.append(Gtk.Image(icon_name="dialog-warning-symbolic"))
        box.append(label(f"<b>{tr(title)}</b> {tr(text)}", use_markup=True, wrap=True, hexpand=True))
        if button:
            btn = Gtk.Button(label=tr(button), valign=Gtk.Align.CENTER)
            btn.connect("clicked", lambda *_: on_click())
            box.append(btn)
        self.body.append(box)

    # ------------------------------------------------------- dispositivos

    def visible_devices(self) -> list[Device]:
        query = self.search.get_text().lower().strip()
        out = []
        for d in self.state.devices:
            if self.page != "Todos" and d.category != self.page:
                continue
            text = " ".join([d.name, d.address, d.ids, d.driver or "", d.category, *d.candidates,
                             *(o.title for o in self.state.options.get(d.address, []))]).lower()
            if all(word in text for word in query.split()):
                out.append(d)
        return out

    def render_devices(self) -> None:
        s = self.state
        mok = s.secure_boot and not s.mok_enrolled
        if mok:
            self.banner("Secure Boot ativo.", "Drivers compilados (DKMS) precisam ser assinados "
                        "com uma chave MOK para carregar.", "Configurar chave MOK",
                        lambda: MokDialog(self).present(self))
        if not s.helper:
            self.banner("Somente visualização.", "Instale o pacote devmgr-helper para "
                        "trocar drivers.", None)
        problems = sum(x.level == advice.PROBLEM for x in self.tips())
        # Um aviso por vez: com o do Secure Boot, o número na barra lateral basta.
        if problems and not mok and self.page == "Todos" and not self.search.get_text():
            self.banner(f"{problems} problemas de hardware com sugestão." if problems > 1
                        else f"{problems} problema de hardware com sugestão.",
                        "", "Ver sugestões", lambda: self.go(ADVICE))
        devices = self.visible_devices()
        if not devices:
            self.body.append(Adw.StatusPage(icon_name="edit-find-symbolic",
                                            title=tr("Nenhum dispositivo encontrado")))
            return
        for category in CATEGORIES:
            group = [d for d in devices if d.category == category]
            if not group:
                continue
            self.body.append(label(tr(category).upper(), "section-title", margin_top=6))
            listbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            listbox.add_css_class("card")
            for i, d in enumerate(group):
                if i:
                    listbox.append(Gtk.Separator())
                listbox.append(self.device_widget(d))
            self.body.append(listbox)

    def device_widget(self, d: Device) -> Gtk.Widget:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        icon_name, css = icon_for(d)
        icon = Gtk.Image(icon_name=icon_name, pixel_size=22, valign=Gtk.Align.CENTER)
        icon.add_css_class("device-icon")
        icon.add_css_class(css)
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True,
                        valign=Gtk.Align.CENTER)
        texts.append(label(d.name or d.ids, "heading", ellipsize=Pango.EllipsizeMode.END,
                           tooltip_text=d.name))
        ids = f" · <tt>{d.ids}</tt>" if d.ids else ""
        texts.append(label(GLib.markup_escape_text(d.location) + ids, "dim-text", use_markup=True))
        tips = [x for x in self.tips() if x.address == d.address]
        text, style = opt.status(d)
        pill = label(text, "pill", valign=Gtk.Align.CENTER)
        pill.add_css_class(style)
        arrow = Gtk.Image(icon_name="pan-down-symbolic")
        head = Gtk.Box(spacing=16)
        warn = Gtk.Image(icon_name="dialog-information-symbolic", visible=bool(tips),
                         tooltip_text="\n".join(tr(x.title) for x in tips))
        warn.add_css_class("warn-text" if any(x.level == advice.PROBLEM for x in tips) else "dim-text")
        for w in (icon, texts, warn, pill, arrow):
            head.append(w)
        button = Gtk.Button(child=head)
        button.add_css_class("flat")
        button.add_css_class("device-head")
        revealer = Gtk.Revealer()
        outer.append(button)
        outer.append(revealer)

        def show(opened: bool) -> None:
            arrow.set_from_icon_name("pan-up-symbolic" if opened else "pan-down-symbolic")
            if opened and not revealer.get_child():
                revealer.set_child(self.device_panel(d))
            revealer.set_reveal_child(opened)

        def toggle(*_):
            opened = not revealer.get_reveal_child()
            self.expanded = d.address if opened else None
            show(opened)
        button.connect("clicked", toggle)
        if self.expanded == d.address:
            revealer.set_transition_duration(0)
            show(True)
            revealer.set_transition_duration(200)
        return outer

    def device_panel(self, d: Device) -> Gtk.Widget:
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, margin_start=82,
                        margin_end=18, margin_top=16, margin_bottom=20)
        wrapper = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        wrapper.append(Gtk.Separator())
        wrapper.append(panel)
        options = self.state.options.get(d.address, [])
        notes = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=10,
                            max_children_per_line=4, halign=Gtk.Align.START)
        apply = Gtk.Button()
        details = Gtk.Button(label=tr("Detalhes técnicos"))
        details.connect("clicked", lambda *_: details_dialog(self, d).present(self))
        buttons = Gtk.Box(spacing=10, halign=Gtk.Align.END)
        buttons.append(details)
        if not options:
            text = ("Este item não usa um driver próprio." if opt.needs_no_driver(d) else
                    "Nenhum driver conhecido no Debian para este dispositivo. "
                    "Você pode importar um do GitHub.")
            panel.append(label(text, "dim-text", wrap=True))
            panel.append(buttons)
            return wrapper

        buttons.append(apply)
        wanted = self.chosen.get(d.address)
        selected = (next((o for o in options if o.key == wanted), None)
                    or next((o for o in options if o.recommended), None)
                    or next((o for o in options if o.current), options[0]))
        cards = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        # Versão e licença da opção escolhida
        chooser = Gtk.Box(spacing=10)
        drop = Gtk.DropDown(valign=Gtk.Align.CENTER)
        license_text = label("", "small", wrap=True, hexpand=True, valign=Gtk.Align.CENTER)
        more = Gtk.Button(label=tr("Mais versões…"), valign=Gtk.Align.CENTER,
                          tooltip_text=tr("Ativa o repositório backports do Debian"))
        more.add_css_class("flat")
        more.connect("clicked", lambda *_: self.offer_backports())
        chooser.append(label("Versão", "small", "dim-text", valign=Gtk.Align.CENTER))
        for w in (drop, more, license_text):
            chooser.append(w)
        picked: dict = {}

        def refresh(*_):
            o = picked["option"]
            i = drop.get_selected()
            ver = o.versions[i] if o.versions and i < len(o.versions) else None
            picked["version"] = ver
            if ver:
                self.chosen_version[(d.address, o.key)] = ver.label
            keep = ver is None or ver.active
            pending = o.pending and keep or bool(ver and ver.pending)
            in_use = o.current and keep
            present = o.kind in ("firmware", "component") and o.installed and keep
            done = in_use or present or pending
            notes.remove_all()
            for text, style in self.notes_for(d, o, ver, done):
                notes.append(label(text, style, "small"))
            name = o.title.split(' (')[0]
            action = f"Instalar {name}" if o.kind in ("firmware", "component") else f"Aplicar {name}"
            apply.set_label(tr("Reinicie para usar" if pending else "Em uso" if in_use
                               else "Instalado" if present else action))
            apply.set_sensitive(not done and self.state.helper)
            (apply.remove_css_class if done else apply.add_css_class)("suggested-action")

        def select(o: opt.Option) -> None:
            self.chosen[d.address] = o.key
            picked["option"] = o
            license_text.set_label(tr("Licença: " + licenses.label(o.license)
                                      + (f". {o.note}." if o.note else "")))
            wanted_label = self.chosen_version.get((d.address, o.key))
            index = next((i for i, x in enumerate(o.versions) if x.label == wanted_label), None)
            if index is None:
                index = next((i for i, x in enumerate(o.versions) if x.active), 0)
            picked["busy"] = True
            drop.set_model(Gtk.StringList.new([tr(x.label) for x in o.versions] or [tr("Única")]))
            drop.set_selected(index)
            picked["busy"] = False
            drop.set_sensitive(len(o.versions) > 1)
            more.set_visible(not self.state.backports and self.state.helper)
            refresh()

        drop.connect("notify::selected", lambda *_: picked.get("busy") or refresh())
        first = None
        groups = list(dict.fromkeys(opt.GROUPS[o.kind] for o in options))
        for title in groups:
            members = [o for o in options if opt.GROUPS[o.kind] == title]
            if len(groups) > 1:
                cards.append(label(title, "small", "dim-text", margin_top=0 if title == groups[0] else 6))
            grid = Gtk.Grid(column_homogeneous=True, column_spacing=9, row_spacing=9)
            # Uma ou duas opções não devem ocupar a largura toda.
            for i in range(len(members), 3):
                grid.attach(Gtk.Box(hexpand=True), i, 0, 1, 1)
            for i, o in enumerate(members):
                card = self.option_card(o)
                if first:
                    card.set_group(first)
                first = first or card
                card.set_active(o is selected)
                card.connect("toggled", lambda b, o=o: b.get_active() and select(o))
                grid.attach(card, i % 3, i // 3, 1, 1)
            cards.append(grid)
        select(selected)
        apply.connect("clicked", lambda *_: self.apply_option(d, picked["option"], picked["version"]))
        for w in (cards, chooser, notes, buttons):
            panel.append(w)
        return wrapper

    @staticmethod
    def option_card(o: opt.Option) -> Gtk.ToggleButton:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        box.append(label(o.title, "option-title", ellipsize=Pango.EllipsizeMode.END,
                         tooltip_text=tr(o.title)))
        box.append(label(o.source, "dim-text", "small", ellipsize=Pango.EllipsizeMode.END,
                         tooltip_text=tr(o.source)))
        foot = Gtk.Box(spacing=8)
        text, style = o.badge
        foot.append(label(text, f"{style}-text", "small", hexpand=True,
                          ellipsize=Pango.EllipsizeMode.END))
        tag = label(licenses.LABEL[o.license[0]], "license", f"license-{o.license[0]}",
                    tooltip_text=tr(licenses.label(o.license)))
        foot.append(tag)
        box.append(foot)
        card = Gtk.ToggleButton(child=box, hexpand=True)
        card.add_css_class("option-card")
        return card

    def notes_for(self, d: Device, o: opt.Option, ver, done: bool) -> list[tuple[str, str]]:
        if done:
            return []
        out = []
        if o.kind == "module" and not o.dkms and ver and not ver.active and ver.packages:
            return [("✓ O kernel atual continua no menu de inicialização", "ok"),
                    ("! Troca o kernel inteiro, com todos os drivers dele", "warn-text"),
                    ("! Exige reinicialização", "warn-text")]
        if o.dkms and o.kind == "package":
            out.append(("✓ Headers do kernel instalados", "ok") if self.state.headers
                       else ("! Faltam os headers do kernel", "warn-text"))
        if o.kind in ("module", "package") and d.driver:
            out.append(("✓ Backup do driver atual será salvo", "ok"))
        else:
            out.append(("✓ Pode ser desfeito pelo histórico", "ok"))
        if ver and ver.components:
            out.append((f"! Ativa o componente {', '.join(ver.components)}", "warn-text"))
        if ver and ver.vendor and self.state.vendors.get(ver.vendor) != ver.vendor_version:
            out.append((f"! Ativa o repositório oficial da {vd.VENDORS[ver.vendor].title}",
                        "warn-text"))
        if o.unsigned:
            out.append(("! Bloqueado pelo Secure Boot até ser assinado", "warn-text"))
        if d.category == "Rede" and o.kind == "module" and d.driver:
            out.append(("! A conexão cai durante a troca", "warn-text"))
        if o.reboot:
            out.append(("! Exige reinicialização", "warn-text"))
        return out

    # -------------------------------------------------------------- ações

    def confirm(self, heading: str, body: str, action: str, on_yes, danger: bool = False) -> None:
        dlg = Adw.AlertDialog(heading=tr(heading), body=tr(body))
        dlg.add_response("cancel", tr("Cancelar"))
        dlg.add_response("yes", tr(action))
        dlg.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE if danger
                                    else Adw.ResponseAppearance.SUGGESTED)
        dlg.set_close_response("cancel")
        dlg.connect("response", lambda _d, r: on_yes() if r == "yes" else None)
        dlg.present(self)

    def job(self, title: str, method: str, signature: str, args: tuple,
            reboot: bool = False, then=None) -> None:
        """Executa no helper mostrando o progresso. then() roda se der certo."""
        JobDialog(self, title, method, signature, args, reboot, then).present(self)

    def in_thread(self, fn, done) -> None:
        def work():
            try:
                result, error = fn(), None
            except Exception as e:  # noqa: BLE001
                result, error = None, str(e)
            GLib.idle_add(lambda: done(result, error) or False)
        threading.Thread(target=work, daemon=True).start()

    def apply_option(self, d: Device, o: opt.Option, ver: opt.Version | None) -> None:
        installs = ver and ver.packages and not ver.active
        if o.kind == "module" and o.remove and not (installs and not o.dkms):
            self.plan_remove(o.remove, True,
                             f"Para voltar ao {o.title}, o pacote atual precisa sair.")
        elif installs:
            self.install_version(o, ver)
        elif o.kind == "module":
            text = f"{d.name}\n\nDe {d.driver or 'nenhum driver'} para {o.title}."
            if d.category == "Rede" and d.driver:
                text += ("\n\nA rede deste dispositivo cai por alguns segundos. Se o driver novo "
                         "não aceitar a placa, o anterior volta sozinho. Se ele aceitar mas a rede "
                         "não funcionar, use Desfazer neste computador.")
            if o.note:
                text += f"\n\n{o.note}."
            if o.reboot:
                text += "\n\nA troca acontece na próxima inicialização."
            if o.unsigned:
                text += "\n\nO Secure Boot vai recusar este módulo até a chave MOK ser registrada."
            self.confirm("Trocar o driver?", text, "Aplicar", lambda: self.job(
                f"Aplicando {o.title}", "BindDriver", "(ss)", (d.bind_address, o.module), o.reboot),
                danger=d.category == "Rede")

    def offer_backports(self) -> None:
        self.confirm("Ativar o backports?", "É o repositório oficial do Debian com versões mais "
                     "novas de drivers, firmware, Mesa e kernel, menos testadas que as da versão "
                     "estável. Ativá-lo não atualiza nada sozinho: as versões passam a aparecer "
                     "na lista.", "Ativar", lambda: self.job(
                         "Ativando backports", "SetComponent", "(sb)", ("backports", True)))

    def install_version(self, o: opt.Option, ver: opt.Version) -> None:
        """Ativa o que falta (componentes, fabricante) e então planeja os pacotes."""
        steps, reasons = [], []
        for c in (ver.components if self.state.distro.is_debian else []):
            steps.append((f"Ativando {c}", "SetComponent", "(sb)", (c, True)))
            reasons.append(tr(f"o componente {c} do Debian"))
        if ver.vendor and self.state.vendors.get(ver.vendor) != ver.vendor_version:
            title = vd.VENDORS[ver.vendor].title
            steps.append((f"Ativando o repositório da {title}", "SetVendor", "(ssb)",
                          (ver.vendor, ver.vendor_version, True)))
            reasons.append(tr(f"o repositório oficial da {title}"))

        def run_next():
            if steps:
                self.job(*steps.pop(0), then=run_next)
            else:
                self.plan_install(o, ver)
        if not steps:
            run_next()
            return
        needed = tr(" e ").join(reasons)
        self.confirm("Ativar repositórios?", f"Esta versão precisa de {needed}.\n\n"
                     f"Licença de {o.title}: {licenses.label(o.license)}.", "Ativar", run_next)

    def plan_install(self, o: opt.Option, ver: opt.Version) -> None:
        def work():
            version, release, names = ver.version, ver.release, ver.packages
            if ver.vendor_version:
                names = self.backend.from_origin(names, vd.VENDORS[ver.vendor].origin)
            if ver.branch:
                version = self.backend.newest("nvidia-driver", ver.branch)
                if not version:
                    raise RuntimeError(f"A série {ver.branch} não está mais no repositório.")
            return self.backend.simulate("install", names, release, version)

        def done(plan, error):
            if self.plan_failed(plan, error):
                return
            pin = [ver.vendor, f"{ver.branch}.*"] if ver.branch else []
            main = [p for p in ver.packages if p in plan.changes]
            auto = [n for n in plan.new if n not in main]
            body = [f"Licença: {licenses.label(o.license)}."]
            if ver.branch:
                body.append(f"As atualizações do sistema ficam na série {ver.branch}.")
            self.confirm_plan("Instalar esta versão?", body, plan, "Instalar", lambda: self.job(
                f"Instalando {o.title}", "ChangePackages", "(asasasas)",
                (plan.specs(ver.packages), plan.removed, auto, pin), o.reboot
                or ver.packages[0].startswith("linux-image")), bool(plan.removed))
        self.in_thread(work, done)

    def plan_failed(self, plan, error) -> bool:
        if error or plan.error:
            self.confirm("Não foi possível continuar", error or plan.error, "Entendi", lambda: None)
            return True
        return False

    def confirm_plan(self, heading, body, plan, action, on_yes, danger) -> None:
        """Mostra a lista exata do APT antes de executar."""
        for title, items in (
                ("Instalar", plan.new), ("Mudar de versão", plan.changed),
                ("Remover", plan.removed)):
            if items:
                body.append(f"{tr(title)} ({len(items)}): {', '.join(items[:25])}"
                            + (tr(f" e mais {len(items) - 25}") if len(items) > 25 else ""))
        self.confirm(heading, "\n\n".join(body), action, on_yes, danger)

    def plan_remove(self, names: list[str], reboot: bool, intro: str = "") -> None:
        def done(plan, error):
            if self.plan_failed(plan, error):
                return
            self.confirm_plan("Remover pacotes?", [intro] if intro else [], plan, "Remover",
                              lambda: self.job(f"Removendo {names[0]}", "RemovePackages", "(asas)",
                                               (names, plan.removed), reboot), True)
        self.in_thread(lambda: self.backend.simulate("remove", names), done)

    def on_undo(self, entry: dict | None) -> None:
        if entry:
            self.confirm("Desfazer alteração?", entry["summary"], "Desfazer", lambda: self.job(
                "Desfazendo", "Undo", "(s)", (entry["id"],),
                reboot=bool((entry.get("undo") or {}).get("initramfs")) and
                "bind" not in (entry.get("undo") or {})))

    # ------------------------------------------------------- outras páginas

    def group(self, title: str, description: str = "") -> Adw.PreferencesGroup:
        g = Adw.PreferencesGroup(title=tr(title), description=tr(description))
        self.body.append(g)
        return g

    @staticmethod
    def row(title: str, subtitle: str) -> Adw.ActionRow:
        return Adw.ActionRow(title=GLib.markup_escape_text(tr(title)),
                             subtitle=GLib.markup_escape_text(tr(subtitle)))

    def row_button(self, row, text: str, on_click, danger: bool = False) -> None:
        btn = Gtk.Button(label=tr(text), valign=Gtk.Align.CENTER, sensitive=self.state.helper)
        if danger:
            btn.add_css_class("destructive-action")
        btn.connect("clicked", lambda *_: on_click())
        row.add_suffix(btn)

    def render_advice(self) -> None:
        tips = self.tips()
        if not tips:
            self.body.append(Adw.StatusPage(
                icon_name="emblem-ok-symbolic", title=tr("Nenhuma sugestão"),
                description=tr("Drivers, firmware e configurações conferidos não têm correção pendente.")))
        for level in advice.ORDER:
            members = [x for x in tips if x.level == level]
            if not members:
                continue
            g = self.group(advice.TITLES[level])
            for x in members:
                row = self.row(x.title, x.detail)
                skip = Gtk.Button(icon_name="window-close-symbolic", valign=Gtk.Align.CENTER,
                                  tooltip_text=tr("Ignorar esta sugestão"))
                skip.add_css_class("flat")
                skip.connect("clicked", lambda _b, k=x.key: self.ignore({*self.ignored, k}))
                if x.button:
                    self.row_button(row, x.button, lambda x=x: self.apply_fix(x))
                elif x.address:
                    self.row_button(row, "Ver dispositivo", lambda x=x: self.show_device(x.address))
                row.add_suffix(skip)
                g.add(row)
        hidden = sum(x.key in self.ignored for x in self.state.suggestions)
        if hidden:
            show = Gtk.Button(label=tr(f"Mostrar ignoradas ({hidden})"), halign=Gtk.Align.START)
            show.add_css_class("flat")
            show.connect("clicked", lambda *_: self.ignore(set()))
            self.body.append(show)

    def render_diagnosis(self) -> None:
        g = self.group(DIAGNOSIS, "Erros de hardware nos registros desta inicialização e da "
                       "anterior. As correções podem não resolver defeitos físicos.")
        export = Gtk.Button(label=tr("Exportar relatório…"), valign=Gtk.Align.CENTER)
        export.connect("clicked", self.on_export)
        g.set_header_suffix(export)
        if not self.state.diagnostics:
            text = ("Os registros não têm erros de hardware reconhecidos." if self.state.helper
                    else "Instale o pacote devmgr-helper para ler os registros do sistema.")
            self.body.append(Adw.StatusPage(icon_name="emblem-ok-symbolic",
                                            title=tr("Nenhum erro encontrado"),
                                            description=tr(text)))
        for x in self.state.diagnostics:
            row = Adw.ExpanderRow(title=GLib.markup_escape_text(
                f"{x.name or tr('Sistema')}: {tr(x.title)}"))
            seen = tr(f"{x.count} ocorrência(s) · última: {when(x.last)}")
            if x.previous:
                seen += " · " + tr("inicialização anterior")
            row.set_subtitle(GLib.markup_escape_text(seen))
            icon = Gtk.Image(icon_name="dialog-warning-symbolic" if x.level == advice.PROBLEM
                             else "dialog-information-symbolic")
            row.add_prefix(icon)
            verdict = {"voltou": ("O erro voltou depois do reparo", "warn-text"),
                       "ok": ("Sem repetição desde o reparo", "good-text"),
                       "reiniciar": ("Reparo aplicado: reinicie para valer", "dim-text")}.get(x.repair)
            if verdict:
                row.add_suffix(label(verdict[0], verdict[1], valign=Gtk.Align.CENTER))
            body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12,
                           margin_bottom=12, margin_start=14, margin_end=14)
            body.append(label(x.advice, wrap=True))
            body.append(label(GLib.markup_escape_text(x.sample), "dim-text", wrap=True,
                              wrap_mode=Pango.WrapMode.WORD_CHAR, selectable=True,
                              use_markup=True))
            buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END)
            actions = list(x.actions)
            if x.undo:
                actions.insert(0, ("Desfazer o reparo", ("undo",)))
            if x.address and not any(f[0] == "device" for _t, f in actions):
                actions.append(("Ver dispositivo", ("device",)))
            for text, fix in actions:
                btn = Gtk.Button(label=tr(text),
                                 sensitive=self.state.helper or fix[0] == "device")
                if fix == ("undo",):
                    btn.connect("clicked", lambda _b, i=x.undo: self.on_undo(
                        next((e for e in self.state.history if e["id"] == i), None)))
                else:
                    btn.connect("clicked", lambda _b, x=x, f=fix: self.apply_fix(
                        advice.Suggestion(x.key, x.level, x.title, x.advice, x.address, "", f)))
                buttons.append(btn)
            body.append(buttons)
            row.add_row(Gtk.ListBoxRow(child=body, activatable=False, selectable=False))
            g.add(row)
        self.render_health()

    def render_health(self) -> None:
        """Discos (SMART) e temperaturas, abaixo dos erros dos registros."""
        if self.state.disks:
            g = self.group("Saúde dos discos", "Informada pelo próprio disco (SMART).")
            for d in self.state.disks:
                facts = [f"{d['temperature']} °C" if d.get("temperature") is not None else "",
                         tr(f"{d['hours']} horas de uso") if d.get("hours") is not None else "",
                         tr(f"{d['wear']}% da vida útil usada") if d.get("wear") is not None else ""]
                found = health.problems(d)
                row = self.row(f"{d['model'] or d['device']} · {d['device']}", "")
                row.set_subtitle(GLib.markup_escape_text(
                    "\n".join([" · ".join(filter(None, facts)), *map(tr, found)]).strip()))
                row.add_suffix(label("Atenção" if found else "Sem alertas",
                                     "warn-text" if found else "good-text",
                                     valign=Gtk.Align.CENTER))
                g.add(row)
        elif not self.backend.demo and not shutil.which("smartctl", path="/usr/sbin:/usr/bin"):
            g = self.group("Saúde dos discos")
            row = self.row("smartmontools não está instalado",
                           "Ele lê os alertas que os discos registram.")
            self.row_button(row, "Instalar", lambda: self.install_version(
                opt.Option("smartmontools", "smartmontools", "", "component",
                           license=(licenses.OPEN, "GPL")),
                opt.Version("", packages=["smartmontools"])))
            g.add(row)
        if self.state.temperatures:
            g = self.group("Temperaturas", "Lidas agora nos sensores que o kernel reconhece.")
            for t in self.state.temperatures:
                hot = t["limit"] and t["celsius"] >= t["limit"] - 5
                row = self.row(f"{t['chip']} · {t['label']}", "")
                row.add_suffix(label(f"{t['celsius']} °C", "warn-text" if hot else "dim-text",
                                     valign=Gtk.Align.CENTER))
                g.add(row)

    def ignore(self, keys: set[str]) -> None:
        self.ignored = keys
        if not self.backend.demo:
            watch.save_list("ignorados.json", list(keys))
        self.go(ADVICE)

    def show_device(self, address: str) -> None:
        self.expanded = address
        device = next((d for d in self.state.devices if d.address == address), None)
        if device:
            self.go(device.category)

    def apply_fix(self, x) -> None:
        """Leva a sugestão ao mesmo fluxo da escolha manual, com a mesma confirmação."""
        kind, *data = x.fix
        if kind == "device":
            self.show_device(x.address)
            return
        diagnosis = next((d for d in self.state.diagnostics if d.key == x.key), None)

        def remember(reboot: bool) -> None:
            if diagnosis and not self.backend.demo:
                watch.save_repair({"key": diagnosis.key, "name": diagnosis.name,
                                   "title": diagnosis.title, "time": time.time(),
                                   "reboot": reboot})
        if kind == "reset":
            self.confirm("Reiniciar o driver?", "O dispositivo para por alguns segundos e volta. "
                         "Se for a rede, a conexão cai nesse intervalo.", "Reiniciar driver",
                         lambda: self.job("Reiniciando o driver", "ResetDevice", "(s)", (data[0],),
                                          then=lambda: remember(False)))
            return
        if kind == "params":
            module, values = data
            merged = {**configured_params(module), **dict(x.split("=", 1) for x in values)}
            params = [f"{k}={val}" for k, val in merged.items()]
            self.confirm("Aplicar o ajuste?", f"O módulo {module} passará a usar: "
                         f"{', '.join(params)}. Vale ao reiniciar e pode ser desfeito pelo "
                         "histórico.", "Aplicar", lambda: self.job(
                             f"Salvando parâmetros de {module}", "SetModuleOptions", "(sas)",
                             (module, params), True, lambda: remember(True)))
            return
        if kind == "option":
            d = next((d for d in self.state.devices if d.address == x.address), None)
            o = next((o for o in self.state.options.get(x.address, []) if o.key == data[0]), None)
            if not d or not o:
                self.show_device(x.address)
                return
            ver = next((v for v in o.versions if v.label == data[1]), None) \
                or next((v for v in o.versions if v.active or v.label.endswith("· Debian 13")), None) \
                or (o.versions[0] if o.versions else None)
            self.apply_option(d, o, ver)
        elif kind == "install":
            name, packages, reboot = data[:3]
            firmware = name.startswith("firmware-") or name == "wireless-regdb"
            license_ = catalog.firmware_license(name) if firmware else (licenses.OPEN, "GPL")
            component = "non-free-firmware" if license_[0] == licenses.CLOSED else ""
            missing = [component] if component and not any(
                s.name == component and s.enabled for s in self.state.sources) else []
            option = opt.Option(name, name, "", "package", reboot=reboot, license=license_)
            version = data[3] if len(data) > 3 else ""
            self.install_version(option, opt.Version(name, version, "", packages, missing))
        elif kind == "fwupd":
            fw = next((x for x in self.state.firmware if x.id == data[0]), None)
            if fw and fw.update:
                self.update_firmware(fw, fw.update)
        elif kind == "enable":
            self.job("Reativando", "SetDeviceEnabled", "(sb)", (data[0], True))
        elif kind == "component":
            if data[0] == "backports":
                self.offer_backports()
            else:
                self.job(f"Ativando {data[0]}", "SetComponent", "(sb)", (data[0], True))
        elif kind == "dkms":
            self.job(f"Compilando {data[0]}", "RebuildDkms", "(ss)", tuple(data), True)
        elif kind == "mok":
            MokDialog(self).present(self)
        elif kind == "undo":
            self.on_undo(data[0])
        elif kind == "import":
            ImportDialog(self).present(self)
        elif kind == "reboot":
            self.confirm("Reiniciar agora?", "Salve o que estiver aberto antes.", "Reiniciar",
                         self.backend.reboot, True)

    def render_firmware(self) -> None:
        g = self.group(FIRMWARE, "Software gravado na BIOS, no SSD, em docks e outros aparelhos. As "
                       "versões vêm do LVFS, onde os fabricantes publicam. Não há como desfazer pelo "
                       "histórico.")
        if not self.state.fwupd:
            row = self.row("O fwupd não está instalado", "Ele lê e atualiza o firmware dos aparelhos. "
                           "Licença: código aberto.")
            self.row_button(row, "Instalar", lambda: self.install_version(
                opt.Option("fwupd", "fwupd", "", "component", license=(licenses.OPEN, "LGPL")),
                opt.Version("", packages=["fwupd"])))
            g.add(row)
            return
        refresh = Gtk.Button(label=tr("Buscar versões"), valign=Gtk.Align.CENTER,
                             tooltip_text=tr("Baixa a lista atual do LVFS"))
        refresh.connect("clicked", lambda *_: self.job("Buscando versões", RUN, "", tuple(fwupd.REFRESH)))
        g.set_header_suffix(refresh)
        if not self.state.firmware:
            g.add(self.row("Nenhum aparelho compatível", "O fwupd não reconheceu aparelhos atualizáveis."))
        for fw in self.state.firmware:
            state = ("Sem versões publicadas no LVFS" if not fw.releases else
                     f"Nova versão: {fw.update.version}" if fw.update else "Na versão mais nova")
            if not fw.updatable:
                state = "Não atualizável pelo fwupd"
            row = self.row(fw.name, " · ".join(filter(None, [fw.vendor, f"versão {fw.version}", state]))
                           + ("\nLicença: " + licenses.label(fw.releases[0].license) if fw.releases else ""))
            if fw.releases:
                items = fw.releases
                drop = Gtk.DropDown.new_from_strings(
                    [r.version + (tr(" (atual)") if r.version == fw.version else "") for r in items])
                drop.set_valign(Gtk.Align.CENTER)
                current = next((i for i, r in enumerate(items) if r.version == fw.version), 0)
                drop.set_selected(items.index(fw.update) if fw.update else current)
                button = Gtk.Button(valign=Gtk.Align.CENTER)

                def sync(*_, drop=drop, button=button, items=items, fw=fw):
                    r = items[drop.get_selected()]
                    button.set_label(tr("Atualizar" if r.newer else
                                        "Reinstalar" if r.version == fw.version else "Voltar versão"))
                sync()
                drop.connect("notify::selected", sync)
                button.connect("clicked", lambda _b, drop=drop, items=items, fw=fw:
                               self.update_firmware(fw, items[drop.get_selected()]))
                row.add_suffix(drop)
                row.add_suffix(button)
            g.add(row)

    def update_firmware(self, fw, release) -> None:
        text = (f"{fw.name}: {fw.version} → {release.version}\nLicença: "
                f"{licenses.label(release.license)}.\n\n")
        if release.summary:
            text += f"{release.summary}\n\n"
        text += ("Mantenha o computador na tomada e não o desligue durante a gravação: uma falha pode "
                 "inutilizar o aparelho. O histórico não desfaz esta mudança.")
        if fw.reboot:
            text += "\n\nA gravação termina ao reiniciar."
        self.confirm("Gravar este firmware?", text, "Gravar", lambda: self.job(
            f"Gravando {fw.name}", RUN, "", tuple(fwupd.install_command(fw, release.version)),
            fw.reboot), True)

    def render_history(self) -> None:
        g = self.group(HISTORY, "Tudo o que este aplicativo mudou no sistema.")
        if not self.state.history:
            g.add(self.row("Nenhuma alteração ainda", "As trocas de driver aparecem aqui."))
        for e in reversed(self.state.history):
            row = self.row(e["summary"], when(e["time"]))
            if e["undone"]:
                row.add_suffix(label("Desfeita", "dim-text"))
            elif e.get("undo") is not None:
                self.row_button(row, "Desfazer", lambda e=e: self.on_undo(e))
            g.add(row)

    def render_dkms(self) -> None:
        g = self.group(DKMS, "Drivers compilados neste computador e refeitos a cada kernel novo.")
        if not self.state.dkms:
            g.add(self.row("Nenhum driver DKMS", "Use Importar do GitHub para adicionar um."))
        for e in self.state.dkms:
            row = self.row(f"{e.name} {e.version}", f"{e.origin} · {e.status}\n"
                           f"{licenses.label(e.license)}")
            if e.package:
                self.row_button(row, "Remover pacote", lambda e=e: self.plan_remove(
                    [e.package], True), True)
            else:
                self.row_button(row, "Remover", lambda e=e: self.confirm(
                    "Remover driver?", f"{e.name} {e.version} sai do sistema. O dispositivo volta "
                    "ao driver do kernel ao reiniciar.", "Remover", lambda: self.job(
                        f"Removendo {e.name}", "RemoveDkms", "(ss)", (e.name, e.version), True),
                    True), True)
            g.add(row)

    def render_repos(self) -> None:
        if self.state.apt_error:
            self.banner("Não consegui ler o APT.", GLib.markup_escape_text(self.state.apt_error), None)
        if not self.state.distro.is_debian:
            self.banner("Distribuição derivada do Debian.", "Componentes e repositórios de "
                        "fabricantes são geridos pela própria distribuição.", None)
        g = self.group("Componentes do Debian", "Partes do repositório oficial.")
        g.set_visible(self.state.distro.is_debian)
        for src in (x for x in self.state.sources if x.kind == "component"):
            row = self.row(src.name, src.detail)
            if src.enabled and not src.managed:
                row.add_suffix(label("Ativo", "good-text", valign=Gtk.Align.CENTER,
                                     tooltip_text=tr("Definido nos arquivos do sistema")))
            else:
                self.row_button(row, "Desativar" if src.enabled else "Ativar",
                                lambda c=src: self.job(
                                    f"Desativando {c.name}" if c.enabled else f"Ativando {c.name}",
                                    "SetComponent", "(sb)", (c.name, not c.enabled)))
            g.add(row)
        g = self.group("Fabricantes", "Repositórios oficiais com mais versões de driver. Só entram "
                       "em uso quando você escolhe uma versão deles.")
        g.set_visible(self.state.distro.is_debian)
        for src in (x for x in self.state.sources if x.kind == "vendor"):
            row = self.row(vd.VENDORS[src.name].title, src.detail)
            newest = (vd.VENDORS[src.name].versions or ("",))[0]
            self.row_button(row, "Desativar" if src.enabled else "Ativar",
                            lambda c=src, n=newest: self.job(
                                f"Desativando {vd.VENDORS[c.name].title}" if c.enabled
                                else f"Ativando {vd.VENDORS[c.name].title}", "SetVendor", "(ssb)",
                                (c.name, "" if c.enabled else n, not c.enabled)))
            g.add(row)
        g = self.group("Repositórios extras", "Fontes fora da distribuição. Elas podem instalar "
                       "qualquer programa como administrador; adicione só as de confiança.")
        add = Gtk.Button(label=tr("Adicionar…"), valign=Gtk.Align.CENTER, sensitive=self.state.helper)
        add.connect("clicked", lambda *_: RepoDialog(self).present(self))
        g.set_header_suffix(add)
        repos = [x for x in self.state.sources if x.kind == "repo"]
        if not repos:
            g.add(self.row("Nenhum repositório extra", "Só os da distribuição estão em uso."))
        for src in repos:
            row = self.row(src.name, src.detail)
            if src.managed:
                self.row_button(row, "Remover", lambda n=src.name: self.job(
                    f"Removendo {n}", "RemoveRepository", "(s)", (n,)), True)
            g.add(row)
            for pkg in src.drivers:
                sub = self.row(pkg.name, f"Driver em {src.name} · v{pkg.installed or pkg.candidate}")
                if pkg.installed:
                    sub.add_suffix(label("Instalado", "good-text", valign=Gtk.Align.CENTER))
                else:
                    option = opt.Option(pkg.name, pkg.name, "", "package", reboot=True)
                    version = opt.Version(pkg.candidate, pkg.candidate, "", [pkg.name])
                    self.row_button(sub, "Instalar", lambda o=option, x=version:
                                    self.install_version(o, x))
                g.add(sub)

    # --------------------------------------------------------------- menu

    def on_watch(self, action, _param) -> None:
        enabled = not action.get_state().get_boolean()
        try:
            watch.set_autostart(enabled)
        except OSError as e:
            self.toast(f"Não consegui salvar: {e.strerror}")
            return
        action.set_state(GLib.Variant("b", enabled))
        self.toast("A partir do próximo login, um aviso aparece quando o hardware mudar."
                   if enabled else "Avisos desativados.")

    def on_about(self, *_):
        Adw.AboutDialog(application_name=tr("Gerenciador de Dispositivos"), version=__version__,
                        application_icon="org.devmgr.Gui",
                        website=f"https://github.com/{update.REPO}",
                        comments=tr("Veja o hardware instalado e escolha o driver de cada dispositivo "
                                    "no Debian 13.")).present(self)

    def on_preferences(self, *_):
        settings = i18n.load_settings()
        dlg = Adw.PreferencesDialog(title=tr("Preferências"))
        page = Adw.PreferencesPage()
        general = Adw.PreferencesGroup(title=tr("Idioma"))
        codes = list(i18n.LANGUAGES)
        combo = Adw.ComboRow(
            title=tr("Idioma do programa"),
            model=Gtk.StringList.new([tr(x) for x in i18n.LANGUAGES.values()]))
        combo.set_selected(codes.index(settings["language"])
                           if settings["language"] in codes else 0)
        general.add(combo)
        updates = Adw.PreferencesGroup(
            title=tr("Atualizações"),
            description=tr(f"Versão instalada: {__version__}. A verificação consulta o GitHub."))
        auto = Adw.SwitchRow(title=tr("Verificar ao abrir o aplicativo"),
                             active=settings["check_updates"])
        updates.add(auto)
        now = Gtk.Button(label=tr("Verificar agora"), valign=Gtk.Align.CENTER)
        now.connect("clicked", lambda *_: (dlg.close(), self.check_update(manual=True)))
        updates.set_header_suffix(now)
        page.add(general)
        page.add(updates)
        dlg.add(page)

        def save(key, value) -> bool:
            try:
                i18n.save_setting(key, value)
                return True
            except OSError as e:
                self.toast(f"Não consegui salvar: {e.strerror}")
                return False

        def language(*_):
            if save("language", codes[combo.get_selected()]):
                dlg.close()
                self.confirm("Reiniciar o aplicativo?",
                             "O idioma muda quando o aplicativo abre de novo.",
                             "Reiniciar agora", self.restart)

        combo.connect("notify::selected", language)
        auto.connect("notify::active", lambda *_: save("check_updates", auto.get_active()))
        dlg.present(self)

    def restart(self) -> None:
        if self.monitor:
            self.monitor.stop()
        os.execv(sys.executable, [sys.executable, "-P", "-m", "devmgr_gui", *sys.argv[1:]])

    def check_update(self, manual: bool) -> None:
        """Consulta o GitHub em segundo plano. Sem pedido, só fala se houver versão nova."""
        if self.backend.demo:
            self.toast("Demonstração: nada foi alterado.")
            return

        def done(release, error):
            if error:
                if manual:
                    self.toast(error)
            elif update.is_newer(release.version, __version__):
                self.offer_update(release)
            elif manual:
                self.toast("Você já tem a versão mais recente.")
        self.in_thread(update.latest, done)

    def offer_update(self, release) -> None:
        text = tr(f"Versão instalada: {__version__}. Versão nova: {release.version}.")
        if notes := release.notes.strip():
            text += "\n\n" + (notes[:900] + "…" if len(notes) > 900 else notes)
        if not self.state.helper and not self.loading:
            self.confirm("Há uma versão nova", text, "Entendi", lambda: None)
            return
        self.confirm("Há uma versão nova", text, "Atualizar", lambda: self.job(
            f"Atualizando para {release.version}", "UpdateApp", "(s)", (release.version,),
            then=lambda: self.confirm(
                "Atualização instalada", "Abra o aplicativo de novo para usar a versão nova.",
                "Reiniciar o aplicativo", self.restart)))

    def on_export(self, *_):
        dlg = Gtk.FileDialog(initial_name="relatorio-hardware.html",
                             title=tr("Salvar como .html, .md, .txt ou .json"))

        def done(d, res):
            try:
                path = d.save_finish(res).get_path()
            except GLib.Error:
                return
            fmt = os.path.splitext(path)[1].lstrip(".").lower()
            try:
                with open(path, "w") as f:
                    f.write(report.build(self.state, fmt if fmt in report.FORMATS else "txt"))
                self.toast("Relatório salvo.")
            except OSError as e:
                self.toast(f"Não consegui salvar: {e.strerror}")
        dlg.save(self, None, done)


class App(Adw.Application):
    def __init__(self, demo: bool, page: str = "Todos"):
        super().__init__(application_id="org.devmgr.Gui",
                         flags=Gio.ApplicationFlags.NON_UNIQUE if demo
                         else Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.demo, self.page = demo, page

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(os.path.dirname(__file__), "style.css"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_activate(self):
        if win := self.props.active_window:
            win.present()
            return
        if self.demo:
            from .demo import DemoBackend
            backend = DemoBackend()
        else:
            backend = Backend()
        MainWindow(self, backend, self.page).present()


def main() -> int:
    if "--watch" in sys.argv:
        return watch.Watcher().run(None)
    flags = ("--demo", "--sugestoes")
    return App("--demo" in sys.argv, ADVICE if "--sugestoes" in sys.argv else "Todos").run(
        [a for a in sys.argv if a not in flags])


if __name__ == "__main__":
    sys.exit(main())
