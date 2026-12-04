"""Lab report understanding: extract every test with its range and status,
then build a detailed, plain-language summary with recommendations.

Extraction works on Document Intelligence *word positions* (not just its
table detection), so it handles the common Indian lab layout:

    Test Name                       Value   Unit    Bio. Ref Interval
    Glucose, Fasting                106.6   mg/dl   70 - 100
      Method: Hexokinase                             <- skipped
    Total Cholesterol               214.0   mg/dl   Desirable : <200
                                                    Borderline: 200-239   <- multi-line range
"""
from __future__ import annotations

import re
from statistics import median

from . import lab_knowledge as kb
from . import medical

NUM = r"[-+]?\d+(?:[.,]\d+)?"
DISCLAIMER = ("This summary is for understanding only and is not a diagnosis. "
              "Please discuss your results with a qualified doctor before making any medical decision.")

_VALUE_HDR = {"value", "values", "result", "results", "observed", "observation", "reading"}
_UNIT_HDR = {"unit", "units", "uom"}
_RANGE_HDR = {"interval", "range", "reference", "ref", "ref.", "normal", "biological", "bio.", "bio", "limits"}
_NAME_HDR = {"test", "tests", "investigation", "investigations", "parameter", "parameters", "description",
             "examination", "analyte", "particulars", "name"}
_SKIP_ROW = re.compile(r"^\s*(method|machine|instrument|specimen|technique|principle|equipment|kit)\b\s*[:\-]?|"
                       r"\bpage\s*\d+\s*(of|/)\s*\d+\b", re.I)
_STOP_ROW = re.compile(r"^\s*(interpretation|remarks?|notes?\b|comments?|clinical (significance|notes?)|as per\b|"
                       r"american diabetes|reference range|\*+\s*end|end of report|disclaimer|advice|suggestions?)", re.I)
_QUAL = re.compile(r"^(negative|positive|nil|absent|present|normal|abnormal|clear|turbid|hazy|cloudy|slightly turbid|"
                   r"trace|reactive|non[- ]?reactive|not detected|detected|none( seen)?|occasional|few|plenty|"
                   r"(pale |dark |light |straw |deep )?(yellow|straw|amber|red|brown|orange)|\d\+|\++|[1-4]\s*\+)$", re.I)
_NEGATIVE = {"negative", "nil", "absent", "not detected", "none", "none seen", "non reactive", "non-reactive", "nonreactive"}
_VALUE_NUM = re.compile(rf"^[<>≤≥]?=?\s*{NUM}(\s*[-–]\s*{NUM})?$")


# ==========================================================================
# 1. Word layout -> rows -> tests
# ==========================================================================
def _box(poly: list[float]) -> tuple[float, float, float, float]:
    xs, ys = poly[0::2], poly[1::2]
    return min(xs), min(ys), max(xs), max(ys)


def _rows(words: list[dict]) -> list[list[dict]]:
    items = []
    for w in words:
        if not w.get("content", "").strip() or not w.get("polygon"):
            continue
        x0, y0, x1, y1 = _box(w["polygon"])
        items.append({"t": w["content"].strip(), "x0": x0, "x1": x1, "y0": y0, "y1": y1, "yc": (y0 + y1) / 2})
    if not items:
        return []
    tol = median([i["y1"] - i["y0"] for i in items]) * 0.5
    items.sort(key=lambda i: (i["yc"], i["x0"]))
    rows: list[list[dict]] = []
    for it in items:
        if rows and abs(rows[-1][0]["_ryc"] - it["yc"]) <= tol:
            rows[-1].append(it)
            n = len(rows[-1])
            rows[-1][0]["_ryc"] = (rows[-1][0]["_ryc"] * (n - 1) + it["yc"]) / n
        else:
            it["_ryc"] = it["yc"]
            rows.append([it])
    for r in rows:
        r.sort(key=lambda i: i["x0"])
    return rows


def _ry(row: list[dict]) -> float:
    return sum(w["yc"] for w in row) / len(row)


def _row_text(row: list[dict]) -> str:
    return " ".join(w["t"] for w in row)


def _header(row: list[dict]) -> dict | None:
    """Detect the 'Test Name | Value | Unit | Reference' header row and return column starts."""
    low = [(w["t"].lower().strip(":"), w) for w in row]
    val = next((w for t, w in low if t in _VALUE_HDR), None)
    if not val:
        return None
    has_name = any(t in _NAME_HDR and w["x0"] < val["x0"] for t, w in low)
    unit = next((w for t, w in low if t in _UNIT_HDR and w["x0"] > val["x0"]), None)
    rng = [w for t, w in low if t in _RANGE_HDR and w["x0"] > (unit or val)["x0"]]
    if not (has_name and (unit or rng)):
        return None
    return {"value": val["x0"], "unit": unit["x0"] if unit else None,
            "range": min(w["x0"] for w in rng) if rng else None, "y": val["y1"]}


def _cells(row: list[dict], cols: dict, width: float) -> dict | None:
    """Split a row's words into name/value/unit/range cells. None = paragraph text."""
    pad = 0.05 * width
    starts = [("value", cols["value"] - pad)]
    if cols.get("unit") is not None:
        starts.append(("unit", cols["unit"] - 0.03 * width))
    if cols.get("range") is not None:
        starts.append(("range", cols["range"] - 0.03 * width))
    cells = {"name": [], "value": [], "unit": [], "range": []}
    for w in row:
        col = "name"
        for name, x in starts:
            if w["x0"] >= x:
                col = name
        cells[col].append(w)
    # paragraph detection: text running continuously from the name area into the value area
    if cells["name"] and cells["value"]:
        gap = cells["value"][0]["x0"] - cells["name"][-1]["x1"]
        if gap < 0.012 * width:
            return None
    # a single word running across the start of the Value column = sentence text
    if any(w["x0"] < cols["value"] - 0.005 * width and w["x1"] > cols["value"] + 0.01 * width for w in row):
        return None
    return {k: " ".join(w["t"] for w in v).strip() for k, v in cells.items()}


def _page_sample_type(rows: list[list[dict]]) -> str:
    for r in rows:
        m = re.search(r"sample\s*type\s*:?\s*(.+?)(?:\s{2,}|\s+report status|$)", _row_text(r), re.I)
        if m:
            return m.group(1).strip(" :")
    return ""


def tests_from_words(result: dict) -> list[dict]:
    tests: list[dict] = []
    cols = None
    section = ""
    for page in result.get("pages", []):
        rows = _rows(page.get("words", []))
        width = page.get("width") or max((w["x1"] for r in rows for w in r), default=1)
        sample = _page_sample_type(rows)
        urine_page = "urine" in sample.lower()
        page_cols = None
        stopped = False
        pending_name = ""
        page_count = 0
        line_h = median([w["y1"] - w["y0"] for r in rows for w in r]) if rows else 0
        last_y = -1e9
        for row in rows:
            hdr = _header(row)
            if hdr:
                page_cols, stopped, pending_name = hdr, False, ""
                continue
            active = page_cols or cols
            if not active or stopped:
                continue
            if page_cols is None and _ry(row) < 0.25 * (page.get("height") or 1e9):
                continue  # header area of a page without a column header
            text = _row_text(row)
            if _SKIP_ROW.match(text):
                continue
            if _STOP_ROW.match(text):
                stopped = True
                continue
            c = _cells(row, active, width)
            if c is None:
                stopped = True  # sentence text = notes/interpretation: results on this page are over
                continue
            near = _ry(row) - last_y < 3.2 * line_h
            name, value, unit, rng = c["name"], c["value"], c["unit"], c["range"]
            if name and not re.search(r"[A-Za-z]{2}", name):
                continue  # e.g. "17-24" rows of an age table
            if value and not (_VALUE_NUM.match(value) or _QUAL.match(value)):
                if len(text) > 60:
                    stopped = page_count > 0
                continue
            if (name or pending_name) and value:
                tests.append({"name": name or pending_name, "value_text": value, "unit": unit,
                              "range_lines": [rng] if rng else [], "section": section, "sample": sample,
                              "urine": urine_page or "urine" in section.lower()})
                pending_name = ""
                page_count += 1
                last_y = _ry(row)
            elif rng and not name and not value and tests and page_count and near:
                tests[-1]["range_lines"].append(rng)
                last_y = _ry(row)
            elif name and not value and not rng:
                if name.startswith("(") and tests and page_count and near:
                    tests[-1]["name"] += " " + name
                elif len(name) <= 70:
                    section = name if not section or len(name) > 3 else section
                    pending_name = name
            elif unit and not name and not value and tests and not tests[-1]["unit"]:
                tests[-1]["unit"] = unit
        cols = page_cols or cols
    return tests


# ==========================================================================
# 2. Ranges & status
# ==========================================================================
_LABEL = re.compile(r"^\s*(desirable(\s*/\s*low risk)?|optimal|normal|non[- ]?diabetic|sufficien\w*|low risk|ideal|"
                    r"adults?|men|male|negative)\s*[:\-]?\s*(.+)$", re.I)


def _clean_range(s: str) -> str:
    s = (s or "").strip()
    s = s.replace(">/=", ">=").replace("</=", "<=").replace("=>", ">=").replace("=<", "<=")
    s = re.sub(r"^-\s*(?=[<>])", "", s)
    return s.strip()


def pick_range(lines: list[str]) -> str:
    lines = [ln.strip() for ln in lines if ln and ln.strip()]
    for ln in lines:
        m = _LABEL.match(ln)
        if m and re.search(r"\d", m.group(3)):
            return _clean_range(m.group(3))
    return _clean_range(lines[0]) if lines else ""


def parse_limits(text: str) -> dict:
    t = _clean_range(text or "").lower().replace("–", "-").replace("—", "-").replace("≤", "<=").replace("≥", ">=")
    t = re.sub(r"(?<!up)\s+to\s+", "-", t)
    m = re.search(rf"({NUM})\s*-\s*({NUM})", t)
    if m:
        a, b = float(m.group(1).replace(",", ".")), float(m.group(2).replace(",", "."))
        return {"lo": min(a, b), "hi": max(a, b), "lo_strict": False, "hi_strict": False}
    m = re.search(rf"(<=?|up ?to|less than|below)\s*({NUM})", t)
    if m:
        return {"lo": None, "hi": float(m.group(2).replace(",", ".")), "lo_strict": False,
                "hi_strict": m.group(1) in ("<", "less than", "below")}
    m = re.search(rf"(>=?|more than|above|greater than)\s*({NUM})", t)
    if m:
        return {"lo": float(m.group(2).replace(",", ".")), "hi": None, "hi_strict": False,
                "lo_strict": m.group(1) in (">", "more than", "above", "greater than")}
    return {"lo": None, "hi": None, "lo_strict": False, "hi_strict": False}


def numeric_value(text: str) -> float | None:
    nums = re.findall(NUM, (text or "").replace(",", "."))
    if not nums:
        return None
    return max(float(n) for n in nums) if re.search(rf"{NUM}\s*[-–]\s*{NUM}", text) else float(nums[0])


def status_for(value: float | None, lim: dict) -> str:
    lo, hi = lim["lo"], lim["hi"]
    if value is None or (lo is None and hi is None):
        return "UNKNOWN"
    if lo is not None and (value < lo or (lim["lo_strict"] and value == lo)):
        return "LOW"
    if hi is not None and (value > hi or (lim["hi_strict"] and value == hi)):
        return "HIGH"
    return "NORMAL"


def qualitative_status(value: str, ref: str) -> str:
    v, r = value.lower().strip(), (ref or "").lower().strip()
    if not r:
        return "NORMAL" if v in _NEGATIVE else "UNKNOWN"
    if v == r or (v in _NEGATIVE and r in _NEGATIVE):
        return "NORMAL"
    if r in _NEGATIVE or r == "normal":
        return "ABNORMAL"
    return "UNKNOWN"


def _severity(t: dict) -> tuple[str, str]:
    v, lo, hi = t["value"], t["low"], t["high"]
    if t["status"] == "HIGH" and hi:
        pct = (v - hi) / abs(hi) * 100
    elif t["status"] == "LOW" and lo:
        pct = (lo - v) / abs(lo) * 100
    else:
        return ("", "")
    word = "high" if t["status"] == "HIGH" else "low"
    if pct < 10:
        return ("mild", f"Slightly {word}")
    if pct < 30:
        return ("moderate", word.capitalize())
    return ("marked", f"Very {word}")


def enrich(raw: dict) -> dict:
    entry = kb.match(raw["name"], raw.get("urine", False))
    rng = pick_range(raw.get("range_lines", []))
    value_text = raw["value_text"].strip()
    value = None if _QUAL.match(value_text) else numeric_value(value_text)
    source = "report" if rng else ""
    if not rng and entry and entry.get("std"):
        lo, hi = entry["std"]
        rng = f"{lo} - {hi}" if lo is not None and hi is not None else (f">= {lo}" if lo is not None else f"<= {hi}")
        source = "standard"
    lim = parse_limits(rng)
    if value is None:
        status = qualitative_status(value_text, rng)
    else:
        status = status_for(value, lim)
    t = {
        "name": re.sub(r"\s+", " ", raw["name"]).strip(),
        "value": value, "value_text": value_text, "unit": raw.get("unit", ""),
        "range": rng, "range_source": source, "low": lim["lo"], "high": lim["hi"], "status": status,
        "section": raw.get("section", ""), "sample": raw.get("sample", ""),
        "test_id": entry["id"] if entry else "", "category": entry["category"] if entry else ("urine" if raw.get("urine") else "other"),
        "what": entry.get("what", "") if entry else "",
        "band": kb.band(entry, value),
    }
    sev, label = _severity(t)
    if t["band"] and is_bad(status):
        label = kb.short_band(t["band"])
    t["severity"], t["label"] = sev, label or {"NORMAL": "Normal", "ABNORMAL": "Abnormal", "UNKNOWN": "No range"}.get(status, status)
    if entry:
        crit_lo, crit_hi = entry.get("critical", (None, None))
        t["critical"] = value is not None and ((crit_lo is not None and value < crit_lo) or (crit_hi is not None and value >= crit_hi))
    else:
        t["critical"] = False
    return t


def extract_tests(result: dict) -> list[dict]:
    raw = tests_from_words(result)
    with_range = sum(1 for r in raw if r["range_lines"])
    if not raw or with_range < 0.5 * len(raw):
        # Word layout was not recognised well: also try Document Intelligence's tables / text lines
        # and keep whichever found more reference ranges.
        alt = [{"name": t["name"], "value_text": t["value_text"], "unit": t["unit"],
                "range_lines": [t["range"]] if t["range"] else []} for t in medical.tests_from_layout(result)]
        if sum(1 for r in alt if r["range_lines"]) > with_range or not raw:
            raw = alt
    out, seen = [], set()
    for r in raw:
        t = enrich(r)
        key = (t["name"].lower(), t["value_text"])
        if key not in seen:
            seen.add(key)
            out.append(t)
    return out


# ==========================================================================
# 3. Detailed summary, patterns and recommendations
# ==========================================================================
def is_bad(status: str) -> bool:
    return status in ("HIGH", "LOW", "ABNORMAL")


def _by_id(tests: list[dict]) -> dict[str, dict]:
    out = {}
    for t in tests:
        if t["test_id"] and t["test_id"] not in out:
            out[t["test_id"]] = t
    return out


def _fmt(t: dict) -> str:
    return f"{t['value_text']} {t['unit']}".strip()


def _meaning(t: dict) -> str:
    entry = next((e for e in kb.TESTS if e["id"] == t["test_id"]), None)
    if not entry:
        return ""
    if t["status"] == "HIGH":
        return entry.get("high", "")
    if t["status"] == "LOW":
        return entry.get("low", "")
    if t["status"] == "ABNORMAL":
        return entry.get("abnormal", "")
    return ""


def _patterns(ids: dict[str, dict]) -> list[dict]:
    p = []
    bad = lambda k: k in ids and is_bad(ids[k]["status"])  # noqa: E731
    low = lambda k: k in ids and ids[k]["status"] == "LOW"  # noqa: E731
    high = lambda k: k in ids and ids[k]["status"] == "HIGH"  # noqa: E731
    val = lambda k: ids[k]["value"] if k in ids else None  # noqa: E731

    # Small red cells: iron deficiency vs thalassaemia trait
    thal = False
    if low("mcv") and (low("mch") or "mch" not in ids):
        mentzer = val("mentzer")
        if mentzer is None and val("mcv") and val("rbc"):
            mentzer = round(val("mcv") / val("rbc"), 2)
        hb_ok = "hb" in ids and ids["hb"]["status"] == "NORMAL"
        if mentzer is not None and mentzer < 13 or high("rbc"):
            thal = True
            text = (f"Your red blood cells are small (MCV {_fmt(ids['mcv'])}) and pale, but your red cell count is "
                    f"{'high' if high('rbc') else 'normal'}"
                    + (f" and the Mentzer index is {mentzer} (below 13)" if mentzer is not None else "") + ". "
                    "This combination is typical of thalassaemia minor (trait) - an inherited, usually harmless condition - "
                    "rather than iron deficiency. "
                    + ("Your haemoglobin is normal, so you are not anaemic at present. " if hb_ok else "")
                    + "A haemoglobin electrophoresis (HPLC) test and serum ferritin can confirm it. "
                      "If confirmed, it matters for family planning, as both partners can be tested.")
        else:
            text = (f"Your red blood cells are smaller than normal (MCV {_fmt(ids['mcv'])}). The most common cause is low iron. "
                    "A serum ferritin / iron studies test can confirm it.")
        p.append({"title": "Small red blood cells", "category": "blood", "text": text})

    # Blood sugar
    a1c, fbs = val("hba1c"), val("fbs")
    if (a1c is not None and a1c >= 5.7) or (fbs is not None and fbs >= 100):
        diab = (a1c is not None and a1c >= 6.5) or (fbs is not None and fbs >= 126)
        parts = []
        if a1c is not None:
            parts.append(f"HbA1c {a1c}% ({kb.short_band(kb.band(kb.match('hba1c'), a1c)).lower()})")
        if fbs is not None:
            parts.append(f"fasting sugar {fbs} mg/dL ({kb.short_band(kb.band(kb.match('glucose fasting'), fbs)).lower()})")
        text = ("Your " + " and ".join(parts) + " are above normal. ")
        if diab:
            text += ("At least one value is in the diabetes range. Diabetes is diagnosed only after a repeat test confirms it, "
                     "so please see a doctor soon. Early action with diet, exercise and, if needed, medicine prevents complications. ")
        else:
            text += ("This is the prediabetes range - a warning stage that can often be reversed with lifestyle changes. ")
        if thal:
            text += ("Note: thalassaemia trait or other haemoglobin variants can affect HbA1c readings, so your doctor may also "
                     "use fasting / post-meal glucose or a glucose tolerance test (OGTT).")
        p.append({"title": "Blood sugar", "category": "diabetes", "text": text.strip()})

    # Cholesterol pattern
    lipid_bad = [k for k in ("tc", "ldl", "nonhdl", "tg", "tc_hdl", "ldl_hdl") if bad(k)]
    hdl = val("hdl")
    if lipid_bad or (hdl is not None and hdl < 40):
        names = ", ".join(ids[k]["name"] + f" {_fmt(ids[k])}" for k in lipid_bad)
        text = (f"Raised: {names}. " if names else "")
        if hdl is not None and hdl < 45:
            text += f"Your good cholesterol (HDL {hdl}) is {'low' if hdl < 40 else 'at the lower edge'}. "
        if "ldl" in ids and ids["ldl"]["band"]:
            text += f"Your LDL ('bad' cholesterol) is in the {kb.short_band(ids['ldl']['band']).lower()} category. "
        text += ("High LDL and low HDL together raise long-term heart risk. Diet changes and regular exercise can bring LDL "
                 "down by 10-20% in 3 months.")
        p.append({"title": "Cholesterol and heart risk", "category": "heart", "text": text})

    # Liver
    if bad("ggt") or bad("alt") or bad("ast"):
        raised = [ids[k]["name"] + f" {_fmt(ids[k])}" for k in ("alt", "ast", "ggt", "alp") if bad(k)]
        text = "Raised liver enzymes: " + ", ".join(raised) + ". "
        if bad("ggt") and not bad("alt") and not bad("ast"):
            text += "A raised GGT with normal ALT/AST is most often related to alcohol, fatty liver or some medicines. "
        if "ast_alt_ratio" in ids and ids["ast_alt_ratio"]["value"] is not None and ids["ast_alt_ratio"]["value"] < 1:
            text += "ALT is higher than AST (ratio below 1), a pattern often seen with fatty liver. "
        if any(bad(k) for k in ("hba1c", "fbs", "tc", "ldl", "tg")) or (a1c or 0) >= 5.7:
            text += ("Together with your sugar and cholesterol results, this fits a 'metabolic' pattern often linked with fatty "
                     "liver and insulin resistance - all improve with weight control, exercise and less sugar/fried food. ")
        text += "An ultrasound of the abdomen can check for fatty liver."
        p.append({"title": "Liver enzymes", "category": "liver", "text": text})

    # Vitamins
    if low("vitd") or (val("vitd") is not None and val("vitd") < 30):
        p.append({"title": "Vitamin D", "category": "vitamins",
                  "text": f"Vitamin D is {_fmt(ids['vitd'])} - {(kb.short_band(ids['vitd']['band']) or 'low').lower()}. Low vitamin D is very common and can cause "
                          "tiredness, body aches and weaker bones. It is easy to correct with sunlight and a doctor-advised supplement."})
    if "b12" in ids and val("b12") is not None and val("b12") < 300:
        p.append({"title": "Vitamin B12", "category": "vitamins",
                  "text": f"Vitamin B12 is {_fmt(ids['b12'])} ({ids['b12']['band']}). Levels below 300 can still cause symptoms in some people."})

    # Kidney
    if low("egfr") or high("creatinine"):
        p.append({"title": "Kidney function", "category": "kidney",
                  "text": "Kidney filtering appears reduced. Dehydration, high-protein diet or supplements can affect this; "
                          "a repeat kidney test and urine albumin test will clarify."})
    # Infection / inflammation
    if high("crp") or high("tlc") or high("u_pus") or bad("u_nitrite") or bad("u_le"):
        p.append({"title": "Infection or inflammation", "category": "inflammation",
                  "text": "Some results suggest infection or inflammation. If you have fever, pain or urinary symptoms, see a doctor."})
    # Thyroid
    if bad("tsh"):
        p.append({"title": "Thyroid", "category": "thyroid",
                  "text": f"TSH is {_fmt(ids['tsh'])} ({ids['tsh']['status'].lower()}). " + (_meaning(ids["tsh"]) or "")})
    return p


def _recommendations(tests: list[dict], ids: dict[str, dict], patterns: list[dict]) -> list[dict]:
    keys: list[str] = []
    cats = {t["category"] for t in tests if is_bad(t["status"])}
    a1c, fbs = ids.get("hba1c", {}).get("value"), ids.get("fbs", {}).get("value")
    if "diabetes" in cats or (a1c or 0) >= 5.7 or (fbs or 0) >= 100:
        keys.append("diabetes")
    if "heart" in cats:
        keys.append("heart")
    if "liver" in cats:
        keys.append("liver")
    if any(p["title"] == "Small red blood cells" for p in patterns) or (ids.get("hb", {}).get("status") == "LOW"):
        keys.append("blood_low")
    if any(ids.get(k, {}).get("status") == "HIGH" for k in ("tlc", "anc")):
        keys.append("blood_infection")
    if "vitd" in ids and (ids["vitd"]["value"] or 99) < 30:
        keys.append("vitd")
    if "b12" in ids and (ids["b12"]["value"] or 999) < 300:
        keys.append("b12")
    if "kidney" in cats and any(is_bad(ids.get(k, {}).get("status", "")) for k in ("creatinine", "egfr", "urea", "uric", "bun")):
        keys.append("kidney")
    if "thyroid" in cats:
        keys.append("thyroid")
    if "inflammation" in cats:
        keys.append("inflammation")
    if "urine" in cats:
        keys.append("urine")

    groups = {"diet": [], "lifestyle": [], "tests": [], "doctor": []}
    for k in keys:
        for g in groups:
            for item in kb.RECOMMENDATIONS[k].get(g, []):
                if item not in groups[g]:
                    groups[g].append(item)
    groups["lifestyle"] += [i for i in kb.GENERAL["lifestyle"] if i not in groups["lifestyle"]]
    critical = [t for t in tests if t.get("critical")]
    if critical:
        groups["doctor"].insert(0, "Some values are far outside the normal range (" + ", ".join(t["name"] for t in critical)
                                + "). Please see a doctor within the next few days.")
    if not groups["doctor"]:
        groups["doctor"].append("No urgent concerns found. Share this report with your doctor at your next routine visit.")
    meta = {"diet": ("Diet", "🥗"), "lifestyle": ("Lifestyle", "🏃"), "tests": ("Follow-up tests", "🧪"),
            "doctor": ("When to see a doctor", "👨‍⚕️")}
    return [{"id": g, "title": meta[g][0], "icon": meta[g][1], "items": items} for g, items in groups.items() if items]


def analyse(tests: list[dict]) -> dict:
    ids = _by_id(tests)
    total = len(tests)
    bad_tests = [t for t in tests if is_bad(t["status"])]
    unknown = [t for t in tests if t["status"] == "UNKNOWN"]
    normal = total - len(bad_tests) - len(unknown)

    categories = []
    for cid, meta in kb.CATEGORIES.items():
        in_cat = [t for t in tests if t["category"] == cid]
        if not in_cat:
            continue
        flagged = [t for t in in_cat if is_bad(t["status"])]
        categories.append({"id": cid, "label": meta["label"], "icon": meta["icon"], "total": len(in_cat),
                           "attention": len(flagged), "status": "attention" if flagged else "ok",
                           "flagged": [t["name"] for t in flagged]})
    categories.sort(key=lambda c: (c["status"] != "attention", -c["attention"]))

    order = {"marked": 0, "moderate": 1, "mild": 2, "": 3}
    findings = []
    cat_rank = {c: i for i, c in enumerate(kb.CATEGORY_ORDER)}
    for t in sorted(bad_tests, key=lambda t: (not t.get("critical"), t["test_id"] in kb.MINOR,
                                              cat_rank.get(t["category"], 99), order.get(t["severity"], 3))):
        findings.append({
            "name": t["name"], "value_text": t["value_text"], "unit": t["unit"], "range": t["range"],
            "status": t["status"], "label": t["label"], "severity": t["severity"], "category": t["category"],
            "what": t["what"], "meaning": _meaning(t), "band": t["band"], "critical": t.get("critical", False),
        })

    patterns = _patterns(ids)
    recs = _recommendations(tests, ids, patterns)
    if not total:
        headline = "No test values could be read from this report."
    elif not bad_tests:
        headline = f"All {normal} tests with a reference range are within normal limits."
    else:
        systems = [c["label"] for c in categories if c["status"] == "attention"]
        headline = (f"{total} tests checked: {normal} normal, {len(bad_tests)} need attention"
                    + (f" (in {', '.join(systems[:4])})" if systems else "") + ".")
    return {
        "headline": headline,
        "counts": {"total": total, "normal": normal, "attention": len(bad_tests), "unknown": len(unknown)},
        "categories": categories, "findings": findings, "patterns": patterns, "recommendations": recs,
        "urgent": any(t.get("critical") for t in tests), "disclaimer": DISCLAIMER,
    }


def summary_text(a: dict) -> str:
    """Readable plain-text version (used for Listen / translation / history)."""
    lines = [a["headline"]]
    if a["findings"]:
        lines.append("")
        lines.append("Key findings:")
        for f in a["findings"]:
            s = f"- {f['name']}: {f['value_text']} {f['unit']}".rstrip() + f" ({f['label'].lower()}"
            s += f"; normal {f['range']})" if f["range"] else ")"
            if f["meaning"]:
                s += f". {f['meaning']}"
            lines.append(s)
    if a["patterns"]:
        lines.append("")
        lines.append("What this means:")
        for p in a["patterns"]:
            lines.append(f"- {p['title']}: {p['text']}")
    if a["recommendations"]:
        lines.append("")
        lines.append("Recommendations:")
        for g in a["recommendations"]:
            lines.append(f"{g['title']}:")
            lines.extend(f"- {i}" for i in g["items"])
    lines.append("")
    lines.append(a["disclaimer"])
    return "\n".join(lines)
