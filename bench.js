(function () {
  var SHEET_ID = "1xf5uRZQVSHl0h1DNvxPz4GMFS5hU4aGEkq5eESVfg-8";
  var URL = "https://docs.google.com/spreadsheets/d/" + SHEET_ID + "/gviz/tq?tqx=out:json&sheet=Sheet1";
  var CACHE_KEY = "mbr-bench-v1";
  var CACHE_MS = 10 * 60 * 1000;
  var ORDER = ["In Progress", "Next in Line", "Waiting on Client", "Completed"];
  var COLORS = {
    "In Progress": "#2563eb",
    "Waiting on Client": "#d97706",
    Completed: "#059669",
    "Next in Line": "#6b7280"
  };
  var FILTERS = ["All Books", "In Progress", "Next in Line", "Waiting on Client", "Completed"];

  var listEl = document.querySelector("[data-bench-list]");
  var filtersEl = document.querySelector("[data-bench-filters]");
  var noteEl = document.querySelector("[data-bench-note]");
  if (!listEl || !filtersEl) return;

  var books = [];
  var active = "All Books";

  function cellText(cell) {
    if (!cell) return "";
    var value = cell.f != null ? cell.f : cell.v;
    if (value == null) return "";
    return String(value).trim();
  }

  function parseGviz(text) {
    var start = text.indexOf("{");
    var end = text.lastIndexOf("}");
    if (start < 0 || end < start) throw new Error("bad sheet");
    var data = JSON.parse(text.slice(start, end + 1));
    if (!data.table || !data.table.rows) throw new Error("empty sheet");
    return data.table.rows.map(function (row) {
      var c = row.c || [];
      return {
        title: cellText(c[0]),
        author: cellText(c[1]),
        year: cellText(c[2]),
        work: cellText(c[3]),
        status: cellText(c[4]),
        publisher: cellText(c[5]),
        completed: cellText(c[6])
      };
    }).filter(function (book) {
      return book.title || book.author || book.year || book.work || book.status || book.publisher || book.completed;
    });
  }

  function knownStatus(status) {
    return ORDER.indexOf(status) !== -1;
  }

  function sortBooks(rows) {
    return rows.slice().sort(function (a, b) {
      var ai = ORDER.indexOf(a.status);
      var bi = ORDER.indexOf(b.status);
      if (ai < 0) ai = 99;
      if (bi < 0) bi = 99;
      if (ai !== bi) return ai - bi;
      if (a.status === "Completed" && b.status === "Completed") {
        return (b.completed || "").localeCompare(a.completed || "");
      }
      return 0;
    });
  }

  function yearLine(book) {
    if (book.year && book.publisher) return book.year + " · " + book.publisher;
    if (book.year) return book.year;
    if (book.publisher) return book.publisher;
    return "";
  }

  function counts() {
    var tally = { "All Books": books.length, "In Progress": 0, "Next in Line": 0, "Waiting on Client": 0, Completed: 0 };
    books.forEach(function (book) {
      if (tally[book.status] != null) tally[book.status] += 1;
    });
    return tally;
  }

  function visibleBooks() {
    if (active === "All Books") return books;
    return books.filter(function (book) { return book.status === active; });
  }

  function renderFilters() {
    var tally = counts();
    filtersEl.innerHTML = "";
    FILTERS.forEach(function (name) {
      var button = document.createElement("button");
      button.type = "button";
      button.textContent = name + " (" + tally[name] + ")";
      button.setAttribute("aria-pressed", name === active ? "true" : "false");
      button.addEventListener("click", function () {
        active = name;
        render();
      });
      filtersEl.appendChild(button);
    });
  }

  function renderList() {
    var rows = visibleBooks();
    listEl.innerHTML = "";
    if (!rows.length) {
      var empty = document.createElement("p");
      empty.className = "empty-state";
      empty.textContent = "No books in this stage right now.";
      listEl.appendChild(empty);
      return;
    }
    rows.forEach(function (book) {
      var distributor = book.title === "Distributor" && book.author === "Distributor";
      var card = document.createElement("article");
      card.className = "book-card";

      var title = document.createElement("h2");
      title.textContent = distributor ? "Distributor book" : book.title;
      if (distributor) title.className = "distributor";
      card.appendChild(title);

      if (!distributor && book.author) {
        var author = document.createElement("p");
        author.className = "author";
        author.textContent = book.author;
        card.appendChild(author);
      }

      var line = yearLine(book);
      if (line) {
        var meta = document.createElement("p");
        meta.className = "meta-line";
        meta.textContent = line;
        card.appendChild(meta);
      }

      if (book.work) {
        var work = document.createElement("p");
        work.className = "work-needed";
        work.textContent = book.work;
        card.appendChild(work);
      }

      if (book.status === "Completed" && book.completed) {
        var done = document.createElement("p");
        done.className = "completed";
        done.textContent = "Completed " + book.completed;
        card.appendChild(done);
      }

      var badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = book.status || "Status unknown";
      badge.style.background = knownStatus(book.status) ? COLORS[book.status] : "#6b7280";
      card.appendChild(badge);
      listEl.appendChild(card);
    });
  }

  function render() {
    renderFilters();
    renderList();
  }

  function showError() {
    filtersEl.hidden = true;
    if (noteEl) noteEl.hidden = true;
    listEl.innerHTML = "";
    var empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "The bench list is being updated - please check back shortly";
    listEl.appendChild(empty);
  }

  function useBooks(rows) {
    books = sortBooks(rows);
    render();
  }

  function readCache() {
    try {
      var saved = JSON.parse(sessionStorage.getItem(CACHE_KEY) || "null");
      if (!saved || Date.now() - saved.at > CACHE_MS) return null;
      return saved.books;
    } catch (error) {
      return null;
    }
  }

  var cached = readCache();
  if (cached) useBooks(cached);

  fetch(URL)
    .then(function (response) {
      if (!response.ok) throw new Error("sheet");
      return response.text();
    })
    .then(function (text) {
      var rows = parseGviz(text);
      try {
        sessionStorage.setItem(CACHE_KEY, JSON.stringify({ at: Date.now(), books: rows }));
      } catch (error) {}
      useBooks(rows);
    })
    .catch(function () {
      if (!cached) showError();
    });
})();
