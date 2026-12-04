"""Thin async REST clients for the six Azure AI services.

Plain REST (via httpx) is used instead of six separate SDKs so the code is easy
to read, explain in a viva, and debug. Every function reads the latest
key/endpoint from the Settings dashboard at call time.
"""
from __future__ import annotations

import asyncio
import struct
import zlib
from xml.sax.saxutils import escape

import httpx

from . import config

TIMEOUT = httpx.Timeout(60.0, connect=15.0)
POLL_LIMIT_SECONDS = 90


class AzureError(Exception):
    def __init__(self, service: str, message: str, status: int | None = None):
        self.service = service
        self.status = status
        label = config.SERVICES.get(service, {}).get("label", service)
        super().__init__(f"{label}: {message}")


class NotConfigured(AzureError):
    def __init__(self, service: str):
        super().__init__(service, "not configured - add its key/endpoint on the Settings page.")


def _cfg(service: str) -> dict:
    cfg = config.load()
    if not config.is_configured(service, cfg):
        raise NotConfigured(service)
    return cfg[service]


def _base(endpoint: str) -> str:
    return endpoint.strip().rstrip("/")


def _error_message(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return f"HTTP {resp.status_code}: {resp.text[:300]}"
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        msg = err.get("message") or err.get("code") or str(err)
        inner = err.get("innererror") or {}
        if isinstance(inner, dict) and inner.get("message"):
            msg += f" ({inner['message']})"
        return f"HTTP {resp.status_code}: {msg}"
    if isinstance(body, dict) and body.get("message"):
        return f"HTTP {resp.status_code}: {body['message']}"
    return f"HTTP {resp.status_code}: {str(body)[:300]}"


async def _request(service: str, method: str, url: str, **kw) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            resp = await client.request(method, url, **kw)
    except httpx.HTTPError as e:
        raise AzureError(service, f"could not reach {url.split('?')[0]} ({e.__class__.__name__}). Check the endpoint.")
    if resp.status_code >= 400:
        raise AzureError(service, _error_message(resp), resp.status_code)
    return resp


async def _poll(service: str, url: str, headers: dict) -> dict:
    waited = 0.0
    delay = 1.0
    while waited < POLL_LIMIT_SECONDS:
        resp = await _request(service, "GET", url, headers=headers)
        body = resp.json()
        status = (body.get("status") or "").lower()
        if status in ("succeeded", "partiallycompleted", "partiallysucceeded"):
            return body
        if status in ("failed", "cancelled", "canceled"):
            errs = body.get("errors") or body.get("error") or body
            raise AzureError(service, f"analysis {status}: {str(errs)[:300]}")
        await asyncio.sleep(delay)
        waited += delay
        delay = min(delay * 1.5, 4.0)
    raise AzureError(service, "timed out waiting for the result.")


def _content_type(data: bytes) -> str:
    if data[:4] == b"%PDF":
        return "application/pdf"
    return "application/octet-stream"


# --------------------------------------------------------------------------
# Computer Vision - Image Analysis 4.0 "Read" (printed + handwritten OCR)
# --------------------------------------------------------------------------
async def vision_read(image: bytes) -> dict:
    c = _cfg("computer_vision")
    url = f"{_base(c['endpoint'])}/computervision/imageanalysis:analyze"
    params = {"api-version": "2024-02-01", "features": "read"}
    headers = {"Ocp-Apim-Subscription-Key": c["key"], "Content-Type": "application/octet-stream"}
    resp = await _request("computer_vision", "POST", url, params=params, headers=headers, content=image)
    body = resp.json()
    lines = []
    for block in (body.get("readResult") or {}).get("blocks", []):
        for line in block.get("lines", []):
            lines.append(line.get("text", ""))
    return {"lines": lines, "text": "\n".join(lines)}


# --------------------------------------------------------------------------
# Custom Vision - only Endpoint + Key needed.
# Uses the main (Training) resource: the project and its newest trained
# iteration are discovered automatically, and images are classified with the
# Training API's "quick test" call, so no Project ID, iteration name,
# Prediction resource or Publish step is required.
# --------------------------------------------------------------------------
CV_API = "customvision/v3.3/training"
_CV_CACHE_SECONDS = 300
_cv_cache: dict = {}


def _cv_hint(e: AzureError) -> AzureError:
    if e.status in (401, 403):
        return AzureError("custom_vision", f"{e} - use the key/endpoint of your main Custom Vision resource "
                                           "(not the one ending in -Prediction).", e.status)
    return e


async def custom_vision_model() -> dict:
    """Find the most recently changed project and its newest completed iteration."""
    c = _cfg("custom_vision")
    cache_key = (c["endpoint"], c["key"])
    cached = _cv_cache.get(cache_key)
    if cached and asyncio.get_running_loop().time() - cached["at"] < _CV_CACHE_SECONDS:
        return cached["model"]

    base, headers = _base(c["endpoint"]), {"Training-key": c["key"]}
    try:
        projects = (await _request("custom_vision", "GET", f"{base}/{CV_API}/projects", headers=headers)).json()
    except AzureError as e:
        raise _cv_hint(e)
    if not projects:
        raise AzureError("custom_vision", "no projects found. Create a project at customvision.ai, add tagged photos and click Train.")
    projects.sort(key=lambda p: p.get("lastModified") or "", reverse=True)

    for project in projects:
        iterations = (await _request("custom_vision", "GET", f"{base}/{CV_API}/projects/{project['id']}/iterations",
                                     headers=headers)).json()
        done = [i for i in iterations if (i.get("status") or "").lower() == "completed"]
        if done:
            done.sort(key=lambda i: i.get("trainedAt") or i.get("lastModified") or "", reverse=True)
            model = {"project_id": project["id"], "project": project.get("name", ""),
                     "iteration_id": done[0]["id"], "iteration": done[0].get("name", "")}
            _cv_cache[cache_key] = {"at": asyncio.get_running_loop().time(), "model": model}
            return model
    raise AzureError("custom_vision", f"project '{projects[0].get('name')}' has no trained iteration yet. "
                                      "Open customvision.ai and click Train.")


async def custom_vision_classify(image: bytes) -> list[dict]:
    c = _cfg("custom_vision")
    model = await custom_vision_model()
    url = f"{_base(c['endpoint'])}/{CV_API}/projects/{model['project_id']}/quicktest/image"
    headers = {"Training-key": c["key"], "Content-Type": "application/octet-stream"}
    try:
        resp = await _request("custom_vision", "POST", url, params={"iterationId": model["iteration_id"]},
                              headers=headers, content=image)
    except AzureError as e:
        _cv_cache.clear()  # model may have been retrained/deleted - rediscover next time
        raise _cv_hint(e)
    preds = resp.json().get("predictions", [])
    preds.sort(key=lambda p: p.get("probability", 0), reverse=True)
    return [{"tag": p.get("tagName"), "probability": round(p.get("probability", 0), 4)} for p in preds]


# --------------------------------------------------------------------------
# Document Intelligence - layout / read / custom models
# --------------------------------------------------------------------------
async def document_analyze(data: bytes, model_id: str | None = None) -> dict:
    c = _cfg("document_intelligence")
    model = model_id or c.get("model_id") or "prebuilt-layout"
    headers = {"Ocp-Apim-Subscription-Key": c["key"], "Content-Type": _content_type(data)}
    base = _base(c["endpoint"])
    # New API path first; fall back to the older Form Recognizer path for older resources.
    attempts = [
        (f"{base}/documentintelligence/documentModels/{model}:analyze", "2024-11-30"),
        (f"{base}/formrecognizer/documentModels/{model}:analyze", "2023-07-31"),
    ]
    last_err: AzureError | None = None
    for url, version in attempts:
        try:
            resp = await _request("document_intelligence", "POST", url,
                                  params={"api-version": version}, headers=headers, content=data)
        except AzureError as e:
            last_err = e
            if e.status in (404,):
                continue
            raise
        op = resp.headers.get("operation-location")
        if not op:
            raise AzureError("document_intelligence", "no Operation-Location returned.")
        body = await _poll("document_intelligence", op, {"Ocp-Apim-Subscription-Key": c["key"]})
        return body.get("analyzeResult", {})
    raise last_err or AzureError("document_intelligence", "analysis failed.")


# --------------------------------------------------------------------------
# Language - Text Analytics for Health + PII redaction
# --------------------------------------------------------------------------
LANG_API = "2023-04-01"


async def health_entities(text: str) -> dict:
    c = _cfg("language")
    url = f"{_base(c['endpoint'])}/language/analyze-text/jobs"
    headers = {"Ocp-Apim-Subscription-Key": c["key"], "Content-Type": "application/json"}
    body = {
        "displayName": "MediSaathi health extraction",
        "analysisInput": {"documents": [{"id": "1", "language": "en", "text": text[:5000]}]},
        "tasks": [{"kind": "Healthcare", "taskName": "health", "parameters": {"modelVersion": "latest"}}],
    }
    resp = await _request("language", "POST", url, params={"api-version": LANG_API}, headers=headers, json=body)
    op = resp.headers.get("operation-location")
    if not op:
        raise AzureError("language", "no operation-location returned.")
    result = await _poll("language", op, {"Ocp-Apim-Subscription-Key": c["key"]})
    for item in (result.get("tasks") or {}).get("items", []):
        if item.get("kind") == "HealthcareLROResults":
            docs = (item.get("results") or {}).get("documents") or []
            if docs:
                return docs[0]
            errs = (item.get("results") or {}).get("errors")
            raise AzureError("language", f"health analysis error: {str(errs)[:300]}")
    raise AzureError("language", "no healthcare results returned.")


async def redact_pii(text: str) -> str:
    c = _cfg("language")
    url = f"{_base(c['endpoint'])}/language/:analyze-text"
    headers = {"Ocp-Apim-Subscription-Key": c["key"], "Content-Type": "application/json"}
    body = {
        "kind": "PiiEntityRecognition",
        "parameters": {"modelVersion": "latest", "domain": "phi"},
        "analysisInput": {"documents": [{"id": "1", "language": "en", "text": text[:5000]}]},
    }
    resp = await _request("language", "POST", url, params={"api-version": LANG_API}, headers=headers, json=body)
    docs = (resp.json().get("results") or {}).get("documents") or []
    return docs[0].get("redactedText", text) if docs else text


# --------------------------------------------------------------------------
# Translator
# --------------------------------------------------------------------------
async def translate(text: str, to: str, from_lang: str | None = None) -> str:
    if not text.strip() or to == from_lang:
        return text
    c = _cfg("translator")
    base = _base(c["endpoint"])
    if "cognitiveservices.azure.com" in base:  # custom-domain resource endpoint
        url = f"{base}/translator/text/v3.0/translate"
    else:
        url = f"{base}/translate"
    params = {"api-version": "3.0", "to": to}
    if from_lang:
        params["from"] = from_lang
    headers = {"Ocp-Apim-Subscription-Key": c["key"], "Content-Type": "application/json"}
    if c.get("region"):
        headers["Ocp-Apim-Subscription-Region"] = c["region"]
    # Translator accepts up to 50k chars per request; chunk by paragraphs to be safe.
    chunks, cur = [], ""
    for para in text.split("\n"):
        if len(cur) + len(para) > 4500 and cur:
            chunks.append(cur)
            cur = ""
        cur += para + "\n"
    chunks.append(cur)
    resp = await _request("translator", "POST", url, params=params, headers=headers,
                          json=[{"Text": ch} for ch in chunks if ch.strip()])
    return "\n".join(item["translations"][0]["text"].rstrip("\n") for item in resp.json()).strip()


async def translate_many(texts: list[str], to: str, from_lang: str | None = None) -> list[str]:
    """Translate many short strings in as few requests as possible (order preserved)."""
    if to == from_lang or not texts:
        return list(texts)
    c = _cfg("translator")
    base = _base(c["endpoint"])
    url = f"{base}/translator/text/v3.0/translate" if "cognitiveservices.azure.com" in base else f"{base}/translate"
    params = {"api-version": "3.0", "to": to}
    if from_lang:
        params["from"] = from_lang
    headers = {"Ocp-Apim-Subscription-Key": c["key"], "Content-Type": "application/json"}
    if c.get("region"):
        headers["Ocp-Apim-Subscription-Region"] = c["region"]
    out = list(texts)
    todo = [(i, t) for i, t in enumerate(texts) if t and t.strip()]
    # Translator limits: 1000 array items and 50,000 characters per request.
    batch, size = [], 0
    batches = []
    for i, t in todo:
        if batch and (len(batch) >= 100 or size + len(t) > 40000):
            batches.append(batch)
            batch, size = [], 0
        batch.append((i, t))
        size += len(t)
    if batch:
        batches.append(batch)
    for b in batches:
        resp = await _request("translator", "POST", url, params=params, headers=headers,
                              json=[{"Text": t} for _, t in b])
        for (i, _), item in zip(b, resp.json()):
            out[i] = item["translations"][0]["text"]
    return out


# --------------------------------------------------------------------------
# Speech - text-to-speech and short-audio speech-to-text
# --------------------------------------------------------------------------
async def text_to_speech(text: str, locale: str, voice: str) -> bytes:
    c = _cfg("speech")
    url = f"https://{c['region']}.tts.speech.microsoft.com/cognitiveservices/v1"
    ssml = (
        f"<speak version='1.0' xml:lang='{locale}'>"
        f"<voice xml:lang='{locale}' name='{voice}'>{escape(text[:4000])}</voice></speak>"
    )
    headers = {
        "Ocp-Apim-Subscription-Key": c["key"],
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": "audio-16khz-128kbitrate-mono-mp3",
        "User-Agent": "MediSaathi",
    }
    resp = await _request("speech", "POST", url, headers=headers, content=ssml.encode("utf-8"))
    return resp.content


async def speech_to_text(wav: bytes, locale: str) -> str:
    c = _cfg("speech")
    url = f"https://{c['region']}.stt.speech.microsoft.com/speech/recognition/conversation/cognitiveservices/v1"
    headers = {
        "Ocp-Apim-Subscription-Key": c["key"],
        "Content-Type": "audio/wav; codecs=audio/pcm; samplerate=16000",
        "Accept": "application/json",
    }
    resp = await _request("speech", "POST", url, params={"language": locale, "format": "simple"},
                          headers=headers, content=wav)
    body = resp.json()
    if body.get("RecognitionStatus") != "Success":
        raise AzureError("speech", f"could not recognise speech ({body.get('RecognitionStatus')}).")
    return body.get("DisplayText", "")


# --------------------------------------------------------------------------
# "Test connection" buttons on the Settings dashboard
# --------------------------------------------------------------------------
def _blank_png(size: int = 256) -> bytes:
    """Generate a plain white PNG in memory (no Pillow needed)."""
    raw = b"".join(b"\x00" + b"\xff\xff\xff" * size for _ in range(size))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


async def test_service(service: str) -> str:
    if service == "computer_vision":
        await vision_read(_blank_png())
        return "Connected - OCR request succeeded."
    if service == "custom_vision":
        _cv_cache.clear()
        model = await custom_vision_model()
        c = _cfg(service)
        tags = (await _request(service, "GET",
                               f"{_base(c['endpoint'])}/{CV_API}/projects/{model['project_id']}/tags",
                               params={"iterationId": model["iteration_id"]},
                               headers={"Training-key": c["key"]})).json()
        names = ", ".join(t.get("name", "") for t in tags[:8]) or "none"
        return f"Connected - project '{model['project']}', {model['iteration']}. Tags: {names}"
    if service == "document_intelligence":
        c = _cfg(service)
        base = _base(c["endpoint"])
        headers = {"Ocp-Apim-Subscription-Key": c["key"]}
        try:
            await _request(service, "GET", f"{base}/documentintelligence/documentModels",
                           params={"api-version": "2024-11-30"}, headers=headers)
        except AzureError as e:
            if e.status != 404:
                raise
            await _request(service, "GET", f"{base}/formrecognizer/documentModels",
                           params={"api-version": "2023-07-31"}, headers=headers)
        return "Connected - model list retrieved."
    if service == "language":
        c = _cfg(service)
        await _request(service, "POST", f"{_base(c['endpoint'])}/language/:analyze-text",
                       params={"api-version": LANG_API},
                       headers={"Ocp-Apim-Subscription-Key": c["key"]},
                       json={"kind": "LanguageDetection",
                             "analysisInput": {"documents": [{"id": "1", "text": "Hello doctor"}]}})
        return "Connected - language detection succeeded."
    if service == "translator":
        out = await translate("Take one tablet after food.", "hi", "en")
        return f"Connected - sample: {out}"
    if service == "speech":
        c = _cfg(service)
        await _request(service, "POST", f"https://{c['region']}.api.cognitive.microsoft.com/sts/v1.0/issueToken",
                       headers={"Ocp-Apim-Subscription-Key": c["key"], "Content-Length": "0"})
        return "Connected - speech token issued."
    raise AzureError(service, "unknown service")
