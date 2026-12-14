(() => {
  const form = document.getElementById("start-form");
  if (!form) return;
  const tabs = form.querySelectorAll("[data-tab]");
  const panels = form.querySelectorAll("[data-panel]");
  const pasted = document.getElementById("pasted"), sheet = document.getElementById("sheet");
  let current = "type";

  function show(name) {
    current = name;
    tabs.forEach((t) => t.setAttribute("aria-selected", t.dataset.tab === name));
    panels.forEach((p) => (p.hidden = p.dataset.panel !== name));
  }
  tabs.forEach((t) => t.addEventListener("click", () => show(t.dataset.tab)));
  sheet.addEventListener("change", () => { if (sheet.files.length) show("file"); });

  // the side panel shows the design of the selected certificate type
  const shots = document.querySelectorAll(".preview-frame img[data-level]"), cap = document.getElementById("preview-name");
  form.querySelectorAll("input[name=level]").forEach((r) => r.addEventListener("change", () => {
    shots.forEach((img) => { img.hidden = img.dataset.level !== r.value; if (!img.hidden && cap) cap.textContent = img.dataset.name; });
  }));

  // the preview shows the event name and date typed in step 01
  const comp = document.getElementById("competition"), date = document.getElementById("date");
  let timer;
  function refreshPreview() {
    clearTimeout(timer);
    timer = setTimeout(() => {
      const q = new URLSearchParams({ date: date.value });
      if (comp.value.trim()) q.set("competition", comp.value.trim());
      shots.forEach((img) => { img.src = img.src.split("?")[0] + "?" + q; });
    }, 500);
  }
  date.addEventListener("change", refreshPreview);
  comp.addEventListener("change", refreshPreview);
  if (comp.value.trim() || date.value !== date.defaultValue) refreshPreview();     // values kept by the browser after going back

  // live count of typed people
  const hint = document.getElementById("paste-count"), base = hint.innerHTML;
  pasted.addEventListener("input", () => {
    const lines = pasted.value.split("\n").filter((l) => l.trim());
    const withEmail = lines.filter((l) => l.includes("@")).length;
    hint.innerHTML = lines.length ? `<b>${lines.length}</b> ${lines.length === 1 ? "recipient" : "recipients"}` +
      (withEmail < lines.length ? ` · <span class="warn-text">${lines.length - withEmail} without an email</span>` : "") : base;
  });

  form.addEventListener("submit", (e) => {
    // send only the active input, so an old file or text doesn't sneak in
    if (current === "type") { sheet.value = ""; } else { pasted.value = ""; }
    if (current === "type" && !pasted.value.trim()) {
      e.preventDefault(); e.stopImmediatePropagation();
      window.CD.toast("Enter at least one recipient: Name, Email", "bad"); pasted.focus();
    } else if (current === "file" && !sheet.files.length) {
      e.preventDefault(); e.stopImmediatePropagation();
      window.CD.toast("Choose a file first", "bad");
    }
  }, true);
})();
