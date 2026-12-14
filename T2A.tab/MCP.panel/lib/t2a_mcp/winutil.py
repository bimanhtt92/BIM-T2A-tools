# -*- coding: utf-8 -*-
"""Tien ich chay duoc tren ca Revit .NET Framework (<=2024) va .NET 8 (2025+).

Tren .NET 8, mot so lop .NET (Process, WebClient...) nam o assembly rieng nen
IronPython khong tu thay: phai clr.AddReference truoc khi import.
"""
import os
import clr


def _load(names):
    for n in names:
        try:
            clr.AddReference(n)
        except Exception:
            pass


def start_file(path, workdir=None):
    """Mo file/chuong trinh nhu double-click (Shell Execute)."""
    errors = []
    try:
        _load(["System.Diagnostics.Process", "System.ComponentModel.Primitives", "System"])
        from System.Diagnostics import Process, ProcessStartInfo
        psi = ProcessStartInfo(path)
        psi.UseShellExecute = True
        if workdir:
            psi.WorkingDirectory = workdir
        Process.Start(psi)
        return
    except Exception as e:
        errors.append(str(e))
    try:
        os.startfile(path)
        return
    except Exception as e:
        errors.append(str(e))
    try:
        import subprocess
        subprocess.Popen('start "" "%s"' % path, cwd=workdir, shell=True)
        return
    except Exception as e:
        errors.append(str(e))
    raise Exception("Khong mo duoc %s: %s" % (path, " | ".join(errors)))


def http_get(url, timeout_ms=3000):
    """GET don gian, tra ve (ok, text_or_error)."""
    try:
        _load(["System.Net.Requests", "System.Net.Primitives", "System"])
        from System.Net import WebRequest
        from System.IO import StreamReader
        req = WebRequest.Create(url)
        req.Timeout = timeout_ms
        resp = req.GetResponse()
        try:
            return True, StreamReader(resp.GetResponseStream()).ReadToEnd()
        finally:
            resp.Close()
    except Exception as e:
        first = str(e)
    try:
        try:
            import urllib2 as _u
        except ImportError:
            import urllib.request as _u
        return True, _u.urlopen(url, timeout=timeout_ms / 1000.0).read()
    except Exception as e:
        return False, "%s | %s" % (first, e)


def current_pid():
    try:
        _load(["System.Diagnostics.Process", "System"])
        from System.Diagnostics import Process
        return Process.GetCurrentProcess().Id
    except Exception:
        return os.getpid() if hasattr(os, "getpid") else None
