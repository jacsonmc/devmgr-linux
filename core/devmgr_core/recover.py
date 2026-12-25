# SPDX-License-Identifier: LGPL-2.1-only
"""devmgr-recover: desfaz mudanças pelo terminal, quando a janela não abre.

    sudo devmgr-recover list          mostra o histórico
    sudo devmgr-recover undo [ID]     desfaz uma mudança (sem ID: a última)
    sudo devmgr-recover safe          retira todas as escolhas de driver do aplicativo

Funciona no console (Ctrl+Alt+F3) e no modo de recuperação do GRUB.
"""
from __future__ import annotations

import glob
import os
import sys
import time

from . import ops

# Só o que interfere na inicialização; repositórios e pacotes ficam como estão.
BOOT_FILES = ("/etc/modprobe.d/devmgr-*", "/etc/udev/rules.d/60-devmgr-*",
              "/etc/modules-load.d/devmgr-*")

TEXT = {
    "root": ("Rode como administrador: sudo devmgr-recover",
             "Run as administrator: sudo devmgr-recover"),
    "empty": ("Nenhuma mudança para desfazer.", "Nothing to undo."),
    "undone": ("desfeita", "undone"),
    "fixed": ("fica", "permanent"),
    "moved": ("Guardado em {}: {}", "Saved in {}: {}"),
    "nothing": ("Não há escolhas de driver deste aplicativo.",
                "There are no driver choices made by this application."),
    "restart": ("Reinicie o computador.", "Restart the computer."),
    "error": ("Falhou: {}", "Failed: {}"),
}


def say(key: str, *values) -> str:
    system = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG", "")
    return TEXT[key][0 if system.startswith("pt") else 1].format(*values)


def undoable() -> list[dict]:
    return [e for e in ops.history() if not e["undone"] and e.get("undo") is not None]


def show() -> None:
    for e in ops.history():
        state = say("undone") if e["undone"] else "" if e.get("undo") is not None else say("fixed")
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(e["time"]))
        print(f"{e['id']}  {when}  {e['summary']}  {f'[{state}]' if state else ''}".rstrip())


def safe_mode(log) -> int:
    """Move para uma pasta de resgate os arquivos que escolhem, bloqueiam ou ajustam drivers."""
    files = [f for pattern in BOOT_FILES for f in sorted(glob.glob(ops.p(pattern)))]
    if not files:
        print(say("nothing"))
        return 0
    dest = f"{ops.STATE}/recovery/{time.strftime('%Y%m%d-%H%M%S')}"
    os.makedirs(ops.p(dest), exist_ok=True)
    for path in files:
        os.replace(path, os.path.join(ops.p(dest), os.path.basename(path)))
    moved = {f[len(ops.ROOT):] for f in files}
    items = ops.history()
    for e in items:
        if moved & set((e.get("undo") or {}).get("files", {})):
            e["undone"] = True
    ops._save_history(items)
    ops.run(["udevadm", "control", "--reload"], log, check=False)
    ops._initramfs(log)
    print(say("moved", dest, ", ".join(sorted(os.path.basename(x) for x in moved))))
    print(say("restart"))
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    command = args[0] if args else ""
    if command not in ("list", "undo", "safe"):
        print(__doc__.strip())
        return 0 if command in ("-h", "--help", "help") else 2
    if not ops.ROOT and os.geteuid():
        print(say("root"))
        return 1
    try:
        if command == "list":
            show()
        elif command == "safe":
            return safe_mode(print)
        else:
            pending = undoable()
            if len(args) < 2 and not pending:
                print(say("empty"))
                return 0
            print(ops.undo(args[1] if len(args) > 1 else pending[-1]["id"], print))
            print(say("restart"))
    except Exception as e:  # noqa: BLE001 - é a última ferramenta; mostra o erro e sai
        print(say("error", e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
