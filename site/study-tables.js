// The static scorecards render before this deferred script. Reuse their column
// headings on narrow screens so each value can be read without panning.
(() => {
  for (const table of document.querySelectorAll('.study-table table, .search-score table')) {
    const headings = table.tHead?.rows[0]?.cells;
    if (!headings || headings.length < 4 || table.querySelector('[colspan], [rowspan]')) continue;
    table.classList.add('study-values');
    for (const cell of table.querySelectorAll('tbody td')) {
      cell.dataset.column = headings[cell.cellIndex].textContent;
    }
  }
})();
