# -*- coding: utf-8 -*-
"""Project Model Around Family — show the project model around the placed instance inside the Family Editor.

Self-contained: the library lives inside the button (_lib folder), so this button works in any extension.
"""
import os
import sys

_LIB = os.path.join(os.path.dirname(os.path.abspath(__file__)), '_lib')
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)


def _main():
    from t2a_overlay.dialog import show
    show(__revit__)


if __name__ == '__main__':
    from t2a_overlay.errors import run_tool
    run_tool(u"Overlay Ctx", _main)
