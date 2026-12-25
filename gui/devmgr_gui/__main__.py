# SPDX-License-Identifier: LGPL-2.1-only
import os
import sys

from devmgr_gui import i18n

# Os textos próprios do GTK e do libadwaita seguem o idioma escolhido na janela.
_original = os.environ.setdefault("DEVMGR_LANGUAGE", os.environ.get("LANGUAGE", ""))
if i18n.load_settings()["language"] != "auto":
    os.environ["LANGUAGE"] = i18n.language
elif _original:
    os.environ["LANGUAGE"] = _original
else:
    os.environ.pop("LANGUAGE", None)

from devmgr_gui.app import main  # noqa: E402

sys.exit(main())
