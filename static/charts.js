// All charts of the website, drawn with Google Charts.
// The charts get their numbers from the REST API of the Flask app (fetch + JSON),
// so only the chart is loaded again when the user picks something, not the whole page.

// colours of the charts, the same as in style.css
const INK   = "#111111";
const MUTED = "#636363";
const RULE  = "#dedede";
const PAPER = "#ffffff";
const FONT  = "Helvetica, Arial, sans-serif";

// result flags: N = normal, H = high, L = low
const FLAG_TEXT   = { N: "inside range", H: "above range", L: "below range" };
const FLAG_COLOUR = { N: "#adb5bd", H: "#d72b39", L: "#0d6efd" };
const FLAG_ORDER  = ["N", "H", "L"];

// women and men in the age chart
const SEX_TEXT   = { female: "women", male: "men", unknown: "unknown" };
const SEX_ORDER  = ["female", "male", "unknown"];

// animation when a chart is drawn
const ANIMATION = { startup: true, duration: 500, easing: "out" };

// Google Charts is loaded once. "await chartsReady" waits until it is there
const chartsReady = window.google?.charts
  ? google.charts.load("current", { packages: ["corechart"] }).then(() => true, () => false)
  : Promise.resolve(false);


// ---------- helpers ----------

// ask the REST API for data, for example getJSON("/api/patients/9")
async function getJSON(url) {
  const start = performance.now();
  const response = await fetch(url);
  const text = await response.text();
  noteApiCall(url, response, text.length, performance.now() - start);
  if (!response.ok) throw new Error("The server answered with status " + response.status);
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

function showChart(id, draw, fallback) {
  const render = () => chartsReady.then(ready => {
    if (chartsOnPage[id] !== render) return;
    if (ready) draw();
    else if (fallback) fallback();
    else showMessage(id, "Google Charts is unavailable. The report tables are available below.");
  });
  chartsOnPage[id] = render;
  render();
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
  if (!text) return "Time not recorded";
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
  }, () => {
    const element = document.getElementById(id);
    const total = used.reduce((sum, flag) => sum + counts[flag], 0);
    element.style.height = "auto";
    element.replaceChildren();
    used.forEach(flag => {
      const label = document.createElement("label");
      const meter = document.createElement("meter");
      meter.max = total;
      meter.value = counts[flag];
      label.append(meter, " " + FLAG_TEXT[flag] + " (" + counts[flag] + ")");
      element.append(label, document.createElement("br"));
    });
  });
}

// pie chart: share of every diagnosis (or analysis) in all results. Small slices become "Other".
// A click on a slice opens address + code, for example "/diagnosis/E11"
// rows = [{code: "E11", name: "Type 2 diabetes mellitus", N: 203, H: 95, L: 11}, ...]
const SHARE_COLOURS = ["#333333", "#d72b39", "#777777", "#e8848c", "#a6a6a6", "#f1b9be", "#555555", "#c9c9c9", "#8c8c8c"];

// smallest = slices below this share go into "Other", colours = colours of the slices
function drawSharePie(id, rows, address, smallest, colours) {
  if (rows.length === 0) return showMessage(id, "Nothing to show.");

  showChart(id, () => {
    const element = document.getElementById(id);
    element.style.height = "";
    const data = google.visualization.arrayToDataTable(
      [["Name", "Number"], ...rows.map(r => [r.code, r.N + r.H + r.L])]);
    const chart = new google.visualization.PieChart(element);
    chart.draw(data, {
      colors: colours || SHARE_COLOURS, fontName: FONT, backgroundColor: "transparent", pieSliceBorderColor: PAPER,
      pieSliceText: "percentage", sliceVisibilityThreshold: smallest === undefined ? 0.04 : smallest,
      pieResidueSliceLabel: "Other",
      pieResidueSliceColor: "#dedede", chartArea: { left: 4, top: 10, right: 4, bottom: 10 },
      legend: { position: "right", alignment: "center", textStyle: { color: INK, fontName: FONT } },
    });
    google.visualization.events.addListener(chart, "select", () => {
      const picked = chart.getSelection()[0];
      if (address && picked && picked.row !== null && rows[picked.row]) {
        window.location = address + encodeURIComponent(rows[picked.row].code);
      }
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

// bar chart: for every diagnosis the patients the lab supports and the patients it does not
// diagnoses = [{icd10_code: "E11", diagnosis_name: "...", supported: 12, not_supported: 1}, ...]
function drawSupportBars(id, diagnoses) {
  const rows = diagnoses.filter(d => d.supported + d.not_supported > 0);
  if (rows.length === 0) return showMessage(id, "Nothing to show.");

  showChart(id, () => {
    const element = document.getElementById(id);
    element.style.height = (76 + rows.length * 22) + "px";  // one line per diagnosis
    const data = google.visualization.arrayToDataTable(
      [["Diagnosis", "supported", "not supported"], ...rows.map(d => [d.icd10_code, d.supported, d.not_supported])]);
    const chart = new google.visualization.BarChart(element);
    chart.draw(data, {
      isStacked: true, colors: ["#a6a6a6", FLAG_COLOUR.H], fontName: FONT, backgroundColor: "transparent",
      bar: { groupWidth: "66%" }, animation: ANIMATION,
      legend: { position: "top", alignment: "end", textStyle: { color: INK, fontName: FONT } },
      chartArea: { left: 42, top: 30, right: 14, bottom: 30 },
      hAxis: { minValue: 0, format: "0", gridlines: { color: RULE }, minorGridlines: { count: 0 },
               baselineColor: INK, textStyle: { color: MUTED } },
      vAxis: { textStyle: { color: INK, fontName: FONT, fontSize: 12 } },
    });
    google.visualization.events.addListener(chart, "select", () => {
      const picked = chart.getSelection()[0];
      if (picked && picked.row !== null) window.location = "/diagnosis/" + encodeURIComponent(rows[picked.row].icd10_code);
    });
  });
}

// bar chart with one bar per person (doctor or technician)
// rows   = [{id: 3, name: "Andrea Kessler", tests: 60, orders: 17}, ...]
// series = which numbers are drawn: [{key: "tests", label: "ordered tests", colour: "#555555"}]
// a click on a bar opens address + id, for example /search?doctor=3
function drawPersonBars(id, rows, series, address) {
  if (rows.length === 0) return showMessage(id, "Nothing to show.");

  showChart(id, () => {
    const element = document.getElementById(id);
    element.style.height = (70 + rows.length * 30) + "px";  // one line per person
    const data = google.visualization.arrayToDataTable(
      [["Name", ...series.map(s => s.label)], ...rows.map(row => [row.name, ...series.map(s => row[s.key])])]);
    const chart = new google.visualization.BarChart(element);
    chart.draw(data, {
      isStacked: true, colors: series.map(s => s.colour), fontName: FONT, backgroundColor: "transparent",
      bar: { groupWidth: "62%" }, animation: ANIMATION,
      legend: { position: "top", alignment: "end", textStyle: { color: INK, fontName: FONT } },
      chartArea: { left: Math.min(170, element.offsetWidth * 0.45), top: 30, right: 20, bottom: 34 },
      hAxis: { minValue: 0, format: "0", gridlines: { color: RULE }, minorGridlines: { count: 0 },
               baselineColor: INK, textStyle: { color: MUTED } },
      vAxis: { textStyle: { color: INK, fontName: FONT, fontSize: 13 } },
    });
    google.visualization.events.addListener(chart, "select", () => {
      const picked = chart.getSelection()[0];
      if (picked && picked.row !== null) window.location = address + rows[picked.row].id;
    });
  });
}

// long names are cut
function shortName(name) {
  return name.length > 30 ? name.slice(0, 27) + "..." : name;
}

// line chart: results per week, one line for all and one each for high and low
// weeks = [{week: "2026-10-05", N: 20, H: 6, L: 1}, ...]     week = the Monday
function drawWeekLine(id, weeks) {
  if (weeks.length === 0) return showMessage(id, "No results to show.");

  showChart(id, () => {
    const element = document.getElementById(id);
    element.style.height = "";
    const data = google.visualization.arrayToDataTable(
      [["Week", "all results", FLAG_TEXT.H, FLAG_TEXT.L],
       ...weeks.map(w => [swissDate(w.week + " ").slice(0, 6), w.N + w.H + w.L, w.H, w.L])]);
    new google.visualization.LineChart(element).draw(data, {
      colors: ["#555555", FLAG_COLOUR.H, FLAG_COLOUR.L], lineWidth: 2, pointSize: 5, fontName: FONT,
      backgroundColor: "transparent", animation: ANIMATION,
      legend: { position: "top", alignment: "end", textStyle: { color: INK, fontName: FONT } },
      chartArea: { left: 44, top: 34, right: 16, bottom: 46 },
      hAxis: { textStyle: { color: MUTED, fontSize: 11 }, slantedText: weeks.length > 8, slantedTextAngle: 45 },
      vAxis: { minValue: 0, format: "0", gridlines: { color: RULE }, minorGridlines: { count: 0 },
               baselineColor: INK, textStyle: { color: MUTED } },
    });
  });
}

// colours for the patient groups: greys and a light red (strong red and blue already mean high and low)
const GROUP_COLOURS = ["#333333", "#e8848c", "#8c8c8c", "#f1b9be", "#c9c9c9"];

// pie chart: patients by age group
// groups = [{group: "40-59", female: 3, male: 5, unknown: 0}, ...]
function drawAgePie(id, groups) {
  const rows = groups.map(group => ({ code: group.group + " years", N: group.female + group.male + group.unknown, H: 0, L: 0 }));
  drawSharePie(id, rows.filter(row => row.N > 0), null, 0, GROUP_COLOURS);
}

// pie chart: patients by sex
function drawSexPie(id, groups) {
  const rows = SEX_ORDER.map(sex => (
    { code: SEX_TEXT[sex], N: groups.reduce((sum, group) => sum + group[sex], 0), H: 0, L: 0 }));
  drawSharePie(id, rows.filter(row => row.N > 0), null, 0, GROUP_COLOURS);
}

// one line of the tooltip of a point or column
function tooltip(value, unit, withPatient) {
  let text = withPatient && value.patient ? value.patient + "\n" : "";  // a visitor gets no names
  text += swissDate(value.time) + "\n" + value.value + " " + unit + " (" + (FLAG_TEXT[value.flag] || "no flag") + ")";
  if (value.technician) text += "\nvalidated by " + value.technician;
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
      [(point.patient ? point.patient + ", " : "") + swissDate(point.time), point.number, FLAG_COLOUR[point.flag] || MUTED,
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
      if (picked && picked.row !== null && points[picked.row].patient_id) window.location = "/patient/" + points[picked.row].patient_id;
    });
  });
}

// curve: the values of one analysis of one patient over time
// values = [{time: "2026-10-05 16:53", value: "6.9", number: 6.9, flag: "H", comment: null}, ...]
function drawCurve(id, values, unit) {
  const points = values.filter(value => value.number !== null && value.time);
  if (points.length === 0) return showMessage(id, "No values that can be drawn.");

  showChart(id, () => {
    const element = document.getElementById(id);
    element.style.height = "";
    const data = new google.visualization.DataTable();
    data.addColumn("datetime", "Measured");
    data.addColumn("number", unit);
    data.addColumn({ type: "string", role: "style" });
    data.addColumn({ type: "string", role: "tooltip" });
    points.forEach(point => data.addRow(
      [new Date(point.time.replace(" ", "T")), point.number,
       "point { size: 7; fill-color: " + (FLAG_COLOUR[point.flag] || MUTED) + "; }",
       tooltip(point, unit, false)]));
    new google.visualization.LineChart(element).draw(data, {
      legend: "none", colors: [MUTED], lineWidth: 2, pointSize: 7, fontName: FONT,
      backgroundColor: "transparent", animation: ANIMATION,
      chartArea: { left: 60, top: 16, right: 24, bottom: 36 },
      hAxis: { format: "dd.MM.", textStyle: { color: MUTED }, baselineColor: INK },
      vAxis: { title: unit, titleTextStyle: { color: MUTED, italic: false }, gridlines: { color: RULE },
               minorGridlines: { count: 0 }, baselineColor: INK, textStyle: { color: MUTED } },
    });
  });
}


// line chart: one line per patient, to compare the patients
// values = [{time: "2026-10-05 16:53", patient: "Anna Keller", number: 6.9}, ...]   oldest first
function drawCompareLines(id, values, unit) {
  const points = values.filter(value => value.number !== null && value.time);
  if (points.length === 0) return showMessage(id, "No values that can be drawn.");
  const patients = new Map(points.map(point => [point.patient_id, point.patient]));

  showChart(id, () => {
    const element = document.getElementById(id);
    element.style.height = "340px";
    const data = new google.visualization.DataTable();
    data.addColumn("datetime", "Measured");
    patients.forEach((name, id) => data.addColumn("number", name + " (#" + id + ")"));
    // one row per value: the number stands in the column of its patient, the other columns are empty
    points.forEach(point => data.addRow(
      [new Date(point.time.replace(" ", "T")), ...Array.from(patients.keys(), id => id === point.patient_id ? point.number : null)]));
    new google.visualization.LineChart(element).draw(data, {
      interpolateNulls: true, lineWidth: 2, pointSize: 5, fontName: FONT, backgroundColor: "transparent",
      legend: { position: "top", maxLines: 3, textStyle: { color: INK, fontName: FONT, fontSize: 12 } },
      chartArea: { left: 60, top: 64, right: 20, bottom: 40 },
      hAxis: { format: "dd.MM.", gridlines: { color: RULE }, minorGridlines: { count: 0 }, textStyle: { color: MUTED } },
      vAxis: { title: unit, titleTextStyle: { color: MUTED, italic: false }, gridlines: { color: RULE },
               minorGridlines: { count: 0 }, baselineColor: INK, textStyle: { color: MUTED } },
    });
  });
}


// ---------- load the numbers from the API and draw ----------

// charts of the search hits. A chart is drawn when the page has a <div> with its id (chart-flags, chart-weeks ...)
// loadCharts("/api/search")   or   loadCharts("/api/search/glucose?start=2026-10-01&end=2026-10-31")
let latestChartRequest = 0;
async function loadCharts(url) {
  const request = ++latestChartRequest;
  const onPage = id => document.getElementById(id) !== null;
  try {
    const data = await getJSON(url);
    if (request !== latestChartRequest) return;
    if (onPage("chart-flags"))     drawFlagPie("chart-flags", data.flags);
    if (onPage("chart-analyses"))  drawFlagBars("chart-analyses", data.analyses, "/analysis/");
    if (onPage("chart-diagnoses")) drawFlagBars("chart-diagnoses", data.diagnoses, "/diagnosis/");
    if (onPage("chart-weeks"))     drawWeekLine("chart-weeks", data.weeks);
    if (onPage("chart-ages"))      drawAgePie("chart-ages", data.ages);
    if (onPage("chart-sexes"))     drawSexPie("chart-sexes", data.ages);
    return data;
  } catch (error) {
    if (request === latestChartRequest) {
      document.querySelectorAll(".chart").forEach(chart => showMessage(chart.id, "The charts could not be loaded: " + error.message));
    }
  }
}
