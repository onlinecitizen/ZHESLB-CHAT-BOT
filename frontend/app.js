(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const chatLog = $("#chatLog");
  const chatForm = $("#chatForm");
  const chatInput = $("#chatInput");
  const quickReplies = $("#quickReplies");
  const uploadZone = $("#uploadZone");
  const uploadDrop = $("#uploadDrop");
  const fileInput = $("#fileInput");
  const uploadLabel = $("#uploadLabel");
  const sessionPill = $("#sessionPill");
  const sessionIdShort = $("#sessionIdShort");
  const applicantName = $("#applicantName");
  const progressPct = $("#progressPct");
  const progressLabel = $("#progressLabel");
  const leafLeft = $("#leafLeft");
  const leafRight = $("#leafRight");
  const doorGlow = document.querySelector(".door-glow");
  const langToggle = $("#langToggle");

  const STORAGE_KEY = "zanai_session_id";
  let sessionId = localStorage.getItem(STORAGE_KEY);
  let currentLang = "en";
  let currentStep = "LANG_SELECT";

  const STEP_LABELS = {
    en: { PENDING: "Pending", VERIFIED: "Verified", ACTION_REQUIRED: "Action required" },
    sw: { PENDING: "Inasubiri", VERIFIED: "Imethibitishwa", ACTION_REQUIRED: "Hatua inahitajika" },
  };

  const I18N = {
    en: {
      progress: "Application progress",
      guest: "Guest applicant",
      typeHere: "Type your reply…",
      dropCert: "Drop your Form IV Certificate here",
      dropAgain: "Try uploading again",
      connecting: "connecting…",
      connected: "live",
    },
    sw: {
      progress: "Maendeleo ya ombi",
      guest: "Mwombaji",
      typeHere: "Andika jibu lako…",
      dropCert: "Weka Cheti chako cha Kidato cha Nne hapa",
      dropAgain: "Jaribu kupakia tena",
      connecting: "inaunganisha…",
      connected: "hai",
    },
  };

  function appendMessage(sender, text, kind = "text") {
    const div = document.createElement("div");
    div.className = `msg ${kind === "file" ? "file" : sender}`;
    div.innerHTML = renderInline(text);
    chatLog.appendChild(div);
    chatLog.scrollTop = chatLog.scrollHeight;
    return div;
  }

  function renderInline(text) {
    // minimal, safe markdown-ish: escape then bold **text**
    const escaped = text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    return escaped.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/\n/g, "<br/>");
  }

  function showTyping() {
    const div = document.createElement("div");
    div.className = "msg typing";
    div.innerHTML = "<span></span><span></span><span></span>";
    chatLog.appendChild(div);
    chatLog.scrollTop = chatLog.scrollHeight;
    return div;
  }

  async function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

  async function playReplies(replies) {
    for (const text of replies) {
      const typing = showTyping();
      await sleep(380 + Math.min(text.length * 6, 700));
      typing.remove();
      appendMessage("bot", text);
    }
  }

  function setLangButtons(lang) {
    currentLang = lang;
    document.querySelectorAll(".lang-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.lang === lang);
    });
    chatInput.placeholder = I18N[lang].typeHere;
    progressLabel.textContent = I18N[lang].progress;
    uploadLabel.textContent = I18N[lang].dropCert;
  }

  function renderDashboard(dash) {
    if (!dash) return;
    currentStep = dash.current_step;
    setLangButtons(dash.lang || "en");

    const pct = Math.max(0, Math.min(100, dash.progress_pct || 0));
    progressPct.textContent = pct + "%";
    const angle = (pct / 100) * 108; // degrees to swing each leaf open
    leafLeft.style.transform = `rotateY(${angle}deg) scaleX(0.999)`;
    leafRight.style.transform = `rotateY(${-angle}deg) scaleX(0.999)`;
    doorGlow.style.opacity = pct >= 100 ? 0.9 : pct / 140;

    const pd = dash.personal_details || {};
    setPill("pillPersonal", pd.status);
    const fields = pd.fields || {};
    const fieldsEl = $("#fieldsPersonal");
    fieldsEl.innerHTML = "";
    const labelMap = { name: "Name", nida: "NIDA", index_no: "Index No.", program: "Program", contact: "Contact" };
    Object.entries(labelMap).forEach(([key, label]) => {
      if (!fields[key]) return;
      const dt = document.createElement("dt"); dt.textContent = label;
      const dd = document.createElement("dd"); dd.textContent = fields[key];
      fieldsEl.appendChild(dt); fieldsEl.appendChild(dd);
    });

    const cert = dash.certificate || {};
    setPill("pillCertificate", cert.status);
    const note = $("#noteCertificate");
    note.textContent = cert.status === "ACTION_REQUIRED"
      ? (currentLang === "sw" ? "Angalia ujumbe hapo juu kwa maelezo." : "See the chat above for details.")
      : "";

    applicantName.textContent = fields.name || I18N[currentLang].guest;

    // Show/hide upload zone + quick replies based on step
    const uploadSteps = ["ASK_DOCUMENT", "DOCUMENT_ACTION_REQUIRED"];
    uploadZone.hidden = !uploadSteps.includes(currentStep);
    if (currentStep === "DOCUMENT_ACTION_REQUIRED") {
      uploadLabel.textContent = I18N[currentLang].dropAgain;
    } else {
      uploadLabel.textContent = I18N[currentLang].dropCert;
    }

    quickReplies.hidden = true;
    quickReplies.innerHTML = "";
    if (currentStep === "LANG_SELECT") {
      quickReplies.hidden = false;
      addQuickReply("English", "English");
      addQuickReply("Kiswahili", "Kiswahili");
    }

    sessionIdShort.textContent = sessionId ? sessionId.slice(0, 10) : "—";
    sessionPill.textContent = I18N[currentLang].connected;
  }

  function setPill(id, status) {
    const el = document.getElementById(id);
    if (!el) return;
    const s = (status || "PENDING").toLowerCase();
    el.className = "status-pill " + s;
    const label = STEP_LABELS[currentLang]?.[status] || status || "PENDING";
    el.textContent = label;
  }

  function addQuickReply(label, value) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "quick-reply-btn";
    btn.textContent = label;
    btn.addEventListener("click", () => sendText(value));
    quickReplies.appendChild(btn);
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
    return data;
  }

  async function sendText(text) {
    if (!text.trim()) return;
    appendMessage("user", text);
    quickReplies.hidden = true;
    try {
      const data = await api("/api/message", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId, text }),
      });
      renderDashboard(data.dashboard);
      await playReplies(data.replies || []);
      renderDashboard(data.dashboard); // re-apply after typing (quick replies etc.)
    } catch (err) {
      appendMessage("bot", "⚠️ " + err.message);
    }
  }

  async function sendFile(file) {
    appendMessage("user", `📄 ${file.name}`, "file");
    const typing = showTyping();
    const fd = new FormData();
    fd.append("session_id", sessionId);
    fd.append("file", file);
    try {
      const data = await api("/api/upload", { method: "POST", body: fd });
      typing.remove();
      renderDashboard(data.dashboard);
      await playReplies(data.replies || []);
      renderDashboard(data.dashboard);
    } catch (err) {
      typing.remove();
      appendMessage("bot", "⚠️ " + err.message);
    }
  }

  chatForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = chatInput.value;
    chatInput.value = "";
    sendText(text);
  });

  uploadDrop.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    if (fileInput.files[0]) sendFile(fileInput.files[0]);
    fileInput.value = "";
  });
  ["dragover", "dragenter"].forEach((ev) =>
    uploadDrop.addEventListener(ev, (e) => { e.preventDefault(); uploadDrop.classList.add("dragover"); })
  );
  ["dragleave", "drop"].forEach((ev) =>
    uploadDrop.addEventListener(ev, (e) => { e.preventDefault(); uploadDrop.classList.remove("dragover"); })
  );
  uploadDrop.addEventListener("drop", (e) => {
    const file = e.dataTransfer.files[0];
    if (file) sendFile(file);
  });

  langToggle.addEventListener("click", (e) => {
    const btn = e.target.closest(".lang-btn");
    if (!btn) return;
    if (currentStep === "LANG_SELECT") {
      sendText(btn.dataset.lang === "sw" ? "Kiswahili" : "English");
    } else {
      setLangButtons(btn.dataset.lang);
    }
  });

  async function boot() {
    sessionPill.textContent = "connecting…";
    try {
      const url = sessionId ? `/api/session?session_id=${encodeURIComponent(sessionId)}` : "/api/session";
      const data = await api(url);
      sessionId = data.session_id;
      localStorage.setItem(STORAGE_KEY, sessionId);

      const history = data.history || [];
      history.forEach((m) => appendMessage(m.sender, m.text, m.kind));
      renderDashboard(data.dashboard);
      // "replies" here is either the first-ever welcome prompt (new session)
      // or a "welcome back, we stopped at X" banner (resumed session) —
      // play it with the typing effect either way, on top of any history.
      if (data.replies && data.replies.length) {
        await playReplies(data.replies);
        renderDashboard(data.dashboard);
      }
    } catch (err) {
      appendMessage("bot", "⚠️ Could not connect to ZAN AI: " + err.message);
      sessionPill.textContent = "offline";
    }
  }

  boot();
})();
