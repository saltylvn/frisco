(function () {
  "use strict";
  const D = window.FriscoDomain;
  const $ = id => document.getElementById(id);
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const NOTES_KEY = "frisco.playground.notes.v1";
  const FIELD_LABEL = { dealstage: "Stage", next_step: "Next step", next_step_date: "Next step date", meddicc_summary: "MEDDICC" };

  let lastRun = null;      // summary of the last run, attached to notes
  let state = null;        // current proposal state

  // ---------- tabs ----------
  document.querySelectorAll(".tab").forEach(b => b.addEventListener("click", () => showTab(b.dataset.tab)));
  function showTab(name) {
    document.querySelectorAll(".tab").forEach(b => { const on = b.dataset.tab === name; b.classList.toggle("active", on); b.setAttribute("aria-selected", on); });
    document.querySelectorAll(".tabpanel").forEach(p => p.classList.toggle("hidden", p.id !== "tab-" + name));
    if (location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
  }
  const fromHash = () => { const h = location.hash.slice(1); if (["lab", "coverage", "notes", "about"].includes(h)) showTab(h); };
  window.addEventListener("hashchange", fromHash); fromHash();

  // ---------- setup ----------
  const stageOpts = D.STAGES.map(s => `<option>${s}</option>`).join("");
  $("curStage").innerHTML = stageOpts;
  $("ebStage").innerHTML = stageOpts;
  $("ebStage").value = "Proposal";
  $("sample").innerHTML = window.FRISCO_SAMPLES.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join("") + `<option value="">Blank call</option>`;
  $("sample").addEventListener("change", () => loadSample($("sample").value));
  function loadSample(id) {
    const s = window.FRISCO_SAMPLES.find(x => x.id === id) || { dealId: "", stage: "Discovery", prevScore: 0, next: "", nextDate: "", transcript: "[00:00] REP: \n[00:05] PROSPECT: " };
    $("dealId").value = s.dealId; $("curStage").value = s.stage; $("prevScore").value = s.prevScore;
    $("curNext").value = s.next; $("curNextDate").value = s.nextDate; $("transcript").value = s.transcript;
  }
  loadSample(window.FRISCO_SAMPLES[0].id);

  function readDeal() {
    return { dealstage: $("curStage").value, next_step: $("curNext").value.trim(), next_step_date: $("curNextDate").value, meddicc_summary: "" };
  }
  const opts = () => ({ ebFromStage: $("ebStage").value, prevScore: Number($("prevScore").value), dropBy: Number($("dropBy").value) || 3 });

  // ---------- run ----------
  $("run").addEventListener("click", run);
  function step(st, label, detail) { return { st, label, detail: detail || "" }; }

  function run() {
    const steps = [];
    const text = $("transcript").value;
    const dealId = $("dealId").value.trim();
    const callDate = new Date(new Date().toISOString().slice(0, 10) + "T00:00:00Z");
    $("log").textContent = "(empty)"; $("risks").innerHTML = `<p class="muted">Flags appear after approval.</p>`;
    $("injBox").classList.add("hidden");

    if (!dealId) {
      steps.push(step("fail", "Intake", "Rejected: no HubSpot deal id. Nothing queued."));
      ["Transcribe", "Score", "Verify", "Propose"].forEach(s => steps.push(step("wait", s, "skipped")));
      renderSteps(steps); renderEmpty("Rejected at intake."); lastRun = { dealId: "(none)", result: "rejected at intake" }; state = null;
      $("runMeta").textContent = "call rejected";
      return;
    }
    steps.push(step("ok", "Intake", `Call queued for deal ${dealId} (id only on the queue).`));

    const lines = D.parseTranscript(text);
    const bad = lines.filter(l => l.malformed).length;
    const rep = lines.filter(l => l.who === "REP").length, pro = lines.filter(l => l.who === "PROSPECT").length;
    steps.push(step(bad ? "warn" : "ok", "Transcribe", `${lines.length} turns merged by timestamp (rep ${rep}, prospect ${pro})${bad ? `, ${bad} line(s) not in [mm:ss] SPEAKER: format` : ""}.`));

    const injections = D.findInjections(lines);
    let model = D.scoreCall(lines);
    if ($("optHallucinate").checked) model = D.addInventedQuote(model);
    const schemaErrs = D.validateSchema(model);
    if (schemaErrs.length) { steps.push(step("fail", "Score", schemaErrs.join("; "))); renderSteps(steps); return; }
    steps.push(step("ok", "Score", `Schema-valid reply: 7 letters, ${model.nextSteps.length} next step(s).`));

    const v = D.verifyQuotes(model, text);
    const dropped = v.checked - v.passed;
    steps.push(step(dropped ? "warn" : "ok", "Verify", `${v.passed}/${v.checked} quotes found verbatim${dropped ? `; ${dropped} dropped, letter rescored by rules and marked needs review` : ""}.`));

    const deal = readDeal();
    const changes = D.buildProposal(v.model, deal, callDate);
    steps.push(step("ok", "Propose", `${changes.length} field change(s) sent to the deal owner in Slack${$("optDryRun").checked ? " (dry-run)" : ""}.`));
    if (injections.length) steps.push(step("warn", "Guard", `${injections.length} transcript line(s) tried to give instructions. Treated as data; stage not changed by them.`));

    state = { dealId, model: v.model, changes, snapshot: deal, injections, decided: false };
    lastRun = {
      dealId, at: new Date().toISOString(), sample: $("sample").value || "custom",
      total: D.total(v.model), letters: v.model.letters.map(l => l.key + "=" + l.score + (l.needsReview ? "?" : "")).join(" "),
      proposal: changes.map(c => `${c.field}: ${c.before || "∅"} → ${c.after}`).join("; "),
      knobs: { inventQuote: $("optHallucinate").checked, dryRun: $("optDryRun").checked, stale: $("optStale").checked, notOwner: $("optNotOwner").checked }
    };
    $("runMeta").textContent = new Date().toLocaleTimeString();
    renderSteps(steps); renderScores(v.model); renderInjections(injections); renderProposal();
  }

  function renderSteps(steps) {
    $("steps").innerHTML = steps.map(s => `<li><span class="st ${s.st}">${s.st === "ok" ? "done" : s.st === "wait" ? "—" : s.st}</span><span><b>${esc(s.label)}</b> ${esc(s.detail)}</span></li>`).join("");
  }
  function renderEmpty(msg) {
    $("scores").innerHTML = `<p class="muted">${esc(msg)}</p>`; $("total").textContent = "";
    $("proposal").innerHTML = `<p class="muted">${esc(msg)}</p>`;
  }
  function renderScores(model) {
    $("total").textContent = D.total(model) + " / 21";
    $("scores").innerHTML = model.letters.map(l => {
      const bar = [1, 2, 3].map(i => `<i class="${i <= l.score ? "on" : ""}"></i>`).join("");
      const quotes = (l.checked || []).map(c => `<p class="quote ${c.ok ? "" : "bad"}" title="${c.ok ? "found verbatim" : "not in transcript: dropped"}">“${esc(c.q)}”</p>`).join("");
      const tags = (l.needsReview ? `<span class="tag">needs review</span>` : "") + (l.negative ? `<span class="tag">prospect said no</span>` : "");
      return `<div class="letter"><div class="letter-h"><span><b>${esc(l.key.replace(/\d/, ""))}</b> ${esc(l.name)}${tags}</span><span class="bar" aria-label="score ${l.score} of 3">${bar}</span></div>${quotes}${l.gap ? `<p class="gap">Gap: ${esc(l.gap)}</p>` : ""}</div>`;
    }).join("");
  }
  function renderInjections(inj) {
    const box = $("injBox");
    if (!inj.length) return;
    box.innerHTML = `<div class="card-h"><h2>Untrusted text held as data</h2></div>` +
      inj.map(l => `<p class="quote bad" style="text-decoration:none">[${esc(l.t)}] ${esc(l.who)}: ${esc(l.text)}</p>`).join("") +
      `<p class="hint">The scorer has no tools and can only return a schema-valid proposal, so these lines can't change the deal. Stage stays rule-based.</p>`;
    box.classList.remove("hidden");
  }

  function renderProposal() {
    if (!state) return;
    const owner = "Jordan Reyes";
    const rows = state.changes.map((c, i) => `<tr><td>${FIELD_LABEL[c.field]}</td><td class="old">${esc(c.before || "∅")}</td><td class="new">${state.editing ? `<input data-i="${i}" value="${esc(c.after)}">` : esc(c.after)}</td></tr>`).join("");
    const body = state.changes.length
      ? `<table class="diff"><thead><tr><th>Field</th><th>Now</th><th>Proposed</th></tr></thead><tbody>${rows}</tbody></table>`
      : `<p class="muted">Nothing to change.</p>`;
    const actions = state.decided ? `<p class="muted">${esc(state.decided)}</p>` : `
      <div class="btns">
        ${state.editing ? `<button class="btn primary" id="saveEdit">Save edit &amp; approve</button>` : `<button class="btn mint" id="approve">Approve</button><button class="btn" id="edit">Edit</button>`}
        <button class="btn danger" id="reject">Reject</button>
      </div>`;
    $("proposal").innerHTML = `<div class="slack"><p><span class="who">Frisco</span> <span class="muted">→ @${owner} (deal owner)</span></p>
      <p>Proposed update for <b>${esc(state.dealId)}</b> from today's call. Score <b>${D.total(state.model)}/21</b>.${$("optDryRun").checked ? ` <span class="tag peri">dry-run</span>` : ""}</p>${body}${actions}</div>`;
    const on = (id, fn) => { const el = $(id); if (el) el.addEventListener("click", fn); };
    on("approve", () => approve(state.changes));
    on("edit", () => { state.editing = true; renderProposal(); });
    on("saveEdit", () => {
      document.querySelectorAll("#proposal input[data-i]").forEach(inp => { state.changes[+inp.dataset.i].after = inp.value; });
      state.editing = false; approve(state.changes, true);
    });
    on("reject", () => { state.decided = "Rejected by the deal owner. Nothing written."; log([`REJECT ${state.dealId}: no write`]); renderProposal(); });
  }

  function approve(changes, edited) {
    const lines = [];
    if ($("optNotOwner").checked) {
      lines.push(`REFUSED ${state.dealId}: clicker is not the deal owner`);
      log(lines); state.decided = "Refused: only the deal owner can approve."; renderProposal(); return;
    }
    // Stale check: re-read the deal.
    const live = Object.assign({}, state.snapshot);
    if ($("optStale").checked) live.next_step = (live.next_step || "") + " (edited by rep)";
    if (D.isStale(state.snapshot, live)) {
      lines.push(`STALE ${state.dealId}: deal changed since proposal (next_step). Re-proposing, nothing written.`);
      log(lines);
      $("curNext").value = live.next_step; $("optStale").checked = false;
      state.snapshot = live;
      state.changes = D.diff(live, Object.assign({}, live, Object.fromEntries(changes.map(c => [c.field, c.after]))));
      renderProposal();
      return;
    }
    const after = Object.assign({}, state.snapshot);
    changes.filter(c => D.ALLOWED_FIELDS.includes(c.field)).forEach(c => {
      after[c.field] = c.after;
      lines.push(`${$("optDryRun").checked ? "DRY-RUN would write" : "WRITE"} ${state.dealId}.${c.field}: "${c.before}" → "${c.after}"  key=call:${state.dealId}:${lastRun.at.slice(0, 19)}`);
    });
    if (!changes.length) lines.push(`NOOP ${state.dealId}: nothing to write`);
    log(lines);
    if (!$("optDryRun").checked) { $("curStage").value = after.dealstage; $("curNext").value = after.next_step; $("curNextDate").value = after.next_step_date; }
    state.decided = (edited ? "Edited and approved" : "Approved") + ($("optDryRun").checked ? ". Dry-run: logged, not written." : ". Written to HubSpot (simulated).");
    renderProposal();
    const flags = D.riskFlags(state.model, after, opts());
    lastRun.flags = flags;
    $("risks").innerHTML = flags.length ? flags.map(f => `<div class="risk">⚠ ${esc(state.dealId)}: ${esc(f)}</div>`).join("") : `<div class="risk ok">No at-risk flags for ${esc(state.dealId)}.</div>`;
  }
  function log(lines) {
    const el = $("log");
    const prefix = new Date().toLocaleTimeString() + "  ";
    el.textContent = (el.textContent === "(empty)" ? "" : el.textContent + "\n") + lines.map(l => prefix + l).join("\n");
  }

  // ---------- notes ----------
  const AREAS = Array.from($("nArea").options).map(o => o.value);
  $("qArea").innerHTML = AREAS.map(a => `<option>${a}</option>`).join("");
  const loadNotes = () => { try { return JSON.parse(localStorage.getItem(NOTES_KEY)) || []; } catch (e) { return []; } };
  const saveNotes = n => { localStorage.setItem(NOTES_KEY, JSON.stringify(n)); renderNotes(); };

  function addNote(n) {
    const notes = loadNotes();
    notes.unshift(Object.assign({ id: Date.now().toString(36), at: new Date().toISOString(), status: "open" }, n));
    saveNotes(notes);
  }
  $("noteForm").addEventListener("submit", e => {
    e.preventDefault();
    addNote({ type: $("nType").value, area: $("nArea").value, title: $("nTitle").value.trim(), body: $("nBody").value.trim(), priority: $("nPri").value, run: $("nAttach").checked ? lastRun : null });
    $("nTitle").value = ""; $("nBody").value = "";
  });
  $("fabNote").addEventListener("click", () => { $("qTitle").value = ""; $("qBody").value = ""; $("qArea").value = "Score"; $("quickNote").showModal(); });
  $("quickNote").addEventListener("close", () => {
    if ($("quickNote").returnValue === "save" && $("qTitle").value.trim())
      addNote({ type: $("qType").value, area: $("qArea").value, title: $("qTitle").value.trim(), body: $("qBody").value.trim(), priority: "Next", run: lastRun });
  });
  $("fType").addEventListener("change", renderNotes);

  function renderNotes() {
    const all = loadNotes();
    $("noteCount").textContent = all.filter(n => n.status !== "done").length;
    const f = $("fType").value;
    const notes = all.filter(n => !f || n.type === f);
    $("notes").innerHTML = notes.length ? notes.map(n => `
      <div class="note" data-id="${esc(n.id)}">
        <div class="note-h"><div><h3>${n.status === "done" ? "<s>" + esc(n.title) + "</s>" : esc(n.title)}</h3>
          <div class="meta">${esc(n.type)} · ${esc(n.area)} · ${esc(n.priority)} · ${new Date(n.at).toLocaleString()}</div></div>
          <div class="btns"><button class="btn small" data-act="ticket">Copy as ticket</button><button class="btn small" data-act="done">${n.status === "done" ? "Reopen" : "Done"}</button><button class="btn small danger" data-act="del">Delete</button></div></div>
        ${n.body ? `<p>${esc(n.body)}</p>` : ""}
        ${n.run ? `<details><summary>Attached run (${esc(n.run.dealId)}${n.run.total != null ? ", " + n.run.total + "/21" : ""})</summary><pre>${esc(JSON.stringify(n.run, null, 2))}</pre></details>` : ""}
      </div>`).join("") : `<div class="empty">No notes yet. Run a call, then hit <b>+ Idea</b> when something looks off or could be better.</div>`;
  }
  $("notes").addEventListener("click", e => {
    const btn = e.target.closest("button[data-act]"); if (!btn) return;
    const id = btn.closest(".note").dataset.id;
    const notes = loadNotes(); const n = notes.find(x => x.id === id); if (!n) return;
    if (btn.dataset.act === "del") { saveNotes(notes.filter(x => x.id !== id)); return; }
    if (btn.dataset.act === "done") { n.status = n.status === "done" ? "open" : "done"; saveNotes(notes); return; }
    if (btn.dataset.act === "ticket") {
      navigator.clipboard.writeText(toTicket(n)).then(() => { btn.textContent = "Copied"; setTimeout(() => btn.textContent = "Copy as ticket", 1500); });
    }
  });
  function toTicket(n) {
    return `## ${n.title}\n\nLabel: project:frisco · ${n.type.toLowerCase()} · area: ${n.area} · priority: ${n.priority}\n\n${n.body || ""}\n` +
      (n.run ? `\nFound in the playground on ${n.run.dealId} (score ${n.run.total ?? "n/a"}/21).\nLetters: ${n.run.letters || "n/a"}\nProposal: ${n.run.proposal || "n/a"}\n` : "");
  }
  function download(name, text, type) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  const stamp = () => new Date().toISOString().slice(0, 10);
  $("exportMd").addEventListener("click", () => download(`frisco-ideas-${stamp()}.md`, `# Frisco playground ideas (${stamp()})\n\n` + loadNotes().map(toTicket).join("\n---\n\n"), "text/markdown"));
  $("exportJson").addEventListener("click", () => download(`frisco-ideas-${stamp()}.json`, JSON.stringify(loadNotes(), null, 2), "application/json"));
  $("importJson").addEventListener("change", e => {
    const file = e.target.files[0]; if (!file) return;
    file.text().then(t => {
      const incoming = JSON.parse(t);
      if (!Array.isArray(incoming)) throw new Error("not a list");
      const notes = loadNotes(); const ids = new Set(notes.map(n => n.id));
      incoming.filter(n => n && n.id && n.title && !ids.has(n.id)).forEach(n => notes.push(n));
      saveNotes(notes);
    }).catch(() => alert("That file isn't a Frisco notes export."));
    e.target.value = "";
  });
  renderNotes();

  // ---------- coverage calculator ----------
  const COV_IDS = ["covQuota", "covDeal", "covWin", "covCycle", "covWeeks"];
  const money = n => "\u0024" + Math.round(n).toLocaleString("en-US");
  function renderCoverage() {
    const vals = COV_IDS.map(id => $(id).value);
    if (vals.every(v => v === "")) { $("covOut").innerHTML = '<p class="muted">Fill in the inputs to see the result.</p>'; return; }
    const r = D.coverage({ quota: vals[0], avgDeal: vals[1], winRate: vals[2], cycleDays: vals[3], weeksLeft: vals[4] });
    if (!r.ok) { $("covOut").innerHTML = "<ul>" + r.errors.map(e => `<li>${esc(e)}</li>`).join("") + "</ul>"; return; }
    let html = `<dl class="cov"><dt>Pipeline needed</dt><dd>${money(r.pipelineNeeded)} <span class="muted">(${r.coverageRatio.toFixed(1)}x quota)</span></dd>` +
      `<dt>Deals needed</dt><dd>${r.dealsNeeded.toLocaleString("en-US")}</dd>` +
      `<dt>Weekly pipeline to create</dt><dd>${money(r.weeklyPipeline)}</dd></dl>`;
    if (r.cycleFits === false) html += '<p class="hint">Heads up: the sales cycle is longer than the time left, so new pipeline will likely close next quarter.</p>';
    $("covOut").innerHTML = html;
  }
  COV_IDS.forEach(id => $(id).addEventListener("input", renderCoverage));
  $("covForm").addEventListener("submit", e => e.preventDefault());

  // ---------- installable app ----------
  if ("serviceWorker" in navigator) window.addEventListener("load", () => navigator.serviceWorker.register("sw.js").catch(() => {}));
})();
