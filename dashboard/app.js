"use strict";

const byId = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("en", { maximumFractionDigits: 2 });
const count = new Intl.NumberFormat("en", { maximumFractionDigits: 0 });
const percent = new Intl.NumberFormat("en", { style: "percent", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const fraudSources = [["credit_card", "Credit Card"], ["paysim", "PaySim"], ["ieee_cis", "IEEE-CIS"]];
const anomalySources = [["credit_card", "Credit Card transactions"], ["online_retail_ii", "Online Retail II active days"]];
const state = { backtest: [], outlook: [], forecastReport: null, scoringRequest: 0, retailExample: null,
  cases: [], selectedId: null, historyRequest: 0, saving: false };
const sourceNames = Object.fromEntries([...fraudSources, ["online_retail_ii", "Online Retail II"]]);
const statusNames = { open: "Open", investigating: "Investigating", closed: "Closed" };

function element(tag, text) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}

async function request(path, options) {
  const response = await fetch(path, options);
  const body = await response.json();
  if (!response.ok) {
    const error = new Error(body.error || `Request failed (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return body;
}

function tableRows(id, rows) {
  const body = byId(id);
  body.replaceChildren(...rows.map((row) => {
    const tr = element("tr");
    row.forEach((value) => tr.append(element("td", value)));
    return tr;
  }));
}

function intakeExample() {
  const model = byId("intake-model").value;
  const fields = Array.from({length:28}, (_,i) => "V" + (i+1));
  const zeros = fields.map(() => 0);
  const templates = {
    "fraud/ieee_cis": ["TransactionID,TransactionAmt,ProductCD","demo-ieee,100,W"],
    "fraud/paysim": ["record_id,amount,type","demo-transfer,1000,TRANSFER"],
    "anomaly/online_retail_ii": ["record_id,line_count,positive_line_value,median_absolute_line_value","demo-day,1633,200938.6,9.48"],
    "fraud/credit_card": [["record_id","Time","Amount",...fields].join(","),["demo-card",60,100,...zeros].join(",")],
    "anomaly/credit_card": [["record_id","amount",...fields].join(","),["demo-card",100,...zeros].join(",")]
  };
  byId("intake-text").value = templates[model].join("\n");
  byId("intake-file").value = "";
  byId("intake-result").textContent = "";
}
byId("intake-model").addEventListener("change", intakeExample);
intakeExample();
byId("intake-send").addEventListener("click", async () => {
  const button = byId("intake-send"), message = byId("intake-result");
  button.disabled = true;
  try {
    const model = byId("intake-model").value, file = byId("intake-file").files[0];
    if (file && file.size > 900000) throw new Error("Choose a CSV under 900 KB. For the full IEEE file use src.score_ieee_file.");
    const csv = file ? await file.text() : byId("intake-text").value;
    const {results} = await request("/v1/intake/" + model, {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({csv})});
    message.textContent = results.map(r => r.record_id + " · " + (r.flagged ? "Flagged" : "Below cutoff") + " · " + r.score.toFixed(4)).join("\n");
    await loadCases();
  } catch(error) {message.textContent = error.message;}
  finally {button.disabled = false;}
});

function datesShort(date) {
  return new Intl.DateTimeFormat("en", { month: "short", day: "numeric", timeZone: "UTC" })
    .format(new Date(date + "T00:00:00Z"));
}

function chartRows() {
  return state.backtest.filter((row) => row.target === byId("forecast-target").value);
}

function drawSeries(canvasId, rows) {
  if (rows.length < 2) return;
  const canvas = byId(canvasId);
  const { width, height } = canvas.getBoundingClientRect();
  if (width < 80 || height < 70) return;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  const left = 50, right = width - 13, top = 16, bottom = height - 32;
  const values = rows.flatMap((row) => [row.actual, row.forecast]).filter(Number.isFinite);
  const min = Math.min(0, ...values), max = Math.max(1, ...values) * 1.06;
  const x = (i) => left + i * (right - left) / (rows.length - 1);
  const y = (value) => bottom - (value - min) * (bottom - top) / (max - min);
  ctx.font = "12px system-ui";
  ctx.fillStyle = "#4b6077";
  ctx.textBaseline = "middle";
  ctx.textAlign = "right";
  for (let i = 0; i <= 4; i += 1) {
    const value = min + (max - min) * i / 4;
    const position = y(value);
    ctx.strokeStyle = "#e1e9f2";
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(left, position); ctx.lineTo(right, position); ctx.stroke();
    ctx.fillText(compact.format(value), left - 8, position);
  }
  const ticks = width < 460 ? [0, 0.5, 1] : [0, 0.25, 0.5, 0.75, 1];
  ticks.forEach((position, tick) => {
    const index = Math.round(position * (rows.length - 1));
    ctx.textAlign = tick === 0 ? "left" : tick === ticks.length - 1 ? "right" : "center";
    ctx.fillText(datesShort(rows[index].date), x(index), bottom + 18);
  });
  for (const [field, color, dash] of [["actual", "#087b68", []], ["forecast", "#4267c2", [6, 4]]]) {
    ctx.strokeStyle = color;
    ctx.lineWidth = 2.35;
    ctx.lineJoin = "round";
    ctx.setLineDash(dash);
    ctx.beginPath();
    let connected = false;
    rows.forEach((row, i) => {
      if (!Number.isFinite(row[field])) { connected = false; return; }
      if (connected) ctx.lineTo(x(i), y(row[field]));
      else ctx.moveTo(x(i), y(row[field]));
      connected = true;
    });
    ctx.stroke();
  }
}

function renderForecast() {
  const target = byId("forecast-target").value;
  const rows = chartRows();
  if (!rows.length) return;
  const report = state.forecastReport.targets[target];
  byId("forecast-period").textContent = `${datesShort(report.holdout_first)} – ${datesShort(report.holdout_last)}, 2011 · 8 weekly forecasts`;
  byId("forecast-summary").textContent = `Average daily error: ${number.format(report.holdout.mae)} ${target === "invoice_line_count" ? "invoice lines" : "source units"}. Weighted absolute error: ${percent.format(report.holdout.wape)}.`;
  tableRows("forecast-rows", rows.map((row) => [row.date, number.format(row.actual), number.format(row.forecast)]));
  drawSeries("forecast-chart", rows);
}

function outlookRows() {
  const target = byId("outlook-target").value;
  const future = state.outlook.filter((row) => row.target === target);
  if (!future.length) return [];
  const actuals = state.backtest.filter((row) => row.target === target && row.date <= future[0].as_of);
  return [...actuals.slice(-7).map(({date, actual}) => ({date, actual})),
    ...future.map(({date, forecast}) => ({date, forecast}))];
}

function renderOutlook() {
  const target = byId("outlook-target").value;
  const rows = outlookRows();
  if (!rows.length) return;
  const future = state.outlook.filter((row) => row.target === target);
  const metric = state.forecastReport.targets[target].holdout;
  const units = target === "invoice_line_count" ? "invoice lines" : "source value units";
  byId("outlook-period").textContent = `As of ${future[0].as_of} · Forecast for ${future[0].date} through ${future[future.length - 1].date}`;
  byId("outlook-summary").textContent = `Historical daily error averaged ${number.format(metric.mae)} ${units}. Weighted absolute percentage error was ${percent.format(metric.wape)} across eight held-out weeks.`;
  tableRows("outlook-rows", rows.map((row) => [row.date, row.actual === undefined ? "Forecast" : "Recorded actual", number.format(row.actual ?? row.forecast)]));
  drawSeries("outlook-chart", rows);
}

function field(name, labelText, value, type = "number", minimum = null, step = "any") {
  const label = element("label");
  label.className = "control";
  label.append(element("span", labelText));
  const input = element("input");
  input.name = name;
  input.type = type;
  input.value = value;
  input.required = true;
  if (type === "number") {
    input.step = step;
    if (minimum !== null) input.min = minimum;
  }
  label.append(input);
  return label;
}

function renderForm() {
  state.scoringRequest += 1;
  byId("score-button").disabled = false;
  const fields = byId("score-fields");
  const route = byId("score-model").value;
  fields.replaceChildren();
  if (route.endsWith("online_retail_ii")) {
    const example = state.retailExample;
    fields.append(
      field("line_count", "Invoice lines", example?.line_count ?? 1540, "number", 1, "1"),
      field("positive_line_value", "Positive line value", example?.positive_line_value ?? 29021.78, "number", 0),
      field("median_absolute_line_value", "Median absolute line value", example?.median_absolute_line_value ?? 10.2, "number", 0),
    );
  } else if (route.endsWith("credit_card")) {
    if (route.startsWith("fraud")) fields.append(field("Time", "Elapsed seconds", 60, "number", 0));
    fields.append(field(route.startsWith("fraud") ? "Amount" : "amount", "Amount", 100, "number", 0));
    const details = element("details");
    details.append(element("summary", "Anonymized features V1–V28"));
    const grid = element("div");
    grid.className = "feature-grid";
    for (let i = 1; i <= 28; i += 1) grid.append(field(`V${i}`, `V${i}`, 0));
    details.append(grid);
    fields.append(details);
  } else {
    fields.append(field("amount", "Amount", 100, "number", 0),
                  field("transaction_category", "Transaction category", route.endsWith("paysim") ? "TRANSFER" : "W", "text"));
  }
  const result = byId("score-result");
  delete result.dataset.state;
  result.textContent = route.endsWith("online_retail_ii") && state.retailExample
    ? "Prefilled from a verified M7 Retail example."
    : "Prefilled with synthetic example values.";
}

async function score(event) {
  event.preventDefault();
  const requestId = ++state.scoringRequest;
  const route = byId("score-model").value;
  const inputs = Array.from(byId("score-fields").querySelectorAll("input"));
  const invalid = inputs.find((input) => !input.validity.valid);
  if (invalid) {
    const details = invalid.closest("details");
    if (details) details.open = true;
    invalid.reportValidity();
    return;
  }
  const payload = Object.fromEntries(inputs.map((input) => [input.name, input.type === "number" ? input.valueAsNumber : input.value.trim()]));
  const result = byId("score-result");
  const button = byId("score-button");
  button.disabled = true;
  delete result.dataset.state;
  result.textContent = "Scoring…";
  try {
    const response = await request(`/v1/${route}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    if (requestId !== state.scoringRequest) return;
    result.dataset.state = response.flagged ? "alert" : "clear";
    result.replaceChildren(
      element("strong", response.flagged ? "Flagged for review" : "Below alert threshold"),
      element("div", `Score ${response.score.toFixed(4)} · Cutoff ${response.threshold.toFixed(4)}`),
    );
  } catch (error) {
    if (requestId !== state.scoringRequest) return;
    result.dataset.state = "error";
    result.textContent = error.message;
  } finally {
    if (requestId === state.scoringRequest) button.disabled = false;
  }
}

function explain(data) {
  const pay = data.fraud.paysim;
  const correct = pay.find((row) => row.case === "correct_alert");
  const falseAlert = pay.find((row) => row.case === "false_alert");
  const retail = data.anomaly_sensitivity.online_retail_ii.find((row) => row.case === "highest_flagged");
  const example = data.forecast.find((row) => row.target === "invoice_line_count");
  const cards = [];
  if (correct && falseAlert) {
    cards.push(["PaySim alert scores", `A correct alert scored ${correct.model_score.toFixed(4)}. A false alert scored ${falseAlert.model_score.toFixed(4)}. These examples show how the two-feature model can assign different outcomes similar scores.`]);
  }
  if (retail) {
    state.retailExample = retail.observed_features;
    const change = retail.sensitivity.find((effect) => effect.feature === "positive_line_value");
    if (change) {
      cards.push(["Retail anomaly sensitivity", `On ${retail.local_date}, replacing the positive line value with its training median changed the score from ${retail.score.toFixed(3)} to ${change.score_with_feature_at_fit_median.toFixed(3)}. The cutoff was ${retail.alert_threshold.toFixed(3)}.`]);
    }
  }
  if (example) {
    cards.push(["Retail forecast arithmetic", `The forecast of ${number.format(example.forecast)} invoice lines for ${example.date} is the mean of ${example.prior_same_weekdays.map((point) => count.format(point.value)).join(", ")} lines on the preceding four matching weekdays.`]);
  }
  byId("explanation-cards").replaceChildren(...cards.map(([title, copy]) => {
    const card = element("article");
    card.append(element("h3", title), element("p", copy));
    return card;
  }));
}

function visibleCases() {
  const source = byId("source-filter").value, status = byId("status-filter").value;
  return state.cases.filter((item) => (!source || source === item.source) && (!status || status === item.review.status));
}

async function showHistory() {
  const sequence = ++state.historyRequest;
  const id = state.selectedId;
  const list = byId("review-history");
  if (!id || !byId("history").open) return;
  list.replaceChildren(element("li", "Loading…"));
  try {
    const {history} = await request(`/v1/operations/cases/${encodeURIComponent(id)}/history`);
    if (sequence !== state.historyRequest) return;
    list.replaceChildren(...history.map((entry) => element("li",
      `${statusNames[entry.status]} · ${new Date(entry.updated_at).toLocaleString()}\n${entry.note || "No note recorded."}`)));
    if (!history.length) list.append(element("li", "No review decisions recorded."));
  } catch (error) {
    if (sequence === state.historyRequest) list.replaceChildren(element("li", error.message));
  }
}

function selectCase(item) {
  state.selectedId = item?.id ?? null;
  byId("case-detail").hidden = !item;
  byId("detail-title").textContent = item?.title || "Select a case";
  byId("case-meta").textContent = item ? `${sourceNames[item.source]} · ${item.unit === "retail_day" ? "Retail day" : "Transaction"} · ${item.event_date || "Event date unavailable"}` : "";
  byId("review-result").textContent = "";
  for (const row of byId("case-rows").rows) {
    const selected = row.dataset.id === state.selectedId;
    row.dataset.selected = String(selected);
    row.querySelector("button").setAttribute("aria-pressed", String(selected));
  }
  if (item) {
    byId("case-score").textContent = item.score.toFixed(4);
    byId("case-cutoff").textContent = item.threshold.toFixed(4);
    byId("case-reason").textContent = item.reason;
    byId("case-next").textContent = item.next_step;
    byId("review-status").value = item.review.status;
    byId("review-note").value = item.review.note;
  }
  showHistory();
}

function renderCases() {
  for (const status of Object.keys(statusNames)) {
    byId(`${status}-count`).textContent = state.cases.filter((item) => item.review.status === status).length;
  }
  byId("source-count").textContent = new Set(state.cases.map((item) => item.source)).size;
  const visible = visibleCases();
  byId("case-counter").textContent = `${visible.length} of ${state.cases.length}`;
  byId("empty-cases").hidden = visible.length > 0;
  byId("case-rows").replaceChildren(...visible.map((item) => {
    const row = element("tr"), cell = element("td"), status = element("td");
    row.dataset.id = item.id;
    const label = element("button", item.title);
    label.type = "button";
    label.setAttribute("aria-controls", "case-detail");
    label.addEventListener("click", () => {
      selectCase(item);
      if (window.matchMedia("(max-width: 880px)").matches) {
        byId("detail-title").focus({preventScroll:true});
        byId("detail-title").scrollIntoView({block:"start"});
      }
    });
    cell.append(label, element("small", item.unit === "retail_day" ? "Retail day" : "Transaction"));
    const badge = element("span", statusNames[item.review.status]);
    badge.className = "case-status";
    badge.dataset.status = item.review.status;
    status.append(badge);
    row.append(cell, element("td", sourceNames[item.source]), status);
    return row;
  }));
  selectCase(visible.find((item) => item.id === state.selectedId) || visible[0]);
}

async function loadCases() {
  const response = await request("/v1/operations/cases");
  state.cases = response.cases.sort((a,b) => sourceNames[a.source].localeCompare(sourceNames[b.source]) || a.title.localeCompare(b.title));
  const sources = [...new Set(state.cases.map((item) => item.source))];
  const filter = byId("source-filter"), selected = filter.value;
  filter.replaceChildren(new Option("All sources", ""), ...sources.map((source) => new Option(sourceNames[source], source)));
  filter.value = selected;
  renderCases();
}

async function saveReview(event) {
  event.preventDefault();
  const item = state.cases.find((entry) => entry.id === state.selectedId);
  if (!item || state.saving) return;
  const result = byId("review-result"), button = byId("review-save");
  const change = { status: byId("review-status").value, note: byId("review-note").value, version: item.review.version };
  state.saving = true;
  button.disabled = true;
  result.textContent = "Saving…";
  delete result.dataset.state;
  try {
    const updated = await request(`/v1/operations/cases/${encodeURIComponent(item.id)}/review`, {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(change),
    });
    const index = state.cases.findIndex((entry) => entry.id === item.id);
    state.cases[index] = updated;
    renderCases();
    result.textContent = `Saved review for ${item.title}.`;
  } catch (error) {
    result.dataset.state = "error";
    if (error.status === 409) {
      try {
        await loadCases();
        result.textContent = "Another review was saved first. The queue has been refreshed. Read the latest review before submitting again.";
      } catch (reloadError) {
        result.textContent = `Another review was saved first. Refresh this page to see it. ${reloadError.message}`;
      }
    } else result.textContent = `Review could not be saved. ${error.message}`;
  } finally {
    state.saving = false;
    button.disabled = false;
  }
}

function showView() {
  const performance = ["#performance", "#fraud", "#anomalies", "#explanations"].includes(location.hash);
  byId("performance-view").hidden = !performance;
  byId("operations-view").hidden = performance;
  byId(performance ? "performance-nav" : "operations-nav").setAttribute("aria-current", "page");
  byId(performance ? "operations-nav" : "performance-nav").removeAttribute("aria-current");
  if (performance) drawSeries("forecast-chart", chartRows());
  else drawSeries("outlook-chart", outlookRows());
  if (!["#fraud", "#anomalies", "#explanations"].includes(location.hash)) window.scrollTo(0,0);
}

async function load() {
  const connection = byId("connection");
  try {
    const [health, fraud, anomaly, forecast, backtest, explanations, outlook] = await Promise.all([
      request("/health"),
      Promise.all(fraudSources.map(([name]) => request(`/v1/reports/fraud-${name}`))),
      Promise.all(anomalySources.map(([name]) => request(`/v1/reports/anomaly-${name}`))),
      request("/v1/reports/retail-forecast"),
      request("/v1/forecast/backtest"),
      request("/v1/explanations"),
      request("/v1/forecast"),
    ]);
    byId("credit-metric").textContent = percent.format(fraud[0].test.average_precision);
    byId("paysim-metric").textContent = percent.format(fraud[1].test.precision);
    byId("retail-metric").textContent = `${count.format(anomaly[1].test.alerts)} / ${count.format(anomaly[1].test.rows)}`;
    byId("forecast-metric").textContent = percent.format(forecast.targets.invoice_line_count.holdout.wape);
    tableRows("fraud-rows", fraud.map((report, i) => [
      fraudSources[i][1], report.selected_model.replaceAll("_", " "),
      percent.format(report.test.average_precision), percent.format(report.test.precision), percent.format(report.test.recall),
    ]));
    tableRows("anomaly-rows", anomaly.map((report, i) => [
      anomalySources[i][1],
      `${count.format(report.validation.alerts)} / ${count.format(report.validation.rows)}`,
      `${count.format(report.test.alerts)} / ${count.format(report.test.rows)}`,
      percent.format(report.test.alert_rate),
    ]));
    state.backtest = backtest.predictions;
    state.outlook = outlook.predictions;
    state.forecastReport = forecast;
    renderForecast();
    renderOutlook();
    explain(explanations);
    if (byId("score-model").value.endsWith("online_retail_ii")) renderForm();
    connection.dataset.state = "ready";
    connection.textContent = `API connected · ${health.models_loaded} models`;
  } catch (error) {
    connection.dataset.state = "error";
    connection.textContent = "API unavailable";
    byId("notice").hidden = false;
    byId("notice").textContent = `Could not load dashboard results. ${error.message}`;
  }
}

byId("source-filter").addEventListener("change", renderCases);
byId("status-filter").addEventListener("change", renderCases);
byId("history").addEventListener("toggle", showHistory);
byId("review-form").addEventListener("submit", saveReview);
byId("forecast-target").addEventListener("change", renderForecast);
byId("outlook-target").addEventListener("change", renderOutlook);
byId("score-model").addEventListener("change", renderForm);
byId("score-form").noValidate = true;
byId("score-form").addEventListener("submit", score);
window.addEventListener("resize", () => {
  drawSeries("forecast-chart", chartRows());
  drawSeries("outlook-chart", outlookRows());
});
window.addEventListener("hashchange", showView);
byId("detail-title").tabIndex = -1;
showView();
renderForm();
load();
loadCases().catch((error) => {
  byId("case-counter").textContent = "Unavailable";
  byId("empty-cases").hidden = false;
  byId("empty-cases").textContent = `Could not load review cases. ${error.message}`;
});
