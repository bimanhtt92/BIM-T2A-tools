# -*- coding: utf-8 -*-
"""Bat/tat quyen cho Claude chay code Python trong Revit (tool revit_run_python)."""
__title__ = "Allow\nCode"
__doc__ = "Bat/tat quyen cho Claude chay code IronPython trong Revit."

import os
import sys

_LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib")
if os.path.isdir(_LIB) and _LIB not in sys.path:
    sys.path.insert(0, _LIB)

from pyrevit import forms
from t2a_mcp import config

cfg = config.load()
if cfg.get("allow_exec"):
    cfg["allow_exec"] = False
    config.save(cfg)
    forms.alert("Da TAT: Claude khong the chay code trong Revit.\n"
                "Cac tool doc/ghi parameter, xuat/link DWG van hoat dong.")
else:
    if forms.alert("Bat cho Claude chay code Python tuy y trong Revit?\n\n"
                   "Code chay trong Transaction va Undo duoc, nhung co the sua/xoa model. "
                   "Nen luu file truoc khi giao viec lon.", yes=True, no=True):
        cfg["allow_exec"] = True
        config.save(cfg)
        forms.alert("Da BAT. Nho tat lai khi khong dung.")
