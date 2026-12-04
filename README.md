# MediSaathi: Multilingual Prescription & Medical Report Assistant

A final-year project built on **six Azure AI services**. A user can:

1. **Upload a prescription** (handwritten or printed). MediSaathi reads it, finds the medicines, dose, frequency and duration, and builds a schedule.
2. **Upload a lab report**. It extracts every test with its **normal range** and **status** (HIGH / LOW / NORMAL / ABNORMAL), groups tests by health area, and gives a detailed **summary**: key findings, what the pattern of results means (for example prediabetes, or a thalassaemia-trait pattern), and **recommendations** for diet, lifestyle, follow-up tests and when to see a doctor.
3. **Photograph a medicine strip**. It identifies the medicine and checks that it matches the prescription.
4. **Ask by voice** in Hindi, Tamil, Bengali or one of 8 other Indian languages, and hear the answer spoken back.
5. **Get spoken reminders** at dose times.
6. **Track history**, including lab values across reports (↑ / ↓ trends).

All Azure **keys and endpoints are entered on the Settings dashboard** inside the app. Nothing is hard-coded.

| Azure service | Used for |
|---|---|
| Computer Vision (Image Analysis 4.0 – Read) | OCR of handwritten prescriptions and medicine strips |
| Custom Vision (classification) | Identifying medicines from photos with your trained model |
| Document Intelligence (prebuilt-layout / prebuilt-read / custom) | Tables in lab reports; PDF prescriptions |
| Language (Text Analytics for Health + PII) | Medicine, dosage, frequency and diagnosis extraction; redacting personal data before storage |
| Translator | Explanations and questions in 11 languages |
| Speech (TTS + STT) | Reading results aloud; voice questions |

---

## 1. Run it

You need Python 3.10 or newer.

```bash
cd medisaathi
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
./run.sh                         # Windows: python -m uvicorn app.main:app --reload
```

Open **http://127.0.0.1:8000**, go to **🔑 Azure Settings**, paste each key and endpoint, then click **Save**. The app runs **Test connection** automatically after each save.

Run the tests (they need no Azure keys, because the Azure calls are mocked):

```bash
python -m pytest -q
```

---

## 2. Create the Azure resources (Azure for Students works, and the F0 free tier is enough)

In the [Azure Portal](https://portal.azure.com), create one resource group (e.g. `medisaathi-rg`) in a region such as **Central India** or **East US**. Then create the resources below. For each one, open **Keys and Endpoint** and copy **KEY 1**, the **Endpoint** and the **Location/Region**.

| Resource to create | What to paste in Settings |
|---|---|
| **Computer Vision** | Endpoint + Key |
| **Custom Vision**: *Training* (or *Both*) | Endpoint + Key of the main resource (**not** the one ending in `-Prediction`). Nothing else is needed |
| **Document Intelligence** | Endpoint + Key. Model ID `prebuilt-layout` (or your custom model ID) |
| **Language service** | Endpoint + Key |
| **Translator** | Key + Region. Keep the default global endpoint |
| **Speech service** | Key + Region (e.g. `centralindia`) |

> Tip: You can also set these as environment variables instead of using the dashboard, e.g. `AZURE_LANGUAGE_KEY` or `AZURE_SPEECH_REGION`. The pattern is `AZURE_<SERVICE>_<FIELD>`. This is useful when deploying to Azure App Service.

---

## 3. Train your Custom Vision model (your original contribution)

1. Go to https://www.customvision.ai and sign in. Create a **New Project**: type *Classification*, *Multiclass*, domain *General (compact)* or *Retail*.
2. Take **at least 15–30 photos per medicine** from different angles, with different lighting and backgrounds, showing both the front and back of the strip. Start with 8–10 common medicines.
3. Upload the photos and tag each one with the medicine name in lowercase, e.g. `paracetamol` or `cetirizine`. The names should match the keys in `app/data/medicines.json` so the app can show usage information.
4. Click **Train**, then **Quick Training**. You do **not** need to Publish.
5. In MediSaathi's Settings, paste only the **Endpoint** and **Key** of your Custom Vision resource. The app automatically uses your most recently changed project and its newest trained iteration. **Test connection** shows which project and tags it found. If you retrain later, the new iteration is picked up within 5 minutes, or straight away when you click Test connection.
6. Record the **Precision / Recall / AP** from the Performance tab for your project report.

> Note: Microsoft has announced the retirement of Custom Vision. If it is not available on your subscription, you can train a model in **Azure Machine Learning** or Azure AI Foundry instead. Only `custom_vision_classify()` in `app/azure_clients.py` would need to change.

### Optional: a custom Document Intelligence model
If your hospital's lab reports use a fixed format, label 5 or more samples in **Document Intelligence Studio** and train a *custom extraction model*. Then put its model ID in Settings. Its fields will appear under "Extracted fields" on the Lab Report page.

---

## 4. Project structure

```
medisaathi/
├── app/
│   ├── main.py            # FastAPI routes (API + serves the UI)
│   ├── config.py          # Settings dashboard storage (keys masked, file chmod 600)
│   ├── azure_clients.py   # REST calls to the 6 Azure services + "Test connection"
│   ├── medical.py         # Frequency → reminder times, prescription parsing, Q&A
│   ├── lab_analysis.py    # Lab report: word-position table parser, ranges, status, summary & recommendations
│   ├── lab_knowledge.py   # ~85 lab tests: meaning, clinical bands, standard ranges, advice
│   ├── db.py              # SQLite: prescriptions, reports, trends
│   └── data/medicines.json# Medicine usage info (extend this)
├── static/                # Dashboard UI (HTML/CSS/vanilla JS, no build step)
├── samples/             # Fictional test documents: prescription.(pdf|png), mri_report.(pdf|png)
├── tests/test_app.py      # 36 tests, Azure calls mocked
└── data/                  # Created at runtime: config.json (your keys) + medisaathi.db  ← git-ignored
```

### Data flow
```
Prescription photo ─► Computer Vision Read ─► Language: Text Analytics for Health ─► schedule (1-0-1, BD, TDS…)
                                                   │                                    ├─► Translator ─► Speech (TTS)
                                                   └─► Language: PII redaction ─► SQLite └─► Reminders
Lab report PDF ─► Document Intelligence (word positions) ─► column parser (Test | Value | Unit | Range)
                 ─► range + status ─► knowledge base ─► findings, patterns, recommendations ─► Translator ─► Speech
Medicine photo ─► Custom Vision ─(low confidence)─► Computer Vision OCR ─► match with prescription
Voice question ─► Speech (STT) ─► Translator → en ─► answer from saved data ─► Translator ─► Speech (TTS)
```

---

## 5. Security notes
- Keys are stored only in `data/config.json` on your machine (file mode 600). The browser only ever sees a masked value like `••••••••3f9a`. **Never commit the `data/` folder.** It is already in `.gitignore`.
- Before the prescription text is saved, Language PII detection (PHI domain) redacts names, dates and phone numbers.
- The server binds to `127.0.0.1` and has no login. If you deploy it publicly, add authentication (e.g. App Service *Easy Auth*) and put the keys in **App Settings** or **Key Vault** instead of the dashboard.

## 6. Ideas to extend (for extra marks)
- Use Azure OpenAI for free-form Q&A, grounded on the extracted data
- Send SMS or WhatsApp reminders with Azure Communication Services
- Build a mobile app (Flutter or React Native) that calls the same API
- Evaluate the system: OCR character error rate on 50 prescriptions, entity F1 against labels you annotate by hand, and Custom Vision precision and recall

> **Disclaimer:** MediSaathi helps users understand their documents. It is not a diagnostic tool.
