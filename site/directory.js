"use strict";

(() => {
  const search = document.querySelector("#studies search");
  const input = search.querySelector("input");
  const clear = search.querySelector("button");
  const status = search.querySelector('[role="status"]');
  const groups = document.querySelectorAll("#directory section");

  function filter() {
    const words = input.value.trim().toLowerCase().split(/\s+/);
    let count = 0;
    for (const group of groups) {
      const topic = group.querySelector("h3").textContent;
      let matches = 0;
      for (const row of group.querySelectorAll("li")) {
        const title = row.querySelector("a").textContent;
        const text = (topic + " " + title).toLowerCase();
        row.hidden = !words.every(word => text.includes(word));
        if (!row.hidden) matches++;
      }
      group.hidden = matches === 0;
      count += matches;
    }
    status.textContent = count + (count === 1 ? " study" : " studies");
    document.getElementById("empty").hidden = count !== 0;
    clear.hidden = input.value.length === 0;
  }

  input.addEventListener("input", filter);
  clear.addEventListener("click", () => {
    input.value = "";
    filter();
    input.focus();
  });
  document.getElementById("directory-title").className = "sr-only";
  search.hidden = false;
  filter();
})();
