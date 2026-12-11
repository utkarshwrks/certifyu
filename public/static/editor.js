(() => {
  const { api, toast, busy, previewPdf, confirmBox } = window.CD;
  const data = JSON.parse(document.getElementById("editor-data").textContent);
  const fields = (data.layout.fields || []).map((f) => ({ ...f }));
  const canvas = document.getElementById("canvas"), bg = document.getElementById("bg"), guide = document.getElementById("guide");
  const $ = (id) => document.getElementById(id);
  let sel = -1, dirty = false, els = [];

  const fill = (t) => t.replace(/\{(\w+)\}/g, (m, k) => (k in data.sample ? data.sample[k] : m));
  const fontClass = (f) => {
    const c = [f.startsWith("sans") ? "f-sans" : f === "script" ? "f-script" : "f-serif"];
    if (f.includes("bold")) c.push("f-bold");
    if (f.includes("italic")) c.push("f-italic");
    return c.join(" ");
  };
  const markDirty = () => { dirty = true; $("save-btn").textContent = "Save *"; };

  // ---------- drawing ----------
  function draw() {
    els.forEach((e) => e.remove());
    els = fields.map((f, i) => {
      const el = document.createElement("div");
      el.dataset.i = i;
      canvas.appendChild(el);
      return el;
    });
    els.forEach((el, i) => style(i));
    list();
  }

  function style(i) {
    const f = fields[i], el = els[i], H = canvas.clientHeight, W = canvas.clientWidth;
    let text = fill(f.text || "");
    if (f.upper) text = text.toUpperCase();
    el.textContent = text || "(empty)";
    el.className = `fld ${f.align || "center"} ${fontClass(f.font || "serif")}${i === sel ? " sel" : ""}`;
    el.style.left = f.x * 100 + "%";
    el.style.top = f.y * 100 + "%";
    el.style.color = f.color || "#222";
    let px = f.size * H;
    el.style.fontSize = px + "px";
    // shrink like the server does when text is wider than max width
    const maxW = (f.max_w || 0.8) * W;
    for (let k = 0; k < 40 && el.scrollWidth > maxW && px > 6; k++) { px *= 0.94; el.style.fontSize = px + "px"; }
  }

  function list() {
    const box = $("fieldlist");
    box.innerHTML = "";
    fields.forEach((f, i) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = f.text || "(empty)";
      if (i === sel) b.className = "sel";
      b.onclick = () => select(i);
      box.appendChild(b);
    });
    if (!fields.length) box.innerHTML = '<p class="small muted">No texts yet. Click “+ Add text”.</p>';
  }

  // ---------- selection + properties ----------
  function select(i) {
    sel = i;
    els.forEach((el, k) => el.classList.toggle("sel", k === i));
    list();
    const f = fields[i];
    $("props").hidden = !f;
    if (!f) return;
    $("p-text").value = f.text || "";
    $("p-font").value = f.font || "serif";
    $("p-color").value = f.color || "#222222";
    $("p-size").value = f.size;
    $("p-size-v").textContent = Math.round(f.size * 1000) / 10 + "% of height";
    $("p-maxw").value = f.max_w || 0.8;
    $("p-upper").checked = !!f.upper;
    document.querySelectorAll("[data-align]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.align === (f.align || "center")));
  }

  function setProp(k, v) {
    if (sel < 0) return;
    fields[sel][k] = v;
    style(sel);
    if (k === "text") list();
    markDirty();
  }

  $("p-text").addEventListener("input", (e) => setProp("text", e.target.value));
  $("p-font").addEventListener("change", (e) => setProp("font", e.target.value));
  $("p-color").addEventListener("input", (e) => setProp("color", e.target.value));
  $("p-size").addEventListener("input", (e) => { setProp("size", parseFloat(e.target.value)); $("p-size-v").textContent = Math.round(e.target.value * 1000) / 10 + "% of height"; });
  $("p-maxw").addEventListener("input", (e) => setProp("max_w", parseFloat(e.target.value)));
  $("p-upper").addEventListener("change", (e) => setProp("upper", e.target.checked));
  document.querySelectorAll("[data-align]").forEach((b) => b.addEventListener("click", () => {
    setProp("align", b.dataset.align);
    document.querySelectorAll("[data-align]").forEach((x) => x.setAttribute("aria-pressed", x === b));
  }));
  $("ph-list").addEventListener("click", (e) => {
    const ph = e.target.dataset.ph;
    if (!ph) return;
    const ta = $("p-text"), s = ta.selectionStart ?? ta.value.length;
    ta.value = ta.value.slice(0, s) + `{${ph}}` + ta.value.slice(ta.selectionEnd ?? s);
    ta.focus();
    setProp("text", ta.value);
  });
  $("center-btn").onclick = () => { if (sel >= 0) { fields[sel].x = 0.5; fields[sel].align = "center"; style(sel); select(sel); markDirty(); } };
  $("del-btn").onclick = () => removeSel();
  $("add-btn").onclick = () => {
    fields.push({ text: "New text {name}", x: 0.5, y: 0.5, size: 0.035, font: "serif", color: "#222222", align: "center", max_w: 0.8, upper: false });
    draw();
    select(fields.length - 1);
    markDirty();
    $("p-text").select();
  };
  function removeSel() {
    if (sel < 0) return;
    fields.splice(sel, 1);
    sel = -1;
    $("props").hidden = true;
    draw();
    markDirty();
  }

  // ---------- dragging (mouse, touch, pen) ----------
  let drag = null;
  canvas.addEventListener("pointerdown", (e) => {
    const el = e.target.closest(".fld");
    if (!el) { select(-1); return; }
    const i = Number(el.dataset.i);
    select(i);
    const r = canvas.getBoundingClientRect();
    drag = { i, dx: e.clientX - (r.left + fields[i].x * r.width), dy: e.clientY - (r.top + fields[i].y * r.height) };
    el.setPointerCapture(e.pointerId);
    e.preventDefault();
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const r = canvas.getBoundingClientRect(), f = fields[drag.i];
    let x = (e.clientX - drag.dx - r.left) / r.width;
    const y = (e.clientY - drag.dy - r.top) / r.height;
    const snap = f.align === "center" && Math.abs(x - 0.5) < 0.008;      // snap to the middle
    if (snap) x = 0.5;
    guide.classList.toggle("on", snap);
    f.x = Math.min(1, Math.max(0, x));
    f.y = Math.min(1, Math.max(0, y));
    style(drag.i);
    markDirty();
  });
  const endDrag = () => { drag = null; guide.classList.remove("on"); };
  canvas.addEventListener("pointerup", endDrag);
  canvas.addEventListener("pointercancel", endDrag);

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); save(); return; }
    if (sel < 0 || ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName)) return;
    const step = e.shiftKey ? 0.01 : 0.002, f = fields[sel];
    const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (moves[e.key]) {
      e.preventDefault();
      f.x = Math.min(1, Math.max(0, f.x + moves[e.key][0]));
      f.y = Math.min(1, Math.max(0, f.y + moves[e.key][1]));
      style(sel);
      markDirty();
    } else if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); removeSel(); }
    else if (e.key === "Escape") select(-1);
  });

  // ---------- save + preview ----------
  async function save() {
    await busy($("save-btn"), async () => {
      try {
        await api(data.save, { fields, name: $("tpl-name").value });
        dirty = false;
        $("save-btn").textContent = "Save";
        toast("Template saved.", "ok");
      } catch (e) { toast(e.message, "bad"); throw e; }
    });
  }
  $("save-btn").onclick = () => save().catch(() => {});
  $("tpl-name").addEventListener("input", markDirty);
  $("preview-btn").onclick = async () => {
    try { if (dirty) await save(); previewPdf(data.pdf + "?t=" + Date.now(), "Real PDF preview (sample data)"); } catch (e) { /* toast shown */ }
  };
  const useBtn = $("use-btn");
  if (useBtn) useBtn.closest("form").addEventListener("submit", async (e) => {
    if (dirty) { e.preventDefault(); try { await save(); e.target.submit(); } catch (err) { /* shown */ } }
  });
  window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });

  // ---------- start ----------
  const start = () => { draw(); if (fields.length) select(0); };
  if (bg.complete && bg.naturalWidth) start(); else bg.addEventListener("load", start);
  new ResizeObserver(() => els.forEach((el, i) => style(i))).observe(canvas);
})();
