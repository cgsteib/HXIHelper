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
      } else if (action === "remove-job") {
        const abbr = btn.closest("tr").dataset.abbr;
        if (confirm(`Remove ${btn.dataset.name}? Its job merits and gearsets are deleted too.`)) {
          api("DELETE", `${base}/jobs/${abbr}`).then(reload).catch((err) => flash(err.message));
        }
      } else if (action === "remove-item") {
        const key = btn.closest("[data-key]").dataset.key;
        if (confirm(`Remove ${btn.dataset.name} from this character's gear? Gearsets that use it will show it as no longer owned.`)) {
          api("PUT", `${base}/items`, { key, qty: 0 }).then(reload).catch((err) => flash(err.message));
        }
      } else if (action === "add-item") {
        const qty = Number(btn.dataset.owned) + 1;
        api("PUT", `${base}/items`, { key: btn.dataset.key, qty }).then(reload).catch((err) => flash(err.message));
      }
    });

    // Jobs: level and "reached 75"
    profile.querySelectorAll(".level-input, .reached-input").forEach((input) => {
      input.addEventListener("change", () => {
        const row = input.closest("tr");
        const level = row.querySelector(".level-input").value;
        const body = { level };
        if (input.classList.contains("reached-input")) body.reached_75 = input.checked;
        api("PUT", `${base}/jobs/${row.dataset.abbr}`, body).then(reload).catch((err) => flash(err.message));
      });
    });
    const addJob = document.getElementById("add-job");
    if (addJob) {
      addJob.addEventListener("submit", (e) => {
        e.preventDefault();
        api("PUT", `${base}/jobs/${addJob.abbr.value}`, { level: addJob.level.value })
          .then(reload).catch((err) => flash(err.message));
      });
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
      const q = panel.querySelector(".picker-search").value;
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
