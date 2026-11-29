/**
 * 토스트 알림 시스템 — alert() 대체
 *
 * 사용법:
 *   showToast('저장되었습니다', 'success');
 *   showToast('오류가 발생했습니다', 'error');
 *   showToast('주의: 데이터가 없습니다', 'warning');
 *   showToast('처리 중입니다...', 'info');
 *
 * 목적:
 *   alert()는 브라우저 이벤트 루프를 차단하여 연구 흐름을 끊는다.
 *   토스트는 화면 우상단에 잠시 표시되고 자동으로 사라져서
 *   작업을 멈추지 않고도 피드백을 받을 수 있다.
 */

/* global window, document */

(function () {
  "use strict";

  /** 토스트가 표시되는 시간 (밀리초) */
  const DURATION = {
    success: 3000,
    info: 3000,
    warning: 5000,
    error: 7000,
  };

  /** 타입별 아이콘 (SVG) */
  const ICONS = {
    success:
      '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 6L9 17l-5-5"/></svg>',
    error:
      '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="15" y1="9" x2="9" y2="15"/><line x1="9" y1="9" x2="15" y2="15"/></svg>',
    warning:
      '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    info: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>',
  };

  /**
   * 토스트 알림 표시
   *
   * @param {string} message - 표시할 메시지
   * @param {'success'|'error'|'warning'|'info'} type - 알림 유형
   * @param {number} [duration] - 표시 시간 (밀리초). 미지정 시 유형별 기본값
   */
  function showToast(message, type, duration) {
    type = type || "info";
    duration = duration || DURATION[type] || 3000;

    let container = document.getElementById("toast-container");
    if (!container) {
      /* 컨테이너가 없으면 자동 생성 */
      container = document.createElement("div");
      container.id = "toast-container";
      container.className = "toast-container";
      container.setAttribute("aria-live", "polite");
      container.setAttribute("aria-atomic", "false");
      document.body.appendChild(container);
    }

    /* 토스트 요소 생성 */
    const toast = document.createElement("div");
    toast.className = "toast toast-" + type;
    toast.setAttribute("role", "alert");

    const icon = ICONS[type] || ICONS.info;
    toast.innerHTML =
      '<span class="toast-icon">' +
      icon +
      "</span>" +
      '<span class="toast-message">' +
      escapeHtml(message) +
      "</span>" +
      '<button class="toast-close" aria-label="닫기">&times;</button>';

    /* 닫기 버튼 */
    const closeBtn = toast.querySelector(".toast-close");
    closeBtn.addEventListener("click", function () {
      removeToast(toast);
    });

    /* 컨테이너에 추가 (최신이 위로) */
    container.prepend(toast);

    /* 등장 애니메이션 — reflow 후 active 클래스 추가 */
    requestAnimationFrame(function () {
      requestAnimationFrame(function () {
        toast.classList.add("toast-active");
      });
    });

    /* 자동 제거 타이머 */
    const timer = setTimeout(function () {
      removeToast(toast);
    }, duration);

    /* 마우스 올리면 타이머 일시정지 */
    toast.addEventListener("mouseenter", function () {
      clearTimeout(timer);
    });
    toast.addEventListener("mouseleave", function () {
      setTimeout(function () {
        removeToast(toast);
      }, 1500);
    });
  }

  /**
   * 토스트 제거 (퇴장 애니메이션 후 DOM에서 삭제)
   */
  function removeToast(toast) {
    if (toast.classList.contains("toast-removing")) return;
    toast.classList.add("toast-removing");
    toast.addEventListener(
      "animationend",
      function () {
        toast.remove();
      },
      { once: true }
    );
    /* animationend가 실행 안 될 경우 대비 */
    setTimeout(function () {
      if (toast.parentNode) toast.remove();
    }, 500);
  }

  /**
   * HTML 이스케이프 (XSS 방지)
   */
  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = text;
    return div.innerHTML.replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  /* 전역에 노출 */
  window.showToast = showToast;
})();

/**
 * LLM 자동 폴백 알림 문구 (D-143).
 * 입력: 응답 머리 X-CTB-LLM-Fallback 값(퍼센트 인코딩) 또는 null. 출력: 토스트 문구 또는 null.
 *
 * 왜: 앞 순위 공급자가 실패하면 라우터가 다음 순위로 넘어가는데, 예전에는 그 사실이 화면에 남지 않았다.
 * 4월 기본 모델이 반년 동안 실패하는 사이 답은 조용히 3순위(Gemini, 종량 과금)에서 왔다(2026-10-18).
 */
function _llmFallbackNotice(raw) {
  if (!raw) return null;
  let text = raw;
  try {
    text = decodeURIComponent(raw);
  } catch (_) {
    /* 깨진 인코딩이면 받은 그대로 보인다 */
  }
  return `LLM 앞 순위가 실패해 다음 순위로 넘어갔습니다: ${text} — 기본 모델은 설정 「LLM 연결」에서 고릅니다.`;
}

/**
 * git 훅이 커밋을 막았다는 알림 문구 (D-149 후속).
 * 입력: 응답 머리 X-CTB-Commit-Blocked 값(막힌 커밋 수) 또는 null. 출력: 토스트 문구 또는 null.
 *
 * 왜: 표점·현토·번역·주석 저장 라우트 다수가 커밋 결과를 버려, 훅이 커밋을 막아도 화면에는
 * 《저장됨》만 보였다. 파일은 저장됐으니 저장 실패가 아니라, 버전 이력에 안 남았다는 경고다.
 */
function _commitBlockedNotice(raw) {
  if (!raw) return null;
  return (
    "저장은 됐지만 git 훅이 커밋을 막아 이번 변경이 버전 이력에 남지 않았습니다. " +
    "다음 저장 때 다시 커밋을 시도합니다 — 계속되면 그 저장소의 .git/config core.hooksPath 를 확인하세요."
  );
}

/**
 * fetch 응답 하나의 알림 머리(LLM 폴백·막힌 커밋)를 보고 토스트를 띄운다. 머리가 없으면 아무것도 안 한다.
 * 함수로 뺀 까닭: 시험(js_harness)이 fetch 감시 본체를 그대로 돌릴 수 있게.
 */
function _watchResponseNotices(res) {
  if (!res || !res.headers || typeof window.showToast !== "function") return;
  const fallback = _llmFallbackNotice(res.headers.get("X-CTB-LLM-Fallback"));
  if (fallback) window.showToast(fallback, "warning", 12000);
  const blocked = _commitBlockedNotice(res.headers.get("X-CTB-Commit-Blocked"));
  if (blocked) window.showToast(blocked, "warning", 12000);
}

/**
 * 브라우저에 넣어 둔 LLM 키를 요청 머리 값으로 만든다 (llm/credentials.py와 같은 형식).
 * 입력: 없음(localStorage `ctb.llmKeys` = JSON `{프로바이더 id: 키}`). 출력: base64url 문자열 또는 null.
 *
 * 왜 브라우저에 두는가: 다른 기기에서 이 앱을 열면 서버는 서버 주인의 키를 쓰지 않는다. 그 기기의
 * 사람이 자기 키를 쓰려면 요청마다 보내야 하고, 서버는 그 키를 저장하지 않는다.
 * 키를 넣는 화면은 다음 단계다 — 지금은 넣어 둔 것이 있으면 전달만 한다.
 * 모르는 프로바이더 id도 그대로 보낸다(서버가 모양만 본다). 빈 값은 뺀다.
 */
function _llmCredentialHeader() {
  let raw = null;
  try {
    raw = window.localStorage ? window.localStorage.getItem("ctb.llmKeys") : null;
  } catch (_) {
    return null; /* 사생활 보호 모드 등에서 저장소 접근이 막히면 보내지 않는다 */
  }
  if (!raw) return null;
  let obj;
  try {
    obj = JSON.parse(raw);
  } catch (_) {
    return null;
  }
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) return null;
  const clean = {};
  for (const [id, key] of Object.entries(obj)) {
    if (typeof key === "string" && key.trim()) clean[id] = key.trim();
  }
  if (Object.keys(clean).length === 0) return null;
  // UTF-8 바이트 → base64 → base64url(+/ → -_, 끝의 = 없앰). 키는 ASCII지만 형식을 서버와 맞춘다.
  const bytes = new TextEncoder().encode(JSON.stringify(clean));
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/**
 * 이 요청이 **같은 출처의 `/api/`** 로 가는가. 입력: fetch의 첫 인자(문자열·URL·Request). 출력: 참/거짓.
 * 왜: 키는 이 앱 서버에만 보낸다. 다른 출처(외부 사이트·다른 포트)나 정적 파일 경로로는 절대 붙이지 않는다.
 * 주소는 브라우저 규칙(URL)으로 풀어 본다 — `//다른곳/api/`·`/api/../static/` 같은 꼴을 글자로 비교하면 틀린다.
 */
function _isSameOriginApi(input) {
  let href = null;
  if (typeof input === "string") href = input;
  else if (input && typeof input.url === "string") href = input.url; /* Request */
  else if (input && typeof input.href === "string") href = input.href; /* URL */
  if (href === null) return false;
  let u;
  try {
    u = new URL(href, window.location.href);
  } catch (_) {
    return false;
  }
  return u.origin === window.location.origin && u.pathname.startsWith("/api/");
}

/**
 * fetch 인자에 LLM 키 머리를 붙인다 — 같은 출처 `/api/` 이고 넣어 둔 키가 있을 때만.
 * 입력: fetch에 넘긴 인자 배열. 출력: 그대로이거나 머리를 더한 새 인자 배열.
 * 호출부가 같은 머리를 이미 붙였으면 그것을 둔다(설정 화면의 《연결 확인》이 특정 키로 물을 수 있게).
 */
function _withLlmCredentials(args) {
  const input = args[0];
  const init = args[1];
  if (!_isSameOriginApi(input)) return args;
  const value = _llmCredentialHeader();
  if (!value) return args;
  const NAME = "X-CTB-LLM-Credentials";
  if (typeof Request !== "undefined" && input instanceof Request) {
    const req = new Request(input, init);
    if (!req.headers.has(NAME)) req.headers.set(NAME, value);
    return [req];
  }
  const headers = new Headers((init && init.headers) || undefined);
  if (!headers.has(NAME)) headers.set(NAME, value);
  return [input, Object.assign({}, init || {}, { headers })];
}

/**
 * 모든 fetch 응답에서 알림 머리를 본다. 머리가 없는 응답은 그대로 지나간다.
 * 왜 한 곳인가: LLM을 부르는·저장하는 화면이 여럿이라 화면마다 붙이면 새 화면에서 또 빠진다(서버의 미들웨어와 같은 이유).
 * 같은 자리에서 나가는 요청에 LLM 키 머리를 붙인다(_withLlmCredentials) — 같은 이유다.
 */
(function () {
  if (typeof window === "undefined" || typeof window.fetch !== "function" || window.__ctbFallbackWatch) return;
  window.__ctbFallbackWatch = true;
  const origFetch = window.fetch.bind(window);
  window.fetch = async function (...args) {
    let sendArgs = args;
    try {
      sendArgs = _withLlmCredentials(args);
    } catch (_) {
      sendArgs = args; /* 머리를 못 붙여도 요청은 그대로 보낸다 */
    }
    const res = await origFetch(...sendArgs);
    try {
      _watchResponseNotices(res);
    } catch (_) {
      /* 알림이 실패해도 응답은 그대로 돌려준다 */
    }
    return res;
  };
})();
