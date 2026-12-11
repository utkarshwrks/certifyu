/* Settings: per-certificate email tabs, placeholder insertion, live preview. */
(() => {
  const form = document.getElementById("settings-form");
  if (!form) return;
  const sample = JSON.parse(form.dataset.sample || "{}");
  const fill = (text) => text.replace(/\{(\w+)\}/g, (m, k) => (k in sample && sample[k] !== "" ? sample[k] : m));

  const render = (input) => {
    const out = form.querySelector(`[data-out="${input.id}"]`);
    if (out) out.textContent = fill(input.value);
  };
  form.querySelectorAll("input[id^=subject_], textarea[id^=body_]").forEach((el) => {
    el.addEventListener("input", () => render(el));
    render(el);
  });

  const tabs = form.querySelectorAll("[data-mail-tab]");
  tabs.forEach((tab) => tab.addEventListener("click", () => {
    tabs.forEach((t) => t.setAttribute("aria-selected", t === tab ? "true" : "false"));
    form.querySelectorAll("[data-mail-panel]").forEach((p) => { p.hidden = p.dataset.mailPanel !== tab.dataset.mailTab; });
  }));

  form.querySelectorAll(".ph-list").forEach((list) => list.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-ph]");
    const box = document.getElementById(list.dataset.for);
    if (!btn || !box) return;
    const token = `{${btn.dataset.ph}}`, start = box.selectionStart ?? box.value.length, end = box.selectionEnd ?? start;
    box.setRangeText(token, start, end, "end");
    box.focus();
    render(box);
  }));
})();
