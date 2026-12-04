/**
 * 适配层：MOCK 与实时（FastAPI + SSE）切换，视觉节点只通过 CustomEvent 通知。
 * 契约：cl:stage / cl:resource / cl:artifact / cl:notice / cl:done
 * 挂点：#sourceImg（<img>）、#sourceMeta（文案）
 */
(function () {
  const MODE = new URLSearchParams(location.search).get("mock") === "1" ? "mock" : "live";
  const $ = (id) => document.getElementById(id);
  const emit = (name, detail) => document.dispatchEvent(new CustomEvent("cl:" + name, { detail }));
  const setSse = (t) => { const el = $("sseInfo"); if (el) el.textContent = t; };

  let runSeq = 0;
  let lastUploadId = null;
  let currentEs = null;
  let currentRunId = null;

  async function upload(fileList) {
    const fd = new FormData();
    Array.from(fileList || []).forEach((f) => fd.append("files", f, f.name));
    const r = await fetch("/api/upload", { method: "POST", body: fd });
    let body = {};
    try { body = await r.json(); } catch (_) {}
    if (!r.ok) throw new Error(body.detail || ("HTTP " + r.status));
    lastUploadId = body.upload_id;
    setSse(`已上传 ${body.files.length} 个文件 · upload_id=${lastUploadId}`);
    return body;
  }

  // 只提供查询，不再隐式注入：请求以调用方显式 upload_id 为准
  function getUploadId() { return lastUploadId; }

  function clearUpload() {
    lastUploadId = null;
    setSse("已切回预设样例");
  }

  async function start(input) {
    setSse("POST /api/run → 等待 run_id ...");
    if (MODE === "mock") return mockRun(input);
    const payload = Object.assign({}, input || {});
    let runId;
    try {
      const r = await fetch("/api/run", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!r.ok) throw new Error("HTTP " + r.status);
      runId = (await r.json()).run_id;
    } catch (e) {
      setSse("后端未连上（" + e.message + "），转本地 mock");
      return mockRun(input);
    }
    openStream(runId);
    return runId;
  }

  function openStream(runId) {
    if (currentEs) { currentEs.close(); currentEs = null; }
    currentRunId = runId;
    setSse(`POST /api/run → ${runId} → SSE 连接中`);
    const es = new EventSource("/api/events/" + runId);
    currentEs = es;
    ["stage", "resource", "result", "artifact", "notice", "done"].forEach((name) => {
      es.addEventListener(name, (ev) => {
        if (runId !== currentRunId) return;  // 旧流回包直接丢弃
        let d = {};
        try { d = JSON.parse(ev.data || "{}"); } catch (_) {}
        emit(name, d);
        if (name === "stage") setSse(`SSE ${d.name || "step"} · ${d.status || ""} · ${d.latency_ms || 0}ms`);
        if (name === "done") {
          setSse(`GET /api/events/${runId} → done · ${d.elapsed_ms || "?"}ms`);
          es.close();
          if (currentEs === es) currentEs = null;
        }
      });
    });
    es.onerror = () => {
      if (runId !== currentRunId) return;
      setSse("SSE 中断（已关闭）");
      es.close();
      if (currentEs === es) currentEs = null;
    };
  }

  async function rerun(payload) {
    try {
      const body = Object.assign({}, payload || {});
      const r = await fetch("/api/rerun", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
      });
      const out = await r.json();
      setSse(`POST /api/rerun → ${r.status} · ${out.mode || ""}`);
      if (out.run_id && MODE !== "mock") openStream(out.run_id);
      return out;
    } catch (e) {
      setSse("POST /api/rerun 失败：" + e.message);
      return null;
    }
  }

  async function showSource(refs, txt) {
    const img = $("sourceImg");
    const meta = $("sourceMeta");
    if (!img || !meta) return;
    if (!refs || !refs.length) { meta.textContent = "无 source_refs"; return; }
    const r = refs[0];
    const q = new URLSearchParams({
      doc_id: r.doc_id,
      page: String(r.page),
      bbox: r.bbox.join(","),
      space: r.space || "pdf_pt",
    });
    if (r.dpi) q.set("dpi", String(r.dpi));
    const url = "/api/source?" + q.toString();
    meta.textContent = `加载中 · ${r.doc_id} P.${r.page}`;
    try {
      const resp = await fetch(url);
      if (!resp.ok) {
        img.style.display = "none";
        meta.textContent = `该处未定位到原文（${r.doc_id} P.${r.page} bbox=${r.bbox.join(",")}，HTTP ${resp.status}）`;
        return;
      }
      const blob = await resp.blob();
      if (img.dataset.url) URL.revokeObjectURL(img.dataset.url);
      const u = URL.createObjectURL(blob);
      img.dataset.url = u;
      img.src = u;
      img.style.display = "block";
      meta.textContent = `${r.doc_id} P.${r.page} · bbox ${r.bbox.join(",")} · ${resp.headers.get("x-px") || ""} · ${(blob.size / 1024).toFixed(1)} KB`;
    } catch (e) {
      img.style.display = "none";
      meta.textContent = "取原文失败：" + e.message;
    }
  }

  function mockRun(input) {
    const id = "mock_" + (++runSeq).toString(16).padStart(4, "0");
    const steps = [
      ["stage", { step: 1, name: "fingerprint", status: "ok", latency_ms: 120 }],
      ["resource", { id: "res-1", type: "table", page: 3, confidence: 0.92 }],
      ["stage", { step: 2, name: "extract", status: "ok", latency_ms: 940 }],
      ["artifact", { id: "art-1", kind: "xlsx", bytes: 12345 }],
      ["done", { run_id: id, elapsed_ms: 1200, mode: "mock" }],
    ];
    let i = 0;
    const tick = () => {
      if (i >= steps.length) return;
      const [name, d] = steps[i++];
      emit(name, d);
      if (name === "stage") setSse(`mock ${d.name} · ${d.status} · ${d.latency_ms}ms`);
      if (name === "done") setSse(`mock run ${id} → done · ${d.elapsed_ms}ms`);
      setTimeout(tick, 220);
    };
    setTimeout(tick, 60);
    return id;
  }

  window.CL = { start, rerun, upload, clearUpload, getUploadId, showSource, MODE };

  // 只读测试钩子：?autorun=1 自动跑一次；?probe=1 顺带取一处原文裁图。无参数时不生效。
  const qs = new URLSearchParams(location.search);
  if (qs.has("autorun") || qs.has("probe")) {
    window.addEventListener("DOMContentLoaded", () => {
      start({ case: qs.get("case") || "mixed", note: "autorun", snapshot_version: "snap_v1" });
      if (qs.has("probe")) {
        showSource([{ doc_id: "mixed", page: 3, bbox: [68, 240, 510, 360], space: "pdf_pt" }], "probe");
      }
    });
  }
})();
