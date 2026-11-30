// Suggestions under the search field.
// While typing, the field asks the API what starts with these letters:  /api/suggest/gl
// A click on a suggestion opens its page, the arrow keys and Enter work too.

const searchField = document.getElementById("q");
const suggestionList = document.getElementById("suggestions");
let typingTimer;
let chosen = -1;  // the suggestion that is marked with the arrow keys

if (searchField && suggestionList) {
  searchField.addEventListener("input", () => {
    clearTimeout(typingTimer);
    typingTimer = setTimeout(loadSuggestions, 200);  // wait until the user stops typing
  });
  searchField.addEventListener("keydown", useKeys);
  // a click somewhere else closes the list
  document.addEventListener("click", event => {
    if (!event.target.closest(".search-field")) hideSuggestions();
  });
}

async function loadSuggestions() {
  const text = searchField.value.trim();
  if (text.length < 2) return hideSuggestions();
  try {
    const suggestions = await getJSON("/api/suggest/" + encodeURIComponent(text));
    if (searchField.value.trim() === text) showSuggestions(suggestions);    // not if the user typed on
  } catch (error) {
    hideSuggestions();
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
    const item = document.createElement("li");
    item.append(link);
    suggestionList.append(item);
  });
  suggestionList.hidden = suggestions.length === 0;
}

function hideSuggestions() {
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
