// MediSaathi frontend - plain JavaScript, no build step.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const isBad = (s) => s === "HIGH" || s === "LOW" || s === "ABNORMAL";

const state = { lang: localStorage.getItem("lang") || "en", config: {} };

function toast(msg, ms = 3500) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.remove("show"), ms);
}

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  const isJson = (res.headers.get("content-type") || "").includes("json");
  const body = isJson ? await res.json() : await res.blob();
  if (!res.ok) throw new Error((isJson && body.detail) ? (typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail)) : `Error ${res.status}`);
  return body;
}
const jsonOpts = (method, data) => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });

function busy(btn, on, label) {
  if (on) { btn.dataset.label = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span>${label || "Working…"}`; btn.disabled = true; }
  else { btn.innerHTML = btn.dataset.label; btn.disabled = false; }
}

// ---------------- navigation ----------------
const titles = { dashboard: "Dashboard", settings: "Azure Settings – Keys & Endpoints", prescription: "Prescription Reader",
  report: "Lab Report Explainer", scan: "Medicine Scanner", ask: "Ask MediSaathi", reminders: "Medicine Reminders", history: "History & Trends" };

const subtitles = { dashboard: "Your health at a glance", settings: "Paste the key and endpoint of each Azure resource",
  prescription: "Computer Vision OCR + Text Analytics for Health", report: "Document Intelligence + range check",
  scan: "Custom Vision + OCR", ask: "Speech + Translator, in your language", reminders: "Built from your latest prescription",
  history: "Saved prescriptions, reports and trends" };

function show(page) {
  if (!titles[page]) page = "dashboard";
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === `page-${page}`));
  $$(".sidebar nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === page));
  $("#page-title").textContent = titles[page];
  $("#page-sub").textContent = subtitles[page];
  ({ dashboard: loadDashboard, settings: loadSettings, reminders: loadReminders, history: loadHistory }[page] || (() => {}))();
}
window.addEventListener("hashchange", () => show(location.hash.slice(1)));

// ---------------- language ----------------
async function initLanguages() {
  const langs = await api("/api/languages");
  const sel = $("#lang");
  sel.innerHTML = Object.entries(langs).map(([k, v]) => `<option value="${k}">${esc(v.name)}</option>`).join("");
  sel.value = state.lang;
  sel.onchange = () => { state.lang = sel.value; localStorage.setItem("lang", sel.value); toast("Language changed. New results will use it."); };
}

// ---------------- speech output ----------------
let audioEl;
async function speak(text, btn) {
  if (btn) busy(btn, true, "Loading…");
  try {
    const blob = await api("/api/tts", jsonOpts("POST", { text, lang: state.lang }));
    if (audioEl) audioEl.pause();
    audioEl = new Audio(URL.createObjectURL(blob));
    await audioEl.play();
  } catch (e) { toast(e.message, 6000); }
  finally { if (btn) busy(btn, false); }
}
const speakBtn = (text) => `<button class="secondary small speak" data-text="${esc(text)}">🔊 Listen</button>`;
document.addEventListener("click", (e) => {
  const b = e.target.closest(".speak");
  if (b) speak(b.dataset.text, b);
});

// ---------------- dashboard ----------------
async function loadDashboard() {
  const [cfg, rem, hist] = await Promise.all([api("/api/config"), api("/api/reminders"), api("/api/history")]);
  state.config = cfg;
  $("#status-grid").innerHTML = Object.entries(cfg).map(([k, s]) => `
    <div class="card">
      <div class="card-head">
        <h4>${esc(s.label)}</h4>
        <span class="status ${s.configured ? "ok" : "off"}">${s.configured ? "Configured" : "Not set"}</span>
      </div>
      <p class="desc">${esc(s.purpose)}</p>
    </div>`).join("");
  const configured = Object.values(cfg).filter((s) => s.configured).length;
  const lastRep = hist.reports[0];
  const abnormal = lastRep ? lastRep.tests.filter((t) => isBad(t.status)).length : 0;
  const next = nextDose(rem.schedule);
  $("#summary-grid").innerHTML = `
    <a class="card stat-card" href="#settings"><span class="stat-icon">🔑</span><div class="stat">${configured}/6</div><div class="stat-label">Azure services configured</div></a>
    <a class="card stat-card" href="#reminders"><span class="stat-icon">⏰</span><div class="stat">${next ? next.time : "–"}</div><div class="stat-label">${next ? "Next dose: " + esc(next.medicines.map((m) => m.name).join(", ")) : "No reminders yet"}</div></a>
    <a class="card stat-card" href="#history"><span class="stat-icon">📁</span><div class="stat">${hist.prescriptions.length} / ${hist.reports.length}</div><div class="stat-label">Prescriptions / reports saved</div></a>
    <a class="card stat-card" href="#report"><span class="stat-icon">🧪</span><div class="stat ${lastRep ? (abnormal ? "bad" : "good") : ""}">${lastRep ? abnormal : "–"}</div><div class="stat-label">Abnormal values in latest report</div></a>`;
}

// ---------------- settings (keys & endpoints) ----------------
async function loadSettings() {
  const cfg = await api("/api/config");
  state.config = cfg;
  $("#settings-list").innerHTML = Object.entries(cfg).map(([svc, s]) => `
    <form class="card svc" data-svc="${svc}" autocomplete="off">
      <div class="card-head">
        <h3>${esc(s.label)}</h3>
        <span class="status ${s.configured ? "ok" : "off"}">${s.configured ? "Configured" : "Not set"}</span>
      </div>
      <p class="desc">${esc(s.purpose)}</p>
      <div class="fields">
      ${Object.entries(s.fields).map(([f, spec]) => {
        const locked = s.env_locked.includes(f);
        return `<label class="field">${esc(spec.label)}${locked ? " (set by environment variable)" : ""}
          <input name="${f}" type="${spec.secret ? "password" : "text"}" ${locked ? "disabled" : ""}
            placeholder="${esc(spec.secret ? (s.values[f] || "Paste key") : (spec.placeholder || ""))}"
            value="${spec.secret ? "" : esc(s.values[f])}">
        </label>`;
      }).join("")}
      </div>
      <div class="btn-row">
        <button type="submit">Save</button>
        <button type="button" class="secondary test">Test connection</button>
        <button type="button" class="danger clear">Clear</button>
      </div>
      <div class="test-msg"></div>
    </form>`).join("");

  $$("form.svc").forEach((form) => {
    const svc = form.dataset.svc;
    const msg = $(".test-msg", form);
    form.onsubmit = async (e) => {
      e.preventDefault();
      const values = {};
      $$("input:not([disabled])", form).forEach((i) => { values[i.name] = i.value; });
      const btn = $("button[type=submit]", form);
      busy(btn, true, "Saving…");
      try {
        await api(`/api/config/${svc}`, jsonOpts("PUT", { values }));
        toast(`${state.config[svc].label} saved`);
        await loadSettings();
        const again = $(`form.svc[data-svc="${svc}"]`);
        if (again) $(".test", again).click();   // auto-test after saving
      } catch (err) { msg.className = "test-msg bad"; msg.textContent = err.message; busy(btn, false); }
    };
    $(".test", form).onclick = async (e) => {
      busy(e.target, true, "Testing…");
      msg.className = "test-msg"; msg.textContent = "";
      try {
        const r = await api(`/api/config/${svc}/test`, { method: "POST" });
        msg.className = `test-msg ${r.ok ? "ok" : "bad"}`;
        msg.textContent = (r.ok ? "✅ " : "❌ ") + r.message;
      } catch (err) { msg.className = "test-msg bad"; msg.textContent = "❌ " + err.message; }
      finally { busy(e.target, false); }
    };
    $(".clear", form).onclick = async () => {
      if (!confirm(`Remove saved settings for ${state.config[svc].label}?`)) return;
      await api(`/api/config/${svc}`, { method: "DELETE" });
      toast("Cleared"); loadSettings();
    };
  });
}

// ---------------- upload forms ----------------
$$(".dropzone").forEach((dz) => {
  const input = $("input", dz), label = $(".dz-file", dz);
  input.addEventListener("change", () => {
    label.textContent = input.files[0] ? "✓ " + input.files[0].name : "";
    dz.classList.toggle("has-file", !!input.files[0]);
  });
  ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, () => dz.classList.add("drag")));
  ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, () => dz.classList.remove("drag")));
});
$$("form.upload").forEach((form) => {
  form.onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(form);
    fd.append("lang", state.lang);
    const btn = $("button", form);
    const out = form.nextElementSibling;
    busy(btn, true, "Analysing with Azure AI…");
    out.innerHTML = "";
    try {
      const data = await api(form.dataset.endpoint, { method: "POST", body: fd });
      out.innerHTML = renderers[form.dataset.render](data);
    } catch (err) {
      out.innerHTML = `<div class="warn">${esc(err.message)}${/not configured/.test(err.message) ? ' – <a href="#settings">open Settings</a>' : ""}</div>`;
    } finally { busy(btn, false); }
  };
});

const warnings = (w) => (w || []).map((x) => `<div class="warn">⚠️ ${esc(x)}</div>`).join("");

const renderers = {
  renderPrescription(d) {
    const rows = d.medicines.map((m) => `<tr>
      <td><strong>${esc(m.name)}</strong>${m.normalized && m.normalized.toLowerCase() !== m.name.toLowerCase() ? `<br><span class="muted">${esc(m.normalized)}</span>` : ""}</td>
      <td>${esc(m.dosage || "–")}</td><td>${esc(m.schedule_label)}</td>
      <td>${esc(m.times.join(", ") || "–")}</td><td>${esc(m.duration || "–")}</td></tr>`).join("");
    return `${warnings(d.warnings)}
      <div class="card"><div class="card-head"><h3>Explanation</h3>${speakBtn(d.explanation)}</div>
        <div class="explain">${esc(d.explanation)}</div></div>
      <div class="card"><div class="card-head"><h3>Medicines &amp; schedule</h3></div>
        ${d.medicines.length ? `<div class="table-wrap"><table><tr><th>Medicine</th><th>Dose</th><th>How often</th><th>Reminder times</th><th>Duration</th></tr>${rows}</table></div>
        <div class="result-actions"><a class="btn secondary" href="#reminders">View reminders →</a></div>` : '<p class="muted">No medicines detected.</p>'}
      </div>
      <div class="card"><details><summary>How Azure read this (OCR by ${esc(d.ocr_by)} + Text Analytics for Health)</summary>
        <h4>Recognised text</h4><pre>${esc(d.ocr_text)}</pre>
        <h4>Health entities</h4><div class="chips">${d.entities.map((e) => `<span title="${e.confidence}">${esc(e.text)} · ${esc(e.category)}</span>`).join("")}</div>
      </details></div>`;
  },

  renderReport(d) {
    const a = d.analysis;
    const fields = d.fields.length ? `<div class="card"><h3>Extracted fields (custom model)</h3><table>
      ${d.fields.map((f) => `<tr><td>${esc(f.name)}</td><td>${esc(f.value)}</td><td class="muted">${f.confidence}</td></tr>`).join("")}</table></div>` : "";
    if (!a || !d.tests.length) {
      return `${warnings(d.warnings)}<div class="card"><h3>No test values found</h3>
        <p class="muted">Document Intelligence could not find a results table in this file. Try a clearer scan or the original PDF.</p></div>${fields}`;
    }
    const c = a.counts;
    const statusText = { HIGH: "High", LOW: "Low", NORMAL: "Normal", ABNORMAL: "Abnormal", UNKNOWN: "No range" };
    const flag = (s) => `<span class="flag ${s}">${statusText[s] || s}</span>`;
    const unit = (u) => (u ? ` <span class="unit">${esc(u)}</span>` : "");

    const head = `<div class="card report-head">
      <div class="card-head"><h3>📋 Report summary</h3>${speakBtn(d.summary)}</div>
      <p class="headline">${esc(a.headline)}</p>
      <div class="chips">
        <span class="chip">🧪 ${c.total} tests</span>
        <span class="chip ok">✅ ${c.normal} normal</span>
        <span class="chip bad">⚠️ ${c.attention} need attention</span>
        ${c.unknown ? `<span class="chip">❔ ${c.unknown} without a range</span>` : ""}
      </div></div>`;
    const urgent = a.urgent ? `<div class="urgent">🚨 One or more values are far outside the normal range. Please contact your doctor soon.</div>` : "";

    const cats = `<div class="card"><h3>Health areas</h3><div class="cat-grid">
      ${a.categories.map((k) => `<div class="cat ${k.status}" title="${esc(k.flagged.join(", "))}">
        <span class="cat-icon">${k.icon}</span><div><strong>${esc(k.label)}</strong>
        <span class="muted">${k.attention ? `${k.attention} of ${k.total} need attention` : `All ${k.total} normal`}</span></div></div>`).join("")}
      </div></div>`;

    const findings = a.findings.length ? `<div class="card"><h3>🔎 Key findings</h3><div class="findings">
      ${a.findings.map((f) => `<div class="finding ${f.status} ${f.critical ? "critical" : ""}">
        <div class="finding-top"><strong>${esc(f.name)}</strong><span class="badge ${f.status}">${esc(f.label)}</span></div>
        <div class="finding-vals"><div><span class="muted">Your value</span><b>${esc(f.value_text)}${unit(f.unit)}</b></div>
          <div><span class="muted">Normal range</span><b>${esc(f.range || "–")}</b></div></div>
        ${f.what ? `<p class="muted small">${esc(f.what)}</p>` : ""}
        ${f.meaning ? `<p>${esc(f.meaning)}</p>` : ""}</div>`).join("")}
      </div></div>` : `<div class="card"><h3>🔎 Key findings</h3><p>All values with a reference range are normal. 🎉</p></div>`;

    const patterns = a.patterns.length ? `<div class="card"><h3>💡 What this means</h3><div class="patterns">
      ${a.patterns.map((p) => `<div class="pattern"><strong>${esc(p.title)}</strong><p>${esc(p.text)}</p></div>`).join("")}
      </div></div>` : "";

    const recs = a.recommendations.length ? `<div class="card"><h3>✅ Recommendations</h3><div class="recs">
      ${a.recommendations.map((g) => `<div class="rec rec-${g.id}"><h4>${g.icon} ${esc(g.title)}</h4>
        <ul>${g.items.map((i) => `<li>${esc(i)}</li>`).join("")}</ul></div>`).join("")}
      </div></div>` : "";

    const groups = a.categories.map((k) => {
      const rows = d.tests.filter((t) => t.category === k.id).map((t) => `<tr class="${t.status}">
        <td>${t.what ? `<details><summary>${esc(t.name)}</summary><span class="muted small">${esc(t.what)}</span></details>` : esc(t.name)}</td>
        <td class="num" data-label="Your value"><strong>${esc(t.value_text)}</strong>${unit(t.unit)}</td>
        <td class="num" data-label="Normal range">${esc(t.range || "–")}${t.range_source === "standard" ? ` <span class="std" title="The report did not print a range, so a standard adult range is used">std</span>` : ""}</td>
        <td data-label="Status">${flag(t.status)}${isBad(t.status) && t.label && t.label.toLowerCase() !== statusText[t.status].toLowerCase() ? `<div class="muted small">${esc(t.label)}</div>` : ""}</td></tr>`).join("");
      return `<tr class="group"><td colspan="4">${k.icon} ${esc(k.label)} <span class="muted">· ${k.total} tests</span></td></tr>${rows}`;
    }).join("");
    const table = `<div class="card"><div class="card-head"><h3>All test results</h3>
        <span class="status ${d.abnormal_count ? "off" : "ok"}">${d.abnormal_count} need attention</span></div>
      <div class="table-wrap"><table class="results"><thead><tr><th>Test</th><th class="num">Your value</th><th class="num">Normal range</th><th>Status</th></tr></thead>
      <tbody>${groups}</tbody></table></div>
      <p class="muted small">"std" = the report did not print a range, so a standard adult range was used. Click a test name to see what it measures.</p></div>`;

    return `${warnings(d.warnings)}${urgent}${head}${cats}${findings}${patterns}${recs}${table}${fields}
      <p class="disclaimer">ℹ️ ${esc(a.disclaimer)}</p>`;
  },

  renderScan(d) {
    const preds = d.predictions.length ? `<details><summary>Custom Vision predictions</summary><table>
      ${d.predictions.slice(0, 5).map((p) => `<tr><td>${esc(p.tag)}</td><td>${(p.probability * 100).toFixed(1)}%</td></tr>`).join("")}</table></details>` : "";
    const ocr = d.ocr_text ? `<details><summary>Text read from the strip</summary><pre>${esc(d.ocr_text)}</pre></details>` : "";
    if (!d.identified) return `${warnings(d.warnings)}<div class="card"><h3>Not identified</h3><p>${esc(d.message)}</p>${preds}${ocr}</div>`;
    return `${warnings(d.warnings)}<div class="card">
      <div class="card-head"><h3>💊 ${esc(d.identified)}</h3>${speakBtn(d.message)}</div>
      <p class="muted">Identified by: ${esc(d.method)}</p>
      <div class="explain">${esc(d.message)}</div>${preds}${ocr}</div>`;
  },
};

// ---------------- ask (text + voice) ----------------
function addBubble(text, me, sub) {
  const b = document.createElement("div");
  b.className = "bubble" + (me ? " me" : "");
  b.innerHTML = esc(text) + (sub ? `<small>${esc(sub)}</small>` : "") + (me ? "" : `<div class="bubble-actions">${speakBtn(text)}</div>`);
  $("#chat").appendChild(b);
  b.scrollIntoView({ behavior: "smooth" });
}

async function ask(question, autoSpeak) {
  if (!question.trim()) return;
  addBubble(question, true);
  $("#ask-input").value = "";
  const btn = $("#ask-send");
  busy(btn, true, "…");
  try {
    const r = await api("/api/ask", jsonOpts("POST", { question, lang: state.lang }));
    addBubble(r.answer, false, state.lang !== "en" ? `English: ${r.answer_en}` : "");
    if (autoSpeak) speak(r.answer);
  } catch (e) { addBubble("⚠️ " + e.message, false); }
  finally { busy(btn, false); }
}
$("#ask-send").onclick = () => ask($("#ask-input").value);
$("#ask-input").addEventListener("keydown", (e) => { if (e.key === "Enter") ask(e.target.value); });

// Microphone -> 16 kHz mono WAV (format required by Azure short-audio STT)
const rec = { ctx: null, stream: null, node: null, chunks: [], rate: 48000 };
async function startRecording() {
  rec.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  rec.ctx = new (window.AudioContext || window.webkitAudioContext)();
  rec.rate = rec.ctx.sampleRate;
  const src = rec.ctx.createMediaStreamSource(rec.stream);
  rec.node = rec.ctx.createScriptProcessor(4096, 1, 1);
  rec.chunks = [];
  rec.node.onaudioprocess = (e) => rec.chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  src.connect(rec.node); rec.node.connect(rec.ctx.destination);
}
function stopRecording() {
  rec.node.disconnect(); rec.stream.getTracks().forEach((t) => t.stop()); rec.ctx.close();
  const len = rec.chunks.reduce((a, c) => a + c.length, 0);
  const all = new Float32Array(len); let off = 0;
  rec.chunks.forEach((c) => { all.set(c, off); off += c.length; });
  const ratio = rec.rate / 16000, outLen = Math.floor(len / ratio);
  const pcm = new Int16Array(outLen);
  for (let i = 0; i < outLen; i++) {
    const s = Math.max(-1, Math.min(1, all[Math.floor(i * ratio)]));
    pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
  }
  const buf = new ArrayBuffer(44 + pcm.length * 2), v = new DataView(buf);
  const w = (o, s) => [...s].forEach((ch, i) => v.setUint8(o + i, ch.charCodeAt(0)));
  w(0, "RIFF"); v.setUint32(4, 36 + pcm.length * 2, true); w(8, "WAVE"); w(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, 16000, true);
  v.setUint32(28, 32000, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, "data");
  v.setUint32(40, pcm.length * 2, true);
  new Int16Array(buf, 44).set(pcm);
  return new Blob([buf], { type: "audio/wav" });
}
const mic = $("#ask-mic");
mic.onclick = async () => {
  const status = $("#ask-status");
  if (!mic.classList.contains("recording")) {
    try { await startRecording(); } catch (e) { toast("Microphone not available: " + e.message); return; }
    mic.classList.add("recording"); mic.textContent = "⏹ Stop"; status.textContent = "Listening… click Stop when done (max 60 s).";
    return;
  }
  mic.classList.remove("recording"); mic.textContent = "🎤 Speak";
  const wav = stopRecording();
  status.textContent = "Recognising speech…";
  const fd = new FormData(); fd.append("file", wav, "question.wav"); fd.append("lang", state.lang);
  try {
    const r = await api("/api/stt", { method: "POST", body: fd });
    status.textContent = "";
    await ask(r.text, true);
  } catch (e) { status.textContent = "⚠️ " + e.message; }
};

// ---------------- reminders ----------------
function nextDose(schedule) {
  const now = new Date(), hm = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
  return schedule.find((s) => s.time >= hm) || schedule[0];
}
async function loadReminders() {
  const r = await api("/api/reminders");
  state.schedule = r.schedule;
  const el = $("#schedule");
  if (!r.schedule.length && !(r.as_needed || []).length) {
    el.innerHTML = '<div class="empty">No schedule yet.<br><a href="#prescription">Upload a prescription</a> to create one.</div>'; return;
  }
  const now = new Date(), hm = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
  const next = nextDose(r.schedule);
  el.innerHTML = r.schedule.map((s) => `<div class="slot ${s.time < hm ? "past" : ""} ${s === next ? "next" : ""}">
      <div class="time">${s.time}</div>
      <div class="slot-meds">${s.medicines.map((m) => `<span class="med-pill"><strong>${esc(m.name)}</strong> ${esc(m.dosage)}</span>`).join("")}</div></div>`).join("")
    + ((r.as_needed || []).length ? `<p class="muted">Take only when needed / as directed: ${esc(r.as_needed.join(", "))}</p>` : "")
    + `<p class="muted small">From prescription saved on ${esc(r.created_at.replace("T", " ").slice(0, 16))}</p>`;
}
$("#enable-notify").onclick = async () => {
  if (!("Notification" in window)) return toast("Notifications not supported in this browser");
  const p = await Notification.requestPermission();
  toast(p === "granted" ? "Notifications enabled" : "Notifications blocked");
};
// Check every 20 s whether a dose is due right now.
async function reminderTick() {
  try {
    if (!state.schedule) state.schedule = (await api("/api/reminders")).schedule;
    const now = new Date(), hm = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
    const key = `fired-${now.toDateString()}-${hm}`;
    const due = state.schedule.find((s) => s.time === hm);
    if (due && !localStorage.getItem(key)) {
      localStorage.setItem(key, "1");
      const msgEn = `It is time to take your medicine: ${due.medicines.map((m) => `${m.name} ${m.dosage}`.trim()).join(", ")}.`;
      let msg = msgEn;
      if (state.lang !== "en") { try { msg = (await api("/api/translate", jsonOpts("POST", { text: msgEn, to: state.lang }))).text; } catch {} }
      if ("Notification" in window && Notification.permission === "granted") new Notification("MediSaathi reminder", { body: msg });
      toast("⏰ " + msg, 15000);
      speak(msg);
    }
  } catch {}
}
setInterval(reminderTick, 20000);

// ---------------- history ----------------
async function loadHistory() {
  const h = await api("/api/history");
  const trendRows = Object.entries(h.trends).map(([name, pts]) => {
    const last = pts[pts.length - 1], prev = pts[pts.length - 2];
    const dir = !prev ? "" : last.value > prev.value ? "up" : last.value < prev.value ? "down" : "";
    const arrow = !prev ? "–" : dir === "up" ? "↑" : dir === "down" ? "↓" : "→";
    const diff = prev ? ` ${(last.value - prev.value > 0 ? "+" : "")}${(last.value - prev.value).toFixed(2)}` : "";
    return `<tr><td><strong>${esc(name)}</strong></td>
      <td>${pts.map((p) => `<span class="flag mini ${p.status}" title="${esc(p.date)}">${p.value}</span>`).join("")}</td>
      <td class="num"><span class="trend ${isBad(last.status) ? "bad" : last.status === "NORMAL" ? "good" : ""}">${arrow}${diff}</span></td><td>${esc(last.unit)}</td></tr>`;
  }).join("");
  const fmt = (d) => esc(d.replace("T", " ").slice(0, 16));
  const empty = (msg, link, label) => `<div class="empty">${msg}<br><a href="${link}">${label}</a></div>`;
  $("#history").innerHTML = `
    <div class="card"><div class="card-head"><div><h3>Lab values over time</h3>
      <p class="desc">Each badge is one report, oldest → newest. The arrow shows the change since the previous report.</p></div></div>
      ${trendRows ? `<div class="table-wrap"><table><tr><th>Test</th><th>Values</th><th class="num">Change</th><th>Unit</th></tr>${trendRows}</table></div>`
        : empty("No reports yet.", "#report", "Upload a lab report")}</div>
    <div class="grid cols-2">
    <div class="card"><div class="card-head"><h3>Prescriptions</h3><span class="status off">${h.prescriptions.length}</span></div>
      ${h.prescriptions.length ? `<div class="table-wrap"><table><tr><th>Date</th><th>Medicines</th><th></th></tr>
      ${h.prescriptions.map((p) => `<tr><td class="date">${fmt(p.created_at)}</td><td>${esc(p.medicines.map((m) => m.name).join(", ") || "–")}
        ${p.diagnoses.length ? `<div class="muted small">${esc(p.diagnoses.join(", "))}</div>` : ""}</td>
        <td class="actions"><button class="danger small del" data-kind="prescription" data-id="${p.id}">Delete</button></td></tr>`).join("")}</table></div>`
        : empty("None yet.", "#prescription", "Upload a prescription")}</div>
    <div class="card"><div class="card-head"><h3>Lab reports</h3><span class="status off">${h.reports.length}</span></div>
      ${h.reports.length ? `<div class="table-wrap"><table><tr><th>Date</th><th>Report</th><th></th></tr>
      ${h.reports.map((r) => {
        const bad = r.tests.filter((t) => isBad(t.status)).map((t) => t.name);
        return `<tr><td class="date">${fmt(r.created_at)}</td><td>${esc(r.filename)}
        <div class="small ${bad.length ? "" : "muted"}" style="${bad.length ? "color:var(--bad)" : ""}">${r.tests.length} tests · ${bad.length ? esc(bad.join(", ")) : "all normal"}</div></td>
        <td class="actions"><button class="danger small del" data-kind="report" data-id="${r.id}">Delete</button></td></tr>`;
      }).join("")}</table></div>`
        : empty("None yet.", "#report", "Upload a lab report")}</div>
    </div>`;
  $$(".del", $("#history")).forEach((b) => (b.onclick = async () => {
    if (!confirm("Delete this item?")) return;
    await api(`/api/history/${b.dataset.kind}/${b.dataset.id}`, { method: "DELETE" });
    state.schedule = null; loadHistory();
  }));
}

// ---------------- boot ----------------
initLanguages().then(() => show(location.hash.slice(1) || "dashboard"));
