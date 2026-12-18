// Profile pages (spec §5.5): characters, jobs, merits, owned gear and gearsets.
// Every change is saved right away; the page then reloads to show the result.
(function () {
  "use strict";

  function api(method, url, body) {
    return fetch(url, {
      method,
      headers: { "Content-Type": "application/json", "X-HXIHelper": "1" },
      body: body === undefined ? undefined : JSON.stringify(body),
    }).then(async (r) => {
      if (!r.ok) throw new Error((await r.text()) || r.statusText);
      return r.json();
    });
  }

  function flash(message) {
    const el = document.querySelector(".flash, .form-error");
    if (el) {
      el.textContent = message;
      el.hidden = false;
      el.scrollIntoView({ block: "nearest" });
    } else {
      alert(message);
    }
  }

  function reload() {
    location.reload();
  }

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  }

  // ------------------------------------------------------------ character list
  const newChar = document.getElementById("new-character");
  if (newChar) {
    newChar.addEventListener("submit", (e) => {
      e.preventDefault();
      api("POST", "/api/profiles", { name: newChar.name.value })
        .then((r) => { location.href = r.url; })
        .catch((err) => flash(err.message));
    });
  }

  // ------------------------------------------------------------ character page
  const profile = document.getElementById("profile");
  if (profile) {
    const cid = profile.dataset.cid;
    const base = `/api/profiles/${cid}`;

    profile.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-action]");
      if (!btn) return;
      const action = btn.dataset.action;
      if (action === "rename-character") {
        const name = prompt("New name for this character:", btn.dataset.name);
        if (name) api("PATCH", base, { name }).then(reload).catch((err) => flash(err.message));
      } else if (action === "delete-character") {
        if (confirm(`Delete ${btn.dataset.name}? Their jobs, merits, gear and gearsets are deleted too. This can't be undone.`)) {
          api("DELETE", base).then((r) => { location.href = r.url; }).catch((err) => flash(err.message));
        }
      } else if (action === "remove-item") {
        const key = btn.closest("[data-key]").dataset.key;
        if (confirm(`Remove ${btn.dataset.name} from this character's gear? Gearsets that use it will show it as no longer owned.`)) {
          api("PUT", `${base}/items`, { key, qty: 0 }).then(reload).catch((err) => flash(err.message));
        }
      } else if (action === "add-item") {
        const qty = Number(btn.dataset.owned) + 1;
        api("PUT", `${base}/items`, { key: btn.dataset.key, qty }).then(reload).catch((err) => flash(err.message));
      } else if (action === "toggle-wiki") {
        const form = btn.closest(".add-gear").querySelector(".add-from-wiki");
        form.hidden = !form.hidden;
        btn.setAttribute("aria-expanded", String(!form.hidden));
        if (!form.hidden) form.url.focus();
      } else if (action === "toggle-new-set") {
        const form = document.getElementById("new-gearset");
        form.hidden = !form.hidden;
        btn.setAttribute("aria-expanded", String(!form.hidden));
        if (!form.hidden) form.name.focus();
      }
    });

    // What was open (selected job, open merit row) survives the reload after a
    // change. Kept for this browser tab only; never required.
    const memoKey = `hxi-profile-${cid}`;
    const memo = (() => { try { return JSON.parse(sessionStorage.getItem(memoKey) || "{}"); } catch (e) { return {}; } })();
    function remember(k, v) {
      memo[k] = v;
      try { sessionStorage.setItem(memoKey, JSON.stringify(memo)); } catch (e) { /* storage unavailable */ }
    }

    // Jobs: a tile per job; clicking one opens the small editor under the grid (v0.2.5)
    const chips = [...profile.querySelectorAll(".job-chip")];
    const editor = document.getElementById("job-editor");
    let current = null;
    function selectJob(chip) {
      current = chip;
      chips.forEach((c) => c.setAttribute("aria-pressed", String(c === chip)));
      const have = chip.dataset.have === "1";
      const level = Number(chip.dataset.level);
      editor.hidden = false;
      editor.querySelector(".je-name").textContent = `${chip.dataset.name} (${chip.dataset.abbr})`;
      editor.querySelector(".je-level").value = level;
      const reached = editor.querySelector(".je-reached");
      reached.checked = chip.dataset.reached === "1";
      reached.disabled = !have || level >= 75;
      editor.querySelector(".je-reached-wrap").hidden = !have;
      editor.querySelector(".je-link").href = `/jobs/${chip.dataset.abbr}`;
      editor.querySelector(".je-add").hidden = have;
      editor.querySelector(".je-remove").hidden = !have;
      remember("job", chip.dataset.abbr);
    }
    function saveJob(extra) {
      const level = editor.querySelector(".je-level").value;
      api("PUT", `${base}/jobs/${current.dataset.abbr}`, { level, ...extra }).then(reload).catch((err) => flash(err.message));
    }
    if (editor) {
      chips.forEach((chip) => chip.addEventListener("click", () => selectJob(chip)));
      editor.querySelector(".je-level").addEventListener("change", () => {
        if (current && current.dataset.have === "1") saveJob({});
      });
      editor.querySelector(".je-reached").addEventListener("change", (e) => saveJob({ reached_75: e.target.checked }));
      editor.querySelector(".je-add").addEventListener("click", () => saveJob({}));
      editor.querySelector(".je-remove").addEventListener("click", () => {
        if (confirm(`Remove ${current.dataset.name}? Its job merits and gearsets are deleted too.`)) {
          remember("job", null);
          api("DELETE", `${base}/jobs/${current.dataset.abbr}`).then(reload).catch((err) => flash(err.message));
        }
      });
      const again = memo.job && chips.find((c) => c.dataset.abbr === memo.job);
      if (again) selectJob(again);
    }

    // Merits: one line per category with a meter; click to open its − / + controls (one at a time)
    const meritRows = [...profile.querySelectorAll(".merit-row")];
    function openMerit(row) {
      meritRows.forEach((r) => {
        const on = r === row;
        r.querySelector(".merit-head").setAttribute("aria-expanded", String(on));
        r.querySelector(".merit-body").hidden = !on;
      });
      remember("merit", row ? row.dataset.id : null);
    }
    meritRows.forEach((row) => row.querySelector(".merit-head").addEventListener("click", () => {
      openMerit(row.querySelector(".merit-body").hidden ? row : null);
    }));
    if (memo.merit) {
      const again = meritRows.find((r) => r.dataset.id === memo.merit);
      if (again) openMerit(again);
    }

    // Merits: − / + steppers
    profile.querySelectorAll(".stepper .step").forEach((btn) => {
      btn.addEventListener("click", () => {
        const s = btn.closest(".stepper");
        const count = Number(s.dataset.count) + Number(btn.dataset.delta);
        api("PUT", `${base}/merits`, { scope: s.dataset.scope, name: s.dataset.name, count })
          .then(reload).catch((err) => flash(err.message));
      });
    });

    // Gear: quantities
    profile.querySelectorAll(".qty-input").forEach((input) => {
      input.addEventListener("change", () => {
        const key = input.closest("[data-key]").dataset.key;
        api("PUT", `${base}/items`, { key, qty: input.value }).then(reload).catch((err) => flash(err.message));
      });
    });

    // Gear: one tab per slot (v0.2.4). The open tab is kept in the address
    // (#gear-Head) so it stays open after a change reloads the page.
    const tabs = [...profile.querySelectorAll("#gear [role=tab]")];
    const loaded = new Set();
    let timer = null;
    function loadGear(panel) {
      const slot = panel.dataset.slot;
      const q = panel.querySelector(".picker-search").value.trim();
      if (!q) { panel.querySelector(".picker-list").innerHTML = ""; return; }  // results only once you type
      fetch(`${base}/gear-search?slot=${encodeURIComponent(slot)}&q=${encodeURIComponent(q)}`)
        .then((r) => r.json())
        .then((data) => {
          panel.querySelector(".picker-list").innerHTML = data.items.length ? data.items.map((it) => `
            <li><span class="pick-name"><a href="/equipment/item/${encodeURIComponent(it.key)}">${esc(it.name)}</a>
              <span class="muted small">${it.level != null ? "Lv. " + it.level + " · " : ""}${esc(it.jobs || "jobs not listed")}</span></span>
              ${it.owned ? `<span class="badge">have ${it.owned}</span>` : ""}
              <button type="button" class="btn small" data-action="add-item" data-key="${esc(it.key)}" data-owned="${it.owned}">${it.owned ? "Add another" : "I have this"}</button></li>`).join("")
            : `<li class="muted">No ${esc(slot.toLowerCase())} items match.</li>`;
        });
    }
    function selectTab(tab, focus) {
      tabs.forEach((t) => {
        const on = t === tab;
        t.setAttribute("aria-selected", on ? "true" : "false");
        t.tabIndex = on ? 0 : -1;
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      });
      if (focus) tab.focus();
      history.replaceState(null, "", `#gear-${tab.dataset.slot}`);
      const panel = document.getElementById(tab.getAttribute("aria-controls"));
      if (panel.querySelector(".picker-search") && !loaded.has(panel.id)) {
        loaded.add(panel.id);
        loadGear(panel);
      }
    }
    if (tabs.length) {
      tabs.forEach((tab, i) => {
        tab.addEventListener("click", () => selectTab(tab, false));
        tab.addEventListener("keydown", (e) => {
          const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
          if (step) selectTab(tabs[(i + step + tabs.length) % tabs.length], true);
          else if (e.key === "Home") selectTab(tabs[0], true);
          else if (e.key === "End") selectTab(tabs[tabs.length - 1], true);
          else return;
          e.preventDefault();
        });
      });
      const wanted = location.hash.startsWith("#gear-") && tabs.find((t) => `#gear-${t.dataset.slot}` === location.hash);
      const firstWithGear = tabs.find((t) => !t.querySelector(".tab-count.zero"));
      selectTab(wanted || firstWithGear || tabs[0], false);
      if (wanted) document.getElementById("gear").scrollIntoView();
      profile.querySelectorAll("#gear .picker-search").forEach((input) => {
        input.addEventListener("input", () => {
          clearTimeout(timer);
          timer = setTimeout(() => loadGear(input.closest(".tab-panel")), 250);
        });
      });
    }

    // Gearsets
    const newSet = document.getElementById("new-gearset");
    if (newSet) {
      newSet.addEventListener("submit", (e) => {
        e.preventDefault();
        api("POST", `${base}/gearsets`, { abbr: newSet.abbr.value, name: newSet.name.value })
          .then((r) => { location.href = r.url; }).catch((err) => flash(err.message));
      });
    }
  }

  // ------------------------------------------------------------- gearset page
  const gearset = document.getElementById("gearset");
  if (gearset) {
    const gid = gearset.dataset.gid;
    const picker = document.getElementById("slot-picker");
    let slot = null;
    let timer = null;

    function load() {
      const q = picker.querySelector(".picker-search").value;
      const all = picker.querySelector(".picker-all").checked ? "1" : "0";
      fetch(`/api/gearsets/${gid}/candidates/${slot}?q=${encodeURIComponent(q)}&all=${all}`)
        .then((r) => r.json())
        .then((data) => {
          const note = picker.querySelector(".picker-note");
          note.textContent = data.note || "";
          note.hidden = !data.note;
          picker.querySelector(".picker-list").innerHTML = data.items.map((it) => {
            const why = [];
            if (!it.usable) why.push("not usable by this job/level");
            if (it.jobs_unknown) why.push("jobs not listed on the wiki");
            if (it.elsewhere.length) why.push("also in " + it.elsewhere.join(", "));
            return `<li class="${it.current ? "current" : ""}">
              <span class="pick-name">${esc(it.name)} <span class="muted small">${it.level != null ? "Lv. " + it.level + " · " : ""}${esc(it.jobs || "")}${it.qty > 1 ? " · have " + it.qty : ""}</span>
              ${why.length ? `<span class="small warn-text">${esc(why.join("; "))}</span>` : ""}</span>
              ${it.current ? '<span class="badge">equipped</span>'
                : `<button type="button" class="btn small" data-action="equip" data-key="${esc(it.key)}" ${it.available ? "" : "disabled title=\"You don't have another one\""}>Equip</button>`}
            </li>`;
          }).join("");
        });
    }

    gearset.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-action]");
      if (!btn) return;
      const action = btn.dataset.action;
      if (action === "pick-slot") {
        slot = btn.dataset.slot;
        picker.hidden = false;
        picker.querySelector(".picker-title").textContent = btn.dataset.label;
        picker.querySelector(".picker-search").value = "";
        gearset.querySelectorAll(".gear-grid .slot-btn").forEach((b) => b.classList.toggle("active", b === btn));
        load();
        picker.querySelector(".picker-search").focus();
      } else if (action === "equip" || action === "clear-slot") {
        api("PUT", `/api/gearsets/${gid}/slots/${slot}`, { key: action === "equip" ? btn.dataset.key : null })
          .then(reload).catch((err) => flash(err.message));
      } else if (action === "close-picker") {
        picker.hidden = true;
      } else if (action === "rename-gearset") {
        const name = prompt("New name for this gearset:", btn.dataset.name);
        if (name) api("PATCH", `/api/gearsets/${gid}`, { name }).then(reload).catch((err) => flash(err.message));
      } else if (action === "delete-gearset") {
        if (confirm(`Delete the gearset ${btn.dataset.name}? The gear itself stays with the character.`)) {
          api("DELETE", `/api/gearsets/${gid}`).then((r) => { location.href = r.url; }).catch((err) => flash(err.message));
        }
      }
    });
    picker.querySelector(".picker-search").addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(load, 250);
    });
    picker.querySelector(".picker-all").addEventListener("change", load);
  }

  // ------------------------------------------- item page: "I have this"
  const have = document.getElementById("i-have-this");
  if (have) {
    have.addEventListener("submit", (e) => {
      e.preventDefault();
      api("PUT", `/api/profiles/${have.cid.value}/items`, { key: have.dataset.key, qty: have.qty.value })
        .then(reload).catch((err) => flash(err.message));
    });
  }
})();
