"""Tests run without Azure keys: Azure calls are replaced with realistic fake responses."""
import importlib
import os

import pytest


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDISAATHI_DATA_DIR", str(tmp_path))
    for env in [k for k in os.environ if k.startswith("AZURE_")]:
        monkeypatch.delenv(env)
    from app import config, db, azure_clients, main
    importlib.reload(config); importlib.reload(db); importlib.reload(azure_clients); importlib.reload(main)
    from fastapi.testclient import TestClient
    with TestClient(main.app) as c:
        c.modules = (config, db, azure_clients, main)
        yield c


# ---------------------------------------------------------------- medical.py
from app import medical  # noqa: E402


@pytest.mark.parametrize("text,times", [
    ("Tab Paracetamol 500mg 1-0-1 x 5 days", ["08:00", "21:00"]),
    ("1-1-1", ["08:00", "14:00", "21:00"]),
    ("0 - 0 - 1", ["21:00"]),
    ("twice daily", ["08:00", "20:00"]),
    ("BD after food", ["08:00", "20:00"]),
    ("TDS", ["08:00", "14:00", "20:00"]),
    ("once a day", ["08:00"]),
    ("at bedtime", ["21:00"]),
    ("SOS for pain", []),
])
def test_parse_frequency(text, times):
    assert medical.parse_frequency(text)["times"] == times


def test_parse_frequency_does_not_match_dose_numbers():
    assert medical.parse_frequency("Tab Metformin 500")["times"] == []


@pytest.mark.parametrize("text,expected", [
    ("13.0 - 17.0", (13.0, 17.0)), ("70–110", (70.0, 110.0)), ("< 200", (None, 200.0)),
    ("Up to 5.7", (None, 5.7)), ("> 40", (40.0, None)), ("4.5 to 5.5", (4.5, 5.5)), ("", (None, None)),
])
def test_parse_range(text, expected):
    assert medical.parse_range(text) == expected


def test_flag():
    assert medical.flag(10.2, 13, 17) == "LOW"
    assert medical.flag(250, None, 200) == "HIGH"
    assert medical.flag(15, 13, 17) == "NORMAL"
    assert medical.flag(15, None, None) == "UNKNOWN"


HEALTH_DOC = {
    "entities": [
        {"text": "Paracetamol", "category": "MedicationName", "confidenceScore": 0.99, "name": "acetaminophen"},
        {"text": "500mg", "category": "Dosage", "confidenceScore": 0.97},
        {"text": "Amoxicillin", "category": "MedicationName", "confidenceScore": 0.98},
        {"text": "twice daily", "category": "Frequency", "confidenceScore": 0.95},
        {"text": "fever", "category": "Diagnosis", "confidenceScore": 0.9},
        {"text": "Cetirizine", "category": "MedicationName", "confidenceScore": 0.9},
    ],
    "relations": [
        {"relationType": "DosageOfMedication", "entities": [
            {"ref": "#/results/documents/0/entities/1", "role": "Dosage"},
            {"ref": "#/results/documents/0/entities/0", "role": "Medication"}]},
        {"relationType": "FrequencyOfMedication", "entities": [
            {"ref": "#/results/documents/0/entities/3", "role": "Frequency"},
            {"ref": "#/results/documents/0/entities/2", "role": "Medication"}]},
    ],
}
OCR_TEXT = "Dr. Sharma Clinic\nRx\nTab Paracetamol 500mg 1-0-1 x 5 days\nCap Amoxicillin 250mg twice daily for 7 days\nTab Cetirizine 10mg at night\nDiagnosis: fever"


def test_medicines_from_health():
    out = medical.medicines_from_health(HEALTH_DOC, OCR_TEXT)
    meds = {m["name"]: m for m in out["medicines"]}
    assert meds["Paracetamol"]["dosage"] == "500mg"
    assert meds["Paracetamol"]["times"] == ["08:00", "21:00"]      # from the "1-0-1" line
    assert meds["Paracetamol"]["duration"] == "5 days"
    assert meds["Amoxicillin"]["times"] == ["08:00", "20:00"]      # from the Frequency relation
    assert meds["Amoxicillin"]["duration"] == "7 days"
    assert meds["Cetirizine"]["times"] == ["21:00"]
    assert out["diagnoses"] == ["fever"]
    text = medical.explain_prescription(out["medicines"], out["diagnoses"])
    assert "fever and mild to moderate pain" in text and medical.DISCLAIMER in text


LAYOUT = {
    "content": "",
    "tables": [{
        "rowCount": 4, "columnCount": 4,
        "cells": [
            {"rowIndex": 0, "columnIndex": 0, "content": "Test Name"},
            {"rowIndex": 0, "columnIndex": 1, "content": "Result"},
            {"rowIndex": 0, "columnIndex": 2, "content": "Unit"},
            {"rowIndex": 0, "columnIndex": 3, "content": "Biological Ref. Interval"},
            {"rowIndex": 1, "columnIndex": 0, "content": "Haemoglobin"},
            {"rowIndex": 1, "columnIndex": 1, "content": "10.2"},
            {"rowIndex": 1, "columnIndex": 2, "content": "g/dL"},
            {"rowIndex": 1, "columnIndex": 3, "content": "13.0 - 17.0"},
            {"rowIndex": 2, "columnIndex": 0, "content": "Fasting Glucose"},
            {"rowIndex": 2, "columnIndex": 1, "content": "92"},
            {"rowIndex": 2, "columnIndex": 2, "content": "mg/dL"},
            {"rowIndex": 2, "columnIndex": 3, "content": "70 - 110"},
            {"rowIndex": 3, "columnIndex": 0, "content": "Total Cholesterol"},
            {"rowIndex": 3, "columnIndex": 1, "content": "245"},
            {"rowIndex": 3, "columnIndex": 2, "content": "mg/dL"},
            {"rowIndex": 3, "columnIndex": 3, "content": "< 200"},
        ],
    }],
}


def test_tests_from_layout():
    tests = {t["name"]: t for t in medical.tests_from_layout(LAYOUT)}
    assert tests["Haemoglobin"]["status"] == "LOW"
    assert tests["Fasting Glucose"]["status"] == "NORMAL"
    assert tests["Total Cholesterol"]["status"] == "HIGH"
    summary = medical.explain_report(list(tests.values()))
    assert "2 are outside the normal range" in summary


def test_tests_from_text_fallback():
    content = "Hemoglobin 11.5 g/dL 12.0 - 15.5\nTSH 6.2 uIU/mL 0.4-4.0\nRandom line"
    tests = {t["name"]: t for t in medical.tests_from_text(content)}
    assert tests["Hemoglobin"]["status"] == "LOW"
    assert tests["TSH"]["status"] == "HIGH"


def test_answer_question():
    meds = medical.medicines_from_health(HEALTH_DOC, OCR_TEXT)["medicines"]
    tests = medical.tests_from_layout(LAYOUT)
    a = medical.answer_question("When should I take paracetamol?", meds, tests)
    assert "08:00" in a and "21:00" in a
    assert "lower than normal" in medical.answer_question("Is my haemoglobin ok?", meds, tests)
    assert "Please upload" in medical.answer_question("hello", [], [])


# ---------------------------------------------------------------- config / settings dashboard
def test_settings_save_mask_and_keep_key(client):
    r = client.put("/api/config/language", json={"values": {"endpoint": "https://x.cognitiveservices.azure.com/", "key": "abcd1234secretKEY9"}})
    assert r.status_code == 200
    view = client.get("/api/config").json()["language"]
    assert view["configured"] is True
    assert view["values"]["key"] == "••••••••KEY9"          # never returned in full
    # Saving again with a blank key keeps the existing key
    client.put("/api/config/language", json={"values": {"endpoint": "https://y.cognitiveservices.azure.com/", "key": ""}})
    config = client.modules[0]
    assert config.get("language")["key"] == "abcd1234secretKEY9"
    assert config.get("language")["endpoint"] == "https://y.cognitiveservices.azure.com/"
    client.delete("/api/config/language")
    assert client.get("/api/config").json()["language"]["configured"] is False


def test_not_configured_error(client):
    r = client.post("/api/report", files={"file": ("r.pdf", b"%PDF-1.4 test", "application/pdf")}, data={"lang": "en"})
    assert r.status_code == 400
    assert "not configured" in r.json()["detail"]


def test_test_connection_reports_failure(client):
    r = client.post("/api/config/speech/test").json()
    assert r["ok"] is False and "not configured" in r["message"]


# ---------------------------------------------------------------- full flows with fake Azure
@pytest.fixture()
def fake_azure(client, monkeypatch):
    az = client.modules[2]

    async def vision_read(data): return {"lines": OCR_TEXT.split("\n"), "text": OCR_TEXT}
    async def health_entities(text): return HEALTH_DOC
    async def redact_pii(text): return text.replace("Sharma", "******")
    async def translate(text, to, from_lang=None): return f"[{to}] {text}"
    async def translate_many(texts, to, from_lang=None): return [f"[{to}] {t}" for t in texts]
    async def document_analyze(data, model_id=None): return LAYOUT
    async def custom_vision_classify(data): return [{"tag": "paracetamol", "probability": 0.93}]
    async def text_to_speech(text, locale, voice): return b"ID3fake-mp3"
    async def speech_to_text(wav, locale): return "When should I take paracetamol?"

    for name, fn in locals().items():
        if callable(fn) and name != "az":
            monkeypatch.setattr(az, name, fn)
    config = client.modules[0]
    for svc in config.SERVICES:
        monkeypatch.setattr(config, "is_configured", lambda s, cfg=None: True)
    return az


def test_prescription_flow(client, fake_azure):
    r = client.post("/api/prescription", files={"file": ("rx.jpg", b"\xff\xd8fakejpg", "image/jpeg")}, data={"lang": "hi"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["explanation"].startswith("[hi] ")
    assert {m["name"] for m in d["medicines"]} == {"Paracetamol", "Amoxicillin", "Cetirizine"}
    rem = client.get("/api/reminders").json()
    assert [s["time"] for s in rem["schedule"]] == ["08:00", "20:00", "21:00"]
    hist = client.get("/api/history").json()
    assert "******" in hist["prescriptions"][0]["redacted_text"]   # PII removed before storing


def test_report_scan_ask_tts_flow(client, fake_azure):
    client.post("/api/prescription", files={"file": ("rx.jpg", b"\xff\xd8x", "image/jpeg")}, data={"lang": "en"})
    rep = client.post("/api/report", files={"file": ("lab.pdf", b"%PDF-1.4", "application/pdf")}, data={"lang": "ta"}).json()
    assert rep["abnormal_count"] == 2 and rep["summary"].startswith("[ta] ")
    assert rep["analysis"]["recommendations"][0]["items"][0].startswith("[ta] ")
    assert rep["summary_en"].startswith("3 tests checked")

    scan = client.post("/api/medicine-scan", files={"file": ("m.jpg", b"\xff\xd8x", "image/jpeg")}, data={"lang": "en"}).json()
    assert scan["identified"] == "paracetamol"
    assert scan["in_prescription"]["name"] == "Paracetamol"

    ans = client.post("/api/ask", json={"question": "When should I take paracetamol?", "lang": "en"}).json()
    assert "08:00" in ans["answer"]

    stt = client.post("/api/stt", files={"file": ("q.wav", b"RIFFxxxx", "audio/wav")}, data={"lang": "hi"}).json()
    assert stt["text"]

    audio = client.post("/api/tts", json={"text": "hello", "lang": "hi"})
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/mpeg"

    trends = client.get("/api/history").json()["trends"]
    assert trends["Haemoglobin"][0]["status"] == "LOW"


def test_blank_png_is_valid():
    from app.azure_clients import _blank_png
    png = _blank_png(64)
    assert png.startswith(b"\x89PNG") and png.endswith(b"IEND\xaeB`\x82")


# ---------------------------------------------------------------- Custom Vision: only endpoint + key
def _fake_cv(monkeypatch, az, responses, calls):
    class Resp:
        def __init__(self, body): self._b = body
        def json(self): return self._b

    async def fake_request(service, method, url, **kw):
        calls.append((method, url, kw.get("params"), kw.get("headers")))
        for suffix, body in responses:
            if url.endswith(suffix):
                if isinstance(body, Exception):
                    raise body
                return Resp(body)
        raise AssertionError("unexpected url " + url)
    monkeypatch.setattr(az, "_request", fake_request)


def test_custom_vision_needs_only_endpoint_and_key(client, monkeypatch):
    config, _, az, _ = client.modules
    client.put("/api/config/custom_vision", json={"values": {"endpoint": "https://cv.cognitiveservices.azure.com/", "key": "trainkey1234"}})
    assert client.get("/api/config").json()["custom_vision"]["configured"] is True
    assert set(config.SERVICES["custom_vision"]["fields"]) == {"endpoint", "key"}

    calls = []
    _fake_cv(monkeypatch, az, [
        ("/training/projects", [{"id": "old", "name": "Old", "lastModified": "2026-01-01"},
                                {"id": "p1", "name": "Medicines", "lastModified": "2026-11-01"}]),
        ("/projects/p1/iterations", [
            {"id": "it1", "name": "Iteration 1", "status": "Completed", "trainedAt": "2026-11-01T10:00:00Z"},
            {"id": "it2", "name": "Iteration 2", "status": "Completed", "trainedAt": "2026-11-05T10:00:00Z"},
            {"id": "it3", "name": "Iteration 3", "status": "Training"}]),
        ("/projects/p1/quicktest/image", {"predictions": [{"tagName": "cetirizine", "probability": 0.1},
                                                          {"tagName": "paracetamol", "probability": 0.88}]}),
        ("/projects/p1/tags", [{"name": "paracetamol"}, {"name": "cetirizine"}]),
    ], calls)

    import asyncio
    preds = asyncio.run(az.custom_vision_classify(b"img"))
    assert preds[0] == {"tag": "paracetamol", "probability": 0.88}
    quick = [c for c in calls if c[1].endswith("quicktest/image")][0]
    assert quick[2] == {"iterationId": "it2"}                 # newest completed iteration
    assert quick[3]["Training-key"] == "trainkey1234"

    r = client.post("/api/config/custom_vision/test").json()
    assert r["ok"] and "Medicines" in r["message"] and "paracetamol" in r["message"]


def test_custom_vision_wrong_key_and_untrained(client, monkeypatch):
    _, _, az, _ = client.modules
    client.put("/api/config/custom_vision", json={"values": {"endpoint": "https://cv-prediction.cognitiveservices.azure.com/", "key": "predkey"}})
    _fake_cv(monkeypatch, az, [("/training/projects", az.AzureError("custom_vision", "HTTP 401: Access denied", 401))], [])
    msg = client.post("/api/config/custom_vision/test").json()["message"]
    assert "not the one ending in -Prediction" in msg

    az._cv_cache.clear()
    _fake_cv(monkeypatch, az, [("/training/projects", [{"id": "p1", "name": "Medicines"}]),
                               ("/projects/p1/iterations", [])], [])
    msg = client.post("/api/config/custom_vision/test").json()["message"]
    assert "no trained iteration" in msg


# ---------------------------------------------------------------- lab_analysis (synthetic word layout)
from app import lab_analysis, lab_knowledge  # noqa: E402

CHAR_W, LINE_H = 0.075, 0.14


def _line(y, *cells):
    """cells = (x, text). Words are laid out left to right like a PDF text line."""
    words = []
    for x, text in cells:
        for w in text.split():
            x1 = x + CHAR_W * len(w)
            words.append({"content": w, "polygon": [x, y, x1, y, x1, y + LINE_H, x, y + LINE_H]})
            x = x1 + CHAR_W
    return words


def _page(lines, n=1):
    words = [w for ln in lines for w in ln]
    return {"pageNumber": n, "width": 8.27, "height": 11.69, "unit": "inch", "words": words}


NAME, VAL, UNIT, RNG = 0.5, 3.6, 4.7, 5.8
SYNTH_REPORT = {"content": "", "tables": [], "pages": [
    _page([
        _line(0.5, (0.5, "SAMPLE LAB - FICTIONAL PATIENT")),
        _line(1.5, (NAME, "Test Name"), (VAL, "Value"), (UNIT, "Unit"), (RNG, "Bio. Ref Interval")),
        _line(1.9, (NAME, "LIPID PROFILE")),
        _line(2.2, (NAME, "Total Cholesterol"), (VAL, "214.0"), (UNIT, "mg/dL"), (RNG, "Desirable : <200")),
        _line(2.4, (RNG, "Borderline : 200-239")),
        _line(2.6, (RNG, "High : >/=240")),
        _line(2.8, (NAME, "Method : CHOD-PAP")),
        _line(3.1, (NAME, "HDL Cholesterol"), (VAL, "48"), (UNIT, "mg/dL"), (RNG, "40 - 60")),
        _line(3.4, (NAME, "Glucose, Fasting"), (VAL, "112"), (UNIT, "mg/dL"), (RNG, "70 - 100")),
        _line(3.7, (NAME, "HbA1c"), (VAL, "6.1"), (UNIT, "%"), (RNG, "4.0 - 5.6")),
        _line(4.0, (NAME, "Haemoglobin"), (VAL, "11.2"), (UNIT, "g/dL"), (RNG, "13 - 17")),
        _line(4.3, (NAME, "Red Blood Cell Count (RBC)"), (VAL, "6.1"), (UNIT, "mill/cumm"), (RNG, "4.5 - 5.5")),
        _line(4.6, (NAME, "Mean Corp Volume (MCV)"), (VAL, "66"), (UNIT, "fL"), (RNG, "83 - 101")),
        _line(4.9, (NAME, "Mean Corp Hb (MCH)"), (VAL, "19"), (UNIT, "pg"), (RNG, "27 - 32")),
        _line(10.9, (3.2, "Page 1 of 2")),
    ]),
    _page([
        _line(0.6, (NAME, "Sample Type : Urine")),
        _line(1.5, (NAME, "Test Name"), (VAL, "Value"), (UNIT, "Unit"), (RNG, "Bio. Ref Interval")),
        _line(1.9, (NAME, "Urine Glucose"), (VAL, "Nil"), (RNG, "Nil")),
        _line(2.2, (NAME, "Urine Protein"), (VAL, "Positive"), (RNG, "Negative")),
        _line(2.5, (NAME, "Pus Cells"), (VAL, "2-3"), (UNIT, "/hpf"), (RNG, "0 - 5")),
        _line(3.0, (NAME, "Interpretation of the results is given below and should be read along with the clinical history.")),
        _line(3.3, (NAME, "Bogus Test"), (VAL, "999"), (UNIT, "mg/dL"), (RNG, "1 - 2")),
        _line(10.9, (3.2, "Page 2 of 2")),
    ], n=2),
]}


def _tests():
    return {t["name"]: t for t in lab_analysis.extract_tests(SYNTH_REPORT)}


def test_word_parser_reads_rows_ranges_and_skips_noise():
    t = _tests()
    assert "Bogus Test" not in t                       # after the interpretation paragraph
    assert not any("Method" in n or "Page" in n for n in t)
    assert len(t) == 11
    chol = t["Total Cholesterol"]
    assert chol["value"] == 214.0 and chol["range"] == "<200"      # "Desirable" line picked from 3 range lines
    assert chol["status"] == "HIGH" and chol["label"].lower().startswith("borderline")
    assert t["HDL Cholesterol"]["status"] == "NORMAL" and t["HDL Cholesterol"]["range"] == "40 - 60"


def test_qualitative_and_value_range_results():
    t = _tests()
    assert t["Urine Glucose"]["status"] == "NORMAL"
    assert t["Urine Protein"]["status"] == "ABNORMAL"
    assert t["Pus Cells"]["status"] == "NORMAL"          # "2-3" uses the upper value
    assert t["Urine Glucose"]["category"] == "urine"     # urine context from "Sample Type : Urine"


def test_parse_limits_variants():
    assert lab_analysis.parse_limits("70 - 100")["lo"] == 70
    lim = lab_analysis.parse_limits("<200")
    assert lim["hi"] == 200 and lim["hi_strict"]
    assert lab_analysis.parse_limits(">/=40")["lo"] == 40
    assert lab_analysis.status_for(200, lab_analysis.parse_limits("<200")) == "HIGH"


def test_knowledge_base_matching():
    assert lab_knowledge.match("Glucose, Fasting")["id"] == "fbs"
    assert lab_knowledge.match("HDL Cholesterol")["id"] == "hdl"
    assert lab_knowledge.match("Total CHOL / HDL Cholesterol Ratio")["id"] == "tc_hdl"
    assert lab_knowledge.match("Glucose", urine=True)["category"] == "urine"


def test_analysis_finds_patterns_and_recommendations():
    tests = lab_analysis.extract_tests(SYNTH_REPORT)
    a = lab_analysis.analyse(tests)
    titles = " ".join(p["title"] + p["text"] for p in a["patterns"]).lower()
    assert "thalassaemia" in titles and "prediabetes" in titles
    assert {g["id"] for g in a["recommendations"]} >= {"diet", "lifestyle", "tests", "doctor"}
    assert a["counts"]["attention"] == sum(lab_analysis.is_bad(t["status"]) for t in tests)
    assert a["findings"][0]["category"] == "diabetes"
    text = lab_analysis.summary_text(a)
    assert "Key findings" in text and "Recommendations" in text and a["disclaimer"] in text


def test_report_endpoint_with_word_layout(client, fake_azure, monkeypatch):
    async def document_analyze(data, model_id=None): return SYNTH_REPORT
    monkeypatch.setattr(fake_azure, "document_analyze", document_analyze)
    d = client.post("/api/report", files={"file": ("lab.pdf", b"%PDF-1.4", "application/pdf")}, data={"lang": "en"}).json()
    assert len(d["tests"]) == 11
    assert all(t["range"] for t in d["tests"])
    assert d["abnormal_count"] == d["analysis"]["counts"]["attention"] > 0
    assert d["summary"] == d["summary_en"]
