"""Domain logic: turn raw Azure output into medicines, schedules and lab flags.

Everything here is pure Python (no network) so it is easy to unit-test.
"""
from __future__ import annotations

import difflib
import json
import re
from pathlib import Path

# Translator code -> (speech locale, neural voice, display name)
LANGUAGES: dict[str, dict] = {
    "en": {"name": "English", "locale": "en-IN", "voice": "en-IN-NeerjaNeural"},
    "hi": {"name": "हिन्दी (Hindi)", "locale": "hi-IN", "voice": "hi-IN-SwaraNeural"},
    "bn": {"name": "বাংলা (Bengali)", "locale": "bn-IN", "voice": "bn-IN-TanishaaNeural"},
    "ta": {"name": "தமிழ் (Tamil)", "locale": "ta-IN", "voice": "ta-IN-PallaviNeural"},
    "te": {"name": "తెలుగు (Telugu)", "locale": "te-IN", "voice": "te-IN-ShrutiNeural"},
    "mr": {"name": "मराठी (Marathi)", "locale": "mr-IN", "voice": "mr-IN-AarohiNeural"},
    "gu": {"name": "ગુજરાતી (Gujarati)", "locale": "gu-IN", "voice": "gu-IN-DhwaniNeural"},
    "kn": {"name": "ಕನ್ನಡ (Kannada)", "locale": "kn-IN", "voice": "kn-IN-SapnaNeural"},
    "ml": {"name": "മലയാളം (Malayalam)", "locale": "ml-IN", "voice": "ml-IN-SobhanaNeural"},
    "pa": {"name": "ਪੰਜਾਬੀ (Punjabi)", "locale": "pa-IN", "voice": "pa-IN-VaaniNeural"},
    "ur": {"name": "اردو (Urdu)", "locale": "ur-IN", "voice": "ur-IN-GulNeural"},
}

DISCLAIMER = ("MediSaathi helps you understand your documents. It does not replace your doctor - "
              "always follow your doctor's advice.")

SLOT_TIMES = {"morning": "08:00", "afternoon": "14:00", "night": "21:00"}

_MEDICINES_PATH = Path(__file__).resolve().parent / "data" / "medicines.json"


def load_medicine_info() -> dict:
    try:
        return json.loads(_MEDICINES_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


# --------------------------------------------------------------------------
# Frequency -> reminder times
# --------------------------------------------------------------------------
_FREQ_RULES: list[tuple[str, list[str], str]] = [
    (r"\b(sos|prn|as needed|when required|if needed)\b", [], "Only when needed"),
    (r"\b(qid|qds|four times|4 times)\b", ["07:00", "12:00", "17:00", "22:00"], "Four times a day"),
    (r"\b(tds|tid|thrice|three times|3 times)\b", ["08:00", "14:00", "20:00"], "Three times a day"),
    (r"\b(bd|bid|twice|two times|2 times|every 12 ?h(ou)?rs?)\b", ["08:00", "20:00"], "Twice a day"),
    (r"\b(hs|at bed ?time|bedtime|at night|night)\b", ["21:00"], "At bedtime"),
    (r"\b(od|qd|once|one time|1 time|daily|every day|every morning|once a day)\b", ["08:00"], "Once a day"),
]
# 1-0-1 / 1-1-1 / 0-0-1 / ½-0-½ style (morning-afternoon-night)
_SLOT_PATTERN = re.compile(r"(?<![\d.])([01½]|1/2)\s*[-–xX]\s*([01½]|1/2)\s*[-–xX]\s*([01½]|1/2)(?![\d.])")


def parse_frequency(text: str) -> dict:
    """Return {'times': [...HH:MM], 'label': str} or empty times when unknown."""
    if not text:
        return {"times": [], "label": ""}
    t = text.lower()
    m = _SLOT_PATTERN.search(t)
    if m:
        slots = []
        for name, val in zip(("morning", "afternoon", "night"), m.groups()):
            if val not in ("0",):
                slots.append(name)
        if slots:
            return {"times": [SLOT_TIMES[s] for s in slots],
                    "label": f"{m.group(0).replace(' ', '')} ({', '.join(slots)})"}
    for pattern, times, label in _FREQ_RULES:
        if re.search(pattern, t):
            return {"times": times, "label": label}
    return {"times": [], "label": ""}


_DURATION_PATTERN = re.compile(r"\b(?:for|x|×)?\s*(\d{1,3})\s*(days?|d|weeks?|wks?|months?)\b", re.I)


def parse_duration(text: str) -> str:
    m = _DURATION_PATTERN.search(text or "")
    if not m:
        return ""
    n, unit = m.group(1), m.group(2).lower()
    unit = "days" if unit.startswith("d") else "weeks" if unit.startswith("w") else "months"
    return f"{n} {unit}"


# --------------------------------------------------------------------------
# Text Analytics for Health -> medicine list
# --------------------------------------------------------------------------
def _entity_index(ref: str) -> int | None:
    m = re.search(r"/entities/(\d+)$", ref or "")
    return int(m.group(1)) if m else None


def medicines_from_health(doc: dict, source_text: str) -> dict:
    """Build structured medicines from a Text Analytics for Health document result."""
    entities = doc.get("entities", [])
    meds: dict[int, dict] = {}
    for i, e in enumerate(entities):
        if e.get("category") == "MedicationName":
            meds[i] = {
                "name": e.get("text", "").strip(),
                "normalized": (e.get("name") or "").strip(),
                "confidence": round(e.get("confidenceScore", 0), 2),
                "dosage": "", "frequency": "", "route": "", "form": "", "duration": "",
            }
    field_by_category = {
        "Dosage": "dosage", "Frequency": "frequency", "MedicationRoute": "route",
        "MedicationForm": "form", "Time": "duration", "Duration": "duration",
    }
    for rel in doc.get("relations", []):
        idxs = [_entity_index(r.get("ref", "")) for r in rel.get("entities", [])]
        idxs = [i for i in idxs if i is not None and i < len(entities)]
        med_idx = next((i for i in idxs if i in meds), None)
        if med_idx is None:
            continue
        for i in idxs:
            field = field_by_category.get(entities[i].get("category"))
            if field and not meds[med_idx][field]:
                meds[med_idx][field] = entities[i].get("text", "").strip()

    lines = [ln for ln in (source_text or "").splitlines() if ln.strip()]
    result = []
    seen = set()
    for med in meds.values():
        key = med["name"].lower()
        if key in seen:
            continue
        seen.add(key)
        # The prescription line containing the medicine often holds "1-0-1", "x 5 days" etc.
        line = next((ln for ln in lines if med["name"].lower() in ln.lower()), "")
        freq = parse_frequency(med["frequency"]) if med["frequency"] else {"times": [], "label": ""}
        if not freq["times"]:
            line_freq = parse_frequency(line)
            if line_freq["times"] or line_freq["label"]:
                freq = line_freq
        if not med["duration"]:
            med["duration"] = parse_duration(line)
        med["times"] = freq["times"]
        med["schedule_label"] = freq["label"] or med["frequency"] or "As directed by doctor"
        med["source_line"] = line
        result.append(med)

    diagnoses = sorted({e.get("text", "") for e in entities if e.get("category") == "Diagnosis"})
    return {"medicines": result, "diagnoses": [d for d in diagnoses if d]}


def explain_prescription(medicines: list[dict], diagnoses: list[str]) -> str:
    info = load_medicine_info()
    parts = []
    if diagnoses:
        parts.append("Condition mentioned: " + ", ".join(diagnoses) + ".")
    if not medicines:
        parts.append("No medicines could be identified. Please check the photo is clear and try again.")
    for i, m in enumerate(medicines, 1):
        s = f"{i}. {m['name']}"
        if m.get("dosage"):
            s += f", {m['dosage']}"
        s += f": {m['schedule_label'].lower()}"
        if m.get("times"):
            s += " (at " + ", ".join(m["times"]) + ")"
        if m.get("duration"):
            s += f", for {m['duration']}"
        s += "."
        meta = lookup_medicine(m.get("normalized") or m["name"], info)
        if meta:
            s += f" It is used for {meta['use']}."
        parts.append(s)
    parts.append(DISCLAIMER)
    return "\n".join(parts)


def lookup_medicine(name: str, info: dict | None = None) -> dict | None:
    info = info if info is not None else load_medicine_info()
    if not name:
        return None
    key = name.lower().strip()
    for k, v in info.items():
        names = [k] + [a.lower() for a in v.get("aliases", [])]
        if any(n == key or n in key.split() or key.startswith(n) for n in names):
            return {"key": k, **v}
    close = difflib.get_close_matches(key, list(info.keys()), n=1, cutoff=0.8)
    return {"key": close[0], **info[close[0]]} if close else None


# --------------------------------------------------------------------------
# Lab reports (Document Intelligence layout) -> tests with HIGH/LOW flags
# --------------------------------------------------------------------------
_NUM = r"[-+]?\d+(?:[.,]\d+)?"


def _to_float(s: str) -> float | None:
    m = re.search(_NUM, s or "")
    return float(m.group(0).replace(",", ".")) if m else None


def parse_range(text: str) -> tuple[float | None, float | None]:
    t = (text or "").lower().replace("–", "-").replace("—", "-")
    t = re.sub(r"(?<!up)\s+to\s+", "-", t)  # "4.5 to 5.5" -> "4.5-5.5" but keep "up to 5"
    m = re.search(rf"({_NUM})\s*-\s*({_NUM})", t)
    if m:
        lo, hi = float(m.group(1).replace(",", ".")), float(m.group(2).replace(",", "."))
        return (lo, hi) if lo <= hi else (hi, lo)
    m = re.search(rf"(?:<=?|≤|up ?to|less than|below)\s*({_NUM})", t)
    if m:
        return None, float(m.group(1).replace(",", "."))
    m = re.search(rf"(?:>=?|≥|more than|above|greater than)\s*({_NUM})", t)
    if m:
        return float(m.group(1).replace(",", ".")), None
    return None, None


def flag(value: float | None, lo: float | None, hi: float | None) -> str:
    if value is None or (lo is None and hi is None):
        return "UNKNOWN"
    if lo is not None and value < lo:
        return "LOW"
    if hi is not None and value > hi:
        return "HIGH"
    return "NORMAL"


_HEADER_KEYS = {
    "name": ("test", "investigation", "parameter", "description", "examination", "analyte"),
    "value": ("result", "value", "observed", "observation", "your value"),
    "unit": ("unit",),
    "range": ("range", "reference", "normal", "biological", "interval", "ref."),
}


def _grid(table: dict) -> list[list[str]]:
    rows, cols = table.get("rowCount", 0), table.get("columnCount", 0)
    grid = [["" for _ in range(cols)] for _ in range(rows)]
    for cell in table.get("cells", []):
        r, c = cell.get("rowIndex", 0), cell.get("columnIndex", 0)
        if r < rows and c < cols:
            grid[r][c] = (cell.get("content") or "").replace(":selected:", "").replace(":unselected:", "").strip()
    return grid


def _find_columns(grid: list[list[str]]) -> tuple[int, dict] | None:
    for r, row in enumerate(grid[:3]):
        cols = {}
        for c, text in enumerate(row):
            low = text.lower()
            for role, keys in _HEADER_KEYS.items():
                if role not in cols and any(k in low for k in keys):
                    cols[role] = c
                    break
        if "name" in cols and "value" in cols:
            return r, cols
    return None


def tests_from_layout(result: dict) -> list[dict]:
    tests: list[dict] = []
    for table in result.get("tables", []):
        grid = _grid(table)
        if not grid:
            continue
        found = _find_columns(grid)
        if found:
            header_row, cols = found
            body = grid[header_row + 1:]
        else:
            header_row, cols, body = -1, {"name": 0}, grid
        for row in body:
            name = row[cols["name"]] if cols["name"] < len(row) else ""
            if not name or _to_float(name) is not None and len(name) < 6:
                continue
            value_txt = row[cols["value"]] if "value" in cols else ""
            range_txt = row[cols["range"]] if "range" in cols else ""
            unit = row[cols["unit"]] if "unit" in cols else ""
            if not found:  # heuristic: first numeric cell is value, first cell with a range is range
                for cell in row[1:]:
                    if not value_txt and re.fullmatch(rf"[<>]?\s*{_NUM}\s*\S*", cell):
                        value_txt = cell
                    elif not range_txt and parse_range(cell) != (None, None):
                        range_txt = cell
            value = _to_float(value_txt)
            if value is None:
                continue
            lo, hi = parse_range(range_txt)
            tests.append(_test(name, value, value_txt, unit, range_txt, lo, hi))
    if not tests:
        tests = tests_from_text(result.get("content", ""))
    return _dedupe(tests)


_LINE_PATTERN = re.compile(
    rf"^(?P<name>[A-Za-z][A-Za-z0-9 ()/.,%\-]{{1,60}}?)\s*[:\-]?\s+(?P<value>{_NUM})\s*"
    rf"(?P<unit>[a-zA-Zµμ/%^.\d]*(?:/[a-zA-Z]+)?)?\s+(?P<range>(?:{_NUM}\s*[-–]\s*{_NUM})|(?:[<>]=?\s*{_NUM}))",
)


def tests_from_text(content: str) -> list[dict]:
    tests = []
    for line in (content or "").splitlines():
        m = _LINE_PATTERN.search(line.strip())
        if not m:
            continue
        value = float(m.group("value").replace(",", "."))
        lo, hi = parse_range(m.group("range"))
        tests.append(_test(m.group("name").strip(" :-"), value, m.group("value"),
                           (m.group("unit") or "").strip(), m.group("range"), lo, hi))
    return tests


def _test(name, value, value_txt, unit, range_txt, lo, hi) -> dict:
    return {
        "name": re.sub(r"\s+", " ", name).strip(),
        "value": value,
        "value_text": value_txt.strip(),
        "unit": unit.strip(),
        "range": range_txt.strip(),
        "low": lo,
        "high": hi,
        "status": flag(value, lo, hi),
    }


def _dedupe(tests: list[dict]) -> list[dict]:
    seen, out = set(), []
    for t in tests:
        key = (t["name"].lower(), t["value"])
        if key not in seen:
            seen.add(key)
            out.append(t)
    return out


def fields_from_custom_model(result: dict) -> list[dict]:
    """Flatten fields from a custom/prebuilt Document Intelligence model into name/value pairs."""
    out = []
    for doc in result.get("documents", []):
        for name, field in (doc.get("fields") or {}).items():
            val = field.get("content") or field.get("valueString") or field.get("valueNumber")
            if val not in (None, ""):
                out.append({"name": name, "value": str(val), "confidence": round(field.get("confidence", 0), 2)})
    return out


def explain_report(tests: list[dict]) -> str:
    if not tests:
        return ("No test values could be read from this report. Try a clearer scan or a PDF.\n" + DISCLAIMER)
    abnormal = [t for t in tests if t["status"] in ("HIGH", "LOW")]
    lines = [f"{len(tests)} tests were found. {len(abnormal)} are outside the normal range."]
    for t in abnormal:
        word = "higher" if t["status"] == "HIGH" else "lower"
        lines.append(f"- {t['name']} is {t['value_text']} {t['unit']}, which is {word} than normal "
                     f"(normal: {t['range']}).".replace("  ", " "))
    if not abnormal:
        lines.append("All values with a known reference range are within the normal range.")
    else:
        lines.append("Please show these values to your doctor.")
    lines.append(DISCLAIMER)
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Simple question answering over the user's own saved data
# --------------------------------------------------------------------------
def answer_question(question_en: str, medicines: list[dict], tests: list[dict]) -> str:
    q = question_en.lower()
    words = set(re.findall(r"[a-z0-9]+", q))

    def matches(name: str) -> bool:
        tokens = re.findall(r"[a-z0-9]+", name.lower())
        if any(tok in words for tok in tokens if len(tok) > 3):
            return True
        return any(difflib.get_close_matches(tok, list(words), n=1, cutoff=0.85) for tok in tokens if len(tok) > 3)

    med_hits = [m for m in medicines if matches(m["name"])]
    test_hits = [t for t in tests if matches(t["name"])]

    answers = []
    for m in med_hits:
        s = f"{m['name']}"
        if m.get("dosage"):
            s += f" ({m['dosage']})"
        s += f": {m.get('schedule_label', 'as directed').lower()}"
        if m.get("times"):
            s += ", at " + ", ".join(m["times"])
        if m.get("duration"):
            s += f", for {m['duration']}"
        meta = lookup_medicine(m.get("normalized") or m["name"])
        if meta:
            s += f". It is used for {meta['use']}. {meta.get('advice', '')}"
        answers.append(s.strip() + ("" if s.strip().endswith(".") else "."))
    for t in test_hits:
        status = {"HIGH": "higher than normal", "LOW": "lower than normal",
                  "NORMAL": "within the normal range"}.get(t["status"], "of unknown status")
        answers.append(f"Your {t['name']} is {t['value_text']} {t['unit']}, {status}"
                       + (f" (normal: {t['range']})." if t["range"] else "."))
    if answers:
        return " ".join(answers)

    if medicines and any(w in words for w in ("medicine", "medicines", "tablet", "tablets", "take", "when", "dose", "today")):
        sched = "; ".join(f"{m['name']} at {', '.join(m['times']) or m.get('schedule_label', 'as directed')}"
                          for m in medicines)
        return f"Your medicines are: {sched}."
    if tests and any(w in words for w in ("report", "test", "result", "results", "blood")):
        abnormal = [t["name"] for t in tests if t["status"] in ("HIGH", "LOW", "ABNORMAL")]
        return ("In your latest report these values need attention: " + ", ".join(abnormal) + "."
                if abnormal else "All values in your latest report are within the normal range.")
    if not medicines and not tests:
        return "Please upload a prescription or a lab report first, then ask me about it."
    names = ", ".join(m["name"] for m in medicines) or "none"
    return f"I could not find that in your documents. Your medicines are: {names}. Please ask your doctor."
