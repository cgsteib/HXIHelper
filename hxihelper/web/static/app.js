// HXIHelper browser script: job progress, the Update button, private notes,
// out-of-era controls. Every write sends X-HXIHelper so other websites can't.
(function () {
  "use strict";

  function api(method, url, body) {
    return fetch(url, {
      method,
      headers: { "Content-Type": "application/json", "X-HXIHelper": "1" },
      body: body === undefined ? undefined : JSON.stringify(body),
    }).then(async (r) => {
      if (!r.ok) throw new Error((await r.text().catch(() => "")) || r.status + " " + r.statusText);
      return r.json();
    });
  }

  // ------------------------------------------------------------ jobs
  const jobsBox = document.getElementById("jobs");
  const updateBtn = document.getElementById("update-btn");
  let lastRunning = new Set();

  function renderJobs(data) {
    const now = Date.now() / 1000;
    const visible = data.jobs.filter(
      (j) => j.state === "running" || j.state === "paused" || j.state === "failed" ||
             (j.finished && now - j.finished < 60)
    );
    jobsBox.innerHTML = "";
    for (const j of visible) {
      const el = document.createElement("div");
      el.className = "job " + j.state;
      const pct = j.total ? Math.min(100, (100 * j.done) / j.total) : 0;
      const label = j.state === "running" ? j.title : j.title + " — " + j.state;
      el.innerHTML =
        '<strong></strong><div class="bar"><span></span></div><span class="msg"></span>';
      el.querySelector("strong").textContent = label;
      el.querySelector(".bar span").style.width = (j.state === "done" ? 100 : pct) + "%";
      el.querySelector(".msg").textContent = j.message || "";
      if (j.state === "running") {
        const b = document.createElement("button");
        b.className = "btn";
        b.textContent = "Cancel";
        b.title = j.id === "equipment-details"
          ? "Stop for now; it carries on next time HXIHelper starts"
          : "Stop; your existing data is kept";
        b.onclick = () => api("POST", "/api/jobs/" + encodeURIComponent(j.id) + "/cancel").then(poll);
        el.appendChild(b);
      }
      jobsBox.appendChild(el);
    }
    const updating = data.jobs.some((j) => j.id === "update" && j.state === "running");
    if (updateBtn) {
      updateBtn.classList.toggle("busy", updating);
      updateBtn.setAttribute("aria-disabled", String(updating));
      updateBtn.textContent = updating ? "⟳ Updating…" : "⟳ Update";
      if (updating && updateMenu) updateMenu.open = false;
    }
    // Reload list pages when the list update finishes, so new data shows up.
    const running = new Set(data.jobs.filter((j) => j.state === "running").map((j) => j.id));
    if (lastRunning.has("update") && !running.has("update") && !document.querySelector(".note-edit:focus")) {
      setTimeout(() => location.reload(), 800);
    }
    lastRunning = running;
    return running.size > 0;
  }

  let pollTimer = null;
  function poll() {
    clearTimeout(pollTimer);
    fetch("/api/jobs")
      .then((r) => r.json())
      .then((data) => {
        const busy = renderJobs(data);
        pollTimer = setTimeout(poll, busy ? 2000 : 15000);
      })
      .catch(() => { pollTimer = setTimeout(poll, 15000); });
  }

  // ⟳ Update offers two sources (v0.3.3): HXIHelper Resources (the default) or the wiki.
  const updateMenu = document.getElementById("update-menu");
  function startUpdate(source) {
    if (updateMenu) updateMenu.open = false;
    api("POST", "/api/update?source=" + encodeURIComponent(source || "resources"))
      .then(poll).catch((e) => alert("Could not start the update: " + e));
  }
  if (updateMenu) {
    updateBtn.addEventListener("click", (e) => {
      if (updateBtn.classList.contains("busy")) e.preventDefault();   // one update at a time
    });
    updateMenu.addEventListener("toggle", () => {
      if (updateMenu.open) updateMenu.querySelector(".menu-default").focus();   // Enter = the default
    });
    document.addEventListener("click", (e) => {
      if (updateMenu.open && !updateMenu.contains(e.target)) updateMenu.open = false;
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && updateMenu.open) { updateMenu.open = false; updateBtn.focus(); }
    });
  }
  document.querySelectorAll('[data-action="update"]').forEach((b) =>
    b.addEventListener("click", () => startUpdate(b.dataset.source)));
  poll();

  // ------------------------------------------------------------ notes
  function linkify(text) {
    const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    return text.split(/(https?:\/\/[^\s<>"']+)/g).map((part, i) => {
      if (i % 2 === 0) return esc(part);
      let trail = "";
      while (/[.,);:!?]$/.test(part)) { trail = part.slice(-1) + trail; part = part.slice(0, -1); }
      return '<a href="' + esc(part) + '" target="_blank" rel="noopener noreferrer">' + esc(part) + "</a>" + esc(trail);
    }).join("").replace(/\n/g, "<br>");
  }

  document.querySelectorAll(".note-panel").forEach((panel) => {
    const view = panel.querySelector(".note-view");
    const edit = panel.querySelector(".note-edit");
    const status = panel.querySelector(".note-status");
    let timer = null;
    let saved = edit.value;

    function save() {
      clearTimeout(timer);
      const body = edit.value;
      if (body === saved) return Promise.resolve();
      status.textContent = "saving…";
      return api("PUT", "/api/notes", {
        key: panel.dataset.key, body, title: panel.dataset.title, url: panel.dataset.url,
      }).then(() => {
        saved = body;
        status.textContent = body.trim() ? "saved" : "";
      }).catch(() => { status.textContent = "not saved — is HXIHelper still running?"; });
    }
    function showEditor() {
      view.classList.add("hidden");
      edit.classList.remove("hidden");
      edit.focus();
    }
    function showView() {
      if (!edit.value.trim()) return; // keep the empty editor visible
      view.innerHTML = linkify(edit.value);
      view.classList.remove("hidden");
      edit.classList.add("hidden");
    }
    view.addEventListener("click", (e) => { if (e.target.tagName !== "A") showEditor(); });
    edit.addEventListener("input", () => {
      status.textContent = "…";
      clearTimeout(timer);
      timer = setTimeout(save, 600);
    });
    edit.addEventListener("blur", () => { save(); showView(); });
    panel.addEventListener("toggle", () => { if (panel.open && !edit.value.trim()) edit.focus(); });
    window.addEventListener("beforeunload", () => {
      if (edit.value !== saved) {
        fetch("/api/notes", {
          method: "PUT", keepalive: true,
          headers: { "Content-Type": "application/json", "X-HXIHelper": "1" },
          body: JSON.stringify({ key: panel.dataset.key, body: edit.value, title: panel.dataset.title, url: panel.dataset.url }),
        });
      }
    });
  });

  // ------------------------------------------------------- out of era
  const showOoe = document.getElementById("show-ooe");
  if (showOoe) {
    showOoe.addEventListener("change", () =>
      api("POST", "/api/settings/show-out-of-era", { value: showOoe.checked }).then(() => location.reload()));
  }
  document.querySelectorAll(".era-control").forEach((box) => {
    box.querySelectorAll(".seg").forEach((b) => b.addEventListener("click", () =>
      api("POST", "/api/equipment/item/" + encodeURIComponent(box.dataset.key) + "/era", { value: b.dataset.value })
        .then(() => location.reload())));
  });


  // ------------------------------------------ sorting small tables in place
  // Lists are sorted by the server; small tables on detail pages (merchants,
  // drops) sort here. The choice is kept in the address (#sort-<id>=col.dir).
  function sortValue(text) {
    const t = text.trim();
    if (!t || t === "?" || t === "—") return null;
    const m = t.replace(/,/g, "").match(/-?\d+(\.\d+)?/);
    return m && /^[~(]?\s*-?\d/.test(t) ? parseFloat(m[0]) : t.toLowerCase();
  }
  function compare(a, b) {
    if (typeof a === "number" && typeof b === "number") return a - b;
    if (typeof a === "number") return -1;
    if (typeof b === "number") return 1;
    return a.localeCompare(b);
  }
  function readHashSorts() {
    const out = {};
    location.hash.replace(/^#/, "").split("&").forEach((part) => {
      const m = part.match(/^sort-([\w-]+)=(\d+)\.(asc|desc)$/);
      if (m) out[m[1]] = { col: +m[2], desc: m[3] === "desc" };
    });
    return out;
  }
  function writeHashSorts(sorts) {
    const parts = Object.entries(sorts).map(([id, s]) => `sort-${id}=${s.col}.${s.desc ? "desc" : "asc"}`);
    history.replaceState(null, "", location.pathname + location.search + (parts.length ? "#" + parts.join("&") : ""));
  }
  function applySort(table, col, desc) {
    const body = table.tBodies[0];
    const rows = Array.from(body.rows);
    rows.sort((r1, r2) => {
      const a = sortValue(r1.cells[col] ? r1.cells[col].textContent : "");
      const b = sortValue(r2.cells[col] ? r2.cells[col].textContent : "");
      if (a === null && b === null) return 0;
      if (a === null) return 1;   // blanks last in both directions
      if (b === null) return -1;
      return desc ? compare(b, a) : compare(a, b);
    });
    rows.forEach((r) => body.appendChild(r));
    Array.from(table.tHead.rows[0].cells).forEach((th, i) => {
      th.classList.toggle("sorted", i === col);
      th.setAttribute("aria-sort", i === col ? (desc ? "descending" : "ascending") : "none");
      const arrow = th.querySelector(".arrow");
      arrow.textContent = i === col ? (desc ? " ▼" : " ▲") : "";
    });
    table.dataset.sortCol = col;
    table.dataset.sortDesc = desc ? "1" : "";
  }
  const hashSorts = readHashSorts();
  document.querySelectorAll("table.client-sort").forEach((table) => {
    Array.from(table.tHead.rows[0].cells).forEach((th, i) => {
      th.classList.add("sortable");
      th.title = "Sort by " + th.textContent.trim().toLowerCase() + " (click again to reverse)";
      const arrow = document.createElement("span");
      arrow.className = "arrow";
      th.appendChild(arrow);
      th.addEventListener("click", () => {
        const desc = String(i) === table.dataset.sortCol ? !table.dataset.sortDesc : false;
        applySort(table, i, desc);
        const sorts = readHashSorts();
        sorts[table.id] = { col: i, desc };
        writeHashSorts(sorts);
      });
    });
    const saved = hashSorts[table.id];
    if (saved) applySort(table, saved.col, saved.desc);
  });

  // -------------------------------------- item details arriving shortly
  const waiting = document.querySelector("[data-poll-url]");
  if (waiting) {
    const url = waiting.dataset.pollUrl;
    const check = () =>
      fetch(url).then((r) => r.json()).then((s) => {
        if (s.ready && !document.querySelector(".note-edit:focus")) location.reload();
        else setTimeout(check, 5000);
      }).catch(() => setTimeout(check, 10000));
    setTimeout(check, 5000);
  }

  // "Missing an item?": add one from its wiki page (spec §5.2). The page is
  // downloaded through the same polite queue, so it can take a few seconds.
  document.querySelectorAll("form.add-from-wiki").forEach((form) => {
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const status = form.querySelector(".add-status");
      const button = form.querySelector("button");
      button.disabled = true;
      status.textContent = "Downloading the page from the wiki… (this waits its turn, usually up to 10 seconds)";
      api("POST", "/api/equipment/add-from-wiki", { url: form.url.value })
        .then((r) => {
          if (form.dataset.after === "own") {
            // On a character's page: also put the item in their gear.
            return api("PUT", `/api/profiles/${form.dataset.cid}/items/add-one`, { key: r.key })
              .then(() => location.reload());
          }
          location.href = r.url;
        })
        .catch((err) => {
          status.textContent = err.message;
          button.disabled = false;
        });
    });
  });

  // Export / Import of the wiki data (spec §4, v0.3.0)
  const importFile = document.getElementById("import-file");
  const dataMenu = document.getElementById("data-menu");
  document.addEventListener("click", (e) => {
    if (dataMenu && dataMenu.open && !dataMenu.contains(e.target)) dataMenu.open = false;
    const btn = e.target.closest('[data-action="import-data"]');
    if (btn && importFile) {
      if (dataMenu) dataMenu.open = false;
      importFile.value = "";
      importFile.click();
    }
  });
  if (dataMenu) {
    dataMenu.querySelector('a[href="/api/wiki-data/export"]').addEventListener("click", () => { dataMenu.open = false; });
  }
  if (importFile) {
    importFile.addEventListener("change", () => {
      const file = importFile.files[0];
      if (!file) return;
      if (!confirm(`Load the wiki data in "${file.name}"?\n\nIt replaces the recipes, fish, weapons and armor and jobs ` +
                   "in this copy of HXIHelper, and any download in progress stops. Your characters, notes and settings stay as they are.")) return;
      const box = document.getElementById("jobs");
      const note = document.createElement("div");
      note.className = "job running";
      note.textContent = `Importing ${file.name}…`;
      if (box) box.prepend(note);
      const form = new FormData();
      form.append("file", file);
      fetch("/api/wiki-data/import", { method: "POST", headers: { "X-HXIHelper": "1" }, body: form })
        .then(async (r) => {
          if (!r.ok) throw new Error((await r.text()) || r.statusText);
          return r.json();
        })
        .then((r) => {
          const when = r.exported_at ? new Date(r.exported_at).toLocaleString() : "an unknown date";
          alert(`Imported the wiki data exported on ${when}.\n\nClick Update now and then to get pages edited since; only those are downloaded.`);
          location.reload();
        })
        .catch((err) => {
          note.className = "job failed";
          note.textContent = "Import failed: " + err.message;
        });
    });
  }
})();
