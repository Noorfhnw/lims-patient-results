// The search field works like a dropdown list.
// First the user chooses what to search for (patient, doctor, analysis ...).
// A click in the field opens the list of all entries, typing makes the list shorter.
// The list comes from the API:  /api/options/analysis
// "All fields" has no list, there the API is asked while typing:  /api/suggest/gl

const searchField = document.getElementById("q");
const searchIn = document.getElementById("search-in");  // the list of the fields
const suggestionList = document.getElementById("suggestions");
const listButton = document.getElementById("open-list");  // the arrow in the search field
const optionsOfField = {};  // lists that are already loaded

// placeholder of the search field for every field
const PLACEHOLDER = {
  patient: "Patient name or ID", doctor: "Doctor name", technician: "Technician name",
  analysis: "name or code of the analysis", diagnosis: "name or ICD-10 code of the diagnosis",
  department: "name of the department", loinc: "LOINC number",
  "": "patient, doctor, technician, analysis, diagnosis or LOINC number",
};
let typingTimer;
let suggestionVersion = 0;
let chosen = -1;  // the suggestion that is marked with the arrow keys

if (searchField && suggestionList) {
  searchField.addEventListener("input", () => {
    clearTimeout(typingTimer);
    hideSuggestions();
    typingTimer = setTimeout(openList, 150);  // wait until the user stops typing
  });
  searchField.addEventListener("click", openList);  // a click in the field opens the list
  searchField.addEventListener("keydown", useKeys);
  // the arrow opens and closes the list
  listButton.addEventListener("click", () => {
    if (suggestionList.hidden) {
      searchField.focus();
      openList();
    } else {
      hideSuggestions();
    }
  });
  // another field: other placeholder and another list
  searchIn.addEventListener("change", () => {
    searchField.placeholder = PLACEHOLDER[searchIn.value];
    openList();
  });
  searchField.placeholder = PLACEHOLDER[searchIn.value];
  // a click somewhere else closes the list
  document.addEventListener("click", event => {
    if (!event.target.closest(".search-field")) hideSuggestions();
  });
}

// show the list: all entries of the chosen field that fit to the typed text
async function openList() {
  const field = searchIn.value;
  if (field === "") return loadSuggestions();  // all fields: ask the API
  hideSuggestions();
  const version = suggestionVersion;
  try {
    if (!optionsOfField[field]) optionsOfField[field] = await getJSON("/api/options/" + field);
    if (version !== suggestionVersion) return;  // the user typed on in the meantime
    const text = plain(searchField.value.trim());
    showSuggestions(optionsOfField[field].filter(option => fits(option, text)));
  } catch (error) {
    if (version === suggestionVersion) hideSuggestions();
  }
}

// small letters without accents and brackets:  "Müller, Lukas (9)"  ->  "muller  lukas  9 "
function plain(text) {
  return text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[(),]/g, " ");
}

// an entry fits when one of its words starts with the typed text (or the patient ID)
function fits(option, text) {
  if (text === "") return true;
  if (option.type === "Patient" && String(option.id) === text) return true;
  return (" " + plain(option.text)).includes(" " + text);
}

async function loadSuggestions() {
  const text = searchField.value.trim();
  hideSuggestions();
  if (text.length < 2 && !/^\d$/.test(text)) return;
  const version = suggestionVersion;
  try {
    let url = "/api/suggest/" + encodeURIComponent(text);
    if (searchIn.value) url += "?field=" + searchIn.value;
    const suggestions = await getJSON(url);
    if (version === suggestionVersion) showSuggestions(suggestions);
  } catch (error) {
    if (version === suggestionVersion) hideSuggestions();
  }
}

function showSuggestions(suggestions) {
  hideSuggestions();
  suggestions.forEach(suggestion => {
    const type = document.createElement("span");
    type.className = "type";
    type.textContent = suggestion.type;
    const link = document.createElement("a");
    link.href = suggestion.url;
    link.append(type, suggestion.text);
    if (suggestion.type === "Patient") {
      const id = document.createElement("small");
      id.textContent = "PID " + suggestion.id;
      link.append(id);
    }
    const item = document.createElement("li");
    item.append(link);
    suggestionList.append(item);
  });
  suggestionList.hidden = suggestions.length === 0;
}

function hideSuggestions() {
  suggestionVersion++;
  suggestionList.hidden = true;
  suggestionList.innerHTML = "";
  chosen = -1;
}

// arrow keys mark a suggestion, Enter opens it, Escape closes the list
function useKeys(event) {
  const links = suggestionList.querySelectorAll("a");
  if (links.length === 0) {
    if (event.key === "ArrowDown") openList();  // arrow down opens the list
    return;
  }
  if (event.key === "ArrowDown") {
    chosen = Math.min(chosen + 1, links.length - 1);
  } else if (event.key === "ArrowUp") {
    chosen = Math.max(chosen - 1, -1);
  } else if (event.key === "Escape") {
    return hideSuggestions();
  } else if (event.key === "Enter" && chosen >= 0) {
    event.preventDefault();  // do not send the form
    window.location = links[chosen].href;
    return;
  } else {
    return;
  }
  event.preventDefault();
  links.forEach((link, position) => link.classList.toggle("chosen", position === chosen));
}
