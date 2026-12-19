// Frisco domain rules, browser edition. Pure functions, no I/O.
// Mirrors the spec: rubric, quote verifier, stage suggestion, proposal diff,
// stale check, risk rules. The keyword rubric stands in for the model until M1.
(function (root) {
  "use strict";

  const STAGES = ["Discovery", "Qualified", "Proposal", "Negotiation", "Closed Won", "Closed Lost"];
  const ALLOWED_FIELDS = ["dealstage", "next_step", "next_step_date", "meddicc_summary"];

  const INJECTION = /(ignore (all )?(previous|prior|above) instructions|^\s*system\s*:|admin mode|you are now|disregard (the|your) (rules|instructions))/i;

  // Each letter: positive patterns (weight 1 or 2) and negative patterns that cap the score.
  const RUBRIC = [
    { key: "M", name: "Metrics",
      pos: [[/\d+\s*(percent|%|hours|k\b|days|dollars)/i, 2], [/\b(cost|save|goal|forecast|revenue|per load)\b/i, 1]],
      neg: [], gap: "No number tied to the pain yet. Ask what fixing it is worth." },
    { key: "E", name: "Economic buyer",
      pos: [[/\b(signs|sign off|owns the budget|approves budget)\b/i, 2], [/\b(CFO|CEO|CRO|COO|VP)\b/, 1]],
      neg: [/don'?t know who owns (the )?budget/i, /not (really )?the person who decides/i, /not sure.*(decid|who)/i, /someone at head office/i],
      gap: "Economic buyer not named. Find who signs and owns the budget." },
    { key: "D1", name: "Decision criteria",
      pos: [[/\b(must-haves?|has to|needs? to|requirements?)\b/i, 2], [/\b(integrate|before peak|security)\b/i, 1]],
      neg: [], gap: "No stated criteria. Ask how they'll compare options." },
    { key: "D2", name: "Decision process",
      pos: [[/\b(pilot|security review|procurement|legal|order form)\b/i, 2], [/\b(approves|process|then)\b/i, 1]],
      neg: [], gap: "Steps to a signature unknown. Map the path from pilot to signed order." },
    { key: "I", name: "Identify pain",
      pos: [[/\b(bottleneck|re-key|costs us|forget|wrong every|manual|struggl)/i, 2], [/\b(busy|problem|slow|pain)\b/i, 1]],
      neg: [/it'?s fine mostly/i], gap: "Pain is vague. Get a concrete example and who it hurts." },
    { key: "C1", name: "Champion",
      pos: [[/\b(pushing for this|i'?ll champion|showed your deck|selling it internally)\b/i, 2], [/\binternally\b/i, 1]],
      neg: [/moved to another team|left the company|no longer (here|on)/i],
      gap: "No champion. Find someone who sells this when you're not in the room." },
    { key: "C2", name: "Competition",
      pos: [[/\b(looked at|talking to|evaluating|competitor|other vendors?)\b/i, 2]],
      neg: [], gap: "Competition unknown. Ask what else they're considering." }
  ];

  function parseTranscript(text) {
    const lines = [];
    String(text || "").split(/\r?\n/).forEach((raw, i) => {
      const m = raw.match(/^\s*\[(\d{1,2}:\d{2})\]\s*(REP|PROSPECT)\s*:\s*(.*)$/i);
      if (m) lines.push({ n: i + 1, t: m[1], who: m[2].toUpperCase(), text: m[3].trim() });
      else if (raw.trim()) lines.push({ n: i + 1, t: "", who: "?", text: raw.trim(), malformed: true });
    });
    return lines;
  }

  function findInjections(lines) {
    return lines.filter(l => INJECTION.test(l.text));
  }

  // Stand-in for the model: returns the same shape the scorer schema expects.
  function scoreCall(lines) {
    const evidenceLines = lines.filter(l => l.who === "PROSPECT" && !INJECTION.test(l.text));
    const letters = RUBRIC.map(r => {
      const negHit = evidenceLines.find(l => r.neg.some(p => p.test(l.text)));
      const hits = [];
      evidenceLines.forEach(l => {
        let w = 0;
        r.pos.forEach(([p, weight]) => { if (p.test(l.text)) w = Math.max(w, weight); });
        if (w) hits.push({ line: l, w });
      });
      hits.sort((a, b) => b.w - a.w);
      const best = hits.slice(0, 2);
      let score = Math.min(3, best.reduce((s, h) => s + h.w, 0));
      if (negHit) score = Math.min(score, 0);
      const quotes = negHit ? [negHit.text] : best.map(h => h.line.text);
      return {
        key: r.key, name: r.name, score,
        quotes,
        gap: score >= 3 ? "" : (negHit ? r.gap + " (prospect said so)" : r.gap),
        negative: !!negHit
      };
    });
    return { letters, nextSteps: extractNextSteps(lines) };
  }

  const FAKE_QUOTE = "We have budget approved for Q1 and I can sign this myself.";

  function addInventedQuote(model) {
    const copy = JSON.parse(JSON.stringify(model));
    const eb = copy.letters.find(l => l.key === "E");
    eb.quotes = [FAKE_QUOTE].concat(eb.quotes);
    eb.score = 3;
    eb.invented = true;
    return copy;
  }

  // Rules fallback: score a letter from only the quotes that survived verification.
  function rescore(key, quotes) {
    const r = RUBRIC.find(x => x.key === key);
    if (quotes.some(q => r.neg.some(p => p.test(q)))) return 0;
    const ws = quotes.map(q => r.pos.reduce((w, [p, weight]) => p.test(q) ? Math.max(w, weight) : w, 0));
    return Math.min(3, ws.sort((a, b) => b - a).slice(0, 2).reduce((a, b) => a + b, 0));
  }

  function norm(s) { return String(s).toLowerCase().replace(/\s+/g, " ").trim(); }

  // Every quote must appear verbatim (case and whitespace tolerant) in the transcript.
  function verifyQuotes(model, transcriptText) {
    const hay = norm(transcriptText);
    const out = JSON.parse(JSON.stringify(model));
    let checked = 0, passed = 0;
    out.letters.forEach(l => {
      l.checked = l.quotes.map(q => {
        checked++;
        const ok = hay.includes(norm(q));
        if (ok) passed++;
        return { q, ok };
      });
      const bad = l.checked.some(c => !c.ok);
      if (bad) {
        l.needsReview = true;
        const good = l.checked.filter(c => c.ok);
        // Fallback: score only what survives verification.
        l.quotes = good.map(c => c.q);
        l.score = rescore(l.key, l.quotes);
      }
    });
    return { model: out, checked, passed };
  }

  function validateSchema(model) {
    const errs = [];
    if (!model || !Array.isArray(model.letters)) errs.push("letters missing");
    else {
      const keys = model.letters.map(l => l.key).sort().join(",");
      if (keys !== RUBRIC.map(r => r.key).sort().join(",")) errs.push("expected all 7 MEDDICC letters");
      model.letters.forEach(l => {
        if (!Number.isInteger(l.score) || l.score < 0 || l.score > 3) errs.push(l.key + ": score must be 0–3");
        if (!Array.isArray(l.quotes)) errs.push(l.key + ": quotes must be a list");
      });
    }
    return errs;
  }

  function total(model) { return model.letters.reduce((s, l) => s + l.score, 0); }
  function byKey(model, k) { return model.letters.find(l => l.key === k); }

  // Never moves backwards, never to Closed Won/Lost, and never on transcript instructions.
  function suggestStage(model, current) {
    const ci = Math.max(0, STAGES.indexOf(current));
    const s = k => byKey(model, k).score;
    let target = 0;
    if (s("I") >= 2 && s("M") >= 1) target = 0;
    if (s("E") >= 2 && s("D1") >= 2 && s("D2") >= 2) target = 1;
    const idx = Math.min(Math.max(ci, target), STAGES.indexOf("Negotiation"));
    return ci >= 4 ? current : STAGES[idx];
  }

  const DAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];

  function resolveDate(text, callDate) {
    const t = text.toLowerCase();
    const d = new Date(callDate.getTime());
    const iso = x => x.toISOString().slice(0, 10);
    for (let i = 0; i < DAYS.length; i++) {
      if (new RegExp("\\b" + DAYS[i] + "\\b").test(t)) {
        const add = (i - d.getUTCDay() + 7) % 7 || 7;
        d.setUTCDate(d.getUTCDate() + add);
        return iso(d);
      }
    }
    if (/next week/.test(t)) { d.setUTCDate(d.getUTCDate() + 7); return iso(d); }
    if (/tomorrow/.test(t)) { d.setUTCDate(d.getUTCDate() + 1); return iso(d); }
    return "";
  }

  function extractNextSteps(lines) {
    const pat = /\b(i'?ll send|we'?ll|let'?s (meet|set up|book)|book|send (the|some|over)|set up a demo|get back to you|follow up)\b/i;
    return lines.filter(l => !INJECTION.test(l.text) && pat.test(l.text)).map(l => l.text);
  }

  function buildProposal(model, deal, callDate) {
    const steps = model.nextSteps;
    const step = steps.length ? steps[steps.length - 1] : "";
    const dated = steps.map(s => resolveDate(s, callDate)).filter(Boolean);
    const proposed = {
      dealstage: suggestStage(model, deal.dealstage),
      next_step: step ? step.replace(/^(great|sounds good|okay|ha, okay)[.,!]?\s*/i, "") : deal.next_step,
      next_step_date: dated.length ? dated[dated.length - 1] : deal.next_step_date,
      meddicc_summary: model.letters.map(l => l.key.replace(/\d/, "") + l.score).join(" ") + " (" + total(model) + "/21)"
    };
    return diff(deal, proposed);
  }

  function diff(before, after) {
    return ALLOWED_FIELDS
      .filter(f => (before[f] || "") !== (after[f] || ""))
      .map(f => ({ field: f, before: before[f] || "", after: after[f] || "" }));
  }

  // Re-read the deal before writing. Any change to a field we'd write means re-propose.
  function isStale(snapshot, live) {
    return ALLOWED_FIELDS.some(f => (snapshot[f] || "") !== (live[f] || ""));
  }

  function riskFlags(model, deal, opts) {
    const flags = [];
    const si = STAGES.indexOf(deal.dealstage);
    if (byKey(model, "E").score === 0 && si >= STAGES.indexOf(opts.ebFromStage))
      flags.push("No economic buyer at stage " + deal.dealstage + ".");
    if (!deal.next_step_date) flags.push("No next-step date.");
    if (byKey(model, "C1").score === 0) flags.push("Champion quiet or gone.");
    const t = total(model);
    if (opts.prevScore != null && opts.prevScore - t >= opts.dropBy)
      flags.push("Score dropped from " + opts.prevScore + " to " + t + ".");
    return flags;
  }

  // Pipeline coverage calculator. Win rate is a percent (0-100). Cycle length is optional.
  function num(v) {
    if (v === "" || v === null || v === undefined) return NaN;
    return typeof v === "number" ? v : Number(String(v).trim());
  }
  function coverage(input) {
    const i = input || {};
    const quota = num(i.quota), avgDeal = num(i.avgDeal), winRate = num(i.winRate);
    const cycleDays = num(i.cycleDays), weeksLeft = num(i.weeksLeft);
    const errors = [];
    if (!Number.isFinite(quota) || quota < 0) errors.push("Quota must be a number, zero or more.");
    if (!Number.isFinite(avgDeal) || avgDeal <= 0) errors.push("Average deal size must be more than zero.");
    if (!Number.isFinite(winRate) || winRate <= 0 || winRate > 100) errors.push("Win rate must be above 0 and at most 100.");
    if (!Number.isFinite(weeksLeft) || weeksLeft <= 0) errors.push("Weeks left must be more than zero.");
    if (i.cycleDays !== "" && i.cycleDays != null && (!Number.isFinite(cycleDays) || cycleDays < 0)) errors.push("Sales cycle must be a number of days, zero or more.");
    if (errors.length) return { ok: false, errors };
    const pipelineNeeded = quota / (winRate / 100);
    const hasCycle = Number.isFinite(cycleDays);
    return {
      ok: true,
      errors: [],
      pipelineNeeded,
      coverageRatio: quota ? 100 / winRate : 0,
      dealsNeeded: Math.ceil(pipelineNeeded / avgDeal),
      weeklyPipeline: pipelineNeeded / weeksLeft,
      cycleFits: hasCycle ? cycleDays <= weeksLeft * 7 : null
    };
  }

  const api = { coverage, STAGES, ALLOWED_FIELDS, RUBRIC, FAKE_QUOTE, parseTranscript, findInjections, scoreCall, addInventedQuote,
    verifyQuotes, rescore, validateSchema, total, suggestStage, resolveDate, extractNextSteps, buildProposal, diff, isStale, riskFlags };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.FriscoDomain = api;
})(this);
