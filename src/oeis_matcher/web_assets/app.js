(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const node = (tag, className, text) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = String(text);
    return element;
  };

  const workflows = $$(".sidebar nav [data-view]");
  const sequenceMinimum = { match: 3, tsearch: 3, combo: 3, analyze: 3, affine: 5, bwindow: 1 };
  const sectionDefinitions = [
    ["matches", "Matches", "match"],
    ["exact_matches", "Direct matches", "exact"],
    ["affine_matches", "Exact affine matches", "affine"],
    ["transform_matches", "Transform matches", "transform"],
    ["similarity", "Similarity candidates", "similarity"],
    ["combinations", "Linear pairs", "combo"],
    ["triple_combinations", "Linear triples", "combo"],
    ["modclass_combinations", "Mod-class decompositions", "modclass"],
    ["pointwise_combinations", "Pointwise decompositions", "pointwise"],
    ["convolution_combinations", "Convolution decompositions", "convolution"],
    ["results", "Trial results", "trial"]
  ];
  const state = {
    activeJob: null, activeForm: null, cancellingJob: null, pollTimer: null, lastJob: null,
    investigation: null, investigationRun: null, investigationParent: null,
  };

  $$("#analyze-expert-controls label[data-help]").forEach(label => {
    const control = $("input, textarea, select", label);
    if (control) control.setAttribute("aria-description", label.dataset.help);
    const tooltip = node("span", "control-help", label.dataset.help);
    tooltip.setAttribute("aria-hidden", "true");
    label.append(tooltip);
  });

  async function request(path, options = {}) {
    if (options.method === "POST" || options.method === "DELETE") {
      const { token } = await request("/api/session");
      options = { ...options, headers: { ...options.headers, "X-OEIS-Token": token } };
    }
    const response = await fetch(path, { cache: "no-store", ...options });
    const text = await response.text();
    let payload = null;
    if (text) {
      try { payload = JSON.parse(text); }
      catch { payload = text; }
    }
    if (!response.ok) {
      const message = payload && typeof payload === "object" ? payload.error : payload;
      throw new Error(message || `Request failed (${response.status})`);
    }
    return payload;
  }

  function toast(message, kind = "ok") {
    const item = node("div", `toast${kind === "error" ? " error" : ""}`, message);
    $("#toasts").append(item);
    window.setTimeout(() => item.remove(), 4200);
  }

  function switchView(name, focus = false) {
    const view = $(`#view-${name}`);
    if (!view) return;
    $$(".view").forEach(element => element.classList.toggle("active", element === view));
    workflows.forEach(button => {
      if (button.classList.toggle("active", button.dataset.view === name)) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    });
    const investigationId = name === "investigations" ? state.investigation?.id : null;
    window.history.replaceState(null, "", `#${name}${investigationId ? "/" + investigationId : ""}`);
    if (name === "investigations") {
      $("#results").hidden = true;
      loadInvestigations().catch(error => toast(error.message, "error"));
    }
    if (focus) window.setTimeout(() => $("textarea, input", view)?.focus(), 0);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function termCount(text) {
    if (!text.trim()) return "0 terms";
    if (/(^|\s)[a-z-]+(?:@\d+)?:/i.test(text)) return "Fielded query";
    const tokens = text.trim().split(/[\s,]+/).filter(Boolean);
    const unknown = tokens.filter(token => token === "?" || token === "*").length;
    const invalid = tokens.filter(token => !/^[+-]?\d+$/.test(token) && token !== "?" && token !== "*").length;
    return `${tokens.length} terms${unknown ? ` · ${unknown} unknown` : ""}${invalid ? ` · ${invalid} invalid` : ""}`;
  }

  function updateTermCount(textarea) {
    const field = textarea.closest(".sequence-field");
    if (!field) return;
    const output = $(".term-count", field);
    if (output) output.textContent = `${termCount(textarea.value)}${textarea.id === "combo-sequence" ? " · five or more recommended" : ""}`;
  }

  function buildArgs(form) {
    const args = [];
    const positionals = $$('[data-positional]', form).map(input => input.value.trim()).filter(Boolean);
    const preset = $('input[name="preset"]:checked', form);
    if (preset) args.push(`--${preset.value}`);
    $$('[data-flag]', form).forEach(input => {
      const flag = input.dataset.flag;
      if (!flag) return;
      if (input.type === "checkbox") {
        if (input.checked) args.push(flag);
      } else if (input.value.trim() !== "") {
        args.push(`${flag}=${input.value.trim()}`);
      }
    });
    if (form.dataset.command === "analyze") {
      [["--pointwise-ops", "--pointwise-limit", "10"], ["--convolution-ops", "--convolution-limit", "5"]].forEach(([opsFlag, limitFlag, fallback]) => {
        const ops = $(`[data-flag="${opsFlag}"]`, form);
        const limit = $(`[data-flag="${limitFlag}"]`, form);
        if (ops?.value.trim() && !limit?.value.trim()) args.push(`${limitFlag}=${fallback}`);
      });
    }
    $$('[data-unchecked-flag]', form).forEach(input => {
      if (!input.checked && input.dataset.uncheckedFlag) args.push(input.dataset.uncheckedFlag);
    });
    if (positionals.length) args.push("--", ...positionals);
    return args;
  }

  function isFieldedMatch(command, text) {
    return command === "match" && /(?:^|\s)(?:id|name|formula|keyword|sign|monotonic|has-?formula|contains|excludes|term@\d+):/i.test(text);
  }

  function validateSearchInput(form) {
    const command = form.dataset.command;
    const minimum = sequenceMinimum[command];
    if (!minimum) return true;
    if (command === "analyze") {
      const checkpoint = $('[data-flag="--checkpoint"]', form);
      checkpoint.setCustomValidity("");
      if ($('[data-flag="--resume"]', form)?.checked && !checkpoint.value.trim()) {
        checkpoint.setCustomValidity("Choose a checkpoint name before resuming.");
        checkpoint.reportValidity();
        return false;
      }
    }
    const input = $("[data-positional]", form);
    const text = input.value.trim();
    input.setCustomValidity("");
    if (isFieldedMatch(command, text)) return true;
    const tokens = text.split(/[\s,]+/).filter(Boolean);
    const exactOnly = command === "affine" || command === "bwindow";
    const invalid = tokens.filter(token => !/^[+-]?\d+$/.test(token) && (exactOnly || (token !== "?" && token !== "*")));
    const wildcards = tokens.filter(token => token === "?" || token === "*").length;
    let message = "";
    if (invalid.length) message = `Invalid term${invalid.length === 1 ? "" : "s"}: ${invalid.slice(0, 3).join(", ")}. Use ${exactOnly ? "integers" : "integers, ? or *"}.`;
    else if (tokens.length < minimum) message = `Enter at least ${minimum} sequence term${minimum === 1 ? "" : "s"}.`;
    else if (wildcards > 3) message = "Use at most 3 unknown terms.";
    else if (wildcards / tokens.length > 0.5) message = "Unknown terms cannot be more than half of the sequence.";
    if (!message) return true;
    input.setCustomValidity(message);
    input.reportValidity();
    return false;
  }

  function setFormRunning(form, running) {
    if (!form) return;
    const submit = $('[type="submit"]', form);
    if (submit) {
      submit.disabled = running;
      submit.classList.toggle("running", running);
    }
    form.setAttribute("aria-busy", String(running));
  }

  function showProgress(job) {
    $("#job-panel").hidden = false;
    $("#job-title").textContent = `${job.command} is running…`;
    if (job.cancel_requested || state.cancellingJob === job.id) {
      showStopping();
    } else {
      $("#cancel-job").disabled = false;
      const elapsed = Math.max(0, Math.floor((Date.now() - Date.parse(job.started_at || job.created_at)) / 1000));
      const stage = job.progress?.stage.replaceAll("_", " ");
      const activity = stage && (job.progress.kind === "stage_end" ? `Finished ${stage}` : `Running ${stage}`);
      $("#job-detail").textContent = activity ? `${activity} · ${elapsed}s elapsed` : `${elapsed}s elapsed`;
    }
  }

  function showStopping() {
    $("#cancel-job").disabled = true;
    $("#job-detail").textContent = "Stopping…";
  }

  async function startJob(form, argsOverride = null) {
    if (!validateSearchInput(form) || !form.reportValidity()) return;
    return submitJob(form, form.dataset.command, argsOverride || buildArgs(form));
  }

  async function submitJob(form, command, args, attachment = {}) {
    if (state.activeJob || state.activeForm) return toast("Another local job is already running.", "error");
    state.activeForm = form;
    setFormRunning(form, true);
    $("#results").hidden = true;
    try {
      const job = await post("/api/jobs", { command, args, ...attachment });
      state.activeJob = job.id;
      showProgress(job);
      pollJob(job.id);
    } catch (error) {
      setFormRunning(form, false);
      state.activeForm = null;
      toast(error.message, "error");
    }
  }

  async function pollJob(id) {
    if (state.activeJob !== id) return;
    clearTimeout(state.pollTimer);
    try {
      const job = await request(`/api/jobs/${encodeURIComponent(id)}`);
      if (state.activeJob !== id) return;
      if (job.status === "running") {
        showProgress(job);
        state.pollTimer = window.setTimeout(() => pollJob(id), 650);
        return;
      }
      finishJob(job);
    } catch (error) {
      if (state.activeJob !== id) return;
      state.activeJob = null;
      state.cancellingJob = null;
      setFormRunning(state.activeForm, false);
      state.activeForm = null;
      $("#job-panel").hidden = true;
      toast(error.message, "error");
    }
  }

  function finishJob(job) {
    if (state.activeJob !== job.id) return;
    clearTimeout(state.pollTimer);
    $("#job-panel").hidden = true;
    setFormRunning(state.activeForm, false);
    state.activeForm = null;
    state.activeJob = null;
    state.cancellingJob = null;
    if (job.investigation_id && !job.investigation_save_error && $("#view-investigations").classList.contains("active")) {
      if (!state.investigation || state.investigation.id === job.investigation_id) {
        openInvestigation(job.investigation_id, job.id).catch(error => toast(error.message, "error"));
      }
    } else {
      showJobResult(job);
      if (job.investigation_save_error) toast(`Run not saved: ${job.investigation_save_error}`, "error");
    }
    addHistory(job);
    if (job.status === "failed") {
      const reported = job.output && typeof job.output === "object" ? job.output.refresh?.error || job.output.error : null;
      const message = typeof reported === "string" ? reported : reported?.message;
      toast(message || job.stderr?.trim() || `${job.command} failed.`, "error");
    }
    if (["status", "sync", "build-index", "optimize-db", "affine-index"].includes(job.command)) loadStatus();
  }

  function displayValue(value) {
    if (value === null || value === undefined || value === "") return "—";
    if (typeof value === "boolean") return value ? "yes" : "no";
    if (typeof value === "number") return Number.isInteger(value) ? value.toLocaleString() : String(Number(value.toPrecision(5)));
    if (Array.isArray(value)) return value.map(displayValue).join(", ");
    if (typeof value === "object") return JSON.stringify(value);
    return String(value);
  }

  function validId(value) { return typeof value === "string" && /^A\d{6}$/.test(value); }

  function appendId(parent, id) {
    if (!validId(id)) {
      parent.append(document.createTextNode(String(id)));
      return;
    }
    const link = node("a", "", id);
    link.href = `https://oeis.org/${id}`;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    parent.append(link);
  }

  function appendDetails(parent, values) {
    const entries = Object.entries(values).filter(([, value]) => value !== null && value !== undefined && value !== "" && (!Array.isArray(value) || value.length));
    if (!entries.length) return;
    const details = node("details", "result-details");
    details.append(node("summary", "", "Details"));
    const body = node("div", "detail-list");
    entries.forEach(([label, value]) => {
      const row = node("div");
      row.append(node("b", "", label.replaceAll("_", " ")), node("span", "", typeof value === "object" ? JSON.stringify(value) : displayValue(value)));
      body.append(row);
    });
    details.append(body);
    parent.append(details);
  }

  function evidenceSummary(row) {
    const evidence = row.evidence;
    const validation = row.validation || evidence;
    const parts = [];
    if (evidence?.checked_terms != null) {
      const transformed = evidence.comparison_space === "transformed_query";
      const space = transformed ? "transformed" : "input";
      if (transformed) {
        const compared = evidence.compared_terms;
        parts.push(evidence.agreement === "exact"
          ? `${compared} transformed terms match exactly`
          : `${evidence.agreement} over ${compared} transformed terms`);
      } else {
        parts.push(`${evidence.checked_terms}/${evidence.query_terms} input terms checked`, evidence.agreement);
      }
      if (evidence.query_start > 0) parts.push(`from ${space} position ${evidence.query_start + 1}`);
      if (evidence.first_disagreement != null) parts.push(`first disagreement at ${space} position ${evidence.first_disagreement + 1}`);
    }
    if (validation?.holdout_terms > 0) {
      const passed = validation.holdout_passed ?? validation.holdout_matched;
      if (validation.fit_terms != null) parts.push(`Fit on ${validation.fit_terms} terms`);
      parts.push(`${passed}/${validation.holdout_terms} held-out predictions passed`);
    }
    return parts.join(" · ");
  }

  function appendTransformDetails(parent, row) {
    if (row.transform_quality?.reason) {
      parent.append(node("p", "result-evidence", row.transform_quality.reason));
    }
    if (!row.transform_steps?.length) return;
    const details = node("details", "transform-details");
    details.append(node("summary", "", "Transform steps"));
    const steps = node("ol", "transform-list");
    row.transform_steps.forEach(step => {
      const item = node("li");
      item.append(node("strong", "", step.description), ` · ${step.input_length} → ${step.output_length} terms`);
      if (step.output_preview?.length) {
        const suffix = step.output_preview.length < step.output_length ? ", …" : "";
        item.append(node("div", "terms", step.output_preview.join(", ") + suffix));
      }
      if (step.reason && step.reason !== row.transform_quality?.reason) {
        item.append(node("p", "result-evidence", step.reason));
      }
      steps.append(item);
    });
    details.append(steps);
    parent.append(details);
  }

  function appendAlternativeRoutes(parent, { alternatives, omitted_alternatives: omitted }) {
    if (!alternatives?.length) return;
    const details = node("details", "transform-details");
    const count = omitted ? `${alternatives.length} shown, ${omitted} omitted` : alternatives.length;
    details.append(node("summary", "", `Alternative routes (${count})`));
    details.addEventListener("toggle", () => {
      const list = node("ol", "transform-list");
      alternatives.forEach(route => {
        const item = node("li");
        item.append(node("p", "expression", route.explanation || route.transform_desc));
        const evidence = [`${route.match_type} @ ${route.offset}`, evidenceSummary(route)];
        item.append(node("p", "result-evidence", evidence.filter(Boolean).join(" · ")));
        appendTransformDetails(item, route);
        list.append(item);
      });
      details.append(list);
    }, { once: true });
    parent.append(details);
  }

  function makeResultCard(row, index, fallbackFamily) {
    const isSearch = fallbackFamily === "search";
    const card = node("article", "result-card");
    card.append(node("div", "rank", row.rank ?? index + 1));
    const main = node("div", "result-main");
    const kicker = node("div", "result-kicker");
    const family = row.family || (row.transform || row.transform_desc ? "transform" : null);
    if (family && family !== fallbackFamily) {
      const familyText = family.replace(/[_-]/g, " ");
      kicker.append(node("span", `family ${familyText.split(" ")[0]}`, familyText));
    }
    const scoreParts = [];
    if (!isSearch && row.score != null) scoreParts.push(`score ${displayValue(row.score)}`);
    if (row.corr != null) scoreParts.push(`corr ${displayValue(row.corr)}`);
    if (row.ok !== undefined) scoreParts.push(row.ok ? "passed" : "failed");
    if (scoreParts.length) kicker.append(node("span", "score", scoreParts.join(" · ")));
    if (kicker.childNodes.length) main.append(kicker);

    const identities = (row.ids ?? [row.id])
      .map((id, i) => [id, row.names?.[i] ?? row.name])
      .filter(([id]) => validId(id));
    const title = node("h4");
    const isCombination = identities.length > 1 && row.expression;
    const identity = isCombination ? node("p", "expression") : title;
    if (isCombination) title.textContent = row.expression;
    if (!identities.length) {
      title.textContent = row.title || row.kind || row.name || row.expression || row.status || "Result";
    }
    identities.forEach(([id, name], index) => {
      if (index) identity.append(" · ");
      appendId(identity, id);
      if (name) identity.append(` — ${name}`);
    });
    main.append(title);
    if (isCombination) main.append(identity);
    if (isSearch) {
      const scores = node("div", "search-scores");
      for (const [key, label] of [["discovery", "Discovery"], ["notability", "Notability"], ["balanced", "Balanced"]]) {
        const badge = node("span", key === state.lastJob.output.ranking ? "selected" : "");
        badge.append(node("b", "", label), ` ${displayValue(row[key])}/100`);
        scores.append(badge);
      }
      main.append(scores);

      const structure = row.evidence?.structure;
      const hints = row.evidence?.connections?.families;
      const summary = [structure?.model || structure?.status];
      if (structure?.model) summary.push(`${structure.holdout_passed}/${structure.holdout_terms} held-out predictions passed`);
      if (hints?.length) summary.push(`Domain hints: ${hints.join(", ")}`);
      const text = summary.filter(Boolean).join(" · ");
      if (text) main.append(node("p", "search-evidence", text));
    }

    const evidence = evidenceSummary(row);
    if (evidence) main.append(node("p", "result-evidence", evidence));
    if (row.reason) main.append(node("p", "result-evidence", row.reason));
    if (row.related_id) {
      const related = node("p", "search-evidence", "Related: ");
      appendId(related, row.related_id);
      if (row.related_name) related.append(` — ${row.related_name}`);
      main.append(related);
    }
    const expression = row.explanation || row.expression || row.symbolic || row.transform || row.transform_desc || row.evidence?.structure?.quasipolynomial?.formula;
    const shown = new Set([title.textContent]);
    const foldFormula = isSearch || family === "transform";
    for (const [text, style] of [[expression, "expression"], [row.symbolic, "formula"], [!foldFormula && row.formula, "formula"]]) {
      if (text && !shown.has(text)) {
        main.append(node("p", style, text));
        shown.add(text);
      }
    }
    const meta = [];
    if (row.match_type) meta.push(row.offset == null ? row.match_type : `${row.match_type} @ ${row.offset}`);
    for (const [label, value] of Object.entries({
      length: row.length, scale: row.scale, intercept: row.intercept, shift: row.shift,
      offset: row.match_type ? null : row.offset, MSE: row.mse, line: row.line,
      coefficients: row.coeffs, shifts: row.shifts, period: row.period, "index origin": row.index_origin,
      keywords: row.keywords?.length ? row.keywords : null,
    })) {
      if (value != null) meta.push(`${label} ${displayValue(value)}`);
    }
    if (row.end_n != null) meta.push(`b-file n = ${displayValue(row.start_index)}…${displayValue(row.end_n)}`);
    else if (row.n != null) meta.push(`n = ${displayValue(row.n)}`);
    else if (row.start_index != null) meta.push(`fits from n = ${displayValue(row.start_index)}`);
    if (row.status && !shown.has(row.status)) meta.push(row.status);
    if (row.bytes != null) meta.push(formatBytes(row.bytes));
    if (row.path) meta.push(row.path);
    if (row.cached != null) meta.push(row.cached ? "cached" : "fresh scan");
    if (row.scan_seconds != null) meta.push(`${displayValue(row.scan_seconds)}s scan`);
    if (row.elapsed_s != null) meta.push(`${displayValue(row.elapsed_s)}s`);
    if (meta.length) {
      const details = node("div", "meta");
      details.append(...meta.map(value => node("span", "", value)));
      main.append(details);
    }
    const terms = row.combined_terms || row.transformed_terms || row.terms;
    if (Array.isArray(terms) && terms.length) {
      const preview = isSearch ? terms.slice(0, 12) : terms;
      main.append(node("div", "terms", `${preview.map(String).join(", ")}${preview.length < terms.length ? ", …" : ""}`));
    }
    if (row.seeds?.length) main.append(node("p", "search-evidence", `Initial terms: ${row.seeds.join(", ")}`));
    if (row.predictions?.length) main.append(node("div", "terms", `Predicted from a(${row.prediction_start}): ${row.predictions.join(", ")}`));
    if (row.next_terms?.length) main.append(node("div", "terms", `Following terms: ${row.next_terms.join(", ")}`));
    if (row.prediction_groups?.length) {
      const list = node("ul", "prediction-groups");
      row.prediction_groups.forEach(([value, labels]) => {
        const group = node("li");
        group.append(node("strong", "", value), ` — ${labels.join("; ")}`);
        list.append(group);
      });
      main.append(list);
    }
    appendTransformDetails(main, row);
    appendAlternativeRoutes(main, row);
    appendDetails(main, {
      formula: foldFormula ? row.formula : null,
      full_terms: isSearch && terms?.length > 12 ? terms : null,
      evidence: row.evidence,
      validation: row.validation,
      source_terms: row.transformed_terms && row.terms ? row.terms : null,
      component_transforms: row.component_transforms,
      component_terms: row.component_terms,
      candidate_provenance: row.candidate_provenance,
      latex: row.symbolic_latex || row.latex_expression || row.latex,
      url: row.url,
      error: row.error,
      ...row.details
    });
    card.append(main);

    const copy = node("button", "copy-result", "⎘");
    copy.type = "button";
    copy.title = "Copy this result";
    copy.setAttribute("aria-label", copy.title);
    copy.dataset.copyText = expression || row.formula || identities.map(([id]) => id).join(", ") || JSON.stringify(row);
    card.append(copy);
    return card;
  }

  function resultSections(output) {
    if (Array.isArray(output)) return [["Results", output, "result"]];
    if (!output || typeof output !== "object") return [];
    const command = state.lastJob?.command;
    if (command === "search") return output.results?.length ? [["Ranked sequences", output.results, "search"]] : [];
    if (command === "opportunities") return output.results?.length
      ? [["Research leads", output.results.map(row => ({ ...row, family: row.kind })), "opportunity"]]
      : [];
    const sections = [];
    const recommendation = output.next_term?.recommendations?.[0];
    if (recommendation) {
      const labels = new Map(output.next_term.hypotheses.map(({ id, label }) => [id, label]));
      const { index, cost, separated_pairs, groups, unavailable } = recommendation;
      sections.push(["Distinguishing term", [{
        title: `Compute a(${index}) next`,
        status: `Cost ${displayValue(cost)} · Separates ${displayValue(separated_pairs)} explanation pairs`,
        prediction_groups: [
          ...groups.map(({ value, hypotheses }) => [value, hypotheses.map(id => labels.get(id))]),
          ...(unavailable.length ? [["Unavailable", unavailable.map(id => labels.get(id))]] : [])
        ]
      }], "prediction"]);
    }
    if (output.formulas?.length) {
      sections.push(["Discovered formulas", output.formulas.map(({ formula, ...row }) => ({ ...row, expression: formula })), "formula"]);
    }
    if (command === "analyze" && output.quasipolynomial &&
      !output.formulas?.some(row => row.formula === output.quasipolynomial.formula)) {
      const { period, index_origin, formula } = output.quasipolynomial;
      sections.push(["Full-input formula", [{ title: "Quasipolynomial fit", period, index_origin, expression: formula }], "formula"]);
    }
    const preferred = output.ranked_explanations?.length
      ? ["Ranked explanations", output.ranked_explanations]
      : (output.combined_combinations?.length ? ["Combined shortlist", output.combined_combinations] : null);
    if (preferred) sections.push([...preferred, "explanation"]);
    if (output.bfile_extensions?.length) {
      const rows = output.bfile_extensions.map(row => {
        const disagreement = row.first_disagreement;
        const status = [
          `${row.matched_positions} of ${row.checked_positions} terms agree (previously checked: ${row.prior_positions})`,
          disagreement && `Input position ${disagreement.query_index + 1}: expected ${disagreement.expected}, got ${disagreement.observed}`
        ].filter(Boolean).join(" · ");
        return { ...row, status, details: { sources: row.sources, query_start: row.query_start } };
      });
      sections.push(["B-file validations", rows, "bfile"]);
    }
    const windows = command === "bwindow" ? output : output.bfile_windows;
    const summaries = [];
    if (command === "status" && output.refresh) {
      const refresh = output.refresh;
      const title = refresh.ok ? "Snapshot refreshed" : refresh.attempted ? "Refresh failed" : "Snapshot is current";
      summaries.push({ title, status: refresh.error, details: refresh });
    }
    if (command === "bsearch") summaries.push({ title: `Lookup for ${output.value}`, status: `${displayValue(output.total)} sequences`, cached: output.cached, scan_seconds: output.scan_seconds, details: { truncated: output.truncated, ranking: output.ranking, semantics: output.semantics, generation: output.generation } });
    if (windows?.anchor) summaries.push({
      title: "B-file window search", status: `${displayValue(windows.total)} occurrences`,
      scan_seconds: windows.scan_seconds, details: { anchor: windows.anchor, shown: windows.matches.length }
    });
    if (command === "affine-index" && output.signatures != null) summaries.push({
      title: "Affine index built", status: `${displayValue(output.signatures)} signatures`, details: output
    });
    if (command === "bfetch") summaries.push({ title: "B-file fetch", status: `${output.downloaded || 0} downloaded · ${output.skipped || 0} skipped · ${output.failed || 0} failed`, details: { dest_root: output.dest_root } });
    if (command === "bindex") summaries.push({ title: "B-file manifest", status: `${output.manifest_rows || 0} canonical files`, details: output });
    if (command === "optimize-db") summaries.push({ title: "Database optimization", status: (output.created || []).length ? `${output.created.length} indexes created` : "Already optimized", details: output });
    if (output.regressions?.summary) summaries.push({ title: "Regression suite", status: `${output.regressions.summary.passes}/${output.regressions.summary.cases} passed`, details: output.regressions.summary });
    if (output.random_trials?.summary) summaries.push({ title: "Random trials", status: `${output.random_trials.summary.passes}/${output.random_trials.summary.trials} passed`, details: output.random_trials.summary });
    if (summaries.length) sections.push(["Run summary", summaries, "summary"]);
    if (windows?.matches?.length) sections.push(["B-file window matches", windows.matches, "bfile"]);

    const signature = row => row?.expression && row?.ids
      ? `combo:${row.expression}:${row.ids.join(",")}`
      : `match:${row?.id || ""}:${row?.expression || row?.transform || row?.transform_desc || ""}:${row?.match_type || ""}:${row?.offset ?? ""}`;
    const seen = new Set(preferred?.[1].map(signature));
    sectionDefinitions.forEach(([key, title, family]) => {
      if (key === "matches" && command === "bwindow") return;
      if (!output[key]?.length) return;
      const rows = output[key].filter(row => !seen.has(signature(row)));
      if (!rows.length) return;
      rows.forEach(row => seen.add(signature(row)));
      const transformed = key === "matches" && command === "tsearch";
      sections.push([transformed ? "Transform matches" : title, rows, transformed ? "transform" : family]);
    });
    if (output.regressions?.results?.length) sections.push(["Regression cases", output.regressions.results, "trial"]);
    if (output.random_trials?.results?.length) sections.push(["Random trials", output.random_trials.results, "trial"]);
    if (output.files?.length) sections.push(["Files", output.files, "file"]);
    return sections;
  }

  function renderCards(output, stopped) {
    const container = $("#result-cards");
    container.replaceChildren();
    const sections = resultSections(output);
    const diagnostics = output?.diagnostics;
    const predictionStatus = {
      agreement: "Predictions agree within the search horizon.",
      insufficient_predictions: "No position has predictions from two explanations.",
      none_affordable: "Disagreements exceed the term cost limit.",
      wildcard_query: "Fill unknown input terms to compare predictions.",
      time_budget_exhausted: "Time limit reached before finding a distinguishing term."
    }[output?.next_term?.status];
    if (stopped) container.append(node("p", "warning-item", stopped));
    if (predictionStatus && (!stopped || output?.next_term?.status !== "time_budget_exhausted")) {
      container.append(node("p", "search-evidence", predictionStatus));
    }
    if (output?.bfile_windows?.complete === false) container.append(node("p", "warning-item", `B-file windows: ${output.bfile_windows.reason}`));
    const searchPage = state.lastJob.command === "search" && Array.isArray(output?.results);
    if (searchPage) {
      if (diagnostics?.hint) container.append(node("p", "warning-item", diagnostics.hint));
      if (diagnostics?.enriched_metadata === false) container.append(node("p", "warning-item", "Index comments, references, and cross-references with oeis search-index --oeisdata data/raw/oeisdata."));
      const offset = output.offset || 0;
      const limit = output.limit || 20;
      const count = output.results?.length || 0;
      const paging = node("div", "search-paging");
      const range = count ? `${displayValue(offset + 1)}–${displayValue(offset + count)}` : "0";
      paging.append(node("span", "", `${range} of ${displayValue(output.total)} · ${output.ranking} ranking`));
      [["Previous", Math.max(0, offset - limit), offset <= 0], ["Next", offset + limit, offset + count >= output.total]].forEach(([label, nextOffset, disabled]) => {
        const button = node("button", "quiet-button", label);
        button.type = "button";
        button.disabled = disabled;
        button.dataset.searchOffset = nextOffset;
        paging.append(button);
      });
      container.append(paging);
      if (!count && !output.total) container.append(node("p", "warning-item", "No matches. Try fewer filters or a different term pattern."));
    }
    let total = 0;
    const generic = [];
    sections.forEach(([title, rows, family]) => {
      const prominent = rows.filter(row => {
        if (row?.transform_quality?.kind !== "generic") return true;
        generic.push(row);
        return false;
      });
      if (!prominent.length) return;
      const section = node("section", "result-section");
      section.append(node("h3", "", sections.length > 1 ? `${title} (${prominent.length})` : title));
      prominent.forEach((row, index) => {
        const safeRow = row && typeof row === "object" ? row : { title: displayValue(row) };
        section.append(makeResultCard(safeRow, family === "search" ? index + (output.offset || 0) : index, family));
        total += 1;
      });
      container.append(section);
    });
    if (generic.length) {
      const details = node("details", "result-section generic-results");
      details.append(node("summary", "", `Generic consequences (${generic.length})`));
      generic.forEach((row, index) => details.append(makeResultCard(row, index, "transform")));
      container.append(details);
      total += generic.length;
    }
    if (!sections.length && !searchPage) {
      const empty = node("div", "empty-output");
      const text = typeof output === "string" ? output.trim() : "";
      if (text) empty.append(node("pre", "", text));
      else {
        const { command, status } = state.lastJob;
        if (stopped) {
          empty.append(node("strong", "", "No results before stopping"));
        } else if (status === "completed" && (command in sequenceMinimum || command === "opportunities")) {
          empty.append(node("strong", "", "No results found"));
        }
        const cards = diagnosticCards(flattenScalars(output ?? {}));
        if (cards.length) {
          const grid = node("div", "diagnostic-grid");
          grid.append(...cards);
          empty.append(grid);
        } else if (!empty.childElementCount) empty.append(node("strong", "", "No output"));
      }
      container.append(empty);
    }
    $("#result-count").textContent = total ? total : "";
  }

  function flattenScalars(value, prefix = "", depth = 0, result = []) {
    if (result.length >= 36) return result;
    if (value === null || typeof value !== "object") {
      result.push([prefix || "value", displayValue(value)]);
    } else if (Array.isArray(value)) {
      result.push([prefix || "items", `${value.length} item${value.length === 1 ? "" : "s"}`]);
    } else if (depth < 3) {
      Object.entries(value).forEach(([key, child]) => flattenScalars(child, prefix ? `${prefix} · ${key}` : key, depth + 1, result));
    }
    return result;
  }

  function diagnosticCards(values) {
    return values.filter(([, value]) => value != null && value !== "—" && value !== "").map(([label, value]) => {
      const card = node("div", "diagnostic-card");
      card.append(node("span", "", label.replaceAll("_", " ")), node("strong", "", value));
      return card;
    });
  }

  function renderDiagnostics(job) {
    const duration = job.started_at && job.finished_at ? Math.max(0, (new Date(job.finished_at) - new Date(job.started_at)) / 1000) : null;
    const values = [["command", job.command], ["status", job.status], ["return code", job.returncode], ["elapsed", duration === null ? null : `${duration.toFixed(2)}s`]];
    const diagnostics = job.output && typeof job.output === "object" ? job.output.diagnostics : null;
    values.push(...flattenScalars(diagnostics || {}));
    if (job.stderr) values.push(["stderr", job.stderr.trim()]);
    $("#diagnostic-cards").replaceChildren(...diagnosticCards(values));
  }

  function stopMessage(job) {
    const diagnostics = job.output?.diagnostics;
    const reason = job.status === "cancelled" ? "Cancelled"
      : diagnostics?.stop_reason === "time_limit" || diagnostics?.timed_out || diagnostics?.time_budget_exhausted
        ? "Time limit reached" : "";
    const stage = diagnostics?.stopped_stage?.replaceAll("_", " ");
    return reason && `${reason}${stage ? ` during ${stage}` : ""}.`;
  }

  function showJobResult(job) {
    state.lastJob = job;
    const panel = $("#results");
    panel.hidden = false;
    const stopped = stopMessage(job);
    const hasResults = job.status === "completed" || (job.status === "cancelled" && job.output_type === "json");
    $("#results-title").textContent = hasResults ? `${job.command}${stopped ? " partial" : ""} results` : `${job.command} ${job.status}`;
    $("#save-investigation").hidden = !(job.command === "analyze" && hasResults &&
      Array.isArray(job.output?.query) && (!job.investigation_id || job.investigation_save_error));
    renderCards(job.output, stopped);
    if (job.output_truncated) {
      $("#result-cards").prepend(node("p", "warning-item", "Output was truncated. Reduce the result or term preview limits for a full report."));
    }
    renderDiagnostics(job);
    const raw = outputText(job);
    $("#raw-output").textContent = `${raw || "(no stdout)"}${job.stderr ? `\n\nstderr:\n${job.stderr}` : ""}`;
    $("#copy-json").textContent = job.output_type === "json" ? "Copy JSON" : "Copy output";
    $("#download-json").textContent = job.output_type === "json" ? "Download JSON" : "Download text";
    showTab("cards");
    panel.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function showTab(name) {
    $$(".result-tabs button").forEach(button => {
      const active = button.dataset.tab === name;
      button.classList.toggle("active", active);
      button.setAttribute("aria-selected", String(active));
    });
    $$(".tab-panel").forEach(panel => panel.classList.toggle("active", panel.id === `tab-${name}`));
  }

  function loadHistory() {
    try {
      const value = JSON.parse(localStorage.getItem("oeis-ui-history") || "[]");
      return Array.isArray(value) ? value.slice(0, 10) : [];
    } catch { return []; }
  }

  function saveHistory(items) {
    try { localStorage.setItem("oeis-ui-history", JSON.stringify(items.slice(0, 10))); }
    catch { /* History is optional in privacy modes. */ }
  }

  function addHistory(job) {
    const args = job.args || [];
    const positional = args.indexOf("--");
    const query = (positional >= 0 ? args[positional + 1] : args.find(value => !value.startsWith("--"))) || job.command;
    const item = { command: job.command, query, at: job.finished_at || new Date().toISOString() };
    const items = [item, ...loadHistory().filter(old => old.command !== item.command || old.query !== item.query)];
    saveHistory(items);
    renderHistory();
  }

  function renderHistory() {
    const container = $("#history-list");
    const items = loadHistory();
    container.replaceChildren();
    container.closest(".history").hidden = !items.length;
    items.forEach(item => {
      const button = node("button", "history-item");
      button.type = "button";
      button.dataset.command = item.command;
      button.dataset.query = item.query;
      button.append(node("strong", "", item.query), node("small", "", `${item.command} · ${new Date(item.at).toLocaleString()}`));
      container.append(button);
    });
  }

  const investigationsPath = "/api/investigations";
  const investigationPath = id => `${investigationsPath}/${encodeURIComponent(id)}`;
  const post = (path, data) => request(path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
  });

  async function loadInvestigations() {
    const cases = await request(investigationsPath);
    const list = $("#investigation-list");
    list.replaceChildren(new Option("Choose an investigation", ""));
    cases.forEach(item => list.add(new Option(item.title, item.id)));
    list.value = state.investigation?.id || "";
    $("#investigation-empty").hidden = cases.length > 0;
  }

  async function openInvestigation(id, runId = null) {
    state.investigationOpening = id;
    const record = await request(investigationPath(id));
    if (state.investigationOpening !== id) return;
    const retained = state.investigation?.id === id;
    state.investigation = record;
    if (!retained) {
      $("#investigation-title").value = record.title;
      $("#investigation-note").value = record.notes;
    }
    $("#investigation-list").value = id;
    $("#investigation-detail").hidden = false;
    const picker = $("#investigation-run");
    picker.replaceChildren(...record.runs.map(run => new Option(
      `${run.term_count ? `${run.term_count} terms` : run.status} · ${new Date(run.finished_at).toLocaleString()}`, run.id
    )));
    if ($("#view-investigations").classList.contains("active")) {
      window.history.replaceState(null, "", `#investigations/${encodeURIComponent(id)}`);
    }
    picker.value = runId || record.runs[0].id;
    await selectInvestigationRun(picker.value);
  }

  async function selectInvestigationRun(id) {
    const investigation = state.investigation;
    const run = investigation.runs.find(item => item.id === id);
    state.investigationRun = null;
    state.investigationParent = null;
    const path = `${investigationPath(investigation.id)}/runs`;
    const [job, parent] = await Promise.all([
      request(`${path}/${encodeURIComponent(id)}`),
      run.parent_id ? request(`${path}/${encodeURIComponent(run.parent_id)}`) : null,
    ]);
    if (state.investigation?.id !== investigation.id || $("#investigation-run").value !== id) return;
    state.investigationRun = job;
    state.investigationParent = parent;
    $("#results").hidden = true;
    const query = job.output?.query;
    const stopped = stopMessage(job);
    $("#investigation-stop").hidden = !stopped;
    $("#investigation-stop").textContent = stopped;
    $("#investigation-terms").textContent = query?.map(term => term ?? "?").join(", ") || "No query returned.";
    $("#investigation-context").textContent = JSON.stringify({
      arguments: job.effective_args, ...job.output?.diagnostics?.run_context,
    }, null, 2);
    $("#investigation-extend").hidden = !Array.isArray(query);
    const input = $("#investigation-new-terms");
    input.value = "";
    input.setCustomValidity("");
    renderInvestigationEvidence();
  }

  function appendedTerms() {
    const tokens = $("#investigation-new-terms").value.trim().split(/[\s,]+/).filter(Boolean);
    if (tokens.some(token => !/^[+-]?\d+$/.test(token))) return null;
    return tokens.map(token => BigInt(token).toString());
  }

  function exclusionButton(key, label) {
    const button = node("button", "quiet-button", label === null ? "Reinstate" : "Rule out");
    button.type = "button";
    button.dataset.ruleKey = key;
    if (label !== null) button.dataset.ruleLabel = label;
    return button;
  }

  function renderCandidateEvidence(container, job, newTerms) {
    const forecast = job?.output?.next_term;
    const candidates = forecast?.hypotheses || [];
    container.replaceChildren();
    if (!candidates.length) {
      container.append(node("p", "search-evidence", "No candidate continuations were saved for this run."));
      return;
    }
    const ruledOut = state.investigation.ruled_out;
    candidates.forEach(candidate => {
      const predictions = candidate.predictions || [];
      const key = candidate.key || `${candidate.family}:${candidate.label}`;
      const ruled = Object.hasOwn(ruledOut, key);
      let detail = predictions.length ? `${predictions.length} predicted terms` : "No prediction available";
      let tone = "";
      if (newTerms?.length) {
        let checked = 0;
        const mismatch = newTerms.findIndex((term, index) => {
          if (predictions[index] === null || predictions[index] === undefined || term === null) return false;
          checked++;
          return term !== String(predictions[index]);
        });
        if (mismatch !== -1) {
          const index = BigInt(forecast.first_index) + BigInt(mismatch);
          detail = `Contradicted at a(${index}): predicted ${predictions[mismatch]}, supplied ${newTerms[mismatch]}`;
          tone = "bad";
        } else if (checked === newTerms.length) {
          detail = `Survives · ${checked}/${newTerms.length} checked`;
          tone = "pass";
        } else {
          detail = `Inconclusive · ${checked}/${newTerms.length} checked`;
        }
      }
      const row = node("div", "investigation-candidate");
      const evidence = node("div");
      evidence.append(
        node("strong", "", candidate.label),
        node("small", tone, ruled ? `Ruled out · ${detail}` : detail),
      );
      row.append(evidence, exclusionButton(key, ruled ? null : candidate.label));
      container.append(row);
    });
  }

  function renderInvestigationEvidence() {
    const job = state.investigationRun;
    if (!job) return;
    renderCandidateEvidence($("#investigation-candidates"), job, appendedTerms());
    const previous = state.investigationParent;
    const prefix = previous?.output?.query;
    const query = job.output?.query;
    const extension = prefix && query?.length > prefix.length &&
      prefix.every((term, index) => String(term) === String(query[index]));
    $("#investigation-comparison").hidden = !extension;
    if (extension) {
      renderCandidateEvidence($("#investigation-previous"), previous, query.slice(prefix.length).map(term => term === null ? null : String(term)));
    }
    const ruled = $("#investigation-ruled");
    ruled.replaceChildren(...Object.entries(state.investigation.ruled_out).map(([key, label]) => {
      const row = node("div", "investigation-candidate");
      row.append(node("span", "", label), exclusionButton(key, null));
      return row;
    }));
  }

  async function updateInvestigation(changes) {
    const id = state.investigation.id;
    const record = await post(investigationPath(id), changes);
    if (state.investigation?.id === id) {
      state.investigation = record;
      renderInvestigationEvidence();
    }
    if (changes.title !== undefined) await loadInvestigations();
  }

  function extendInvestigation(form) {
    const prior = state.investigationRun;
    const terms = appendedTerms();
    const input = $("#investigation-new-terms");
    input.setCustomValidity(terms?.length ? "" : "Enter additional integer terms.");
    if (!prior || !form.reportValidity()) return;
    const separator = prior.args.indexOf("--");
    const sequence = prior.output.diagnostics?.run_context?.sequence_text;
    const args = separator === -1 ? prior.args.filter(arg => arg !== sequence) : prior.args.slice(0, separator);
    // The original checkpoint belongs to the shorter query.
    const options = args.filter((arg, index) => !["--resume", "--checkpoint"].includes(arg) &&
      !arg.startsWith("--checkpoint=") && args[index - 1] !== "--checkpoint");
    const original = sequence ?? prior.output.query.map(term => term ?? "?").join(",");
    const query = [original, ...terms].join(",");
    submitJob(form, "analyze", [...options, "--", query], {
      investigation_id: state.investigation.id, parent_run_id: prior.id,
    });
  }

  function formatBytes(value) {
    const bytes = Number(value);
    if (!Number.isFinite(bytes)) return "Unknown size";
    const units = ["B", "KB", "MB", "GB"];
    let amount = bytes, unit = 0;
    while (amount >= 1024 && unit < units.length - 1) { amount /= 1024; unit += 1; }
    return `${amount.toFixed(amount >= 10 || unit === 0 ? 0 : 1)} ${units[unit]}`;
  }

  function statusCard(label, value, detail, pill, kind = "") {
    const card = node("article", "status-card");
    const head = node("div");
    head.append(node("span", "", label));
    if (pill) head.append(node("span", `status-pill ${kind}`, pill));
    card.append(head, node("strong", "", value));
    if (detail) card.append(node("small", "", detail));
    return card;
  }

  function renderStatus(report) {
    const dashboard = $("#status-dashboard");
    const ready = Boolean(report.ready);
    const freshness = report.freshness || {};
    const db = report.paths?.db || {};
    const stale = Boolean(freshness.is_stale);
    const age = freshness.age_days === null || freshness.age_days === undefined ? "Unknown age" : `${Number(freshness.age_days).toFixed(1)} days old`;
    const sequenceCount = db.sequence_count === null || db.sequence_count === undefined ? "No index" : `${Number(db.sequence_count).toLocaleString()} sequences`;
    const missing = Array.isArray(db.missing_recommended_indexes) ? db.missing_recommended_indexes.length : 0;
    dashboard.replaceChildren(
      statusCard("Search status", ready ? "Ready" : "Setup needed"),
      statusCard("OEIS snapshot", age, freshness.last_sync_utc ? `Last sync ${new Date(freshness.last_sync_utc).toLocaleString()}` : "No recorded sync", stale ? "stale" : "", stale ? "warn" : ""),
      statusCard("SQLite index", sequenceCount, `${db.path || "data/processed/oeis.db"} · ${formatBytes(db.bytes)}`, missing ? `${missing} missing` : "", missing ? "warn" : "")
    );
    const warnings = $("#status-warnings");
    warnings.replaceChildren();
    (report.warnings || []).forEach(message => warnings.append(node("div", "warning-item", message)));
    warnings.hidden = !(report.warnings || []).length;
    const mini = $("#mini-status");
    const light = $(".status-light", mini);
    light.className = `status-light ${ready && !stale ? "ready" : ready ? "pending" : "bad"}`;
    $("strong", mini).textContent = ready ? (stale ? "Ready · snapshot stale" : "Index ready") : "Setup needed";
    $("small", mini).textContent = db.path || "data/processed/oeis.db";
  }

  async function loadStatus() {
    try { renderStatus(await request("/api/status")); }
    catch (error) {
      const dashboard = $("#status-dashboard");
      dashboard.replaceChildren(statusCard("Server", "Unavailable", error.message));
      const mini = $("#mini-status");
      $(".status-light", mini).className = "status-light bad";
      $("strong", mini).textContent = "Server unavailable";
      toast(error.message, "error");
    }
  }

  async function resumeActiveJob() {
    try {
      const listing = await request("/api/jobs");
      if (!listing.active_job_id) return;
      const job = (listing.jobs || []).find(item => item.id === listing.active_job_id);
      if (!job) return;
      state.activeJob = job.id;
      showProgress(job);
      pollJob(job.id);
    } catch { /* The status request gives the useful startup error. */ }
  }

  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); toast("Copied to clipboard."); }
    catch { toast("Clipboard access was unavailable.", "error"); }
  }

  function openCommandDialog() {
    const dialog = $("#command-dialog");
    if (dialog.open) return;
    $("#command-filter").value = "";
    $$(".command-list button").forEach(button => { button.hidden = false; });
    dialog.showModal();
    $("#command-filter").focus();
  }

  $$(".sidebar [data-view]").forEach(button => button.addEventListener("click", () => switchView(button.dataset.view)));
  $$("[data-view-link]").forEach(link => link.addEventListener("click", event => {
    event.preventDefault();
    switchView(link.dataset.viewLink);
  }));
  $$("form[data-command]").forEach(form => form.addEventListener("submit", event => { event.preventDefault(); startJob(form); }));
  $$('textarea[data-positional]').forEach(textarea => {
    textarea.addEventListener("input", () => { textarea.setCustomValidity(""); updateTermCount(textarea); });
    updateTermCount(textarea);
  });
  $('[data-flag="--checkpoint"]')?.addEventListener("input", event => event.target.setCustomValidity(""));
  [["--pairs-only", "--triples-only"]].forEach(([left, right]) => {
    const a = $(`[data-flag="${left}"]`), b = $(`[data-flag="${right}"]`);
    a?.addEventListener("change", () => { if (a.checked && b) b.checked = false; });
    b?.addEventListener("change", () => { if (b.checked && a) a.checked = false; });
  });
  $$("[data-sample]").forEach(button => button.addEventListener("click", () => {
    const textarea = $("textarea", button.closest("form"));
    textarea.value = button.dataset.sample;
    textarea.setCustomValidity("");
    updateTermCount(textarea);
    textarea.focus();
  }));
  $$(".clear-button").forEach(button => button.addEventListener("click", () => {
    const input = document.getElementById(button.dataset.target);
    input.value = "";
    input.setCustomValidity("");
    updateTermCount(input);
    input.focus();
  }));
  $$(".paste-button").forEach(button => button.addEventListener("click", async () => {
    try {
      const input = document.getElementById(button.dataset.target);
      input.value = await navigator.clipboard.readText();
      input.setCustomValidity("");
      updateTermCount(input);
      input.focus();
    } catch { toast("Clipboard access was unavailable.", "error"); }
  }));
  $$(".result-tabs button").forEach(button => button.addEventListener("click", () => showTab(button.dataset.tab)));
  $("#result-cards").addEventListener("click", event => {
    const page = event.target.closest("[data-search-offset]");
    if (page && state.lastJob?.command === "search") {
      const args = [...state.lastJob.args];
      const offsetIndex = args.findIndex(arg => arg.startsWith("--offset="));
      if (offsetIndex >= 0) args[offsetIndex] = `--offset=${page.dataset.searchOffset}`;
      else args.unshift(`--offset=${page.dataset.searchOffset}`);
      switchView("search");
      startJob($('#view-search form'), args);
      return;
    }
    const button = event.target.closest("[data-copy-text]");
    if (button) copyText(button.dataset.copyText);
  });
  $("#cancel-job").addEventListener("click", async () => {
    const id = state.activeJob;
    if (!id || state.cancellingJob === id) return;
    state.cancellingJob = id;
    showStopping();
    try {
      const job = await request(`/api/jobs/${encodeURIComponent(id)}`, { method: "DELETE" });
      if (job.status !== "running") finishJob(job);
    } catch (error) {
      if (state.activeJob !== id) return;
      state.cancellingJob = null;
      $("#cancel-job").disabled = false;
      $("#job-detail").textContent = "Cancel request failed";
      toast(error.message, "error");
    }
  });
  function outputText(job) {
    return typeof job.output === "string" ? job.output : JSON.stringify(job.output, null, 2);
  }

  $("#copy-json").addEventListener("click", () => copyText(outputText(state.lastJob)));
  $("#download-json").addEventListener("click", () => {
    const text = outputText(state.lastJob);
    const isJson = state.lastJob?.output_type === "json";
    const url = URL.createObjectURL(new Blob([text || ""], { type: isJson ? "application/json" : "text/plain" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `${state.lastJob?.command || "oeis"}-result.${isJson ? "json" : "txt"}`;
    link.click();
    URL.revokeObjectURL(url);
  });
  $("#refresh-status").addEventListener("click", loadStatus);
  $("#save-investigation").addEventListener("click", async event => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const record = await post(investigationsPath, { job_id: state.lastJob.id });
      switchView("investigations");
      await openInvestigation(record.id);
    } catch (error) { toast(error.message, "error"); }
    finally { button.disabled = false; }
  });
  $("#investigation-list").addEventListener("change", event => {
    const id = event.target.value;
    if (id) {
      openInvestigation(id).catch(error => toast(error.message, "error"));
    } else {
      state.investigationOpening = state.investigation = state.investigationRun = null;
      $("#investigation-detail").hidden = $("#results").hidden = true;
      window.history.replaceState(null, "", "#investigations");
    }
  });
  $("#investigation-run").addEventListener("change", event => {
    selectInvestigationRun(event.target.value).catch(error => toast(error.message, "error"));
  });
  $("#investigation-results").addEventListener("click", () => {
    if (state.investigationRun) showJobResult(state.investigationRun);
  });
  $("#investigation-notes").addEventListener("submit", async event => {
    event.preventDefault();
    try {
      await updateInvestigation({ title: $("#investigation-title").value, notes: $("#investigation-note").value });
      toast("Notes saved.");
    } catch (error) { toast(error.message, "error"); }
  });
  $("#investigation-new-terms").addEventListener("input", event => {
    event.target.setCustomValidity("");
    renderCandidateEvidence($("#investigation-candidates"), state.investigationRun, appendedTerms());
  });
  $("#investigation-extend").addEventListener("submit", event => {
    event.preventDefault();
    extendInvestigation(event.currentTarget);
  });
  $("#investigation-detail").addEventListener("click", event => {
    const button = event.target.closest("[data-rule-key]");
    if (!button) return;
    updateInvestigation({ exclusion: { key: button.dataset.ruleKey, label: button.dataset.ruleLabel ?? null } })
      .catch(error => toast(error.message, "error"));
  });
  $("#investigation-exclude").addEventListener("submit", async event => {
    event.preventDefault();
    const input = $("#investigation-other");
    const label = input.value.trim();
    if (!label) return;
    try {
      await updateInvestigation({ exclusion: { key: `manual:${label}`, label } });
      input.value = "";
    } catch (error) { toast(error.message, "error"); }
  });
  $("#clear-history").addEventListener("click", () => { saveHistory([]); renderHistory(); });
  $("#history-list").addEventListener("click", event => {
    const button = event.target.closest(".history-item");
    if (!button) return;
    const form = $$("form[data-command]").find(form => form.dataset.command === button.dataset.command);
    if (!form) return;
    switchView(form.closest(".view").id.slice(5));
    const input = $("[data-positional]", form);
    if (input && button.dataset.query !== button.dataset.command) {
      input.value = button.dataset.query;
      input.setCustomValidity("");
      if (input.matches("textarea")) updateTermCount(input);
      input.focus();
    }
  });
  $("#command-button").addEventListener("click", openCommandDialog);
  $("#command-filter").addEventListener("input", event => {
    const query = event.target.value.toLowerCase();
    $$(".command-list button").forEach(button => { button.hidden = !button.textContent.toLowerCase().includes(query); });
  });
  workflows.forEach(link => {
    const label = $("span:not(.nav-icon)", link).textContent;
    link.setAttribute("aria-label", label);
    link.title = label;
    const button = node("button", "", label);
    button.addEventListener("click", () => {
      $("#command-dialog").close();
      switchView(link.dataset.view, true);
    });
    $(".command-list").append(button);
  });
  $("#command-dialog").addEventListener("click", event => {
    if (event.target === $("#command-dialog")) $("#command-dialog").close();
  });
  document.addEventListener("keydown", event => {
    const modifier = event.ctrlKey || event.metaKey;
    if (modifier && event.key.toLowerCase() === "k") { event.preventDefault(); openCommandDialog(); }
    if ($("#command-dialog").open) return;
    if (modifier && event.key === "Enter") {
      const form = $(".view.active form.search-form, .view.active form.check-card");
      if (form) { event.preventDefault(); form.requestSubmit(); }
    }
    if (event.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) {
      const input = $("textarea, input", $(".view.active"));
      if (input) { event.preventDefault(); input.focus(); }
    }
  });

  const [initialView, investigationId] = location.hash.slice(1).split("/");
  if (document.getElementById(`view-${initialView}`)) switchView(initialView);
  if (initialView === "investigations" && investigationId) {
    openInvestigation(investigationId).catch(error => toast(error.message, "error"));
  }
  renderHistory();
  loadStatus();
  resumeActiveJob();
})();
