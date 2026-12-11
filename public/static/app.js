/* Shared helpers: API calls with CSRF, toasts, confirm dialog, PDF preview, drag & drop upload. */
(() => {
  const csrf = () => document.querySelector('meta[name="csrf-token"]').content;

  async function api(url, body, method = "POST") {
    let res;
    try {
      res = await fetch(url, {
        method,
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf() },
        body: method === "GET" ? undefined : JSON.stringify(body || {}),
        credentials: "same-origin",
      });
    } catch (e) {
      throw new Error("Cannot reach the server. Is it still running?");
    }
    let data = {};
    try { data = await res.json(); } catch (e) { /* not JSON */ }
    if (!res.ok || data.error) throw new Error(data.error || `Request failed (${res.status})`);
    return data;
  }

  function toast(msg, kind = "", ms = 4500) {
    const box = document.getElementById("toasts");
    const t = document.createElement("div");
    t.className = "toast " + kind;
    t.textContent = msg;
    box.appendChild(t);
    setTimeout(() => t.remove(), kind === "bad" ? ms * 2 : ms);
  }

  function confirmBox(title, text, okLabel = "Continue", danger = false) {
    const dlg = document.getElementById("confirm-dialog");
    dlg.querySelector("#confirm-title").textContent = title;
    dlg.querySelector("#confirm-text").textContent = text || "";
    const ok = dlg.querySelector("#confirm-ok");
    ok.textContent = okLabel;
    ok.className = "btn " + (danger ? "danger" : "primary");
    return new Promise((resolve) => {
      dlg.addEventListener("close", () => resolve(dlg.returnValue === "ok"), { once: true });
      dlg.showModal();
    });
  }

  async function busy(btn, fn) {
    btn && btn.classList.add("is-busy");
    try { return await fn(); } finally { btn && btn.classList.remove("is-busy"); }
  }

  function previewPdf(url, title) {
    let dlg = document.getElementById("pdf-dialog");
    if (!dlg) {
      dlg = document.createElement("dialog");
      dlg.id = "pdf-dialog";
      dlg.className = "dialog wide";
      dlg.innerHTML = '<div class="row between"><h2 id="pdf-title"></h2><div class="row">' +
        '<a class="btn sm" id="pdf-open" target="_blank" rel="noopener">Open in new tab</a>' +
        '<button class="btn sm" id="pdf-close">Close</button></div></div><iframe title="Certificate preview"></iframe>';
      document.body.appendChild(dlg);
      dlg.querySelector("#pdf-close").onclick = () => dlg.close();
      dlg.addEventListener("close", () => { dlg.querySelector("iframe").src = "about:blank"; });
      dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
    }
    dlg.querySelector("#pdf-title").textContent = title || "Certificate preview";
    dlg.querySelector("#pdf-open").href = url;
    dlg.querySelector("iframe").src = url;
    dlg.showModal();
  }

  document.addEventListener("click", async (e) => {
    const pv = e.target.closest("[data-preview]");
    if (pv) { e.preventDefault(); previewPdf(pv.getAttribute("href") || pv.dataset.preview, pv.dataset.title); return; }
    const api_btn = e.target.closest("[data-api]");
    if (api_btn) {
      e.preventDefault();
      if (api_btn.dataset.confirm && !(await confirmBox(api_btn.dataset.confirm, api_btn.dataset.confirmText, api_btn.dataset.ok || "Continue", "danger" in api_btn.dataset))) return;
      busy(api_btn, async () => {
        try {
          const d = await api(api_btn.dataset.api, {});
          if (d.redirect) location.href = d.redirect;
          else if (d.bounced) toast(d.bounced.length ? `${d.bounced.length} undelivered: ` + d.bounced.map(b => `${b.name} <${b.email}>`).join(", ") : "No bounced emails found.", d.bounced.length ? "bad" : "ok", 9000);
          else toast(d.message || "Done.", "ok");
          if (api_btn.dataset.reload) setTimeout(() => location.reload(), 600);
        } catch (err) { toast(err.message, "bad"); }
      });
    }
  });

  // forms with data-confirm ask first
  document.addEventListener("submit", async (e) => {
    const f = e.target;
    if (f.dataset.confirm && !f.dataset.confirmed) {
      e.preventDefault();
      if (await confirmBox(f.dataset.confirm, f.dataset.confirmText, f.dataset.ok || "Continue", "danger" in f.dataset)) {
        f.dataset.confirmed = "1";
        f.requestSubmit ? f.requestSubmit() : f.submit();
      }
      return;
    }
    const btn = f.querySelector("[type=submit]");
    if (btn && !f.hasAttribute("data-no-busy")) btn.classList.add("is-busy");
  });

  // drag & drop file zones
  document.querySelectorAll(".dropzone").forEach((zone) => {
    const input = zone.querySelector("input[type=file]");
    const label = zone.querySelector(".chosen");
    const show = () => { if (label) label.textContent = input.files[0] ? "Selected: " + input.files[0].name : ""; };
    input.addEventListener("change", show);
    ["dragenter", "dragover"].forEach((ev) => zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.add("over"); }));
    ["dragleave", "drop"].forEach((ev) => zone.addEventListener(ev, (e) => { e.preventDefault(); zone.classList.remove("over"); }));
    zone.addEventListener("drop", (e) => {
      if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; show(); input.dispatchEvent(new Event("change")); }
    });
    zone.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  });

  // progress bars get their width from data-w (inline styles are blocked by the security policy)
  document.querySelectorAll(".progress > div[data-w]").forEach((el) => {
    el.style.width = Math.min(100, parseFloat(el.dataset.w) || 0) + "%";
  });

  window.CD = { api, toast, confirmBox, busy, previewPdf };
})();
