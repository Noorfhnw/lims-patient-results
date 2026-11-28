// All charts of the website, drawn with Google Charts.
// The charts get their numbers from the REST API of the Flask app (fetch + JSON),
// so only the chart is loaded again when the user picks something, not the whole page.

// colours of the charts, the same as in style.css
const INK   = "#212529";
const MUTED = "#6c757d";
const RULE  = "#dee2e6";
const PAPER = "#ffffff";
const FONT  = "Helvetica, Arial, sans-serif";

// result flags: N = normal, H = high, L = low
const FLAG_TEXT   = { N: "inside range", H: "above range", L: "below range" };
const FLAG_COLOUR = { N: "#adb5bd", H: "#dc3545", L: "#0d6efd" };
const FLAG_ORDER  = ["N", "H", "L"];

// women and men in the age chart
const SEX_TEXT   = { female: "women", male: "men", unknown: "unknown" };
const SEX_COLOUR = { female: "#6f42c1", male: "#20c997", unknown: "#dee2e6" };
const SEX_ORDER  = ["female", "male", "unknown"];

// animation when a chart is drawn
const ANIMATION = { startup: true, duration: 500, easing: "out" };

// Google Charts is loaded once. "await chartsReady" waits until it is there
const chartsReady = google.charts.load("current", { packages: ["corechart"] });


// ---------- helpers ----------

// ask the REST API for data, for example getJSON("/api/patients/9")
async function getJSON(url) {
  const start = performance.now();
  const response = await fetch(url);
  const text = await response.text();
  noteApiCall(url, response, text.length, performance.now() - start);
  if (!response.ok) throw new Error("The server answered with status " + response.status);
  await chartsReady;
  return JSON.parse(text);
}

// write the API call into the box "Behind this page" (address, time, number of SQL queries)
function noteApiCall(url, response, characters, milliseconds) {
  const list = document.getElementById("trace-api");
  if (!list) return;
  const line = document.createElement("li");
  const link = document.createElement("a");
  link.href = url;
  link.textContent = "GET " + decodeURIComponent(url);
  line.append(link, document.createElement("br"),
    "status " + response.status + ", " + Math.round(milliseconds) + " ms, "
    + Math.round(characters / 1024) + " kB JSON, "
    + response.headers.get("X-SQL-Queries") + " SQL queries ("
    + response.headers.get("X-SQL-Milliseconds") + " ms in MySQL)");
  list.append(line);
  document.getElementById("trace-api-count").textContent = list.children.length;
}

// remember every chart, so it can be drawn again when the window changes its size
const chartsOnPage = {};  // id of the <div> -> function that draws the chart

function showChart(id, draw) {
  chartsOnPage[id] = draw;
  draw();
}

let resizeTimer;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => Object.values(chartsOnPage).forEach(draw => draw()), 200);
});

// text instead of a chart, for example when there is nothing to draw
function showMessage(id, text) {
  delete chartsOnPage[id];
  const element = document.getElementById(id);
  element.style.height = "auto";
  element.innerHTML = '<p class="muted"></p>';
  element.firstChild.textContent = text;
}

// "2026-10-05 16:53"  ->  "05.10.2026 16:53"
function swissDate(text) {
  const [day, clock] = text.split(" ");
  const [year, month, dayOfMonth] = day.split("-");
  return dayOfMonth + "." + month + "." + year + " " + clock;
}

// count the flags:  [{flag: "N"}, {flag: "H"}]  ->  {N: 1, H: 1, L: 0}
function countFlags(results) {
  const counts = { N: 0, H: 0, L: 0 };
  results.forEach(result => { if (result.flag in counts) counts[result.flag] += 1; });
  return counts;
}


// ---------- the charts ----------

// pie chart: results normal, high and low.  counts = {N: 86, H: 26, L: 6}
function drawFlagPie(id, counts) {
  const used = FLAG_ORDER.filter(flag => counts[flag] > 0);
  if (used.length === 0) return showMessage(id, "No results to show.");

  showChart(id, () => {
    const element = document.getElementById(id);
    element.style.height = "";
    const data = google.visualization.arrayToDataTable(
      [["Flag", "Results"], ...used.map(flag => [FLAG_TEXT[flag], counts[flag]])]);
    new google.visualization.PieChart(element).draw(data, {
      colors: used.map(flag => FLAG_COLOUR[flag]), fontName: FONT, backgroundColor: "transparent",
      pieSliceBorderColor: PAPER, pieSliceText: "value", sliceVisibilityThreshold: 0,
      chartArea: { left: 0, top: 10, right: 0, bottom: 10 },
      legend: { position: "right", alignment: "center", textStyle: { color: INK, fontName: FONT } },
    });
  });
}

// bar chart: results per analysis or per diagnosis, split into normal, high and low.
// A click on a bar opens its page
// rows = [{code: "GLU", name: "Glucose", N: 9, H: 3, L: 0}, ...]
function drawFlagBars(id, rows, address) {
  if (rows.length === 0) return showMessage(id, "No results to show.");

  showChart(id, () => {
    const element = document.getElementById(id);
    element.style.height = (60 + rows.length * 26) + "px";  // one line per analysis
    const data = google.visualization.arrayToDataTable(
      [["Name", ...FLAG_ORDER.map(flag => FLAG_TEXT[flag])], ...rows.map(r => [shortName(r.name), r.N, r.H, r.L])]);
    const chart = new google.visualization.BarChart(element);
    chart.draw(data, {
      isStacked: true, colors: FLAG_ORDER.map(flag => FLAG_COLOUR[flag]), fontName: FONT,
      backgroundColor: "transparent", legend: "none", bar: { groupWidth: "62%" }, animation: ANIMATION,
      chartArea: { left: Math.min(190, element.offsetWidth * 0.45), top: 8, right: 20, bottom: 34 },
      hAxis: { minValue: 0, format: "0", gridlines: { color: RULE }, minorGridlines: { count: 0 },
               baselineColor: INK, textStyle: { color: MUTED } },
      vAxis: { textStyle: { color: INK, fontName: FONT, fontSize: 13 } },
    });
    google.visualization.events.addListener(chart, "select", () => {
      const picked = chart.getSelection()[0];
      if (picked && picked.row !== null) window.location = address + encodeURIComponent(rows[picked.row].code);
    });
  });
}

// long names are cut
function shortName(name) {
  return name.length > 30 ? name.slice(0, 27) + "..." : name;
}

// column chart: results per week, inside, above and below the range
// weeks = [{week: "2026-10-05", N: 20, H: 6, L: 1}, ...]     week = the Monday
function drawWeekColumns(id, weeks) {
  if (weeks.length === 0) return showMessage(id, "No results to show.");

  showChart(id, () => {
    const element = document.getElementById(id);
    element.style.height = "";
    const data = google.visualization.arrayToDataTable(
      [["Week", ...FLAG_ORDER.map(flag => FLAG_TEXT[flag])],
       ...weeks.map(w => [swissDate(w.week + " ").slice(0, 6), w.N, w.H, w.L])]);
    new google.visualization.ColumnChart(element).draw(data, {
      isStacked: true, colors: FLAG_ORDER.map(flag => FLAG_COLOUR[flag]), fontName: FONT,
      backgroundColor: "transparent", legend: "none", bar: { groupWidth: "70%" }, animation: ANIMATION,
      chartArea: { left: 44, top: 12, right: 10, bottom: 46 },
      hAxis: { textStyle: { color: MUTED, fontSize: 11 }, slantedText: weeks.length > 8, slantedTextAngle: 45 },
      vAxis: { minValue: 0, format: "0", gridlines: { color: RULE }, minorGridlines: { count: 0 },
               baselineColor: INK, textStyle: { color: MUTED } },
    });
  });
}

// column chart: patients per age group, women and men
// groups = [{group: "40-59", female: 3, male: 5, unknown: 0}, ...]
function drawAgeColumns(id, groups) {
  const used = SEX_ORDER.filter(sex => groups.some(group => group[sex] > 0));
  if (used.length === 0) return showMessage(id, "No patients to show.");

  showChart(id, () => {
    const element = document.getElementById(id);
    element.style.height = "";
    const data = google.visualization.arrayToDataTable(
      [["Age", ...used.map(sex => SEX_TEXT[sex])], ...groups.map(group => [group.group, ...used.map(sex => group[sex])])]);
    new google.visualization.ColumnChart(element).draw(data, {
      isStacked: true, colors: used.map(sex => SEX_COLOUR[sex]), fontName: FONT, backgroundColor: "transparent",
      bar: { groupWidth: "62%" }, animation: ANIMATION,
      legend: { position: "top", alignment: "end", textStyle: { color: INK, fontName: FONT } },
      chartArea: { left: 36, top: 34, right: 10, bottom: 30 },
      hAxis: { textStyle: { color: MUTED } },
      vAxis: { minValue: 0, format: "0", gridlines: { color: RULE }, minorGridlines: { count: 0 },
               baselineColor: INK, textStyle: { color: MUTED } },
    });
  });
}

// one line of the tooltip of a point or column
function tooltip(value, unit, withPatient) {
  let text = withPatient ? value.patient + "\n" : "";
  text += swissDate(value.time) + "\n" + value.value + " " + unit + " (" + (FLAG_TEXT[value.flag] || "no flag") + ")";
  if (value.comment) text += "\n" + value.comment;
  return text;
}

// column chart: every value of one analysis in the order of time, the colour shows the flag.
// A click on a column opens the patient
// values = [{time: "2026-10-05 16:53", patient: "Anna Keller", patient_id: 3, value: "6.9", number: 6.9, flag: "H"}, ...]
function drawValueColumns(id, values, unit) {
  const points = values.filter(value => value.number !== null);  // "<3" is not a number
  if (points.length === 0) return showMessage(id, "No values that can be drawn.");

  showChart(id, () => {
    const element = document.getElementById(id);
    element.style.height = "";
    const data = new google.visualization.DataTable();
    data.addColumn("string", "Result");
    data.addColumn("number", unit);
    data.addColumn({ type: "string", role: "style" });
    data.addColumn({ type: "string", role: "tooltip" });
    points.forEach(point => data.addRow(
      [point.patient + ", " + swissDate(point.time), point.number, FLAG_COLOUR[point.flag] || MUTED,
       tooltip(point, unit, true)]));
    const chart = new google.visualization.ColumnChart(element);
    chart.draw(data, {
      legend: "none", fontName: FONT, backgroundColor: "transparent", bar: { groupWidth: "70%" },
      animation: ANIMATION, chartArea: { left: 56, top: 12, right: 10, bottom: 16 },
      hAxis: { textPosition: "none", baselineColor: INK },
      vAxis: { minValue: 0, title: unit, titleTextStyle: { color: MUTED, italic: false },
               gridlines: { color: RULE }, minorGridlines: { count: 0 }, baselineColor: INK,
               textStyle: { color: MUTED } },
    });
    google.visualization.events.addListener(chart, "select", () => {
      const picked = chart.getSelection()[0];
      if (picked && picked.row !== null) window.location = "/patient/" + points[picked.row].patient_id;
    });
  });
}

// curve: the values of one analysis of one patient over time
// values = [{time: "2026-10-05 16:53", value: "6.9", number: 6.9, flag: "H", comment: null}, ...]
function drawCurve(id, values, unit) {
  const points = values.filter(value => value.number !== null);
  if (points.length === 0) return showMessage(id, "No values that can be drawn.");

  showChart(id, () => {
    const element = document.getElementById(id);
    element.style.height = "";
    const data = new google.visualization.DataTable();
    data.addColumn("string", "Measured");
    data.addColumn("number", unit);
    data.addColumn({ type: "string", role: "style" });
    data.addColumn({ type: "string", role: "tooltip" });
    points.forEach(point => data.addRow(
      [swissDate(point.time).slice(0, 6), point.number,                  // "05.10." under the point
       "point { size: 7; fill-color: " + (FLAG_COLOUR[point.flag] || MUTED) + "; }",
       tooltip(point, unit, false)]));
    new google.visualization.LineChart(element).draw(data, {
      legend: "none", colors: [MUTED], lineWidth: 2, pointSize: 7, fontName: FONT,
      backgroundColor: "transparent", animation: ANIMATION,
      chartArea: { left: 60, top: 16, right: 24, bottom: 36 },
      hAxis: { textStyle: { color: MUTED }, baselineColor: INK },
      vAxis: { title: unit, titleTextStyle: { color: MUTED, italic: false }, gridlines: { color: RULE },
               minorGridlines: { count: 0 }, baselineColor: INK, textStyle: { color: MUTED } },
    });
  });
}


// ---------- load the numbers from the API and draw ----------

// charts of the search hits. A chart is drawn when the page has a <div> with its id (chart-flags, chart-weeks ...)
// loadSearchCharts("glucose", true)   glucose results outside the reference range
async function loadSearchCharts(term, onlyAbnormal) {
  let url = "/api/search";
  if (term) url += "/" + encodeURIComponent(term);
  if (onlyAbnormal) url += "?flag=abnormal";
  const onPage = id => document.getElementById(id) !== null;
  try {
    const data = await getJSON(url);
    if (onPage("chart-flags"))     drawFlagPie("chart-flags", data.flags);
    if (onPage("chart-analyses"))  drawFlagBars("chart-analyses", data.analyses, "/analysis/");
    if (onPage("chart-diagnoses")) drawFlagBars("chart-diagnoses", data.diagnoses, "/diagnosis/");
    if (onPage("chart-weeks"))     drawWeekColumns("chart-weeks", data.weeks);
    if (onPage("chart-ages"))      drawAgeColumns("chart-ages", data.ages);
    return data;
  } catch (error) {
    showMessage("chart-flags", "The charts could not be loaded: " + error.message);
  }
}
