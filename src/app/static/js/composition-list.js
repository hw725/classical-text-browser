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
 * 두 가지 상태(D-168 — 옛 ③ 「후보 고르기」를 이 목록에 합쳤다):
 *   평소 — 저장된 경계. 목록에서 고친 것(깊이·시작 줄·제목·지우기)은 바로 저장된다
 *     (서버 `boundaries/batch`, 한 번 커밋). 이 파일이 그린다.
 *   고르는 중 — 「자동으로 나누기」·「후보 보기」·「LLM에게 맡기기」·판정 모델의 결과가 이 자리에
 *     펼쳐진다. 체크(☑)한 줄이 저장 뒤에 남을 경계다(저장된 경계의 체크를 빼면 지워진다). 위 막대의
 *     「저장」 하나가 규칙과 경계를 함께 저장한다. 그리는 것·세는 것·저장은 composition-editor.js가
 *     맡고(`compReviewFromAuto`·`_renderProposals`·`_planApply`·`_applyProposals`), 이 파일은 그동안
 *     저장된 목록과 줄 도구를 감춘다 — 고친 것이 어느 쪽에 들어가는지 헷갈리지 않게
 *     (Codex 지적 2026-12-01). 저장 때 서버가 지문(base)을 견주어 그사이 바뀌었으면 거절한다.
 *
 * 왜 체크 상태를 여기서 따로 들지 않는가: 예전 미리 보기는 《없어짐》 줄의 체크가 「지운다」였고
 * ③은 체크를 빼야 지웠다 — 같은 화면에서 체크의 뜻이 반대였다. 상태를 한 곳(proposeState)에만 둔다.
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
  review: false, // 고르는 중인가 — composition-editor.js가 compListSetReview로 알려 준다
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
  if (key !== compListState.key) compListState.selected.clear();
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
 * 화면에 그릴 줄 목록 — 저장된 경계를 자리순으로.
 * 출력: [{id, title, level, page, line, offset, auto}]
 */
function _clViewRows() {
  const out = compListState.rows.map((r) => {
    const st = r.start || {};
    return {
      id: r.id,
      title: r.title,
      level: Number(r.level) || 2,
      page: st.page,
      line: st.line,
      offset: st.offset || 0,
      auto: _clIsAuto(r),
    };
  });
  out.sort((a, b) =>
    _clCmp(_clPosKey(a.page, a.line, a.offset, a.level), _clPosKey(b.page, b.line, b.offset, b.level)),
  );
  return out;
}

function _clRender() {
  const box = document.getElementById("comp-list-rows");
  if (!box) return;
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
        const cls = ["comp-lrow"];
        if (compListState.selected.has(r.id)) cls.push("is-selected");
        const indent = Math.max(0, r.level - minLevel) * 16;
        const where = `${r.page}쪽 ${Number(r.line) + 1}줄${r.offset ? `·${r.offset}자` : ""}`;
        const mark = r.auto ? "" : "손";
        const tools =
          '<span class="comp-lrow-tools">' +
          '<button type="button" data-act="out" title="얕게(깊이 −1)">⇤</button>' +
          '<button type="button" data-act="in" title="깊게(깊이 +1)">⇥</button>' +
          '<button type="button" data-act="up" title="시작 줄을 한 줄 위로">▲</button>' +
          '<button type="button" data-act="down" title="시작 줄을 한 줄 아래로">▼</button>' +
          '<button type="button" data-act="rename" title="제목 고치기">✎</button>' +
          '<button type="button" data-act="split" title="이 단위 《안》을 한 단 깊은 조각으로 나누기">✂</button>' +
          '<button type="button" data-act="del" title="이 경계 지우기(앞 단위에 합쳐짐)">✕</button>' +
          "</span>";
        return (
          `<div class="${cls.join(" ")}" data-id="${_clEsc(r.id)}" data-page="${_clEsc(r.page)}" style="padding-left:${indent + 4}px">` +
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

/**
 * 막대와 단추의 상태. 고르는 중이면 저장된 목록·줄 도구·경계 넣기를 감춘다 —
 * 그 자리에 후보(`#comp-review`)가 펼쳐져 있고, 저장·취소 막대는 composition-editor.js가 채운다.
 */
function _clRenderBars() {
  const review = compListState.review;
  const autoBtn = document.getElementById("comp-list-auto");
  if (autoBtn) autoBtn.disabled = review || compListState.busy;
  const resetBtn = document.getElementById("comp-list-reset");
  if (resetBtn) resetBtn.disabled = review || compListState.busy;
  const box = document.getElementById("comp-list-rows");
  if (box) box.hidden = review;
  const host = document.getElementById("comp-insert-host");
  if (host) host.hidden = review;
  const help = document.querySelector("#comp-list .comp-list-help");
  if (help) help.hidden = review;
  const bbar = document.getElementById("comp-list-batch");
  if (bbar) {
    const n = compListState.selected.size;
    bbar.hidden = review || n < 2;
    const cnt = document.getElementById("comp-list-batch-count");
    if (cnt) cnt.textContent = `고른 ${n}개`;
  }
}

/**
 * 고르는 중을 켜고 끈다 — composition-editor.js(`_enterReview`·`_exitReview`)가 부른다.
 * 켜는 동안에는 줄 도구로 저장본을 고칠 수 없다(고른 줄도 푼다).
 */
// eslint-disable-next-line no-unused-vars
function compListSetReview(on) {
  if (compListState.review === !!on) return;
  compListState.review = !!on;
  if (on) compListState.selected.clear();
  _clRender();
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

/* ── 자동으로 나누기 (고르는 중 → 저장) ── */

/**
 * 서버에 자동 나누기를 미리 보게 하고(`segmentation/auto` preview — 아무것도 저장하지 않는다)
 * 그 결과를 목록 자리에 펼친다. 응답은 `segmentation/propose`와 같은 모양이라(D-168) 고르는 일은
 * 「후보 보기」와 같은 줄·같은 도구로 한다. 저장은 위 막대의 「저장」.
 */
async function _clAutoPreview() {
  if (compListState.review || compListState.busy) return;
  const { partId } = viewerState;
  compListState.busy = true;
  _clRenderBars();
  const btn = document.getElementById("comp-list-auto");
  if (btn) btn.textContent = "나누는 중…";
  try {
    // 목차 설정은 「규칙·목차」의 목차 줄을 그대로 따른다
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
    if (data.pages_with_text != null && data.pages_total && data.pages_with_text < data.pages_total) {
      _clToast(
        `확정본이 있는 쪽은 ${data.pages_with_text}/${data.pages_total}쪽입니다 — 나머지 쪽은 나누지 못했습니다.`,
        "warning",
      );
    }
    if (!(data.spans || []).length && !(data.drop || []).length) {
      _clToast("나눌 자리를 찾지 못했습니다. 「규칙·목차」에서 규칙을 알려 주세요.", "warning");
    }
    compListState.busy = false;
    await compReviewFromAuto(data);
  } catch (e) {
    _clToast(`자동으로 나누지 못했습니다: ${e.message}`, "error");
  } finally {
    compListState.busy = false;
    if (btn) btn.textContent = "자동으로 나누기";
    _clRender();
  }
}

/* ── 처음부터 다시 ── */

async function _clResetAuto() {
  if (compListState.review || compListState.busy) return;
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
    if (ev.target.classList.contains("comp-lrow-rename")) return;
    const btn = ev.target.closest("button[data-act]");
    if (btn && rowEl.dataset.id) {
      ev.stopPropagation();
      _clRowAction(rowEl.dataset.id, btn.dataset.act);
      return;
    }
    if (rowEl.dataset.id) {
      const row = _clRowById(rowEl.dataset.id);
      _clSelect(rowEl.dataset.id, ev);
      if (row) _clJump(row);
    } else {
      _clJumpPage(rowEl.dataset.page);
    }
  });
  box.addEventListener("dblclick", (ev) => {
    const rowEl = ev.target.closest(".comp-lrow");
    if (!rowEl || !rowEl.dataset.id || compListState.review) return;
    if (ev.target.closest(".comp-lrow-title")) _clStartRename(rowEl.dataset.id);
  });
  const on = (id, fn) => {
    const el = document.getElementById(id);
    if (el) el.addEventListener("click", fn);
  };
  on("comp-list-auto", _clAutoPreview);
  // 「저장」·「취소」는 composition-editor.js가 단다(_applyProposals·_exitReview) — 저장 자리는 하나다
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

// 다른 길(이미지 찍기·사이드바)로 경계가 바뀌면 다시 읽는다.
// 고르는 중이었다면 펼친 후보가 낡았다는 표시는 composition-editor.js가 한다(같은 이벤트를 듣는다).
document.addEventListener("boundaries-changed", () => {
  compListLoad(true);
});

// eslint-disable-next-line no-unused-vars
function initCompositionList() {
  _clBind();
}
