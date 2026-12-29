# SPDX-License-Identifier: LGPL-2.1-only
import os, sys, tempfile, shutil
sys.path.insert(0, "/usr/share/devmgr")
from devmgr_gui.backend import Backend
from devmgr_gui import gitimport
s = Backend().load()
print("como usuário: dispositivos", len(s.devices), "| eventos", len(s.diagnostics), "| discos", len(s.disks))
d = tempfile.mkdtemp()
open(f"{d}/m.c", "w").write('#include <linux/module.h>\nMODULE_LICENSE("GPL");\n')
open(f"{d}/Makefile", "w").write("obj-m += m.o\n")
lines = []
try:
    r = gitimport.trial_build(d, s.devices, lines.append)
    print("OK  compilação de teste como usuário comum", r.modules)
except Exception as e:
    print("FALHA compilação de teste como usuário comum:", e, "\n".join(lines[-8:]))
