"""MediSaathi - multilingual prescription & medical report assistant.

Run:  ./run.sh   then open http://127.0.0.1:8000
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import lab_analysis, azure_clients as az
from . import config, db, medical

STATIC = Path(__file__).resolve().parent.parent / "static"
MAX_UPLOAD = 20 * 1024 * 1024  # 20 MB



@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()
    yield


app = FastAPI(title="MediSaathi", version="1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.exception_handler(az.AzureError)
async def _azure_error(_: Request, exc: az.AzureError):
    code = 400 if isinstance(exc, az.NotConfigured) else 502
    return JSONResponse({"detail": str(exc), "service": exc.service}, status_code=code)


def _lang(code: str) -> dict:
    if code not in medical.LANGUAGES:
        raise HTTPException(400, f"Unsupported language '{code}'.")
    return medical.LANGUAGES[code]


async def _read_upload(file: UploadFile) -> bytes:
    data = await file.read()
    if not data:
        raise HTTPException(400, "The uploaded file is empty.")
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File is larger than 20 MB.")
    return data


async def _maybe_translate(text: str, lang: str) -> tuple[str, str | None]:
    """Translate if possible; never fail the whole request because Translator is missing."""
    if lang == "en":
        return text, None
    try:
        return await az.translate(text, lang, "en"), None
    except az.AzureError as e:
        return text, str(e)


# --------------------------------------------------------------------------
# Pages & settings dashboard
# --------------------------------------------------------------------------
@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.middleware("http")
async def _no_stale_static(request: Request, call_next):
    """Make the browser re-check UI files so an updated app.js/style.css is always used."""
    resp = await call_next(request)
    if request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/api/languages")
def languages():
    return {code: {"name": v["name"]} for code, v in medical.LANGUAGES.items()}


@app.get("/api/config")
def get_config():
    return config.public_view()


class ServiceConfig(BaseModel):
    values: dict[str, str]


@app.put("/api/config/{service}")
def put_config(service: str, body: ServiceConfig):
    if service not in config.SERVICES:
        raise HTTPException(404, "Unknown service")
    config.save(service, body.values)
    return config.public_view()[service]


@app.delete("/api/config/{service}")
def delete_config(service: str):
    if service not in config.SERVICES:
        raise HTTPException(404, "Unknown service")
    config.clear(service)
    return config.public_view()[service]


@app.post("/api/config/{service}/test")
async def test_config(service: str):
    if service not in config.SERVICES:
        raise HTTPException(404, "Unknown service")
    try:
        msg = await az.test_service(service)
        return {"ok": True, "message": msg}
    except az.AzureError as e:
        return {"ok": False, "message": str(e)}


# --------------------------------------------------------------------------
# Feature 1: prescription -> medicines, schedule, explanation
# --------------------------------------------------------------------------
@app.post("/api/prescription")
async def prescription(file: UploadFile = File(...), lang: str = Form("en")):
    _lang(lang)
    data = await _read_upload(file)
    warnings = []

    # OCR: Computer Vision for photos (handles handwriting); Document Intelligence for PDFs.
    if data[:4] == b"%PDF":
        result = await az.document_analyze(data, "prebuilt-read")
        text, ocr_by = result.get("content", ""), "Document Intelligence (prebuilt-read)"
    else:
        text, ocr_by = (await az.vision_read(data))["text"], "Computer Vision (Read)"
    if not text.strip():
        raise HTTPException(422, "No text was found in the image. Try a clearer, well-lit photo.")

    health = await az.health_entities(text)
    parsed = medical.medicines_from_health(health, text)
    explanation = medical.explain_prescription(parsed["medicines"], parsed["diagnoses"])
    translated, warn = await _maybe_translate(explanation, lang)
    if warn:
        warnings.append(warn)

    try:
        redacted = await az.redact_pii(text)
    except az.AzureError as e:
        redacted = ""
        warnings.append(f"PII redaction skipped, OCR text not stored: {e}")
    pid = db.add_prescription(redacted, parsed["medicines"], parsed["diagnoses"])

    entities = [{"text": e.get("text"), "category": e.get("category"),
                 "confidence": round(e.get("confidenceScore", 0), 2)} for e in health.get("entities", [])]
    return {
        "id": pid,
        "ocr_by": ocr_by,
        "ocr_text": text,
        "entities": entities,
        "medicines": parsed["medicines"],
        "diagnoses": parsed["diagnoses"],
        "explanation_en": explanation,
        "explanation": translated,
        "warnings": warnings,
    }


# --------------------------------------------------------------------------
# Feature 2: lab report -> values, HIGH/LOW flags, simple summary
# --------------------------------------------------------------------------
@app.post("/api/report")
async def report(file: UploadFile = File(...), lang: str = Form("en")):
    _lang(lang)
    data = await _read_upload(file)
    result = await az.document_analyze(data)
    tests = lab_analysis.extract_tests(result)
    fields = medical.fields_from_custom_model(result)
    analysis = lab_analysis.analyse(tests)
    summary = lab_analysis.summary_text(analysis)
    warnings = []
    translated = summary
    if lang != "en" and tests:
        try:
            analysis = await _translate_analysis(analysis, lang)
            translated = lab_analysis.summary_text(analysis)
        except az.AzureError as e:
            warnings.append(f"Translation skipped: {e}")
    rid = db.add_report(file.filename or "report", tests) if tests else None
    return {
        "id": rid,
        "tests": tests,
        "fields": fields,
        "analysis": analysis,
        "abnormal_count": sum(lab_analysis.is_bad(t["status"]) for t in tests),
        "summary_en": summary,
        "summary": translated,
        "warnings": warnings,
    }


async def _translate_analysis(a: dict, lang: str) -> dict:
    """Translate every human-readable string of the analysis in one batched call.
    Test names, values, units and ranges stay in English (as printed on the report)."""
    import copy
    a = copy.deepcopy(a)
    slots: list[tuple[dict, str]] = [(a, "headline"), (a, "disclaimer")]
    slots += [(c, "label") for c in a["categories"]]
    for f in a["findings"]:
        slots += [(f, "label"), (f, "what"), (f, "meaning")]
    for p in a["patterns"]:
        slots += [(p, "title"), (p, "text")]
    for g in a["recommendations"]:
        slots.append((g, "title"))
        slots += [(g["items"], i) for i in range(len(g["items"]))]
    texts = [obj[k] or "" for obj, k in slots]
    out = await az.translate_many(texts, lang, "en")
    for (obj, k), t in zip(slots, out):
        obj[k] = t
    return a


# --------------------------------------------------------------------------
# Feature 3: medicine photo -> identify via Custom Vision (+ OCR fallback)
# --------------------------------------------------------------------------
@app.post("/api/medicine-scan")
async def medicine_scan(file: UploadFile = File(...), lang: str = Form("en")):
    _lang(lang)
    data = await _read_upload(file)
    warnings, predictions, ocr_text = [], [], ""
    identified, method = None, None

    if config.is_configured("custom_vision"):
        try:
            predictions = await az.custom_vision_classify(data)
            if predictions and predictions[0]["probability"] >= 0.5:
                identified, method = predictions[0]["tag"], "Custom Vision"
        except az.AzureError as e:
            warnings.append(str(e))
    else:
        warnings.append("Custom Vision is not configured - using OCR only.")

    if config.is_configured("computer_vision"):
        try:
            ocr_text = (await az.vision_read(data))["text"]
        except az.AzureError as e:
            warnings.append(str(e))
    if not identified and ocr_text:
        info = medical.load_medicine_info()
        for word in ocr_text.replace("\n", " ").split():
            meta = medical.lookup_medicine(word.strip(".,:;()"), info)
            if meta and len(word) > 3:
                identified, method = meta["key"], "Text on the strip (OCR)"
                break

    if not identified:
        if not predictions and not ocr_text and warnings:
            raise HTTPException(400, " ".join(warnings))
        return {"identified": None, "predictions": predictions, "ocr_text": ocr_text, "warnings": warnings,
                "message": "Could not identify this medicine confidently."}

    meta = medical.lookup_medicine(identified)
    pres = db.latest_prescription()
    in_pres = None
    if pres:
        for m in pres["medicines"]:
            if medical.lookup_medicine(m.get("normalized") or m["name"]) and meta and \
                    medical.lookup_medicine(m.get("normalized") or m["name"])["key"] == meta["key"]:
                in_pres = m
                break
            if identified.lower() in m["name"].lower():
                in_pres = m
                break

    text = f"This looks like {identified.title()}."
    if meta:
        text += f" It is used for {meta['use']}. {meta['advice']}"
    if in_pres:
        text += (f" It is in your prescription: {in_pres['schedule_label'].lower()}"
                 + (f" at {', '.join(in_pres['times'])}." if in_pres.get("times") else "."))
    elif pres:
        text += " Note: this medicine is NOT in your latest prescription. Check with your doctor or pharmacist."
    translated, warn = await _maybe_translate(text, lang)
    if warn:
        warnings.append(warn)
    return {"identified": identified, "method": method, "info": meta, "predictions": predictions,
            "ocr_text": ocr_text, "in_prescription": in_pres, "message_en": text,
            "message": translated, "warnings": warnings}


# --------------------------------------------------------------------------
# Feature 4: voice / text Q&A in the user's language
# --------------------------------------------------------------------------
class AskBody(BaseModel):
    question: str
    lang: str = "en"


@app.post("/api/ask")
async def ask(body: AskBody):
    _lang(body.lang)
    if not body.question.strip():
        raise HTTPException(400, "Question is empty.")
    q_en = body.question if body.lang == "en" else await az.translate(body.question, "en")
    pres, rep = db.latest_prescription(), db.latest_report()
    answer_en = medical.answer_question(q_en, pres["medicines"] if pres else [], rep["tests"] if rep else [])
    answer = answer_en if body.lang == "en" else await az.translate(answer_en, body.lang, "en")
    return {"question_en": q_en, "answer_en": answer_en, "answer": answer}


class TranslateBody(BaseModel):
    text: str
    to: str


@app.post("/api/translate")
async def translate(body: TranslateBody):
    _lang(body.to)
    return {"text": await az.translate(body.text, body.to)}


class TTSBody(BaseModel):
    text: str
    lang: str = "en"


@app.post("/api/tts")
async def tts(body: TTSBody):
    lang = _lang(body.lang)
    audio = await az.text_to_speech(body.text, lang["locale"], lang["voice"])
    return Response(audio, media_type="audio/mpeg")


@app.post("/api/stt")
async def stt(file: UploadFile = File(...), lang: str = Form("en")):
    info = _lang(lang)
    data = await _read_upload(file)
    return {"text": await az.speech_to_text(data, info["locale"])}


# --------------------------------------------------------------------------
# Feature 5: reminders & history
# --------------------------------------------------------------------------
@app.get("/api/reminders")
def reminders():
    pres = db.latest_prescription()
    if not pres:
        return {"prescription_id": None, "schedule": []}
    slots: dict[str, list] = {}
    for m in pres["medicines"]:
        for t in m.get("times", []):
            slots.setdefault(t, []).append({"name": m["name"], "dosage": m.get("dosage", "")})
    schedule = [{"time": t, "medicines": slots[t]} for t in sorted(slots)]
    as_needed = [m["name"] for m in pres["medicines"] if not m.get("times")]
    return {"prescription_id": pres["id"], "created_at": pres["created_at"],
            "schedule": schedule, "as_needed": as_needed}


@app.get("/api/history")
def history():
    return {"prescriptions": db.list_prescriptions(), "reports": db.list_reports(), "trends": db.test_trends()}


@app.delete("/api/history/{kind}/{item_id}")
def delete_history(kind: str, item_id: int):
    if kind not in ("prescription", "report"):
        raise HTTPException(404, "Unknown kind")
    db.delete(kind, item_id)
    return {"ok": True}
