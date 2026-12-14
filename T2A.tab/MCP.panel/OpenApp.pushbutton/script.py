# -*- coding: utf-8 -*-
"""Mo ung dung T2A MCP (ket noi Claude Desktop voi Revit va AutoCAD)."""
__title__ = "T2A\nMCP"
__doc__ = "Mo ung dung T2A MCP de ket noi / ngat ket noi Claude Desktop."

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_PANEL = os.path.dirname(_HERE)
_LIB = os.path.join(_PANEL, "lib")
if os.path.isdir(_LIB) and _LIB not in sys.path:
    sys.path.insert(0, _LIB)

from pyrevit import forms
from t2a_mcp import config, winutil

LAUNCHER = "T2A MCP.bat"


def candidate_dirs():
    # 1. Duong dan ung dung da luu khi mo T2A MCP.bat
    saved = config.app_settings().get("app_dir")
    if saved:
        yield saved
    # 2. Panel dang chay tu ...\T2A MCP\bridge\MCP.panel
    yield os.path.dirname(os.path.dirname(_PANEL))


app_dir = None
for d in candidate_dirs():
    if d and os.path.isfile(os.path.join(d, LAUNCHER)):
        app_dir = d
        break

if not app_dir:
    forms.alert("Chua tim thay ung dung T2A MCP.\n\n"
                "Hay mo '%s' trong thu muc T2A MCP mot lan; "
                "lan sau nut nay se tu mo ung dung." % LAUNCHER, exitscript=True)

try:
    winutil.start_file(os.path.join(app_dir, LAUNCHER), app_dir)
except Exception as e:
    forms.alert("Khong mo duoc T2A MCP:\n%s" % e)
