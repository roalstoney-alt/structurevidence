"use strict";

(() => {
  const data = SE800V_HOME_DATA;
  const root = document.querySelector(".ev-home");
  if (!root) return;

  const find = (id) => document.getElementById(id);
  const format = (value) => new Intl.NumberFormat("en", { maximumSignificantDigits: 4 }).format(value);
  const node = (tag, text) => {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    return element;
  };
  const labels = {
    support: "Supporting evidence", contradict: "Contradicting evidence",
    inconclusive: "Inconclusive evidence", none: "No new observation",
  };
  const maxSteps = 4;
  const stepControls = Array.from(root.querySelectorAll("[data-evolution-step]"));
  const claimControls = Array.from(root.querySelectorAll("[data-evolution-claim]"));
  const sessions = new Map(data.claims.map((item) => [item.gap_id, []]));
  const requested = new URLSearchParams(location.search).get("claim");
  let claim = data.claims.find((item) => [item.id, item.gap_id].includes(requested)) || data.claims[0];
  let state;
  let draft;

  function transition(value, kind) {
    const { bound, stake } = claim.sample;
    if (kind === "support") return value * (1 + stake * (1 - bound));
    if (kind === "contradict") return value * (1 - stake * bound);
    return value;
  }

  function sequence() {
    const selected = [{ text: "Scenario start", value: claim.sample.seed }];
    for (const step of sessions.get(claim.gap_id)) {
      selected.push({ text: labels[step], value: transition(selected.at(-1).value, step) });
    }
    const last = selected.length - 1;
    const steps = Math.min(3, 5 - last);
    const branch = (kind) => {
      const values = [selected.at(-1).value];
      for (let i = 0; i < steps; i++) values.push(transition(values.at(-1), kind));
      return values;
    };
    return { selected, last, support: branch("support"), contradict: branch("contradict"), end: last + steps };
  }

  function drawChart() {
    if (!state) return;
    const host = find("ev-chart");
    const width = Math.round(host.clientWidth);
    if (width < 200) return;
    const compact = width < 520;
    const height = compact ? 304 : 348;
    const left = compact ? 36 : 56;
    const right = width - (compact ? 24 : 28);
    const boundary = left + (right - left) * (compact ? 0.27 : 0.36);
    const top = 39;
    const bottom = height - 69;
    const { selected, last, support, contradict, end } = state;
    const { threshold } = claim.sample;
    const values = [...selected.map((item) => item.value), ...support, ...contradict, threshold];
    const minimum = Math.min(-1, Math.floor(Math.log10(Math.min(...values))));
    const maximum = Math.max(1, Math.ceil(Math.log10(Math.max(...values))));
    const x = (step) => boundary + 13 + (right - boundary - 13) * step / end;
    const y = (value) => top + (bottom - top) * (maximum - Math.log10(value)) / (maximum - minimum);
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-labelledby", "ev-svg-title ev-svg-description");
    const append = (tag, attributes, text) => {
      const element = document.createElementNS(svg.namespaceURI, tag);
      for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, value);
      if (text !== undefined) element.textContent = text;
      svg.append(element);
      return element;
    };
    const line = (x1, y1, x2, y2, style) => append("line", { x1, y1, x2, y2, class: style });
    const text = (px, py, value, style, anchor = "start") =>
      append("text", { x: px, y: py, class: style, "text-anchor": anchor }, value);

    append("title", { id: "ev-svg-title" }, claim.label + " evidence evolution");
    append("desc", { id: "ev-svg-description" }, `Numerical log scale; illustrative threshold ${threshold}. Historical events appear on an unscored track. Solid line is the selected hypothetical path. Green and red dashed lines are separate forward examples.`);
    append("rect", { x: boundary, y: top - 6, width: right - boundary, height: bottom - top + 8, class: "ev-future-zone" });
    text(left, 21, "Historical", "ev-region-label");
    text(boundary + 11, 21, "Hypothetical", "ev-region-label");
    for (let power = minimum; power <= maximum; power++) {
      const value = 10 ** power;
      const pos = y(value);
      line(left, pos, right, pos, "ev-gridline");
      text(left - 7, pos + 4, format(value), "ev-axis-text", "end");
    }
    line(left, top - 5, left, bottom, "ev-axis-line");
    line(boundary, top - 6, boundary, bottom + 48, "ev-separator");
    line(boundary, y(threshold), right, y(threshold), "ev-threshold");
    text(boundary + 10, y(threshold) - 6, "Illustrative threshold · " + format(threshold), "ev-threshold-label");

    const historical = data.history.filter((row) => row.kind !== "Record review");
    const rail = bottom + 21;
    const start = Date.parse(historical[0].at);
    const finish = Date.parse(historical.at(-1).at);
    const firstX = left + 4;
    const lastX = boundary - 13;
    line(firstX, rail, lastX, rail, "ev-axis-line");
    for (const item of historical) {
      const plotX = firstX + (Date.parse(item.at) - start) / (finish - start) * (lastX - firstX);
      const mark = append("circle", { cx: plotX, cy: rail, r: 3, class: "ev-history-node" });
      const tip = document.createElementNS(svg.namespaceURI, "title");
      tip.textContent = item.at.slice(0, 10) + " · " + item.label + " · Actual score N/A";
      mark.append(tip);
    }
    const date = (item) => new Intl.DateTimeFormat("en", { month: "short", day: "numeric", timeZone: "UTC" }).format(Date.parse(item.at));
    if (!compact) text(firstX, rail + 19, date(historical[0]), "ev-axis-text");
    text(lastX, rail + 19, date(historical.at(-1)), "ev-axis-text", "end");
    if (!compact) text(firstX, bottom - 9, "Actual score N/A", "ev-history-text");
    else text(firstX, bottom - 9, "N/A", "ev-history-text");

    text(x(0), bottom + 21, "Start", "ev-axis-text", "middle");
    for (let step = 1; step <= end; step++) text(x(step), bottom + 21, "Step " + step, "ev-axis-text", "middle");
    text((left + right) / 2, height - 11, "Evidence events  →  hypothetical steps", "ev-axis-text", "middle");

    const plot = (series, offset, kind) => {
      const points = series.map((value, i) => [x(offset + i), y(value)]);
      append("polyline", { points: points.map((point) => point.join(",")).join(" "), class: "ev-series " + kind });
      points.forEach(([px, py], i) => {
        if (kind !== "selected" && i === 0) return;
        const value = series[i];
        append("circle", { cx: px, cy: py, r: compact ? 3.4 : 4.2, class: "ev-dot " + kind });
        const shift = kind === "contra" ? 15 : -9;
        const pyLabel = Math.max(top + 10, Math.min(bottom + 3, py + shift));
        text(px, pyLabel, format(value), "ev-node-label " + kind, "middle").dataset.value = String(value);
      });
    };
    plot(support, last, "support");
    plot(contradict, last, "contra");
    plot(selected.map((item) => item.value), 0, "selected");
    host.replaceChildren(svg);
  }

  function drawTable() {
    const { selected, last, support, contradict, end } = state;
    const rows = [];
    for (let i = 0; i <= end; i++) {
      const row = node("tr");
      row.append(node("th", i === 0 ? "Start" : "Step " + i));
      row.firstChild.scope = "row";
      const item = selected[i];
      const cells = [
        [item?.value, i === 0 ? "Synthetic seed" : item?.text], [support[i - last]], [contradict[i - last]],
      ];
      for (const [value, label] of cells) {
        const cell = node("td");
        if (value === undefined) cell.textContent = "—";
        else {
          cell.dataset.value = String(value);
          cell.append(node("strong", format(value)));
          if (label) cell.append(node("small", label));
        }
        row.append(cell);
      }
      rows.push(row);
    }
    find("ev-process-rows").replaceChildren(...rows);
  }

  function render() {
    const selectedSteps = sessions.get(claim.gap_id);
    state = sequence();
    const current = state.selected.at(-1).value;
    const distance = Math.max(0, Math.log10(claim.sample.threshold / current));
    find("ev-question").textContent = claim.label;
    find("ev-qualification").textContent = claim.qualification.replaceAll("_", " ");
    find("ev-seed").textContent = format(claim.sample.seed);
    find("ev-current").textContent = format(current);
    find("ev-current").dataset.value = String(current);
    find("ev-steps").textContent = selectedSteps.length + " selected steps";
    find("ev-distance").textContent = distance === 0 ? "At or above" : format(claim.sample.threshold / current) + "× remaining";
    find("ev-log-distance").textContent = "log₁₀ distance " + format(distance);
    find("ev-gap-code").textContent = claim.gap_id;
    find("ev-gap-copy").textContent = claim.scope;
    find("ev-model-note").textContent =
      `Local example parameters, ${data.model_version}. Seed ${claim.sample.seed}, example null bound ${claim.sample.bound}, stake ${claim.sample.stake}, and illustrative threshold ${claim.sample.threshold}. Scored steps multiply by 1 + stake × (x − bound), with an example x of 1 for support or 0 for contradiction. Inconclusive and unobserved steps leave the value unchanged. These parameters are uncalibrated.`;
    for (const button of stepControls) button.disabled = selectedSteps.length >= maxSteps;
    find("ev-reset").disabled = selectedSteps.length === 0;
    for (const button of claimControls) {
      button.setAttribute("aria-pressed", String(button.dataset.evolutionClaim === claim.gap_id));
    }
    drawTable();
    drawChart();
  }

  for (const button of claimControls) button.addEventListener("click", () => {
    claim = data.claims.find((item) => item.gap_id === button.dataset.evolutionClaim);
    render();
  });
  for (const button of stepControls) button.addEventListener("click", () => {
    const steps = sessions.get(claim.gap_id);
    if (steps.length >= maxSteps) return;
    steps.push(button.dataset.evolutionStep);
    render();
  });
  find("ev-reset").addEventListener("click", () => {
    sessions.set(claim.gap_id, []);
    render();
  });
  find("ev-open-scope").addEventListener("click", () => {
    draft = {
      schema: "se-stage2-investigation-interest-draft-v1", case_id: data.case_id, claim_id: claim.id,
      gap_id: claim.gap_id, record_version: claim.record_version, case_record_version: claim.case_record_version,
      case_record_sha256: claim.case_record_sha256, decision_condition_id: claim.condition_id,
      decision_condition_record_sha256: claim.condition_sha256, scope: claim.scope, closure_condition: claim.closure,
      status: "LOCAL_DRAFT_ONLY", authorization: "NOT_AUTHORIZED", payment: "DISABLED",
    };
    find("ev-dialog-scope").textContent = draft.scope;
    find("ev-dialog-rule").textContent = claim.missing;
    find("ev-dialog-context").replaceChildren(...[
      ["Case", draft.case_id], ["Claim", draft.claim_id], ["Gap", draft.gap_id], ["Record version", draft.record_version],
    ].map(([label, value]) => {
      const group = node("div");
      group.append(node("dt", label), node("dd", value));
      return group;
    }));
    find("ev-dialog").showModal();
  });
  find("ev-close").addEventListener("click", () => find("ev-dialog").close());
  find("ev-download").addEventListener("click", () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(draft, null, 2) + "\n"], { type: "application/json" }));
    const download = node("a");
    download.href = url;
    download.download = draft.gap_id + "-interest-draft.json";
    download.click();
    setTimeout(() => URL.revokeObjectURL(url), 3000);
  });

  find("ev-chain-support").textContent = data.case_support;
  find("ev-chain-limit").textContent = data.case_limit;
  find("ev-original").href = data.source_url;
  find("ev-history-summary").textContent = "View " + data.history.length + " historical records";
  find("ev-history").replaceChildren(...data.history.map((row) => {
    const entry = node("li");
    const link = node("a", row.label);
    link.href = row.href;
    entry.append(node("time", row.at.slice(0, 10)), " · ", link, " · " + row.kind,
      row.result ? " · " + row.result.replaceAll("_", " ") : "", " · Actual score N/A");
    return entry;
  }));
  function markSection() {
    const target = location.hash || "#evidence-evolution";
    for (const item of root.querySelectorAll(".ev-navigation a")) {
      if (item.hash === target) item.setAttribute("aria-current", "location");
      else item.removeAttribute("aria-current");
    }
  }
  window.addEventListener("hashchange", markSection);
  markSection();
  render();
  new ResizeObserver(drawChart).observe(find("ev-chart"));
})();
