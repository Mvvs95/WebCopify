const $ = (id) => document.getElementById(id);
const state = { currentJob: null, captureFilter: null };

async function api(url, options = {}) {
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP error ${res.status}`);
  return data;
}

function setMsg(text, kind = "") {
  const el = $("form-msg");
  el.textContent = text;
  el.className = "msg" + (kind ? " " + kind : "");
}

function fmtBytes(n) {
  if (!Number.isFinite(n)) return "—";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(2)} MB`;
}

function cell(text, cls = "") {
  const td = document.createElement("td");
  if (cls) td.className = cls;
  td.textContent = text ?? "—";
  return td;
}

function renderResult(job) {
  state.currentJob = job;
  $("result-card").classList.remove("hidden");
  $("result-engine").textContent = job.engine;
  $("result-name").textContent = job.title || job.filename;
  $("result-target").textContent = job.final_url || job.target_url;
  $("result-size").textContent = fmtBytes(job.size);
  const s = job.stats || {};
  $("result-stats").textContent = job.capture_enabled
    ? `CSS ${s.css_inlined || 0} · JS ${s.js_inlined || 0} · URLs ${s.urls_rewritten || 0} · capture on`
    : `CSS ${s.css_inlined || 0} · JS ${s.js_inlined || 0} · URLs ${s.urls_rewritten || 0} · no capture`;
  $("result-endpoint").textContent = job.capture_enabled ? job.capture_endpoint : "Disabled";
  const dl = $("download-link");
  dl.href = job.download_url;
  dl.download = job.filename;
  $("preview-link").href = job.preview_url;
}

async function chooseSaveLocation() {
  const job = state.currentJob;
  if (!job) return;
  const hint = $("save-hint");
  const pick = window.showSaveFilePicker;
  if (typeof pick !== "function" || !window.isSecureContext) {
    $("download-link").click();
    hint.textContent = "Save picker unavailable here (Chrome/Edge on localhost or HTTPS required) — started a regular download.";
    return;
  }
  const btn = $("choose-save");
  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Saving…";
  try {
    const handle = await pick({
      suggestedName: job.filename,
      types: [{ description: "HTML clone", accept: { "text/html": [".html", ".htm"] } }],
    });
    const res = await fetch(job.download_url);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const blob = await res.blob();
    const writable = await handle.createWritable();
    await writable.write(blob);
    await writable.close();
    hint.textContent = `Saved to ${handle.name}`;
  } catch (err) {
    if (err && err.name === "AbortError") {
      hint.textContent = "Save cancelled.";
    } else {
      hint.textContent = `Save failed: ${err.message} — use Download HTML instead.`;
    }
  } finally {
    btn.disabled = false;
    btn.textContent = label;
  }
}

async function loadCaptures() {
  const q = state.captureFilter ? `?slug=${encodeURIComponent(state.captureFilter)}` : "";
  const data = await api(`/api/captures${q}`);
  const tbody = $("captures-body");
  tbody.replaceChildren();
  if (!data.captures.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 5;
    td.className = "empty";
    td.textContent = "No captures yet.";
    tr.append(td);
    tbody.append(tr);
    return;
  }
  for (const row of data.captures) {
    const tr = document.createElement("tr");
    tr.append(
      cell(row.ts),
      cell(row.slug),
      cell(row.target_url || row.source),
      cell(row.ip),
      cell(JSON.stringify(row.fields, null, 2), "data")
    );
    tbody.append(tr);
  }
}

async function loadJobs() {
  const data = await api("/api/jobs");
  const tbody = $("jobs-body");
  tbody.replaceChildren();
  if (!data.jobs.length) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 5;
    td.className = "empty";
    td.textContent = "No clones generated yet.";
    tr.append(td);
    tbody.append(tr);
    return;
  }
  for (const job of data.jobs) {
    const tr = document.createElement("tr");
    tr.append(cell(job.created_at), cell(job.title || job.filename), cell(job.target_url), cell(job.engine));
    const td = document.createElement("td");
    const a = document.createElement("a");
    a.href = job.download_url || `/download/${job.slug}`;
    a.textContent = job.filename;
    a.setAttribute("download", job.filename);
    td.append(a);
    tr.append(td);
    tbody.append(tr);
  }
}

$("clone-form").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const btn = $("submit-btn");
  const payload = {
    url: $("url").value.trim(),
    engine: $("engine").value,
    capture: $("capture").checked,
    redirect_url: $("redirect_url").value.trim(),
    capture_base: $("capture_base").value.trim(),
    user_agent: $("user_agent").value.trim(),
  };
  btn.disabled = true;
  btn.textContent = "Cloning…";
  setMsg("Fetching HTML, CSS and JS…");
  try {
    const job = await api("/api/clone", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    renderResult(job);
    setMsg("Clone generated — ready to save.", "ok");
    await Promise.all([loadJobs(), loadCaptures()]);
  } catch (err) {
    setMsg(err.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = "Generate clone";
  }
});

$("choose-save").addEventListener("click", chooseSaveLocation);

$("copy-endpoint").addEventListener("click", async () => {
  const text = $("result-endpoint").textContent;
  if (!text || text === "Disabled") return;
  try {
    await navigator.clipboard.writeText(text);
    $("copy-endpoint").textContent = "Copied!";
    setTimeout(() => { $("copy-endpoint").textContent = "Copy capture URL"; }, 1500);
  } catch (_) {}
});

$("filter-captures").addEventListener("click", () => {
  if (!state.currentJob) return;
  state.captureFilter = state.captureFilter === state.currentJob.slug ? null : state.currentJob.slug;
  $("filter-captures").textContent = state.captureFilter ? "All captures" : "Captures for this clone";
  loadCaptures();
});

$("refresh-captures").addEventListener("click", loadCaptures);
$("refresh-jobs").addEventListener("click", loadJobs);

async function init() {
  const engines = [];
  try {
    const health = await api("/api/health");
    engines.push("native ✓");
    engines.push(`redtiger ${health.engines.redtiger ? "✓" : "✗"}`);
    engines.push(`base ${health.capture_base}`);
  } catch (_) {
    engines.push("server unreachable");
  }
  $("engine-status").textContent = "engines: " + engines.join(" · ");
  await Promise.all([loadCaptures(), loadJobs()]);
}

setInterval(() => {
  if (document.visibilityState === "visible") loadCaptures().catch(() => {});
}, 15000);

init().catch(() => {});
