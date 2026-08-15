const STORE_KEY = "ankit_rag_sites_v1";
const state = { sites: [], site: null, tab: "facts", health: null };

const $ = (id) => document.getElementById(id);

function uid() {
  return Math.random().toString(36).slice(2, 10);
}

function loadStore() {
  try {
    return JSON.parse(localStorage.getItem(STORE_KEY) || "[]").map(RAG.hydrate);
  } catch {
    return [];
  }
}
function saveStore() {
  localStorage.setItem(STORE_KEY, JSON.stringify(state.sites));
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}

function escapeHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[c]));
}

function selectedId() {
  return state.site ? state.site.id : null;
}

function upsertSite(site) {
  const idx = state.sites.findIndex((s) => s.id === site.id);
  if (idx >= 0) state.sites[idx] = site;
  else state.sites.unshift(site);
  saveStore();
}

async function loadHealth() {
  const pill = $("gwPill");
  try {
    state.health = await api("/api/health");
    const g = state.health.gateway || {};
    const host = state.health.host === "netlify" ? "Netlify" : "local";
    if (g.llm_enabled) {
      pill.textContent = `${host} · Grok on`;
      pill.className = "pill ok";
    } else {
      pill.textContent = `${host} · extractive · optional XAI_API_KEY`;
      pill.className = "pill warn";
    }
  } catch {
    state.health = { host: "static", gateway: { llm_enabled: false } };
    pill.textContent = "browser only · demo works, crawl needs Netlify";
    pill.className = "pill warn";
  }
}

function renderSites() {
  const box = $("sites");
  if (!state.sites.length) {
    box.innerHTML = '<div class="empty">No sites yet. Load the demo or crawl a URL.</div>';
    return;
  }
  box.innerHTML = state.sites
    .map(
      (s) => `
    <div class="site ${selectedId() === s.id ? "active" : ""}" data-id="${s.id}">
      <strong>${escapeHtml(s.name)}</strong>
      <div class="meta">${escapeHtml(s.url)}</div>
      <div class="meta"><span class="status-${s.status}">${s.status}</span> · ${(s.pages || []).length} pages · ${(s.facts || []).length} facts</div>
    </div>`
    )
    .join("");
  box.querySelectorAll(".site").forEach((el) => {
    el.onclick = () => selectSite(el.dataset.id);
  });
}

function selectSite(id) {
  state.site = state.sites.find((s) => String(s.id) === String(id)) || null;
  if (!state.site) return;
  $("sitePill").textContent = `${state.site.name} · ${state.site.status}`;
  $("sitePill").className = "pill " + (state.site.status === "published" ? "ok" : "warn");
  $("publishBtn").disabled = false;
  renderSites();
  renderAdmin();
}

function renderAdmin() {
  const root = $("admin");
  if (!state.site) {
    root.innerHTML = '<div class="empty">Select a site to review sourced facts, pin answers, and watch traces.</div>';
    return;
  }
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("on", t.dataset.tab === state.tab));
  if (state.tab === "facts") renderFacts(root);
  if (state.tab === "pins") renderPins(root);
  if (state.tab === "traces") renderTraces(root);
  if (state.tab === "leads") renderLeads(root);
}

function renderFacts(root) {
  const facts = state.site.facts || [];
  if (!facts.length) {
    root.innerHTML = '<div class="empty">No sourced facts. Unsourced fields are dropped on purpose.</div>';
    return;
  }
  root.innerHTML = `
    <div class="meta" style="margin-bottom:8px">${facts.length} sourced facts. Reject anything the crawler got wrong.</div>
    <table>
      <tr><th>Field</th><th>Value</th><th>Status</th><th></th></tr>
      ${facts
        .map(
          (f) => `
        <tr>
          <td>${escapeHtml(f.field)}</td>
          <td>${escapeHtml(f.value)}<div class="meta">${escapeHtml(f.source_url)}</div></td>
          <td>${escapeHtml(f.status)}</td>
          <td>
            <div class="row">
              <button class="secondary" data-act="approved" data-id="${f.id}">OK</button>
              <button class="danger" data-act="rejected" data-id="${f.id}">No</button>
            </div>
          </td>
        </tr>`
        )
        .join("")}
    </table>`;
  root.querySelectorAll("button[data-id]").forEach((btn) => {
    btn.onclick = () => {
      const fact = state.site.facts.find((f) => String(f.id) === btn.dataset.id);
      if (fact) fact.status = btn.dataset.act;
      saveStore();
      renderAdmin();
    };
  });
}

function renderPins(root) {
  const pins = (state.site.pins || []).filter((p) => p.active !== false);
  root.innerHTML = `
    <div class="stack">
      <input id="pinQ" placeholder="Pinned question" />
      <textarea id="pinA" placeholder="Exact answer the agent must use"></textarea>
      <input id="pinU" placeholder="Source URL" />
      <button id="savePin">Pin answer</button>
      ${
        pins
          .map(
            (p) => `
        <div class="site">
          <strong>${escapeHtml(p.question)}</strong>
          <div class="meta">${escapeHtml(p.answer)}</div>
          <button class="danger" data-del="${p.id}" style="margin-top:8px">Disable</button>
        </div>`
          )
          .join("") || '<div class="empty">No pins yet.</div>'
      }
    </div>`;
  $("savePin").onclick = () => {
    state.site.pins.push({
      id: uid(),
      question: $("pinQ").value,
      answer: $("pinA").value,
      source_url: $("pinU").value,
      active: true,
    });
    saveStore();
    renderAdmin();
  };
  root.querySelectorAll("button[data-del]").forEach((b) => {
    b.onclick = () => {
      const pin = state.site.pins.find((p) => String(p.id) === b.dataset.del);
      if (pin) pin.active = false;
      saveStore();
      renderAdmin();
    };
  });
}

function renderTraces(root) {
  const traces = state.site.traces || [];
  if (!traces.length) {
    root.innerHTML = '<div class="empty">No turns yet.</div>';
    return;
  }
  root.innerHTML = traces
    .map(
      (t) => `
    <div class="site">
      <div class="meta">${escapeHtml(t.id)} · ${escapeHtml(t.status)}</div>
      <strong>${escapeHtml(t.question)}</strong>
      <div class="meta">${escapeHtml(t.answer).slice(0, 240)}</div>
    </div>`
    )
    .join("");
}

function renderLeads(root) {
  root.innerHTML = `
    <div class="stack">
      <div class="meta">Post-call handoff. Saved in this browser.</div>
      <input id="leadName" placeholder="Name" />
      <input id="leadEmail" placeholder="Email" />
      <textarea id="leadNotes" placeholder="Requirements / next step"></textarea>
      <button id="saveLead">Save lead</button>
      <div id="leadList" class="stack"></div>
    </div>`;
  $("saveLead").onclick = () => {
    state.site.leads.push({
      id: uid(),
      name: $("leadName").value,
      email: $("leadEmail").value,
      notes: $("leadNotes").value,
    });
    saveStore();
    renderAdmin();
  };
  $("leadList").innerHTML =
    (state.site.leads || [])
      .map(
        (l) =>
          `<div class="site"><strong>${escapeHtml(l.name)}</strong><div class="meta">${escapeHtml(l.email)} · ${escapeHtml(l.notes)}</div></div>`
      )
      .join("") || '<div class="empty">No leads.</div>';
}

function addMsg(role, html) {
  const el = document.createElement("div");
  el.className = `msg ${role}`;
  el.innerHTML = html;
  $("msgs").appendChild(el);
  $("msgs").scrollTop = $("msgs").scrollHeight;
}

function chipsFor(result) {
  const chips = (result.sources || []).map((s) => `<span class="chip">${escapeHtml(s.title || s.url)}</span>`).join("");
  const guards = (result.guard_hits || []).map((g) => `<span class="chip bad">${escapeHtml(g)}</span>`).join("");
  return `<div class="src">${chips}${guards}</div>`;
}

async function ask() {
  const q = $("q").value.trim();
  if (!q) return;
  if (!state.site) {
    addMsg("bot", "Select or load a site first.");
    return;
  }
  $("q").value = "";
  addMsg("user", escapeHtml(q));
  let result = RAG.answer(state.site, q);
  if (result.error) {
    addMsg("bot", escapeHtml(result.error));
    return;
  }

  const llmOn = state.health?.gateway?.llm_enabled;
  const refused = result.answer.includes("don't have that in the published knowledge base");
  if (llmOn && !refused && result.retrieved?.length) {
    try {
      const llm = await api("/api/chat", {
        method: "POST",
        body: { question: q, company: state.site.name, chunks: result.retrieved },
      });
      const guarded = RAG.checkAnswer(llm.answer, result.retrieved);
      if (!guarded.length) {
        result = { ...result, answer: llm.answer, status: "SUCCESS" };
      }
    } catch {
      /* keep extractive */
    }
  }

  state.site.traces = state.site.traces || [];
  state.site.traces.unshift({
    id: uid(),
    question: q,
    answer: result.answer,
    status: result.status,
  });
  saveStore();
  $("intentLabel").textContent = `${result.intent} · ${result.status}`;
  addMsg("bot", `${escapeHtml(result.answer)}${chipsFor(result)}`);
}

$("demoBtn").onclick = async () => {
  $("ingestMsg").textContent = "Loading Northline demo…";
  try {
    const raw = await fetch("./data/northline.json").then((r) => {
      if (!r.ok) throw new Error("Demo file missing");
      return r.json();
    });
    const site = RAG.hydrate({ ...raw, id: raw.id || "northline", status: "published" });
    upsertSite(site);
    $("ingestMsg").textContent = `Ready: ${site.name} (${site.pages.length} pages).`;
    renderSites();
    selectSite(site.id);
  } catch (err) {
    $("ingestMsg").textContent = err.message;
  }
};

$("crawlBtn").onclick = async () => {
  $("ingestMsg").textContent = "Crawling…";
  try {
    const data = await api("/api/ingest", {
      method: "POST",
      body: { url: $("urlInput").value, max_pages: Number($("maxPages").value || 6) },
    });
    const site = RAG.buildSite({
      id: uid(),
      name: data.name,
      url: data.url,
      source: "web",
      pages: data.pages,
      status: "draft",
    });
    upsertSite(site);
    $("ingestMsg").textContent = `Draft ready: ${site.facts.length} sourced facts. Review, then publish.`;
    renderSites();
    selectSite(site.id);
  } catch (err) {
    $("ingestMsg").textContent = err.message;
  }
};

$("publishBtn").onclick = () => {
  if (!state.site) return;
  state.site.status = "published";
  (state.site.facts || []).forEach((f) => {
    if (f.status !== "rejected") f.status = "published";
  });
  saveStore();
  selectSite(state.site.id);
};

$("refreshBtn").onclick = () => {
  state.sites = loadStore();
  renderSites();
};
$("askBtn").onclick = ask;
$("q").addEventListener("keydown", (e) => {
  if (e.key === "Enter") ask();
});

const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
const voice = {
  rec: null,
  media: null,
  recorder: null,
  chunks: [],
  listening: false,
  timer: null,
};

function setListen(on, msg) {
  voice.listening = on;
  $("micBtn").classList.toggle("live", on);
  $("micBtn").textContent = on ? "Stop" : "Mic";
  $("listenBar").classList.toggle("on", on || Boolean(msg));
  if (msg) $("listenBar").textContent = msg;
  else if (on) $("listenBar").textContent = "Listening… speak your question, then pause.";
}

function stopBrowserSpeech() {
  try {
    voice.rec && voice.rec.stop();
  } catch {
    /* already stopped */
  }
  voice.rec = null;
}

function stopMedia() {
  if (voice.timer) {
    clearTimeout(voice.timer);
    voice.timer = null;
  }
  try {
    if (voice.recorder && voice.recorder.state !== "inactive") voice.recorder.stop();
  } catch {
    /* ignore */
  }
  if (voice.media) {
    voice.media.getTracks().forEach((t) => t.stop());
    voice.media = null;
  }
}

function submitTranscript(text) {
  const said = String(text || "").trim();
  if (!said) {
    setListen(false, "Heard nothing. Click Mic and try again.");
    return;
  }
  $("q").value = said;
  setListen(false, `Heard: “${said}”`);
  ask();
}

function startBrowserSpeech() {
  const rec = new SpeechRec();
  rec.lang = "en-US";
  rec.interimResults = true;
  rec.continuous = false;
  rec.maxAlternatives = 1;
  voice.rec = rec;
  rec.onresult = (ev) => {
    let interim = "";
    let finalText = "";
    for (let i = ev.resultIndex; i < ev.results.length; i++) {
      const piece = ev.results[i][0].transcript;
      if (ev.results[i].isFinal) finalText += piece;
      else interim += piece;
    }
    $("q").value = (finalText || interim).trim();
    if (finalText.trim()) {
      stopBrowserSpeech();
      submitTranscript(finalText);
    }
  };
  rec.onerror = (ev) => {
    const err = ev.error || "speech error";
    if (err === "not-allowed") setListen(false, "Microphone blocked. Allow mic access for this site.");
    else if (err === "no-speech") setListen(false, "No speech heard. Click Mic and try again.");
    else setListen(false, `Mic error: ${err}`);
  };
  rec.onend = () => {
    if (voice.listening && voice.rec) setListen(false);
  };
  rec.start();
  setListen(true);
}

async function startServerStt() {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    setListen(false, "This browser cannot use the microphone.");
    return;
  }
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  voice.media = stream;
  const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
    ? "audio/webm;codecs=opus"
    : MediaRecorder.isTypeSupported("audio/webm")
      ? "audio/webm"
      : "audio/mp4";
  voice.chunks = [];
  const recorder = new MediaRecorder(stream);
  voice.recorder = recorder;
  recorder.ondataavailable = (e) => {
    if (e.data && e.data.size) voice.chunks.push(e.data);
  };
  recorder.onstop = async () => {
    const blob = new Blob(voice.chunks, { type: mime });
    if (voice.media) {
      voice.media.getTracks().forEach((t) => t.stop());
      voice.media = null;
    }
    if (!blob.size) {
      setListen(false, "Empty recording.");
      return;
    }
    setListen(false, "Transcribing…");
    try {
      const audio = await blobToBase64(blob);
      const out = await api("/api/stt", { method: "POST", body: { audio, mime: blob.type || mime } });
      submitTranscript(out.text);
    } catch (err) {
      setListen(false, err.message || "Transcription failed");
    }
  };
  recorder.start();
  setListen(true, "Recording… click Mic again when you finish speaking.");
  voice.timer = setTimeout(() => {
    if (voice.listening) toggleMic();
  }, 20000);
}

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("Could not read recording"));
    reader.readAsDataURL(blob);
  });
}

function micBlockedReason() {
  const host = location.hostname;
  const isSafari = /^((?!chrome|android).)*safari/i.test(navigator.userAgent);
  if (location.protocol === "file:") {
    return "You opened a file:// page. Run ./run.sh and open http://localhost:8000";
  }
  if (!window.isSecureContext || (isSafari && host === "127.0.0.1")) {
    return "This browser blocks the mic on this URL. Close the tab and open http://localhost:8000 — not 127.0.0.1.";
  }
  return "";
}

async function toggleMic() {
  const blocked = micBlockedReason();
  if (blocked) {
    setListen(false, blocked);
    return;
  }
  if (voice.listening) {
    if (voice.rec) stopBrowserSpeech();
    else stopMedia();
    setListen(false);
    return;
  }
  if (SpeechRec) {
    try {
      startBrowserSpeech();
      return;
    } catch (err) {
      setListen(false, err.message);
    }
  }
  try {
    await startServerStt();
  } catch (err) {
    setListen(false, err.message || "Microphone failed");
  }
}

$("micBtn").onclick = () => toggleMic();
{
  const reason = micBlockedReason();
  if (reason) setListen(false, reason);
}
document.querySelectorAll(".tab").forEach((t) => {
  t.onclick = () => {
    state.tab = t.dataset.tab;
    renderAdmin();
  };
});

state.sites = loadStore();
renderSites();
if (state.sites[0]) selectSite(state.sites[0].id);
loadHealth();
