"""Abre uma página da janela num X virtual, fotografa e informa os erros (roda na VM)."""
import os, subprocess, sys, traceback
page = sys.argv[1]
sys.path.insert(0, "/usr/share/devmgr")
errors = []
sys.excepthook = lambda *e: errors.append("".join(traceback.format_exception(*e)))
from devmgr_gui import app, backend
from gi.repository import GLib
PAGE = {"diag": app.DIAGNOSIS, "repo": "Repositórios"}.get(page)
class A(app.App):
    def do_activate(self):
        self.w = app.MainWindow(self, backend.Backend(), PAGE) if PAGE else app.MainWindow(self, backend.Backend())
        self.w.set_default_size(1100, 1000)
        self.w.present()
        GLib.timeout_add(20000, self.shot)
    def shot(self):
        subprocess.run(["import", "-window", "root", f"/tmp/gui-{page}.png"])
        self.quit()
A(False, PAGE).run([]) if PAGE else A(False, None).run([])
print("ERRORS", errors[-1500:] if errors else 0)
