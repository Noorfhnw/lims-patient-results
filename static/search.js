// Suggestions under the search field.
// First the user chooses what to search for (patient, doctor, analysis ...).
// While typing, the field asks the API what starts with these letters:  /api/suggest/gl?field=analysis
// A click on a suggestion opens its page, the arrow keys and Enter work too.

const searchField = document.getElementById("q");
const searchIn = document.getElementById("search-in");  // the list of the fields
const suggestionList = document.getElementById("suggestions");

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
    typingTimer = setTimeout(loadSuggestions, 200);  // wait until the user stops typing
  });
  searchField.addEventListener("keydown", useKeys);
  // another field: other placeholder and other suggestions
  searchIn.addEventListener("change", () => {
    searchField.placeholder = PLACEHOLDER[searchIn.value];
    loadSuggestions();
  });
  searchField.placeholder = PLACEHOLDER[searchIn.value];
  // a click somewhere else closes the list
  document.addEventListener("click", event => {
    if (!event.target.closest(".search-field")) hideSuggestions();
  });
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
  if (links.length === 0) return;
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
