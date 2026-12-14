(() => {
  const { api, toast, confirmBox, busy } = window.CD;
  const job = document.getElementById("job");
  const $ = (id) => document.getElementById(id);
  const rowsById = new Map([...document.querySelectorAll("#rows tbody tr")].map((tr) => [Number(tr.dataset.id), tr]));
  const LABEL = { ready: "Ready", sent: "Sent", done: "Sent earlier", skip: "Needs attention", failed: "Failed, will retry", uncertain: "Unconfirmed" };
  const STEP = job.dataset.step === "1";
  const LEVEL = { participation: "Participation", achievement: "Achievement", finalist: "Finalist", appreciation: "Appreciation" };
  const panels = ["fix", "ready", "nomail", "running", "done", "error"];
  let timer = null, filter = "all", counts = null, state = job.dataset.state, lastMsg = "";

  // ---------- rendering ----------
  function setRow(tr, status, note) {
    tr.dataset.status = status;
    const b = tr.querySelector(".badge");
    b.className = "badge " + status;
    b.textContent = LABEL[status] || status;
    tr.querySelector(".note").textContent = status === "sent" ? "" : note || "";
    tr.querySelector("[data-resend]").hidden = !["done", "sent", "uncertain"].includes(status);
    tr.querySelector("[data-edit]").textContent = status === "skip" ? "Correct" : "Edit";
  }

  function render() {
    if (!counts) return;
    const c = counts, ready = c.ready + c.failed, sent = c.sent + c.done;
    const active = state === "running" || state === "queued";
    const show = new Set();
    if (active) show.add("running");
    else {
      if (state === "error") show.add("error");
      if (c.skip > 0) show.add("fix");
      if (ready > 0) show.add(job.dataset.mail === "1" ? "ready" : "nomail");
      if (ready === 0 && sent > 0) show.add("done");
    }
    panels.forEach((p) => ($("panel-" + p).hidden = !show.has(p)));

    const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
    $("ready-title").textContent = plural(ready, "certificate", "certificates") + " ready to send";
    $("send-btn").textContent = "Send " + plural(ready, "certificate", "certificates");
    $("fix-title").textContent = c.skip === 1 ? "1 recipient needs attention" : `${c.skip} recipients need attention`;
    const base = sent + ready + c.uncertain;
    $("bar").style.width = (base ? Math.round((sent / base) * 100) : 0) + "%";
    $("run-count").textContent = base ? `${sent} of ${base}` : "";
    $("zip-btn").hidden = "off" in $("zip-btn").dataset || !(c.sent || c.uncertain);
    $("done-title").textContent = c.skip ? "Complete, apart from the rows needing attention" : "Complete";
    $("done-text").textContent = `${sent} of ${c.total} ${c.total === 1 ? "recipient has" : "recipients have"} been sent their certificate.` +
      (c.uncertain ? ` ${c.uncertain} unconfirmed: check the Sent folder of the sender account.` : "") +
      " In a few minutes, check for undelivered mail to catch addresses that do not exist.";
    document.querySelectorAll("[data-edit],[data-resend]").forEach((b) => (b.disabled = active));
  }

  async function refresh(step) {
    const d = step ? await api(job.dataset.stepUrl) : await api(job.dataset.statusUrl, null, "GET");
    d.rows.forEach(([id, status, note]) => { const tr = rowsById.get(id); if (tr && tr.dataset.status !== status) setRow(tr, status, note); });
    counts = d.counts;
    const was = state;
    state = d.state;
    if (d.message && d.message !== lastMsg) { $("status-line").textContent = d.message; lastMsg = d.message; }
    if (state === "error") $("error-text").textContent = d.message;
    render();
    applyFilter();
    return was;
  }

  async function poll() {
    try {
      const was = await refresh(STEP);        // serverless: each call also sends the next few emails
      if (state === "running" || state === "queued") timer = setTimeout(poll, STEP ? 300 : document.hidden ? 5000 : 1200);
      else {
        timer = null;
        if (was === "running" || was === "queued") {
          if (state === "done") toast("Sending complete.", "ok");
          if (state === "stopped") toast("Paused. Press Send to continue.");
        }
      }
    } catch (e) { timer = setTimeout(poll, 4000); }
  }

  // ---------- actions ----------
  async function startSending(btn) {
    const n = counts.ready + counts.failed;
    if (!(await confirmBox(`Send ${n} ${n === 1 ? "certificate" : "certificates"}?`,
      `Each recipient is emailed from ${job.dataset.mailAddress}. Anyone who has already received this certificate is skipped.`, "Send now"))) return;
    busy(btn, async () => {
      try { await api(job.dataset.sendUrl); state = "queued"; render(); clearTimeout(timer); poll(); }
      catch (e) { toast(e.message, "bad"); }
    });
  }
  $("send-btn").addEventListener("click", (e) => startSending(e.currentTarget));
  $("retry-btn").addEventListener("click", (e) => startSending(e.currentTarget));
  $("stop-btn").addEventListener("click", (e) => busy(e.currentTarget, async () => {
    try { await api(job.dataset.stopUrl); toast("Pausing after the current email…"); } catch (err) { toast(err.message, "bad"); }
  }));

  $("test-form").addEventListener("submit", (e) => {
    e.preventDefault();
    busy($("test-btn"), async () => {
      try { const d = await api(job.dataset.testUrl, { to: $("test-to").value }); toast(d.message, "ok", 8000); }
      catch (err) { toast(err.message, "bad"); }
    });
  });

  const fill = $("fill-form");
  if (fill) fill.addEventListener("submit", (e) => {
    e.preventDefault();
    const btn = fill.querySelector("button");
    busy(btn, async () => {
      try {
        const d = await api(job.dataset.fillUrl, { competition: $("fill-comp")?.value || "", date: $("fill-date")?.value || "" });
        toast(`Updated ${d.changed} ${d.changed === 1 ? "recipient" : "recipients"}.`, "ok");
        setTimeout(() => location.reload(), 500);
      } catch (err) { toast(err.message, "bad"); }
    });
  });

  // ---------- filters ----------
  function applyFilter() {
    const q = ($("search")?.value || "").trim().toLowerCase();
    const groups = { sent: ["sent", "done"], problem: ["skip", "uncertain", "failed"] };
    rowsById.forEach((tr) => {
      const okF = filter === "all" || groups[filter].includes(tr.dataset.status);
      tr.classList.toggle("is-hidden", !(okF && (!q || tr.dataset.search.includes(q))));
    });
  }
  document.querySelectorAll("[data-filter]").forEach((chip) => chip.addEventListener("click", () => {
    document.querySelectorAll("[data-filter]").forEach((c) => c.setAttribute("aria-pressed", c === chip));
    filter = chip.dataset.filter;
    applyFilter();
  }));
  $("search")?.addEventListener("input", applyFilter);

  // ---------- edit + resend ----------
  const dlg = $("edit-dialog");
  let editing = null;
  const rankVisible = () => ($("e-rank-wrap").hidden = $("e-level").value !== "achievement");
  $("e-level").addEventListener("change", rankVisible);
  $("edit-cancel").onclick = () => dlg.close();

  document.querySelector("#rows tbody").addEventListener("click", async (e) => {
    const tr = e.target.closest("tr");
    if (!tr) return;
    const url = `/api/job/${job.dataset.id}/row/${tr.dataset.id}`;
    if (e.target.closest("[data-edit]")) {
      const r = JSON.parse(tr.dataset.row);
      editing = { tr, url: url + "/edit" };
      $("e-name").value = r.name; $("e-email").value = r.email; $("e-comp").value = r.competition;
      $("e-date").value = r.date; $("e-level").value = r.level; $("e-rank").value = r.rank;
      rankVisible();
      dlg.showModal();
      const firstEmpty = ["e-email", "e-comp", "e-date"].map($).find((i) => !i.value);
      (firstEmpty || $("e-email")).focus();
    }
    const rs = e.target.closest("[data-resend]");
    if (rs) {
      if (!(await confirmBox("Send this certificate again?", "Use this only when the recipient confirms it did not arrive.", "Mark for resending"))) return;
      busy(rs, async () => {
        try { await api(url + "/resend"); setRow(tr, "ready", "Will be sent again"); await refresh(); }
        catch (err) { toast(err.message, "bad"); }
      });
    }
  });

  $("edit-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!editing) return;
    try {
      const d = await api(editing.url, { name: $("e-name").value, email: $("e-email").value, competition: $("e-comp").value,
        date: $("e-date").value, level: $("e-level").value, rank: $("e-rank").value });
      const { tr } = editing, r = d.row;
      tr.dataset.row = JSON.stringify({ name: r.name, email: r.email, level: r.level, rank: r.rank, competition: r.competition, date: r.date });
      tr.querySelector(".p-name").textContent = r.name;
      tr.querySelector(".p-email").textContent = r.email || "no email";
      const lv = tr.querySelector(".p-level");
      lv.className = "lv p-level " + r.level;
      lv.textContent = LEVEL[r.level];
      tr.querySelector(".p-rank").textContent = r.rank_text || "";
      tr.querySelector(".p-event").textContent = (r.competition || "—") + (r.date ? " · " + r.date : "");
      tr.dataset.search = (r.name + " " + r.email).toLowerCase();
      setRow(tr, r.status, r.note);
      dlg.close();
      toast(r.status === "skip" ? "Saved. Still needs attention: " + r.note : "Saved.", r.status === "skip" ? "bad" : "ok");
      await refresh();
    } catch (err) { toast(err.message, "bad"); }
  });

  // ---------- start ----------
  refresh().then(() => { if (state === "running" || state === "queued") poll(); }).catch(() => {});
  document.addEventListener("visibilitychange", () => { if (!document.hidden && timer && !STEP) { clearTimeout(timer); poll(); } });
})();
