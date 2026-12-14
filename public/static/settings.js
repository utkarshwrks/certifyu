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

/* Signatures: preview the chosen picture, let the user turn it level and drag a box around the part to keep. */
document.querySelectorAll("#signatures form").forEach((form) => {
  const file = form.querySelector("input[type=file]"), panel = form.querySelector("[data-crop]");
  if (!file || !panel) return;
  const stage = panel.querySelector("[data-crop-stage]"), canvas = stage.querySelector("canvas");
  const sel = panel.querySelector("[data-crop-sel]"), reset = panel.querySelector("[data-crop-reset]");
  const tilt = panel.querySelector("[data-tilt]"), tiltOut = panel.querySelector("[data-tilt-out]");
  const field = form.querySelector("input[name=crop]"), angleField = form.querySelector("input[name=angle]");
  const img = new Image();
  let url = null, start = null, quarter = 0;                       // quarter turns + fine tilt = angle, clockwise

  const clear = () => { sel.hidden = true; reset.hidden = true; field.value = ""; };
  const angle = () => quarter * 90 + parseFloat(tilt.value || "0");
  const paint = () => {
    if (!img.naturalWidth) return;
    const deg = angle(), t = deg * Math.PI / 180, c = Math.abs(Math.cos(t)), s = Math.abs(Math.sin(t));
    const k = Math.min(1, 1000 / Math.max(img.naturalWidth, img.naturalHeight));
    const w = img.naturalWidth * k, h = img.naturalHeight * k;
    canvas.width = Math.max(1, Math.round(w * c + h * s));
    canvas.height = Math.max(1, Math.round(w * s + h * c));
    const g = canvas.getContext("2d");
    g.translate(canvas.width / 2, canvas.height / 2);
    g.rotate(t);
    g.drawImage(img, -w / 2, -h / 2, w, h);
    angleField.value = (((deg + 180) % 360 + 360) % 360 - 180).toFixed(1);
    tiltOut.textContent = `${parseFloat(tilt.value).toFixed(1).replace(/\.0$/, "")}\u00b0`;
  };
  const turned = () => { clear(); paint(); };                      // the old selection no longer fits
  const point = (e) => {
    const r = stage.getBoundingClientRect();
    return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))];
  };
  const draw = (a, b) => {
    const x = Math.min(a[0], b[0]), y = Math.min(a[1], b[1]), w = Math.abs(a[0] - b[0]), h = Math.abs(a[1] - b[1]);
    sel.style.left = `${x * 100}%`; sel.style.top = `${y * 100}%`;
    sel.style.width = `${w * 100}%`; sel.style.height = `${h * 100}%`;
    sel.hidden = false;
    return [x, y, w, h];
  };

  file.addEventListener("change", () => {
    if (url) URL.revokeObjectURL(url);
    url = null;
    quarter = 0; tilt.value = "0"; angleField.value = "0";
    clear();
    const picked = file.files && file.files[0];
    panel.hidden = true;
    if (!picked) return;
    url = URL.createObjectURL(picked);
    img.src = url;
  });
  img.addEventListener("load", () => { paint(); panel.hidden = false; });
  img.addEventListener("error", () => { panel.hidden = true; });   // a format the browser cannot show: upload it whole

  panel.querySelectorAll("[data-turn]").forEach((btn) => btn.addEventListener("click", () => {
    quarter = (quarter + (btn.dataset.turn === "90" ? 1 : 3)) % 4;
    turned();
  }));
  tilt.addEventListener("input", turned);
  tilt.addEventListener("dblclick", () => { tilt.value = "0"; turned(); });

  stage.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    start = point(e);
    stage.setPointerCapture(e.pointerId);
    draw(start, start);
  });
  stage.addEventListener("pointermove", (e) => { if (start) draw(start, point(e)); });
  const finish = (e) => {
    if (!start) return;
    const box = draw(start, point(e));
    start = null;
    if (box[2] < 0.03 || box[3] < 0.03) return clear();           // a click, not a drag
    field.value = box.map((v) => v.toFixed(4)).join(",");
    reset.hidden = false;
  };
  stage.addEventListener("pointerup", finish);
  stage.addEventListener("pointercancel", () => { start = null; clear(); });
  reset.addEventListener("click", clear);
});
