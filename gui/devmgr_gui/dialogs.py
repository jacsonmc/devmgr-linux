# SPDX-License-Identifier: LGPL-2.1-only
"""Diálogos: progresso, detalhes, importação de código, repositório e MOK."""
from __future__ import annotations

import os
import re
import shutil

from gi.repository import Adw, Gio, GLib, Gtk, Pango

from devmgr_core import licenses, validate as v

from . import gitimport, importdocs
from . import options as opt
from .aptinfo import AptInfo
from .hardware import module_params
from .i18n import tr


def label(text: str, *classes: str, **props) -> Gtk.Label:
    w = Gtk.Label(label=text if props.get("use_markup") else tr(text), xalign=0, **props)
    for c in classes:
        w.add_css_class(c)
    return w


class LogView(Gtk.ScrolledWindow):
    def __init__(self, height: int = 220):
        self.view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True,
                                 wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.view.add_css_class("log-view")
        super().__init__(child=self.view, min_content_height=height, vexpand=True)
        self.add_css_class("card")

    def add(self, line: str) -> bool:
        buf = self.view.get_buffer()
        buf.insert(buf.get_end_iter(), line + "\n")
        mark = buf.create_mark(None, buf.get_end_iter(), False)
        self.view.scroll_mark_onscreen(mark)
        buf.delete_mark(mark)
        return False


def shell(dialog: Adw.Dialog, content: Gtk.Widget) -> None:
    view = Adw.ToolbarView()
    view.add_top_bar(Adw.HeaderBar())
    view.set_content(content)
    dialog.set_child(view)


def column(spacing: int = 14) -> Gtk.Box:
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, margin_top=6,
                   margin_bottom=20, margin_start=20, margin_end=20)


class JobDialog(Adw.Dialog):
    """Acompanha uma operação do helper."""

    def __init__(self, win, title, method, signature, args, reboot, then):
        super().__init__(title=tr(title), content_width=640, content_height=420, can_close=False)
        self.win, self.reboot, self.then = win, reboot, then
        box = column()
        self.status = label("Aguardando autorização…", wrap=True)
        self.spinner = Gtk.Spinner(spinning=True)
        top = Gtk.Box(spacing=10)
        top.append(self.spinner)
        top.append(self.status)
        self.log = LogView()
        self.buttons = Gtk.Box(spacing=10, halign=Gtk.Align.END)
        for w in (top, self.log, self.buttons):
            box.append(w)
        shell(self, box)
        win.backend.call(method, signature, args, self.on_progress, self.on_done)

    def on_progress(self, line: str) -> None:
        self.status.set_label(tr("Trabalhando…"))
        self.log.add(line)

    def on_done(self, result, error) -> None:
        self.set_can_close(True)
        self.spinner.set_visible(False)
        self.status.set_label(tr(f"Falhou: {error}" if error else result))
        self.status.add_css_class("warn-text" if error else "good-text")
        if not error and self.then:
            self.close()
            self.then()
            return
        self.win.reload()
        if not error and self.reboot:
            btn = Gtk.Button(label=tr("Reiniciar agora"))
            btn.connect("clicked", lambda *_: self.win.confirm(
                "Reiniciar o computador?", "Salve seu trabalho. Os serviços deste computador "
                "ficam fora do ar durante a reinicialização.", "Reiniciar",
                self.win.backend.reboot, True))
            self.buttons.append(btn)
        close = Gtk.Button(label=tr("Fechar"))
        close.connect("clicked", lambda *_: self.close())
        self.buttons.append(close)


def details_dialog(win, d) -> Adw.Dialog:
    dlg = Adw.Dialog(title=tr("Detalhes técnicos"), content_width=620, content_height=620)
    page = Adw.PreferencesPage()

    def group(title, items):
        g = Adw.PreferencesGroup(title=tr(title))
        for key, value in items:
            if value:
                row = Adw.ActionRow(title=tr(key), subtitle=GLib.markup_escape_text(tr(value)),
                                    subtitle_selectable=True)
                row.add_css_class("property")
                g.add(row)
        page.add(g)
        return g

    first = group("Dispositivo", [("Nome", d.name), ("Endereço", d.location), ("ID", d.ids),
                          ("Driver em uso", d.driver or ""), ("Módulo", d.module or ""),
                          *d.extra.items(), ("Modalias", d.modalias), ("Sysfs", d.sysfs)])
    protected = d.dev_class.startswith(v.PROTECTED_PCI) if d.bus == "pci" else d.dev_class == "09"
    if d.bus in ("pci", "usb") and not protected and (d.driver or d.disabled):
        toggle = Gtk.Button(label=tr("Reativar" if d.disabled else "Desativar"), valign=Gtk.Align.CENTER,
                            sensitive=win.state.helper)

        def switch(*_):
            def go():
                dlg.close()
                win.job("Reativando" if d.disabled else "Desativando", "SetDeviceEnabled", "(sb)",
                        (d.address, d.disabled))
            if d.disabled:
                go()
                return
            win.confirm(f"Desativar {d.name}?", "O dispositivo para agora e continua desligado após "
                        "reiniciar. Se for o seu teclado, mouse ou rede, você perde o acesso por ele. "
                        "Dá para reativar aqui ou pelo histórico.", "Desativar", go, True)
        toggle.connect("clicked", switch)
        first.set_header_suffix(toggle)
    for m in dict.fromkeys(filter(None, [d.module, *d.candidates])):
        info = win.state.modinfo.get(m)
        if not info:
            continue
        g = group(f"Módulo {m}", [
            ("Descrição", " ".join(info.get("description", []))),
            ("Arquivo", info["filename"][0]), ("Licença", licenses.label(licenses.of_module(info.get("license", [])))),
            ("Versão", ", ".join(info.get("version", []))),
            ("Assinado por", ", ".join(info.get("signer", []))),
            ("Depende de", ", ".join(x for x in info.get("depends", []) if x))])
        block = Gtk.Button(label=tr("Bloquear módulo"), valign=Gtk.Align.CENTER,
                           sensitive=win.state.helper)
        block.connect("clicked", lambda _b, m=m: win.confirm(
            f"Bloquear {m}?", "O kernel deixa de carregar este módulo sozinho. Os dispositivos que "
            "dependem dele param de funcionar após reiniciar. Dá para desfazer pelo histórico.",
            "Bloquear", lambda: (dlg.close(), win.job(
                f"Bloqueando {m}", "Blacklist", "(s)", (m,), True)), True))
        buttons = Gtk.Box(spacing=8)
        if info.get("parm"):
            params = Gtk.Button(label=tr("Parâmetros…"), valign=Gtk.Align.CENTER)
            params.connect("clicked", lambda _b, m=m: ParamsDialog(win, m).present(win))
            buttons.append(params)
        buttons.append(block)
        g.set_header_suffix(buttons)
    shell(dlg, page)
    return dlg


def configured_params(module: str) -> dict[str, str]:
    """Valores definidos por este aplicativo."""
    try:
        with open(f"/etc/modprobe.d/devmgr-options-{module}.conf") as f:
            text = f.read()
    except OSError:
        return {}
    m = re.search(r"^options \S+ (.*)$", text, re.M)
    return dict(x.split("=", 1) for x in m[1].split() if "=" in x) if m else {}


class ParamsDialog(Adw.Dialog):
    """Parâmetros de um módulo do kernel."""

    def __init__(self, win, module: str):
        super().__init__(title=tr(f"Parâmetros de {module}"), content_width=620, content_height=620)
        self.win, self.module, self.rows = win, module, {}
        page = Adw.PreferencesPage()
        g = Adw.PreferencesGroup(description=tr(
            "Deixe vazio para usar o padrão do driver. Um valor errado "
            "pode impedir o dispositivo de funcionar; o histórico desfaz."))
        saved = configured_params(module)
        for name, kind, text in module_params(win.state.modinfo[module]):
            try:
                with open(f"/sys/module/{module}/parameters/{name}") as f:
                    now = f.read().strip()
            except (OSError, UnicodeDecodeError):
                now = ""
            title = f"{name} ({kind})" if kind else name
            row = Adw.EntryRow(title=GLib.markup_escape_text(tr(f"{title} · em uso: {now}") if now else title),
                               text=saved.get(name, ""), tooltip_text=text)
            self.rows[name] = row
            g.add(row)
        save = Gtk.Button(label=tr("Salvar"), valign=Gtk.Align.CENTER, sensitive=win.state.helper)
        save.add_css_class("suggested-action")
        save.connect("clicked", lambda *_: self.save())
        g.set_header_suffix(save)
        page.add(g)
        self.toasts = Adw.ToastOverlay(child=page)
        shell(self, self.toasts)

    def values(self) -> list[str]:
        return [f"{n}={r.get_text().strip()}" for n, r in self.rows.items() if r.get_text().strip()]

    def save(self) -> None:
        values = self.values()
        bad = next((x for x in values if not v.ok(v.RE_PARAM, x)), None)
        if bad:
            self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(tr(f"Valor inválido: {bad}"))))
            return
        self.close()
        self.win.job(f"Salvando parâmetros de {self.module}", "SetModuleOptions", "(sas)",
                     (self.module, values), True)


class ImportDialog(Adw.Dialog):
    """Endereço, revisão, compilação de teste e instalação."""

    def __init__(self, win):
        super().__init__(title=tr("Importar do GitHub"), content_width=680, content_height=620)
        self.win = win
        self.refs: list[tuple[str, str]] = []
        self.review = None
        self.built = False
        self.reviewed_folder = ""
        self.lines: list[str] = []
        self.box = column()
        g = Adw.PreferencesGroup(description=tr(
            "Aceita GitHub, GitLab e Codeberg. O código vira parte "
            "do kernel, com acesso total ao computador: importe só de autores "
            "em quem você confia."))
        self.url = Adw.EntryRow(title=tr("Endereço ou dono/repositório"), show_apply_button=True)
        self.url.connect("apply", lambda *_: self.on_refs())
        self.url.connect("entry-activated", lambda *_: self.on_refs())
        self.ref = Adw.ComboRow(title=tr("Versão"), subtitle=tr("Informe o endereço primeiro"), sensitive=False)
        g.add(self.url)
        g.add(self.ref)
        self.folders: list[str] = []
        self.folder = Adw.ComboRow(title=tr("Pasta do módulo"), visible=False)
        self.folder.connect("notify::selected", lambda *_: self.on_folder())
        g.add(self.folder)
        self.box.append(g)
        self.status = label("", wrap=True, visible=False)
        self.help = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, visible=False)
        self.info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, visible=False)
        self.log = LogView(260)
        self.log.set_visible(False)
        self.next = Gtk.Button(label=tr("Buscar versões"), halign=Gtk.Align.END)
        self.next.add_css_class("suggested-action")
        self.next.connect("clicked", lambda *_: self.step())
        self.step = self.on_refs
        for w in (self.status, self.help, self.info, self.log, self.next):
            self.box.append(w)
        self.ref.connect("notify::selected", lambda *_: self.on_ref_changed())
        shell(self, Gtk.ScrolledWindow(child=self.box, hscrollbar_policy=Gtk.PolicyType.NEVER))

    def say(self, text: str, style: str = "") -> None:
        for c in ("warn-text", "good-text"):
            self.status.remove_css_class(c)
        if style:
            self.status.add_css_class(style)
        self.status.set_label(tr(text))
        self.status.set_visible(bool(text))

    def go(self, text: str, fn, done) -> None:
        """Roda fn em segundo plano com o botão travado."""
        self.say(text)
        self.next.set_sensitive(False)
        self.url.set_sensitive(False)
        self.ref.set_sensitive(False)

        def finished(result, error):
            self.next.set_sensitive(True)
            self.url.set_sensitive(True)
            self.ref.set_sensitive(bool(self.refs))
            if error:
                self.say(error, "warn-text")
            else:
                done(result)
        self.win.in_thread(fn, finished)

    def log_line(self, line: str) -> None:
        self.lines.append(line)
        GLib.idle_add(self.log.add, line)

    def clear_help(self) -> None:
        while child := self.help.get_first_child():
            self.help.remove(child)
        self.help.set_visible(False)

    def install_packages(self, names: list[str]) -> None:
        """Mesmo fluxo das outras instalações: mostra a lista do APT, confirma e registra
        no histórico, de onde dá para desfazer."""
        self.win.install_version(opt.Option("deps", ", ".join(names), "", "component"),
                                 opt.Version("", packages=names))

    def package_button(self, names: list[str]) -> Gtk.Button:
        btn = Gtk.Button(label=tr("Instalar dependências"), halign=Gtk.Align.START,
                         sensitive=self.win.state.helper)
        btn.connect("clicked", lambda *_: self.install_packages(names))
        return btn

    def analyze(self, path: str) -> tuple:
        """Documentação e dependências, com o que falta no APT (roda fora da janela)."""
        kernel = os.uname().release
        a = importdocs.analyze(path, kernel)
        needed = []
        if not os.path.isdir(f"/lib/modules/{kernel}/build"):
            needed.append(f"linux-headers-{kernel}")
        needed += [x for x, tool in (("build-essential", "gcc"), ("bubblewrap", "bwrap"))
                   if not shutil.which(tool)]
        wanted = list(dict.fromkeys(needed + a.packages))
        known = AptInfo(wanted, []).packages
        missing = [x for x in wanted if x in known and not known[x].installed]
        unknown = [x for x in wanted if x not in known]
        return a, missing, unknown

    def show_analysis(self, a, missing: list[str], unknown: list[str]) -> None:
        g = Adw.PreferencesGroup(title=tr("Documentação e dependências"), margin_top=12)

        def add(title: str, value: str) -> None:
            row = Adw.ActionRow(title=tr(title), subtitle=GLib.markup_escape_text(tr(value)),
                                subtitle_selectable=True)
            row.add_css_class("property")
            g.add(row)
        add("Documentos lidos", ", ".join(a.documents) or "nenhum")
        if missing:
            add("Pacotes que faltam", ", ".join(missing))
        elif a.packages:
            add("Pacotes citados", "todos já instalados")
        if unknown:
            add("Não encontrados nos repositórios", ", ".join(unknown))
        if a.depends:
            add("Outros módulos necessários", ", ".join(a.depends))
        if a.scripts:
            add("Instaladores próprios (não são executados)", ", ".join(a.scripts))
        if a.subfolders:
            add("Há módulos em subpastas", ", ".join(a.subfolders))
        if a.instructions:
            row = Adw.ExpanderRow(title=tr("Instruções de instalação do autor"),
                                  subtitle=tr("Só para leitura: confira antes de seguir"))
            row.add_row(Gtk.ListBoxRow(activatable=False, selectable=False, child=label(
                a.instructions, "small", wrap=True, selectable=True, margin_top=8,
                margin_bottom=8, margin_start=12, margin_end=12,
                wrap_mode=Pango.WrapMode.WORD_CHAR)))
            g.add(row)
        self.info.append(g)
        if missing:
            self.info.append(self.package_button(missing))

    def explain_failure(self) -> None:
        """Depois de uma compilação que falhou: causa provável e o que tentar."""
        self.clear_help()
        problems = importdocs.diagnose_build("\n".join(self.lines))
        for p in problems:
            self.help.append(label(p.text, wrap=True))
            if p.packages:
                self.help.append(self.package_button(p.packages))
        if any(p.other_version for p in problems) and len(self.refs) > 1:
            btn = Gtk.Button(label=tr("Procurar versão que compile"), halign=Gtk.Align.START)
            btn.connect("clicked", lambda *_: self.find_version())
            self.help.append(btn)
        self.help.set_visible(True)

    def find_version(self) -> None:
        """Compila de teste outros ramos e tags até um funcionar."""
        url = v.normalize_git_url(self.url.get_text())
        current = self.ref.get_selected()
        others = [(i, c) for i, (_n, c) in enumerate(self.refs)
                  if i != current and c != self.refs[current][1]][:5]
        devices = self.win.state.devices
        folder = self.selected_folder()
        self.clear_help()
        self.log.set_visible(True)

        def work():
            for i, commit in others:
                self.log_line(f"=== {self.refs[i][0]} ===")
                try:
                    path = os.path.join(gitimport.fetch(url, commit), folder)
                    r = gitimport.review(url, commit, path)
                    if not r.error:
                        return i, r, gitimport.trial_build(r.path, devices, self.log_line)
                except RuntimeError as e:
                    self.log_line(str(e))
            raise RuntimeError("Nenhuma das outras versões testadas compilou neste kernel.")

        def done(found):
            index, review, result = found
            self.ref.set_selected(index)     # volta os passos ao começo
            self.show_review(review)
            self.info.set_visible(False)
            self.log.set_visible(True)
            self.built_ok(result)
        self.go("Procurando uma versão que compile…", work, done)

    def built_ok(self, result) -> None:
        names = f"{', '.join(result.modules)} ({licenses.label(result.license)})"
        if result.devices:
            found = ", ".join(dict.fromkeys(d.name for d in result.devices))
            self.say(f"Compilou: {names}. Atende: {found}.", "good-text")
        else:
            self.say(f"Compilou: {names}. Nenhum dispositivo deste computador usa este "
                     "driver, então a instalação não teria efeito agora.", "warn-text")
        self.set_step("Instalar", self.on_install)
        self.next.set_sensitive(self.win.state.helper)

    def on_refs(self) -> None:
        try:
            url = v.normalize_git_url(self.url.get_text())
        except ValueError as e:
            self.say(str(e), "warn-text")
            return
        self.url.set_text(url)

        def done(refs):
            if not refs:
                self.say("O repositório está vazio.", "warn-text")
                return
            self.refs = refs
            self.ref.set_model(Gtk.StringList.new([f"{tr(n)} · {c[:7]}" for n, c in refs]))
            self.ref.set_subtitle(tr("O commit fica fixado na instalação"))
            self.ref.set_sensitive(True)
            self.say("")
            self.set_step("Baixar e revisar", self.on_fetch)
        self.go("Buscando versões…", lambda: gitimport.list_refs(url), done)

    def on_ref_changed(self) -> None:
        if self.refs:
            self.info.set_visible(False)
            self.log.set_visible(False)
            self.clear_help()
            self.folder.set_visible(False)
            self.built = False
            self.set_step("Baixar e revisar", self.on_fetch)

    def set_step(self, text: str, fn) -> None:
        self.next.set_label(tr(text))
        self.next.set_sensitive(True)
        self.step = fn

    def on_fetch(self) -> None:
        url = v.normalize_git_url(self.url.get_text())
        commit = self.refs[self.ref.get_selected()][1]
        self.go("Baixando o código…",
                lambda: self.review_and_analyze(url, commit), self.show_fetched)

    def review_and_analyze(self, url: str, commit: str, folder: str = "") -> tuple:
        path = gitimport.fetch(url, commit)
        if folder:
            path = os.path.join(path, folder)
        r = gitimport.review(url, commit, path)
        return r, self.analyze(r.path), folder

    def selected_folder(self) -> str:
        i = self.folder.get_selected()
        return self.folders[i] if self.folder.get_visible() and i < len(self.folders) else ""

    def on_folder(self) -> None:
        if not self.folder.get_visible() or self.selected_folder() == self.reviewed_folder:
            return
        url = v.normalize_git_url(self.url.get_text())
        commit = self.refs[self.ref.get_selected()][1]
        folder = self.selected_folder()
        self.info.set_visible(False)
        self.log.set_visible(False)
        self.clear_help()
        self.go("Baixando o código…",
                lambda: self.review_and_analyze(url, commit, folder), self.show_fetched)

    def show_fetched(self, found) -> None:
        r, analysis, folder = found
        self.reviewed_folder = folder
        self.show_review(r)
        self.show_analysis(*analysis)
        if folder:
            return
        # Sem módulo na raiz: deixa escolher a subpasta que tem um.
        self.folders = ["", *(x for x in analysis[0].subfolders if v.ok(v.RE_FOLDER, x))]
        self.folder.set_visible(False)
        if r.error and len(self.folders) > 1:
            self.folder.set_model(Gtk.StringList.new(
                [tr("raiz do repositório"), *self.folders[1:]]))
            self.folder.set_selected(0)
            self.folder.set_visible(True)

    def show_review(self, r) -> None:
        self.review = r
        while child := self.info.get_first_child():
            self.info.remove(child)
        g = Adw.PreferencesGroup(title=tr("Revisão"))
        rows = [("Driver", f"{r.name} {r.version}"), ("Commit", r.commit),
                ("Módulos", ", ".join(r.modules)), ("Licença", f"Código aberto · {r.license}" if r.license in ("GPL", "MIT", "BSD")
                 else r.license or "não informada"),
                ("Arquivos", str(r.files))]
        if r.generated and not r.error:
            rows.append(("dkms.conf", "O repositório não tem um; será criado a partir do Makefile"))
        for title, value in rows:
            row = Adw.ActionRow(title=tr(title), subtitle=GLib.markup_escape_text(tr(value)),
                                subtitle_selectable=True)
            row.add_css_class("property")
            g.add(row)
        for text in r.warnings:
            row = Adw.ActionRow(title=GLib.markup_escape_text(tr(text)))
            row.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic"))
            g.add(row)
        view = Gtk.Button(label=tr("Abrir o código"), valign=Gtk.Align.CENTER)
        view.connect("clicked", lambda *_: Gtk.FileLauncher.new(
            Gio.File.new_for_path(r.path)).launch(self.win, None, None))
        g.set_header_suffix(view)
        self.info.append(g)
        self.info.set_visible(True)
        if r.error:
            self.say(r.error, "warn-text")
            self.next.set_sensitive(False)
            return
        self.say("Confira o código. A compilação de teste roda sem internet e sem privilégios.")
        self.set_step("Compilar teste", self.on_build)

    def on_build(self) -> None:
        self.info.set_visible(False)     # dá espaço ao registro da compilação
        self.log.set_visible(True)
        self.clear_help()
        self.lines = []
        path, devices = self.review.path, self.win.state.devices

        def work():
            try:
                return gitimport.trial_build(path, devices, self.log_line), ""
            except RuntimeError as e:
                return None, str(e)

        def done(found):
            result, error = found
            if result:
                self.built_ok(result)
            else:
                self.say(error, "warn-text")
                self.explain_failure()
        self.go("Compilando…", work, done)

    def on_install(self) -> None:
        r = self.review
        folder = self.selected_folder()
        self.close()
        self.win.job(f"Instalando {r.name}", "InstallDkmsFromGit", "(ssass)",
                     (r.url, r.commit, r.modules if r.generated else [], folder))


class RepoDialog(Adw.Dialog):
    def __init__(self, win):
        super().__init__(title=tr("Adicionar repositório"), content_width=560)
        self.win, self.key = win, ""
        box = column()
        g = Adw.PreferencesGroup(description=tr("Copie os dados da página oficial do fornecedor."))
        self.rows = {}
        for key, title in (("name", "Nome curto (ex.: fornecedor)"), ("uri", "Endereço https"),
                           ("suite", "Suite (ex.: trixie)"), ("components", "Componentes (ex.: main)")):
            self.rows[key] = Adw.EntryRow(title=tr(title))
            g.add(self.rows[key])
        self.key_row = Adw.ActionRow(title=tr("Chave de assinatura (.asc)"), subtitle=tr("Nenhum arquivo"))
        pick = Gtk.Button(label=tr("Escolher…"), valign=Gtk.Align.CENTER)
        pick.connect("clicked", self.on_pick)
        self.key_row.add_suffix(pick)
        g.add(self.key_row)
        self.status = label("", "warn-text", wrap=True)
        ok = Gtk.Button(label=tr("Adicionar"), halign=Gtk.Align.END)
        ok.add_css_class("suggested-action")
        ok.connect("clicked", self.on_ok)
        for w in (g, self.status, ok):
            box.append(w)
        shell(self, box)

    def on_pick(self, _btn) -> None:
        def done(dlg, res):
            try:
                file = dlg.open_finish(res)
                self.key = file.load_contents(None)[1].decode()
                self.key_row.set_subtitle(GLib.markup_escape_text(file.get_basename()))
            except UnicodeDecodeError:
                self.status.set_label(tr("A chave precisa estar em formato texto (.asc)."))
            except GLib.Error:
                pass
        Gtk.FileDialog(title=tr("Chave de assinatura")).open(self.win, None, done)

    def on_ok(self, _btn) -> None:
        values = {k: r.get_text().strip() for k, r in self.rows.items()}
        checks = ((v.RE_REPO, "name", "Use letras minúsculas, números e hífen no nome."),
                  (v.RE_URI, "uri", "O endereço precisa começar com https://."),
                  (v.RE_SUITE, "suite", "Informe a suite."))
        for regex, key, msg in checks:
            if not v.ok(regex, values[key]):
                self.status.set_label(tr(msg))
                return
        if not self.key:
            self.status.set_label(tr("Escolha a chave de assinatura do repositório."))
            return
        self.close()
        self.win.job(f"Adicionando {values['name']}", "AddRepository", "(sssss)",
                     (*values.values(), self.key))


class MokDialog(Adw.Dialog):
    def __init__(self, win):
        super().__init__(title=tr("Configurar chave MOK"), content_width=520)
        self.win = win
        box = column()
        box.append(label(
            "O Secure Boot só aceita drivers assinados. Este passo cria uma chave deste computador "
            "e pede que o firmware confie nela.\n\n"
            "1. Crie abaixo uma senha temporária.\n"
            "2. Reinicie. Na tela azul, escolha Enroll MOK, Continue e Yes.\n"
            "3. Digite a mesma senha e reinicie de novo.", wrap=True))
        g = Adw.PreferencesGroup()
        self.one = Adw.PasswordEntryRow(title=tr("Senha temporária (8 ou mais caracteres)"))
        self.two = Adw.PasswordEntryRow(title=tr("Repita a senha"))
        g.add(self.one)
        g.add(self.two)
        self.status = label("Use só letras sem acento e números: a tela azul usa o teclado americano.",
                            "small", wrap=True)
        ok = Gtk.Button(label=tr("Criar e agendar"), halign=Gtk.Align.END, sensitive=win.state.helper)
        ok.add_css_class("suggested-action")
        ok.connect("clicked", self.on_ok)
        for w in (g, self.status, ok):
            box.append(w)
        shell(self, box)

    def on_ok(self, _btn) -> None:
        pw = self.one.get_text()
        if pw != self.two.get_text():
            self.status.set_label(tr("As senhas não são iguais."))
        elif not (8 <= len(pw) <= 64 and pw.isascii() and pw.isalnum()):
            self.status.set_label(tr("Use de 8 a 64 letras sem acento e números."))
        else:
            self.close()
            self.win.job("Registrando a chave MOK", "SetupMok", "(s)", (pw,), True)
