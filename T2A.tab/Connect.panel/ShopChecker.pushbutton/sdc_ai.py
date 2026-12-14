# -*- coding: utf-8 -*-
"""Kết nối AI (Claude / OpenAI / Gemini) qua REST, dùng .NET nên chạy được trên IronPython."""
import os
import re
import json

import clr
def _addref(*names):
    """Nạp assembly .NET, bỏ qua nếu không có (Revit 2023-2024 dùng .NET Framework, 2025+ dùng .NET 8)."""
    for n in names:
        try:
            clr.AddReference(n)
        except Exception:
            pass

_addref("System", "System.Net", "System.Net.Requests", "System.Net.Primitives",
        "System.Net.ServicePoint", "System.Text.Encoding.Extensions")
from System import Convert
from System.IO import File, StreamReader
from System.Net import WebRequest, WebException, ServicePointManager, SecurityProtocolType
from System.Text import Encoding

PROVIDERS = ["anthropic", "openai", "gemini", "desktop"]
PROVIDER_LABELS = [u"Claude (Anthropic API)", u"OpenAI / API tương thích OpenAI", u"Google Gemini",
                   u"Claude Desktop (không cần API key)"]
DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-4.1",
    "gemini": "gemini-2.5-pro",
    "desktop": "",
}
ENV_KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY",
            "gemini": "GEMINI_API_KEY", "desktop": ""}


def b64_file(path):
    return Convert.ToBase64String(File.ReadAllBytes(path))


def mime_of(path):
    ext = os.path.splitext(path)[1].lower()
    return {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".pdf": "application/pdf"}.get(ext, "application/octet-stream")


def http_post_json(url, payload, headers=None, timeout_s=300):
    try:
        ServicePointManager.SecurityProtocol = (ServicePointManager.SecurityProtocol
                                                | SecurityProtocolType.Tls12)
    except Exception:
        pass
    data = Encoding.UTF8.GetBytes(json.dumps(payload, ensure_ascii=False))
    req = WebRequest.Create(url)
    req.Method = "POST"
    req.ContentType = "application/json"
    req.Timeout = timeout_s * 1000
    req.ReadWriteTimeout = timeout_s * 1000
    for k, v in (headers or {}).items():
        req.Headers.Add(k, v)
    req.ContentLength = data.Length
    stream = req.GetRequestStream()
    stream.Write(data, 0, data.Length)
    stream.Close()
    try:
        resp = req.GetResponse()
    except WebException as wex:
        body = u""
        if wex.Response is not None:
            body = StreamReader(wex.Response.GetResponseStream(), Encoding.UTF8).ReadToEnd()
        raise Exception(u"Lỗi gọi AI: %s\n%s" % (wex.Message, body[:1500]))
    reader = StreamReader(resp.GetResponseStream(), Encoding.UTF8)
    txt = reader.ReadToEnd()
    reader.Close()
    resp.Close()
    return json.loads(txt)


def parse_json(text):
    """Lấy object JSON đầu tiên trong câu trả lời của AI."""
    t = (text or u"").strip()
    t = re.sub(r"^```(?:json)?\s*", u"", t)
    t = re.sub(r"\s*```$", u"", t)
    i, j = t.find(u"{"), t.rfind(u"}")
    if i < 0 or j <= i:
        raise ValueError(u"AI không trả về JSON hợp lệ:\n" + t[:800])
    return json.loads(t[i:j + 1])


class AIClient(object):
    """parts: danh sách dict {"t": "text"|"image"|"pdf", "v": nội dung/đường dẫn, "cache": bool}"""

    def __init__(self, provider, api_key, model, base_url=None, max_tokens=8000):
        self.provider = provider
        self.api_key = api_key
        self.model = model or DEFAULT_MODELS[provider]
        self.base_url = (base_url or "").strip()
        self.max_tokens = max_tokens

    def ask(self, system, parts):
        return getattr(self, "_ask_" + self.provider)(system, parts)

    # --- Claude
    def _ask_anthropic(self, system, parts):
        content = []
        for p in parts:
            t, v = p["t"], p["v"]
            if t == "text":
                blk = {"type": "text", "text": v}
            elif t == "image":
                blk = {"type": "image", "source": {"type": "base64",
                       "media_type": mime_of(v), "data": b64_file(v)}}
            else:
                blk = {"type": "document", "title": os.path.basename(v),
                       "source": {"type": "base64", "media_type": "application/pdf",
                                  "data": b64_file(v)}}
            if p.get("cache"):
                blk["cache_control"] = {"type": "ephemeral"}
            content.append(blk)
        payload = {"model": self.model, "max_tokens": self.max_tokens,
                   "system": system,
                   "messages": [{"role": "user", "content": content}]}
        res = http_post_json("https://api.anthropic.com/v1/messages", payload,
                             {"x-api-key": self.api_key,
                              "anthropic-version": "2023-06-01"})
        out = u"".join(b.get("text", u"") for b in res.get("content", [])
                       if b.get("type") == "text")
        if res.get("stop_reason") == "max_tokens":
            out += u"\n[CẢNH BÁO: câu trả lời bị cắt do max_tokens]"
        return out

    # --- OpenAI (hoặc server tương thích OpenAI)
    def _ask_openai(self, system, parts):
        content = []
        for p in parts:
            t, v = p["t"], p["v"]
            if t == "text":
                content.append({"type": "text", "text": v})
            elif t == "image":
                content.append({"type": "image_url", "image_url": {
                    "url": "data:%s;base64,%s" % (mime_of(v), b64_file(v)),
                    "detail": "high"}})
            else:
                content.append({"type": "file", "file": {
                    "filename": os.path.basename(v),
                    "file_data": "data:application/pdf;base64," + b64_file(v)}})
        base = (self.base_url or "https://api.openai.com/v1").rstrip("/")
        payload = {"model": self.model,
                   "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": content}],
                   "response_format": {"type": "json_object"}}
        if "api.openai.com" in base:
            payload["max_completion_tokens"] = self.max_tokens
        else:
            payload["max_tokens"] = self.max_tokens
        res = http_post_json(base + "/chat/completions", payload,
                             {"Authorization": "Bearer " + self.api_key})
        return res["choices"][0]["message"].get("content") or u""

    # --- Gemini
    def _ask_gemini(self, system, parts):
        gparts = []
        for p in parts:
            t, v = p["t"], p["v"]
            if t == "text":
                gparts.append({"text": v})
            else:
                gparts.append({"inlineData": {"mimeType": mime_of(v),
                                              "data": b64_file(v)}})
        payload = {"systemInstruction": {"parts": [{"text": system}]},
                   "contents": [{"role": "user", "parts": gparts}],
                   "generationConfig": {"responseMimeType": "application/json",
                                        "maxOutputTokens": self.max_tokens}}
        url = ("https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"
               % self.model)
        res = http_post_json(url, payload, {"x-goog-api-key": self.api_key})
        cands = res.get("candidates") or []
        if not cands:
            raise Exception(u"Gemini không trả kết quả: %s" % json.dumps(res)[:800])
        return u"".join(pt.get("text", u"") for pt in cands[0]["content"].get("parts", [])
                        if not pt.get("thought"))
