const $ = (id) => document.getElementById(id);
const esc = (x) =>
  String(x)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const num = (x, d = 2) =>
  Number(x).toLocaleString("en-US", { maximumFractionDigits: d });
const cash = (x) => (x < 0 ? "−" : "") + "₹" + num(Math.abs(x));
const pct = (x) => num(x * 100, 1) + "%";
const row = (k, v) =>
  '<div class="row detail"><span>' +
  esc(k) +
  "</span><b>" +
  esc(v) +
  "</b></div>";
const stats = (items) =>
  "<div class=stats>" +
  items
    .map(
      ([k, v]) =>
        "<div><small>" +
        esc(k) +
        "</small><strong>" +
        esc(v) +
        "</strong></div>",
    )
    .join("") +
  "</div>";
const table = (rows) =>
  "<div class=table><table>" +
  rows
    .map(
      (r, i) =>
        "<tr>" +
        r
          .map((v) =>
            i ? "<td>" + esc(v) + "</td>" : "<th>" + esc(v) + "</th>",
          )
          .join("") +
        "</tr>",
    )
    .join("") +
  "</table></div>";
const W = $("workspace");
let info,
  last,
  report,
  request = 0,
  lastQ = "",
  scenario = null;
async function api(action, params = {}) {
  const res = await fetch("/api", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, ...params }),
  });
  if (!res.ok)
    throw Error(
      "Unable to run analysis. Check the input file or local server.",
    );
  const data = await res.json();
  if (data.error) throw Error(data.error);
  return data;
}
window.addEventListener("unhandledrejection", (e) => {
  $("error").hidden = false;
  $("error").textContent = e.reason.message;
});
function msg(text, cls = "reply", suffix = "") {
  $("messages").insertAdjacentHTML(
    "beforeend",
    '<div class="' + cls + '">' + esc(text) + suffix + "</div>",
  );
  $("messages").scrollTop = $("messages").scrollHeight;
}
function active(key) {
  document
    .querySelectorAll("nav button")
    .forEach((b) => b.classList.toggle("active", b.dataset.page === key));
  $("error").hidden = true;
  document.querySelector("article").scrollTop = 0;
  return ++request;
}
async function setup(action = "info", opts = {}) {
  info = await api(action, opts);
  report = null;
  last = null;
  scenario = null;
  $("modal").close();
  $("messages").innerHTML = "";
  $("dataset").textContent =
    (info.demo ? "Demo ledger" : "Imported CSV") +
    " · " +
    num(info.used) +
    " rows";
  $("engine").textContent = info.llm ? "Qwen · local" : "Local rules";
  const year = info.end.slice(0, 4);
  const questions = [
    "Revenue by month in " + year,
    "What was profit by region in " + year + "?",
    "If I increase marketing by 20% and reduce prices by 5%, what happens to net profit?",
  ];
  $("suggest").innerHTML =
    "<small>Try another question</small>" +
    questions.map((q) => "<button>" + esc(q) + "</button>").join("");
  await ask(
    info.demo
      ? "Which regions are driving the revenue decline in 2025?"
      : "Revenue by region in " + year,
  );
}
function bars(pairs, format, compare = false) {
  const max = Math.max(1, ...pairs.map((p) => Math.abs(p[1])));
  const split = compare || pairs.some((p) => p[1] < 0);
  return (
    "<div class=chart>" +
    pairs
      .map(([label, n]) => {
        const width = ((split ? 50 : 100) * Math.abs(n)) / max;
        const left = split ? 50 - (n < 0 ? width : 0) : 0,
          color =
            n < 0
              ? "var(--orange)"
              : compare
                ? "var(--green)"
                : "var(--purple)";
        return (
          '<div class=barrow><span style="overflow-wrap:anywhere">' +
          esc(label) +
          '</span><div class=rail style="--zero:' +
          (split ? 50 : 0) +
          '%"><i style="left:' +
          left +
          "%;width:" +
          width +
          "%;background:" +
          color +
          '"></i></div><strong style="color:' +
          color +
          '">' +
          esc(format(n)) +
          "</strong></div>"
        );
      })
      .join("") +
    "</div>"
  );
}
function renderAnswer(tab = "Chart") {
  const {
    plan: p,
    records,
    story,
    sql,
    params,
    checks,
    count,
    confidence,
    expected,
    proposed,
  } = last;
  const fmt = (n) => (p.metric === "units" ? num(n) : cash(n / 100));
  const name =
    p.group === "month" ? "Month" : p.group === "region" ? "Region" : "Scope";
  const labels = (r) =>
    p.group === "month"
      ? new Date(2024, +r.label - 1, 1).toLocaleString("en", { month: "short" })
      : r.label;
  const rows = [
    [
      name,
      ...(p.compare ? ["Previous", "Current", "Change"] : ["Total"]),
      "Rows",
    ],
    ...records.map((r) => [
      labels(r),
      ...(p.compare
        ? [fmt(r.prior), fmt(r.current), fmt(r.value)]
        : [fmt(r.value)]),
      r.rows,
    ]),
  ];
  W.innerHTML =
    "<div class=row><div class=status>Verified · " +
    Object.keys(checks).length +
    " checks passed</div><button id=export>Export CSV ↓</button></div><h1 id=headline>" +
    esc(story.text) +
    "</h1><div class=scope>" +
    esc(story.scope) +
    " · " +
    num(count) +
    " rows</div>" +
    (confidence === "Limited"
      ? "<div class=warn>Limited coverage. Used " +
        num(count) +
        " of " +
        num(expected) +
        " expected region-days. Check data quality before interpreting totals.</div>"
      : "") +
    "<div class=tabs>" +
    ["Chart", "Results", "Show your work"]
      .map(
        (x) =>
          '<button class="' +
          (x === tab ? "active" : "") +
          '">' +
          x +
          "</button>",
      )
      .join("") +
    "</div><div id=view></div>";
  if (tab === "Chart")
    $("view").innerHTML =
      "<section><div class=row><h2>" +
      esc(p.metric[0].toUpperCase() + p.metric.slice(1)) +
      (p.compare ? " change" : "") +
      (p.group === "total" ? "" : " by " + p.group) +
      "</h2>" +
      (p.compare
        ? "<div class=key><span class=bad>Decline</span><span class=good>Growth</span></div>"
        : "") +
      "</div>" +
      bars(
        records.map((r) => [labels(r), r.value]),
        fmt,
        p.compare,
      ) +
      "<small>" +
      (p.compare
        ? "Current minus previous year. The center line is zero."
        : "Totals across the selected date range.") +
      '</small></section><div class="row between"><small>Confidence in arithmetic · ' +
      confidence +
      "</small><button id=proof>Inspect verification →</button></div>";
  if (tab === "Results") $("view").innerHTML = table(rows);
  if (tab === "Show your work")
    $("view").innerHTML =
      "<section><h2>Execution plan</h2><p>" +
      esc(lastQ) +
      "</p>" +
      row("Metric", p.metric) +
      row("Filter", p.region || "All regions") +
      row("Group by", p.group) +
      row("Source", num(count) + " sales rows joined to markets") +
      row("Period", story.scope) +
      row(
        "Planner",
        info.llm
          ? "Qwen suggested " +
              proposed +
              (p.metric === proposed ? " · matched" : " · corrected")
          : "Semantic rules",
      ) +
      '<h3 style="margin-top:20px">Read-only DuckDB query</h3><pre>' +
      esc(sql) +
      "\n\nParameters: " +
      esc(JSON.stringify(params)) +
      "</pre></section><section><h2>Independent checks</h2>" +
      Object.keys(checks)
        .map((k) => row(k, "Passed"))
        .join("") +
      "<p>Confidence is " +
      confidence.toLowerCase() +
      ". A restricted arithmetic interpreter recomputes each amount from the source ledger. The critic compares period labels, explanation and chart against the plan. Confidence covers numerical agreement and data coverage, not user intent or source truth.</p>" +
      table(rows) +
      '<button id=sourceRows style="margin-top:16px">Inspect source rows</button><div id=raw></div></section>';
  if ($("sourceRows"))
    $("sourceRows").onclick = async () => {
      const result = await api("source", { question: lastQ });
      if (!$("raw")) return;
      $("raw").innerHTML =
        "<p>First 100 of " +
        num(result.rows.length) +
        " rows · prices and expenses in INR.</p>" +
        table([
          [
            "Date",
            "Region",
            "Units",
            "Price",
            "Unit cost",
            "Marketing",
            "Overhead",
          ],
          ...result.rows.slice(0, 100),
        ]) +
        "<button id=downloadRows>Download all source rows</button>";
      $("downloadRows").onclick = () => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(
          new Blob(
            [
              [
                "date,region,units,price,unit_cost,marketing,overhead",
                ...result.rows.map((r) => r.join(",")),
              ].join("\n"),
            ],
            { type: "text/csv" },
          ),
        );
        a.download = "source-rows.csv";
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
      };
    };
  document
    .querySelectorAll(".tabs button")
    .forEach((b) => (b.onclick = () => renderAnswer(b.textContent)));
  if ($("proof")) $("proof").onclick = () => renderAnswer("Show your work");
  $("export").onclick = () => {
    const text = rows
      .map((r) =>
        r.map((x) => '"' + String(x).replaceAll('"', '""') + '"').join(","),
      )
      .join("\r\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
    a.download = "datapilot-result.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
}
async function ask(q) {
  if (!q.trim()) return;
  const id = active("ask");
  msg(q, "question");
  $("q").value = "";
  $("submit").disabled = true;
  W.innerHTML = "<p>Checking the question against the ledger…</p>";
  try {
    const data = await api("ask", { question: q });
    if (id !== request) return;
    if (data.clarify) {
      const html = data.options
        .map((x) => "<button>" + esc(x) + "</button>")
        .join("");
      msg(data.clarify, "reply", "<div>" + html + "</div>");
      W.innerHTML =
        "<h1>Clarification needed</h1><p>" +
        esc(data.clarify) +
        "</p><div class=tools>" +
        html +
        "</div><section><h2>Available measures</h2><p>Revenue, units, marketing, gross profit and net profit. Group by region or month, or filter by a single region.</p><p>Example: Revenue by region from " +
        info.end.slice(0, 4) +
        "-01-01 to " +
        info.end.slice(0, 4) +
        "-03-31</p></section>";
      const resolve = (b) => {
        b.onclick = () =>
          ask(
            /profits?/i.test(q)
              ? q.replace(/profits?/i, b.textContent)
              : q + " for " + b.textContent,
          );
      };
      W.querySelectorAll("button").forEach(resolve);
      $("messages")
        .lastElementChild.querySelectorAll("button")
        .forEach(resolve);
      return;
    }
    if (data.scenario) {
      scenario = data.scenario;
      msg(
        "I’ll model one region-day. Review the region, inputs and uncertainty range in Model lab.",
      );
      return await model();
    }
    last = data;
    lastQ = q;
    msg(
      data.story.text,
      "reply",
      "<p>Checked against " +
        num(data.count) +
        " source rows. " +
        (data.plan.compare
          ? "Bars show the signed change over the same period a year earlier."
          : "") +
        "</p>",
    );
    renderAnswer();
  } finally {
    $("submit").disabled = false;
  }
}
function quality() {
  active("quality");
  W.innerHTML =
    "<h1>Data quality</h1><p>" +
    esc(info.start) +
    " to " +
    esc(info.end) +
    " · " +
    (info.demo ? "Synthetic retail data" : "Imported ledger") +
    "</p><section><h2>" +
    info.score +
    " / 100</h2>" +
    stats([
      ["Rows used", num(info.used)],
      ["Invalid excluded", info.invalid],
      ["Duplicate keys", info.duplicates],
      ["Missing region-days", info.missing],
    ]) +
    "<p>Score = valid unique rows ÷ submitted rows × calendar coverage × 100. This checks structure and completeness. It cannot establish whether reported sales are truthful.</p></section><section><h2>Source preview</h2><p>One record per day and region. All monetary values in INR.</p>" +
    table([
      [
        "Date",
        "Region",
        "Units",
        "Price",
        "Unit cost",
        "Marketing",
        "Overhead",
      ],
      ...info.preview.map((r) => [
        ...r.slice(0, 3),
        ...r.slice(3).map((n) => cash(n / 100)),
      ]),
    ]) +
    "</section><section><h2>Metric dictionary</h2>" +
    row("Revenue", "Units × price") +
    row("Gross profit", "Revenue − units × unit cost") +
    row("Net profit", "Gross profit − marketing − overhead") +
    row("Relationship", "Sales → markets on market ID") +
    "</section>";
}
async function model() {
  const id = active("model");
  W.innerHTML =
    "<h1>Model lab</h1><p>Fitting three demand models, calibrating intervals and checking SHAP contributions…</p>";
  if (!report) report = await api("train");
  if (id !== request) return;
  const { test, scores, winner, importance, size, explained } = report;
  W.innerHTML =
    "<h1>What happens to daily profit?</h1><p>Adjust one observed region-day and estimate the change in demand and profit.</p><section><div class=split><label>Region<select id=region>" +
    info.regions.map((r) => "<option>" + esc(r) + "</option>").join("") +
    "</select></label><label>Outcome<select id=metric><option>net profit</option><option>gross profit</option></select></label><label>Marketing change <b id=mval></b><input type=range min=-80 max=200 id=marketing></label><label>Price change <b id=pval></b><input type=range min=-60 max=100 id=price></label></div><div id=estimate></div></section><section><h2>Demand model selection</h2><p>" +
    esc(winner) +
    " selected by lowest validation MAE. Errors are in units per region-day.</p>" +
    table([
      ["Algorithm", "Validation MAE", "RMSE"],
      ...scores.map((s) => [s.name, num(s.mae), num(s.rmse)]),
    ]) +
    stats([
      ["Test MAE", num(test.mae)],
      ["Mean baseline", num(test.baseline)],
      ["Test R²", test.r2 === null ? "N/A" : num(test.r2)],
      ["Test coverage", pct(test.coverage)],
    ]) +
    "<p>Chronological rows · " +
    size.join(" / ") +
    " for training, selection, calibration and final testing. The winner is refit on the first two blocks.</p></section><section><h2>What influenced demand?</h2><p>Mean absolute TreeSHAP contributions in units across " +
    explained +
    " held-out examples. These reflect model behavior, not causal effects.</p>" +
    bars(importance.slice(0, 8), num) +
    "</section>";
  const s = scenario || { marketing: 20, price: -5 };
  $("region").value = s.region || info.regions[0];
  $("metric").value = s.metric || "net profit";
  $("marketing").value = s.marketing;
  $("price").value = s.price;
  let token = 0;
  async function update() {
    const n = ++token;
    scenario = Object.fromEntries(
      ["region", "metric", "marketing", "price"].map((k) => [k, $(k).value]),
    );
    $("mval").textContent = scenario.marketing + "%";
    $("pval").textContent = scenario.price + "%";
    const v = await api("scenario", scenario);
    if (id !== request || n !== token) return;
    $("estimate").innerHTML =
      stats([
        ["Baseline profit", cash(v.baseline)],
        ["Scenario profit", cash(v.estimate)],
        ["Change", cash(v.estimate - v.baseline)],
      ]) +
      row("Nominal 90% prediction interval", v.band.map(cash).join(" to ")) +
      "<p>" +
      esc(v.region) +
      " · " +
      v.day +
      " · " +
      num(v.units) +
      " estimated units. Price " +
      cash(v.original[0]) +
      " → " +
      cash(v.adjusted[0]) +
      ". Marketing " +
      cash(v.original[1]) +
      " → " +
      cash(v.adjusted[1]) +
      ".</p>" +
      v.warnings.map((w) => "<div class=warn>" + esc(w) + "</div>").join("") +
      "<small>Predictive association only. The interval uses held-out absolute demand errors with fixed costs and prices. Coverage can deteriorate outside historical conditions.</small>";
  }
  for (const k of ["region", "metric", "marketing", "price"])
    $(k).oninput = update;
  await update();
}
async function research() {
  const id = active("bench"),
    { summary, cases } = await api("research");
  if (id !== request) return;
  W.innerHTML =
    "<h1>Can verification catch mistakes?</h1><p>60 controlled questions · Qwen 2.5 0.5B Instruct Q4_K_M · synthetic demo ledger only</p><section><h2>Exact numerical matches</h2>" +
    bars(
      summary.map((s) => [s.name, s.correct]),
      (n) => n + " / 60",
    ) +
    table([
      ["Method", "Accuracy", "Error rate", "Mean time", "Repairs"],
      ...summary.map((s) => [
        s.name,
        pct(s.correct / s.total),
        pct(s.errors / s.total),
        s.ms + " ms",
        s.repaired,
      ]),
    ]) +
    '<p>Single LLM encodes all five plan fields. Agents use the model for the metric and rules for scope. Verification checks the plan and recomputes the result, retrying mismatches with the rule-based plan.</p><p>The deterministic rules alone also solved 60/60. This is a small template suite, not evidence of unrestricted language accuracy. Times exclude loading the model.</p></section><section><h2>Inspect a benchmark case</h2><select id=case style="margin:15px 0">' +
    cases
      .map(
        (c, i) => '<option value="' + i + '">' + esc(c.question) + "</option>",
      )
      .join("") +
    "</select><div id=trace></div></section>";
  $("case").onchange = () => {
    const i = +$("case").value;
    $("trace").innerHTML =
      "<small>Exact ledger values in paise or units</small><pre>Expected\n" +
      esc(JSON.stringify(cases[i].expected, null, 2)) +
      "</pre>" +
      summary
        .map((s) => {
          const r = s.runs[i];
          return (
            row(s.name, r.correct ? "Matched" : "Failed") +
            "<pre>" +
            esc(JSON.stringify(r.predicted)) +
            "</pre>"
          );
        })
        .join("");
  };
  $("case").onchange();
}
$("ask").onsubmit = (e) => {
  e.preventDefault();
  ask($("q").value);
};
$("q").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("ask").requestSubmit();
  }
};
$("new").onclick = () => {
  $("messages").innerHTML = "";
  $("q").focus();
};
$("suggest").onclick = (e) => {
  if (e.target.tagName === "BUTTON") ask(e.target.textContent);
};
document.querySelector("nav").onclick = (e) => {
  const page = e.target.dataset.page;
  if (page === "ask") {
    active("ask");
    if (last) renderAnswer();
    else ask("Revenue by region");
  }
  if (page === "quality") quality();
  if (page === "model") model();
  if (page === "bench") research();
};
$("dataset").onclick = () => $("modal").showModal();
$("close").onclick = () => $("modal").close();
$("reset").onclick = () => setup("reset");
$("upload").onclick = async () => {
  const f = $("file").files[0];
  if (!f || f.size > 4000000) {
    $("warning").textContent = "Select a CSV under 4 MB.";
    return;
  }
  try {
    await setup("import", { text: await f.text() });
  } catch (e) {
    $("warning").textContent = e.message;
  }
};
setup();
