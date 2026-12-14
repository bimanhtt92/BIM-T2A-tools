# -*- coding: utf-8 -*-
"""Cau hinh T2A MCP phia Revit.

Du lieu chung: %LOCALAPPDATA%\\T2A MCP
  bridge.json   : allow_exec, export_folder (Revit doc/ghi)
  settings.json : do ung dung T2A MCP ghi (app_dir, python, ...), Revit chi doc
Chay duoc tren IronPython 2.7/3.4 va CPython 3.
"""
import os
import io
import json

APP_NAME = "T2A MCP"
ROUTES_API = "t2a-mcp"
DEFAULTS = {
    "allow_exec": False,
    "export_folder": "",
}


def data_dir():
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, APP_NAME)
    if not os.path.isdir(folder):
        os.makedirs(folder)
    return folder


def config_path():
    return os.path.join(data_dir(), "bridge.json")


def _read(path):
    if os.path.isfile(path):
        try:
            with io.open(path, "r", encoding="utf-8-sig") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def load():
    cfg = dict(DEFAULTS)
    cfg.update(_read(config_path()))
    return cfg


def save(cfg):
    data = dict(DEFAULTS)
    data.update(cfg)
    text = json.dumps(data, indent=2, ensure_ascii=False)
    try:
        text = text.decode("utf-8")  # IronPython 2
    except AttributeError:
        pass
    with io.open(config_path(), "w", encoding="utf-8") as f:
        f.write(text)
    return data


def app_settings():
    return _read(os.path.join(data_dir(), "settings.json"))


def default_export_folder():
    folder = load().get("export_folder") or os.path.join(data_dir(), "export")
    if not os.path.isdir(folder):
        os.makedirs(folder)
    return folder
