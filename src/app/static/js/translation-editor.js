/**
 * 번역 편집기 (L6 Translation) — Phase 11-2
 *
 * 기능:
 *   - 문장별 번역 카드 표시 (표점으로 분리된 문장 단위)
 *   - 각 카드에 상태 표시: 미번역 / draft / accepted
 *   - [AI 번역] → 해당 문장을 LLM으로 번역해 저장(확정 용어 풀이·참조 사전 문맥을 싣는다, D-131·B-018)
 *   - [수동 입력] → 텍스트 영역 활성화, translator.type = "human"
 *   - 원문 + 표점 + 현토 합성 텍스트 미리보기 (읽기 전용)
 *
 * 의존성:
 *   - sidebar-tree.js (viewerState)
 *   - interpretation.js (interpState)
 *   - annotation-editor.js (_escHtml — 카드의 원문·번역 이스케이프)
 */


/* ──────────────────────────
   상태 객체
   ────────────────────────── */

const transState = {
  active: false,
  originalText: "",      // L4 원문
  blockId: "",
  sentences: [],         // split_sentences 결과
  translations: [],      // 서버에서 로드한 번역 데이터
  punctMarks: [],        // 표점
  htAnnotations: [],     // 현토
  isDirty: false,
};

/**
 * API용 block_id 반환 — "unit:" 접두사 제거.
 * 표점·번역 모두 서버에는 접두사 없이 저장해야
 * block_id 매칭이 일치한다.
 */
function _transApiBlockId() {
  return transState.blockId.startsWith("unit:")
    ? transState.blockId.slice(5)
    : transState.blockId;
}


/* ──────────────────────────
   초기화
   ────────────────────────── */

// eslint-disable-next-line no-unused-vars
function initTranslationEditor() {
  _bindTransEvents();
  // (LLM 모델 목록은 workspace.js의 _loadAllLlmModelSelects()가 일괄 로드)
  initRefDictUI();
}

function _bindTransEvents() {
  const blockSelect = document.getElementById("trans-block-select");
  if (blockSelect) {
    blockSelect.addEventListener("change", () => {
      const blockId = blockSelect.value;
      if (blockId) {
        transState.blockId = blockId;
        _loadTranslationData();
      }
    });
  }

  const saveBtn = document.getElementById("trans-save-btn");
  if (saveBtn) saveBtn.addEventListener("click", _saveAllTranslations);

  const aiAllBtn = document.getElementById("trans-ai-all-btn");
  if (aiAllBtn) aiAllBtn.addEventListener("click", _aiTranslateAll);

  // 리셋 버튼: 현재 페이지의 모든 번역 삭제
  const resetBtn = document.getElementById("trans-reset-btn");
  if (resetBtn) resetBtn.addEventListener("click", _resetAllTranslations);
}


/* ──────────────────────────
   모드 활성화/비활성화
   ────────────────────────── */

// eslint-disable-next-line no-unused-vars
async function activateTranslationMode() {
  transState.active = true;
  // await가 《반드시》 필요하다: _populateTransBlockSelect는 서버 응답을 받은
  // 뒤에야 transState.blockId를 새 페이지 것으로 바꾼다. 기다리지 않으면
  // 아래 if가 《이전 페이지의》 blockId를 읽어 엉뚱한 번역을 불러온다.
  await _populateTransBlockSelect();
  if (transState.blockId) {
    _loadTranslationData();
  }
}

// eslint-disable-next-line no-unused-vars
function deactivateTranslationMode() {
  transState.active = false;
}


/* ──────────────────────────
   블록 선택 드롭다운
   ────────────────────────── */

async function _populateTransBlockSelect() {
  const select = document.getElementById("trans-block-select");
  if (!select) return;

  select.innerHTML = '<option value="">블록 선택</option>';

  if (!viewerState.docId || !viewerState.partId || !viewerState.pageNum) return;

  // 단위가 있으면 우선 사용 (표점 편집기와 동일한 block_id 체계).
  // 왜: 표점이 단위 ID로 저장되므로, 번역에서도 같은 ID를 써야
  //     표점 데이터를 찾을 수 있다.
  if (interpState.interpId) {
    try {
      const tbRes = await fetch(
        `/api/interpretations/${interpState.interpId}/entities/unit?document_id=${viewerState.docId}`
      );
      if (tbRes.ok) {
        const tbData = await tbRes.json();
        const units = (tbData.entities || []).sort((a, b) => (a.sequence_index || 0) - (b.sequence_index || 0));

        if (units.length > 0) {
          units.forEach((tb) => {
            const opt = document.createElement("option");
            opt.value = `unit:${tb.id}`;
            const _title = tb.metadata?.title ? ` · ${tb.metadata.title}` : "";
            opt.textContent = `#${tb.sequence_index}${_title}`;
            opt.dataset.text = tb.original_text || "";
            select.appendChild(opt);
          });

          if (transState.blockId && select.querySelector(`option[value="${transState.blockId}"]`)) {
            select.value = transState.blockId;
          } else if (select.options.length > 1) {
            // 첫 번째를 저절로 고르지 않는다 — 어느 대목인지 모른 채 표점이 찍힌다.
            // 「내용」 트리에서 고른 단위를 따라간다(사용자 요청 2026-09-04).
            const _sel = typeof currentUnitId === "function" ? currentUnitId() : null;
            const _opt = _sel && select.querySelector(`option[value="unit:${_sel}"]`);
            if (_opt) select.value = _opt.value;
            else select.selectedIndex = 0;
            transState.blockId = select.value;
            _loadTranslationData();
          }
          return;
        }
      }
    } catch {
      // 단위 조회 실패 시 LayoutBlock 폴백
    }
  }

  // 폴백: LayoutBlock 기반 (편성 미완료 시)
  try {
    const res = await fetch(
      `/api/documents/${viewerState.docId}/pages/${viewerState.pageNum}/layout?part_id=${viewerState.partId}`
    );
    if (!res.ok) {
      _addTransDefaultBlock(select);
      return;
    }
    const data = await res.json();
    const blocks = data.blocks || [];

    if (blocks.length === 0) {
      _addTransDefaultBlock(select);
    } else {
      blocks.forEach((block) => {
        const opt = document.createElement("option");
        opt.value = block.block_id;
        opt.textContent = `${block.block_id} (${block.block_type || "text"})`;
        select.appendChild(opt);
      });
    }

    if (transState.blockId) {
      select.value = transState.blockId;
    } else if (select.options.length > 1) {
      select.selectedIndex = 1;
      transState.blockId = select.value;
      _loadTranslationData();
    }
  } catch {
    _addTransDefaultBlock(select);
  }
}

function _addTransDefaultBlock(select) {
  const opt = document.createElement("option");
  opt.value = `p${String(viewerState.pageNum).padStart(2, "0")}_b01`;
  opt.textContent = `p${String(viewerState.pageNum).padStart(2, "0")}_b01 (기본)`;
  select.appendChild(opt);
}


/* ──────────────────────────
   데이터 로드
   ────────────────────────── */

async function _loadTranslationData() {
  if (!interpState.interpId || !viewerState.pageNum || !transState.blockId) {
    _renderTransCards();
    return;
  }

  const isUnit = transState.blockId.startsWith("unit:");
  // API에 전달할 block_id: 단위이면 "unit:" 접두사 제거.
  // 표점 편집기와 동일한 규칙 — 저장/로드 모두 접두사 없이 사용.
  const apiBlockId = isUnit
    ? transState.blockId.slice(5)
    : transState.blockId;

  try {
    if (isUnit) {
      // ── 단위 모드: 최신 교정 텍스트를 우선 사용 ──
      //
      // 왜 이렇게 하는가:
      //   서버가 L4에서 잘라 주므로 교감·교정이 곧바로 반영된다(D-092).
      let tbData = null;

      // 단위 정보 조회 (source_refs 필요)
      try {
        const tbRes = await fetch(
          `/api/interpretations/${interpState.interpId}/entities/unit/${apiBlockId}`
        );
        if (tbRes.ok) tbData = await tbRes.json();
      } catch { /* 폴백 처리 아래 */ }

      // 본문은 서버가 준 것을 그대로 쓴다.
      //
      // 왜 여기서 쪽을 다시 이어 붙이지 않는가: v1.3부터 단위는 본문을 저장하지 않고
      // **읽을 때 L4에서 잘라 온다**(D-092). 즉 서버의 original_text가 이미 《지금 교정본》이고,
      // 쪽 중간에서 시작·끝나는 경계도 글자 단위로 반영돼 있다.
      // 화면이 쪽 전체를 다시 받아 이으면 두 가지가 어긋났다(사용자 지적 2026-09-04):
      //   ① 둘째 쪽부터 빠졌다 — 《texts.length === 0》일 때만 담아 첫 쪽만 들어갔다
      //      (layout_block_id는 v1.3부터 늘 null이라 블록 매칭이 언제나 실패한다)
      //   ② 쪽 중간 경계가 무시됐다 — char_range를 보지 않고 쪽 전체를 담았다
      const correctedText = (tbData && tbData.original_text) || "";

      transState.originalText = correctedText;

      // 표점 + 현토 + 번역을 병렬 로드 (block_id는 접두사 없이)
      const [punctRes, htRes, transRes] = await Promise.all([
        fetch(`/api/interpretations/${interpState.interpId}/pages/${viewerState.pageNum}/punctuation?block_id=${apiBlockId}${interpPartQuery("&")}`),
        fetch(`/api/interpretations/${interpState.interpId}/pages/${viewerState.pageNum}/hyeonto?block_id=${apiBlockId}${interpPartQuery("&")}`),
        fetch(`/api/interpretations/${interpState.interpId}/pages/${viewerState.pageNum}/translation${interpPartQuery()}`),
      ]);

      transState.punctMarks = punctRes.ok ? (await punctRes.json()).marks || [] : [];
      transState.htAnnotations = htRes.ok ? (await htRes.json()).annotations || [] : [];
      transState.translations = transRes.ok ? (await transRes.json()).translations || [] : [];

    } else {
      // ── LayoutBlock 모드 (하위 호환) ──
      // 교정 텍스트 API를 사용하여 해당 블록의 교정된 텍스트를 가져온다.
      const [textRes, punctRes, htRes, transRes] = await Promise.all([
        fetch(`/api/documents/${viewerState.docId}/pages/${viewerState.pageNum}/corrected-text?part_id=${viewerState.partId}`),
        fetch(`/api/interpretations/${interpState.interpId}/pages/${viewerState.pageNum}/punctuation?block_id=${apiBlockId}${interpPartQuery("&")}`),
        fetch(`/api/interpretations/${interpState.interpId}/pages/${viewerState.pageNum}/hyeonto?block_id=${apiBlockId}${interpPartQuery("&")}`),
        fetch(`/api/interpretations/${interpState.interpId}/pages/${viewerState.pageNum}/translation${interpPartQuery()}`),
      ]);

      // 교정된 텍스트에서 해당 블록의 텍스트를 추출
      if (textRes.ok) {
        const data = await textRes.json();
        const blocks = data.blocks || [];
        const match = blocks.find((b) => b.block_id === apiBlockId);
        if (match) {
          transState.originalText = match.corrected_text || match.original_text || "";
        } else {
          transState.originalText = data.corrected_text || "";
        }
      } else {
        transState.originalText = "";
      }

      transState.punctMarks = punctRes.ok ? (await punctRes.json()).marks || [] : [];
      transState.htAnnotations = htRes.ok ? (await htRes.json()).annotations || [] : [];
      transState.translations = transRes.ok ? (await transRes.json()).translations || [] : [];
    }

    // 문장 분리 (클라이언트 사이드)
    // 이미 저장된 번역의 범위도 경계로 쓴다 — 강독 결과 들이기(D-131)는 표점 없이 구획 단위로
    // 번역을 넣으므로, 표점으로만 나누면 짝을 못 찾아 있는 번역이 모두 《미번역》으로 보였다
    // (2026-09-30 스크린샷 갱신 중 발견).
    const bid = _transApiBlockId();
    const cuts = [];
    for (const tr of transState.translations) {
      const src = tr.source || {};
      if (src.block_id !== bid || !Number.isInteger(src.start) || !Number.isInteger(src.end)) continue;
      if (src.start > 0) cuts.push(src.start - 1);
      cuts.push(src.end);
    }
    transState.sentences = _splitSentencesClient(
      transState.originalText, transState.punctMarks, cuts
    );

    transState.isDirty = false;
    _renderTransSourceText();
    _renderTransCards();
    _renderTransStatusSummary();
    _loadTransTermsNote();
  } catch (e) {
    console.error("번역 데이터 로드 실패:", e);
  }
}


/* ──────────────────────────
   문장 분리 (클라이언트 사이드)
   ────────────────────────── */

/** 글자 배열(코드포인트 단위). 입력: 문자열. 번역의 source.start·end가 이 단위다. */
function _trChars(text) {
  return Array.from(text || "");
}

/**
 * 서버의 split_sentences와 동일한 알고리즘.
 * 표점의 after에 。？！이 있으면 그 위치에서 문장을 나눈다.
 * extraEnds — 그 밖에 문장이 끝나는 자리(이미 저장된 번역의 경계). 표점이 없는 단위에서도
 * 들인 번역과 문장 카드가 같은 범위가 되게 한다.
 */
function _splitSentencesClient(text, marks, extraEnds = []) {
  if (!text) return [];
  // 좌표는 코드포인트다 — 서버 split_sentences(파이썬 str)와 같아야 저장한 번역의 start·end가
  // 같은 문장을 가리킨다. `.length`·`substring`은 UTF-16이라 확장 한자 뒤에서 어긋났다(2026-10-11)
  const chars = _trChars(text);

  const enders = new Set(["。", "？", "！"]);
  const enderPositions = new Set(
    extraEnds.filter((i) => Number.isInteger(i) && i >= 0 && i < chars.length),
  );

  for (const mark of marks) {
    const after = mark.after || "";
    for (const ch of after) {
      if (enders.has(ch)) {
        const end = mark.target?.end ?? -1;
        if (end >= 0 && end < chars.length) {
          enderPositions.add(end);
        }
        break;
      }
    }
  }

  const sentences = [];
  let start = 0;

  for (let i = 0; i < chars.length; i++) {
    if (enderPositions.has(i)) {
      sentences.push({ start, end: i, text: chars.slice(start, i + 1).join("") });
      start = i + 1;
    }
  }

  if (start < chars.length) {
    sentences.push({ start, end: chars.length - 1, text: chars.slice(start).join("") });
  }

  return sentences;
}


/**
 * 문장 범위에 해당하는 표점·현토를 적용한 텍스트 반환.
 *
 * sent = {start, end, text} — originalText에서의 인덱스.
 * marks의 target 좌표가 sent 범위 안에 있으면 적용한다.
 */
function _renderPunctuatedSentence(sent) {
  const text = sent.text;
  if (!text) return "";

  const cs = _trChars(text);  // 코드포인트 — sent.start·end와 같은 단위
  const n = cs.length;
  const beforeBuf = new Array(n).fill("");
  const afterBuf = new Array(n).fill("");

  // 표점 적용
  for (const mark of transState.punctMarks) {
    const mStart = mark.target?.start ?? 0;
    const mEnd = mark.target?.end ?? mStart;
    if (mEnd < sent.start || mStart > sent.end) continue;

    const localStart = mStart - sent.start;
    const localEnd = mEnd - sent.start;
    if (localStart >= 0 && localStart < n && mark.before) {
      beforeBuf[localStart] += mark.before;
    }
    if (localEnd >= 0 && localEnd < n && mark.after) {
      afterBuf[localEnd] += mark.after;
    }
  }

  // 현토 적용
  for (const ann of transState.htAnnotations) {
    const aStart = ann.target?.start ?? 0;
    const aEnd = ann.target?.end ?? aStart;
    if (aEnd < sent.start || aStart > sent.end) continue;

    const localStart = aStart - sent.start;
    const localEnd = aEnd - sent.start;
    if (ann.position === "before") {
      if (localStart >= 0 && localStart < n) {
        beforeBuf[localStart] += ann.text || "";
      }
    } else {
      if (localEnd >= 0 && localEnd < n) {
        afterBuf[localEnd] += ann.text || "";
      }
    }
  }

  let result = "";
  for (let i = 0; i < n; i++) {
    result += beforeBuf[i] + cs[i] + afterBuf[i];
  }
  return result;
}


/* ──────────────────────────
   원문 미리보기
   ────────────────────────── */

function _renderTransSourceText() {
  const el = document.getElementById("trans-source-text");
  if (!el) return;

  const text = transState.originalText;
  if (!text) {
    el.textContent = "";
    return;
  }

  const cs = _trChars(text);  // 코드포인트 — 표점·현토 좌표와 같은 단위
  const n = cs.length;
  const beforeBuf = new Array(n).fill("");
  const afterBuf = new Array(n).fill("");

  // 표점 적용
  for (const mark of transState.punctMarks) {
    const start = mark.target?.start ?? 0;
    const end = mark.target?.end ?? start;
    if (start < 0 || end >= n || start > end) continue;
    if (mark.before) beforeBuf[start] += mark.before;
    if (mark.after) afterBuf[end] += mark.after;
  }

  // 현토 적용
  for (const ann of transState.htAnnotations) {
    const start = ann.target?.start ?? 0;
    const end = ann.target?.end ?? start;
    if (start < 0 || end >= n || start > end) continue;
    if (ann.position === "before") {
      beforeBuf[start] += ann.text || "";
    } else {
      afterBuf[end] += ann.text || "";
    }
  }

  let result = "";
  for (let i = 0; i < n; i++) {
    result += beforeBuf[i] + cs[i] + afterBuf[i];
  }

  el.textContent = result;
}


/* ──────────────────────────
   번역 카드 렌더링
   ────────────────────────── */

function _renderTransCards() {
  const container = document.getElementById("trans-cards");
  if (!container) return;

  if (!transState.originalText || transState.sentences.length === 0) {
    container.innerHTML = '<div class="placeholder">번역 모드: 블록을 선택하면 문장별 번역이 표시됩니다</div>';
    return;
  }

  let html = "";
  for (let i = 0; i < transState.sentences.length; i++) {
    const sent = transState.sentences[i];
    // 이 문장에 대응하는 번역 찾기
    const tr = _findTranslation(sent);

    const statusClass = tr ? `trans-status-${tr.status}` : "trans-status-none";
    const statusLabel = tr
      ? (tr.status === "draft" ? "초안" : tr.status === "accepted" ? "확정" : tr.status)
      : "미번역";
    const translatorLabel = tr && tr.translator
      ? (tr.translator.type === "llm" ? `AI (${tr.translator.model || "?"})` : "수동")
      : "";

    // 표점+현토가 적용된 문장 텍스트를 카드에 표시.
    const punctuatedText = _renderPunctuatedSentence(sent);

    html += `<div class="trans-card ${statusClass}" data-sent-idx="${i}">
      <div class="trans-card-header">
        <span class="trans-card-source">${_escHtml(punctuatedText)}</span>
        <span class="trans-card-status-badge">${statusLabel}</span>
      </div>`;

    if (tr) {
      html += `<div class="trans-card-body">
        <textarea class="trans-card-textarea" data-tr-id="${tr.id}" rows="2">${_escHtml(tr.translation)}</textarea>
        <div class="trans-card-actions">
          <span class="trans-card-translator">${translatorLabel}</span>
          <div class="trans-card-btns">`;

      if (tr.status === "draft") {
        html += `<button class="text-btn text-btn-small trans-accept-btn" data-tr-id="${tr.id}">확정</button>`;
      }

      html += `<button class="text-btn text-btn-small trans-del-btn" data-tr-id="${tr.id}">삭제</button>
          </div>
        </div>
      </div>`;
    } else {
      html += `<div class="trans-card-body trans-card-empty">
        <button class="text-btn text-btn-small trans-manual-btn" data-sent-idx="${i}">수동 입력</button>
        <button class="text-btn text-btn-small trans-ai-btn" data-sent-idx="${i}">AI 번역</button>
      </div>`;
    }

    html += `</div>`;
  }

  container.innerHTML = html;

  // 이벤트 바인딩
  container.querySelectorAll(".trans-accept-btn").forEach((btn) => {
    btn.addEventListener("click", () => _acceptTranslation(btn.dataset.trId));
  });
  container.querySelectorAll(".trans-del-btn").forEach((btn) => {
    btn.addEventListener("click", () => _deleteTranslation(btn.dataset.trId));
  });
  container.querySelectorAll(".trans-manual-btn").forEach((btn) => {
    btn.addEventListener("click", () => _manualInput(parseInt(btn.dataset.sentIdx, 10)));
  });
  container.querySelectorAll(".trans-ai-btn").forEach((btn) => {
    btn.addEventListener("click", () => _aiTranslateSingle(parseInt(btn.dataset.sentIdx, 10)));
  });
  container.querySelectorAll(".trans-card-textarea").forEach((ta) => {
    ta.addEventListener("input", () => { transState.isDirty = true; });
  });
}


/**
 * 문장에 대응하는 번역을 찾는다.
 * source.block_id + start/end로 매칭.
 */
function _findTranslation(sent) {
  const bid = _transApiBlockId();
  return transState.translations.find((tr) => {
    const src = tr.source || {};
    return src.block_id === bid &&
      src.start === sent.start &&
      src.end === sent.end;
  }) || null;
}


/* ──────────────────────────
   상태 요약
   ────────────────────────── */

function _renderTransStatusSummary() {
  const el = document.getElementById("trans-status-summary");
  if (!el) return;

  const total = transState.sentences.length;
  let draft = 0, accepted = 0, none = 0;

  for (const sent of transState.sentences) {
    const tr = _findTranslation(sent);
    if (!tr) none++;
    else if (tr.status === "draft") draft++;
    else if (tr.status === "accepted") accepted++;
  }

  el.textContent = `전체 ${total} / 확정 ${accepted} / 초안 ${draft} / 미번역 ${none}`;
}


/* ──────────────────────────
   수동 입력
   ────────────────────────── */

function _manualInput(sentIdx) {
  const sent = transState.sentences[sentIdx];
  if (!sent) return;

  const text = prompt(`"${sent.text}" 번역을 입력하세요:`);
  if (!text || !text.trim()) return;

  // API 호출: 수동 번역 추가
  _addManualTranslation(sent, text.trim());
}

async function _addManualTranslation(sent, translationText) {
  // 출력: 저장했으면 true, 아니면 false(까닭은 토스트로 알린다) — AI 번역이 실패를 셀 수 있게
  if (!interpState.interpId || !viewerState.pageNum) return false;

  try {
    const res = await fetch(
      `/api/interpretations/${interpState.interpId}/pages/${viewerState.pageNum}/translation${interpPartQuery()}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source: {
            block_id: _transApiBlockId(),
            start: sent.start,
            end: sent.end,
          },
          source_text: sent.text,
          translation: translationText,
          target_language: "ko",
        }),
      }
    );

    if (res.ok) {
      const result = await res.json();
      transState.translations.push(result);
      _renderTransCards();
      _renderTransStatusSummary();
      return true;
    }
    const err = await res.json().catch(() => ({}));
    showToast(`번역 추가 실패: ${err.error || "알 수 없는 오류"}`, 'error');
    return false;
  } catch (e) {
    showToast(`번역 추가 실패: ${e.message}`, 'error');
    return false;
  }
}


/* ──────────────────────────
   확정 / 삭제
   ────────────────────────── */

async function _acceptTranslation(trId) {
  if (!interpState.interpId || !viewerState.pageNum) return;

  // 텍스트 영역에서 수정된 값 가져오기
  const ta = document.querySelector(`.trans-card-textarea[data-tr-id="${trId}"]`);
  const modifications = ta ? { translation: ta.value.trim() } : null;

  try {
    const res = await fetch(
      `/api/interpretations/${interpState.interpId}/pages/${viewerState.pageNum}/translation/${trId}/commit${interpPartQuery()}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ modifications }),
      }
    );

    if (res.ok) {
      const result = await res.json();
      // 로컬 상태 업데이트
      const idx = transState.translations.findIndex((t) => t.id === trId);
      if (idx >= 0) transState.translations[idx] = result;
      _renderTransCards();
      _renderTransStatusSummary();
    }
  } catch (e) {
    showToast(`확정 실패: ${e.message}`, 'error');
  }
}

async function _deleteTranslation(trId) {
  if (!confirm("이 번역을 삭제하시겠습니까?")) return;
  if (!interpState.interpId || !viewerState.pageNum) return;

  try {
    const res = await fetch(
      `/api/interpretations/${interpState.interpId}/pages/${viewerState.pageNum}/translation/${trId}${interpPartQuery()}`,
      { method: "DELETE" }
    );

    if (res.ok || res.status === 204) {
      transState.translations = transState.translations.filter((t) => t.id !== trId);
      _renderTransCards();
      _renderTransStatusSummary();
    }
  } catch (e) {
    showToast(`삭제 실패: ${e.message}`, 'error');
  }
}


/* ──────────────────────────
   AI 번역 (단일 / 전체)
   ────────────────────────── */

/**
 * 문장 하나를 AI로 번역해 저장한다.
 * 출력: 저장했으면 true, 실패·취소·문장 없음이면 false — 일괄 번역이 이 값으로 성공·실패를 센다.
 * (예전에는 오류를 안에서 잡고 아무것도 돌려주지 않아 《실패 0건》으로 늘 보고됐다, B-018)
 */
async function _aiTranslateSingle(sentIdx) {
  const sent = transState.sentences[sentIdx];
  if (!sent) return false;

  // 이미 번역이 있으면 덮어쓸지 확인
  const existing = _findTranslation(sent);
  if (existing && !confirm("기존 번역이 있습니다. AI 번역으로 덮어쓰시겠습니까?")) return false;

  // 버튼 비활성화
  const btns = document.querySelectorAll(".trans-ai-btn");
  btns.forEach((b) => { b.disabled = true; b.textContent = "번역 중..."; });

  try {
    // LLM 프로바이더/모델 선택 반영
    const llmSel = typeof getLlmModelSelection === "function"
      ? getLlmModelSelection("trans-llm-model-select")
      : { force_provider: null, force_model: null };

    const reqBody = { text: sent.text };
    // 확정 용어 풀이(L7 사전형 주석)를 서버가 찾아 프롬프트에 싣도록 자리를 알린다(D-131)
    if (interpState?.interpId && transState.blockId) {
      reqBody.interp_id = interpState.interpId;
      reqBody.part_id = viewerState.partId || "main";
      reqBody.page = viewerState.pageNum;
      reqBody.block_id = _transApiBlockId();
    }
    if (llmSel.force_provider) reqBody.force_provider = llmSel.force_provider;
    if (llmSel.force_model) reqBody.force_model = llmSel.force_model;
    // 《참조 사전 → 적용》에서 고른 항목 — 서버가 《참고만》 등급으로 프롬프트에 싣는다(B-018)
    if (transState._refDictContext) reqBody.reference_context = transState._refDictContext;

    // SSE 스트리밍으로 번역 요청 (스트림이 열리기 전에 실패할 때만 기존 엔드포인트로 — fetchWithSSE)
    const data = await fetchWithSSE(
      "/api/llm/translation/stream",
      reqBody,
      (progress) => {
        const sec = progress.elapsed_sec || 0;
        btns.forEach((b) => { b.textContent = `번역 중... (${sec}초)`; });
      },
      "/api/llm/translation"
    );
    const translationText = data.translation || "";
    if (!translationText) throw new Error("AI 응답에 번역이 없습니다.");

    // 기존 번역 업데이트 또는 새로 추가
    if (existing) {
      const res = await fetch(
        `/api/interpretations/${interpState.interpId}/pages/${viewerState.pageNum}/translation/${existing.id}${interpPartQuery()}`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ translation: translationText }),
        }
      );
      // 저장이 실패하면 false — 전에는 PUT·추가가 실패해도 true를 돌려줘 일괄 번역이 《실패 0건》으로
      // 보고했다(B-018과 같은 종류, 2026-10-11 재확인)
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        showToast(`번역 저장 실패: ${err.error || `HTTP ${res.status}`}`, "error");
        return false;
      }
      const updated = await res.json();
      Object.assign(existing, updated);
    } else if (!(await _addManualTranslation(sent, translationText))) {
      return false; // 까닭은 _addManualTranslation이 알렸다
    }

    _renderTransCards();
    _renderTransStatusSummary();
    return true;
  } catch (e) {
    showToast(`AI 번역 실패: ${e.message}`, 'error');
    return false;
  } finally {
    // 단추 글자는 처음 그린 《AI 번역》으로 되돌린다(예전에는 《AI》로 바뀌었다)
    btns.forEach((b) => { b.disabled = false; b.textContent = "AI 번역"; });
  }
}

async function _aiTranslateAll() {
  if (!transState.sentences || transState.sentences.length === 0) {
    showToast("번역할 문장이 없습니다.", 'warning');
    return;
  }

  // 미번역 문장만 대상
  const targets = [];
  for (let i = 0; i < transState.sentences.length; i++) {
    if (!_findTranslation(transState.sentences[i])) {
      targets.push(i);
    }
  }

  if (targets.length === 0) {
    showToast("모든 문장이 이미 번역되어 있습니다.", 'info');
    return;
  }

  if (!confirm(`미번역 ${targets.length}개 문장을 AI로 번역합니다. 계속하시겠습니까?`)) return;

  const allBtn = document.getElementById("trans-ai-all-btn");
  if (allBtn) { allBtn.disabled = true; allBtn.textContent = "번역 중..."; }

  // 진행 바 표시
  if (typeof showEditorProgress === "function") {
    showEditorProgress("trans", true, `AI 번역 0/${targets.length} 문장`, 0, targets.length);
  }

  let success = 0;
  let fail = 0;

  // 2개씩 병렬 처리 (순차보다 ~2배 빠름, 서버 부하 제한)
  const CHUNK_SIZE = 2;
  for (let i = 0; i < targets.length; i += CHUNK_SIZE) {
    const chunk = targets.slice(i, i + CHUNK_SIZE);
    const results = await Promise.allSettled(
      chunk.map((idx) => _aiTranslateSingle(idx))
    );
    // _aiTranslateSingle은 실패를 예외가 아니라 false로 알린다 — 값으로 센다(B-018)
    for (const r of results) {
      if (r.status === "fulfilled" && r.value === true) success++;
      else fail++;
    }
    // 진행 바 갱신
    const done = success + fail;
    if (typeof showEditorProgress === "function") {
      showEditorProgress(
        "trans", true,
        `AI 번역 ${done}/${targets.length} 문장 완료`,
        done, targets.length
      );
    }
    if (allBtn) allBtn.textContent = `번역 중... (${done}/${targets.length})`;
  }

  if (typeof showEditorProgress === "function") {
    showEditorProgress("trans", false);
  }
  if (allBtn) { allBtn.disabled = false; allBtn.textContent = "전체 AI 번역"; }
  showToast(`AI 번역 완료: 성공 ${success}건, 실패 ${fail}건`, fail ? 'warning' : 'success');
}


/* ──────────────────────────
   전체 저장
   ────────────────────────── */

async function _saveAllTranslations() {
  if (!interpState.interpId || !viewerState.pageNum) {
    showToast("해석 저장소가 선택되어야 합니다.", 'warning');
    return;
  }

  const statusEl = document.getElementById("trans-save-status");
  if (statusEl) statusEl.textContent = "저장 중...";

  // 텍스트 영역에서 수정된 값 반영
  document.querySelectorAll(".trans-card-textarea").forEach((ta) => {
    const trId = ta.dataset.trId;
    const tr = transState.translations.find((t) => t.id === trId);
    if (tr) tr.translation = ta.value.trim();
  });

  // 각 번역을 개별 PUT으로 업데이트
  let success = 0;
  for (const tr of transState.translations) {
    try {
      const res = await fetch(
        `/api/interpretations/${interpState.interpId}/pages/${viewerState.pageNum}/translation/${tr.id}${interpPartQuery()}`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            translation: tr.translation,
            status: tr.status,
          }),
        }
      );
      if (res.ok) success++;
    } catch {
      // 개별 실패는 무시
    }
  }

  transState.isDirty = false;
  if (statusEl) {
    statusEl.textContent = `${success}건 저장 완료`;
    setTimeout(() => { statusEl.textContent = ""; }, 2000);
  }
}


/* ──────────────────────────────────
   전체 리셋: 현재 페이지의 모든 번역 삭제
   ────────────────────────────────── */

/**
 * 현재 페이지의 모든 번역을 삭제한다.
 *
 * 왜 이렇게 하는가: 페이지 단위로 번역을 처음부터 다시 하고 싶을 때,
 *   개별 삭제를 반복하는 대신 한 번에 모두 삭제할 수 있다.
 *   삭제 전 confirm()으로 사용자 확인을 받아 실수를 방지한다.
 */
async function _resetAllTranslations() {
  if (!interpState.interpId || !viewerState.pageNum) {
    showToast("해석 저장소와 페이지가 선택되어야 합니다.", 'warning');
    return;
  }

  if (transState.translations.length === 0) {
    showToast("삭제할 번역이 없습니다.", 'warning');
    return;
  }

  if (!confirm(
    `현재 페이지의 번역 ${transState.translations.length}건을 모두 삭제합니다.\n이 작업은 되돌릴 수 없습니다. 계속하시겠습니까?`
  )) return;

  let success = 0;
  let fail = 0;

  // 번역 ID 목록을 미리 복사 (삭제 중 배열 변경 방지)
  const ids = transState.translations.map(t => t.id);

  for (const trId of ids) {
    try {
      const res = await fetch(
        `/api/interpretations/${interpState.interpId}/pages/${viewerState.pageNum}/translation/${trId}${interpPartQuery()}`,
        { method: "DELETE" }
      );
      if (res.ok || res.status === 204) {
        success++;
      } else {
        fail++;
      }
    } catch {
      fail++;
    }
  }

  // 로컬 상태 초기화
  transState.translations = [];
  transState.isDirty = false;
  _renderTransCards();
  _renderTransStatusSummary();

  if (fail > 0) {
    showToast(`번역 리셋 완료: 성공 ${success}건, 실패 ${fail}건`, 'error');
  }
}


/* ────────────────────────────────────
   참조 사전 매칭 (Reference Dictionary)
   ──────────────────────────────────── */

/**
 * 참조 사전 상태.
 */
const refDictState = {
  enabled: false,       // 참조 사전 사용 토글
  matches: [],          // 매칭 결과
  selectedHeadwords: new Set(), // 사용자가 선택한 headword
};


/**
 * 번역에 자동으로 실리는 용어 풀이를 한 줄로 알린다(D-169).
 *
 * 왜: 이 단위의 주석 사전과 같은 문헌 다른 기사에서 확정한 일반 풀이는 서버가 스스로 싣는다.
 * 화면에 아무 표시가 없으면 《적용을 안 눌렀다》고 여겨 참조 사전을 다시 누르고 번역을 다시 돌린다.
 * 서버의 번역 라우트에 dry_run으로 물어 같은 규칙으로 센다 — 모델은 부르지 않는다.
 * 입력·출력: 없음(#trans-terms-note를 채운다). 실패하면 줄을 비운다.
 */
async function _loadTransTermsNote() {
  const note = document.getElementById("trans-terms-note");
  if (!note) return;
  note.textContent = "";
  note.title = "";
  if (!interpState?.interpId || !transState.blockId || !transState.originalText) return;
  const asked = transState.blockId;
  try {
    const res = await fetch("/api/llm/translation", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text: transState.originalText,
        interp_id: interpState.interpId,
        part_id: viewerState.partId || "main",
        page: viewerState.pageNum,
        block_id: _transApiBlockId(),
        dry_run: true,
      }),
    });
    if (!res.ok || transState.blockId !== asked) return; // 그사이 다른 기사로 옮겼으면 버린다
    const t = (await res.json()).terms || {};
    note.textContent = _transTermsText(t);
    const names = (rows) => (rows || []).map((r) => r.headword).join(" · ");
    note.title = [
      t.confirmed?.length ? `이 기사(확정): ${names(t.confirmed)}` : "",
      t.drafts?.length ? `이 기사(검토 전): ${names(t.drafts)}` : "",
      t.shared?.length ? `다른 기사의 일반 풀이: ${names(t.shared)}` : "",
    ].filter(Boolean).join("\n");
  } catch {
    /* 알림 한 줄이라 못 불러와도 번역은 된다 */
  }
}

/** 실리는 풀이의 수를 한 문장으로. 입력: {confirmed, drafts, shared}. 출력: 문장(없으면 그렇다고 말한다). */
function _transTermsText(t) {
  const own = (t.confirmed || []).length;
  const drafts = (t.drafts || []).length;
  const shared = (t.shared || []).length;
  if (!own && !drafts && !shared) return "자동으로 실리는 주석 사전이 없습니다";
  const parts = [];
  if (own) parts.push(`이 기사의 주석 사전 ${own}개`);
  if (drafts) parts.push(`검토 전 ${drafts}개(참고)`);
  if (shared) parts.push(`다른 기사에서 확정한 일반 풀이 ${shared}개`);
  return `AI 번역에 자동으로 실립니다 — ${parts.join(" · ")}`;
}


function initRefDictUI() {
  /* 참조 사전 UI 초기화. initTranslationEditor() 이후 호출. */
  const toggleBtn = document.getElementById("trans-refdict-toggle");
  if (toggleBtn) toggleBtn.addEventListener("click", _toggleRefDict);

  const applyBtn = document.getElementById("trans-refdict-apply-btn");
  if (applyBtn) applyBtn.addEventListener("click", _applyRefDictSelection);

  const selectAllBtn = document.getElementById("trans-refdict-select-all-btn");
  if (selectAllBtn) selectAllBtn.addEventListener("click", _selectAllRefDict);

  const manageDictsBtn = document.getElementById("trans-refdict-manage-btn");
  if (manageDictsBtn) manageDictsBtn.addEventListener("click", _showRefDictManager);
}


function _toggleRefDict() {
  refDictState.enabled = !refDictState.enabled;
  const btn = document.getElementById("trans-refdict-toggle");
  if (btn) {
    btn.textContent = refDictState.enabled ? "참조 사전 OFF" : "참조 사전 ON";
    btn.classList.toggle("active", refDictState.enabled);
  }

  const panel = document.getElementById("trans-refdict-panel");
  if (panel) panel.style.display = refDictState.enabled ? "" : "none";

  if (refDictState.enabled && transState.blockId) {
    _loadRefDictMatches();
  }
}


async function _loadRefDictMatches() {
  /* 현재 블록의 원문에서 참조 사전 매칭을 수행한다. */
  const is = typeof interpState !== "undefined" ? interpState : null;
  if (!is || !is.interpId) return;

  const blocks = [{ block_id: _transApiBlockId(), text: transState.originalText }];
  if (!blocks[0].text) return;

  try {
    const resp = await fetch(`/api/interpretations/${is.interpId}/reference-dicts/match`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ blocks }),
    });

    if (!resp.ok) return;

    const data = await resp.json();
    refDictState.matches = data.matches || [];
    // 기본적으로 전체 선택
    refDictState.selectedHeadwords = new Set(
      refDictState.matches.map(m => `${m.headword}|${m.source_dict}`)
    );
    _renderRefDictMatches();
  } catch (e) {
    console.error("참조 사전 매칭 실패:", e);
  }
}


/**
 * HTML 특수문자를 이스케이프한다.
 *
 * 왜 이렇게 하는가:
 *   참조 사전의 표제어·뜻풀이·출처는 외부에서 가져온 사전 데이터라
 *   <나 &가 섞여 있을 수 있다. innerHTML에 날것으로 넣으면 그 부분이
 *   태그로 해석되어 목록이 깨지거나, 최악의 경우 스크립트가 실행된다.
 *   따옴표까지 바꾸는 이유는 이 값이 data-key="…" 《속성 안》에도 들어가기
 *   때문이다 — 따옴표 하나면 속성을 빠져나갈 수 있다.
 *
 * 입력: str — 임의의 문자열(null/undefined 허용)
 * 출력: 본문·속성 어디에 넣어도 안전한 문자열
 */
function _transEscHtml(str) {
  return String(str == null ? "" : str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}


function _renderRefDictMatches() {
  /* 매칭 결과를 리스트로 표시한다. */
  const container = document.getElementById("trans-refdict-list");
  if (!container) return;

  if (refDictState.matches.length === 0) {
    container.innerHTML = '<div class="placeholder">매칭된 항목이 없습니다.</div>';
    return;
  }

  container.innerHTML = "";
  for (const m of refDictState.matches) {
    const key = `${m.headword}|${m.source_dict}`;
    const checked = refDictState.selectedHeadwords.has(key) ? "checked" : "";
    const reading = m.headword_reading ? ` (${m.headword_reading})` : "";
    const meaning = m.dictionary_meaning || "";
    const source = m.source_document || m.source_dict || "";

    const item = document.createElement("label");
    item.className = "trans-refdict-item";
    item.innerHTML = `
      <input type="checkbox" data-key="${_transEscHtml(key)}" ${checked}>
      <span class="trans-refdict-hw">${_transEscHtml(m.headword)}${_transEscHtml(reading)}</span>
      <span class="trans-refdict-type">[${_transEscHtml(m.type || "")}]</span>
      <span class="trans-refdict-meaning">${_transEscHtml(Array.from(meaning).slice(0, 60).join(""))}${Array.from(meaning).length > 60 ? "…" : ""}</span>
      <span class="trans-refdict-source">${_transEscHtml(source)}</span>
    `;

    const checkbox = item.querySelector("input");
    checkbox.addEventListener("change", () => {
      if (checkbox.checked) {
        refDictState.selectedHeadwords.add(key);
      } else {
        refDictState.selectedHeadwords.delete(key);
      }
    });

    container.appendChild(item);
  }
}


function _selectAllRefDict() {
  const allSelected = refDictState.selectedHeadwords.size === refDictState.matches.length;
  if (allSelected) {
    refDictState.selectedHeadwords.clear();
  } else {
    for (const m of refDictState.matches) {
      refDictState.selectedHeadwords.add(`${m.headword}|${m.source_dict}`);
    }
  }
  _renderRefDictMatches();
}


function _applyRefDictSelection() {
  /* 선택된 매칭 항목을 번역 참고 텍스트로 생성하여 다음 AI 번역에 반영. */
  const selected = refDictState.matches.filter(m =>
    refDictState.selectedHeadwords.has(`${m.headword}|${m.source_dict}`)
  );

  if (selected.length === 0) {
    showToast("선택된 항목이 없습니다.", 'warning');
    return;
  }

  // 참고 텍스트 생성 (서버의 format_for_translation_context와 동일한 형식)
  let lines = ["[참고 사전]"];
  for (const m of selected) {
    let line = `- ${m.headword}`;
    if (m.headword_reading) line += `(${m.headword_reading})`;
    if (m.type) line += ` [${m.type}]`;
    line += `: ${m.dictionary_meaning || ""}`;
    if (m.contextual_meaning) line += ` / 문맥: ${m.contextual_meaning}`;
    lines.push(line);
  }

  // transState에 참조 사전 컨텍스트 저장 — _aiTranslateSingle이 reference_context로 보낸다
  transState._refDictContext = lines.join("\n");

  const statusEl = document.getElementById("trans-save-status");
  if (statusEl) {
    statusEl.textContent = `참조 사전 ${selected.length}개 항목 적용`;
    setTimeout(() => { statusEl.textContent = ""; }, 2000);
  }
}


async function _showRefDictManager() {
  /* 참조 사전 관리 다이얼로그: 목록 조회 + 등록 + 삭제. */
  const is = typeof interpState !== "undefined" ? interpState : null;
  if (!is || !is.interpId) return;

  try {
    const resp = await fetch(`/api/interpretations/${is.interpId}/reference-dicts`);
    if (!resp.ok) return;
    const data = await resp.json();
    const dicts = data.reference_dicts || [];

    let msg = "등록된 참조 사전:\n";
    if (dicts.length === 0) {
      msg += "(없음)\n";
    } else {
      for (const d of dicts) {
        msg += `  - ${d.filename} (${d.source_document_title}, ${d.total_entries}개 항목)\n`;
      }
    }
    msg += "\n새 사전을 등록하려면 '등록'을, 기존 사전을 삭제하려면 '삭제'를 입력하세요.\n(취소하려면 빈칸)";

    const action = prompt(msg);
    if (!action) return;

    if (action === "등록") {
      // 파일 선택으로 등록
      const input = document.createElement("input");
      input.type = "file";
      input.accept = ".json";
      input.addEventListener("change", async (e) => {
        const file = e.target.files[0];
        if (!file) return;
        const text = await file.text();
        const dictData = JSON.parse(text);

        const regResp = await fetch(`/api/interpretations/${is.interpId}/reference-dicts`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ dictionary_data: dictData }),
        });
        if (regResp.ok) {
          const result = await regResp.json();
          showToast(`참조 사전 등록 완료: ${result.filename}`, 'success');
        }
      });
      input.click();
    } else if (action === "삭제") {
      const filename = prompt("삭제할 파일명:");
      if (!filename) return;

      const delResp = await fetch(`/api/interpretations/${is.interpId}/reference-dicts/${filename}`, {
        method: "DELETE",
      });
      if (delResp.ok || delResp.status === 204) {
        showToast("참조 사전 삭제 완료", 'success');
      }
    }
  } catch (e) {
    console.error("참조 사전 관리 실패:", e);
  }
}
