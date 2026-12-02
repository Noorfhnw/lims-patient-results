// table and curve always show the same analysis
const record = document.querySelector(".record-layout");
const lines = Array.from(record.querySelectorAll("tr.line"));
const sectionSelect = document.getElementById("section");
const outsideOnly = document.getElementById("only-outside");
const trendContent = document.getElementById("trend-content");
const trendStatus = document.getElementById("trend-status");
const flagLabels = { H: "High", L: "Low", N: "Normal" };
let selectedLine;
let selectionVersion = 0;

function updateFlag(element, flag) {
  element.textContent = flagLabels[flag] || flag || "-";
  element.className = "flag " + (flagLabels[flag] ? "flag-" + flag : "");
}

// difference to the measurement before: "+12", "-3.5" or "0". Empty for the first one and for values like "<3"
function changeText(point, before) {
  if (!before || point.number === null || before.number === null) return "";
  const decimals = (String(point.value).split(".")[1] || "").length;  // as many decimals as the value
  const difference = point.number - before.number;
  return (difference > 0 ? "+" : "") + difference.toFixed(decimals);
}

async function selectAnalysis(line, remember = false) {
  const version = ++selectionVersion;
  selectedLine = line;
  lines.forEach(row => {
    row.classList.toggle("chosen", row === line);
    row.querySelector("button").setAttribute("aria-pressed", String(row === line));
  });
  trendContent.hidden = true;
  trendStatus.hidden = false;
  trendStatus.textContent = line ? "Loading measurements..." : "No analysis matches the selected filters.";
  document.getElementById("curve-code").textContent = line ? line.dataset.code : "";
  if (!line) return;

  const code = line.dataset.code;
  const url = record.dataset.api + "/analyses/" + encodeURIComponent(code);
  if (remember) {
    const address = new URL(window.location.href);
    address.searchParams.set("analysis", code);
    window.history.replaceState(null, "", address);
  }
  try {
    const data = await getJSON(url);
    if (version !== selectionVersion) return;
    const latest = data.values[data.values.length - 1];
    document.getElementById("curve-name").textContent = data.analysis.name;
    document.getElementById("curve-value").textContent = latest.value ?? "-";
    document.getElementById("curve-unit").textContent = data.analysis.unit || "";
    document.getElementById("curve-time").textContent = "Latest measurement: " + swissDate(latest.time);
    updateFlag(document.getElementById("curve-flag"), latest.flag);
    const body = document.getElementById("trend-rows");
    body.replaceChildren();
    // every measurement together with the one before it
    const pairs = data.values.map((point, index) => ({ point, before: data.values[index - 1] }));
    pairs.slice(-4).reverse().forEach(({ point, before }) => {
      const row = body.insertRow();
      row.insertCell().textContent = swissDate(point.time);
      const value = row.insertCell();
      value.className = "num";
      value.textContent = point.value ?? "-";
      const change = row.insertCell();
      change.className = "num";
      change.textContent = changeText(point, before);
      updateFlag(row.insertCell(), point.flag);
    });
    const skipped = data.values.filter(point => point.number === null || !point.time);
    const note = document.getElementById("curve-note");
    note.hidden = !skipped.length;
    note.textContent = "Excluded from curve: " + skipped.map(p => (p.value ?? "-") + " (" + swissDate(p.time) + ")").join(", ");
    const loinc = document.getElementById("curve-loinc");
    loinc.hidden = !data.analysis.loinc_num;
    if (!loinc.hidden) {
      loinc.href = "https://loinc.org/" + encodeURIComponent(data.analysis.loinc_num);
      loinc.textContent = "LOINC " + data.analysis.loinc_num;
    }
    document.getElementById("curve-analysis").href = record.dataset.analysisUrl.replace("__code__", encodeURIComponent(code));
    document.getElementById("curve-json").href = url;
    trendStatus.hidden = true;
    trendContent.hidden = false;
    drawCurve("chart-curve", data.values, data.analysis.unit || "");
  } catch (error) {
    if (version === selectionVersion) {
      trendStatus.textContent = "Measurements could not be loaded. Select the analysis to retry.";
      trendStatus.hidden = false;
      trendContent.hidden = true;
    }
  }
}

function filterLines() {
  record.querySelectorAll("tbody[data-section]").forEach(group => {
    let count = 0;
    group.querySelectorAll("tr.line").forEach(line => {
      line.hidden = (sectionSelect.value !== "" && group.dataset.section !== sectionSelect.value)
                 || (outsideOnly.checked && line.dataset.outside !== "1");
      if (!line.hidden) count++;
    });
    group.hidden = count === 0;
  });
  const first = lines.find(line => !line.hidden);
  document.getElementById("no-lines").hidden = Boolean(first);
  if (!selectedLine || selectedLine.hidden) selectAnalysis(first);
}

lines.forEach(line => line.addEventListener("click", async () => {
  await selectAnalysis(line, true);
  if (selectedLine === line && window.matchMedia("(max-width: 900px)").matches) {
    document.getElementById("trend-panel").scrollIntoView();
  }
}));
sectionSelect.addEventListener("change", filterLines);
outsideOnly.addEventListener("change", filterLines);
const requested = new URLSearchParams(location.search).get("analysis");
selectAnalysis(lines.find(line => line.dataset.code === requested) ||
               lines.reduce((best, line) => Number(line.dataset.count) > Number(best.dataset.count) ? line : best));
