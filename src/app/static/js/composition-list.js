/**
 * 편성 탭 「경계 목록」 — 목록 하나 + 자동으로 나누기 (D-167 2단계).
 *
 * 왜 따로 두는가: 경계를 고치는 자리가 편성 탭 ①②③·「단위 손보기」·사이드바 「내용」 세 곳에 흩어져
 * 있었다. 이 목록이 그 일을 한 곳으로 모은다. 2단계에서는 옛 화면과 나란히 두어 사용자가 써 보고
 * 판단하고, 3단계에서 옛 구역을 걷어낸다.
 *
 * 3단계(같은 날): 옛 ①②③은 「나누는 방식」 펼침 안으로 옮겼고, 「단위 손보기」 구역과 사이드바의
 * 고치기 도구·「자동 트리」는 걷어냈다 — 쪼개기는 줄 도구 ✂, 리셋은 「처음부터 다시」가 맡는다.
 *
 * 두 가지 모드:
 *   보통 — 목록에서 고친 것(깊이·시작 줄·제목·지우기)은 바로 저장된다(서버 `boundaries/batch`, 한 번 커밋).
 *   미리 보기 — 「자동으로 나누기」를 누르면 서버가 아무것도 저장하지 않고 세울 것·지울 것을 돌려준다
 *     (`segmentation/auto` preview). 새 줄은 초록, 없어질 줄은 줄 그음. 체크로 빼거나 살린 뒤
 *     「저장」하면 한 번에 저장한다. 미리 보기 동안 줄 도구는 잠근다 — 고친 것이 미리 보기와 저장본
 *     어느 쪽에 들어가는지 헷갈리지 않게(Codex 지적 2026-12-01). 저장 때 서버가 지문(base)을 견주어
 *     그사이 바뀌었으면 거절한다.
 *
 * 손으로 넣은 경계는 자동 나누기·「처음부터 다시」가 지우지 않는다(사용자 결정 2026-12-01).
 */

const compListState = {
  key: "", // "문헌|권" — 바뀌면 다시 읽는다
  rows: [], // 서버 경계 색인(/boundaries) 행
  selected: new Set(), // 고른 경계 id
  anchorId: null, // Shift 범위 고르기의 기준
  loading: false,
  busy: false, // 저장 중 — 겹쳐 누르지 않게
  preview: null, // 자동 나누기 미리 보기 응답 + 사람이 고친 체크
  previewStale: false, // 미리 보기 뒤에 다른 길로 경계가 바뀌었다
};

/* ── 작은 도우미 ── */

function _clEsc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function _clUrl(path) {
  return `/api/documents/${encodeURIComponent(viewerState.docId)}${path}`;
}

function _clToast(msg, kind) {
  if (typeof showToast === "function") showToast(msg, kind || "info");
}

/** 자리 비교 키 — 쪽·행·글자·깊이 순. 서버 정렬과 같다. */
function _clPosKey(page, line, offset, level) {
  return [Number(page) || 0, Number(line) || 0, Number(offset) || 0, Number(level) || 2];
}

function _clCmp(a, b) {
  for (let i = 0; i < 4; i++) if (a[i] !== b[i]) return a[i] - b[i];
  return 0;
}

function _clIsAuto(row) {
  // 서버가 `_is_proposal_boundary`로 판정해 준 값(auto)을 쓴다. 옛 서버 응답이면 kind로 어림한다
  if (typeof row.auto === "boolean") return row.auto;
  return (row.kind || "manual") !== "manual";
}

/* ── 읽기 ── */

/**
 * 경계 목록을 읽는다.
 * 입력: force — 같은 문헌·권이어도 다시 읽는다(경계가 바뀐 뒤).
 * 쪽을 넘길 때마다 편성 화면이 다시 그려지므로, 같은 권이면 읽지 않아 고른 줄이 풀리지 않게 한다.
 */
// eslint-disable-next-line no-unused-vars
async function compListLoad(force) {
  const box = document.getElementById("comp-list-rows");
  if (!box) return;
  const { docId, partId } = viewerState || {};
  if (!docId || !partId) {
    compListState.rows = [];
    compListState.key = "";
    _clRender();
    return;
  }
  const key = `${docId}|${partId}`;
  if (!force && key === compListState.key) return;
  if (key !== compListState.key) {
    compListState.selected.clear();
    compListState.preview = null;
  }
  compListState.key = key;
  compListState.loading = true;
  try {
    const res = await fetch(_clUrl(`/boundaries?part_id=${encodeURIComponent(partId)}`));
    const data = res.ok ? await res.json() : null;
    compListState.rows = ((data && data.boundaries) || []).filter(
      (r) => r.unit_status !== "deprecated" && r.unit_status !== "archived",
    );
  } catch (e) {
    console.error("경계 목록을 읽지 못했습니다", e);
    compListState.rows = [];
  }
  compListState.loading = false;
  // 지운 경계는 고른 것에서 뺀다
  const ids = new Set(compListState.rows.map((r) => r.id));
  for (const id of [...compListState.selected]) if (!ids.has(id)) compListState.selected.delete(id);
  _clRender();
}

/* ── 그리기 ── */

/**
 * 화면에 그릴 줄 목록. 미리 보기 중이면 지금 경계 + 새로 설 것을 자리순으로 섞는다.
 * 출력: [{type:"keep"|"new"|"drop", id?, title, level, page, line, offset, auto, on, idx?}]
 */
function _clViewRows() {
  const pv = compListState.preview;
  const out = compListState.rows.map((r) => {
    const st = r.start || {};
    const dropped = pv && pv.dropIds.has(r.id);
    return {
      type: dropped ? "drop" : "keep",
      id: r.id,
      title: r.title,
      level: Number(r.level) || 2,
      page: st.page,
      line: st.line,
      offset: st.offset || 0,
      auto: _clIsAuto(r),
      on: dropped ? pv.dropOn.has(r.id) : true,
    };
  });
  if (pv) {
    pv.data.spans.forEach((s, idx) => {
      if (pv.existingIdx.has(idx)) return;
      const st = s.start || {};
      out.push({
        type: "new",
        idx,
        title: s.title,
        level: Number(s.level) || 2,
        page: st.page,
        line: st.line_index,
        offset: st.char_offset || 0,
        auto: true,
        on: !pv.newOff.has(idx),
      });
    });
  }
  out.sort((a, b) =>
    _clCmp(_clPosKey(a.page, a.line, a.offset, a.level), _clPosKey(b.page, b.line, b.offset, b.level)),
  );
  return out;
}

function _clRender() {
  const box = document.getElementById("comp-list-rows");
  if (!box) return;
  const pv = compListState.preview;
  const rows = _clViewRows();
  const stats = document.getElementById("comp-list-stats");
  if (stats) {
    const nAuto = compListState.rows.filter(_clIsAuto).length;
    stats.textContent = compListState.loading
      ? "읽는 중…"
      : `${compListState.rows.length}개 (손으로 넣은 것 ${compListState.rows.length - nAuto})`;
  }
  if (!rows.length) {
    box.innerHTML =
      '<div class="comp-list-empty">아직 경계가 없습니다. 「자동으로 나누기」를 누르거나, ' +
      "아래 「줄 찍어 경계 넣기」로 이미지에서 줄을 눌러 넣으세요.</div>";
  } else {
    const minLevel = Math.min(...rows.map((r) => r.level));
    box.innerHTML = rows
      .map((r) => {
        const cls = ["comp-lrow", `is-${r.type}`];
        if (r.type !== "new" && compListState.selected.has(r.id)) cls.push("is-selected");
        if (!r.on) cls.push("is-off");
        const indent = Math.max(0, r.level - minLevel) * 16;
        const where = `${r.page}쪽 ${Number(r.line) + 1}줄${r.offset ? `·${r.offset}자` : ""}`;
        const mark = r.type === "new" ? "새" : r.type === "drop" ? "없어짐" : r.auto ? "" : "손";
        const check = pv && r.type !== "keep"
          ? `<input type="checkbox" class="comp-lrow-check" ${r.on ? "checked" : ""} ` +
            `title="${r.type === "new" ? "빼면 이 경계는 세우지 않습니다" : "빼면 이 경계를 지우지 않고 남깁니다"}">`
          : "";
        const tools = pv
          ? ""
          : '<span class="comp-lrow-tools">' +
            '<button type="button" data-act="out" title="얕게(깊이 −1)">⇤</button>' +
            '<button type="button" data-act="in" title="깊게(깊이 +1)">⇥</button>' +
            '<button type="button" data-act="up" title="시작 줄을 한 줄 위로">▲</button>' +
            '<button type="button" data-act="down" title="시작 줄을 한 줄 아래로">▼</button>' +
            '<button type="button" data-act="rename" title="제목 고치기">✎</button>' +
            '<button type="button" data-act="split" title="이 단위 《안》을 한 단 깊은 조각으로 나누기">✂</button>' +
            '<button type="button" data-act="del" title="이 경계 지우기(앞 단위에 합쳐짐)">✕</button>' +
            "</span>";
        const data = r.type === "new" ? `data-idx="${r.idx}"` : `data-id="${_clEsc(r.id)}"`;
        return (
          `<div class="${cls.join(" ")}" ${data} data-page="${_clEsc(r.page)}" style="padding-left:${indent + 4}px">` +
          check +
          `<span class="comp-lrow-title">${_clEsc(r.title || "(제목 없음)")}</span>` +
          (mark ? `<span class="comp-lrow-mark">${mark}</span>` : "") +
          `<span class="comp-lrow-where">${where}</span>` +
          tools +
          "</div>"
        );
      })
      .join("");
  }
  _clRenderBars();
}

function _clRenderBars() {
  const pv = compListState.preview;
  const autoBtn = document.getElementById("comp-list-auto");
  if (autoBtn) autoBtn.disabled = !!pv || compListState.busy;
  const pbar = document.getElementById("comp-list-preview-bar");
  if (pbar) {
    pbar.hidden = !pv;
    if (pv) {
      const nNew = pv.data.spans.length - pv.existingIdx.size;
      const newOn = nNew - pv.newOff.size;
      const dropOn = pv.dropOn.size;
      const txt = document.getElementById("comp-list-preview-text");
      if (txt) {
        txt.textContent =
          `미리 보기 — 새로 ${newOn}개 · 없어짐 ${dropOn}개 · 손으로 넣은 것 ${pv.data.manual_kept}개는 그대로` +
          (compListState.previewStale ? " · ⚠ 그사이 경계가 바뀌었습니다. 취소하고 다시 나누세요" : "");
      }
      const save = document.getElementById("comp-list-save");
      if (save) save.disabled = compListState.busy || compListState.previewStale || (newOn === 0 && dropOn === 0);
    }
  }
  const bbar = document.getElementById("comp-list-batch");
  if (bbar) {
    const n = compListState.selected.size;
    bbar.hidden = !!pv || n < 2;
    const cnt = document.getElementById("comp-list-batch-count");
    if (cnt) cnt.textContent = `고른 ${n}개`;
  }
}

/* ── 고르기·이동 ── */

function _clRowById(id) {
  return compListState.rows.find((r) => r.id === id) || null;
}

/** 줄을 누르면 그 쪽으로 가고 시작 줄에 점선을 긋는다. 해석 편집기도 그 단위로 따라간다. */
function _clJump(row) {
  const st = row.start || {};
  if (!st.page) return;
  if (Number(viewerState.pageNum) !== Number(st.page) && typeof goToPage === "function") goToPage(st.page);
  const bb = row.bbox;
  if (typeof contentsState !== "undefined") {
    contentsState.anchorHighlight =
      bb && bb.start_line
        ? { bbox: bb.start_line, imageWidth: bb.image_width, imageHeight: bb.image_height, page: Number(st.page) }
        : null;
    const started = Date.now();
    const tick = () => {
      if (typeof _drawAnchorCanvas === "function") _drawAnchorCanvas();
      if (Date.now() - started < 1500) setTimeout(tick, 300);
    };
    setTimeout(tick, 100);
  }
  if (typeof selectUnit === "function") {
    selectUnit({ id: row.id, title: row.title, level: row.level, role: row.role, sequence_index: row.sequence_index });
  }
}

/** 미리 보기의 새 줄은 아직 경계가 아니므로 그 쪽으로만 간다. */
function _clJumpPage(page) {
  if (page && Number(viewerState.pageNum) !== Number(page) && typeof goToPage === "function") goToPage(Number(page));
}

function _clSelect(id, ev) {
  const sel = compListState.selected;
  if (ev && ev.shiftKey && compListState.anchorId) {
    const ids = compListState.rows.map((r) => r.id);
    const a = ids.indexOf(compListState.anchorId);
    const b = ids.indexOf(id);
    if (a >= 0 && b >= 0) {
      if (!(ev.ctrlKey || ev.metaKey)) sel.clear();
      for (let i = Math.min(a, b); i <= Math.max(a, b); i++) sel.add(ids[i]);
    }
  } else if (ev && (ev.ctrlKey || ev.metaKey)) {
    if (sel.has(id)) sel.delete(id);
    else sel.add(id);
    compListState.anchorId = id;
  } else {
    sel.clear();
    sel.add(id);
    compListState.anchorId = id;
  }
  _clRender();
}

/* ── 고치기 (보통 모드 — 바로 저장) ── */

/**
 * 여러 경계를 한 번에 고친다(서버가 전부 검사한 뒤 한 번 저장·한 번 커밋).
 * 입력: ops — [{op, id, level?|title?|shift?}]. 출력: 성공 여부.
 */
async function _clBatch(ops, doneMsg) {
  if (!ops.length || compListState.busy) return false;
  compListState.busy = true;
  _clRenderBars();
  try {
    const res = await fetch(_clUrl("/boundaries/batch"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ part_id: viewerState.partId, ops }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const detail = (data.errors || []).slice(0, 3).join(" / ");
      _clToast(`${data.error || "고치지 못했습니다."}${detail ? ` (${detail})` : ""}`, "error");
      return false;
    }
    const dangling = Object.values(data.dangling_tags || {}).reduce((n, t) => n + t.length, 0);
    _clToast(
      dangling
        ? `${doneMsg} — 지운 단위를 가리키던 태그 ${dangling}개가 남았습니다. 주석·인용 탭에서 옮겨 주세요.`
        : doneMsg,
      dangling ? "warning" : "success",
    );
    return true;
  } finally {
    compListState.busy = false;
    // 다른 화면(사이드바 「내용」·옛 편성 구역·편집기)도 다시 읽게 알린다. 이 목록도 이 신호로 다시 읽는다.
    document.dispatchEvent(new CustomEvent("boundaries-changed"));
  }
}

/** 줄 도구 하나를 누른 것. 그 줄이 고른 묶음 안이면 묶음 전체에 적용한다(깊이·지우기). */
async function _clRowAction(id, act) {
  const row = _clRowById(id);
  if (!row) return;
  const group = compListState.selected.has(id) && compListState.selected.size > 1
    ? compListState.rows.filter((r) => compListState.selected.has(r.id))
    : [row];
  if (act === "out" || act === "in") return _clShiftLevel(group, act === "in" ? 1 : -1);
  if (act === "del") return _clDelete(group);
  if (act === "up" || act === "down") {
    return _clBatch([{ op: "move", id, shift: act === "up" ? -1 : 1 }], "시작 줄을 옮겼습니다");
  }
  if (act === "rename") return _clStartRename(id);
  if (act === "split") return _clOpenSplit(id);
}

async function _clShiftLevel(group, delta) {
  const ops = [];
  for (const r of group) {
    const lv = (Number(r.level) || 2) + delta;
    if (lv < 1) continue;
    ops.push({ op: "level", id: r.id, level: lv });
  }
  if (!ops.length) {
    _clToast("깊이는 1보다 얕게 할 수 없습니다.", "warning");
    return;
  }
  await _clBatch(ops, `깊이를 바꿨습니다 (${ops.length}개)`);
}

async function _clDelete(group) {
  const msg =
    group.length === 1
      ? `「${group[0].title || "(제목 없음)"}」 경계를 지울까요? 이 단위는 앞 단위에 합쳐집니다.`
      : `고른 경계 ${group.length}개를 지울까요? 각 단위는 앞 단위에 합쳐집니다.`;
  // eslint-disable-next-line no-alert
  if (!window.confirm(`${msg}\n(버전 탭에서 되돌릴 수 있습니다)`)) return;
  const ok = await _clBatch(
    group.map((r) => ({ op: "delete", id: r.id })),
    `경계 ${group.length}개를 지웠습니다`,
  );
  if (ok) compListState.selected.clear();
}

/** 제목 고치기 — 줄 안에서 바로 고친다(창을 띄우지 않는다). Enter 저장, Esc 취소. */
function _clStartRename(id) {
  const el = document.querySelector(`#comp-list-rows .comp-lrow[data-id="${CSS.escape(id)}"] .comp-lrow-title`);
  const row = _clRowById(id);
  if (!el || !row) return;
  const input = document.createElement("input");
  input.type = "text";
  input.className = "comp-lrow-rename";
  input.value = row.title || "";
  el.replaceWith(input);
  input.focus();
  input.select();
  let done = false;
  const finish = async (save) => {
    if (done) return;
    done = true;
    const v = input.value.trim();
    if (save && v && v !== row.title) await _clBatch([{ op: "title", id, title: v }], "제목을 고쳤습니다");
    else _clRender();
  };
  input.addEventListener("keydown", (e) => {
    if (e.isComposing) return;
    if (e.key === "Enter") finish(true);
    else if (e.key === "Escape") finish(false);
  });
  input.addEventListener("blur", () => finish(true));
}

/**
 * 쪼개기 창을 연다 — 단위 본문에 === 를 넣어 그 안을 조각으로 나눈다(composition-editor.js의 창).
 * 본문은 편성 화면이 읽어 둔 단위 목록(compState.units, 본문 포함)에서 꺼낸다.
 */
function _clOpenSplit(id) {
  const units = (typeof compState !== "undefined" && compState.units) || [];
  const tb = units.find((u) => u.id === id);
  if (!tb || typeof _selectUnit !== "function") {
    _clToast("이 단위의 본문을 아직 읽지 못했습니다. 잠시 뒤 다시 눌러 주세요.", "warning");
    return;
  }
  _selectUnit(tb);
}

/* ── 자동으로 나누기 (미리 보기 → 저장) ── */

async function _clAutoPreview() {
  if (compListState.preview || compListState.busy) return;
  const { partId } = viewerState;
  compListState.busy = true;
  _clRenderBars();
  const btn = document.getElementById("comp-list-auto");
  if (btn) btn.textContent = "나누는 중…";
  try {
    // 목차 설정은 옛 ② 칸을 그대로 따른다(3단계에서 「나누는 방식」 안으로 옮긴다)
    const useTocEl = document.getElementById("comp-toc-use");
    const body = { part_id: partId, preview: true, use_toc: useTocEl ? useTocEl.checked : true };
    if (typeof _tocPagesFromInput === "function") {
      const tp = _tocPagesFromInput();
      if (tp && tp.length) body.toc_pages = tp;
    }
    const res = await fetch(_clUrl("/segmentation/auto"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      _clToast(data.error || "자동으로 나누지 못했습니다.", "error");
      return;
    }
    const live = new Set(
      compListState.rows.map((r) => {
        const st = r.start || {};
        return _clPosKey(st.page, st.line, st.offset, r.level).join(",");
      }),
    );
    const existingIdx = new Set();
    data.spans.forEach((s, i) => {
      const st = s.start || {};
      if (live.has(_clPosKey(st.page, st.line_index, st.char_offset, s.level).join(","))) existingIdx.add(i);
    });
    const dropIds = new Set((data.drop || []).map((d) => d.id));
    compListState.preview = { data, existingIdx, dropIds, dropOn: new Set(dropIds), newOff: new Set() };
    compListState.previewStale = false;
    compListState.selected.clear();
    if (data.pages_with_text != null && data.pages_total && data.pages_with_text < data.pages_total) {
      _clToast(
        `확정본이 있는 쪽은 ${data.pages_with_text}/${data.pages_total}쪽입니다 — 나머지 쪽은 나누지 못했습니다.`,
        "warning",
      );
    }
    if (!data.spans.length && !dropIds.size) {
      _clToast("나눌 자리를 찾지 못했습니다. 「나누는 방식」에서 규칙을 알려 주세요.", "warning");
    }
  } catch (e) {
    _clToast(`자동으로 나누지 못했습니다: ${e.message}`, "error");
  } finally {
    compListState.busy = false;
    if (btn) btn.textContent = "자동으로 나누기";
    _clRender();
  }
}

function _clCancelPreview() {
  compListState.preview = null;
  compListState.previewStale = false;
  _clRender();
}

/**
 * 미리 보기를 저장한다.
 * 세울 것 = 체크가 남은 새 줄 + 이미 있는 줄(다시 보내도 같은 경계라 아무 일 없다).
 * 지울 것 = 체크가 남은 《없어짐》 줄만(replace="listed") — 손으로 넣은 것은 처음부터 목록에 없다.
 */
async function _clSavePreview() {
  const pv = compListState.preview;
  if (!pv || compListState.busy) return;
  const spans = pv.data.spans.filter((_s, i) => pv.existingIdx.has(i) || !pv.newOff.has(i));
  const drop = [...pv.dropOn];
  compListState.busy = true;
  _clRenderBars();
  let res;
  let data = {};
  try {
    if (spans.length) {
      const body = { part_id: viewerState.partId, spans, replace: "listed", drop, base: pv.data.base };
      if (pv.data.suggested_rules) body.rules = pv.data.suggested_rules;
      res = await fetch(_clUrl("/segmentation/apply"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
    } else {
      // 세울 것이 하나도 없고 지우기만 남았다 — apply는 빈 구간을 받지 않으므로 일괄 지우기로
      res = await fetch(_clUrl("/boundaries/batch"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          part_id: viewerState.partId,
          base: pv.data.base,
          ops: drop.map((id) => ({ op: "delete", id })),
        }),
      });
    }
    data = await res.json().catch(() => ({}));
  } catch (e) {
    data = { error: e.message };
  } finally {
    compListState.busy = false;
  }
  if (!res || !res.ok) {
    if (res && res.status === 409) compListState.previewStale = true;
    _clToast(data.error || "저장하지 못했습니다.", "error");
    _clRender();
    return;
  }
  const made = data.new != null ? data.new : 0;
  const removed = data.removed != null ? data.removed : (data.deleted || []).length;
  _clToast(`저장했습니다 — 새 경계 ${made}개, 지운 경계 ${removed}개`, "success");
  compListState.preview = null;
  if (data.rules && typeof _markRulesSaved === "function") _markRulesSaved(data.rules);
  document.dispatchEvent(new CustomEvent("boundaries-changed"));
}

/* ── 처음부터 다시 ── */

async function _clResetAuto() {
  if (compListState.preview || compListState.busy) return;
  const nAuto = compListState.rows.filter(_clIsAuto).length;
  if (!nAuto) {
    _clToast("자동으로 생긴 경계가 없습니다.", "info");
    return;
  }
  // eslint-disable-next-line no-alert
  if (
    !window.confirm(
      `자동으로 생긴 경계 ${nAuto}개를 지웁니다. 손으로 넣은 경계 ${compListState.rows.length - nAuto}개는 남습니다.\n` +
        "(버전 탭에서 되돌릴 수 있습니다)",
    )
  )
    return;
  compListState.busy = true;
  try {
    const res = await fetch(_clUrl("/composition/reset"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ part_id: viewerState.partId, scope: "auto" }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) _clToast(data.error || "지우지 못했습니다.", "error");
    else _clToast(`자동으로 생긴 경계 ${data.deprecated_count}개를 지웠습니다.`, "success");
  } finally {
    compListState.busy = false;
    document.dispatchEvent(new CustomEvent("boundaries-changed"));
  }
}

/* ── 연결 ── */

function _clBind() {
  const box = document.getElementById("comp-list-rows");
  if (!box || box.dataset.bound) return;
  box.dataset.bound = "1";
  box.addEventListener("click", (ev) => {
    const rowEl = ev.target.closest(".comp-lrow");
    if (!rowEl) return;
    const pv = compListState.preview;
    if (ev.target.classList.contains("comp-lrow-check") && pv) {
      if (rowEl.dataset.idx != null) {
        const i = Number(rowEl.dataset.idx);
        if (ev.target.checked) pv.newOff.delete(i);
        else pv.newOff.add(i);
      } else if (rowEl.dataset.id) {
        if (ev.target.checked) pv.dropOn.add(rowEl.dataset.id);
        else pv.dropOn.delete(rowEl.dataset.id);
      }
      _clRender();
      return;
    }
    if (ev.target.classList.contains("comp-lrow-rename")) return;
    const btn = ev.target.closest("button[data-act]");
    if (btn && rowEl.dataset.id) {
      ev.stopPropagation();
      _clRowAction(rowEl.dataset.id, btn.dataset.act);
      return;
    }
    if (rowEl.dataset.id) {
      const row = _clRowById(rowEl.dataset.id);
      if (!pv) _clSelect(rowEl.dataset.id, ev);
      if (row) _clJump(row);
    } else {
      _clJumpPage(rowEl.dataset.page);
    }
  });
  box.addEventListener("dblclick", (ev) => {
    const rowEl = ev.target.closest(".comp-lrow");
    if (!rowEl || !rowEl.dataset.id || compListState.preview) return;
    if (ev.target.closest(".comp-lrow-title")) _clStartRename(rowEl.dataset.id);
  });
  const on = (id, fn) => {
    const el = document.getElementById(id);
    if (el) el.addEventListener("click", fn);
  };
  on("comp-list-auto", _clAutoPreview);
  on("comp-list-save", _clSavePreview);
  on("comp-list-cancel", _clCancelPreview);
  on("comp-list-reset", _clResetAuto);
  on("comp-list-batch-out", () => _clRowActionOnSelection("out"));
  on("comp-list-batch-in", () => _clRowActionOnSelection("in"));
  on("comp-list-batch-del", () => _clRowActionOnSelection("del"));
  on("comp-list-batch-clear", () => {
    compListState.selected.clear();
    _clRender();
  });
}

function _clRowActionOnSelection(act) {
  const first = compListState.rows.find((r) => compListState.selected.has(r.id));
  if (first) _clRowAction(first.id, act);
}

// 다른 길(이미지 찍기·사이드바·옛 구역)로 경계가 바뀌면 다시 읽는다.
// 미리 보기 중이면 미리 보기는 낡은 것이 된다 — 저장은 서버가 거절하므로 미리 알린다.
document.addEventListener("boundaries-changed", () => {
  if (compListState.preview && !compListState.busy) compListState.previewStale = true;
  compListLoad(true);
});

// eslint-disable-next-line no-unused-vars
function initCompositionList() {
  _clBind();
}
