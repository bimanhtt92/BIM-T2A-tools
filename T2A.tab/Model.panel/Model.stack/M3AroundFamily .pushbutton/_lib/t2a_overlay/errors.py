# -*- coding: utf-8 -*-
"""Shared error handling for T2A tools: readable dialog + log at %APPDATA%\\T2A\\overlay_errors.log."""
import io
import os
import datetime
import traceback

LOG = os.path.join(os.environ.get('APPDATA', ''), 'T2A', 'overlay_errors.log')


def log_exception(tool, details):
    try:
        folder = os.path.dirname(LOG)
        if not os.path.isdir(folder):
            os.makedirs(folder)
        with io.open(LOG, 'a', encoding='utf-8') as f:
            f.write(u"\n[{}] {}\n{}\n".format(datetime.datetime.now(), tool, details))
    except Exception:
        pass


def report(tool, exc):
    details = traceback.format_exc()
    log_exception(tool, details)
    from Autodesk.Revit.UI import TaskDialog
    dlg = TaskDialog(u"{} — error".format(tool))
    dlg.MainInstruction = u"{}".format(exc)
    dlg.MainContent = u"Log: {}".format(LOG)
    dlg.ExpandedContent = details[-1500:]
    dlg.Show()


def run_tool(tool, main, *args, **kwargs):
    try:
        return main(*args, **kwargs)
    except SystemExit:
        return None
    except Exception as exc:
        report(tool, exc)
        return None
