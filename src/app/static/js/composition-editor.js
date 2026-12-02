/**
 * 편성 에디터 — 글 경계를 정한다 (D-092 경계 목록 · D-097 원본 저장소의 것 · D-122 ①②③).
 *
 * 기능:
 *   ① 이 책의 신호(규약) 찾기·말로 넣기·더 묻기(LLM 표지·목차·구조·판정 모델)
 *   ② 규칙 고르기(미리 보기)
 *   고르는 중(옛 ③, D-168) — 규칙 제안·목차·LLM·지금 경계를 「경계 목록」 자리에 펼쳐 체크하고 「저장」 하나로 저장
 *   + 단위 목록·쪼개기(원본은 남기고 한 단 깊은 조각 경계를 넣는다)·애매한 후보 2차 판정(D-137)
 *
 * 의존성:
 *   - sidebar-tree.js (viewerState)
 *   - interpretation.js (interpState — 편성에는 필요 없다, 편집기 다섯이 쓴다)
 *
 * 왜 이렇게 하는가:
 *   교정은 LayoutBlock(물리적 영역) 기반이지만 표점·현토·번역은 단위(글) 기반이다. 단위는
 *   경계 목록에서 만든 읽기 보기이고(D-092), 경계는 쪽·열을 넘어 글자 자리에 선다.
 *   (옛 《LayoutBlock 1:1 자동 편성·합치기》는 D-116에서 없어졌다.)
 */

/* ──────────────────────────
   상태 객체
   ────────────────────────── */

const compState = {
  active: false, // 편성 모드 활성화 여부
  currentBoundaries: [], // 지금 저장돼 있는 경계 — 편성 탭의 기본 화면
  // _page: 이 블록이 소속된 페이지 번호 (크로스 페이지 지원용)
  units: [], // 이미 생성된 단위 목록
  selectedTbId: null, // 쪼개기를 위해 선택된 단위 ID
  selectedTb: null, // 쪼개기를 위해 선택된 단위 객체
};

/* ──────────────────────────
   초기화
   ────────────────────────── */

/**
 * 편성 에디터를 초기화한다.
 * DOMContentLoaded에서 workspace.js가 호출한다.
 */
// eslint-disable-next-line no-unused-vars
function initCompositionEditor() {
  _bindStepFolding();
  _bindCompEvents();
}

/**
 * 이벤트 바인딩.
 */
function _bindCompEvents() {
  const splitBtn = document.getElementById("comp-split-btn");
  const splitCancelBtn = document.getElementById("comp-split-cancel-btn");
  const splitTextarea = document.getElementById("comp-split-textarea");

  const splitExecBtn = document.getElementById("comp-split-exec-btn");

  // 패널의 「쪼개기」는 고른 기사의 쪼개기 창을 연다 — 실행은 창 안의 단추가 한다(창이 닫혀 있으면 나눌 글이 없다)
  if (splitBtn)
    splitBtn.addEventListener("click", () => {
      if (compState.selectedTb) _selectUnit(compState.selectedTb);
      else showToast("사이드바 「내용」이나 아래 목록에서 기사를 먼저 고르세요.", "warning");
    });
  if (splitExecBtn) splitExecBtn.addEventListener("click", _executeSplit);
  if (splitCancelBtn) splitCancelBtn.addEventListener("click", _cancelSplit);
  const splitClose = document.getElementById("comp-split-close");
  if (splitClose) splitClose.addEventListener("click", _cancelSplit);
  const splitOverlay = document.getElementById("comp-split-overlay");
  if (splitOverlay)
    splitOverlay.addEventListener("click", (ev) => {
      if (ev.target === splitOverlay) _cancelSplit(); // 겉막을 누르면 닫는다
    });
  // 편성 흐름 ①② (D-122) — 단추는 「말로 넣기」·「더 묻기」·「후보 보기」 셋이고, 저장은 목록의 「저장」이다(D-168)
  const sayBtn = document.getElementById("comp-say-btn");
  if (sayBtn) sayBtn.addEventListener("click", _rulesFromWords);
  const sayBox = document.getElementById("comp-llm-say");
  if (sayBox)
    sayBox.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) _rulesFromWords();
    });
  const sigRefresh = document.getElementById("comp-signals-refresh");
  if (sigRefresh) sigRefresh.addEventListener("click", () => _startFlow(true));
  const sigPropose = document.getElementById("comp-signals-propose-btn");
  if (sigPropose)
    sigPropose.addEventListener("click", async () => {
      await _proposeBoundaries();
      // 후보는 위쪽 「경계 목록」 자리에 펼쳐진다 — 거기를 보인다
      document.getElementById("comp-list")?.scrollIntoView({ block: "start" });
    });
  // 저장·취소는 목록 위 막대 하나다(D-168) — 옛 ③의 「적용」 단추가 이리로 왔다
  const proposeApply = document.getElementById("comp-list-save");
  if (proposeApply) proposeApply.addEventListener("click", _applyProposals);
  const proposeCancel = document.getElementById("comp-list-cancel");
  if (proposeCancel) proposeCancel.addEventListener("click", _exitReview);
  // ②의 칸이 바뀌면 펼친 후보는 낡는다 — 「저장」을 막고 「후보 보기」를 가리킨다
  const sigBox = document.getElementById("comp-signals");
  if (sigBox) {
    sigBox.addEventListener("change", _refreshApplyState);
    sigBox.addEventListener("input", _refreshApplyState);
  }
  const checkAll = document.getElementById("comp-check-all");
  if (checkAll) checkAll.addEventListener("change", () => _checkVisible(checkAll.checked));
  _bindRowTools();
  // 도구 markup의 원본 — 목록을 다시 쓰다 도구가 지워졌을 때 여기서 다시 만든다(2026-09-11 버그)
  const holder0 = document.getElementById("comp-batch-holder");
  if (holder0) proposeState.toolsHtml = holder0.innerHTML;
  // LLM 진입점 — 「말로 넣기」와 「더 묻기」 창. 창에서 무엇을 물을지 고른다
  const llmBtn = document.getElementById("comp-llm-btn");
  if (llmBtn) llmBtn.addEventListener("click", _openLlmModal);
  // 「LLM에게 맡기기」 칸 (2026-12-02) — 같은 두 길을 목록 바로 아래에서
  const slot = document.getElementById("comp-llm-slot");
  if (slot) slot.addEventListener("toggle", () => slot.open && _openLlmSlot());
  const slotRules = document.getElementById("comp-llm-slot-rules");
  if (slotRules) slotRules.addEventListener("click", () => _runLlmSlot("rules"));
  const slotSplit = document.getElementById("comp-llm-slot-split");
  if (slotSplit) slotSplit.addEventListener("click", () => _runLlmSlot("split"));
  const llmRun = document.getElementById("comp-llm-run");
  if (llmRun) llmRun.addEventListener("click", _runLlmModal);
  for (const id of ["comp-llm-close", "comp-llm-cancel"]) {
    const el = document.getElementById(id);
    if (el) el.addEventListener("click", _closeLlmModal);
  }
  const optStructInit = document.getElementById("comp-llm-opt-structure");
  if (optStructInit) optStructInit.addEventListener("change", _updateLlmStructureNote);
  const llmScope = document.getElementById("comp-llm-scope");
  if (llmScope) llmScope.addEventListener("change", _updateLlmScopeNote);
  const llmOverlay = document.getElementById("comp-llm-overlay");
  if (llmOverlay)
    llmOverlay.addEventListener("click", (ev) => {
      if (ev.target === llmOverlay) _closeLlmModal();
    });
  const addBtn = document.getElementById("comp-signals-add-btn");
  const addInput = document.getElementById("comp-signals-add-word");
  if (addBtn) addBtn.addEventListener("click", _addManualWord);
  if (addInput)
    addInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") _addManualWord();
    });
  const curRefresh = document.getElementById("comp-current-refresh");
  if (curRefresh) curRefresh.addEventListener("click", _renderCurrentBoundaries);
  // 사이드바에서 고른 것을 여기서도 표시한다 — 양쪽이 어긋나 보이면 안 된다
  document.addEventListener("unit-selected", (ev) => {
    const list = document.getElementById("comp-current-list");
    if (list)
      list.querySelectorAll(".comp-cur-row").forEach((el) => {
        el.classList.toggle("is-selected", el.dataset.unitId === ev.detail.id);
      });
  });
  // textarea 입력 시 쪼개기 미리보기 업데이트
  if (splitTextarea)
    splitTextarea.addEventListener("input", _updateSplitPreview);

}

/* ──────────────────────────
   모드 활성화 / 비활성화
   ────────────────────────── */

/**
 * 편성 모드를 활성화한다.
 */
// eslint-disable-next-line no-unused-vars
function activateCompositionMode() {
  compState.active = true;
  // 《줄 찍어 경계 넣기》 — 사이드바 「내용」의 같은 폼을 편성 탭 위쪽에도 단다(contents-tree.js)
  if (typeof mountBoundaryInsertBox === "function") {
    mountBoundaryInsertBox(document.getElementById("comp-insert-host"));
  }
  _loadCompositionData(); // 끝에서 _startFlow()를 부른다 — 「경계 제안」 단추는 없다(D-122)
}

/**
 * 편성 모드를 비활성화한다.
 */
// eslint-disable-next-line no-unused-vars
function deactivateCompositionMode() {
  compState.active = false;
  // 편성 탭에서 켠 《찍기》는 탭을 떠나면 끈다 — 켜 둔 채면 다른 탭에서 PDF를 눌러도 경계 자리를 찾는다
  const host = document.getElementById("comp-insert-host");
  if (typeof contentsState !== "undefined" && host && contentsState.pickForm && host.contains(contentsState.pickForm)) {
    _setPickMode(contentsState.pickForm, false);
    contentsState.compInsertOpen = false;
  }
}

// 다른 길(사이드바·편성 탭의 「경계 넣기」)로 경계가 바뀌면 편성 목록과 《지금 경계》를 다시 읽는다
document.addEventListener("boundaries-changed", () => {
  if (!compState.active) return;
  compState.currentBoundariesTag = null;
  // 고르는 중이면 펼친 후보는 낡은 것이 된다 — 저장은 서버가 거절(409)하므로 미리 알린다
  if (proposeState.review && !proposeState.busy) {
    proposeState.stale = true;
    _refreshApplyState();
  }
  _loadCompositionData();
});

/* ──────────────────────────
   페이지 범위 결정
   ────────────────────────── */

/* ──────────────────────────
   데이터 로드
   ────────────────────────── */

/**
 * 이 권의 단위(편성 경계로 만든 읽기 보기)를 원본 저장소의 경계 색인에서 읽어 목록에 그린다.
 *
 * 단위는 원본 저장소의 것이다(D-097) — 사이드바 「내용」 트리와 같은 곳(`/boundaries?include_text=1`)을
 * 본다. 옛 판의 《위: 교정된 LayoutBlock 텍스트 / 아래: 단위, 페이지 범위 합치기》는 D-092에서 단위를
 * 저장하지 않고 경계로 만들게 되며 없어졌다.
 */
async function _loadCompositionData() {
  // 편성이 바뀌면 사이드바 「내용」 트리도 따라간다 (D-085)
  if (typeof refreshContentsTree === "function") refreshContentsTree();
  const { docId, partId, pageNum } = viewerState;
  if (!docId || !partId || !pageNum) return;

  // 단위는 **원본 저장소**의 것이다(D-097). 이 패널만 해석 저장소에 묻고 있어서, 해석 저장소를
  // 고르지 않으면 조회조차 하지 않았고 목록이 늘 비어 「쪼개기」가 영영 꺼져 있었다
  // (浩齋65 실측 2026-09-08: 원본에 단위 581개가 있는데 화면은 《아직 단위가 없습니다》).
  // 사이드바 「내용」 트리와 같은 곳을 본다.
  compState.units = [];
  try {
    const url =
      `/api/documents/${encodeURIComponent(docId)}/boundaries` +
      `?part_id=${encodeURIComponent(viewerState.partId || "")}&include_text=1`;
    const res = await fetch(url);
    const data = res.ok ? await res.json() : null;
    for (const row of (data && data.boundaries) || []) {
      if (row.unit_status === "deprecated" || row.unit_status === "archived") continue;
      // 경계 색인의 평평한 칸을 카드가 기대하는 모양으로 옮긴다.
      // 번호는 서버의 sequence_index(권 안의 차례, 0부터) 하나로 센다 — 사이드바 트리와
      // 표점·현토·번역·주석·인용 편집기가 모두 그것을 《#N》으로 쓴다. 전에는 여기만
      // 색인의 order+1(1부터)을 써서 같은 단위가 트리 #267, 「단위 손보기」 #268로 갈렸다
      // (lecture_2026 愛蓮説, 2026-09-30). order는 정렬용이지 이름표가 아니다.
      compState.units.push({
        id: row.id,
        sequence_index: row.sequence_index != null ? row.sequence_index : row.order,
        original_text: row.original_text || "",
        source_refs: row.source_refs || [],
        status: row.unit_status || row.status || "draft",
        metadata: { level: row.level, role: row.role, title: row.title },
      });
    }
  } catch (e) {
    console.error("단위 목록을 읽지 못했습니다", e);
  }

  if (typeof compListLoad === "function") compListLoad(false); // 새 「경계 목록」(D-167)
  _renderCurrentBoundaries();
  // 편성 흐름은 스스로 시작한다 — 다른 문헌·권으로 바뀌었으면 다시 센다(같으면 아무 일도 없다)
  if (compState.active) _startFlow();
}

/**
 * 저장 상태 표시.
 */
function _updateCompStatus(text, isError) {
  const el = document.getElementById("comp-save-status");
  if (el) {
    el.textContent = text;
    el.style.color = isError
      ? "var(--accent-error, #ef4444)"
      : "var(--accent-green, #22c55e)";
  }
}

/* ──────────────────────────
   편성 액션: 쪼개기
   ────────────────────────── */

/**
 * 단위를 선택하고 쪼개기 편집기를 연다.
 *
 * 왜 이렇게 하는가:
 *   경계가 성기게 잡혀 한 단위에 글이 여럿 든 경우,
 *   연구자가 수동으로 단락별로 나눌 수 있어야 한다.
 *   단위 카드를 클릭하면 쪼개기 편집기가 열리고,
 *   텍스트 중간에 === 구분선을 넣어 쪼갤 위치를 지정한다.
 *
 * 입력: tb — 단위 객체 ({id, original_text, source_refs, ...})
 */
function _selectUnit(tb) {
  compState.selectedTbId = tb.id;
  compState.selectedTb = tb;
  // 쪼개기는 가운데 모달로 뜬다 — 패널 맨 밑으로 내려가면 긴 본문을 다루기 어렵다(사용자 요청)
  const editor = document.getElementById("comp-split-overlay");
  const textarea = document.getElementById("comp-split-textarea");
  const splitBtn = document.getElementById("comp-split-btn");

  if (editor) editor.style.display = "flex";
  const info = document.getElementById("comp-split-info");
  if (info) {
    const title = tb.metadata?.title || "";
    info.textContent = `#${tb.sequence_index}${title ? " · " + title : ""} · ${Number(tb.metadata?.level) || 2}단 · ${Array.from(tb.original_text || "").length.toLocaleString()}자`;
  }
  if (textarea) {
    textarea.value = tb.original_text || "";
    textarea.focus();
  }
  if (splitBtn) splitBtn.disabled = false;

  _updateSplitPreview();
}

/**
 * 쪼개기 편집기를 닫고 선택을 해제한다.
 */
function _cancelSplit() {
  compState.selectedTbId = null;
  compState.selectedTb = null;

  const editor = document.getElementById("comp-split-overlay");
  const textarea = document.getElementById("comp-split-textarea");
  const splitBtn = document.getElementById("comp-split-btn");
  const preview = document.getElementById("comp-split-preview");

  if (editor) editor.style.display = "none";
  if (textarea) textarea.value = "";
  if (splitBtn) splitBtn.disabled = true;
  if (preview) preview.textContent = "";
}

/**
 * 쪼개기 미리보기를 업데이트한다.
 *
 * 왜 이렇게 하는가:
 *   === 구분선으로 텍스트를 나눴을 때 몇 조각이 되는지
 *   실시간으로 보여주어 연구자가 확인할 수 있게 한다.
 */
function _updateSplitPreview() {
  const textarea = document.getElementById("comp-split-textarea");
  const preview = document.getElementById("comp-split-preview");
  if (!textarea || !preview) return;

  const pieces = _parseSplitPieces(textarea.value);
  const nonEmpty = pieces.filter((p) => p.trim().length > 0);

  if (nonEmpty.length <= 1) {
    preview.textContent = "구분선(===)을 넣으면 여러 문단으로 나뉩니다.";
    preview.style.color = "var(--text-muted)";
  } else {
    // 첫 조각은 원래 기사의 자리에 남는다 — 새로 서는 경계는 둘째 조각부터다
    preview.textContent = `→ 이 단위 안이 ${nonEmpty.length}개로 나뉩니다 (한 단 깊은 경계 ${nonEmpty.length - 1}개가 들어갑니다).`;
    preview.style.color = "var(--accent-primary, #3b82f6)";
  }
}

/**
 * 텍스트를 === 구분선으로 나눈다.
 *
 * 파싱 규칙:
 *   - ===만 있는 줄을 기준으로 split
 *   - 각 조각의 앞뒤 공백은 trim
 *
 * 입력: text — 전체 텍스트
 * 출력: 문자열 배열 (쪼개진 조각들)
 */
function _parseSplitPieces(text) {
  return text
    .split(/\n\s*===\s*\n|^===\s*\n|\n\s*===$/gm)
    .map((piece) => piece.trim());
}

/**
 * 쪼개기를 실행한다.
 *
 * 처리 순서:
 *   1. 텍스트를 === 구분선으로 파싱하고 빈 조각을 버린다
 *   2. 서버(composition/split)가 조각 글로 자리를 찾아 둘째 조각부터 경계를 넣는다
 *   3. 원본 단위는 첫 조각으로 남고(id 그대로, deprecated 아님) 새 경계는 원본보다 한 단 깊은
 *      《조각》이다 — 기사가 쪼개지지 않는다(composition.py, v1.3.0까지는 나란한 기사였다)
 *   4. 데이터 새로고침
 */
async function _executeSplit() {
  if (!compState.selectedTb || !compState.selectedTbId) {
    showToast("나눌 단위를 먼저 선택하세요.", 'warning');
    return;
  }
  if (!viewerState.docId || !viewerState.partId) {
    showToast("사이드바에서 문헌과 권을 먼저 고르세요.", "warning");
    return;
  }

  const textarea = document.getElementById("comp-split-textarea");
  if (!textarea) return;

  const pieces = _parseSplitPieces(textarea.value);
  const nonEmpty = pieces.filter((p) => p.trim().length > 0);

  if (nonEmpty.length <= 1) {
    showToast(
      "=== 구분선을 넣어 2개 이상으로 나눠야 합니다.\n\n예시:\n첫 번째 텍스트\n===\n두 번째 텍스트",
      'warning',
    );
    return;
  }

  _updateCompStatus(`쪼개는 중... (${nonEmpty.length}개)`, false);

  try {
    const res = await fetch(
      `/api/documents/${encodeURIComponent(viewerState.docId)}/composition/split`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          original_unit_id: compState.selectedTbId,
          pieces: nonEmpty,
          part_id: viewerState.partId,
        }),
      },
    );

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(
        err.error || err.detail || `쪼개기 실패: HTTP ${res.status}`,
      );
    }
    // 207 = 조각 일부를 못 찾았다. res.ok가 참이라 전에는 오류를 버리고 《완료》를 띄웠다.
    // 첫 조각은 원래 단위가 그대로 이어 가므로 새로 서는 경계는 created_count개다(조각 수 − 1).
    const out = await res.json().catch(() => ({}));
    const made = Number(out.created_count ?? 0);
    if (res.status === 207 || (out.errors && out.errors.length)) {
      showToast(
        `쪼개기 일부 실패 — 경계 ${made}개만 넣었습니다:\n${(out.errors || []).join("\n")}`,
        "warning",
      );
    }
    _updateCompStatus(`쪼개기: 새 경계 ${made}개`, false);
  } catch (e) {
    showToast(`쪼개기 실패:\n${e.message}`, 'error');
    _updateCompStatus("쪼개기 실패", true);
    return;
  }

  // 쪼개기 편집기 닫기
  _cancelSplit();

  // 데이터 새로고침
  await _loadCompositionData();
}


/* ──────────────────────────
   경계 제안 (D-088)
   권 전체 확정본에서 글 단위 경계 후보를 받아 보이고, 승인한 것만 단위으로.
   합치기·쪼개기를 블록 단위로 반복하는 대신 《어디서 글이 바뀌는가》만 정한다.
   ────────────────────────── */

/* ──────────────────────────
   이 책의 신호 (D-116) — 전문에서 센 규약 후보. 고른 것이 규칙이 된다
   ────────────────────────── */

const signalState = {
  data: null, // /segmentation/signals 응답
  docId: null, // 어느 문헌·권의 신호인가 — 다른 문헌으로 바꾼 뒤 옛 설정을 저장하면 안 된다
  partId: null,
  seq: 0, // 요청 세대. 늦게 끝난 옛 요청이 새 상태를 덮지 않게
  checked: new Set(), // 켜진 신호 id
  manual: [], // 사람이 더한 어휘 행 [{id, toggle, label}]
  // 초안 규칙 전체 — 화면 칸에 없는 값(min_confidence·furniture 등)의 바탕. 처음엔 저장본(없으면 권고),
  // 「말로 넣기」가 돌려준 규칙으로 바뀐다. 저장본을 바탕으로 쓰면 말로 바꾼 값이 사라진다(Codex 지적)
  draft: null,
  touched: false, // 권고에서 하나라도 바꿨는가 → origin "manual"
};

/** 신호 상태가 지금 고른 문헌·권의 것인가. */
function _signalsCurrent() {
  return !!signalState.data && signalState.docId === viewerState.docId && signalState.partId === viewerState.partId;
}

// 신호 id → 사람 말. 서버(core.rule_induction.SIGNAL_LABELS)와 같은 말을 쓴다
const _SIGNAL_LABELS = {
  date: "날짜가 행 첫머리에", mark: "○ 권점 + 날짜", volume: "卷頭 (卷之一 …)",
  indent_alone: "내려쓰기만으로 경계",
  short_line: "짧은 행", after_short: "행갈음 뒤의 행", indent: "내려쓰기",
};
function _signalLabel(id) {
  if (id === "toc") return "목차";
  if (_SIGNAL_LABELS[id]) return _SIGNAL_LABELS[id];
  const i = id.indexOf(":");
  if (i < 0) return id;
  const pos = id.slice(0, i);
  const v = id.slice(i + 1);
  if (pos === "tail") return `행 끝 「${v}」`;
  if (pos === "head") return `행 첫머리 「${v}」`;
  if (pos === "sym") return `기호 「${v}」`;
  if (pos === "after") return `기호 뒤 「${v}」`;
  return id;
}

// 규칙의 《목록 칸》들 — 행의 toggle이 이 중 하나면 value가 그 칸에 들어간다(D-119)
const _LIST_TOGGLES = ["title_words", "head_words", "symbols", "head_templates", "tail_templates"];

/**
 * 답 한 줄 (D-117) — 층계가 어디서 멈췄는지. 0단이면 LLM 단추를 내고 《자세히》를 펼친다.
 */
function _renderVerdict() {
  const box = document.getElementById("comp-verdict");
  const text = document.getElementById("comp-verdict-text");
  if (!box || !text) return;
  const d = signalState.data;
  const stage = d?.stage;
  box.classList.remove("is-none", "is-toc");
  if (!stage) {
    text.textContent = "전문을 세지 못했습니다.";
    return;
  }
  const saved = d.saved_rules;
  const hasSaved = !!saved && !!(saved.origin || saved.title_words?.length || saved.head_words?.length || saved.symbols?.length || Object.keys(saved.signals || {}).length);
  text.innerHTML = "";
  const lead = document.createElement("b");
  lead.textContent = "찾은 규약: ";
  text.appendChild(lead);
  text.appendChild(document.createTextNode(stage.summary));
  const tag = document.createElement("span");
  tag.className = "comp-verdict-stage";
  tag.textContent = ` — ${stage.level ? `${stage.level}단 ${stage.name}` : "0단"}` + (hasSaved ? (saved.origin === "manual" ? " · 저장된 설정(손봄)을 따릅니다" : " · 저장된 설정") : " · 권고(아직 저장 안 됨)");
  text.appendChild(tag);
  if (stage.level === 1) box.classList.add("is-toc");
  if (stage.level === 0) box.classList.add("is-none");
  // 규약은 OCR(L2)로도 세지만 후보는 확정본(L4)만 읽는다 — 없으면 후보가 비는 까닭을 여기서 말한다
  box.querySelectorAll(".comp-verdict-warn").forEach((el) => el.remove());
  if (!(d.source || {}).l4_pages) {
    const warn = document.createElement("span");
    warn.className = "comp-verdict-warn";
    warn.textContent = "확정본(L4)이 없어 후보를 만들 수 없습니다 — 레이아웃 탭 오른쪽 《OCR 실행》의 「권 전체 OCR」을 먼저 하세요";
    box.appendChild(warn);
  }
  // 저장된 설정이 이번 권고와 다르면(예: D-116 때 저장한 뒤 층계가 바뀜) 한 번에 권고로 돌아갈 길을 준다
  box.querySelectorAll(".comp-verdict-reset").forEach((el) => el.remove());
  const rec = d.recommended_rules;
  if (hasSaved && rec && (stage.by || []).some((id) => id !== "toc" && !signalState.checked.has(id))) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "text-btn text-btn-sm comp-verdict-reset";
    b.textContent = "권고대로";
    b.title = "저장된 설정을 버리고 이번에 찾은 규약(권고)대로 체크합니다. 「후보 보기」 뒤 「저장」을 눌러야 저장됩니다";
    b.addEventListener("click", () => {
      signalState.checked = new Set();
      signalState.manual = signalState.manual.filter((m) => m.llm);
      for (const r of d.signals) {
        if (r.toggle.startsWith("signals.")) {
          if (rec.signals?.[r.toggle.slice(8)] !== false) signalState.checked.add(r.id);
        } else if (_LIST_TOGGLES.includes(r.toggle) && (rec[r.toggle] || []).includes(r.value)) signalState.checked.add(r.id);
        else if (r.toggle === "indent_alone" && rec.indent_alone) signalState.checked.add(r.id);
      }
      signalState.touched = false;
      _renderSignals();
      tag.textContent = ` — ${stage.level}단 ${stage.name} · 권고대로 체크함(아직 저장 안 됨)`;
      b.remove();
    });
    text.appendChild(b);
  }
}

/**
 * 「더 묻기…」 창 — 편성 탭에서 「말로 넣기」와 함께 모델을 부르는 자리 (D-117·D-122).
 *
 * 왜 창 하나인가: LLM 단추가 셋(구조화 스위치·어휘 뽑기·표지 묻기)이면 《무엇이 모델을 부르는가》가
 * 헷갈린다(사용자 지시 2026-09-07). 창에서 셋 중 고르고 「묻기」 한 번으로 돈다.
 * 목차 항목 구조화는 누를 때 목차를 LLM으로 읽어 이번 후보에 쓰고, 문헌 설정 toc_llm에도 남긴다
 * (서버 auto 라우트가 읽는 값 — 사이드바 「자동 트리」는 규칙만 쓴다). 나머지 둘도 누를 때 한 번 돈다.
 */
function _openLlmModal() {
  if (!viewerState.docId || !viewerState.partId) {
    showToast("사이드바에서 문헌과 권을 먼저 고르세요.", "warning");
    return;
  }
  const overlay = document.getElementById("comp-llm-overlay");
  if (!overlay) return;
  const d = signalState.data;
  const toc = _signalsCurrent() ? d.toc : null;
  const optToc = document.getElementById("comp-llm-opt-toc");
  const note = document.getElementById("comp-llm-opt-toc-note");
  if (optToc) {
    optToc.checked = !!document.getElementById("comp-toc-llm")?.checked;
    optToc.disabled = !toc;
  }
  if (note) note.textContent = toc ? `(목차 ${toc.pages.join(",")}쪽 · ${toc.entries}항목)` : "(이 권에서 목차 쪽을 못 찾아 해당 없음)";
  const optPat = document.getElementById("comp-llm-opt-patterns");
  if (optPat) optPat.checked = !!(d && d.stage && d.stage.level === 0); // 못 찾은 책이면 표지 묻기가 기본
  const optWords = document.getElementById("comp-llm-opt-words");
  if (optWords) optWords.checked = false;
  const optStruct = document.getElementById("comp-llm-opt-structure");
  if (optStruct) optStruct.checked = false;
  const optJudge = document.getElementById("comp-llm-opt-judge");
  if (optJudge) optJudge.checked = false;
  const status = document.getElementById("comp-llm-status");
  if (status) status.textContent = "";
  _updateLlmRefNote();
  overlay.style.display = "";
  _updateLlmScopeNote();
  _updateLlmStructureNote();
  _updateLlmJudgeNote();
}

/** ①의 글(해제·서지 설명 + 아는 것). 세 선택지와 「말로 넣기」가 다 이것을 보낸다. 저장은 목록의 「저장」(reference_text). */
function _llmReferenceText() {
  return (document.getElementById("comp-llm-say")?.value || "").trim();
}

/**
 * 모달의 참고 상태 줄 — ①의 글이 몇 자인지. 입력: 없음. 출력: 없음.
 * 해제는 ①의 칸에 있다(D-122 덧붙임 2026-09-11) — 따로 가던 「해제 칸으로」 단추는 없앴다.
 */
function _updateLlmRefNote() {
  const note = document.getElementById("comp-llm-ref-note");
  if (!note) return;
  const n = _llmReferenceText().length;
  note.textContent = n ? `①의 글 ${n.toLocaleString()}자를 함께 읽습니다` : "①이 비어 있습니다 — 해제·서지 설명을 붙여 넣으면 더 정확합니다";
  note.title = n
    ? "아래 선택지가 모두 함께 읽습니다. 긴 해제는 권별 서술이 있는 데를 골라 넘깁니다"
    : "한국고전종합DB 해제 같은 것을 ①에 통째로 붙여 넣으면 아래 선택지가 모두 더 정확해집니다";
}

/** 표본 범위의 크기(줄·글자)를 보내기 전에 보인다 — 실행 게이트는 도구 층에(전역 규칙 11). */
async function _updateLlmScopeNote() {
  const note = document.getElementById("comp-llm-scope-note");
  const sel = document.getElementById("comp-llm-scope");
  if (!note || !sel || !viewerState.docId || !viewerState.partId) return;
  note.textContent = "크기를 재는 중…";
  try {
    const res = await fetch(`/api/documents/${encodeURIComponent(viewerState.docId)}/segmentation/signals/llm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ part_id: viewerState.partId, scope: sel.value, dry_run: true }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    note.textContent = `${d.lines}줄 · ${Number(d.chars).toLocaleString()}자`;
  } catch (e) {
    note.textContent = `크기 못 잼: ${e.message}`;
  }
}

function _closeLlmModal() {
  const overlay = document.getElementById("comp-llm-overlay");
  if (overlay) overlay.style.display = "none";
}

async function _runLlmModal() {
  const wantToc = !!document.getElementById("comp-llm-opt-toc")?.checked;
  const wantWords = !!document.getElementById("comp-llm-opt-words")?.checked;
  const wantPat = !!document.getElementById("comp-llm-opt-patterns")?.checked;
  const wantStruct = !!document.getElementById("comp-llm-opt-structure")?.checked;
  const wantJudge = !!document.getElementById("comp-llm-opt-judge")?.checked;
  const status = document.getElementById("comp-llm-status");
  const run = document.getElementById("comp-llm-run");
  const say = (t) => {
    if (status) status.textContent = t;
  };
  if (!_signalsCurrent()) {
    say("신호를 세는 중…");
    await _startFlow();
    if (!_signalsCurrent()) {
      say("신호를 세지 못했습니다.");
      return;
    }
  }
  // 목차 구조화는 설정이다 — 숨은 체크박스(문헌 설정 toc_llm)에 남긴다
  const tocState = document.getElementById("comp-toc-llm");
  const mark = document.getElementById("comp-toc-llm-mark");
  if (tocState && tocState.checked !== wantToc) {
    tocState.checked = wantToc;
    signalState.touched = true;
  }
  if (mark) mark.hidden = !wantToc;
  if (!wantToc && !wantWords && !wantPat && !wantStruct && !wantJudge) {
    say("고른 것이 없습니다.");
    return;
  }
  if (run) run.disabled = true;
  try {
    const done = [];
    if (wantWords) {
      say("해제·본문 표본을 보내는 중…");
      await _suggestRules();
      done.push("표제 어휘");
    }
    if (wantPat) {
      say("시작 표지 표본을 보내는 중…");
      await _askLlmPatterns();
      done.push("시작 표지");
    }
    if (wantToc) {
      say("목차 쪽 텍스트를 보내는 중…");
      await _detectToc(true);
      done.push("목차 구조화");
    }
    if (wantStruct) {
      // 권 전문(텍스트)을 보낸다 — 이 선택지만 《조각》이 아니라 전문이다. 크기는 창에 미리 보였다
      say("권 전문을 보내는 중… (묶음마다 한 번씩 부릅니다)");
      await _askLlmStructure();
      done.push("구조");
    }
    if (wantJudge) {
      // 행마다 한 번씩 《여기서 시작하는가》를 묻는다. 목차가 있으면 그 항목도 본문 행에 붙인다
      say("행마다 판정 모델에 묻는 중… (총목이 있으면 목차 항목도 함께)");
      await _askJudgeStructure();
      done.push("판정");
    }
    _closeLlmModal();
    const out = document.getElementById("comp-llm-pattern-out");
    if (out && !wantPat && !wantStruct && !wantJudge) out.textContent = `LLM: ${done.join(" · ")} — ②에서 확인하고 「후보 보기」`;
    if (wantToc || wantStruct || wantJudge) await _proposeBoundaries();
    else _refreshApplyState();
  } finally {
    if (run) run.disabled = false;
  }
}

/**
 * 4단 (D-117): 통계가 못 찾은 책 — LLM에 《시작 표지의 공통점》을 묻는다. 표본 행만 보내고,
 * 답은 정해진 종류로만 받으며, 전문에서 되풀이되는 것만 신호 목록에 들어온다(켤지는 사람이).
 */
async function _askLlmPatterns() {
  const out = document.getElementById("comp-llm-pattern-out");
  if (!_signalsCurrent()) {
    showToast("신호를 아직 세지 못했습니다.", "warning");
    return;
  }
  const llmSel = typeof getLlmModelSelection === "function" ? getLlmModelSelection("comp-llm-model-select") : {};
  if (out) out.textContent = "표본을 모델에 보내는 중…";
  try {
    const res = await fetch(`/api/documents/${encodeURIComponent(viewerState.docId)}/segmentation/signals/llm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        part_id: viewerState.partId,
        force_provider: llmSel.force_provider || null,
        force_model: llmSel.force_model || null,
        scope: document.getElementById("comp-llm-scope")?.value || "starts",
        reference_text: _llmReferenceText(),
      }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    signalState.llmAsked = true;
    const rows = d.signals || [];
    for (const r of rows) {
      const current = _signalRows();
      const existing = current.find((x) => x.toggle === r.toggle && x.value === r.value);
      // 발견된 접은 꼴과 LLM의 원문 어휘가 같은 ID여도 서로 덮어쓰지 않는다.
      const id = existing?.id || (current.some((x) => x.id === r.id) ? `manual:${r.toggle}:${r.value}` : r.id);
      if (!existing) signalState.manual.push({ ...r, id, manual: true });
      if (r.recommended) signalState.checked.add(id);
    }
    signalState.touched = signalState.touched || rows.length > 0;
    _renderSignals();
    if (out) {
      const said = (d.raw || []).map((p) => `${p.kind}:${p.value}`).filter((s) => !s.endsWith(":")).join(", ");
      const sent = d.sample_lines != null ? ` (보낸 표본 ${d.sample_lines}줄·${Number(d.sample_chars || 0).toLocaleString()}자)` : "";
      out.textContent = d.error
        ? `LLM 실패: ${d.error}`
        : rows.length
          ? `모델(${d.model || "?"})이 말한 ${said || "(없음)"} 중 전문에서 되풀이되는 ${rows.length}개를 목록에 넣었습니다${sent} — 「후보 보기」로 확인하세요`
          : `모델(${d.model || "?"})의 답 ${said || "(없음)"} 중 전문에서 넷 이상 되풀이되는 것이 없습니다${sent} — 표본을 넓혀 다시 묻거나 찍어 주세요`;
    }
  } catch (e) {
    if (out) out.textContent = `실패: ${e.message}`;
  }
}

/** 《구조를 통째로 묻기》가 보낼 크기(행·글자·호출 수)를 미리 보인다 — 실행 게이트는 도구 층에(전역 규칙 11). */
async function _updateLlmStructureNote() {
  const note = document.getElementById("comp-llm-opt-structure-note");
  if (!note || !viewerState.docId || !viewerState.partId) return;
  note.textContent = "크기를 재는 중…";
  try {
    const res = await fetch(`/api/documents/${encodeURIComponent(viewerState.docId)}/segmentation/structure/llm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ part_id: viewerState.partId, dry_run: true }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    note.textContent = `권 전문 ${d.lines}행 · ${Number(d.chars).toLocaleString()}자 · 호출 ${d.calls}번`;
  } catch (e) {
    note.textContent = `크기 못 잼: ${e.message}`;
  }
}

/**
 * 판정 모델이 보낼 양과 값을 미리 보인다 — 실행 게이트는 도구 층에(전역 규칙 11).
 * 생성 모델 쪽(_updateLlmStructureNote)과 달리 질문 수와 예상 비용까지 보인다: 행마다 한 번씩 묻고
 * 목차 항목마다 또 한 번 묻기 때문에 《몇 번 부르는가》가 사람이 판단할 값이다.
 */
async function _updateLlmJudgeNote() {
  const note = document.getElementById("comp-llm-opt-judge-note");
  if (!note || !viewerState.docId || !viewerState.partId) return;
  note.textContent = "크기를 재는 중…";
  try {
    const res = await fetch(`/api/documents/${encodeURIComponent(viewerState.docId)}/segmentation/structure/llm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ part_id: viewerState.partId, engine: "jev", dry_run: true }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    // 목차 대조를 맡을 Jev가 직결인지 OpenRouter 경유인지(D-136 후속)
    const toc = d.toc_entries
      ? ` · 목차 ${d.toc_entries}항목${d.toc_judge ? `(${_judgeName(d.toc_judge)})` : ""}`
      : "";
    // 누가 답할지(D-139 — 본문은 Jev, decider는 Jev가 실패한 호출만)
    const judge = d.judge ? ` · ${_judgeName(d.judge)}` : "";
    // 키가 없으면 누르기 전에 말한다 — 실행은 400으로 거절된다(2026-10-06 설치 검증)
    const noKey =
      d.has_key === false || d.needs_key
        ? " — 키 없음: 설정 → 《판정 모델》에서 OpenRouter 키를 넣어야 돕니다"
        : "";
    // 폴백 모델이 본문을 모두 떠맡으면 드는 최대 — decider는 질문마다 글을 다시 세어 과금해 훨씬 크다
    const fb = d.fallback_cost_usd_max != null
      ? ` (텍스트 모델이 실패해 ${_judgeName(d.fallback_judge || "")}가 모두 떠맡으면 최대 약 $${d.fallback_cost_usd_max})`
      : "";
    note.textContent = `${d.lines}행 · 질문 ${d.questions}개 · 호출 ${d.calls}번${toc} · 약 $${d.cost_usd_est}${fb}${judge}${noKey}`;
  } catch (e) {
    note.textContent = `크기 못 잼: ${e.message}`;
  }
}

function _judgeName(label) {
  // 《업체:모델》 → 사람이 읽는 이름. 모르는 것은 그대로 보인다.
  // OpenRouter 경유 Jev(《openrouter:~typesafe/jev-latest》)를 decider보다 먼저 가린다 —
  // 업체 이름만 보면 decider로 읽힌다(D-136 후속, 2026-10-05)
  if (String(label).startsWith("openrouter:~typesafe/")) return "TypeSafe Jev (OpenRouter 경유)";
  // D-142: 설정에서 고른 OpenRouter 모델 — 모델 id를 그대로 보인다(어느 모델이든 올 수 있다)
  if (String(label).startsWith("openrouter:")) return `${String(label).slice("openrouter:".length)} (OpenRouter)`;
  if (String(label).startsWith("typesafe:")) return "TypeSafe Jev";
  return String(label);
}

/**
 * 판정 모델로 《글이 시작하는 행》을 고른다. 총목이 있으면 목차 항목을 본문 행에 붙이고(층위 1~2),
 * 본문 판정은 그 아래 층으로 내려온다 — 서버가 그렇게 맞춰 돌려준다.
 * 답은 proposeState.llm에 두어 규칙 후보와 합친다(《구조를 통째로 묻기》와 같은 길).
 * **규칙이 낸 후보를 거르지 않는다** — 문집에서 규칙 후보로 거르면 규칙의 눈을 그대로 물려받는다
 * (2026-09-21 실측: 운양집에서 재현 0.88 → 0.18).
 */
async function _askJudgeStructure() {
  const out = document.getElementById("comp-llm-pattern-out");
  const docId = viewerState.docId, partId = viewerState.partId;
  if (out) out.textContent = "행마다 판정 모델에 묻는 중…";
  try {
    const res = await fetch(`/api/documents/${encodeURIComponent(docId)}/segmentation/structure/llm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ part_id: partId, engine: "jev" }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    if (docId !== viewerState.docId || partId !== viewerState.partId) return; // 그 사이 다른 책으로 갔다
    const props = d.proposals || [];
    proposeState.llm = props.length ? { docId, partId, proposals: props, meta: d } : null;
    proposeState.topN = null; // 새 답이면 《전부 보기》부터 — 앞 책의 개수를 물려받지 않는다
    if (out) {
      const toc = d.toc && d.toc.entries
        ? ` · 목차 ${d.toc.entries}항목 중 ${d.toc.above_threshold || 0}개를 본문에 붙임` +
          (d.toc.judge ? `(${_judgeName(d.toc.judge)})` : "")
        : "";
      const cost = d.usage ? ` · $${d.usage.cost_usd}` : "";
      // 답한 모델 — 폴백(decider)이 섞였으면 몇 번이었는지도 밝힌다. 문턱이 모델마다 달라서다(D-136·D-139)
      const who = Object.keys(d.answered_by || {}).map(_judgeName).join("·");
      const fb = d.fallback_calls ? ` · 폴백 ${d.fallback_calls}번` : "";
      const whoNote = who ? ` · ${who}${fb}` : "";
      const tocSkip = d.toc && d.toc.skipped ? ` — ${d.toc.skipped}` : "";
      // 확신한 자리와 애매한 자리를 나눠 말한다 — 애매한 쪽은 체크하지 않은 채 《애매한 후보 보기》 뒤에 선다
      const nEsc = props.filter((p) => p.band === "escalate").length;
      const split = nEsc ? ` — 확신 ${props.length - nEsc} · 애매 ${nEsc}(체크 안 함)` : "";
      out.textContent = props.length
        ? `판정 모델이 ${props.length}자리를 경계 목록에 후보로 세웠습니다${split} (질문 ${d.questions}개·호출 ${d.calls}번${cost}${toc}${whoNote})` +
          (d.error ? ` — 일부 실패: ${d.error}` : "") + tocSkip
        : `판정 모델이 고른 자리가 없습니다${d.error ? ` — ${d.error}` : ""}`;
      _renderTocUnplaced(out, (d.toc && d.toc.unplaced) || []);
    }
  } catch (e) {
    if (out) out.textContent = `실패: ${e.message}`;
  }
}

/**
 * 판정 모델이 《없음》을 고른 목차 항목을 제목 목록으로 보인다 (Jev 1차 거름망, 2026-09-27).
 * 입력: 결과 줄 요소, [{title, top_sim, why}]. 출력: 없음(그 요소 뒤에 접힌 목록을 둔다).
 * 자리가 없어 고르는 목록의 후보가 될 수 없지만, 개수만 말하면 버린 것과 같다 — 제목을 보고 본문에 실제로
 * 있는 것이면 「목차에는 있으나 본문에서 못 찾음」의 찾기나 ＋ 경계 넣기로 사람이 넣는다.
 * 제목은 OCR 글자이므로 textContent로만 넣는다(D-069).
 */
function _renderTocUnplaced(out, unplaced) {
  const parent = out.parentNode;
  if (!parent) return;
  let box = parent.querySelector(":scope > .comp-toc-unplaced");
  if (!unplaced.length) {
    if (box) box.remove();
    return;
  }
  if (!box) {
    box = document.createElement("details");
    box.className = "comp-toc-unplaced";
    out.insertAdjacentElement("afterend", box);
  }
  box.textContent = "";
  const sum = document.createElement("summary");
  sum.textContent = `판정 모델이 자리를 고르지 못한 목차 항목 ${unplaced.length}개 — 본문에 있으면 손으로 넣으세요`;
  box.appendChild(sum);
  const list = document.createElement("div");
  list.textContent = unplaced
    .map((u) => u.title + (typeof u.top_sim === "number" && u.top_sim > 0 ? ` (가장 비슷한 행 ${u.top_sim})` : ""))
    .join(" · ");
  box.appendChild(list);
}

/**
 * 《구조를 통째로 묻기》 (D-125): 권의 확정본 전문을 행 번호와 함께 보내 《새 글이 시작하는 행》을 받는다.
 * 모델은 위치를 만들지 않고 고르기만 한다 — 서버가 실제 행에 대조한 것만 온다. 답은 proposeState.llm에
 * 두고, _proposeBoundaries가 규칙 후보와 합쳐 고르는 목록에 세운다. 저장은 「저장」이 한다.
 */
async function _askLlmStructure() {
  const out = document.getElementById("comp-llm-pattern-out");
  const docId = viewerState.docId, partId = viewerState.partId;
  const llmSel = typeof getLlmModelSelection === "function" ? getLlmModelSelection("comp-llm-model-select") : {};
  if (out) out.textContent = "권 전문을 모델에 보내는 중…";
  try {
    const res = await fetch(`/api/documents/${encodeURIComponent(docId)}/segmentation/structure/llm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        part_id: partId,
        force_provider: llmSel.force_provider || null,
        force_model: llmSel.force_model || null,
        reference_text: _llmReferenceText(),
      }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    if (docId !== viewerState.docId || partId !== viewerState.partId) return; // 그 사이 다른 책으로 갔다
    const props = d.proposals || [];
    proposeState.llm = props.length ? { docId, partId, proposals: props, meta: d } : null;
    if (out) {
      const sent = `보낸 ${d.sent_lines}행·${Number(d.sent_chars || 0).toLocaleString()}자·${d.calls}번`;
      const fixed = d.title_fixed ? ` · 제목을 행 글자로 바꾼 것 ${d.title_fixed}` : "";
      const dropped = d.dropped ? ` · 실제 행이 아니라 버린 것 ${d.dropped}` : "";
      out.textContent = props.length
        ? `모델(${d.model || "?"})이 가리킨 ${d.said}자리 중 ${props.length}개가 실제 행과 맞아 경계 목록에 《LLM 구조》 후보로 섰습니다 (${sent}${fixed}${dropped})` +
          (d.error ? ` — 일부 실패: ${d.error}` : "")
        : d.error
          ? `LLM 실패: ${d.error} — 「모델」에서 다른 모델을 골라 다시 물으세요 (실측: 답 대신 영문 추론을 써 내려가는 모델이 있습니다)`
          : `모델(${d.model || "?"})이 가리킨 ${d.said}자리 중 실제 행과 맞는 것이 없습니다 (${sent})`;
    }
  } catch (e) {
    if (out) out.textContent = `실패: ${e.message}`;
  }
}

/**
 * 「LLM에게 맡기기」 칸을 열 때: ①의 글을 가져오고, 보낼 크기를 미리 보인다(실행 게이트는 도구 층에 —
 * 「더 묻기」 창과 같은 dry_run). 입력·출력: 없음.
 *
 * 왜 이 칸이 있나(2026-12-02 사용자 요청): D-167에서 편성 화면을 「경계 목록」 하나로 줄이며 LLM 두 길
 * (규칙 찾기 · 알려 주고 나누기)이 접힌 「나누는 방식」 ①과 「더 묻기」 창 안으로 들어가 보이지 않았다.
 * 새 저장 길은 만들지 않는다 — 기존 함수(_suggestRules·_askLlmPatterns·_askLlmStructure)를 부르고
 * 결과는 ②·고르는 목록에 선다. 저장은 고르는 목록 「저장」 하나다.
 */
async function _openLlmSlot() {
  const box = document.getElementById("comp-llm-slot-say");
  const say = document.getElementById("comp-llm-say");
  if (box && say && !box.value.trim() && say.value.trim()) box.value = say.value;
  const size = document.getElementById("comp-llm-slot-size");
  if (!size || !viewerState.docId || !viewerState.partId) return;
  size.textContent = "보낼 크기를 재는 중…";
  try {
    const res = await fetch(`/api/documents/${encodeURIComponent(viewerState.docId)}/segmentation/structure/llm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ part_id: viewerState.partId, dry_run: true }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    size.textContent = `나누게 하기는 권 전문 ${d.lines}행 · ${Number(d.chars).toLocaleString()}자 · 호출 ${d.calls}번 (규칙 찾기는 표본만)`;
  } catch (e) {
    size.textContent = `크기 못 잼: ${e.message}`;
  }
}

/**
 * 「규칙 찾게 하기」(kind="rules") · 「알려 주고 나누게 하기」(kind="split").
 * 칸의 글을 ①에 옮긴 뒤 기존 함수를 부르고, 「나누는 방식」을 펴 결과 자리(②와 고르는 목록)를 보인다.
 */
async function _runLlmSlot(kind) {
  const out = document.getElementById("comp-llm-slot-out");
  const btns = ["comp-llm-slot-rules", "comp-llm-slot-split"].map((id) => document.getElementById(id));
  const tell = (t) => {
    if (out) out.textContent = t;
  };
  if (!viewerState.docId || !viewerState.partId) {
    tell("문헌과 권을 먼저 고르세요.");
    return;
  }
  const box = document.getElementById("comp-llm-slot-say");
  const say = document.getElementById("comp-llm-say");
  if (box && say) say.value = box.value; // 세 함수가 모두 ①의 글(_llmReferenceText)을 읽는다
  btns.forEach((b) => b && (b.disabled = true));
  try {
    if (!_signalsCurrent()) {
      tell("전문을 세는 중…");
      await _startFlow();
      if (!_signalsCurrent()) {
        tell("전문을 세지 못했습니다.");
        return;
      }
    }
    const more = document.getElementById("comp-list-more");
    if (kind === "rules") {
      tell("표본을 모델에 보내는 중… (표제 어휘 → 시작 표지)");
      await _suggestRules();
      await _askLlmPatterns();
      const a = document.getElementById("comp-rules-suggest-out")?.textContent || "";
      const b = document.getElementById("comp-llm-pattern-out")?.textContent || "";
      tell(`${[a, b].filter(Boolean).join(" / ")} — 아래 ②에서 확인하고 「후보 보기」 → 목록의 「저장」`);
      if (more) more.open = true;
      document.getElementById("comp-signals")?.scrollIntoView({ block: "nearest" });
    } else {
      tell("권 전문을 모델에 보내는 중… (묶음마다 한 번씩 부릅니다)");
      await _askLlmStructure();
      await _proposeBoundaries();
      const b = document.getElementById("comp-llm-pattern-out")?.textContent || "";
      tell(`${b} — 위 목록에서 체크를 확인하고 「저장」`);
      if (more) more.open = true;
      document.getElementById("comp-list")?.scrollIntoView({ block: "start" });
    }
  } finally {
    btns.forEach((b) => b && (b.disabled = false));
  }
}

/** 이 후보를 모델이 《글의 시작》으로 가리켰는가 (D-125). */
function _isLlmProposal(p) {
  const rs = p.reasons || [];
  return rs.includes("llm:structure") || rs.includes("jev:structure") || rs.includes("toc:jev");
}

/**
 * 판정 모델이 확신하지 못한 자리인가 — Jev 1차 거름망의 가운데 대역(claude-skills docs/JEV-SIEVE.md).
 * 서버가 후보마다 `band`를 싣는다. 이 자리는 버리지도 확정하지도 않는다: 체크 해제로 서고 사람이 고른다.
 * 규칙 후보와 같은 자리여서 합쳐졌어도 그 후보가 규칙으로 채택됐으면(accepted) 애매하지 않다.
 */
function _isEscalated(p) {
  return p.band === "escalate" && !p.accepted;
}

/**
 * 모델의 답을 규칙 후보와 합친다 (D-125). 입력: propose 응답·문헌·권. 출력: 없음(data를 고친다).
 * 같은 자리면 그 후보에 근거만 보태고(둘이 가리키면 확신도 0.8), 새 자리면 후보로 더한다.
 * 사람이 억제한 자리는 모델이 가리켜도 되살리지 않는다 — 억제는 사람의 결정이다.
 */
function _mergeLlmProposals(data, docId, partId) {
  const llm = proposeState.llm;
  if (!llm || llm.docId !== docId || llm.partId !== partId || !llm.proposals.length) return;
  const byKey = new Map(data.proposals.map((p) => [_propKey(p), p]));
  let added = 0, joined = 0;
  for (const p of llm.proposals) {
    const k = _propKey(p);
    const cur = byKey.get(k);
    if (cur) {
      if (!cur.reasons.includes("llm:structure")) cur.reasons.push("llm:structure");
      // 모델이 확신하지 못한 자리(escalate)는 근거만 보탠다 — 규칙이 버린 후보를 모델의 애매한 답이
      // 채택으로 끌어올리면, 가운데 대역을 확정하지 않는다는 거름망 계약이 여기서 깨진다
      if (p.band === "escalate") {
        if (!cur.accepted && !cur.band) {
          cur.band = "escalate";
          cur.prob = p.prob;
        }
      } else if (!cur.suppressed) {
        cur.accepted = true;
        cur.confidence = Math.max(cur.confidence || 0, 0.8);
      }
      joined++;
    } else {
      const copy = { ...p, reasons: [...p.reasons] };
      data.proposals.push(copy);
      byKey.set(k, copy);
      added++;
    }
  }
  data.proposals.sort((a, b) => a.page - b.page || a.line_index - b.line_index || (a.char_offset || 0) - (b.char_offset || 0));
  data.stats.llm = { added, joined };
}

/**
 * 목차에는 있으나 본문에서 대조 못 한 항목(D-122 덧붙임 2026-09-11). 입력: 상자·unmatched 목록. 출력: 없음.
 * 제목마다 《비슷한 행》 후보(서버 locate_title, 느슨한 유사도·순서 무시)를 접어 두고, 「여기서 시작」을 누르면
 * 그 자리가 고르는 목록의 후보로 선다(체크된 채, 《목차·찾아 넣음》). 저장은 여전히 「저장」 — 자동으로 경계가 되지 않는다.
 */
function _renderUnmatchedToc(box, un) {
  box.style.display = un.length ? "" : "none";
  box.textContent = "";
  if (!un.length) return;
  const placed = new Set((proposeState.located?.proposals || []).map((p) => p.toc_index));
  const head = document.createElement("div");
  head.textContent = `목차에는 있으나 본문에서 못 찾음 (${un.length}) — 제목을 누르면 비슷한 행을 보입니다:`;
  box.appendChild(head);
  const chips = document.createElement("div");
  for (const u of un) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "comp-unmatched-chip" + (placed.has(u.index) ? " is-placed" : "") + (proposeState.unmatchedOpen === u.index ? " is-open" : "");
    b.textContent = u.title + (placed.has(u.index) ? " ✓" : "");
    b.title = placed.has(u.index) ? "후보로 넣었습니다 — 다른 자리로 바꾸려면 다시 누르세요" : `비슷한 행 ${(u.near || []).length}개`;
    b.addEventListener("click", () => {
      proposeState.unmatchedOpen = proposeState.unmatchedOpen === u.index ? null : u.index;
      _renderUnmatchedToc(box, un);
    });
    chips.appendChild(b);
  }
  box.appendChild(chips);
  const open = un.find((u) => u.index === proposeState.unmatchedOpen);
  if (!open) return;
  const cands = document.createElement("div");
  cands.className = "comp-unmatched-cands";
  const near = open.near || [];
  if (!near.length) {
    const el = document.createElement("div");
    el.textContent = `「${open.title}」과 비슷한 행이 본문에 없습니다 — OCR이 제목을 다르게 읽었거나 이 권에 없는 글입니다. 편성 탭 「경계 목록」 아래 「줄 찍어 경계 넣기」로 직접 넣을 수 있습니다.`;
    cands.appendChild(el);
  }
  for (const c of near) {
    const row = document.createElement("div");
    row.className = "comp-unmatched-cand";
    const where = document.createElement("span");
    where.className = "prop-goto";
    where.textContent = `${c.page}쪽 ${c.line_index + 1}행`;
    where.title = "누르면 그 쪽으로 이동";
    where.addEventListener("click", () => {
      if (typeof goToPage === "function") goToPage(c.page);
    });
    const txt = document.createElement("span");
    txt.textContent = `「${c.text}」 ${Math.round(c.score * 100)}%`;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "text-btn text-btn-sm";
    btn.textContent = "여기서 시작";
    btn.title = `이 행을 「${open.title}」의 시작으로 후보에 넣습니다(체크된 채). 저장은 「저장」`;
    btn.addEventListener("click", () => _addLocatedProposal(open, c));
    row.append(where, txt, btn);
    cands.appendChild(row);
  }
  box.appendChild(cands);
}

/** 못 찾은 목차 항목 하나를 고른 행에 놓는다. 입력: 항목·후보 행. 출력: 없음(고르는 목록을 다시 그린다). */
function _addLocatedProposal(entry, cand) {
  const docId = viewerState.docId, partId = viewerState.partId;
  if (!proposeState.located || proposeState.located.docId !== docId || proposeState.located.partId !== partId)
    proposeState.located = { docId, partId, proposals: [] };
  const level = entry.level || 2;
  const mine = {
    page: cand.page, line_index: cand.line_index, char_offset: 0, title: entry.title, level,
    role: level <= 1 ? "container" : "article", kind: "", reasons: ["toc:located"], confidence: 0.6,
    accepted: true, suppressed: false, toc_index: entry.index,
  };
  // 같은 항목은 한 자리만 — 전에 넣은 자리는 표지를 떼고(규칙 후보이기도 하면 남긴다) 새 자리로
  proposeState.located.proposals = proposeState.located.proposals.filter((p) => p.toc_index !== entry.index).concat([mine]);
  proposeState.unmatchedOpen = null;
  const data = proposeState.data;
  if (data) {
    data.proposals = data.proposals.filter((p) => !(p.toc_index === entry.index && p.reasons.length === 1 && p.reasons[0] === "toc:located"));
    for (const p of data.proposals) {
      if (p.toc_index === entry.index) {
        p.reasons = p.reasons.filter((r) => r !== "toc:located");
        delete p.toc_index;
      }
    }
    _mergeLocatedProposals(data, docId, partId);
    proposeState.checked.add(_propKey(mine));
    _renderProposals();
    _refreshApplyState();
  }
  showToast(`「${entry.title}」을(를) ${cand.page}쪽 ${cand.line_index + 1}행에서 시작하는 후보로 넣었습니다 — 저장은 「저장」`, "success");
}

/** 사람이 찾아 넣은 목차 자리를 후보 목록에 합친다(다시 세어도 남는다). 입력: propose 응답·문헌·권. */
function _mergeLocatedProposals(data, docId, partId) {
  const loc = proposeState.located;
  if (!loc || loc.docId !== docId || loc.partId !== partId || !loc.proposals.length) return;
  const byKey = new Map(data.proposals.map((p) => [_propKey(p), p]));
  for (const p of loc.proposals) {
    const k = _propKey(p);
    const cur = byKey.get(k);
    if (cur) {
      if (!cur.reasons.includes("toc:located")) cur.reasons.push("toc:located");
      cur.toc_index = p.toc_index;
      if (!cur.suppressed) cur.accepted = true;
      if (!cur.title) cur.title = p.title;
    } else {
      const copy = { ...p, reasons: [...p.reasons] };
      data.proposals.push(copy);
      byKey.set(k, copy);
    }
  }
  data.proposals.sort((a, b) => a.page - b.page || a.line_index - b.line_index || (a.char_offset || 0) - (b.char_offset || 0));
}

/**
 * ①②③ 단계 접기(사용자 요청 2026-09-11). 머리를 누르면 접히고, 접힌 것은 이 브라우저가 기억한다(localStorage).
 * 머리 안의 단추(↻ 등)는 접지 않는다. 처음에는 다 펼쳐져 있다 — 흐름을 처음 보는 사람이 세 단계를 다 봐야 한다.
 */
function _bindStepFolding() {
  const KEY = "ctb.comp.collapsed";
  let saved = [];
  try {
    saved = JSON.parse(localStorage.getItem(KEY) || "[]");
  } catch (_) {
    saved = [];
  }
  for (const sec of document.querySelectorAll("#comp-propose-panel .comp-step")) {
    const head = sec.querySelector(".comp-step-head");
    if (!head) continue;
    if (saved.includes(sec.id)) sec.classList.add("is-collapsed");
    head.addEventListener("click", (ev) => {
      if (ev.target.closest("button, input, select, label, a")) return; // 머리 안의 단추는 제 일을 한다
      sec.classList.toggle("is-collapsed");
      const now = [...document.querySelectorAll("#comp-propose-panel .comp-step.is-collapsed")].map((s) => s.id);
      try {
        localStorage.setItem(KEY, JSON.stringify(now));
      } catch (_) {
        /* 저장 못 해도 접기는 된다 */
      }
    });
  }
}

/** 서버가 센 행 + 사람이 더한 행. 렌더·규칙 조립이 같은 목록을 본다. */
function _signalRows() {
  const rows = signalState.data ? signalState.data.signals.slice() : [];
  return rows.concat(signalState.manual);
}

/**
 * 전문에서 신호를 센다(규칙만, 저장 없음). 체크 상태는 저장된 규칙이 있으면 그것, 없으면 권고.
 *
 * 왜 저장된 규칙을 우선하는가: 사람이 한 번 고른 것을 다음에 열 때 권고로 되돌리면 안 된다.
 * 저장된 어휘가 이번 셈에 없으면(표본이 바뀌었거나 손으로 넣은 것) 「손으로 넣음」 행으로 남긴다.
 */
async function _loadSignals() {
  const list = document.getElementById("comp-signals-list");
  const summary = document.getElementById("comp-signals-summary");
  if (!list) return;
  list.innerHTML = '<div class="placeholder">전문을 세는 중…</div>';
  signalState.data = null;
  signalState.manual = [];
  signalState.draft = null;
  signalState.touched = false;
  const seq = ++signalState.seq;
  const docId = viewerState.docId;
  const partId = viewerState.partId;
  try {
    const res = await fetch(`/api/documents/${encodeURIComponent(docId)}/segmentation/signals`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ part_id: partId, toc_pages: _tocPagesFromInput() }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    if (seq !== signalState.seq) return; // 그 사이 다른 문헌·권으로 다시 불렀다
    signalState.data = d;
    signalState.docId = docId;
    signalState.partId = partId;
    const saved = d.saved_rules;
    const ids = new Set(d.signals.map((s) => s.id));
    // 《저장된 설정》은 origin이 있을 때만이 아니다 — D-116 전에 저장한 표제 어휘·스위치도 그렇다
    // (서버 rules_are_empty와 같은 판정). 없으면 서버가 권고에서 만든 recommended_rules를 따른다 —
    // 주 신호를 하나도 권고하지 못한 표본에서 서버는 주 신호를 기본값(켬)으로 두는데, 화면이
    // recommended 표시만 보고 다 끄면 「전부 적용」이 《적용할 구간이 없습니다》로 끝난다(Codex 지적).
    // 서버 rules_are_empty와 같은 판정 — indent_alone만 켠 저장본도 저장본이다(Codex 지적)
    const hasSaved = !!saved && !!(saved.origin || saved.indent_alone || _LIST_TOGGLES.some((t) => saved[t]?.length) || Object.keys(saved.signals || {}).length);
    const base = hasSaved ? saved : d.recommended_rules;
    if (base) _checkFromRules(base);
    else signalState.checked = new Set(d.signals.filter((s) => s.recommended).map((s) => s.id));
    signalState.touched = hasSaved && saved.origin === "manual";
    if (summary) {
      const src = d.source || {};
      const where = src.l2_pages
        ? `확정본 ${src.l4_pages}쪽 + OCR ${src.l2_pages}쪽`
        : `확정본 ${src.l4_pages}쪽`;
      summary.textContent = `${d.lines}행 (${where}) · ` + (hasSaved ? (saved.origin === "manual" || !saved.origin ? "저장된 설정(손봄)" : "저장된 설정(자동 도출)") : "아직 저장 안 됨 — 권고 상태");
    }
    signalState.llmAsked = false;
    _renderSignals();
    _renderVerdict();
    // 목차 줄 — 층계 1단의 결과를 그대로 적는다(목차 감지 라우트를 또 부르지 않는다)
    const tocSummary = document.getElementById("comp-toc-summary");
    if (tocSummary && d.toc) {
      tocSummary.textContent = `${d.toc.pages.join(",")}쪽 · ${d.toc.entries}항목 중 ${d.toc.matched} 대조` + (d.toc.decisive ? " (규약)" : " (약함)");
    }
  } catch (e) {
    list.innerHTML = `<div class="placeholder">신호를 세지 못했습니다: ${_escHtml(e.message)}</div>`;
    const text = document.getElementById("comp-verdict-text");
    if (text) text.textContent = `전문을 세지 못했습니다: ${e.message}`;
  }
}

/**
 * 규칙(전체) → 화면의 체크 상태·손으로 넣은 행·참고 칸. 입력: 규칙. 출력: 없음.
 *
 * 처음 읽을 때(저장된 규칙 또는 권고)와 「말로 넣기」가 돌려준 규칙이 같은 길을 지난다(D-122).
 * 행은 《칸+값》으로 맞춘다 — 같은 글자라도 어휘(head_words)와 접은 꼴(head_templates)은 다른 규칙이다.
 */
function _checkFromRules(base) {
  const d = signalState.data;
  if (!d || !base) return;
  const ids = new Set(d.signals.map((s) => s.id));
  signalState.checked = new Set();
  const listed = new Map(); // toggle → 목록에 있는 value들
  const note = (toggle, value) => {
    if (!listed.has(toggle)) listed.set(toggle, new Set());
    listed.get(toggle).add(value);
  };
  for (const s of d.signals) {
    if (s.toggle.startsWith("signals.")) {
      if (base.signals?.[s.toggle.slice(8)] !== false) signalState.checked.add(s.id);
    } else if (_LIST_TOGGLES.includes(s.toggle)) {
      note(s.toggle, s.value);
      if ((base[s.toggle] || []).includes(s.value)) signalState.checked.add(s.id);
    } else if (s.toggle === "indent_alone") {
      if (base.indent_alone) signalState.checked.add(s.id);
    }
  }
  // 손으로 넣은 행: 규칙 목록에 든 것은 아래서 다시 만들고(켜진 채), 안 든 것(꺼 둔 후보)은 그대로 둔다.
  // 스위치 행은 규칙에서 다시 만든다
  signalState.manual = signalState.manual.filter(
    (m) => !m.toggle.startsWith("signals.") && !(_LIST_TOGGLES.includes(m.toggle) && (base[m.toggle] || []).includes(m.value)),
  );
  for (const m of signalState.manual) if (_LIST_TOGGLES.includes(m.toggle)) note(m.toggle, m.value);
  // 규칙에는 있는데 이번 셈에 없는 값 — 손으로 넣은 것이거나 표본이 바뀐 것. 행으로 남긴다
  const prefix = { title_words: "tail", head_words: "head", symbols: "sym", head_templates: "head", tail_templates: "tail" };
  for (const toggle of _LIST_TOGGLES) {
    for (const w of base[toggle] || []) {
      if (listed.get(toggle)?.has(w)) continue;
      const id = `manual:${toggle}:${w}`;
      signalState.manual.push({ id, toggle, value: w, label: `${_signalLabel(`${prefix[toggle]}:${w}`)} (손으로 넣음)`, manual: true, group: toggle === "symbols" ? "visual" : "primary" });
      note(toggle, w);
      signalState.checked.add(id);
    }
  }
  // 목록에 없는데 규칙에서 꺼 둔 스위치(예: bbox가 없어 세지 못한 내려쓰기) — 행으로 보여 켤 수 있게 한다.
  // 안 보이면 저장할 때 조용히 되살아난다(Codex 지적)
  for (const [k, on] of Object.entries(base.signals || {})) {
    if (on === false && !ids.has(k) && _SIGNAL_LABELS[k]) {
      signalState.manual.push({ id: k, toggle: `signals.${k}`, label: `${_SIGNAL_LABELS[k]} (이번 셈에는 없음 — 꺼 둠)`, manual: true, group: ["short_line", "after_short", "indent"].includes(k) ? "aux" : "primary" });
    }
  }
  signalState.draft = base;
  _rulesToForm(base);
}

/** 저장이 끝났다는 것을 요약 줄이 말하게 한다 — 「저장」 뒤에도 《아직 저장 안 됨》이 남으면 안 된다. */
function _markRulesSaved(saved) {
  if (signalState.data) signalState.data.saved_rules = saved;
  signalState.draft = saved;
  const summary = document.getElementById("comp-signals-summary");
  if (!summary || !signalState.data) return;
  const src = signalState.data.source || {};
  const where = src.l2_pages ? `확정본 ${src.l4_pages}쪽 + OCR ${src.l2_pages}쪽` : `확정본 ${src.l4_pages}쪽`;
  summary.textContent =
    `${signalState.data.lines}행 (${where}) · ` +
    (saved?.origin === "manual" ? "저장된 설정(손봄)" : "저장된 설정(자동 도출)");
}

function _renderSignals() {
  const list = document.getElementById("comp-signals-list");
  if (!list) return;
  list.innerHTML = "";
  // 주 신호(혼자 후보를 만드는 것)를 앞에, 보조를 뒤에 — 점수 순서대로 섞이면 《무엇이 규약인가》가 안 보인다
  const order = { visual: 0, primary: 1, aux: 2 };
  const rows = _signalRows().sort((a, b) => (order[a.group] ?? 1) - (order[b.group] ?? 1));
  if (!rows.length) {
    list.innerHTML = '<div class="placeholder">되풀이되는 표지를 찾지 못했습니다. 어휘를 직접 더하거나 목차를 쓰세요.</div>';
  }
  const maxScore = Math.max(0.01, ...rows.map((r) => r.score || 0));
  // 켠 것·손으로 넣은 것·권고된 것만 펼쳐 둔다. 나머지는 《센 근거》이지 규칙이 아니므로 접는다 —
  // 종류를 없앤 뒤(D-119) 발견기가 스무 줄 넘게 세는 책이 있어 답이 묻혔다(2026-09-08 지적).
  const open = rows.filter((r) => signalState.checked.has(r.id) || r.manual || r.recommended);
  const folded = rows.filter((r) => !open.includes(r));
  for (const r of open) list.appendChild(_signalRowEl(r, maxScore));
  if (folded.length) {
    const more = document.createElement("details");
    more.className = "comp-sig-more";
    more.open = !!signalState.showAll;
    more.addEventListener("toggle", () => { signalState.showAll = more.open; });
    const sum = document.createElement("summary");
    sum.textContent = `센 것 ${folded.length}줄 더 — 점수가 낮아 켜지 않았습니다`;
    sum.title = "이 책에서 되풀이되기는 하지만 규약으로 보기엔 약한 것들입니다. 켜면 규칙이 됩니다";
    more.appendChild(sum);
    for (const r of folded) more.appendChild(_signalRowEl(r, maxScore));
    list.appendChild(more);
  }
  const d = signalState.data;
  if (d && (d.dropped?.length || d.furniture?.length)) {
    const note = document.createElement("div");
    note.className = "comp-sig-dropped";
    const parts = [];
    // 화면은 좁다 — 수만 말하고 자세한 것은 툴팁으로 보인다(2026-09-09 사용자 지적)
    const byWhy = { page_furniture: [], date_tail: [] };
    for (const x of d.dropped || []) (byWhy[x.why] || (byWhy[x.why] = [])).push(`${x.label} ${x.count}회`);
    const detail = [];
    if (byWhy.page_furniture.length) {
      parts.push(`판심 문구 ${byWhy.page_furniture.length}가지`);
      detail.push("쪽마다 같은 자리라 뺀 것: " + byWhy.page_furniture.join(" · "));
    }
    if (byWhy.date_tail.length) {
      parts.push(`날짜뿐 ${byWhy.date_tail.length}가지`);
      detail.push("날짜뿐이라 뺀 것: " + byWhy.date_tail.join(" · "));
    }
    if (d.furniture?.length) detail.push("판심·엽수로 본 행: " + d.furniture.slice(0, 8).join(" · "));
    if (d.page_format?.summary) {
      parts.push(d.page_format.summary); // 「판심 24 · 두주 83 · 반엽 10행」
      const s = d.page_format.samples || {};
      if (s.pansim?.length) detail.push("판심 자리: " + s.pansim.join(" · "));
      if (s.margin?.length) detail.push("두주·난외: " + s.margin.join(" · "));
    }
    if (d.page_format?.catalog?.summary) parts.push(d.page_format.catalog.summary);
    note.textContent = parts.length ? "뺀 것 — " + parts.join(" · ") : "";
    note.title = detail.length
      ? detail.join(String.fromCharCode(10))
      : "종이의 규약(판심·엽수·인쇄소 도장)은 글의 시작이 아니므로 후보에서 뺍니다";
    list.appendChild(note);
  }
}

/** 신호 한 줄을 만든다. 입력: 신호 행·점수 최댓값. 출력: <div>. 목적: 펼친 줄과 접힌 줄이 같게. */
function _signalRowEl(r, maxScore) {
  const row = document.createElement("div");
  row.className = "comp-sig-row" + (r.group === "aux" ? " is-aux" : "") + (r.manual ? " is-manual" : "");
  const main = document.createElement("label");
  main.className = "comp-sig-main";
  const cb = document.createElement("input");
  cb.type = "checkbox";
  cb.checked = signalState.checked.has(r.id);
  cb.addEventListener("change", () => {
    if (cb.checked) signalState.checked.add(r.id);
    else signalState.checked.delete(r.id);
    signalState.touched = true;
  });
  const label = document.createElement("span");
  label.className = "comp-sig-label";
  label.textContent = r.label || _signalLabel(r.id);
  const count = document.createElement("span");
  count.className = "comp-sig-count";
  count.textContent = r.count != null ? `${r.count}회` : "";
  main.appendChild(cb);
  main.appendChild(label);
  main.appendChild(count);
  if (r.marker) {
    const mk = document.createElement("span");
    mk.className = "comp-sig-aux";
    mk.textContent = "되풀이";
    mk.title = "행들이 대부분 같은 글이거나 앞 날짜를 되적습니다 — 판권·두주 같은 종이의 규약일 수 있어 권고하지 않습니다";
    main.appendChild(mk);
  }
  if (r.group === "aux") {
    const aux = document.createElement("span");
    aux.className = "comp-sig-aux";
    aux.textContent = "보조";
    aux.title = "혼자서는 후보를 만들지 않고, 날짜·어휘가 있는 행의 신뢰도만 올립니다";
    main.appendChild(aux);
  }
  row.appendChild(main);
  if (r.score != null) {
    const bar = document.createElement("span");
    bar.className = "comp-sig-bar";
    bar.title = `점수 ${r.score} — 횟수 × 간격의 고름` + (r.chain != null ? ` × 날짜 사슬 ${r.chain}` : "");
    const fill = document.createElement("span");
    fill.style.width = `${Math.round((r.score / maxScore) * 100)}%`;
    bar.appendChild(fill);
    row.appendChild(bar);
  }
  if (r.examples && r.examples.length) {
    const ex = document.createElement("span");
    ex.className = "comp-sig-ex";
    ex.textContent = r.examples[0];
    ex.title = r.examples.join("\n");
    row.appendChild(ex);
  }
  if (r.manual) {
    const rm = document.createElement("button");
    rm.type = "button";
    rm.className = "comp-sig-remove";
    rm.textContent = "×";
    rm.title = "이 어휘 행을 지웁니다";
    rm.addEventListener("click", () => {
      signalState.manual = signalState.manual.filter((m) => m.id !== r.id);
      signalState.checked.delete(r.id);
      // 목록 밖 스위치 행을 지우면 《저장에서 꺼 둠》도 지운다 — 기본(켬)으로 돌아간다
      if (r.toggle.startsWith("signals.") && signalState.data?.saved_rules?.signals) delete signalState.data.saved_rules.signals[r.id];
      signalState.touched = true;
      _renderSignals();
      _refreshApplyState();
    });
    row.appendChild(rm);
  }
  return row;
}

/**
 * 입력: 후보 ID·규칙 칸·표시명·값. 출력: 없음(행과 체크 상태 갱신).
 * 목적: 같은 칸·값은 재사용하되 어휘와 접은 꼴의 ID 충돌로 저장값이 사라지지 않게 한다.
 */
function _addWordRow(id, toggle, label, value) {
  value = value ?? id.slice(id.indexOf(":") + 1);
  const rows = _signalRows();
  const existing = rows.find((r) => r.toggle === toggle && r.value === value);
  if (existing) id = existing.id;
  else {
    if (rows.some((r) => r.id === id)) id = `manual:${toggle}:${value}`;
    signalState.manual.push({ id, toggle, label, value, manual: true, group: toggle === "symbols" ? "visual" : "primary" });
  }
  signalState.checked.add(id);
  signalState.touched = true;
  _renderSignals();
  _refreshApplyState();
}

function _addManualWord() {
  const input = document.getElementById("comp-signals-add-word");
  if (!input) return;
  let w = input.value.trim();
  if (!w) return;
  if (!signalState.data) {
    showToast("신호를 아직 세지 못했습니다.", "warning");
    return;
  }
  if (w.startsWith("^")) {
    w = w.slice(1).trim();
    if (w) _addWordRow(`head:${w}`, "head_words", `행 첫머리 「${w}」 (손으로 넣음)`, w);
  } else if (w.length === 1 && !/[\p{L}\p{N}]/u.test(w)) {
    _addWordRow(`sym:${w}`, "symbols", `기호 「${w}」 (손으로 넣음)`, w);
  } else {
    _addWordRow(`tail:${w}`, "title_words", `행 끝 「${w}」 (손으로 넣음)`, w);
  }
  input.value = "";
}

// 후보의 자리 키 — 체크·깊이·역할·선택은 index가 아니라 이것으로 든다. 규칙을 고쳐 다시 세어도
// 같은 자리는 같은 후보라 손본 것이 남는다(D-122, Codex 지적)
const proposeState = {
  data: null, // /segmentation/propose 응답
  docId: null,
  partId: null,
  seq: 0, // 요청 세대 — 늦게 온 옛 응답·다른 문헌의 응답은 버린다(Codex 지적)
  rulesDigest: null, // 이 후보를 셀 때 **실제로 보낸** 입력(규칙 + 목차 쪽)의 JSON — 지금 ②와 다르면 낡은 것
  tocRaw: null, // 목차 쪽 칸의 값(목차를 찾을 때의 것) — 바뀌면 다시 찾는다
  checked: new Set(), // 경계가 될 후보(자리 키)
  selected: new Set(), // 한꺼번에 고칠 후보(자리 키) — 체크와 다른 상태다
  anchor: null, // Shift 범위의 시작(자리 키)
  visible: [], // 지금 그려진 자리 키(표시 순서) — Shift 범위는 이 순서를 따른다
  showRejected: false, // 문턱 아래 후보도 보이는가
  showEscalate: false, // 판정 모델의 애매한 대역(escalate) 후보도 보이는가 — 체크 해제로 선다
  levels: new Map(), // 자리 키 → 사람이 바꾼 깊이
  roles: new Map(), // 자리 키 → 사람이 바꾼 역할
  toc: null, // {pages, entries} — 목차 감지로 확인한 것. null이면 서버가 규칙으로 자동
  llm: null, // {docId, partId, proposals, meta} — 《구조를 통째로 묻기》의 답(D-125). 규칙 후보와 합쳐 고르는 목록에 선다
  topN: null, // 모델 후보를 몇 개까지 볼지(null = 전부). 확률 내림차순으로 자른다 — 문턱이 아니라 개수다
  located: null, // {docId, partId, proposals} — 목차에는 있으나 대조 못 한 항목을 사람이 찾아 넣은 자리(D-122 덧붙임)
  unmatchedOpen: null, // 펼쳐 둔 못 찾은 항목의 index
  lastClicked: null, // 마지막으로 누른 행(자리 키) — 도구가 이 행 아래에 뜬다(D-122 덧붙임 2)
  escExport: null, // {key, chunks:[{label, text}], next} — 애매한 후보 내보내기의 덩어리와 다음에 복사할 차례(D-137)
  hideSecondNo: false, // 2차 판정이 《아니오》라 한 애매한 후보를 가리는가
  // ── 고르는 중 (D-168): 옛 ③이 「경계 목록」 자리로 왔다 ──
  review: false, // 후보가 목록 자리에 펼쳐져 있는가(그동안 저장된 목록과 그 줄 도구는 감춘다)
  source: null, // "propose"(②의 규칙으로 센 것 — 저장하면 그 규칙도 저장) | "auto"(자동으로 나누기 — 저장된 규칙으로 센 것)
  base: null, // 후보를 본 때의 지문(경계·저장된 규칙·확정본) — 저장할 때 돌려보내 그사이 바뀐 것을 잡는다
  stale: false, // 고르는 동안 다른 곳(사이드바·다른 창)에서 경계가 바뀌었다 — 저장을 막는다
  autoRules: null, // 자동으로 나누기가 전문에서 새로 찾은 규칙. 저장할 때 함께 보낸다(없으면 규칙은 건드리지 않는다)
  busy: false, // 저장 중
};
// loading: ①이 세는 중인가 — 겹쳐 시작하지 않는다. wantPropose: 세기가 끝나면 후보를 펼칠 것인가
const flowState = { loading: false, wantPropose: false };

function _tocPagesFromInput() {
  const raw = document.getElementById("comp-toc-pages")?.value || "";
  const pages = raw.split(/[,，\s]+/).map((x) => Number(x)).filter((n) => Number.isInteger(n) && n > 0);
  return pages.length ? pages : null;
}

/**
 * 목차 쪽을 판별하고 항목을 뽑는다 (D-089). 규칙 또는 LLM. 결과는 다음 제안에 신호로 들어간다.
 */
async function _detectToc(useLlm) {
  if (!viewerState.docId || !viewerState.partId) {
    showToast("사이드바에서 문헌과 권을 먼저 고르세요.", "warning");
    return null;
  }
  const summary = document.getElementById("comp-toc-summary");
  if (summary) summary.textContent = useLlm ? "목차: LLM이 읽는 중…" : "목차: 규칙으로 찾는 중…";
  proposeState.tocRaw = document.getElementById("comp-toc-pages")?.value || "";
  // 결과 요약에 《규칙》인지 《LLM》인지 남긴다 — 제안 목록의 「목차 …」 근거가 어디서 왔는지 보이도록
  proposeState.tocSource = useLlm ? "LLM" : "규칙";
  try {
    const llmSel =
      typeof getLlmModelSelection === "function"
        ? getLlmModelSelection("comp-llm-model-select")
        : { force_provider: null, force_model: null };
    const res = await fetch(`/api/documents/${encodeURIComponent(viewerState.docId)}/segmentation/toc`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        part_id: viewerState.partId,
        toc_pages: _tocPagesFromInput(),
        use_llm: !!useLlm,
        reference_text: useLlm ? _llmReferenceText() : null,
        force_provider: useLlm ? llmSel.force_provider : null,
        force_model: useLlm ? llmSel.force_model : null,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    if (!data.toc_pages.length) {
      proposeState.toc = null;
      if (summary) summary.textContent = "없음 (쪽 번호를 직접 넣어 보세요)";
      return null;
    }
    proposeState.toc = { pages: data.toc_pages, entries: data.entries };
    if (summary && (useLlm || !summary.textContent || summary.textContent === "찾는 중…"))
      summary.textContent = `${data.toc_pages.join(",")}쪽 · ${data.entries.length}항목 (${proposeState.tocSource})`;
    const input = document.getElementById("comp-toc-pages");
    if (input && !input.value) {
      input.value = data.toc_pages.join(",");
      proposeState.tocRaw = input.value;
    }
    if (data.meta?.error) showToast(`LLM 실패로 규칙 추출을 썼습니다: ${data.meta.error}`, "warning");
    return proposeState.toc;
  } catch (e) {
    if (summary) summary.textContent = `실패 — ${e.message}`;
    return null;
  }
}

/**
 * 신호 목록의 체크 상태 + 참고·억제 칸 → 이 문헌의 segmentation_rules (D-116).
 *
 * 스위치 신호(날짜·○권점·卷頭·짧은 행·행갈음·내려쓰기)는 signals.*로, 어휘 행은
 * title_words·head_words로 간다. 목록에 없는 스위치(예: bbox가 없어 세지 못한 내려쓰기)는
 * 적지 않는다 — 빠진 키는 켜진 것이라(normalize_rules) L2가 생기면 저절로 살아난다.
 * origin: 권고 그대로면 "induced", 사람이 하나라도 바꿨으면 "manual".
 */
function _rulesFromForm() {
  const suppress = (document.getElementById("comp-rules-suppress")?.value || "")
    .split("\n")
    .map((w) => w.trim())
    .filter(Boolean);
  const maxChars = Number(document.getElementById("comp-rules-maxchars")?.value || 14);
  const reference = _llmReferenceText(); // ①의 글 — 해제·아는 것이 함께 저장된다
  // 바탕은 초안 규칙(없으면 저장본) — 목록에 없는 스위치·min_confidence·옛 판심 목록을 잃지 않는다.
  // use_date·use_layout(옛 굵은 스위치)은 버린다: 이제 signals가 낱낱이 적히고, 남겨 두면
  // normalize_rules가 그것으로 하위 스위치를 다시 끈다.
  const saved = signalState.draft || signalState.data?.saved_rules || {};
  const signals = { ...(saved.signals || {}) };
  const lists = Object.fromEntries(_LIST_TOGGLES.map((t) => [t, []]));
  let indent_alone = false;
  let touched = signalState.touched;
  for (const row of _signalRows()) {
    const on = signalState.checked.has(row.id);
    if (row.toggle.startsWith("signals.")) signals[row.toggle.slice(8)] = on;
    else if (on && _LIST_TOGGLES.includes(row.toggle) && row.value && !lists[row.toggle].includes(row.value)) lists[row.toggle].push(row.value);
    else if (on && row.toggle === "indent_alone") indent_alone = true;
    if (row.manual || on !== !!row.recommended) touched = true;
  }
  signals.toc = document.getElementById("comp-toc-use")?.checked !== false; // 목차 줄 = signals.toc (D-122)
  const induced = signalState.data?.furniture || [];
  const furniture = [...new Set([...(saved.furniture || []), ...induced])];
  const { use_date, use_layout, origin, ...rest } = saved; // eslint-disable-line no-unused-vars
  return {
    ...rest,
    signals,
    ...lists,
    indent_alone,
    furniture,
    suppress,
    max_title_chars: maxChars,
    reference_text: reference,
    toc_llm: !!document.getElementById("comp-toc-llm")?.checked,
    origin: touched ? "manual" : "induced",
  };
}

function _rulesToForm(rules) {
  const s = document.getElementById("comp-rules-suppress");
  const m = document.getElementById("comp-rules-maxchars");
  if (s) s.value = (rules?.suppress || []).join("\n");
  const tocLlm = document.getElementById("comp-toc-llm");
  if (tocLlm && rules && typeof rules.toc_llm === "boolean") tocLlm.checked = rules.toc_llm;
  const mark = document.getElementById("comp-toc-llm-mark");
  if (mark) mark.hidden = !(tocLlm && tocLlm.checked);
  const tocUse = document.getElementById("comp-toc-use");
  if (tocUse && rules) tocUse.checked = rules.signals?.toc !== false; // 안 적힌 스위치는 켜진 것
  if (m) m.value = rules?.max_title_chars || 14;
  // ①의 글: 저장된 reference_text를 넣는다 — 단 이 문헌에서 사람이 이미 쓰고 있는 글은 덮지 않는다
  // (규칙을 다시 읽는 일은 「권고대로」·적용 뒤에도 일어난다). 다른 문헌으로 갔으면 그 문헌의 것으로.
  const r = document.getElementById("comp-llm-say");
  if (r) {
    const saved = rules?.reference_text || "";
    const tag = `${viewerState.docId}/${viewerState.partId}`;
    if (signalState.refTag !== tag || !r.value.trim() || r.value === signalState.lastReference) r.value = saved;
    signalState.refTag = tag;
    signalState.lastReference = saved;
    _updateReferenceCount();
    if (!r._countBound) {
      r.addEventListener("input", _updateReferenceCount);
      r._countBound = true;
    }
  }
}

/**
 * 해제 글자수를 알려 준다. 길면 《골라서 넘긴다》는 것도 함께.
 *
 * 왜 필요한가: 한국고전종합DB 해제는 2만 자가 넘는다(운양집 23,894자 실측). 통째로 붙여
 * 넣는 것이 맞는데, 그러면 《너무 길어서 잘리지 않나》가 걱정된다. 저장은 통째로 하고
 * 프롬프트에 넣을 때만 권별 서술을 골라 8,000자로 간추린다는 것을 여기서 알린다.
 */
function _updateReferenceCount() {
  const r = document.getElementById("comp-llm-say");
  const out = document.getElementById("comp-say-count");
  if (!r || !out) return;
  const n = r.value.length;
  if (!n) {
    out.textContent = "";
  } else if (n <= 8000) {
    out.textContent = `${n.toLocaleString()}자 · 저장은 목록의 「저장」`;
  } else {
    out.textContent = `${n.toLocaleString()}자 — 통째로 저장하고, 모델에는 권별 내용이 있는 데를 골라 넘깁니다 · 저장은 목록의 「저장」`;
  }
}

/**
 * 《지금 경계》 — 이미 저장된 경계를 편성 탭에도 띄운다.
 *
 * 왜 필요한가: 편성 탭을 열면 「경계 제안」을 누르기 전까지 화면이 비어 있었다. 저장된 것은
 * 사이드바 「내용」에만 있어서, 양쪽이 어긋나 보이고 《매번 새로 제안해서 적용해야 하나》로
 * 읽혔다(사용자 지적 2026-09-04). 제안은 《새로 훑어 보는 것》이고, 이미 한 일은 여기 있다.
 *
 * 사이드바와 같은 것을 가리킨다 — 행을 누르면 같은 단위가 골라지고(unit-selected) 그 쪽으로 간다.
 */
async function _renderCurrentBoundaries() {
  const list = document.getElementById("comp-current-list");
  const stats = document.getElementById("comp-current-stats");
  if (!list) return;
  if (!viewerState.docId || !viewerState.partId) {
    list.innerHTML = '<div class="placeholder">문헌과 권을 고르면 지금 경계가 보입니다.</div>';
    if (stats) stats.textContent = "";
    return;
  }
  try {
    const q = `part_id=${encodeURIComponent(viewerState.partId)}`;
    const res = await fetch(
      `/api/documents/${encodeURIComponent(viewerState.docId)}/boundaries?${q}`,
    );
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    const rows = (data.boundaries || []).filter((b) => b.status !== "deprecated");
    compState.currentBoundaries = rows;
    // 깊이별 수 — 역할은 화면에서 물러났다(D-092 덧붙임 2026-09-11)
    const byLevel = rows.reduce((a, b) => {
      const lv = Number(b.level) || 2;
      a[lv] = (a[lv] || 0) + 1;
      return a;
    }, {});
    if (stats) {
      stats.textContent = rows.length
        ? `${rows.length}개 — ` +
          Object.keys(byLevel)
            .sort((x, y) => Number(x) - Number(y))
            .map((lv) => `${lv}단 ${byLevel[lv]}`)
            .join(" · ")
        : "";
    }
    list.innerHTML = "";
    if (!rows.length) {
      list.innerHTML =
        '<div class="placeholder">아직 경계가 없습니다. 「자동으로 나누기」로 세우거나, 사이드바 「내용」의 《＋ 경계 넣기》로 첫 경계를 놓으세요.</div>';
      return;
    }
    const selected = typeof currentUnitId === "function" ? currentUnitId() : null;
    for (const b of rows) {
      const row = document.createElement("div");
      row.className = "comp-cur-row" + (b.id === selected ? " is-selected" : "");
      row.dataset.unitId = b.id;
      const lv = Number(b.level) || 2;
      const title = document.createElement("span");
      title.className = "comp-cur-title";
      const mark = lv <= 1 ? "▣ " : lv >= 3 ? "· " : "";
      const stale = b.anchor_status === "stale";
      title.textContent = `${stale ? "⚠ " : ""}${mark}${b.title || "(제목 없음)"}`;
      if (stale) title.classList.add("comp-cur-stale");
      const meta = document.createElement("span");
      meta.className = "comp-cur-meta";
      const p0 = b.start ? b.start.page : null;
      const p1 = b.end ? b.end.page : null;
      const pages = p0 == null ? "" : p1 && p1 !== p0 ? `${p0}~${p1}쪽` : `${p0}쪽`;
      meta.textContent = `${lv}단 · ${pages}`;
      row.appendChild(title);
      row.appendChild(meta);
      row.title = stale
        ? "확정본이 바뀐 뒤 자리를 못 찾았습니다 — 사이드바 「내용」에서 ▲▼로 옮겨 주세요"
        : "누르면 그 기사로 갑니다 (사이드바 「내용」과 같은 선택)";
      row.addEventListener("click", () => {
        // 사이드바와 같은 것을 가리킨다 — 트리 행을 눌렀을 때와 똑같이 동작한다
        const tree = document.querySelector(
          `#contents-tree .contents-block[data-block-id="${CSS.escape(b.id)}"]`,
        );
        if (tree) tree.click();
        list.querySelectorAll(".comp-cur-row.is-selected").forEach((el) => {
          el.classList.remove("is-selected");
        });
        row.classList.add("is-selected");
      });
      list.appendChild(row);
    }
  } catch (e) {
    list.innerHTML = `<div class="placeholder">지금 경계를 읽지 못했습니다: ${_escHtml(e.message)}</div>`;
  }
}

/**
 * 편성 흐름의 입구 (D-116·D-122) — 탭을 열면 스스로 돈다. 단추가 아니다.
 *
 * 순서: 전문에서 신호를 센다(규칙만) → 목차 쪽을 찾는다(규칙만). 아무것도 저장하지 않는다.
 * 후보는 스스로 펼치지 않는다(D-168) — 목록은 평소에 저장된 경계를 보이고, 「후보 보기」·「자동으로
 * 나누기」·LLM 길을 눌렀을 때만 《고르는 중》이 된다. 이미 고르는 중이거나 그 단추가 세기를 기다리고
 * 있으면(flowState.wantPropose) 끝에서 후보를 다시 센다.
 * 입력: force(같은 문헌·권이어도 다시 셀 것인가). 출력: 없음.
 */
async function _startFlow(force) {
  if (!viewerState.docId || !viewerState.partId) return;
  if (!force && (_signalsCurrent() || flowState.loading)) return;
  // 다른 문헌·권으로 갔으면 펼쳐 둔 후보는 그 책의 것이 아니다
  if (proposeState.review && (proposeState.docId !== viewerState.docId || proposeState.partId !== viewerState.partId)) _exitReview();
  flowState.loading = true;
  try {
    // 다른 문헌·권이면 전 책의 목차 쪽 번호가 이어지면 안 된다
    const tocInput = document.getElementById("comp-toc-pages");
    if (tocInput && (proposeState.docId !== viewerState.docId || proposeState.partId !== viewerState.partId)) tocInput.value = "";
    if (proposeState.llm && (proposeState.llm.docId !== viewerState.docId || proposeState.llm.partId !== viewerState.partId)) proposeState.llm = null;
    proposeState.tocRaw = null;
    proposeState.data = null;
    proposeState.toc = null;
    proposeState.selected = new Set();
    proposeState.anchor = null;
    const list = document.getElementById("comp-propose-list");
    _parkRowTools(); // 목록을 비우기 전에 도구를 거둔다 — 안 그러면 함께 지워진다
    if (list) list.innerHTML = '<div class="placeholder">전문을 세는 중…</div>';
    const summary = document.getElementById("comp-toc-summary");
    if (summary) summary.textContent = "찾는 중…";
    _renderTalk(null);
    // 목차는 신호 세기의 1단이다(D-117). 제안에 넘길 항목 목록은 _detectToc(규칙)가 만든다 —
    // 둘이 같은 규칙(detect_toc_pages·extract_toc_entries_rule)을 쓰므로 어긋나지 않는다.
    await Promise.all([_loadSignals(), _detectToc(false)]);
    if (!_signalsCurrent()) return;
    flowState.loading = false; // 아래 _proposeBoundaries가 다시 이리로 돌아오지 않게
    if (flowState.wantPropose || proposeState.review) {
      flowState.wantPropose = false;
      await _proposeBoundaries();
    }
  } finally {
    flowState.loading = false;
    flowState.wantPropose = false;
  }
}

/* ── 고르는 중 (D-168) ── */

/** 후보를 목록 자리에 펼친다 — 저장된 목록과 그 줄 도구는 composition-list.js가 감춘다. */
function _enterReview() {
  proposeState.review = true;
  const rv = document.getElementById("comp-review");
  if (rv) rv.hidden = false;
  if (typeof compListSetReview === "function") compListSetReview(true);
}

/**
 * 고르는 중을 끝낸다(취소·저장 뒤·다른 권으로 감). 아무것도 저장하지 않는다.
 * 체크·고른 줄·바꾼 깊이는 버린다. LLM 답(proposeState.llm)과 찾아 넣은 목차 자리(located)는
 * 남긴다 — 다시 「후보 보기」를 누르면 그대로 합쳐진다(비용을 들인 답을 취소 한 번에 잃지 않게).
 */
function _exitReview() {
  _parkRowTools(); // 목록을 비우기 전에 도구를 거둔다
  proposeState.seq++; // 오고 있는 응답이 있으면 버린다
  proposeState.review = false;
  proposeState.data = null;
  proposeState.source = null;
  proposeState.base = null;
  proposeState.stale = false;
  proposeState.autoRules = null;
  proposeState.checked = new Set();
  proposeState.selected = new Set();
  proposeState.levels = new Map();
  proposeState.roles = new Map();
  proposeState.anchor = null;
  const list = document.getElementById("comp-propose-list");
  if (list) list.innerHTML = "";
  const stats = document.getElementById("comp-propose-stats");
  if (stats) stats.textContent = ""; // 「문턱 아래 보기」 같은 단추도 함께 거둔다
  for (const id of ["comp-review", "comp-escalate-panel", "comp-preview-out"]) {
    const el = document.getElementById(id);
    if (el) el.hidden = true;
  }
  const un = document.getElementById("comp-toc-unmatched");
  if (un) un.style.display = "none";
  if (typeof compListSetReview === "function") compListSetReview(false);
  _refreshApplyState();
}

/**
 * `_planApply`에 줄 선택지 — 「(앞부분)」 구간(첫 체크 앞에 남는 글)을 세울 것인가.
 * 세우는 것은 「후보 보기」로 **처음** 나눌 때뿐이다. 자동으로 나누기는 세우지 않고(D-167 때와 같게),
 * 저장된 경계가 이미 있으면 세우지 않는다 — 안 그러면 자동으로 나눈 책에서 「후보 보기」만 눌러도
 * 《새로 1개》가 떠서 《아무것도 안 건드리면 아무 일도 없다》가 거짓이 된다(D-168).
 */
function _planOpts() {
  const hasSaved = ((proposeState.data || {}).proposals || []).some((p) => p.boundary_id);
  return { noFront: proposeState.source === "auto" || hasSaved };
}

/**
 * 저장할 때 함께 보낼 규칙. 「후보 보기」로 센 것이면 ②의 규칙(그 규칙으로 센 후보다),
 * 「자동으로 나누기」면 서버가 새로 찾은 규칙만(없으면 null — 규칙은 건드리지 않는다).
 */
function _rulesToSave() {
  return proposeState.source === "auto" ? proposeState.autoRules : _rulesFromForm();
}

/**
 * 「자동으로 나누기」의 미리 보기 응답을 목록 자리에 펼친다(composition-list.js가 부른다).
 * 응답은 `segmentation/propose`와 같은 모양이다(D-168 1단계) — 같은 줄·같은 도구로 고른다.
 */
// eslint-disable-next-line no-unused-vars
async function compReviewFromAuto(data) {
  const docId = viewerState.docId, partId = viewerState.partId;
  const seq = ++proposeState.seq;
  await _adoptProposals(data, { docId, partId, seq, digest: null, source: "auto" });
}

/**
 * ②의 입력 지문 — 규칙 전체 + 목차 쪽 칸. 입력: (있으면) 규칙. 출력: JSON 문자열.
 * 목적: 후보를 셀 때 보낸 것과 지금 화면을 같은 식으로 견준다. 목차 쪽도 후보를 바꾸므로 든다.
 */
function _formDigest(rules) {
  return JSON.stringify({
    rules: rules || _rulesFromForm(),
    toc: document.getElementById("comp-toc-pages")?.value || "",
  });
}

/**
 * 후보의 자리 키. 입력: 후보. 출력: "쪽:행:글자".
 * 같은 자리에 깊이가 다른 저장 경계가 둘 이상이면 둘째부터는 `dup`(경계 id)이 붙어 따로 선다(D-168) —
 * 예전에는 한 줄로 겹쳐 뒤의 것이 화면에서 사라졌다(체크를 빼도 하나만 지워졌다).
 */
function _propKey(p) {
  return `${p.page}:${p.line_index}:${p.char_offset || 0}` + (p.dup ? `:${p.dup}` : "");
}


/** 저장된 경계 목록이 이 문헌·권의 것인지 확인하고 아니면 읽는다. */
async function _ensureCurrentBoundaries() {
  const tag = `${viewerState.docId}/${viewerState.partId}`;
  if (compState.currentBoundariesTag === tag && Array.isArray(compState.currentBoundaries)) return;
  await _renderCurrentBoundaries();
  compState.currentBoundariesTag = tag;
}

/** 저장된 경계인가(손으로 넣은 것과 구분) — 서버 _is_proposal_boundary와 같은 판정. */
function _isProposalBoundary(b) {
  if ((b.metadata || {}).source === "proposal") return true;
  return (b.kind || "manual") !== "manual";
}

/**
 * 저장된 경계를 고르는 목록의 행으로 합친다(D-122 덧붙임 2). 입력: propose 응답. 출력: 없음(data를 고친다).
 * 같은 자리의 후보가 있으면 그 행에 《지금 경계》 표지를 얹고 제목·역할·깊이는 저장된 것으로(사람이 확정한
 * 것이다). 없으면 행을 더한다. 행 목록(data.lines)에 없는 자리(목차 쪽 등)는 넣지 않는다 — 그런 경계는
 * 「저장」이 건드리지 않는다(replace="listed"는 지목한 id만 지운다).
 */
function _mergeCurrentBoundaries(data) {
  const rows = (compState.currentBoundaries || []).filter((b) => b.status !== "deprecated" && b.status !== "archived");
  if (!rows.length) return;
  const lineKeys = new Set((data.lines || []).map((l) => `${l.page}:${l.line_index}`));
  const byKey = new Map(data.proposals.map((p) => [_propKey(p), p]));
  let joined = 0, added = 0;
  for (const b of rows) {
    const st = b.start || {};
    const page = Number(st.page), line = Number(st.line), off = Number(st.offset || 0);
    if (!lineKeys.has(`${page}:${line}`)) continue;
    const k = `${page}:${line}:${off}`;
    const manual = !_isProposalBoundary(b);
    let cur = byKey.get(k);
    if (cur && cur.boundary_id && cur.boundary_id !== b.id) {
      // 같은 자리의 둘째 저장 경계(깊이가 다르다) — 제 줄을 따로 갖는다
      const p = {
        page, line_index: line, char_offset: off, title: b.title || "", level: b.level || 2,
        role: b.role || "article", kind: b.kind === "volume" ? "volume" : "", reasons: manual ? ["current", "manual"] : ["current"],
        confidence: 1, accepted: true, suppressed: false, boundary_id: b.id, manual, dup: b.id,
      };
      data.proposals.push(p);
      added++;
      continue;
    }
    if (cur) {
      if (!cur.reasons.includes("current")) cur.reasons.push("current");
      if (manual && !cur.reasons.includes("manual")) cur.reasons.push("manual");
      cur.boundary_id = b.id;
      cur.manual = manual;
      cur.title = b.title || cur.title;
      cur.level = b.level || cur.level;
      cur.role = b.role || cur.role;
      cur.confidence = 1;
      cur.accepted = true;
      joined++;
    } else {
      const p = {
        page, line_index: line, char_offset: off, title: b.title || "", level: b.level || 2,
        role: b.role || "article", kind: b.kind === "volume" ? "volume" : "", reasons: manual ? ["current", "manual"] : ["current"],
        confidence: 1, accepted: true, suppressed: false, boundary_id: b.id, manual,
      };
      data.proposals.push(p);
      byKey.set(k, p);
      added++;
    }
  }
  data.proposals.sort((a, b) => a.page - b.page || a.line_index - b.line_index || (a.char_offset || 0) - (b.char_offset || 0));
  data.stats.current = { added, joined };
}

/**
 * ②의 규칙으로 후보를 센다 (D-088). **저장하지 않는다** — propose 라우트는 규칙을 받기만 한다.
 * 입력: 없음(화면 상태). 출력: 없음.
 */
async function _proposeBoundaries() {
  if (!viewerState.docId || !viewerState.partId) {
    showToast("사이드바에서 문헌과 권을 먼저 고르세요.", "warning");
    return;
  }
  const list = document.getElementById("comp-propose-list");
  if (!list) return;
  if (!_signalsCurrent()) {
    flowState.wantPropose = true; // 세고 있는 중이면 그 끝에서, 아니면 새로 세고 나서 여기로 온다
    await _startFlow();
    return;
  }
  _parkRowTools(); // 목록을 비우기 전에 도구를 거둔다
  _enterReview();
  list.innerHTML = '<div class="placeholder">권 전체 확정본을 읽어 경계를 찾는 중…</div>';
  const docId = viewerState.docId;
  const partId = viewerState.partId;
  const seq = ++proposeState.seq;
  const useToc = document.getElementById("comp-toc-use")?.checked !== false;
  // 목차 쪽 칸을 고쳤으면 캐시(proposeState.toc)가 아니라 그 쪽으로 다시 찾는다(Codex 지적)
  const tocRaw = document.getElementById("comp-toc-pages")?.value || "";
  if (useToc && tocRaw !== proposeState.tocRaw) {
    await _detectToc(false);
    if (seq !== proposeState.seq) return;
  }
  const rules = _rulesFromForm();
  const digest = _formDigest(rules); // 《보낸 것》의 지문 — 응답 뒤의 폼이 아니라
  try {
    const res = await fetch(`/api/documents/${encodeURIComponent(docId)}/segmentation/propose`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        part_id: partId,
        rules,
        use_toc: useToc,
        toc: useToc ? proposeState.toc : null,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    // 그 사이 다시 눌렀거나 다른 문헌·권으로 갔으면 이 응답은 버린다
    if (seq !== proposeState.seq || docId !== viewerState.docId || partId !== viewerState.partId) return;
    await _adoptProposals(data, { docId, partId, seq, digest, source: "propose" });
  } catch (e) {
    _parkRowTools();
    list.innerHTML = `<div class="placeholder">${_treeEscHtml ? _treeEscHtml(e.message) : e.message}</div>`;
    _refreshApplyState();
  }
}

/**
 * 받은 후보를 《고르는 중》 상태로 들인다 — 「후보 보기」(propose)와 「자동으로 나누기」(auto)가 같이 쓴다.
 *
 * 체크의 뜻은 하나다(D-168): **체크 = 저장 뒤에 남을 경계.** 두 입구는 처음 체크만 다르다.
 *  - propose: 저장된 경계는 모두 체크(아무것도 안 건드리면 아무 일도 없다). 저장된 것이 없을 때만
 *    확신 후보를 체크한다. 다시 센 경우 전에 있던 자리의 체크는 그대로 둔다.
 *  - auto: 서버가 고른 자리(chosen)와 손으로 넣은 경계를 체크한다. 자동으로 생긴 저장 경계 중
 *    이번에 고르지 않은 것은 체크가 빠진 채 선다 — 예전 미리 보기의 《없어짐》 줄이다.
 * 입력: data(propose 모양의 응답), ctx {docId, partId, seq, digest(보낸 규칙의 지문), source}.
 */
async function _adoptProposals(data, ctx) {
  const { docId, partId, seq, digest, source } = ctx;
  const auto = source === "auto";
  const fresh = () => seq === proposeState.seq && docId === viewerState.docId && partId === viewerState.partId;
  if (!auto) {
    _mergeLlmProposals(data, docId, partId); // 모델이 가리킨 자리(D-125)는 규칙 후보와 같은 목록에 선다
    _mergeLocatedProposals(data, docId, partId); // 사람이 찾아 넣은 목차 자리도(D-122 덧붙임)
  }
  // 저장된 경계가 바탕이다(D-122 덧붙임 2) — 사이드바 「내용」과 같은 것을 본다
  await _ensureCurrentBoundaries();
  if (!fresh()) return;
  _mergeCurrentBoundaries(data);
  const hasSaved = data.proposals.some((p) => p.boundary_id);
  const same = !auto && proposeState.docId === docId && proposeState.partId === partId;
  const prevKeys = same && proposeState.data ? new Set(proposeState.data.proposals.map(_propKey)) : null;
  const hasToc = !!(data.toc && data.toc.matches && data.toc.matches.length);
  // 체크: 전에 있던 자리는 그대로, 새 자리는 기본(목차가 있는 책은 목차 항목만 — 날짜·형식 후보는
  // 목차 없는 일기류를 위한 것이다. 「전체」로 언제든 넓힐 수 있다)
  const checked = new Set();
  for (const p of data.proposals) {
    const k = _propKey(p);
    if (p.suppressed) continue; // 억제한 자리는 체크에서 빠진다 — 남으면 저장은 되고 화면만 꺼진다(Codex 지적)
    if (auto) {
      if (p.boundary_id ? p.manual || p.chosen : p.chosen) checked.add(k);
    } else if (prevKeys && prevKeys.has(k)) {
      if (proposeState.checked.has(k)) checked.add(k);
    } else if (p.boundary_id) checked.add(k); // 저장된 경계는 처음부터 체크 — 아무것도 안 건드리면 아무 일도 없다
    else if (!hasSaved && p.accepted && (!hasToc || _isTocProposal(p) || _isLlmProposal(p))) checked.add(k);
  }
  const keys = new Set(data.proposals.map(_propKey));
  const keep = (map) => new Map([...map].filter(([k]) => keys.has(k)));
  proposeState.data = data;
  proposeState.docId = docId;
  proposeState.partId = partId;
  proposeState.rulesDigest = digest;
  proposeState.source = source;
  proposeState.base = data.base || null;
  proposeState.stale = false;
  proposeState.autoRules = auto ? data.suggested_rules || null : null;
  proposeState.checked = checked;
  proposeState.levels = same ? keep(proposeState.levels) : new Map();
  proposeState.roles = same ? keep(proposeState.roles) : new Map();
  proposeState.selected = same ? new Set([...proposeState.selected].filter((k) => keys.has(k))) : new Set();
  _enterReview();
  // 《바뀐 것》의 기준은 따로 들고 있지 않는다 — 늘 《지금 저장된 경계》(compState.currentBoundaries)와
  // 체크를 `_planApply`로 견준다(2026-10-05: 저장된 경계가 없을 때 accept 후보를 세던 옛 기준이
  // 저장과 어긋났다)
  _renderProposals();
  _refreshApplyState();
}

// 근거 토큰 → 사람 말 (양수 신호는 초록, 감점은 붉게)
const _REASON_LABELS = {
  date: ["날짜", "pos"], mark: ["○ 표지", "pos"], short_line: ["짧은 행", "pos"], indent: ["내려쓰기", "pos"],
  same_day: ["같은 날", "pos"], month_rolled: ["달 넘김", ""], long_line: ["긴 행", "neg"],
  no_title_word: ["어휘 없음", "neg"], same_day_repeat: ["같은 날짜 되풀이", "neg"],
  word_in_clause: ["문장 속 어휘", "neg"], date_jump: ["날짜 역행", "neg"], suppressed: ["억제", "neg"],
  volume_repeat: ["卷 되풀이(판심)", "neg"], furniture: ["판심·엽수", "neg"],
  date_wrap: ["행 넘긴 날짜", "pos"], after_short: ["행갈음 시작", "pos"],
  indent_shallow: ["얕은 들여쓰기 → 묶음", ""], indent_deep: ["깊은 들여쓰기 → 조각", ""],
  "llm:structure": ["LLM 구조", "pos"],
  "jev:structure": ["판정 모델", "pos"],
  "toc:jev": ["목차·판정 모델", "pos"],
};
function _reasonChip(r) {
  let label = r, cls = "";
  if (r === "current") { label = "지금 경계"; cls = "current"; }
  else if (r === "manual") { label = "손으로 넣음"; cls = "current"; }
  else if (r === "toc:located") { label = "목차·찾아 넣음"; cls = "pos"; }
  else if (r === "toc:jev") { label = "목차·판정 모델"; cls = "pos"; }
  else if (r.startsWith("toc:")) { label = `목차 ${r.slice(4)}`; cls = "pos"; }
  else if (r.startsWith("volume:")) { label = `卷 ${r.slice(7)}`; cls = "pos"; }
  else if (r.startsWith("title_word:")) { label = `어휘 ${r.slice(11)}`; cls = "pos"; }
  else if (r.startsWith("head_word:")) { label = `행머리 ${r.slice(10)}`; cls = "pos"; }
  else if (r.startsWith("head_template:")) { label = `행머리 꼴 ${r.slice(14)}`; cls = "pos"; }
  else if (r.startsWith("tail_template:")) { label = `행끝 꼴 ${r.slice(14)}`; cls = "pos"; }
  else if (_REASON_LABELS[r]) [label, cls] = _REASON_LABELS[r];
  const s = document.createElement("span");
  s.className = `prop-reason ${cls}`;
  s.textContent = label;
  return s;
}

/** 목차 대응이거나 卷 표제 — 《목차 항목만》 기본 선택에서 살아남는 것들. */
function _isTocProposal(p) {
  if (p.kind === "volume") return true; // 卷이 빠지면 트리에 묶음이 없다
  return (p.reasons || []).some((r) => r.startsWith("toc:"));
}

/** 후보 하나의 (역할, 깊이) — 사람이 바꾼 깊이가 있으면 그것. 역할은 화면에 없고 서버로 보내는 값일 뿐이다. */
function _propRoleLevel(p) {
  const k = _propKey(p);
  return {
    role: proposeState.roles.get(k) ?? p.role ?? "article",
    level: proposeState.levels.get(k) ?? p.level ?? 2,
  };
}

/** 고르는 목록 머리 줄: 행 수·후보·체크 + 문턱 아래 보기. */
function _updateStats() {
  const data = proposeState.data;
  const stats = document.getElementById("comp-propose-stats");
  if (!data || !stats) return;
  const nCur = data.proposals.filter((p) => p.boundary_id).length;
  stats.textContent = `${data.stats.lines}행 · ` + (nCur ? `지금 경계 ${nCur} · ` : "") + `후보 ${data.proposals.length} · 체크 ${proposeState.checked.size}` +
    (data.stats.suppressed ? ` · 억제 ${data.stats.suppressed}` : "") +
    (data.stats.llm ? ` · LLM ${data.stats.llm.added + data.stats.llm.joined}` : "");
  // 판정 모델의 애매한 대역(Jev 1차 거름망) — 버리지도 확정하지도 않은 자리. 체크 해제로 서고,
  // 고르는 일은 사람이 한다. 문턱 아래(규칙 후보)와 섞지 않는다: 이쪽은 《모델이 반쯤 가리킨 자리》다
  const escalated = data.proposals.filter(_isEscalated).length;
  if (escalated) {
    const eg = document.createElement("button");
    eg.type = "button";
    eg.className = "text-btn";
    eg.style.cssText = "font-size:11px; margin-left:6px;";
    eg.textContent = proposeState.showEscalate ? `애매한 후보 ${escalated}개 숨기기` : `애매한 후보 ${escalated}개 보기`;
    eg.title = "판정 모델의 확률이 가운데(확신하지 못한) 자리 — 체크하지 않은 채로 보입니다";
    eg.addEventListener("click", () => {
      proposeState.showEscalate = !proposeState.showEscalate;
      _renderProposals();
    });
    stats.appendChild(eg);
    // 2차 판정(D-137) — 앱은 모델을 부르지 않는다. 글을 복사해 사람이 고른 채팅 LLM에 붙인다
    const ex = document.createElement("button");
    ex.type = "button";
    ex.className = "text-btn";
    ex.style.cssText = "font-size:11px; margin-left:6px;";
    const st = proposeState.escExport;
    ex.textContent = st && st.chunks.length > 1
      ? `애매한 후보 내보내기 ${st.next + 1}/${st.chunks.length}`
      : "애매한 후보 내보내기";
    ex.title = "지시문과 후보를 클립보드에 복사합니다 — 채팅 LLM(Claude·ChatGPT 등)에 붙여 넣고 답을 「판정 들이기」에 붙이세요. 100개씩 나눕니다.";
    ex.addEventListener("click", _exportEscalate);
    stats.appendChild(ex);
    const im = document.createElement("button");
    im.type = "button";
    im.className = "text-btn";
    im.style.cssText = "font-size:11px; margin-left:6px;";
    im.textContent = "판정 들이기";
    im.addEventListener("click", () => _toggleEscalateImport(true));
    stats.appendChild(im);
    const nNo = data.proposals.filter((p) => _isEscalated(p) && p.second === "no").length;
    if (nNo) {
      const hn = document.createElement("button");
      hn.type = "button";
      hn.className = "text-btn";
      hn.style.cssText = "font-size:11px; margin-left:6px;";
      hn.textContent = proposeState.hideSecondNo ? `2차 아니오 ${nNo}개 보기` : `2차 아니오 ${nNo}개 숨기기`;
      hn.addEventListener("click", () => {
        proposeState.hideSecondNo = !proposeState.hideSecondNo;
        _renderProposals();
      });
      stats.appendChild(hn);
    }
  }
  // 문턱 아래 후보는 기본으로 숨긴다 — 보이는 목록은 《승인 후보》여야 읽힌다
  const rejected = data.proposals.filter((p) => !p.accepted && !_isEscalated(p)).length;
  if (rejected) {
    const tg = document.createElement("button");
    tg.type = "button";
    tg.className = "text-btn";
    tg.style.cssText = "font-size:11px; margin-left:6px;";
    tg.textContent = proposeState.showRejected ? `문턱 아래 ${rejected}개 숨기기` : `문턱 아래 ${rejected}개 보기`;
    tg.addEventListener("click", () => {
      proposeState.showRejected = !proposeState.showRejected;
      _renderProposals();
    });
    stats.appendChild(tg);
  }
}

/** 모델이 확률을 준 후보만 확률 내림차순으로. 출력: [키] — 《상위 몇 개》가 이 순서로 자른다. */
function _modelRanked(proposals) {
  return proposals
    .filter((p) => typeof p.prob === "number")
    .slice()
    .sort((a, b) => b.prob - a.prob)
    .map((p) => _propKey(p));
}

/**
 * 「모델 후보 상위 N개」 손잡이 — 확률을 문턱이 아니라 **개수**로 자른다.
 * 왜 개수인가: 사람에게 0.7은 뜻이 없고, 좋은 문턱은 책마다 다르다(실측 2026-09-21).
 * 자른 것은 목록에서 빠지고 체크도 풀린다 — 「저장」이 저장하는 것은 체크된 것뿐이다.
 */
function _renderTopNBar(ranked) {
  const bar = document.getElementById("comp-topn-bar");
  const slider = document.getElementById("comp-topn");
  const note = document.getElementById("comp-topn-note");
  if (!bar || !slider) return;
  bar.hidden = ranked.length === 0;
  if (!ranked.length) return;
  slider.max = String(ranked.length);
  if (proposeState.topN === null || proposeState.topN > ranked.length) proposeState.topN = ranked.length;
  slider.value = String(proposeState.topN);
  if (note) {
    const cut = ranked.length - proposeState.topN;
    const lowest = proposeState.topN ? proposeState.data.proposals.find((p) => _propKey(p) === ranked[proposeState.topN - 1]) : null;
    note.textContent =
      `${proposeState.topN} / ${ranked.length}개` +
      (lowest ? ` · 가장 낮은 확률 ${lowest.prob}` : "") +
      (cut ? ` · 가린 것 ${cut}개(버린 것이 아닙니다)` : "");
  }
  if (!slider.dataset.bound) {
    slider.dataset.bound = "1";
    slider.addEventListener("input", () => {
      proposeState.topN = Number(slider.value);
      _renderProposals();
      _refreshApplyState();
    });
  }
}

/**
 * ①의 어긋남 한 줄 — 규칙과 판정 모델이 얼마나 다른가. **정답 없이 재는 값이다.**
 * 밀도비가 크면 《둘 중 하나가 못 보고 있다》는 뜻이지만 **어느 쪽인지는 말해 주지 않는다**
 * (운양집에서는 규칙이 못 본 것이었지만, 그것은 정답을 봤기 때문에 아는 것이다).
 * 그래서 아무것도 자동으로 바꾸지 않고 사람이 표본을 볼 자리만 알린다.
 * 경계값(2배·80%)은 책 둘에서 나온 임시값이다.
 */
function _renderDivergence(proposals) {
  const box = document.getElementById("comp-divergence");
  if (!box) return;
  // 모델이 《찾은》 자리는 확신 대역(accept)이다. band가 없는 옛 응답만 예전 기준(0.7)으로 센다
  const model = proposals.filter((p) => typeof p.prob === "number" &&
    (p.band ? p.band === "accept" : p.prob >= 0.7));
  if (!model.length) {
    box.hidden = true;
    return;
  }
  const rule = proposals.filter((p) => p.accepted && !_isLlmProposal(p));
  const modelKeys = new Set(model.map((p) => _propKey(p)));
  const agreed = rule.filter((p) => modelKeys.has(_propKey(p))).length;
  const ratio = rule.length ? model.length / rule.length : Infinity;
  const pct = rule.length ? Math.round((agreed / rule.length) * 100) : 0;
  const far = rule.length === 0 || ratio >= 2 || pct < 80;
  box.hidden = false;
  box.classList.toggle("is-far", far);
  const ratioText = rule.length ? `${ratio.toFixed(1)}배` : "규칙 후보 없음";
  box.textContent = far
    ? `규칙이 찾은 자리 ${rule.length} · 모델이 찾은 자리 ${model.length} — 두 길이 많이 다릅니다(${ratioText}, 합의 ${pct}%). 표본 몇 쪽을 먼저 보세요.`
    : `규칙이 찾은 자리 ${rule.length} · 모델이 찾은 자리 ${model.length} — 두 길이 대체로 같습니다(${ratioText}, 합의 ${pct}%).`;
}

/**
 * 애매한 후보 내보내기 (D-137). 지시문 + 후보(앞 4행·뒤 2행 문맥, 확률 없음)를 100개씩 글 덩어리로 받아
 * 한 번 누를 때마다 다음 덩어리를 클립보드에 복사한다(단추에 《1/3》). **앱은 모델을 부르지 않는다** —
 * 사람이 고른 채팅 LLM에 붙여 넣는다. 목록이 바뀌면(다시 판정·체크 변화와 무관, 애매한 자리 자체가 바뀌면)
 * 처음부터 다시 받는다.
 */
async function _exportEscalate(ev) {
  if (ev) ev.stopPropagation();
  const data = proposeState.data;
  if (!data) return;
  const esc = data.proposals.filter(_isEscalated);
  const key = `${viewerState.docId}|${viewerState.partId}|` + esc.map((p) => _propKey(p)).join(",");
  const out = document.getElementById("comp-escalate-out");
  let st = proposeState.escExport;
  try {
    if (!st || st.key !== key) {
      const res = await fetch(`/api/documents/${encodeURIComponent(viewerState.docId)}/segmentation/escalate/export`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          part_id: viewerState.partId,
          candidates: esc.map((p) => ({ page: p.page, line_index: p.line_index })),
        }),
      });
      const d = await res.json();
      if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
      st = proposeState.escExport = { key, chunks: d.chunks, next: 0 };
    }
    const chunk = st.chunks[st.next];
    let copied = true;
    try {
      await navigator.clipboard.writeText(chunk.text);
    } catch (_e) {
      copied = false; // 클립보드 권한이 없으면 붙여 넣기 칸에 글을 띄워 손으로 복사하게 한다
    }
    _toggleEscalateImport(true);
    if (!copied) {
      const ta = document.getElementById("comp-escalate-answer");
      if (ta) { ta.value = chunk.text; ta.select(); }
    }
    if (out) out.textContent = copied
      ? `묶음 ${chunk.label} 복사됨(후보 ${chunk.ids.length}개${chunk.tag ? ` · 표지 ${chunk.tag}` : ""}) — 채팅 LLM에 붙여 넣고, 답을 위 칸에 붙인 뒤 「들이기」`
      : `클립보드를 쓸 수 없어 묶음 ${chunk.label}을 칸에 띄웠습니다 — Ctrl+C로 복사해 채팅 LLM에 붙인 뒤, 칸을 비우고 LLM의 답(표지 ${chunk.tag || "없음"})만 붙이세요. 이 글을 그대로 들이면 거부됩니다`;
    st.next = (st.next + 1) % st.chunks.length;
    _updateStats();
  } catch (e) {
    if (out) { _toggleEscalateImport(true); out.textContent = `내보내기 실패: ${e.message}`; }
  }
}

/** 붙여 넣기 칸을 연다/닫는다. 단추는 한 번만 묶는다. */
function _toggleEscalateImport(open) {
  const panel = document.getElementById("comp-escalate-panel");
  if (!panel) return;
  panel.hidden = !open;
  if (panel.dataset.bound) return;
  panel.dataset.bound = "1";
  document.getElementById("comp-escalate-import-btn")?.addEventListener("click", _importEscalate);
  document.getElementById("comp-escalate-load-btn")?.addEventListener("click", _loadSavedEscalate);
  document.getElementById("comp-escalate-close-btn")?.addEventListener("click", () => _toggleEscalateImport(false));
}

/**
 * 판정 들이기 (D-137). 서버가 답을 내보낸 후보에 대조한다(없는 id 거부·빠진 id 누락·모양 틀림 건너뜀).
 * 결과는 **체크 제안**뿐이다: 《예》 → 체크(대역은 그대로 escalate, 《2차: 예》 표시), 《아니오》 → 체크 해제 +
 * 《2차: 아니오》 표시. 저장은 「저장」.
 */
async function _importEscalate() {
  const out = document.getElementById("comp-escalate-out");
  const ta = document.getElementById("comp-escalate-answer");
  const text = ta ? ta.value : "";
  if (!text.trim()) { if (out) out.textContent = "답을 먼저 붙여 넣으세요"; return; }
  try {
    const res = await fetch(`/api/documents/${encodeURIComponent(viewerState.docId)}/segmentation/escalate/import`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ part_id: viewerState.partId, answer_text: text }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    const applied = _applySecondVerdicts(d.verdicts || {});
    const c = d.counts || {};
    if (out) {
      out.textContent = `${_secondYesText(c.yes || 0, applied)} · 아니오 ${c.no || 0} · 누락 ${c.missing || 0} · 거부 ${c.rejected || 0}` +
        (c.malformed ? ` · 모양 틀림 ${c.malformed}` : "") +
        (d.rejudged ? ` · 다시 판정 ${d.rejudged}` + (d.flipped ? `(뒤집힘 ${d.flipped})` : "") : "") +
        (d.parse_status === "no_json" ? " — 답에서 JSON을 찾지 못했습니다" : "") +
        (applied.absent ? ` · 지금 목록에 없는 자리 ${applied.absent}` : "") +
        (d.remaining ? ` · 아직 답 없는 후보 ${d.remaining}` : "") +
        (d.warnings?.length ? ` — 경고: ${d.warnings.join(" / ")}` : "");
      out.title = [
        d.unknown_ids?.length ? `거부한 id: ${d.unknown_ids.slice(0, 30).join(", ")}` : "",
        d.missing_ids?.length ? `누락 id: ${d.missing_ids.slice(0, 30).join(", ")}` : "",
      ].filter(Boolean).join("\n");
    }
    if (ta && (c.yes || c.no)) ta.value = "";
  } catch (e) {
    if (out) out.textContent = `들이기 실패: ${e.message}`;
  }
}

/** Claude 세션이 CLI로 들인 판정(서고 메모)을 불러와 같은 체크 제안으로 세운다. */
async function _loadSavedEscalate() {
  const out = document.getElementById("comp-escalate-out");
  try {
    const res = await fetch(`/api/documents/${encodeURIComponent(viewerState.docId)}/segmentation/escalate?part_id=${encodeURIComponent(viewerState.partId)}`);
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    const v = d.verdicts || {};
    const applied = _applySecondVerdicts(v);
    if (out) out.textContent = Object.keys(v).length
      ? `저장된 판정 ${Object.keys(v).length}개 — ${_secondYesText(applied.yes, applied)} · 아니오 ${applied.no}` +
        (applied.absent ? ` · 지금 목록에 없는 자리 ${applied.absent}` : "")
      : "저장된 판정이 없습니다";
  } catch (e) {
    if (out) out.textContent = `불러오기 실패: ${e.message}`;
  }
}

/**
 * 2차 판정을 지금 고르는 목록의 애매한 후보에 얹는다. 입력: {id: {start, conf}}.
 * 출력: {yes, no, absent, checked, hidden} — yes는 《예》 답을 얹은 자리 수, checked는 그 가운데 **그린 뒤에도
 * 실제로 체크된** 수, hidden은 「상위 N」 손잡이가 가려 체크가 풀린 수.
 * 왜 따로 세는가: _renderProposals가 손잡이 밖 후보의 체크를 푼다. 예전에는 《예 N》만 말해 사람이 N개가
 * 체크된 줄 알았는데 실제 체크는 그보다 적었다(「저장」은 체크된 것만 저장한다).
 * 애매한 후보(_isEscalated)에만 얹는다 — 확신 후보·규칙 후보의 체크를 2차 답이 바꾸지 않는다.
 */
function _applySecondVerdicts(verdicts) {
  const data = proposeState.data;
  const r = { yes: 0, no: 0, absent: 0, checked: 0, hidden: 0 };
  if (!data) return r;
  const byId = new Map();
  for (const p of data.proposals) {
    if (_isEscalated(p) && !(p.char_offset > 0)) byId.set(`p${p.page}-L${p.line_index}`, p);
  }
  const yesKeys = [];
  for (const [id, v] of Object.entries(verdicts)) {
    const p = byId.get(id);
    if (!p) { r.absent++; continue; }
    p.second = v.start === "yes" ? "yes" : "no";
    p.secondConf = typeof v.conf === "number" ? v.conf : null;
    const k = _propKey(p);
    if (p.second === "yes") { proposeState.checked.add(k); r.yes++; yesKeys.push(k); }
    else { proposeState.checked.delete(k); r.no++; }
  }
  if (r.yes || r.no) proposeState.showEscalate = true; // 제안을 얹었으면 보이게 한다
  _renderProposals();
  _refreshApplyState();
  for (const k of yesKeys) {
    if (proposeState.checked.has(k)) r.checked++;
    else r.hidden++; // 그리면서 손잡이가 체크를 풀었다
  }
  return r;
}

/** 《예》 결과 조각 — 답의 《예》 수와 실제로 체크된 수를 함께. 입력: 답의 예 수, _applySecondVerdicts 결과. */
function _secondYesText(nYes, applied) {
  if (!nYes) return "예 0";
  if (applied.checked === nYes) return `예 ${nYes}(체크 ${applied.checked})`;
  return `예 ${nYes}(체크 ${applied.checked}` +
    (applied.hidden ? ` · 「상위 N」에 가려 체크 안 됨 ${applied.hidden}` : "") + ")";
}

/**
 * 고르는 목록 후보 목록. 체크 = 경계가 될 것, 행 선택(Shift 범위·Ctrl 하나씩) = 한꺼번에 고칠 것.
 * 행마다 있던 역할 select·깊이 input·「억제」 단추는 없앴다 — 몇백 개를 하나씩 만지지 않는다(D-122).
 */
function _renderProposals() {
  const data = proposeState.data;
  const list = document.getElementById("comp-propose-list");
  if (!data || !list) return;
  _updateStats();
  // 목차 신호 요약 (D-089)
  const tocSummary = document.getElementById("comp-toc-summary");
  const unmatchedBox = document.getElementById("comp-toc-unmatched");
  if (data.toc && data.toc.entries?.length) {
    const n = data.toc.entries.length;
    const m = data.toc.matches?.length || 0;
    if (tocSummary)
      tocSummary.textContent =
        `${data.toc.pages.join(",")}쪽 · ${n}항목 중 ${m} 대조` +
        (proposeState.tocSource ? ` (${proposeState.tocSource})` : "");
    if (unmatchedBox) _renderUnmatchedToc(unmatchedBox, data.toc.unmatched || []);
  } else {
    if (tocSummary && !proposeState.toc) tocSummary.textContent = "없음";
    if (unmatchedBox) unmatchedBox.style.display = "none";
  }
  _parkRowTools(); // 목록을 지우기 전에 도구를 거둔다
  const ranked = _modelRanked(data.proposals);
  _renderTopNBar(ranked);
  _renderDivergence(data.proposals);
  // 상위 N 밖의 모델 후보는 가리고 체크도 푼다 — 「저장」이 저장하는 것은 체크된 것뿐이다
  const hidden = new Set(ranked.slice(proposeState.topN === null ? ranked.length : proposeState.topN));
  for (const k of hidden) proposeState.checked.delete(k);
  list.innerHTML = "";
  proposeState.visible = [];
  if (!data.proposals.length) {
    list.innerHTML =
      '<div class="placeholder">경계 후보가 없습니다. 아래 「규칙·목차」에서 규칙을 더 켜거나 어휘를 더해 「후보 보기」를 누르세요.</div>';
    _renderBatchBar();
    _updateCheckAll();
    return;
  }
  for (const p of data.proposals) {
    const k = _propKey(p);
    if (hidden.has(k)) continue; // 손잡이가 가린 모델 후보
    if (!p.accepted && !proposeState.checked.has(k) &&
        !(_isEscalated(p) ? proposeState.showEscalate : proposeState.showRejected)) continue;
    // 2차 판정이 《아니오》라 한 자리는 손잡이로 가린다 — 체크된 것(사람이 다시 고른 것)은 가리지 않는다
    if (proposeState.hideSecondNo && _isEscalated(p) && p.second === "no" && !proposeState.checked.has(k)) continue;
    proposeState.visible.push(k);
    const row = document.createElement("div");
    row.className = "comp-propose-row" + (p.suppressed ? " suppressed" : "") + (proposeState.selected.has(k) ? " is-selected" : "") + (p.boundary_id ? " is-current" : "");
    row.dataset.key = k;
    // 새로 설 줄은 초록, 없어질 줄(체크를 뺀 저장 경계)은 줄 그음 — 저장하면 무엇이 달라지는지 줄에서 보인다
    const markChange = (on) => {
      row.classList.toggle("is-new", on && !p.boundary_id);
      row.classList.toggle("is-drop", !on && !!p.boundary_id);
    };
    markChange(proposeState.checked.has(k));
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = proposeState.checked.has(k);
    cb.disabled = !!p.suppressed;
    cb.addEventListener("click", (ev) => ev.stopPropagation());
    cb.addEventListener("change", () => {
      if (cb.checked) proposeState.checked.add(k);
      else proposeState.checked.delete(k);
      markChange(cb.checked);
      _updateStats();
      _updateCheckAll();
      _refreshApplyState();
    });
    if (p.boundary_id) cb.title = p.manual ? "저장된 경계(손으로 넣음) — 체크를 빼면 「저장」 때 지웁니다" : "저장된 경계 — 체크를 빼면 「저장」 때 지웁니다";
    const body = document.createElement("div");
    const title = document.createElement("div");
    title.className = "prop-title";
    title.textContent = p.title;
    if (p.reasons.some((r) => r.startsWith("toc:"))) {
      const badge = document.createElement("span");
      badge.className = "prop-badge-toc";
      badge.textContent = p.kind === "volume" ? "목차·권" : "목차";
      title.appendChild(badge);
    }
    if (_isEscalated(p)) {
      const eb = document.createElement("span");
      eb.className = "prop-badge-escalate";
      eb.textContent = typeof p.prob === "number" ? `애매 ${p.prob.toFixed(2)}` : "애매";
      eb.title = "판정 모델이 확신하지 못한 자리 — 맞으면 체크하세요";
      title.appendChild(eb);
      if (p.second) {
        const sb = document.createElement("span");
        sb.className = `prop-badge-second ${p.second === "yes" ? "is-yes" : "is-no"}`;
        sb.textContent = p.second === "yes" ? "2차: 예" : "2차: 아니오";
        sb.title = "붙여 넣은 2차 판정의 제안입니다 — 저장은 「저장」을 눌러야 됩니다" +
          (typeof p.secondConf === "number" ? ` (확신 ${p.secondConf})` : "");
        title.appendChild(sb);
      }
    }
    const meta = document.createElement("div");
    meta.className = "prop-meta";
    const d = p.date || {};
    const dateTxt = d.month || d.day
      ? `${d.ganzhi ? d.ganzhi + " " : ""}${d.month ? d.month + "월" : "?월"} ${d.day ? d.day + "일" : ""}` +
        (d.month_inferred ? (d.month_rolled ? " (달 넘김 추정)" : " (달 물려받음)") : "")
      : "";
    // 행 중간 경계(D-090 2단계): 「○七日」처럼 열 중간에서 날이 바뀌는 판식은 몇째 글자인지도 보인다
    const goto = document.createElement("span");
    goto.className = "prop-goto";
    goto.textContent = `${p.page}쪽 ${p.line_index + 1}행` + (p.char_offset ? ` ${p.char_offset + 1}자째` : "");
    goto.title = "누르면 그 쪽으로 이동";
    goto.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (typeof goToPage === "function") goToPage(p.page);
    });
    meta.appendChild(goto);
    const rest = [dateTxt, p.place ? `장소·상대: ${p.place}` : ""].filter(Boolean).join("  |  ");
    meta.appendChild(document.createTextNode((rest ? "  |  " + rest : "") + "  "));
    for (const r of p.reasons) meta.appendChild(_reasonChip(r));
    body.appendChild(title);
    body.appendChild(meta);
    const right = document.createElement("div");
    right.className = "prop-actions";
    const conf = document.createElement("span");
    const cls = p.confidence >= 0.8 ? "high" : p.confidence >= 0.5 ? "mid" : "low";
    conf.className = `prop-conf ${cls}`;
    conf.textContent = `${Math.round(p.confidence * 100)}%`;
    right.appendChild(conf);
    // 깊이는 글자로만 보이고, 바꾸는 것은 행을 눌러 그 옆 도구에서(역할은 화면에서 물러났다)
    const lvl = document.createElement("span");
    lvl.className = "prop-lvl";
    const rl = _propRoleLevel(p);
    lvl.textContent = `${rl.level}단`;
    lvl.title = "깊이 — 행을 누르면 그 옆에서 바꿉니다";
    right.appendChild(lvl);
    row.appendChild(cb);
    row.appendChild(body);
    row.appendChild(right);
    row.addEventListener("click", (ev) => _selectRow(k, ev));
    list.appendChild(row);
  }
  _renderBatchBar();
  _updateCheckAll();
}

/**
 * 행 선택. 입력: 자리 키·마우스 이벤트. 출력: 없음.
 * 그냥 누르면 그것만, Shift는 앞서 누른 것부터 범위(보이는 순서), Ctrl은 하나씩 더하고 뺀다.
 */
function _selectRow(k, ev) {
  const vis = proposeState.visible;
  proposeState.lastClicked = k;
  if (ev.shiftKey && proposeState.anchor && vis.includes(proposeState.anchor)) {
    const a = vis.indexOf(proposeState.anchor);
    const b = vis.indexOf(k);
    const [lo, hi] = a < b ? [a, b] : [b, a];
    if (!(ev.ctrlKey || ev.metaKey)) proposeState.selected = new Set();
    for (let i = lo; i <= hi; i++) proposeState.selected.add(vis[i]);
  } else if (ev.ctrlKey || ev.metaKey) {
    if (proposeState.selected.has(k)) proposeState.selected.delete(k);
    else proposeState.selected.add(k);
    proposeState.anchor = k;
  } else {
    proposeState.selected = proposeState.selected.size === 1 && proposeState.selected.has(k) ? new Set() : new Set([k]);
    proposeState.anchor = k;
  }
  document.querySelectorAll("#comp-propose-list .comp-propose-row").forEach((el) => {
    el.classList.toggle("is-selected", proposeState.selected.has(el.dataset.key));
  });
  _renderBatchBar();
}

/** 행 옆 도구의 단추에 손을 단다. 도구를 다시 만들었을 때도 부른다. */
function _bindRowTools() {
  for (const [id, fn] of [
    ["comp-batch-apply", _batchChange],
    ["comp-batch-check", () => _batchCheck(true)],
    ["comp-batch-uncheck", () => _batchCheck(false)],
    ["comp-batch-suppress", _batchSuppress],
  ]) {
    const el = document.getElementById(id);
    if (el) el.addEventListener("click", fn);
  }
}

/**
 * 도구 요소를 돌려준다 — 없으면(목록을 innerHTML로 다시 쓰다 함께 지워졌으면) 보관함에 원본 markup으로 다시
 * 만들고 손을 단다. 사용자가 「여기서 시작」·「후보 보기」 뒤에 《도구가 안 뜬다》고 한 버그(2026-09-11)의 안전망.
 */
function _ensureRowTools() {
  let tools = document.getElementById("comp-batch-tools");
  if (tools) return tools;
  const holder = document.getElementById("comp-batch-holder");
  if (!holder || !proposeState.toolsHtml) return null;
  holder.innerHTML = proposeState.toolsHtml;
  tools = document.getElementById("comp-batch-tools");
  _bindRowTools();
  return tools;
}

/** 위 줄의 안내 + 도구를 고른 행 옆에 놓는다. 고른 것이 없으면 도구를 거둔다. */
function _renderBatchBar() {
  const n = proposeState.selected.size;
  const count = document.getElementById("comp-sel-count");
  if (count) count.textContent = n ? `고른 행 ${n}개` : "행을 누르면 그 옆에 고치는 도구가 뜹니다(Shift 범위·Ctrl 하나씩)";
  _placeRowTools();
}

/** 도구를 목록 밖 보관함으로 되돌린다 — 목록을 다시 그리기 전에(innerHTML이 지우면 단추의 이벤트가 사라진다). */
function _parkRowTools() {
  const tools = _ensureRowTools();
  const holder = document.getElementById("comp-batch-holder");
  if (tools && holder && tools.parentElement !== holder) holder.appendChild(tools);
  if (tools) tools.hidden = true;
}

/**
 * 도구를 마지막으로 누른 행 바로 아래에 놓는다(D-122 덧붙임 2). 여러 행을 잡았으면 《N행에:》.
 * 왜: 《선택》이라는 상태를 배우지 않아도, 누른 자리에서 바로 고칠 수 있어야 한다(사용자 지적 2026-09-11).
 */
function _placeRowTools() {
  const tools = _ensureRowTools();
  if (!tools) return;
  const n = proposeState.selected.size;
  const cnt = document.getElementById("comp-batch-count");
  if (cnt) cnt.textContent = n > 1 ? `고른 ${n}행에:` : "이 행에:";
  if (!n) {
    _parkRowTools();
    return;
  }
  let key = proposeState.lastClicked;
  if (!proposeState.selected.has(key)) key = [...proposeState.selected].pop();
  const row = [...document.querySelectorAll("#comp-propose-list .comp-propose-row")].find((el) => el.dataset.key === key);
  if (!row) {
    _parkRowTools();
    return;
  }
  row.insertAdjacentElement("afterend", tools);
  tools.hidden = false;
  // 붙박이 발·머리 줄에 가리지 않게 굴려 보인다(scroll-margin이 그 높이를 안다)
  tools.scrollIntoView({ block: "nearest" });
}

/** 「전체」 체크박스를 보이는 행의 상태에 맞춘다(전부·일부·없음). */
function _updateCheckAll() {
  const el = document.getElementById("comp-check-all");
  if (!el) return;
  const vis = proposeState.visible;
  const n = vis.filter((k) => proposeState.checked.has(k)).length;
  el.checked = vis.length > 0 && n === vis.length;
  el.indeterminate = n > 0 && n < vis.length;
}

/** 보이는 후보 전부 체크·해제. */
function _checkVisible(on) {
  const data = proposeState.data;
  if (!data) return;
  const suppressed = new Set(data.proposals.filter((p) => p.suppressed).map(_propKey));
  for (const k of proposeState.visible) {
    if (suppressed.has(k)) continue;
    if (on) proposeState.checked.add(k);
    else proposeState.checked.delete(k);
  }
  _renderProposals();
  _refreshApplyState();
}

/** 고른 행의 체크를 한꺼번에. */
function _batchCheck(on) {
  const suppressed = new Set((proposeState.data?.proposals || []).filter((p) => p.suppressed).map(_propKey));
  for (const k of proposeState.selected) {
    if (on && !suppressed.has(k)) proposeState.checked.add(k);
    else if (!on) proposeState.checked.delete(k);
  }
  _renderProposals();
  _refreshApplyState();
}

/** 고른 행의 깊이를 한꺼번에 바꾼다. */
function _batchChange() {
  const raw = document.getElementById("comp-batch-level")?.value || "";
  const level = raw ? Math.max(1, Number(raw) || 1) : null;
  if (level == null) {
    showToast("바꿀 깊이를 적으세요(1부터).", "warning");
    return;
  }
  for (const k of proposeState.selected) proposeState.levels.set(k, level);
  _renderProposals();
  _refreshApplyState(); // 깊이도 《바뀐 것》이다(D-168)
}

/** 고른 행을 억제 목록에 넣고 다시 센다 — 저장은 「저장」이 한다. */
async function _batchSuppress() {
  const data = proposeState.data;
  if (!data || !proposeState.selected.size) return;
  const byKey = new Map(data.proposals.map((p) => [_propKey(p), p]));
  const el = document.getElementById("comp-rules-suppress");
  if (!el) return;
  const cur = el.value.split(/\n/).map((x) => x.trim()).filter(Boolean);
  for (const k of proposeState.selected) {
    const p = byKey.get(k);
    if (!p) continue;
    const text = (data.lines.find((l) => l.page === p.page && l.line_index === p.line_index)?.text || p.title).trim();
    if (text && !cur.includes(text)) cur.push(text);
  }
  el.value = cur.join(String.fromCharCode(10));
  signalState.touched = true;
  proposeState.selected = new Set();
  await _proposeBoundaries();
}

/**
 * 「저장」이 쓸 것을 한 곳에서 계산한다 — 《바뀐 것》과 「저장」의 요청이 **같은 함수**를 쓴다.
 *
 * 왜 하나로 묶는가: 예전 《바뀐 것》은 저장된 경계가 없을 때 《판정의 확신 후보(accept)》를 셌고,
 * 「저장」은 《체크된 후보》를 저장했다. 애매한 후보를 「판정 들이기」나 손으로 체크하면 화면은
 * 《새로 잡히는 자리 27》인데 실제로는 45개가 서는 일이 생겼다(2026-10-05 headless 확인). 체크
 * 상태가 곧 트리다(D-121) — 그러니 미리 보기도 체크에서만 나와야 하고, 두 곳이 따로 계산하면
 * 언젠가 다시 어긋난다.
 *
 * 숫자는 서버와 같은 식으로 센다(composition.py `_span_key`·`_boundary_key`·`_replace_boundaries`):
 *  - 새로 세움 = 구간 중 《같은 자리·같은 깊이》에 살아 있는 경계가 없는 것(서버 insert_boundary가
 *    같은 자리·깊이면 옛것을 돌려주므로 새로 서지 않는다). 깊이만 바꾼 행은 새 경계로 선다 — 서버가
 *    실제로 그렇게 쓰기 때문에 미리 보기도 그렇게 말한다.
 *  - 지움 = 체크를 뺀 저장된 행(drop) 중 살아 있고 구간과 같은 자리·깊이가 아닌 것.
 *  - 체크 앞에 글이 남으면 「(앞부분)」 구간 하나가 더 선다 — 그것도 쓰이므로 센다.
 * 가림(2차 아니오 숨기기·문턱 아래 숨기기)은 화면 표시일 뿐이라 여기에 들어오지 않는다.
 *
 * 깊이(D-168): 저장된 경계의 깊이를 바꾼 줄은 새로 세우지 않고 **제자리에서** 고친다(levels).
 * 예전에는 새 깊이의 구간만 보내 옛 깊이 경계가 남고 하나가 더 섰다. id를 지켜야 그 단위에 단
 * 표점·번역·주석이 따라온다. 그래서 그 줄은 《새로 세움》이 아니라 《깊이 바꿈》으로 센다.
 *
 * 입력: data(propose 응답 + 합친 행), checked(Set 자리 키), boundaries(지금 저장된 경계 배열),
 *       opts {noFront: 「(앞부분)」 구간을 세우지 않는다 — 자동으로 나누기}.
 * 출력: {spans, drop, levels:{경계 id: 깊이}, added:[{page,line_index,title}], removed:[…],
 *        releveled:[{page,line_index,title,from,to}]}. 체크가 하나도 없으면 spans는 빈 배열이고,
 *        저장된 줄이 있었다면 drop에 그것들이 든다(지우기만 하는 저장).
 */
function _planApply(data, checked, boundaries, opts) {
  const empty = { spans: [], drop: [], levels: {}, added: [], removed: [], releveled: [] };
  if (!data || !Array.isArray(data.lines) || !data.lines.length) return empty;
  const lines = data.lines;
  const keyOf = (l) => `${l.page}:${l.line_index}`;
  const pos = new Map(lines.map((l, i) => [keyOf(l), i]));
  const byKey = new Map((data.proposals || []).map((p) => [_propKey(p), p]));
  const picked = [...checked].map((k) => byKey.get(k)).filter(Boolean);
  // 경계 = (행, 행 안 글자 오프셋). 다음 경계가 행 중간이면 이 구간은 같은 행의 그 글자 앞에서 끝난다 (D-090 2단계)
  const starts = picked
    .map((p) => ({ li: pos.get(keyOf(p)), off: p.char_offset || 0, p }))
    .filter((s) => s.li != null)
    .sort((a, b) => a.li - b.li || a.off - b.off);
  const spans = [];
  if (starts.length) {
    const endBefore = (next) =>
      next.off > 0
        ? { page: lines[next.li].page, line_index: lines[next.li].line_index, char_end: next.off }
        : { page: lines[next.li - 1].page, line_index: lines[next.li - 1].line_index, char_end: null };
    if (!(opts && opts.noFront) && (starts[0].li > 0 || starts[0].off > 0)) {
      spans.push({ title: Array.from(lines[0].text.trim()).slice(0, 20).join("") || "(앞부분)", kind: "front", level: 2, role: "article",
        start: { page: lines[0].page, line_index: lines[0].line_index, char_offset: 0 },
        end: endBefore(starts[0]) });
    }
    starts.forEach((s, k) => {
      const end = k + 1 < starts.length
        ? endBefore(starts[k + 1])
        : { page: lines[lines.length - 1].page, line_index: lines[lines.length - 1].line_index, char_end: null };
      const rl = _propRoleLevel(s.p);
      spans.push({ title: s.p.title, kind: s.p.kind || "", level: rl.level, role: rl.role,
        start: { page: lines[s.li].page, line_index: lines[s.li].line_index, char_offset: s.off },
        end });
    });
  }
  // 고르는 목록이 《지금 경계 + 새 후보》이므로 지울 것은 《체크를 뺀 저장된 행》뿐이다(D-122 덧붙임 2). 목록에 없던
  // 경계(행 목록 밖)는 건드리지 않는다
  const drop = (data.proposals || []).filter((p) => p.boundary_id && !checked.has(_propKey(p))).map((p) => p.boundary_id);
  // 서버와 같은 4칸 키(쪽·행·글자·깊이). 깊이가 없으면 卷은 1, 나머지는 2(_span_key)
  const spanKey = (s) => `${s.start.page}:${s.start.line_index}:${s.start.char_offset || 0}:${Number(s.level) || (s.kind === "volume" ? 1 : 2)}`;
  const bKey = (b) => {
    const st = b.start || {};
    return `${Number(st.page) || 0}:${Number(st.line) || 0}:${Number(st.offset) || 0}:${Number(b.level) || 2}`;
  };
  const live = (boundaries || []).filter((b) => b.status !== "deprecated" && b.status !== "archived");
  // 체크된 저장 줄의 깊이를 사람이 바꿨으면 제자리에서 고친다 — 서버가 깊이부터 고친 뒤 구간을 맞춘다
  const liveById = new Map(live.map((b) => [b.id, b]));
  const levels = {};
  const releveled = [];
  for (const s of starts) {
    const b = s.p.boundary_id ? liveById.get(s.p.boundary_id) : null;
    if (!b) continue;
    const to = Number(_propRoleLevel(s.p).level) || 2;
    const from = Number(b.level) || 2;
    if (to === from) continue;
    levels[b.id] = to;
    releveled.push({ page: s.p.page, line_index: s.p.line_index, title: s.p.title || "", from, to });
  }
  const liveKeys = new Set(live.map((b) => (levels[b.id] != null ? bKey({ ...b, level: levels[b.id] }) : bKey(b))));
  const spanKeys = new Set(spans.map(spanKey));
  const dropSet = new Set(drop);
  const added = spans.filter((s) => !liveKeys.has(spanKey(s)))
    .map((s) => ({ page: s.start.page, line_index: s.start.line_index, title: s.title || "" }));
  const removed = live.filter((b) => dropSet.has(b.id) && !spanKeys.has(bKey(b)))
    .map((b) => ({ page: Number(b.start?.page) || 0, line_index: Number(b.start?.line) || 0, title: b.title || "" }));
  return { spans, drop, levels, added, removed, releveled };
}

/**
 * 《바뀐 것》 (D-121 관문): 「저장」하면 정확히 무엇이 서고 무엇이 지워지는지. `_planApply`가 계산한 것을
 * 그대로 그린다 — 미리 보기와 저장이 다른 식을 쓰면 다시 어긋난다(2026-10-05).
 * 체크가 바뀔 때마다(손·판정 들이기·저장된 판정 불러오기·상위 N 손잡이) `_refreshApplyState`가 부른다.
 */
function _renderDiff(plan) {
  const out = document.getElementById("comp-preview-out");
  const data = proposeState.data;
  if (!out) return;
  if (!data || !proposeState.review) {
    out.hidden = true;
    return;
  }
  const { added, removed, releveled } = plan || _planApply(data, proposeState.checked, compState.currentBoundaries, _planOpts());
  if (!added.length && !removed.length && !releveled.length) {
    out.hidden = true;
    return;
  }
  out.hidden = false;
  out.textContent = "";
  const head = document.createElement("div");
  head.className = "comp-preview-head";
  head.textContent = `바뀐 것 — 새로 세울 자리 ${added.length} · 지울 자리 ${removed.length}` +
    (releveled.length ? ` · 깊이 바꿀 자리 ${releveled.length}` : "");
  head.dataset.added = String(added.length); // 검증 스크립트가 글자 대신 읽는 값
  head.dataset.removed = String(removed.length);
  head.dataset.releveled = String(releveled.length);
  head.title = "지금 저장된 경계와 견줍니다. 체크한 것이 그대로 경계가 되므로 「저장」하면 정확히 이대로 됩니다";
  out.appendChild(head);
  const box = document.createElement("div");
  box.className = "comp-preview-list";
  const show = (items, sign) => {
    const sorted = items.slice().sort((a, b) => a.page - b.page || a.line_index - b.line_index);
    for (const p of sorted.slice(0, 12)) {
      const line = document.createElement("div");
      line.className = "comp-preview-row";
      line.textContent = `${sign} ${p.page}쪽 ${p.line_index + 1}행  ${Array.from(p.title || "").slice(0, 30).join("")}`;
      box.appendChild(line);
    }
    if (sorted.length > 12) {
      const more = document.createElement("div");
      more.className = "comp-preview-note";
      more.textContent = `… ${sorted.length - 12}자리 더`;
      box.appendChild(more);
    }
  };
  show(added, "+");
  show(removed, "−");
  show(releveled.map((r) => ({ ...r, title: `${r.from}단 → ${r.to}단  ${r.title}` })), "↕");
  out.appendChild(box);
}

/**
 * 목록 위 막대(고르는 중)와 「저장」 단추의 상태 (D-168 — 옛 ③ 「적용」 단추).
 *
 * 저장을 막는 것 셋:
 *  - 그사이 다른 곳에서 경계가 바뀌었다(stale) — 서버도 지문(base)으로 거절한다.
 *  - ②의 칸이 후보를 셀 때와 다르다 — 사람이 규칙을 고쳐 놓고 옛 후보를 저장하면 《말한 것과 다른 일》이
 *    된다(D-122). 「자동으로 나누기」로 편 후보는 저장된 규칙으로 센 것이라 이 검사를 하지 않는다.
 *  - 「자동으로 나누기」인데 바뀐 것이 없다. 「후보 보기」는 바뀐 경계가 없어도 저장할 수 있다 —
 *    ②에서 고친 규칙만 저장하는 길이다(예전에는 체크가 0이면 막혀 규칙만 저장할 수 없었다).
 * 숫자는 `_planApply` 하나에서 나온다 — 막대·《바뀐 것》·저장 요청이 같은 계획을 본다.
 */
function _refreshApplyState() {
  const btn = document.getElementById("comp-list-save");
  const note = document.getElementById("comp-apply-note");
  const txt = document.getElementById("comp-list-preview-text");
  const bar = document.getElementById("comp-list-preview-bar");
  const data = proposeState.data;
  if (bar) bar.hidden = !proposeState.review;
  if (!proposeState.review || !data) {
    if (btn) btn.disabled = true;
    if (note) note.textContent = "";
    if (txt) txt.textContent = proposeState.review ? "고르는 중 — 후보를 세고 있습니다…" : "";
    _renderDiff();
    return;
  }
  const plan = _planApply(data, proposeState.checked, compState.currentBoundaries, _planOpts());
  const nChange = plan.added.length + plan.removed.length + plan.releveled.length;
  const auto = proposeState.source === "auto";
  const rulesStale = !auto && _formDigest() !== proposeState.rulesDigest;
  const manualKept = (data.proposals || []).filter((p) => p.boundary_id && p.manual && proposeState.checked.has(_propKey(p))).length;
  if (txt) {
    txt.textContent = `고르는 중 — 새로 ${plan.added.length}개 · 없어짐 ${plan.removed.length}개` +
      (plan.releveled.length ? ` · 깊이 바꿈 ${plan.releveled.length}개` : "") +
      (manualKept ? ` · 손으로 넣은 것 ${manualKept}개는 그대로` : "");
    txt.dataset.added = String(plan.added.length); // 검증 스크립트가 글자 대신 읽는 값
    txt.dataset.removed = String(plan.removed.length);
  }
  let why = "";
  if (proposeState.stale) why = "⚠ 그사이 경계가 바뀌었습니다 — 「취소」하고 다시 보세요";
  else if (rulesStale) why = "규칙이 바뀌었습니다 — 「후보 보기」로 다시 세우세요";
  else if (!nChange && auto && !proposeState.autoRules) why = "바뀐 것이 없습니다";
  else if (!nChange && !auto) why = "경계는 그대로입니다 — 저장하면 규칙만 저장합니다";
  if (note) note.textContent = why;
  if (btn) btn.disabled = proposeState.busy || proposeState.stale || rulesStale || (!nChange && auto && !proposeState.autoRules);
  _renderDiff(plan); // 체크가 곧 《바뀐 것》이다 — 저장된 경계가 있든 없든(2026-10-05)
}

/**
 * 해제와 본문의 짧은 행에서 표제 어휘 후보를 뽑는다 (D-092 남은 것).
 *
 * 왜 바로 넣지 않는가: 규칙은 이 문헌의 편집 정책이고 판단은 사람의 것이다(D-080 계열).
 * 후보를 칩으로 보여 주고, 누른 것만 표제 어휘 칸에 붙는다.
 */
async function _suggestRules() {
  const out = document.getElementById("comp-rules-suggest-out");
  if (!out || !viewerState.docId || !viewerState.partId) {
    if (out) out.textContent = "문헌과 권을 먼저 고르세요.";
    return;
  }
  // 모델 이름에는 「kimi-k3:cloud」처럼 콜론이 든다 — 첫 콜론에서만 나누는 공용 함수를 쓴다.
  // 전에는 `split(":")`로 잘라 「kimi-k3」만 보내 Ollama 404가 났다(사용자 실측 2026-09-07).
  const llmSel =
    typeof getLlmModelSelection === "function"
      ? getLlmModelSelection("comp-llm-model-select")
      : { force_provider: null, force_model: null };
  const provider = llmSel.force_provider;
  const model = llmSel.force_model;
  out.textContent = "해제와 본문을 보는 중…";
  try {
    const res = await fetch(
      `/api/documents/${encodeURIComponent(viewerState.docId)}/segmentation-rules/suggest`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          part_id: viewerState.partId,
          reference_text: _llmReferenceText() || null,
          force_provider: provider || null,
          force_model: model || null,
        }),
      },
    );
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    _renderRuleCandidates(d);
  } catch (e) {
    out.textContent = `뽑기 실패: ${e.message}`;
  }
}

function _renderRuleCandidates(d) {
  const out = document.getElementById("comp-rules-suggest-out");
  out.textContent = "";
  const words = d.title_words || [];
  const sup = d.suppress || [];
  if (!words.length && !sup.length) {
    out.textContent = d.error
      ? `뽑지 못했습니다: ${d.error}`
      : `후보가 없습니다 (표본 ${d.sample_count || 0}행). 손으로 적으세요.`;
    return;
  }
  const line = document.createElement("div");
  line.textContent = `표본 ${d.sample_count || 0}행${d.model ? ` · ${d.model}` : ""} — 누르면 넣습니다`;
  out.appendChild(line);
  const add = (text, targetId, isList) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "comp-rules-cand";
    b.textContent = text;
    b.title = isList ? "억제 목록에 넣기" : "신호 목록에 표제 어휘로 넣기 (켜진 채로)";
    b.addEventListener("click", () => {
      if (isList) {
        const el = document.getElementById(targetId);
        if (!el) return;
        const cur = el.value.trim();
        const has = cur.split(/\n/).some((x) => x.trim() === text);
        if (!has) el.value = cur ? cur + "\n" + text : text;
      } else {
        _addWordRow(`tail:${text}`, "title_words", `행 끝 「${text}」 (LLM 후보)`, text);
      }
      b.disabled = true;
    });
    out.appendChild(b);
  };
  for (const w of words) add(w, null, false);
  for (const s of sup) add(s, "comp-rules-suppress", true);
  if (d.note) {
    const n = document.createElement("div");
    n.textContent = d.note;
    out.appendChild(n);
  }
}

/**
 * ① 「말로 넣기」 — 연구자가 쓴 문장을 규칙 변경으로 옮긴다 (D-121 두 번째 입구). 저장하지 않는다.
 *
 * 옮긴 것은 ②의 체크 상태·손으로 넣은 행·참고 칸에 바로 들어가고(_checkFromRules) 고르는 목록이 다시 선다 —
 * 《바뀐 것》이 거기서 보인다. 옮기지 못한 말은 반드시 보인다: 비슷한 칸으로 바꿔치기하면 사람은
 * 말했다고 여기는데 시스템은 다른 일을 한다.
 */
async function _rulesFromWords() {
  const box = document.getElementById("comp-llm-say");
  const said = (box?.value || "").trim();
  const btn = document.getElementById("comp-say-btn");
  if (!said) {
    showToast("이 책에 대해 아는 것을 한 줄 적어 주세요.", "warning");
    if (box) box.focus();
    return;
  }
  if (!_signalsCurrent()) {
    await _startFlow();
    if (!_signalsCurrent()) return;
  }
  const llmSel = typeof getLlmModelSelection === "function" ? getLlmModelSelection("comp-llm-model-select") : {};
  const useToc = document.getElementById("comp-toc-use")?.checked !== false;
  if (btn) btn.disabled = true;
  const docId = viewerState.docId;
  const partId = viewerState.partId;
  _renderTalk({ pending: true });
  try {
    const res = await fetch(
      `/api/documents/${encodeURIComponent(viewerState.docId)}/segmentation/rules-from-words`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          part_id: viewerState.partId,
          said,
          rules: _rulesFromForm(), // 화면의 초안 위에 얹는다 — 저장본이 아니라(Codex 지적)
          use_toc: useToc,
          toc_pages: useToc ? _tocPagesFromInput() : null,
          force_provider: llmSel.force_provider || null,
          force_model: llmSel.force_model || null,
        }),
      },
    );
    const d = await res.json();
    if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
    if (docId !== viewerState.docId || partId !== viewerState.partId) return; // 다른 문헌으로 갔다
    const talk = d.talk || {};
    if (talk.error) {
      _renderTalk({ error: talk.error });
      return;
    }
    if (d.rules) {
      _checkFromRules(d.rules);
      signalState.touched = true;
      _renderSignals();
      _renderVerdict();
    }
    _renderTalk(talk);
    if (d.rules) await _proposeBoundaries();
    else _refreshApplyState();
  } catch (e) {
    _renderTalk({ error: e.message });
  } finally {
    if (btn) btn.disabled = false;
  }
}

// 규칙 칸 이름 → 사람 말 (말로 옮긴 결과를 보일 때)
const _FIELD_LABELS = {
  title_words: "행 끝 어휘", head_words: "행 첫머리 어휘", symbols: "기호", head_templates: "행 첫머리 꼴",
  tail_templates: "행 끝 꼴", suppress: "억제", furniture: "판심·엽수",
  "signals.toc": "목차", "signals.date": "날짜", "signals.mark": "○ 권점 + 날짜", "signals.volume": "卷頭",
  "signals.short_line": "짧은 행", "signals.after_short": "행갈음 뒤", "signals.indent": "내려쓰기",
  indent_alone: "내려쓰기만으로 경계", max_title_chars: "표제 최대 글자수", min_confidence: "최소 신뢰도",
};

/** 「말로 넣기」 결과. 입력: null(감춤) · {pending} · {error} · talk. 출력: 없음. */
function _renderTalk(talk) {
  const out = document.getElementById("comp-talk-out");
  if (!out) return;
  out.textContent = "";
  if (!talk) {
    out.hidden = true;
    return;
  }
  out.hidden = false;
  const line = (text, cls) => {
    const el = document.createElement("div");
    el.className = "comp-talk-row" + (cls ? ` ${cls}` : "");
    el.textContent = text;
    out.appendChild(el);
    return el;
  };
  if (talk.pending) {
    line("말을 규칙 칸으로 옮기는 중…");
    return;
  }
  if (talk.error) {
    line(`옮기지 못했습니다: ${talk.error}`, "is-unsupported");
    return;
  }
  const acc = talk.accepted || [];
  const un = talk.unsupported || [];
  if (!acc.length && !un.length) {
    line("규칙 칸으로 옮길 수 있는 말이 없었습니다.");
    return;
  }
  for (const a of acc) {
    const label = _FIELD_LABELS[a.field] || a.field;
    let text;
    if (a.op === "add") text = `옮김: ${label} 「${a.value}」 더함`;
    else if (a.op === "remove") text = `옮김: ${label} 「${a.value}」 뺌`;
    else text = `옮김: ${label} ${a.value === false ? "끔" : a.value === true ? "켬" : a.value}`;
    if (a.count != null) text += ` · 전문에 ${a.count}번`;
    const el = line(text + (a.count === 0 ? " — 이 책에 없는 말입니다" : ""), a.count === 0 ? "is-zero" : "");
    if (a.why) el.title = a.why;
  }
  if (un.length) {
    // 많으면(해제를 붙여 넣은 뒤) 접어 둔다 — 돌려주되 화면을 덮지 않는다
    const fold = un.length > 3;
    const holder = fold ? document.createElement("details") : out;
    if (fold) {
      const sm = document.createElement("summary");
      sm.className = "comp-talk-row is-unsupported";
      sm.textContent = `옮기지 못한 말 ${un.length} — 참고로만 읽었습니다(펼쳐 보기). 지금 규칙에는 범위·조건이 없습니다`;
      holder.appendChild(sm);
      out.appendChild(holder);
    } else {
      line(`옮기지 못한 말 ${un.length} — 지금 규칙에는 범위·조건이 없습니다`, "is-unsupported");
    }
    for (const u of un) {
      const el = document.createElement("div");
      el.className = "comp-talk-row is-unsupported";
      el.textContent = `「${u.said}」 — ${u.why}`;
      el.title = u.why || "";
      holder.appendChild(el);
    }
  }
  if (talk.note) line(talk.note, "");
  if (acc.length) line("→ ②에 반영했습니다. 위 목록에서 《바뀐 것》을 보고 「저장」하세요.");
}

/**
 * 「저장」 — 체크한 줄로 경계를 세우고(체크를 뺀 저장 경계는 지우고, 깊이는 제자리에서 고치고)
 * 규칙을 함께 저장한다. 한 요청(D-122). 편성 탭의 저장 자리는 여기 하나다(D-168).
 *
 * 구간은 화면에서 다시 계산한다 — 사용자가 체크를 바꾸면 서버의 spans와 달라지기 때문이다.
 * 지문(base)을 함께 보낸다 — 후보를 본 뒤에 다른 곳에서 경계·규칙·확정본이 바뀌었으면 서버가
 * 409로 거절한다(예전 ③ 「적용」에는 이 확인이 없었다).
 * 지울 것이 있으면 그 수(실제 대상)를 dry_run으로 먼저 세어 묻는다.
 */
async function _applyProposals() {
  const data = proposeState.data;
  if (!proposeState.review || !data || proposeState.busy) return;
  if (proposeState.stale) {
    showToast("그사이 경계가 바뀌었습니다 — 「취소」하고 다시 본 뒤 저장하세요.", "warning");
    return;
  }
  const auto = proposeState.source === "auto";
  if (!auto && _formDigest() !== proposeState.rulesDigest) {
    showToast("규칙이 바뀌었습니다 — 「후보 보기」로 후보를 다시 세운 뒤 저장하세요.", "warning");
    _refreshApplyState();
    return;
  }
  // 막대·《바뀐 것》과 같은 함수로 계산한다 — 미리 보기와 저장이 갈라지지 않게(2026-10-05)
  const { spans, drop, levels } = _planApply(data, proposeState.checked, compState.currentBoundaries, _planOpts());
  const rules = _rulesToSave();
  const hasLevels = Object.keys(levels).length > 0;
  if (!spans.length && !drop.length && !hasLevels && rules == null) {
    showToast("바뀐 것이 없습니다.", "warning");
    return;
  }
  const url = `/api/documents/${encodeURIComponent(viewerState.docId)}/segmentation/apply`;
  const post = (extra) =>
    fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        part_id: viewerState.partId, spans, pages: data.pages || null, replace: "listed", drop,
        ...(hasLevels ? { levels } : {}), ...(proposeState.base ? { base: proposeState.base } : {}), ...extra,
      }),
    });
  proposeState.busy = true;
  _refreshApplyState();
  let saved = false;
  try {
    // 무엇을 지우는지 실제 수로 묻는다 — 《손으로 넣은 것도》가 아니라 《M개》.
    // 세지 못했으면 멈춘다 — 확인 없이 지우는 길이 되면 안 된다(Codex 지적)
    if (drop.length) {
      const dryRes = await post({ dry_run: true });
      const dry = await dryRes.json().catch(() => ({}));
      if (dryRes.status === 409) proposeState.stale = true;
      if (!dryRes.ok || dry.dry_run !== true) throw new Error(dry.error || `지울 수를 세지 못했습니다 (HTTP ${dryRes.status})`);
      if (dry.removed) {
        const msg = `새로 ${dry.would_create ?? spans.length}개를 세우고, 지금 경계 중 ${dry.removed}개를 지웁니다.\nGit으로 되돌릴 수 있습니다. 계속할까요?`;
        if (!confirm(msg)) return;
      }
    }
    const res = await post(rules != null ? { rules } : {});
    const result = await res.json().catch(() => ({}));
    if (res.status === 409) proposeState.stale = true;
    if (!res.ok) throw new Error(result.error || `HTTP ${res.status}`);
    const nNew = result.new ?? (result.created || []).length;
    showToast((nNew ? `경계 ${nNew}개 새로 세움` : "새로 세운 경계 없음") + (result.removed ? ` · ${result.removed}개 지움` : "") +
      (result.releveled ? ` · 깊이 ${result.releveled}개 바꿈` : "") +
      (result.role_changed ? ` · 역할 ${result.role_changed}개 바꿈` : "") + (result.rules ? " · 규칙 저장" : ""), "success");
    // 경계는 저장됐는데 규칙 저장만 실패할 수 있다 — 그 사실을 숨기지 않는다
    if (result.rules_error) showToast(result.rules_error, "warning");
    else if (rules != null) _markRulesSaved(result.rules || rules);
    saved = true;
  } catch (e) {
    showToast(`저장 실패: ${e.message}`, "error");
  } finally {
    proposeState.busy = false;
    if (saved) {
      // 고르는 중을 끝내고 저장된 목록으로 돌아간다 — 목록·사이드바 「내용」·《지금 경계》가 다시 읽는다
      _exitReview();
      compState.currentBoundariesTag = null;
      document.dispatchEvent(new CustomEvent("boundaries-changed"));
    } else _refreshApplyState();
  }
}
