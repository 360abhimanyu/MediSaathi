"""Storage for Azure keys/endpoints entered on the Settings dashboard.

Settings are saved to data/config.json (git-ignored). Keys are never sent back
to the browser in full - only a masked preview such as "••••••••3f9a".
Environment variables (see ENV_OVERRIDES) take priority when set, which is
handy for deployment to Azure App Service.
"""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path

DATA_DIR = Path(os.environ.get("MEDISAATHI_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
CONFIG_PATH = DATA_DIR / "config.json"

# Field definitions drive both validation and the Settings UI.
SERVICES: dict[str, dict] = {
    "computer_vision": {
        "label": "Computer Vision",
        "purpose": "Reads handwritten prescriptions and text on medicine strips (OCR).",
        "fields": {
            "endpoint": {"label": "Endpoint", "placeholder": "https://<name>.cognitiveservices.azure.com/"},
            "key": {"label": "Key", "secret": True},
        },
    },
    "custom_vision": {
        "label": "Custom Vision",
        "purpose": "Identifies a medicine from a photo. Your project and latest trained model are found automatically.",
        "fields": {
            "endpoint": {"label": "Endpoint", "placeholder": "https://<name>.cognitiveservices.azure.com/"},
            "key": {"label": "Key", "secret": True},
        },
    },
    "document_intelligence": {
        "label": "Document Intelligence",
        "purpose": "Extracts tables and values from lab reports (and reads PDF prescriptions).",
        "fields": {
            "endpoint": {"label": "Endpoint", "placeholder": "https://<name>.cognitiveservices.azure.com/"},
            "key": {"label": "Key", "secret": True},
            "model_id": {"label": "Model ID", "placeholder": "prebuilt-layout", "default": "prebuilt-layout"},
        },
    },
    "language": {
        "label": "Language",
        "purpose": "Text Analytics for Health (medicines, dosage, frequency) and PII redaction.",
        "fields": {
            "endpoint": {"label": "Endpoint", "placeholder": "https://<name>.cognitiveservices.azure.com/"},
            "key": {"label": "Key", "secret": True},
        },
    },
    "translator": {
        "label": "Translator",
        "purpose": "Translates explanations and questions to/from regional languages.",
        "fields": {
            "endpoint": {
                "label": "Endpoint",
                "placeholder": "https://api.cognitive.microsofttranslator.com",
                "default": "https://api.cognitive.microsofttranslator.com",
            },
            "key": {"label": "Key", "secret": True},
            "region": {"label": "Region / Location", "placeholder": "e.g. centralindia"},
        },
    },
    "speech": {
        "label": "Speech",
        "purpose": "Reads explanations aloud and understands voice questions.",
        "fields": {
            "key": {"label": "Key", "secret": True},
            "region": {"label": "Region / Location", "placeholder": "e.g. centralindia"},
        },
    },
}

# Optional env-var overrides, e.g. AZURE_LANGUAGE_KEY, AZURE_SPEECH_REGION
ENV_OVERRIDES = {
    (svc, field): f"AZURE_{svc.upper()}_{field.upper()}"
    for svc, spec in SERVICES.items()
    for field in spec["fields"]
}

# Which fields must be filled for a service to count as "configured".
REQUIRED = {
    "computer_vision": ["endpoint", "key"],
    "custom_vision": ["endpoint", "key"],
    "document_intelligence": ["endpoint", "key"],
    "language": ["endpoint", "key"],
    "translator": ["endpoint", "key"],
    "speech": ["key", "region"],
}

_lock = threading.Lock()


def _defaults() -> dict:
    return {
        svc: {f: spec_f.get("default", "") for f, spec_f in spec["fields"].items()}
        for svc, spec in SERVICES.items()
    }


def _read_file() -> dict:
    cfg = _defaults()
    if CONFIG_PATH.exists():
        try:
            saved = json.loads(CONFIG_PATH.read_text())
        except (json.JSONDecodeError, OSError):
            saved = {}
        for svc, fields in cfg.items():
            for f in fields:
                val = (saved.get(svc) or {}).get(f)
                if isinstance(val, str) and val.strip():
                    fields[f] = val.strip()
    return cfg


def load() -> dict:
    """Full config including secrets - for server-side use only."""
    with _lock:
        cfg = _read_file()
    for (svc, f), env in ENV_OVERRIDES.items():
        if os.environ.get(env):
            cfg[svc][f] = os.environ[env].strip()
    return cfg


def get(service: str) -> dict:
    return load()[service]


def is_configured(service: str, cfg: dict | None = None) -> bool:
    s = (cfg or load())[service]
    return all(s.get(f) for f in REQUIRED[service])


def mask(secret: str) -> str:
    if not secret:
        return ""
    return "••••••••" + secret[-4:] if len(secret) > 4 else "••••"


def public_view() -> dict:
    """Config safe to send to the browser (keys masked)."""
    cfg = load()
    out = {}
    for svc, spec in SERVICES.items():
        values = {}
        for f, fspec in spec["fields"].items():
            v = cfg[svc][f]
            values[f] = mask(v) if fspec.get("secret") else v
        out[svc] = {
            "label": spec["label"],
            "purpose": spec["purpose"],
            "fields": spec["fields"],
            "values": values,
            "configured": is_configured(svc, cfg),
            "env_locked": [f for f in spec["fields"] if os.environ.get(ENV_OVERRIDES[(svc, f)])],
        }
    return out


def save(service: str, values: dict) -> None:
    """Update one service. Blank or masked secret values keep the stored key."""
    if service not in SERVICES:
        raise KeyError(service)
    fields = SERVICES[service]["fields"]
    with _lock:
        cfg = _read_file()
        for f, fspec in fields.items():
            if f not in values:
                continue
            v = (values[f] or "").strip()
            if fspec.get("secret") and (not v or v.startswith("••••")):
                continue  # unchanged
            cfg[service][f] = v
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2))
        os.chmod(tmp, 0o600)
        tmp.replace(CONFIG_PATH)


def clear(service: str) -> None:
    with _lock:
        cfg = _read_file()
        cfg[service] = copy.deepcopy(_defaults()[service])
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2))
