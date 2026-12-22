# 설계 결정 기록 (DECISIONS.md)

---

## D-001: "IDE"는 비유다 — 프로젝트의 정체성

**날짜**: 2026-02-14
**맥락**: 프로젝트 문서에서 "CJK Classical Text IDE"라고 명명했는데, 이것의 의미를 명확히 할 필요가 있다.

**결정**:

"IDE"는 비유적 표현이다. 개발자가 VSCode 하나에서 코드 편집, 파일 탐색, 터미널, Git, 디버깅, 확장 프로그램을 모두 하듯이, 고전 텍스트 연구자가 **이미지 열람부터 최종 DB 구축까지의 전체 프로세스를 한 곳에서 관리**할 수 있는 통합 작업 환경이 필요하다는 뜻이다.

| VSCode | 이 플랫폼 |
|---|---|
| 파일 탐색기 (Explorer) | 서고 브라우저 — 문서 목록, 권·페이지 탐색 |
| 에디터 (Editor) | 병렬 뷰어 — PDF 이미지 + 텍스트 나란히 |
| 멀티탭 | 층별 탭 — 원문, 교정, 현토, 번역, 주석 |
| 터미널 (Terminal) | Git 이력 패널 — 커밋, diff, 브랜치 |
| 소스 제어 (Source Control) | 의존 추적 — 원본↔해석 변경 감지 |
| 확장 프로그램 (Extensions) | 파서, OCR 엔진, LLM 연동 |
| 설정 (Settings) | 서고 설정, OCR 프로필, 프롬프트 관리 |
| 문제 패널 (Problems) | 검증 결과 — 스키마 오류, 의존 경고 |

**함의**:
- 이 프로젝트의 산출물은 "도구 모음"이 아니라 **하나의 통합 앱**이다
- CLI는 자동화/스크립팅용 보조이고, 주 인터페이스는 GUI다
- UI 설계 시 "연구자가 하루 종일 이 안에서 작업한다"를 전제로 해야 한다

---

## D-002: L3 레이아웃의 Block = OCR 읽기 순서 단위

**날짜**: 2026-02-14
**맥락**: "Block"이라는 단어가 L2/L3과 코어 스키마에서 모두 쓰이는데 혼동의 여지가 있었다. L3의 Block이 정확히 무엇인지 명확히 한다.

**결정**:

L3 레이아웃의 Block은 **OCR이 읽는 순서를 지정하기 위한 영역 단위**다.

고전 텍스트의 한 페이지에는 성격이 다른 영역이 섞여 있다:

```
┌─────────────────────────────────────┐
│  판심제 "蒙求卷上"                    │  ← reading_order: 0 (또는 skip)
├───────┬─────────────┬───────────────┤
│       │             │               │
│ 본문  │  주석       │  주석          │
│ (大字) │  (小字雙行)  │  (小字雙行)    │
│ 세로  │  세로       │  세로          │
│ RTL   │  RTL        │  RTL          │
│       │             │               │
│ [1]   │  [2]        │  [3]          │  ← reading_order
│       │             │               │
├───────┴─────────────┴───────────────┤
│  장차 "第三張"                        │  ← reading_order: 4 (또는 skip)
└─────────────────────────────────────┘
```

OCR 엔진은 이 영역들을 어떤 순서로 읽어야 하는지 모른다. 사람(또는 LLM)이 지정해야 한다.

**LayoutBlock 스키마**:

```json
{
  "block_id": "p01_b01",
  "block_type": "main_text",
  "bbox": [50, 30, 180, 600],
  "reading_order": 1,
  "writing_direction": "vertical_rtl",
  "ocr_config": {
    "engine": "paddleocr",
    "language": "classical_chinese",
    "line_style": "single_line",
    "font_size_class": "large"
  },
  "refers_to_block": null
}
```

**파이프라인에서의 위치**:

```
L1 이미지 (불변)
     │
     ▼
L3 레이아웃 분석 ← 사람 또는 LLM이 이미지 위에 영역을 그린다
  │  "이 사각형은 본문, reading_order 1"
  │  "이 사각형은 주석, reading_order 2"
  │
  ▼
L2 OCR ← 각 블록을 reading_order 순서대로, 블록별 설정으로 OCR 실행
  │
  ▼
L4 사람 교정 ← 블록별로 교정 (본문 따로, 주석 따로)
```

**⚠️ 순서**: v7 기획서에서는 L2(OCR) → L3(레이아웃)이었지만, 실제 작업 흐름은 L3 → L2가 더 자연스럽다. 두 경로 모두 지원:

- **경로 A**: L3 먼저 → L2 블록별 OCR (정밀)
- **경로 B**: L2 전체 OCR 먼저 → L3으로 블록 분류 (빠름, 덜 정밀)

---

## D-003: Block이라는 용어의 세 가지 쓰임 정리

> **일부 바뀜(2026-10-11 정리)**: TextBlock은 D-092·D-093에서 《단위》(경계 목록의 읽기 보기)가 됐다. LayoutBlock·OcrResult 두 이름은 그대로다.

**날짜**: 2026-02-14

| 이름 | 위치 | 정체 | 예시 |
|---|---|---|---|
| **LayoutBlock** | 원본 저장소 L3 | 페이지 이미지 위의 사각형 영역. OCR 읽기 순서 단위. | `p01_b01`, bbox, reading_order |
| **OcrResult** | 원본 저장소 L2 | LayoutBlock 안에서 OCR이 인식한 글자들. | characters: [{char, bbox, conf}] |
| **TextBlock** | 코어 스키마 | 해석 작업의 최소 텍스트 단위 (문장/절/구). | `original_text: "王戎簡要"` |

**관계**:

```
LayoutBlock (L3) → OcrResult (L2) → L4 교정 → TextBlock (코어 스키마)
                                                  └─ source_ref로 원본 추적
```

**명명 규칙** (코드에서):
- `LayoutBlock` — L3의 영역
- `OcrResult` — L2의 인식 결과 (Block이라는 이름 사용하지 않음)
- `TextBlock` — 코어 스키마의 Block

---

## D-004: 층 번호와 실제 작업 순서는 다를 수 있다

**날짜**: 2026-02-14

층 번호(1, 2, 3, 4...)는 **데이터의 추상화 수준**을 나타내지, 반드시 작업 순서를 의미하지 않는다:

- **경로 A**: L3(영역 지정) → L2(블록별 OCR) → L4(교정) — 정밀
- **경로 B**: L2(전체 OCR) → L3(블록 분류) → L4(교정) — 빠름
- **경로 C**: L4(수동 입력) → L3(나중에) — OCR 없이 직접 타이핑

모두 유효한 워크플로우. 앱은 세 경로를 모두 지원해야 한다.

---

## D-005: Block 간 원천 추적 (source_ref)

> **일부 바뀜(2026-10-11 정리)**: `source_ref` 추적은 그대로다. `work_id`는 D-099에서 Work 엔티티와 함께 없어졌다.

**날짜**: 2026-02-14

코어 스키마의 TextBlock은 원본 저장소의 L4 확정 텍스트에서 생성되며, `source_ref`로 자기가 어디서 왔는지를 항상 추적한다:

```json
{
  "id": "<uuid>",
  "work_id": "<uuid>",
  "sequence_index": 1,
  "original_text": "王戎簡要裴楷清通",
  "source_ref": {
    "document_id": "monggu",
    "page": 1,
    "layout_block_id": "p01_b01",
    "layer": "L4",
    "commit": "a1b2c3d"
  }
}
```

---

## D-006: 프로젝트 이름 (미정)

**날짜**: 2026-02-14
**상태**: 미결

v7 섹션 13에 "프로젝트 이름"이 미결 사항으로 남아 있다.
확정: classical-text-browser (고전서지 통합 브라우저)

---

## D-007: 저장소·백업·공유 전략

**날짜**: 2026-02-14
**맥락**: Git을 모르는 연구자에게 Google Drive만 쓰게 하면 되지 않느냐는 질문이 나왔다.

**분석**:

이 플랫폼에서 Git 명령어를 연구자가 직접 치지는 않는다. 앱이 GitPython을 통해 처리한다:
- "저장" 버튼 → 앱이 git commit
- "이전 버전" 버튼 → 앱이 git log + diff
- "변경됨 ⚠️" 경고 → 앱이 git diff --name-only

단, 연구자가 해야 하는 **설정·연동 절차**는 있다 (모두 앱 UI를 통해):
- 초기: "서고 만들기" → 로컬 폴더 선택 → 앱이 git init
- 원격: "원격 연결" → GitHub/GitLab URL 입력 → 앱이 git remote add
- 일상: "동기화" 버튼 → 앱이 git push/pull
- 협업: "서고 가져오기" → URL 입력 → 앱이 git clone

즉 **Git의 개념(저장·이력·동기화)은 이해해야 하지만, 명령어는 몰라도 된다**.

"파일을 어디에 두느냐"와 "이력을 어떻게 관리하느냐"는 별개의 문제:

| 역할 | 수단 | 대체 불가 여부 |
|---|---|---|
| 버전 이력·diff·의존 추적 | Git (내부) | **대체 불가** — 핵심 기능이 의존 |
| 원격 백업·협업 | GitHub / GitLab / Gitea | 교체 가능 |
| 파일 백업·비개발자 공유 | Google Drive | 보조 수단 |
| 실제 작업 | 로컬 폴더 | 필수 (오프라인 퍼스트) |

**결정**:

개발자(혜원) 기본 설정은 세 가지를 모두 사용:

```
[로컬 폴더] ←→ [Git 내부 관리] ←→ [GitHub 원격]
     │
     └── Google Drive 동기화 (백업 + 비개발자 공유)
```

- **로컬**: 실제 작업 공간. 오프라인에서도 완전 동작.
- **Git (내부)**: 앱이 자동으로 관리. 연구자에게 노출 안 됨.
- **GitHub**: git push/pull로 원격 백업 및 협업.
- **Google Drive**: 프로젝트 폴더를 동기화 폴더에 배치. 비개발자 공유용.

**⚠️ Google Drive + .git 충돌 문제**:
Google Drive 동기화 폴더 안에 `.git` 폴더가 있으면 동기화 충돌이 날 수 있다.
배포 시 설치 가이드에서 이 부분을 안내해야 한다 (예: .git을 동기화 제외 설정).

**미결: 비개발자 배포 시나리오**
Git을 모르는 연구자에게는:
- 앱 설치 시 Git을 자동 포함 (내부 번들)
- 또는 Git 없이도 기본 기능(뷰어·편집·저장)은 동작하되, 이력·의존 추적은 비활성
→ Phase 10 이후 배포 단계에서 결정.

---

## D-009: OCR 엔진 플러그인 아키텍처

**날짜**: 2026-02-15
**상태**: 확정

**결정**:

모든 OCR 엔진은 `BaseOcrEngine`을 상속하고, `OcrEngineRegistry`로 등록/조회하며,
`OcrPipeline`을 통해서만 실행한다 (엔진 직접 호출 금지).

| 구성 요소 | 역할 |
|-----------|------|
| `BaseOcrEngine` | 추상 클래스 — `recognize(image_bytes)` 인터페이스 |
| `OcrEngineRegistry` | 엔진 등록/조회/기본 엔진 관리 |
| `OcrPipeline` | L3 bbox → 이미지 크롭 → OCR → L2 JSON 저장 |
| `PaddleOcrEngine` | 기본 엔진 — 오프라인 퍼스트, 한문 세로쓰기 지원 |

**파이프라인 흐름**:
```
L3 LayoutBlock (bbox) → image_utils.crop_block() → OCR 엔진 → OcrBlockResult → L2 JSON
```

**스키마**:
- 입력: `layout_page.schema.json` (L3)
- 출력: `ocr_page.schema.json` (L2)
- `additionalProperties: false` — 스키마에 없는 필드는 저장 금지

**근거**: 파서(BaseFetcher/BaseMapper)와 동일한 플러그인 패턴으로 일관성 유지.
오프라인 퍼스트 원칙 (PaddleOCR는 네트워크 불필요).

---

## D-010: LLM 5단 폴백 아키텍처

> **일부 바뀜(2026-10-11 정리)**: LlmRouter 단일 진입점·Draft→Review·사용량 기록은 그대로다. 순서표는 D-056·D-114·D-134~D-136에서 바뀌었다.

**날짜**: 2026-02-15 (최종 갱신: 2026-05-08)
**맥락**: LLM 호출을 어떤 구조로 관리할 것인가. 프로젝트 초기라 API 키가 없을 수도, 로컬 모델만 쓸 수도, 유료 API를 쓸 수도 있다.

**결정**:

5단 폴백 + 단일 진입점(Router) 아키텍처를 채택한다.

| 순위 | Provider | 특징 |
|------|----------|------|
| 1순위 | Ollama (로컬 gemma4:e4b) | 무료, 멀티모달 |
| 2순위 | OpenAI OAuth | ChatGPT 계정 프록시, API 키 없이 무료 |
| 3순위 | Gemini (Google AI) | 저렴, 비전 포함 |
| 4순위 | OpenAI | 중간 비용, 비전 포함 |
| 5순위 | Anthropic (Claude API) | 최후 폴백 |

**핵심 원칙**:
- **LlmRouter가 유일한 진입점**: 모든 코드는 provider를 직접 호출하지 않고, Router를 통해야 한다
- **Draft → Review → Commit**: LLM 결과는 항상 Draft 상태로 생성. 사람이 검토(accept/modify/reject) 후 확정
- **비교 모드**: 같은 입력을 여러 모델에 보내서 결과를 나란히 비교 가능
- **사용량 추적**: 서고별 llm_usage_log.jsonl에 모든 호출 기록 (무료 포함)
- **force_provider/force_model**: 품질 테스트용 폴백 우회 옵션

**파일 구조**:
```
src/llm/
├── __init__.py          # 공개 API
├── config.py            # 설정 관리 (.env → 환경변수 → 기본값)
├── router.py            # 단일 진입점 (폴백 + 비교)
├── draft.py             # Draft → Review → Commit
├── usage_tracker.py     # JSONL 사용량 추적
├── providers/
│   ├── base.py              # 추상 클래스 + LlmResponse
│   ├── ollama.py            # 1순위 (gemma4:e4b)
│   ├── openai_oauth_provider.py # 2순위
│   ├── gemini_provider.py   # 3순위
│   ├── openai_provider.py   # 4순위
│   └── anthropic_provider.py # 5순위
└── prompts/
    ├── layout_analysis.yaml       # L3 레이아웃 분석
    ├── punctuation.yaml           # L5 표점
    ├── translation.yaml           # L6 번역
    ├── annotation.yaml            # L7 주석
    ├── annotation_dict_stage1.yaml # L7 사전형 주석 1단계
    ├── annotation_dict_stage2.yaml # L7 사전형 주석 2단계
    └── annotation_dict_stage3.yaml # L7 사전형 주석 3단계
```

---

## D-012: 정렬 엔진 — difflib + 이체자 보정

> **일부 바뀜(2026-10-11 정리)**: difflib 글자 정렬은 그대로다. 이체자 보정 정책은 D-080(3층 사전·문헌 승인)으로 바뀌었다.

**날짜**: 2026-02-15
**상태**: 확정

**맥락**: OCR 결과(L2)와 확정 텍스트(L4)를 글자 단위로 대조하는 정렬 엔진이 필요하다.
고전 한문에서는 같은 글자의 다른 자형(이체자, 同字異形)이 흔해서 단순 문자열 비교로는 불충분하다.

**결정**:

`difflib.SequenceMatcher`를 기반으로 한 글자 단위 정렬 + 이체자 사전 보정 방식을 채택한다.

| 구성 요소 | 역할 |
|-----------|------|
| `align_texts()` | 두 텍스트를 글자 단위로 정렬, SequenceMatcher 사용 |
| `VariantCharDict` | 이체자 사전 — 양방향 조회, JSON 파일 기반 |
| `align_page()` | L2 + L4 파일을 읽어 블록별 + 페이지 전체 대조 |
| `_find_best_match_in_ref()` | L4 평문에서 L2 블록에 대응하는 구간을 슬라이딩 윈도우로 탐색 |

**매치 타입** (5종):

| 타입 | 의미 | 예시 |
|------|------|------|
| `exact` | 완전 일치 | 王 ↔ 王 |
| `variant` | 이체자 일치 (사전 등록 필요) | 裴 ↔ 裵 |
| `mismatch` | 불일치 (OCR 오류 또는 원문 차이) | 寬 ↔ 寒 |
| `insertion` | L4에만 존재 (OCR 누락) | — ↔ 清 |
| `deletion` | L2에만 존재 (OCR 오삽입) | 餘 ↔ — |

**L4 블록 매칭 전략**:
L4는 평문 텍스트(.txt)로 블록 경계가 없다. 블록별 대조를 위해:
1. L2 블록 텍스트 길이와 동일한 윈도우로 L4 전체를 슬라이딩 탐색
2. SequenceMatcher.ratio()가 최대인 구간을 해당 블록의 대응 구간으로 결정
3. 2글자 마진 확장을 시도하여 정확도가 올라가면 채택

**근거**:
- difflib은 Python 표준 라이브러리로 의존성 없음
- 이체자 사전은 사용자가 직접 관리 (연구자 도메인 지식 반영)
- GUI에서 불일치 글자 클릭 → 이체자 등록이 가능하여 사전이 점진적으로 풍부해짐

---

## D-013: KORCIS 파서 고도화 — 008 해석 + 판식정보 + OpenAPI 보강

**날짜**: 2026-02-15
**맥락**: Phase 10-4. 기존 KORCIS 파서(HTML 스크래핑 + MARC 팝업)로는 판식정보(printing_info), 간행사항(publishing), 권책수(extent) 등 고서 핵심 서지정보를 채울 수 없었다.

**결정**:

1. **KORMARC 008 고정길이 필드 해석기 추가** — 위치 06(날짜유형), 07-10(연도1), 11-14(연도2), 35-37(언어코드), 38(수정기호)를 코드 테이블로 해석.
2. **판식정보 구조화 추출기 추가** — 정규표현식으로 광곽/행자수/어미/계선/판구/판심제 등을 `printing_info` 스키마 필드로 매핑. 원문은 `summary`에 보존.
3. **KORCIS OpenAPI 보강 경로** — 기존 HTML 스크래핑을 유지하면서, OpenAPI(`nl.go.kr/korcis/openapi/`)를 보조 소스로 추가. FORM_INFO(판식정보), HOLDINFO(소장처)는 OpenAPI에서만 제공.
4. **매퍼 통합** — MARC 260(간행사항→`publishing`), MARC 300(형태사항→`extent`), OpenAPI FORM_INFO(→`printing_info`)를 `map_to_bibliography()`에 반영.
5. **GUI 라이트그레이 테마** — CSS 변수 기반 다크/라이트 테마 전환. `[data-theme="light"]`로 변수 오버라이드, localStorage에 저장, 액티비티 바 하단에 토글 버튼.

**근거**:
- 기존 HTML 스크래핑 경로를 제거하지 않고 보강하여 하위 호환성 유지
- OpenAPI는 API 키 없이도 동작(KORCIS 공식 가이드)
- CSS 변수 기반 테마 전환은 빌드 도구 없는 프로젝트에 적합

---

## 미결 사항 (v7 섹션 13 기반)

## D-014: L5 끊어읽기(표점)·현토 편집기 아키텍처

**날짜**: 2026-02-15
**맥락**: 고전 한문에 구두점(句讀)과 한글 현토(懸吐)를 붙이는 L5 계층 편집기가 필요하다.

**결정**:

1. **before/after 모델**: 표점·현토 모두 `target: {start, end}` + before/after 문자열 삽입 방식.
   원문은 절대 변형하지 않고, 삽입 위치만 기록.
2. **감싸기 부호**: 서명호(《》) 등은 before + after를 동시 지정. 범위 선택이 필요.
3. **표점/현토 분리 저장**: 같은 L5_reading/main_text 디렉토리에 `_punctuation.json`과 `_hyeonto.json` 접미사로 구분.
4. **프리셋 팔레트**: 10종 기본 부호를 `resources/punctuation_presets.json`에 정의. API로 제공.
5. **미리보기 알고리즘**: 글자별 before/after 버퍼를 만들어 `before[i] + char[i] + after[i]` 연결.
   클라이언트/서버 양쪽에서 동일 알고리즘 사용.
6. **LLM Draft**: 표점만 LLM 자동 생성 지원 (현토는 향후). Draft→Review→Commit 패턴 재사용.

**대안**:
- 오프셋 기반 삽입 대신 텍스트 변환 방식 → 원문 변형 발생하므로 불가.
- 표점/현토 통합 파일 → CRUD가 복잡해지므로 분리 채택.

---

## D-015: L6 번역 데이터 모델 + LLM 번역 워크플로우

**날짜**: 2026-02-16
**맥락**: L5 표점으로 분리된 문장 단위의 번역을 관리하는 L6 계층이 필요하다.

**결정**:

1. **문장 단위 번역**: L5 `split_sentences()`로 분리된 문장이 기본 번역 단위.
   표점이 없으면 블록 전체를 하나의 문장으로 취급.
2. **SourceRef 추적**: 각 번역은 `source: {block_id, start, end}`로 원문 위치를 정확히 참조.
   `source_text`에 원문 스냅샷을 보관하여 L4 변경 시 비교 가능.
3. **현토 스냅샷**: `hyeonto_text`에 현토 적용 텍스트를 선택적으로 보존.
   번역 프롬프트에 현토를 포함하면 품질 향상.
4. **상태 생명주기**: `draft → reviewed → accepted`. LLM 결과는 항상 draft로 시작.
5. **Translator 정보**: `type: "llm" | "human"`, `model`, `draft_id`로 번역자 추적.
6. **파일 경로**: `L6_translation/main_text/{part_id}_page_{NNN}_translation.json`
   기존 `.txt` 파일과 `_translation` 접미사로 구분.
7. **Draft→Review→Commit 재사용**: Phase 10-2의 LlmDraft 패턴을 번역에도 적용.

**스키마**: `schemas/interp/translation_page.schema.json`

**대안**:
- 블록 단위 번역 → 문장이 너무 길어 번역 품질 저하. 문장 단위 채택.
- 번역을 L5에 통합 → 표점/현토와 번역은 독립적 작업이므로 분리 채택.

---

## D-016: L7 주석 데이터 모델 + 주석 유형 관리

**날짜**: 2026-02-16
**맥락**: 원문의 인물·지명·용어·전거(고사/출전)에 주석을 다는 L7 계층이 필요하다.

**결정**:

1. **블록 단위 주석 관리**: annotation_page.json은 blocks 배열로 블록별 주석을 묶는다.
   각 블록 안에서 target(start/end)으로 원문 범위를 지정.
2. **유형은 사용자 정의 가능**: 고정 enum이 아니라 annotation_types.json으로 관리.
   기본 프리셋 5종(person, place, term, allusion, note) + custom 확장.
3. **서고별 커스텀 유형**: 기본 프리셋은 resources/에, 사용자 정의는 서고 안에 저장.
   서고를 공유하면 유형도 함께 이동.
4. **상태 생명주기**: L6과 동일한 draft → reviewed → accepted 패턴.
5. **LLM 자동 태깅**: 원문 전체를 LLM에 보내 한번에 태깅. JSON 응답 파싱.
6. **파일 경로**: `L7_annotation/main_text/{part_id}_page_{NNN}_annotation.json`

**스키마**: `schemas/interp/annotation_page.schema.json`

**대안**:
- 주석을 L6에 통합 → 번역과 주석은 독립적 작업이므로 분리 채택.
- 유형을 schema enum으로 고정 → 연구 분야마다 필요한 유형이 다르므로 유연한 관리 채택.

---

## D-017: Git 그래프 — 사다리형 이분 그래프 + Based-On-Original trailer

**날짜**: 2026-02-16
**맥락**: 원본 저장소(L1-L4)와 해석 저장소(L5-L7)의 커밋 이력을
나란히 보여주면, 해석 작업이 어떤 원본 시점을 기반했는지 직관적으로 파악할 수 있다.

**결정**:

1. **Based-On-Original trailer**: 해석 커밋 시 원본 저장소 HEAD hash를 Git trailer로 자동 기록.
2. **이분 그래프 렌더링**: d3.js SVG로 좌측 원본 레인, 우측 해석 레인 + 가로 연결선.
3. **커밋 매칭 이중 전략**: trailer 있으면 explicit, 없으면 타임스탬프 기반 estimated.
4. **간략/상세 뷰 전환**: 기존 커밋 목록(간략) ↔ 사다리형 그래프(상세) 탭 전환.
5. **API**: `GET /api/interpretations/{interp_id}/git-graph` — 해석 저장소 manifest에서 원본 자동 결정.

**스키마**: 응답은 `{original, interpretation, links, pagination}` 구조.

**대안**:
- 단일 타임라인에 모두 합침 → 두 저장소의 독립성이 사라져 거부.
- trailer 없이 타임스탬프만 사용 → 정확도 낮아 명시적 trailer 병행 채택.

---

## D-018: JSON 스냅샷 Export/Import — 교환 형식 설계

> **일부 바뀜(2026-10-11 정리)**: L1 경로 참조·`_source_path`·새 id 발급·두 단계 검증은 그대로다. 형식의 정본은 D-100(exchange 스키마 하나), 원본 층에 경계 등이 더해졌다(B-013).

**날짜**: 2026-02-18
**맥락**: Work(원본 L1-L4 + 해석 L5-L7 + 메타데이터)를 단일 JSON으로
직렬화하여 백업, 복원, 다른 환경 이동을 지원해야 한다.

**결정**:

1. **schema_version**: 모든 스냅샷에 `"schema_version": "1.0"` 포함. 향후 마이그레이션 지원.
2. **L1 이미지 참조만**: 바이너리 미포함, 경로·파일명·크기만 기록. JSON 경량화.
3. **_source_path 메타데이터**: L5-L7 각 JSON에 원본 상대 경로를 기록하여 Import 시 정확한 위치에 복원.
4. **항상 새 Work 생성**: Import 시 타임스탬프 접미사로 새 ID 발급. 기존 데이터 덮어쓰기 방지.
5. **2단계 검증**: errors(import 차단)와 warnings(경고만) 분리. block_id 참조 무결성은 warning.
6. **Export API**: `GET /api/interpretations/{interp_id}/export/json` — Content-Disposition 다운로드.
7. **Import API**: `POST /api/import/json` — Request body에 JSON 직접 전송.

**대안**:
- ZIP 아카이브 (이미지 포함) → 파일 크기 과대, JSON 단순성 상실로 거부.
- Git bundle → 히스토리 불필요한 경우가 더 많아 HEAD 스냅샷만 채택.

---

## D-019: 사전형 주석 (Dictionary Annotation) 아키텍처

**날짜**: 2026-02-20
**맥락**: L7 주석이 단순 태깅(인물/지명/용어 식별 + label/description)만 지원하여,
연구자가 원하는 사전 형식의 체계적 주석이 불가능했다. 표제어, 사전적 의미, 문맥적 의미,
출전을 기록하고, LLM이 4단계에 걸쳐 누적적으로 생성하며, 다른 문헌에서도 참조할 수 있는
독립 사전으로 내보낼 수 있는 시스템이 필요했다.

**결정**:

1. **기존 태깅을 사전으로 확장**: 별도 엔티티가 아니라 기존 Annotation 객체에 `dictionary` 필드 추가.
   기존 UI 유지하면서 사전 필드를 점진적으로 채움. 스키마 v2 (`annotation_page.schema.json`).
2. **v1→v2 lazy migration**: 기존 파일 수정 없이 로드 시점에 기본값 채움. 저장 시에만 v2 형식.
3. **4단계 누적 생성**: (1) 원문→사전항목, (2) 번역→보강, (3) 원문+번역 통합, (4) 사람 검토.
   각 단계가 이전 결과를 enrichment. `generation_history`에 스냅샷 보존.
4. **Stage 3 직행 (일괄 생성)**: 완성된 원문+번역 쌍에서 1→2 건너뛰고 바로 3단계 실행.
   용도: 이미 완성된 작업에서 사전 추출 → 다른 문헌 번역 시 참조.
5. **해석별 독립 사전 + 명시적 내보내기/가져오기**: 각 해석이 자체 사전을 가지며,
   필요 시 JSON으로 내보내기하여 다른 해석에서 가져오기. headword 기반 병합.
6. **참조 사전 자동 매칭 + 사용자 확인**: 가져온 사전의 headword를 원문에서 부분 문자열 검색.
   매칭 결과를 사용자가 체크박스로 선택 → 번역 프롬프트에 참고 사전으로 포함.
7. **번역↔주석 양방향 연동**: 번역 변경 시 `translation_snapshot` 비교로 감지,
   주석 수정 후 "주석 참조 재번역" 수동 트리거. 양방향 모두 사용자가 명시적으로 실행.
   `translation_page.schema.json`에 `annotation_context` 필드 추가 — 번역 시 참조한 주석 ID와 참조 사전 파일명을 기록.
8. **사람이 편집한 항목 보호**: `status == "accepted"` 주석은 LLM이 덮어쓰지 않음.
   LLM 제안은 `generation_history`에만 기록.

**스키마 변경**:
- `annotation_page.schema.json` v1→v2: `dictionary`(DictionaryEntry), `current_stage`, `generation_history`(GenerationStage[]), `source_text_snapshot`, `translation_snapshot` 추가
- `translation_page.schema.json`: `annotation_context`(AnnotationContext) 추가 — `used_annotation_ids`, `reference_dict_filenames`

**새 파일**:
- `src/core/annotation_dict_llm.py` — 4단계 사전 생성 파이프라인
- `src/core/annotation_dict_io.py` — 사전 내보내기/가져오기
- `src/core/annotation_dict_match.py` — 참조 사전 매칭 엔진
- `src/llm/prompts/annotation_dict_stage{1,2,3}.yaml` — 단계별 프롬프트

**대안**:
- 사전을 별도 엔티티로 분리 → 기존 태깅 UI와 이중 관리 부담으로 거부.
- LLM 1회 호출로 사전 생성 → 원문만/번역만 있는 단계에서 활용 불가로 거부.
- 참조 사전 자동 적용 → 연구자 통제권 약화로 거부. 수동 확인 채택.

### 덧붙임(2026-09-12) — 범주 11종·범위·해설: 사용자가 바깥에서 쓰던 프롬프트를 옮김

사용자가 Gemini 등에 직접 쓰던 《전문 한문학자》 프롬프트를 주며 사전 파트에 응용하라고 했다. 그 프롬프트가
이 파이프라인보다 나은 점 넷을 옮겼다. (1) **범주 11종** — Person·Place·Event·Timespan·Object·Record·
ArtWork·Food·Clothing·Concept·Grammar. 전에는 person·place·term·allusion 넷이었고 문법 요소는
《일반 한자 제외》로 빠졌다. `dictionary.category`에 저장하고 주석 `type`은 코드가 범주에서 정한다
(`TYPE_FOR_CATEGORY`: Person→person, Place→place, Record→book_title, Grammar→grammar, 나머지→term) —
모델에게 같은 것을 두 번 묻지 않는다. (2) **scope** — general / this_text_unit. (3) **sense_note** —
독음 주의·문법적 구실·문맥의 깊은 해석(학술적 보충). `notes`(연구자 메모)와 다른 칸이다. (4) 《글의 규모에
맞추어 15개 내외》와 《한문학자》 역할 문장. 세 단계 프롬프트(v2)·스키마(세 칸, 옛 파일은 null)·내보내기/
가져오기·번역 참조 섹션(범주·해설 포함)·편집 폼·카드에 반영했다.

옮기지 않은 것: 그 프롬프트는 표점·사전·번역을 한 번에 XML로 낸다. 여기서는 표점(L5)·번역(L6)·주석(L7)이
층으로 나뉘어 있고 저장 형식이 JSON이며 위치(target)를 글자 인덱스로 받아야 하므로, 한 호출로 합치지 않고
JSON을 유지했다. 모델이 지어낸 범주는 `normalize_dictionary`가 null로 내려 스키마를 깨지 않게 한다.

**같은 날 되던 것을 깨뜨렸다가 고쳤다** — 사용자가 《되던 걸 안 되게 만든 건 아니지?》라고 물어 실제로 돌려 보니
1단계가 0건이었다. 원인 둘. (1) v2 답이 길어져(항목당 630자) Ollama 기본 문맥 창 4,096에 걸려 2,883토큰에서
잘렸고, 잘린 JSON을 파서가 통째로 버렸다(옛 프롬프트는 4,900자에 8건으로 간신히 들어갔다). num_predict를
8,192로 올려도 소용없었다 — 문맥 창이 상한이다. `_gen_options`가 《프롬프트 + 답》이 4,096을 넘으면 num_ctx도
함께 올리고(`DICT_MAX_TOKENS` 8,192), 파서는 잘린 답에서 완성된 항목만 건진다(`_recover_truncated_items`).
(2) 기존 항목을 참고로 보여 주자 모델이 type에 범주 이름(《Place》)을 그대로 적어 화면의 유형과 어긋났다 —
`type_for`가 아는 유형만 받고 아니면 범주에서 정한다. 작은 로컬 모델(gemma4:e4b)이 《15개 내외》를 채우려
「唐高宗」을 唐·高·宗으로 쪼개기도 해서 프롬프트에 《표제어는 어휘 단위, 15개는 상한》을 더했다. 고친 뒤 실제
경로(속몽구 복사본, gemma4:e4b): 한 단위 11건 — 海中三島·魏徴·漢明帝…, 범주·범위·해설 다 채워 저장됨.

---

## D-020: 인용 마크 시스템 (Citation Mark) 아키텍처

**날짜**: 2026-02-20
**맥락**: 연구자가 원문(L4)이나 번역(L6)을 읽으면서 나중에 논문에 인용할 구절을
마크업하고, 마크된 구절에 대해 원문+표점본+번역+주석을 한눈에 보며,
학술 인용 형식으로 내보내는 기능이 필요했다.

**인용 형식**: `著者名, 書名卷數, 작품제목, 관련페이지(부가정보) : 표점된 원문`
예시: `朴趾源, 燕岩集卷2, 答巡使書 25면(韓國文集叢刊252집, 48면) : 若吾所樂者善，而所敬者天也。`

**결정**:

1. **인용 마크는 해석 레이어가 아닌 연구 도구**: L5-L8 해석 데이터와 구분하여
   `{interp_id}/citation_marks/` 별도 디렉토리에 저장.
2. **교차 레이어 해석(resolve)**: 단일 인용 마크에서 L4 원문, L5 표점본, L6 번역,
   L7 주석을 자동으로 통합 조회. SourceRange(block_id, start, end)를 공유 좌표로 사용.
3. **citation_override**: 서지정보(bibliography.json)에서 자동 추출 불가능한
   작품제목·페이지·부가정보를 연구자가 수동 입력하는 필드.
   서지정보 자동값보다 override가 우선.
4. **텍스트 선택 개선**: annotation-editor.js의 `text.indexOf()` 문제를 수정하여
   Selection Range API로 정확한 char offset을 계산. 동일 텍스트 반복 시에도 올바른 위치 추출.
5. **상태 관리**: active(마크 직후) → used(논문에 사용) → archived(폐기).
   라벨과 태그로 마크를 분류.
6. **내보내기**: 선택한 마크들을 학술 인용 형식으로 일괄 변환, 클립보드 복사.
   번역 포함 여부 선택 가능.

**새 파일**:
- `schemas/interp/citation_mark_page.schema.json` — 인용 마크 스키마
- `src/core/citation_mark.py` — CRUD + resolve + format
- `src/app/static/js/citation-editor.js` — 프론트엔드 에디터
- `tests/test_citation_mark.py` — 백엔드 테스트 (15개)

**수정 파일**: `server.py` (7 엔드포인트), `index.html`, `workspace.js`, `workspace.css`

**대안**:
- 인용을 L8(외부참조) 레이어에 저장 → 연구 도구와 해석 데이터의 성격이 다르므로 거부.
- 별도 DB(SQLite)에 저장 → 기존 JSON+Git 아키텍처와 불일치로 거부.

---

## D-021: 범용 에셋 감지 + 다운로드 (Generic Asset Detection)

**날짜**: 2026-02-20
**맥락**: 기존에는 일본 국립공문서관(`archives_jp`)만 PDF 자동 다운로드를 지원했다.
다른 기관 URL에서도 PDF나 이미지 파일을 자동으로 감지하여 다운로드할 수 있어야 한다.

**결정**:

1. **범용 에셋 감지기 신설**: `src/parsers/asset_detector.py` — 파서와 독립된 유틸리티.
   URL에 HEAD 요청을 보내 Content-Type으로 직접 다운로드 가능 여부를 판별하고,
   마크다운에서 PDF/이미지 링크를 정규표현식으로 추출.
2. **이미지 번들→PDF 변환**: 같은 디렉토리의 이미지 2개 이상은 "이미지 번들"로 그룹핑.
   fpdf2 + PIL로 합쳐서 단일 PDF로 변환 (archives_jp 패턴 재사용, 150dpi 가정).
3. **장식 이미지 필터링**: logo, icon, favicon, banner 등 장식 이미지는
   `_DECORATIVE_PATTERNS` 정규표현식으로 자동 제외.
4. **generic_llm 파서 확장**: `supports_asset_download = True` 플래그 추가.
   `list_assets()`와 `download_asset()`을 asset_detector에 위임.
5. **서버 폴백**: `preview-from-url` 엔드포인트에서 파서가 에셋 감지를 지원하지 않더라도
   URL 자체가 PDF/이미지인지 직접 확인하는 폴백 경로 추가.

**에셋 유형**: `pdf`, `image`, `image_bundle`

**새 파일**:
- `src/parsers/asset_detector.py` — 에셋 감지 + 다운로드 유틸리티
- `tests/test_asset_detector.py` — 32개 테스트

**수정 파일**: `src/parsers/generic_llm.py`, `src/app/server.py`, `src/core/document.py`

**대안**:
- 각 파서에 에셋 감지 로직 개별 구현 → 중복 코드, 일관성 결여로 거부.
- 서버 측에서 모든 에셋 감지 → 파서별 특화 로직과 혼재로 거부. 유틸리티 분리 채택.

---

## D-022: GUI에서 서고(Library) 관리

**날짜**: 2026-02-20
**맥락**: 서고 경로(`--library`)는 CLI 인자로만 지정 가능하고, 서버 시작 후 변경할 수 없었다.
GUI에서 서고를 전환·생성·최근 목록 조회할 수 있어야 한다.

**결정**:

1. **앱 설정 파일**: `~/.classical-text-browser/config.json`에 최근 서고 목록 저장.
   서고 경로와 무관한 앱 수준 설정이므로 서고 외부(홈 디렉토리)에 배치.
2. **런타임 서고 전환**: `configure()` 함수를 재호출하여 서고를 동적으로 변경.
   LLM 라우터 캐시를 초기화하여 서고별 `.env` 설정 차이를 반영.
3. **`--library` 선택 인자화**: 미지정 시 마지막 사용 서고를 자동 선택.
   마지막 서고도 없으면 서고 없이 서버 시작 → GUI에서 선택/생성 유도.
4. **프론트엔드 전체 리로드**: 서고 전환 시 `location.reload()`로 상태 초기화.
   부분 갱신보다 안전하고 단순.

**새 API 엔드포인트**:
- `POST /api/library/switch` — 서고 전환 (경로 검증 → configure() → 응답)
- `POST /api/library/init` — 새 서고 생성 (init_library() → configure())
- `GET  /api/library/recent` — 최근 서고 목록 (최대 10개, 최신 순)

**새 파일**:
- `src/core/app_config.py` — 앱 전역 설정 관리

**수정 파일**: `src/app/server.py`, `src/app/__main__.py`,
`src/app/static/index.html`, `src/app/static/js/workspace.js`,
`src/app/static/css/workspace.css`

**대안**:
- 서고 설정을 서고 내부에 저장 → 서고 경로 자체를 기억해야 하므로 불가.
- 서고 전환 시 서버 재시작 → 사용자 경험 저하로 거부. 런타임 전환 채택.

---

## D-023: 휴지통 시스템 (Trash/Restore)

> **일부 바뀜(2026-10-11 정리)**: 휴지통 구조·복원 흐름은 그대로다. 옮기기는 `shutil.move`가 아니라 `os.rename`만
> 쓴다 — 잠금으로 실패하면 《복사 후 지우기》로 넘어가 원본이 반쯤 지워졌다(backlog B-051). 휴지통으로 보내면
> `library_manifest.json` 목록에서 빼고 되돌리면 다시 적는다.

**날짜**: 2026-02-20
**맥락**: 문헌이나 해석 저장소를 삭제할 때 영구 삭제는 위험하다.
복원 가능한 소프트 삭제가 필요하다.

**결정**:

1. **서고 내부 `.trash/` 폴더**: `library/.trash/documents/`와 `.trash/interpretations/`에
   삭제된 항목을 타임스탬프 접두사(`{YYYYMMDD}T{HHMMSS}_{원래ID}`)로 이동.
2. **OS 독립적**: OS 휴지통(Recycle Bin)은 플랫폼마다 API가 달라 사용하지 않음.
   `shutil.move`로 서고 내 이동만 수행.
3. **연관 해석 저장소 경고**: 문헌 삭제 시 해당 문헌을 `source_document_id`로 참조하는
   해석 저장소 목록을 반환하여 프론트엔드에서 경고 표시.
4. **복원**: 타임스탬프 접두사를 제거하고 원래 위치로 `shutil.move`.
   같은 ID가 이미 존재하면 `FileExistsError`.

**API 엔드포인트**:
- `DELETE /api/documents/{doc_id}` — 문헌을 휴지통으로 이동
- `DELETE /api/interpretations/{interp_id}` — 해석 저장소를 휴지통으로 이동
- `GET    /api/trash` — 휴지통 목록
- `POST   /api/trash/{trash_type}/{trash_name}/restore` — 복원

**수정 파일**: `src/core/library.py` (trash_document, trash_interpretation,
list_trash, restore_from_trash 함수 추가), `src/app/server.py`

**대안**:
- 영구 삭제 + 확인 대화상자 → 사용자 실수 시 복구 불가로 거부.
- Git에서 복구 → 대용량 파일(PDF)은 git-lfs라 복잡, 비개발자에게 부적합.

---

## D-024: .git 오염 버그 수정 + 서고 백업

**날짜**: 2026-02-24
**맥락**: `document.py`의 `repo.index.add(["."])`(GitPython 저수준 API)가
`.git/` 내부 파일까지 인덱스에 추가하여, push가 차단되는 버그 발생.
또한 비개발자 연구자가 구글 드라이브 등에 서고를 쉽게 백업할 방법이 없었다.

**결정**:

1. **`repo.index.add(["."])` → `repo.git.add("-A")`**:
   `repo.git.add()`는 실제 git 바이너리를 호출하므로 `.gitignore`를 존중하고
   `.git/` 내부를 절대 추가하지 않음. `interpretation.py`는 이미 이 패턴을 사용 중.
   document.py 5개소, snapshot.py 1개소 수정.

2. **기동 시 자동 건강 검사**: `configure()` 호출 시 모든 저장소의 `.git/` 오염을
   탐지하고 자동 수리. 사용자 확인 불필요.

3. **폴더 그대로 백업 (zip 아닌 복사)**: `shutil.copytree()`로 `.git/` 제외 복사.
   구글 드라이브에 폴더 그대로 넣으면 파일 단위로 열람 가능.

4. **필수/선택 구분 UI**: 서고 경로만 "필수", 백업·원격 저장소는 "선택" 배지 표시.
   "설정하지 않아도 모든 기능이 동작합니다" 안내.

**수정 파일**: `document.py`, `snapshot.py`, `library.py`, `backup.py`(신규),
`app_config.py`, `server.py`, `index.html`, `workspace.js`, `workspace.css`

**대안**:
- `.gitignore`에 `.git` 추가만 → 이미 커밋된 파일은 계속 추적됨, 근본 해결 안 됨.
- zip 백업 → 구글 드라이브에서 파일 단위 열람 불가, 비개발자에게 불편.

---

## D-025: 하단 패널 → 액티비티 바 이동 + 급행 정거장 커밋 뷰

**날짜**: 2026-02-24
**맥락**: 하단 패널의 5개 탭(Git 이력, 검증 결과, 의존 추적, 엔티티, 비고)이
가로로 늘어서 화면을 차지하고, Git 커밋 목록은 교정 저장마다 자동 생성되어
불필요하게 길었다.

**결정**:

1. **하단 패널 전체를 액티비티 바 5개 독립 버튼으로 이동**:
   각 탭을 사이드바 섹션으로 변환. 하단 패널과 리사이즈 핸들 완전 제거.
   메인 영역이 전체 높이를 사용할 수 있게 됨.

2. **Git 사다리형 그래프를 세로 방향으로 재작성**:
   사이드바(260px 폭)에 맞추어 가로→세로 레이아웃으로 전환.
   정렬 방향 토글(최신↑/↓) 버튼 추가.

3. **급행 정거장 커밋 뷰 (Push Milestone)**:
   원격 추적 브랜치의 reflog에서 "update by push" 엔트리를 추출하여,
   push 실행 시점의 커밋만 마일스톤 카드로 표시.
   각 카드에 포함된 커밋 수와 레이어별 요약을 표시.
   기본 ON, 토글로 전체 커밋 펼치기 가능.

**수정 파일**: `index.html`, `workspace.js`, `workspace.css`, `git-graph.js`,
`correction-editor.js`, `interpretation.js`, `document.py`, `git_graph.py`, `server.py`

**대안**:
- 하단 패널 유지 + 탭 개수 축소 → 구조적 변화 없이는 화면 효율 개선 불가.
- 날짜별 그룹 접기 → push 시점이 더 의미 있는 단위.
- git squash 도구 → 이력 파괴 위험, 시각적 요약이 더 안전.

---

- [x] 하단 패널 → 액티비티 바 이동 + 급행 커밋 뷰 → D-025
- [x] 비교 탭 L5 표점/현토 표시 수정 → D-026
- [x] server.py 모놀리스 → 8개 라우터 분할 → D-027

---

## D-026: 비교 탭 L5 표점/현토 표시 수정

> **통째로 대체됨** → D-069·D-070에서 비교 탭을 철거했다(`l5_compare` API·비교 패널이 코드에 없다). 원문은 `git show c8bf1c4:docs/DECISIONS.md`의 이 절.

---

## D-027: server.py 모놀리스 → 8개 라우터 분할

**날짜**: 2026-02-24
**맥락**: server.py가 7,718줄, 158개 라우트, 67개 Pydantic 모델을 담은 모놀리스로 성장.
LLM 컨텍스트 윈도우(500-2,000줄이 적정)를 초과하여 코드 리뷰·수정 시 효율 저하.
3-AI 크로스 리뷰(Claude/Codex/Gemini)에서 공통 1순위로 분할이 권고됨.

**결정**:

1. **도메인별 8개 APIRouter 모듈로 분할**:
   FastAPI의 `APIRouter` 패턴으로, 각 도메인(서고/문헌/해석/LLM·OCR/정렬/독해/주석/버전)을
   독립 파일로 추출. server.py는 ~85줄 조립 파일로 축소.

2. **공유 상태 모듈 `_state.py` 신설**:
   전역 상태(`_library_path`, `_llm_router`, `_llm_drafts`, `_ocr_pipeline`)와
   공유 헬퍼(`_get_llm_router()`, `_resolve_repo_path()`, `_call_llm_text()` 등)를 집약.
   라우터는 `_state.py`에서만 상태를 가져오고, 라우터 간 직접 import 금지.

3. **순환 import 방지**: `_state.py`는 core/llm/ocr 모듈을 lazy import.
   라우터→`_state`→core 단방향 의존만 허용.

4. **하위 호환**: `from app.server import configure, app, _get_llm_router` 경로 유지.
   `__main__.py`, `parsers/generic_llm.py` 등 기존 코드 변경 불필요.

**파일 구조** (2026-04-14 기준):
```
src/app/
├── server.py            ← 앱 생성 + 라우터 마운트 + configure() (~85줄)
├── _state.py            ← 공유 상태 + 헬퍼 (~930줄)
├── __main__.py          ← CLI 진입점
└── routers/
    ├── library.py       ← 서고/설정/백업/휴지통 (15 라우트, ~640줄)
    ├── documents.py     ← 문헌 CRUD/페이지/교정/서지/파서 (32 라우트, ~1,810줄)
    ├── interpretations.py ← 해석 CRUD/레이어/의존/엔티티 (23 라우트, ~1,020줄)
    ├── llm_ocr.py       ← LLM 상태·분석·초안 + OCR (14 라우트, ~830줄)
    ├── alignment.py     ← 이체자 사전/정렬/일괄교정 (17 라우트, ~580줄)
    ├── reading.py       ← L5 표점·현토 + L6 번역 + AI보조 (25 라우트, ~1,150줄)
    ├── annotation.py    ← L7 주석·사전형·인용마크 + AI보조 (34 라우트, ~1,740줄)
    └── version.py       ← Git 그래프/되돌리기/스냅샷 (7 라우트, ~610줄)
```

**검증**: 전체 테스트 476 passed.

**대안**:
- 기능별 분할 (CRUD/LLM/Git) → 도메인 문맥이 파편화되어 거부.
- 마이크로서비스 분리 → 단일 프로세스 아키텍처에 과잉.

---

## D-028: SSE 스트리밍 LLM 호출 + 진행 바 UI

> **일부 바뀜(2026-10-11 정리)**: 스트리밍·진행 바는 그대로다. 《SSE 실패 시 자동 폴백》은 스트림이 **열리기 전**
> 실패에만 한다 — 열린 뒤 실패에도 다시 불러 같은 LLM 호출이 두 번 과금됐다(backlog B-059).

**날짜**: 2026-02-24
**맥락**: LLM 분석(표점·번역·주석)은 10-30초가 걸리는데, 기존 구현은
응답이 올 때까지 UI가 멈춘 것처럼 보였다. 사용자가 진행 상황을 실시간으로
확인할 수 있어야 한다.

**결정**:

1. **SSE(Server-Sent Events) 스트리밍 엔드포인트 추가**:
   - `/api/llm/punctuation/stream` — 표점 생성
   - `/api/llm/translation/stream` — 번역
   - `/api/llm/annotation/stream` — 주석 태깅
   기존 비스트리밍 엔드포인트를 수정하지 않고 `/stream` 접미사로 신설.
   SSE 실패 시 기존 엔드포인트로 자동 폴백.

2. **`_call_llm_text_stream()` 백엔드 함수**:
   `asyncio.Queue`에 `progress`, `complete`, `error` 이벤트를 넣고,
   `StreamingResponse`가 queue에서 꺼내 클라이언트로 전달.
   기존 `_call_llm_text()`를 수정하지 않아 하위 호환성 유지.

3. **Provider별 `call_stream()` 메서드**:
   `base.py`에 추상 메서드 추가, Gemini/Ollama/OpenAI 각각 구현.
   `progress_callback`으로 경과 시간, 토큰 수, 프로바이더명을 전달.

4. **공용 `fetchWithSSE()` 프론트엔드 헬퍼**:
   SSE 스트림 수신 + progress 콜백 + 자동 폴백을 한 함수로 캡슐화.
   표점/번역/주석 에디터에서 공용 사용.

5. **주석 일괄 저장 API**:
   `.../annotations/{block_id}/batch` — AI 태깅 후 N건을 1 POST로 저장.
   기존 N번 왕복 → 1번으로 최적화.

**수정 파일**: `_state.py`, `llm/router.py`, `llm/providers/*.py`,
`routers/annotation.py`, `routers/reading.py`,
`workspace.js`, `punctuation-editor.js`, `translation-editor.js`,
`annotation-editor.js`, `index.html`, `workspace.css`

**대안**:
- WebSocket → SSE보다 복잡하고 양방향이 불필요. 단방향 SSE로 충분.
- 폴링 → 지연이 크고 서버 부하가 높아 거부.

---

## D-029: 인용 내보내기 양식 관리자 (Cite Format Manager)

**날짜**: 2026-02-24
**맥락**: D-020에서 인용 마크의 기본 내보내기 형식을 구현했으나,
학술지마다 인용 양식이 다르다. 연구자가 양식을 정의·저장·재사용할 수 있어야 한다.

**결정**:

1. **양식 라이브러리**: `localStorage`에 양식 프리셋(필드 순서, 구분자, 변환 규칙)을 저장.
   서고 경로와 무관한 사용자 개인 설정이므로 서버가 아닌 브라우저 저장소 사용.
2. **필드 순서 드래그앤드롭**: 인용 필드(저자, 서명권수, 작품면수, 원문, 번역)를
   사용자가 드래그로 재배치. HTML5 Drag and Drop API 사용.
3. **변환 규칙**: 서명호(「」↔〈〉, 『』↔《》) 변환, 따옴표 감싸기 등을
   체크박스로 선택.
4. **액티비티 바 통합**: "인용 양식" 버튼을 액티비티 바에 추가,
   사이드바 패널에서 양식 CRUD.

**새 파일**: `cite-format-manager.js`

**수정 파일**: `citation-editor.js`, `index.html`, `workspace.css`, `workspace.js`

**대안**:
- 서버 측 JSON 파일에 저장 → 서고 간 공유가 필요 없고 개인 설정이므로 localStorage로 충분.
- CSS/HTML 기반 양식 → 구조화된 필드 정의가 필요하므로 JS 객체 기반 채택.

---

## D-030: 전문 편집기 파일 경로 통합 (Layer File Path Reconciliation)

**날짜**: 2026-02-24
**맥락**: D-027(라우터 분할) 후 세 가지 경로 불일치 버그 발견.

1. `_get_resources_dir()`가 `src/resources/`(존재하지 않음)를 가리킴 → 이체자 탭 전체 동작 불가.
2. `core/alignment.py`의 `from src.core.document` → 정식 import 경로가 아님.
3. `get_layer_content()`가 전문 편집기(표점·번역·주석)의 실제 저장 경로를 모름 → 비교 탭 내용 미표시.

**결정**:

1. **`_get_resources_dir()` 경로 수정**: `src/app/routers/alignment.py`에서
   `"..", ".."` → `"..", "..", ".."` (2단계→3단계 상위).
   라우터 분할로 파일 위치가 `src/app/server.py` → `src/app/routers/alignment.py`로
   한 단계 깊어졌기 때문.

2. **import 경로 정규화**: `from src.core.document` → `from core.document`.
   `__main__.py`가 `src/`를 sys.path에 추가하므로 `core.xxx`가 정식 경로.

3. **`_find_specialized_file()` 폴백 탐색 함수 추가**:
   `core/interpretation.py`의 `get_layer_content()`에서 기본 경로에 파일이 없을 때
   전문 편집기가 실제로 사용하는 경로를 탐색:

   | 층 | `_layer_file_path()` 기본 경로 | 전문 편집기 실제 경로 |
   |---|---|---|
   | L5 | `L5_reading/main_text/{pid}_page_{NNN}.json` | `{pid}_page_{NNN}_blk_{BID}_punctuation.json` |
   | L6 | `L6_translation/main_text/{pid}_page_{NNN}.txt` | `{pid}_page_{NNN}_translation.json` |
   | L7 | `L7_annotation/{pid}_page_{NNN}.json` | `L7_annotation/main_text/{pid}_page_{NNN}_annotation.json` |

   기본 경로(`_layer_file_path()`)는 `save_layer_content()`에서도 사용하므로
   변경하지 않고, 읽기 전용 폴백 탐색을 추가.

**수정 파일**: `src/app/routers/alignment.py`, `src/core/alignment.py`, `src/core/interpretation.py`

**교훈**: 리팩토링 시 `__file__` 기반 상대 경로는 파일 이동에 취약.
향후 프로젝트 루트를 `_state.py`에 상수로 등록하는 것을 검토.

---

## D-031: 표점 오프셋 보정 (Display → Original 변환)

> **일부 바뀜(2026-10-11 정리)**: 표시→원문 오프셋 변환 함수는 지금도 쓰인다. 《TextBlock 교정 텍스트 우선》 부분은 D-092·D-096(단위·내용 트리)에서 바뀌었다.

**날짜**: 2026-02-24
**맥락**: 원문에 표점 부호(。！？ 등)를 삽입하여 DOM에 표시하면,
Selection API가 반환하는 문자 오프셋에 표점 문자가 포함되어
원문 기준 `start/end`와 불일치하는 버그 발생.
주석 편집기와 인용 편집기 모두에서 동일 문제.

**결정**:

1. **`_annDisplayOffsetToOriginal()` / `_citeDisplayOffsetToOriginal()` 함수 추가**:
   DOM 표시 위치(표점 포함) → 원문 오프셋(표점 미포함) 변환.
   글자별 before/after 버퍼를 구성하여 표점 문자 수만큼 차감.

2. **교정 텍스트 우선 사용**: TextBlock의 `original_text`는 편성(composition) 시점
   스냅샷이므로, `source_refs` → `/api/documents/{id}/pages/{num}/corrected-text`로
   최신 교정 텍스트를 조회. 실패 시 `original_text` 폴백.
   주석·인용·번역·현토 에디터 4곳에 동일 패턴 적용.

**수정 파일**: `annotation-editor.js`, `citation-editor.js`,
`translation-editor.js`, `hyeonto-editor.js`

**대안**:
- 표점 없는 별도 `data-offset` 속성 → DOM 구조가 복잡해져 거부. 계산 방식이 더 단순.

---

## D-032: 정렬 알고리즘 최적화 — n-gram 후보 필터링

**날짜**: 2026-02-24
**맥락**: `_find_best_match_in_ref()`가 O(n*m) 전수 탐색으로,
대량 텍스트(수천 자)에서 느려지는 문제.

**결정**:

1. **n-gram 후보 필터링**: 5-gram 부분 문자열 검색으로 후보 위치를 수집하고,
   후보 주변에서만 `SequenceMatcher`를 실행. O(n*m) → O(k*m) (k << n).
2. **3-gram 폴백**: 5-gram으로 후보가 없으면 3-gram으로 재시도.
3. **NFC 정규화**: `unicodedata.normalize("NFC")`로 인코딩 차이 제거.
   같은 글자의 결합형/완성형 차이로 매칭 실패하는 문제 방지.

**수정 파일**: `src/core/alignment.py`

---

### 원본 저장소
- [ ] JSON 스키마 각 필드의 상세 정의 → Phase 1에서 해결
- [ ] 서지정보 파싱 상세 → Phase 5에서 해결
- [ ] git-lfs 설정 상세 → Phase 2에서 해결
- [ ] block_type 어휘 확장 → 점진적

### OCR
- [x] OCR 엔진 플러그인 아키텍처 → D-009 (Phase 10-1)
- [x] PaddleOCR 기본 엔진 설치 확정 — paddlepaddle 3.3.0 + paddleocr 2.10.0
- [x] NDLOCR-Lite (근현대 범용) 통합 → D-038
- [x] NDL古典籍OCR-Lite (고전적 전용) 통합 → D-039
- [x] PaddleOCR 레이스 컨디션 수정 → D-039
- [x] NDL古典籍OCR Full (TrOCR, 하이브리드) 통합 → D-044
- [x] OCR 엔진 비교 평가 → D-084 (CER 평가 하네스)
- [x] 이체자 사전 3층 + 문헌별 승인 + 출처 기록 → D-080
- [x] 대량 OCR 승급 사다리 (엔진 → 선별 → LLM 교정 → 정밀 판독 → 사람) → D-082
- [x] 내용 트리 — TextBlock에서 쪽으로 (1단계) · 내용 단위 저장은 2단계로 분리 → D-085
- [x] 쪽 단위 OCR 엔진은 언제나 쪽 전체에 돌린다 · 블록 밖 행은 버린다 → D-086
- [x] 스캔 PDF는 내장 이미지 해상도로 렌더 · L2에 좌표계(이미지 크기) 기록 → D-087
- [x] 글 단위 경계 제안 — 문헌 무관 신호(날짜·형식)는 코드, 표제 어휘·억제는 문헌 설정 → D-088
- [x] 목차를 경계 신호로 — 판별·추출은 규칙+LLM, 본문 대조는 순서 지키는 정렬 → D-089
- [x] 경계 색인 — 별도 엔티티가 아니라 TextBlock.source_refs에서 계산한 보기. 행 단위 먼저 → D-090
- [x] PaddleOCR 워커 — GPU 환경에서 torch와 cuDNN 충돌을 프로세스 분리로 피한다 → D-091

### LLM 협업
- [x] LLM 호출 아키텍처 → D-010 (Phase 10-2)
- [x] 프롬프트 설계 원칙 → layout_analysis.yaml (Phase 10-2)
- [x] 비용 관리 → UsageTracker + 월별 예산 (Phase 10-2)
- [x] SSE 스트리밍 LLM 호출 + 진행 바 → D-028
- [x] OCR 프롬프트 조립 (정책·문헌 지침·블록 종류·자형 주의·앵커) → D-081
- [x] 추론 모델 출력 보장 (예산 분리·스키마 강제·잘림 감지) → D-083

### 저장소 연결
- [x] 사다리형 git 그래프 구현 → D-017 (Phase 12-1)
- [ ] git 호스팅 선정

### 해석 저장소
- [x] 5-8층 데이터 모델 상세 → D-014(L5), D-015(L6), D-016(L7)
- [x] 본문/주석 번역의 연결 구조 → D-015 (SourceRef)
- [x] 사전형 주석 (Dictionary Annotation) → D-019
- [x] 인용 마크 시스템 (Citation Mark) → D-020
- [x] 인용 내보내기 양식 관리자 → D-029
- [x] 전문 편집기 파일 경로 통합 → D-030
- [x] 표점 오프셋 보정 → D-031
- [x] 정렬 알고리즘 최적화 → D-032
- [x] LLM 응답 잘림 방지 + 결과 캐시 → D-033
- [x] 비교 탭 L6/L7 표시 + 전용 API 호출 분기 → D-034
- [x] 주석 라우터 확장 (블록 탐색 + 수정 필드) → D-035
- [x] 주석 유형 관리 UX 개선 (모달 다이얼로그) → D-036
- [ ] 협업 모델

### 서고 관리
- [x] 범용 에셋 감지 + 다운로드 → D-021
- [x] GUI에서 서고 관리 (전환/생성/최근 목록) → D-022
- [x] 휴지통 시스템 (Trash/Restore) → D-023
- [x] .git 오염 버그 수정 + 서고 백업 → D-024

## D-033: LLM 응답 잘림 방지 + 결과 캐시

**날짜**: 2026-02-24
**맥락**: LLM JSON 응답이 `max_tokens` 한도에서 잘려 파싱 오류가 발생하거나,
동일 입력에 대해 불필요한 반복 호출이 발생하는 문제.

**결정**:

1. **목적별 동적 `max_tokens` 계산**: `_state.py`에 `_get_max_tokens_for_purpose(purpose, text_len)` 추가.
   표점(768-2048), 번역(1400-4096), 주석(4096-16384)으로 입력 길이에 비례하여 동적 조절.
2. **잘림 감지 + 예외 발생**: Gemini/OpenAI provider에서 `finish_reason`이 `length`/`max_tokens`이면
   `LlmProviderError`를 발생시켜 잘린 JSON이 조용히 통과하는 것을 방지.
3. **결과 캐시**: `_state.py`에 입력 해시(SHA-256) 기반 인메모리 캐시 (TTL 10분, 최대 256건).
   동일 블록·동일 목적에 대한 반복 호출을 방지.

**수정 파일**: `_state.py`, `gemini_provider.py`, `openai_provider.py`

---

## D-034: 비교 탭 L6/L7 표시 + 전용 API 호출 분기

> **일부 바뀜(2026-10-11 정리)**: `get_layer_content_at_commit`의 경로 우선순위·레거시 폴백은 그대로다. 비교 탭 URL 빌더는 D-069·D-070 철거로 없어졌다.

**날짜**: 2026-02-24
**맥락**: D-026에서 L5 비교를 수정했으나, L6(번역)·L7(주석) 비교 탭도
범용 `/layers/` API가 전문 편집기의 실제 저장 경로를 찾지 못해 빈 화면이 표시되는 동일 문제.
또한 Git 커밋 기반 비교에서도 전문 편집기 파일 경로 우선순위가 역전되어 빈 파일을 읽는 버그.

**결정**:

1. **`_buildCompareUrls()` URL 빌더**: 레이어별로 전용 API URL 목록을 생성하고 순서대로 시도.
   - L5: `/l5_compare` API (블록 지향)
   - L6: `/translation` API → `/layers/` 폴백
   - L7: `/annotations` API → `/layers/` 폴백
   `partId` 불일치도 처리 (실제 partId → "main" 폴백).

2. **Git 커밋 비교 경로 우선순위 수정**: `core/interpretation.py`의 `get_layer_content_at_commit()`에서
   전문 편집기 경로(`_translation.json`, `_annotation.json`)를 기본 경로보다 먼저 탐색.
   기존에는 기본 경로가 먼저여서 빈 파일에 매칭.

3. **L5/L7 레거시 폴백**: 블록별 파일이 없고 페이지 단위 JSON만 있을 때
   해당 JSON의 blocks 배열을 사용하는 레거시 폴백 경로 추가. 현재 API + Git 비교 양쪽 적용.

4. **비교 텍스트 요약 개선**: 빈 marks/annotations 블록은 건너뛰고,
   텍스트 기반 블록에도 원문 텍스트를 표시하도록 제네릭 폴백 추가.

**수정 파일**: `interpretation.js`, `core/interpretation.py`, `routers/reading.py`

---

## D-035: 주석 라우터 확장 — 블록 탐색 + 원문 로드 + 수정 필드 확장

**날짜**: 2026-02-24
**맥락**: 사전형 주석(D-019)의 4단계 생성과 AI 태깅이 블록별 원문 텍스트를
직접 로드해야 하는데, 기존에는 별도 헬퍼 없이 라우터 핸들러 안에서 인라인 처리.
또한 주석 수정 API(`PUT`)가 기본 필드(target, type, content, status)만 허용하여
사전형 필드(dictionary, generation_history 등)를 수정할 수 없었다.

**결정**:

1. **블록 탐색 헬퍼 3종**: `annotation.py`에 `_load_page_blocks()`, `_load_page_block_ids()`,
   `_load_original_block_text()` 추가. L4 원문 → L6 번역 → 엔티티 순으로 폴백.
2. **수정 가능 필드 확장**: `AnnotationUpdateRequest`에 `dictionary`, `current_stage`,
   `generation_history`, `source_text_snapshot`, `translation_snapshot`, `annotator` 추가.
3. **AI 태깅 결과 캐시 통합**: `_state.py`의 `_llm_result_cache`와 연동.

**수정 파일**: `routers/annotation.py`, `_state.py`

---

## D-036: 주석 유형 관리 UX 개선 — 모달 다이얼로그

**날짜**: 2026-02-24
**맥락**: 주석 유형 관리가 `prompt()` 4연타로 ID/라벨/색상/아이콘을 입력받는 구조.
기존 유형 목록 확인 불가, 삭제 UI 없음, 컬러 피커 없음.

**결정**:

1. **bib-dialog 패턴 모달**: 기본 프리셋(읽기전용) + 사용자 정의(삭제 가능) + 추가 폼을
   한 화면에서 관리하는 모달 다이얼로그로 교체.
2. **`<input type="color">` 컬러 피커**: hex 직접 입력 대신 브라우저 내장 컬러 피커.
3. **ID 검증**: 영문으로 시작, 영문·숫자·밑줄만 허용하는 정규표현식 클라이언트 검증.
4. **모달 닫기 시 자동 갱신**: 유형 필터 셀렉트, 편집 패널 유형 셀렉트를 자동 갱신.

**수정 파일**: `index.html`, `annotation-editor.js`, `workspace.css`

---

## D-037: HWP/HWPX/PDF 가져오기 기능 일시 비활성화

**날짜**: 2026-02-24
**상태**: 준비중

**맥락**: hwp-import.js로 구현된 HWP/HWPX/PDF 텍스트 가져오기 기능이
아직 안정적이지 않아 사용자에게 혼란을 줄 수 있다.

**결정**:

1. **버튼 비활성화**: 사이드바의 "HWP" 버튼을 "가져오기"로 변경하고,
   클릭 시 `showToast('준비중입니다', 'info')`만 표시.
   `opacity: 0.5`로 시각적 비활성화 상태 표현.
2. **코드 보존**: `hwp-import.js`와 `#hwp-import-overlay` HTML은 삭제하지 않음.
   기능이 준비되면 `onclick`만 `_openHwpImportDialog()`로 복원하면 됨.
3. **백엔드 엔드포인트 유지**: `/api/documents/import-hwp`, `/api/text-import/pdf/*` 등
   API 엔드포인트도 그대로 유지. 프론트엔드 진입점만 차단.

**수정 파일**: `index.html`

**복원 방법**: `index.html`의 `import-hwp-btn` onclick을
`_openHwpImportDialog()`로 복원하고 opacity/cursor 스타일 제거.

---

## D-038: NDLOCR-Lite 통합 — 세 번째 OCR 엔진 + 서버사이드 레이아웃 감지

**날짜**: 2026-02-25
**맥락**: PaddleOCR이 Python 3.13 + Windows 환경에서 PaddlePaddle의 OneDNN 런타임 오류로
동작하지 않는 문제. 대안으로 일본 국립국회도서관의 ndlocr-lite를 세 번째 OCR 엔진으로 통합.

**결정**:

1. **ONNX Runtime 기반 오프라인 OCR**: PaddlePaddle 의존 없이 ONNX Runtime만으로 동작.
   Python 3.10+ (3.13 포함) 호환. 별도 설치: `uv sync --extra ndlocr`.

2. **페이지 단위 인식 (Page-Level OCR)**: 기존 블록별 크롭→인식과 다른 경로.
   - DEIM(DEIMv2): 전체 페이지에서 17클래스 레이아웃+행 탐지
   - PARSeq 캐스케이드: 행 이미지에서 문자 인식 (30/50/100자 모델 단계적 적용)
   - XY-Cut: 읽기 순서 결정
   - L3 블록 매칭: 인식된 행을 기존 L3 블록의 bbox와 공간적으로 매칭

3. **BaseOcrEngine 확장**: `supports_page_level: bool` 속성과 `recognize_page()` 메서드를
   선택적(non-abstract)으로 추가. 기존 PaddleOCR/LLM Vision은 `False`(기본값)이므로 무영향.

4. **파이프라인 분기**: `pipeline.py`에서 `getattr(engine, 'supports_page_level', False)`로
   방어적 접근. 조건 충족 시 페이지 단위 경로, 실패 시 블록별 경로로 자동 폴백.

5. **서버사이드 레이아웃 감지 API**: `POST /api/ocr/detect-layout/{doc_id}/{page}`.
   DEIM 17클래스를 프로젝트 block_type으로 매핑. KotenLayout(브라우저 5클래스)의 대안.
   프론트엔드에서 엔진 드롭다운으로 선택.

6. **언어 제한 고지**: 한문(CJK 한자)/일본어만 지원. 한글 미인식.
   OCR 패널에서 ndlocr 선택 시 경고 표시.

7. **모델 자동 다운로드**: ONNX 모델(~147MB)은 git에 포함하지 않고,
   `~/.cache/classical-text-browser/ndlocr-models/`에 첫 사용 시 GitHub에서 자동 다운로드.

8. **소스 벤더링**: ndlocr-lite 소스를 `src/ocr/ndlocr/`에 벤더링.
   import 경로를 상대 경로로 수정. 라이선스 CC BY 4.0 (NDL, Japan).

**ndlocr 카테고리 → block_type 매핑**:
| ndlocr class | 이름 | block_type |
|---|---|---|
| 0 | text_block | main_text |
| 1 | line_main | main_text |
| 2 | line_caption | annotation |
| 4 | line_note (割注) | annotation |
| 5 | line_note_tochu (頭注) | marginal_note |
| 6 | block_fig | illustration |
| 8 | block_pillar (柱) | page_title |
| 9 | block_folio | page_number |
| 16 | line_title | main_text |

**파일 구조**:
```
src/ocr/
├── base.py              ← +supports_page_level, +recognize_page()
├── pipeline.py          ← +페이지 단위 분기, +_page_image_to_bytes()
├── registry.py          ← +ndlocr 등록 블록
├── ndlocr_engine.py     ← 신규: NdlocrEngine (OCR + 레이아웃 감지)
└── ndlocr/              ← 신규: 벤더링된 ndlocr-lite 소스
    ├── __init__.py      ← 모델 다운로드 관리
    ├── deim.py          ← DEIM 레이아웃 탐지기
    ├── parseq.py        ← PARSeq 문자 인식기
    ├── ndl_parser.py    ← XML 변환기
    ├── reading_order/   ← XY-Cut 읽기순서 모듈
    └── config/          ← ndl.yaml, NDLmoji.yaml
```

**수정 파일**: `base.py`, `pipeline.py`, `registry.py`, `pyproject.toml`,
`llm_ocr.py` (+detect-layout 엔드포인트), `index.html`, `ocr-panel.js`,
`layout-editor.js`, `workspace.css`, `ocr/__init__.py`

**신규 파일**: `ndlocr_engine.py`, `src/ocr/ndlocr/` (벤더링 ~15파일)

**대안**:
- Tesseract OCR → CJK 세로쓰기 정확도가 현저히 낮아 거부.
- EasyOCR → PyTorch 의존으로 설치 크기가 과대, Python 3.13 호환 미확인.
- 브라우저 전용 OCR (Tesseract.js) → CJK 품질 부족.

---

## D-039: NDL古典籍OCR-Lite 통합 — 고전적 전용 OCR 엔진 + PaddleOCR 레이스 컨디션 수정

**날짜**: 2026-02-25
**맥락**: D-038에서 통합한 NDLOCR-Lite는 근현대 인쇄 자료 범용 엔진이다.
에도 이전 와고서, 청대 이전 한적 등 고전적(古典籍) 자료에 특화된
ndlkotenocr-lite를 네 번째 OCR 엔진으로 추가하고, 기존 PaddleOCR의
공유 인스턴스 레이스 컨디션 버그도 함께 수정한다.

**결정**:

1. **RTMDet 레이아웃 탐지기 벤더링**: ndlkotenocr-lite의 RTMDet(1280×1280 입력, BGR)을
   `src/ocr/ndlkotenocr/rtmdet.py`에 벤더링. 업스트림은 `class_index=1`을 하드코딩하지만,
   우리 버전은 **실제 모델 출력 class_id를 보존**하여 16클래스 레이아웃 감지를 지원한다.

2. **단일 PARSeq 모델 (캐스케이드 없음)**: ndlocr의 3단계 PARSeq 캐스케이드와 달리,
   ndlkotenocr는 단일 PARSeq 모델(32×384)만 사용. 고전적 문자셋(NDLmoji.yaml, ~42KB) 전용.

3. **코드 공유**: `parseq.py`, `ndl_parser.py`, `reading_order/` 모듈은 기존 ndlocr 패키지에서 공유.
   RTMDet와 config 파일만 별도 벤더링하여 최소한의 코드 추가.

4. **ndl.yaml 호환성 매핑**: ndlkotenocr의 16개 클래스를 ndlocr의 ndl_parser.py와 호환:
   - `table` → `block_table` (ndl_parser가 인식하는 이름)
   - `line_note_dummy` → `line_note_tochu` (두주 클래스)

5. **엔진 등록 순서 변경**:
   NDL古典籍OCR-Lite(1순위, 기본 엔진) → NDLOCR-Lite(2순위) → LLM Vision(3순위, "느릴 수 있음") → PaddleOCR(4순위, Python 3.13 미지원)
   고전적 전용 엔진이 드롭다운에서 먼저 보이고, 첫 번째 사용 가능 엔진이 기본 엔진으로 선택된다.

6. **detect-layout API 일반화**: `engine_id` 쿼리 파라미터 추가.
   기존 하드코딩된 ndlocr 전용 → 어떤 `supports_layout_detection=True` 엔진이든 사용 가능.
   `engine_id=None`이면 레이아웃 감지를 지원하는 첫 번째 사용 가능 엔진을 자동 선택.

7. **프론트엔드 일반화**: `_runAutoDetectNdlocr()` → `_runAutoDetectServer(engineId)`로 리팩토링.
   엔진별 개별 함수 대신 범용 서버사이드 감지 함수로 통합.
   드롭다운에 ndlkotenocr 옵션 추가.

8. **PaddleOCR 레이스 컨디션 수정 (Codex CLI 교차검증 발견)**:
   - **문제**: `paddle_engine.lang = body.paddle_lang`이 공유 싱글톤을 mutation.
     동시 요청 시 언어가 뒤바뀌는 레이스 컨디션 발생.
   - **수정**: `engine_kwargs["paddle_lang"]`으로 전달하여 공유 인스턴스를 변경하지 않음.
     `PaddleOcrEngine._get_ocr(lang=...)`가 언어별 인스턴스를 캐시하여 안전하게 처리.
     `pipeline.run_block()`도 `**engine_kwargs`를 전달하도록 수정.

9. **모델 자동 다운로드**: ONNX 모델(~74MB)은 git에 포함하지 않고,
   `~/.cache/classical-text-browser/ndlkotenocr-models/`에 GitHub 1.3.1 태그에서 자동 다운로드.

**ndlkotenocr 16클래스 → block_type 매핑**:
| class | 이름 | block_type |
|---|---|---|
| 0 | text_block | main_text |
| 1 | line_main | main_text |
| 2 | line_caption | annotation |
| 3 | line_ad | unknown |
| 4 | line_note | annotation |
| 5 | line_note_tochu | marginal_note |
| 6 | block_fig | illustration |
| 7 | block_ad | unknown |
| 8 | block_pillar (柱) | page_title |
| 9 | block_folio (ノンブル) | page_number |
| 10 | block_rubi | unknown |
| 11 | block_chart | illustration |
| 12 | block_eqn | unknown |
| 13 | block_cfm | unknown |
| 14 | block_eng | unknown |
| 15 | block_table | illustration |

**파일 구조**:
```
src/ocr/
├── base.py                   ← +supports_layout_detection 속성
├── pipeline.py               ← run_block() **engine_kwargs 전달 수정
├── registry.py               ← 4개 엔진 등록 순서 변경
├── paddleocr_engine.py       ← 언어별 인스턴스 캐시 (레이스 컨디션 수정)
├── ndlocr_engine.py          ← +supports_layout_detection = True
├── ndlkotenocr_engine.py     ← 신규: NdlkotenOcrEngine (단일 PARSeq + RTMDet)
└── ndlkotenocr/              ← 신규: 벤더링된 RTMDet + config
    ├── __init__.py            ← 모델 다운로드 관리 (~74MB)
    ├── rtmdet.py              ← RTMDet 레이아웃 탐지기 (class_id 보존)
    └── config/
        ├── ndl.yaml           ← 16클래스 (block_table로 매핑)
        └── NDLmoji.yaml       ← 고전적 전용 문자셋
```

**수정 파일**: `base.py`, `pipeline.py`, `registry.py`, `paddleocr_engine.py`,
`ndlocr_engine.py`, `llm_ocr.py`, `pyproject.toml`, `index.html`, `layout-editor.js`

**신규 파일**: `ndlkotenocr_engine.py`, `src/ocr/ndlkotenocr/` (3파일 + config 2파일)

**검증**: Codex CLI (gpt-5.3-codex) 교차검증 완료. 6건 발견 → 자체 코드 3건 수정 완료.

**대안**:
- ndlkotenocr를 ndlocr의 서브클래스로 구현 → RTMDet/DEIM 입력 차이가 커서 별도 클래스가 더 명확.
- PaddleOCR lang mutation을 Lock으로 보호 → Lock은 비동기 환경에서 복잡. 인스턴스 캐시가 더 단순.

---

## D-040: ndlkotenocr OCR 파이프라인 — 업스트림 class_index 호환성 복원

**날짜**: 2026-02-25

**맥락**: ndlkotenocr-lite 통합 후 OCR 결과가 비정상적으로 나오는 문제 발생.
업스트림 소스 비교 결과, 근본 원인은 `_process_detections()`에서
RTMDet 탐지의 실제 `class_id`를 보존한 채 `resultobj`에 분배한 것.

**원인 분석**:
- 업스트림 `rtmdet.py`의 `postprocess()`는 **모든 탐지의 class_index를 1(line_main)로 하드코딩**
- 이는 OCR 파이프라인(ndl_parser → XY-Cut → PARSeq)이 모든 탐지를 LINE으로 처리하도록 설계됐기 때문
- 우리 벤더링은 `detect_layout()` 지원을 위해 실제 class_id를 보존했으나,
  `_process_detections()`에서도 실제 class_id를 사용하여 탐지가 16개 슬롯에 분산
- 결과: 실제 행인데 class 0(text_block)으로 분류된 탐지가 LINE XML 요소가 되지 못하고
  PARSeq 인식에서 누락 → 텍스트 빠짐, 순서 꼬임

**결정**:
1. `_process_detections()`: 모든 탐지를 class 1(line_main) 슬롯에 추가 (업스트림 호환)
2. `recognize()`: class_id 기반 LINE 필터 제거, 탐지 존재 여부만 확인
3. `conf_threshold`: 0.25 → 0.3 (업스트림 동일)
4. RTMDet 자체는 실제 class_id 보존 유지 (`detect_layout()`에서 활용)

**원칙**: OCR 파이프라인은 업스트림 동작을 충실히 재현한다.
실제 class_id는 `detect_layout()`에서만 활용하며, OCR 경로에서는 사용하지 않는다.

---

## D-041: ndlkotenocr PARSeq — RGB 입력 (BGR 변환 금지)

> **2026-11-29 — D-150이 대신한다.** 이 결정은 1.3.1 모델에만 맞는다. 원본이 1.4.0에서 같은 파일명으로
> 모델을 다시 내며 입력을 BGR로 바꿨다. 지금은 `bgr_input` 인자가 없고 古典籍는 자기 판의 `parseq.py`를 쓴다.

**날짜**: 2026-02-25

**맥락**: D-040 수정 후에도 ndlkotenocr OCR 결과가 비정상적.
업스트림 소스를 세밀하게 비교한 결과, PARSeq 전처리의 색상 채널 차이를 발견.

**원인 분석**:
- ndlocr-lite PARSeq (`parseq.py`): 전처리에서 `resized[:,:,::-1]` (RGB→**BGR** 변환)
- ndlkotenocr-lite PARSeq: 전처리에서 **RGB 그대로** (변환 없음)
- 두 모델의 학습 데이터 전처리가 다름: ndlocr=BGR, ndlkotenocr=RGB
- 우리 코드는 ndlocr의 PARSeq 클래스를 공유하므로,
  ndlkotenocr 모델에 BGR 입력이 들어가 빨강↔파랑 채널 반전
- 채널 반전으로 문자 특징이 왜곡되어 인식 정확도 대폭 하락

**결정**:
1. 공유 `PARSEQ` 클래스에 `bgr_input: bool = True` 파라미터 추가
2. `bgr_input=True` (기본값): ndlocr 호환 — RGB→BGR 변환 수행
3. `bgr_input=False`: ndlkotenocr 호환 — RGB 그대로 유지
4. `ndlkotenocr_engine.py`에서 `PARSEQ(..., bgr_input=False)` 설정

**근거**: ndlocr/ndlkotenocr 두 모델의 학습 전처리가 다르므로
공유 클래스에서 런타임에 전환할 수 있어야 한다.
코드 중복(별도 parseq.py) 없이 파라미터 하나로 해결.

---

## D-042: loadOcrResults() 브라우저 캐시 누락 버그

> **통째로 대체됨** → D-066: API 응답의 `Cache-Control: no-store`는 서버 미들웨어가 붙인다(호출부 `cache: "no-store"`는 필요 없다). 원문은 `git show c8bf1c4:docs/DECISIONS.md`의 이 절.

---

## D-043: NDL古典籍OCR-Lite — 모델 한계와 커스텀 모델 사용 안내

**날짜**: 2026-02-25

**맥락**: ndlkotenocr-lite의 PARSeq 모델은 "tiny" 버전(~37MB)으로,
인식 정확도에 한계가 있다. 일부 행에서 □(U+25A1) 문자, 히라가나 오인식,
단일 문자 행 등이 발생한다. 비-lite 풀 모델을 사용하면 정확도가 올라가지만,
모델 크기가 크고 설치가 복잡하다.

**현재 모델 사양**:
- RTMDet-S: `rtmdet-s-1280x1280.onnx` (~38MB) — 레이아웃/행 탐지
- PARSeq tiny: `parseq-ndl-32x384-tiny-10.onnx` (~37MB) — 문자 인식
- 합계 ~74MB, 자동 다운로드

**결정**: 프로젝트에서 제공하는 기본 모델은 lite 버전을 유지한다.
정확도가 필요한 사용자를 위해 커스텀 모델 교체 방법을 문서화한다.

**커스텀 모델 사용 방법**:

1. **환경변수로 모델 디렉토리 지정**:
   ```
   NDLKOTENOCR_MODEL_PATH=/path/to/custom-models
   ```
   이 디렉토리에 `rtmdet-s-1280x1280.onnx`와 PARSeq `.onnx` 파일을 넣는다.

2. **PARSeq 풀 모델 사용** (정확도 향상):
   - ndlkotenocr (비-lite) 저장소에서 풀 모델 다운로드:
     https://github.com/ndl-lab/ndlkotenocr
   - `parseq-ndl-32x384-tiny-10.onnx`를 풀 모델로 교체
   - 파일명이 다를 경우 `ndlkotenocr_engine.py`의 `_init_models()` 수정 필요

3. **RTMDet 교체** (탐지 정밀도 향상):
   - 같은 입력 사양(1280×1280, BGR, 동일 mean/std)의 모델이면 드롭인 교체 가능
   - 클래스 매핑이 다르면 `config/ndl.yaml`도 함께 교체

4. **문자셋 교체**:
   - 풀 모델이 다른 문자셋을 사용할 경우 `config/NDLmoji.yaml` 교체

**주의사항**:
- lite 모델과 풀 모델의 ONNX 입출력 텐서 형식이 다를 수 있다.
  교체 전 `onnxruntime` 세션으로 입출력 shape를 확인할 것.
- 풀 모델의 PARSeq는 캐스케이드(3단계) 구조일 수 있다.
  단일 모델만 사용하는 현재 코드로는 동작하지 않으며,
  캐스케이드 지원이 필요하면 `ndlocr_engine.py`의 패턴을 참고하여 확장.

---

## D-044: NDL古典籍OCR Full (TrOCR) — 하이브리드 고품질 OCR 엔진

**날짜**: 2026-02-25

**맥락**: D-039에서 통합한 NDL古典籍OCR-Lite의 PARSeq-tiny 모델은
경량(~37MB)이지만 인식 정확도에 한계가 있다(D-043).
NDL古典籍OCR 풀 버전(ndlkotenocr_cli ver.3)은 TrOCR 기반으로
정확도가 훨씬 높지만, PyTorch + GPU가 필요하다.

**결정**: RTMDet ONNX (lite) + TrOCR PyTorch (full) 하이브리드 엔진을 추가한다.

| 구성요소 | lite 엔진 | full 엔진 (하이브리드) |
|----------|----------|----------------------|
| 레이아웃 탐지 | RTMDet ONNX (~38MB) | RTMDet ONNX (lite 공유) |
| 문자 인식 | PARSeq-tiny ONNX (~37MB) | TrOCR PyTorch (~450MB) |
| GPU 필요 | 아니오 | 사실상 필요 (CPU도 동작하나 매우 느림) |
| 의존성 | onnxruntime (~50MB) | torch+CUDA ~4GB, transformers |

**하이브리드 접근 이유**:
- 업스트림 풀 버전은 CascadeRCNN(mmcv+mmdet)을 레이아웃에 사용하지만,
  Windows에서 mmcv/mmdet 설치가 극히 어려움
- RTMDet ONNX는 이미 검증되었고 동일한 클래스(16클래스) 구조를 공유
- 품질 향상의 대부분은 문자 인식(TrOCR)에서 발생

**등록 우선순위** (registry.py auto_register):
1. ndlkotenocr-full (TrOCR) — 최고 품질, torch+GPU 필요
2. ndlkotenocr (PARSeq-tiny) — 경량, CPU OK
3. ndlocr — 근현대 자료 범용
4. llm_vision — LLM 비전 기반
5. paddleocr — Python 3.13 미지원

**의존성 전략**:
- `ndlkotenocr-full` optional extra로 분리
- torch/torchvision은 PyTorch CUDA 인덱스(`cu124`)에서 설치
- torch 미설치 시 `is_available()=False` → 등록하지 않음 → 기존 동작 무영향
- `opencv-python-headless`를 ndlocr/ndlkotenocr/ndlkotenocr-full 3개 extra에 추가

**모델 다운로드**:
- TrOCR 모델 3개 디렉토리 (~450MB): NDL 공식 서버에서 zip 자동 다운로드
- 캐시: `~/.cache/classical-text-browser/ndlkotenocr-full-models/`
- 환경변수: `NDLKOTENOCR_FULL_MODEL_PATH`로 커스텀 경로 지정 가능

**파일 변경**:
- 신규: `src/ocr/ndlkotenocr/trocr.py`, `src/ocr/ndlkotenocr_full_engine.py`
- 수정: `registry.py`, `ndlkotenocr/__init__.py`, `pyproject.toml`, `.gitignore`

**검증 결과** (RTX 3070 Ti Laptop GPU):
- 모델 로딩: ~9초 (CUDA)
- 단일 추론: ~1.4초 (첫 실행 워밍업)
- 배치(4개): ~0.17초 (GPU 효율)
- 세로쓰기 자동 회전: 정상 동작

---

## D-045: 서지 파서 확장 — 국립공문서관 IIIF + KOSTMA + 장서각 + 규장각

**날짜**: 2026-04-15

**맥락**: 기존 파서 체계(NDL, 국립공문서관, KORCIS, 범용 LLM)에서
국립공문서관의 신형 `/file/` 페이지가 PDF 다운로드 실패했고,
한국 고전적 주요 DB(KOSTMA, 장서각, 규장각)는 범용 LLM 폴백만 가능하여
이미지 다운로드가 불가능했다.

**결정**: 4건의 파서 작업을 수행한다.

| 작업 | 파서 | 변경 유형 | 핵심 |
|------|------|----------|------|
| 국립공문서관 IIIF 지원 | archives_jp | 기존 수정 | 신형 `/file/` 페이지의 `/img/{id}` → IIIF manifest 기반 다운로드 |
| KOSTMA 전용 파서 | kostma (신규) | 신규 추가 | 뷰어 팝업 서지 + bookInfos JS → JPEG → PDF |
| 장서각 전용 파서 | jsg (신규) | 신규 추가 | dir/view 테이블 서지 + ajaxThumbs API → JPEG → PDF |
| 규장각 전용 파서 | kyujanggak (신규) | 신규 추가 | book/view.do 서지 + viewImgList.do API → JPEG → PDF |

**국립공문서관 수정 상세**:
- 원인: 신형 페이지에 BID/MID가 없어 `list_assets()`가 빈 목록 반환
- 해법: `_parse_detail_page`에서 `/img/{id}` 링크 → `img_ids` 추출,
  `list_assets`에 IIIF manifest 경로 추가, `download_asset`에 IIIF 분기 추가
- 구형(BID/sizeget/jp2jpeg)과 신형(IIIF)을 `download_type` 필드로 분기

**공통 아키텍처 원칙** (platform-v7.md §7.3 준수):
- BaseFetcher + BaseMapper 쌍으로 구현, register_parser()로 자동 등록
- `supports_asset_download = True`, `list_assets()` + `download_asset()` 구현
- JPEG → PDF 변환은 fpdf2 + PIL 공통 패턴
- URL 자동 판별: `_URL_PATTERNS`에 등록, generic_llm → 전용 파서로 승격

**대안 검토**:
- 범용 LLM 폴백으로 충분한가? → 불충분. JS 변수(bookInfos), 숨겨진 팝업, POST API 등
  HTML 스크래핑 없이는 이미지 URL을 추출할 수 없다.
- 규장각 SSL 문제 → `verify=False` + ssl.SSLContext로 우회 (공공기관 인증서 문제)

**파일 변경**:
- 신규: `src/parsers/kostma.py`, `src/parsers/jsg.py`, `src/parsers/kyujanggak.py`
- 수정: `src/parsers/archives_jp.py` (IIIF 경로 추가),
  `src/parsers/__init__.py`, `src/parsers/base.py`, `src/parsers/registry.json`

## D-046: 교정 편집기 자유 편집 모드 — diff 기반 corrections 자동 생성

**날짜**: 2026-04-15

**맥락**: 교정 시스템이 `char_index` 기반 1:1 글자 치환만 지원하여,
연구자가 OCR 오류를 수정할 때 글자 추가나 삭제가 불가능했다.

**결정**: `corrected_text`를 자유 편집의 primary source로 전환.
저장 시 `difflib.SequenceMatcher`로 원본과 diff하여
`char_index` 기반 corrections를 자동 생성한다.

- 기존 `char_index` 체계를 폐기하지 않는다. 방향만 역전:
  `corrections → corrected_text` (기존) → `corrected_text → corrections` (신규)
- "글자 교정"(span 클릭) + "자유 편집"(textarea) 이중 모드를 토글로 전환
- 기존 corrections의 메타데이터(유형, 비고, 이문 등)는 `_merge_corrections()`로 보존
- corrections.schema.json에 `corrected_text` nullable 필드 추가 (하위 호환)
- 일괄 교정 시스템은 이번 스코프 밖 (기존 방식 유지, 추후 전환)

**대안 검토**:
- A. `char_index` 기반 유지 + 시프트 관리 → 시프트 누적 관리 복잡, 기각
- B. `corrected_text`를 primary로 전환 + diff → corrections 자동 생성 → **채택**

**파일 변경**:
- `src/core/document.py`: `_diff_to_corrections`, `_merge_corrections` 추가, `get_corrected_text` 수정
- `schemas/source_repo/corrections.schema.json`: `corrected_text` 필드 추가
- `src/app/routers/documents.py`: PUT 핸들러 diff 분기 추가
- `src/app/static/js/correction-editor.js`: 이중 모드 + textarea + 저장 분기
- `src/app/static/css/workspace.css`: 자유 편집 스타일
- `src/app/static/index.html`: 모드 토글 버튼

---

## D-047: OpenAI OAuth 프록시 프로바이더 추가

> **일부 바뀜(2026-10-11 정리)**: OAuth 프로바이더의 상속 구조·포트 스캔은 그대로다. 폴백 순서는 D-056·D-114에서 바뀌었고 《무료》는 《구독 한도》다(D-056).

**날짜**: 2026-04-16

**맥락**: API 키 없이 ChatGPT 계정으로 OpenAI 모델을 무료로 사용할 수 있는
openai-oauth 프록시 연동 필요.

**결정**: `OpenAiProvider`를 상속하는 `OpenAiOAuthProvider`를 생성하고,
`_create_client()` 오버라이드로 `base_url`만 변경한다.
포트 10531~10540을 자동 스캔하여 실행 중인 프록시에 연결한다.

- 기존 `OpenAiProvider`에서 `_create_client()` 헬퍼를 추출하여 오버라이드 가능하게 변경
- 폴백 순서: Ollama → OpenAI OAuth → Gemini → OpenAI → Anthropic (4단→5단)
- 프록시 미실행 시 자동 스킵, 다음 프로바이더로 폴백

**대안 검토**:
- A. 기존 `OpenAiProvider`에 `base_url` 옵션 추가 → 프로바이더 분리가 더 깔끔하여 기각
- B. 별도 독립 클래스로 구현 → 코드 중복 발생하여 기각
- C. 상속 + `_create_client()` 오버라이드 → **채택**

**파일 변경**:
- `src/llm/providers/openai_oauth_provider.py`: 신규 프로바이더 클래스
- `src/llm/providers/openai_provider.py`: `_create_client()` 헬퍼 추출
- `src/llm/router.py`: 5단 폴백 순서 반영

**영향**: 프록시 실행 시 API 비용 $0

---

## D-048: 외부 SikuRoBERTa 표점 서비스 자동 연동

**날짜**: 2026-05-08

**맥락**: yachagye의 Korean Classical Chinese Punctuation Prediction Model v2.5를
본체에 직접 넣으면 torch/transformers/대용량 가중치 때문에 설치가 무거워진다.
동시에 사용자는 본체에서 환경변수를 매번 지정하지 않고 표점 탭에서 바로 쓰길 원한다.

**결정**:
- 본체의 외부 표점 기본 URL은 `http://127.0.0.1:8765`로 둔다.
- 명시적으로 끌 때만 `EXTERNAL_PUNCT_URL=off`를 사용한다.
- `start_server.bat` / `start_server.sh`는 `punctuation-service/.env` 또는
  `PUNCT_MODEL_HOST_PATH`가 있으면 Docker Compose로 표점 서비스를 자동 기동한다.
- 모델 출처는 UI/API 응답에 `SikuRoBERTa, 양정현 2025`와 DOI로 표기한다.

**영향**: Docker Desktop과 모델 경로만 준비되어 있으면 배치파일 하나로 본체+표점 서비스가 함께 올라온다.

---

## D-049: Windows 시작 배치파일의 OpenAI OAuth 자동 기동

**날짜**: 2026-05-08

**맥락**: UI에는 OpenAI OAuth 프로바이더가 노출되어 있으나 프록시를 따로 띄워야 하면
비개발자 사용자의 실행 단계가 늘어난다.

**결정**:
- `start_server.bat`가 `npx.cmd -y openai-oauth`를 별도 창에서 자동 실행한다.
- 포트 `10531~10540`의 `/v1/models`를 확인하여 실제 프록시 URL을 찾고
  `OPENAI_OAUTH_BASE_URL`로 본체에 전달한다.
- 자동 기동을 건너뛰려면 `OPENAI_OAUTH_AUTO_START=0`을 사용한다.

**영향**: 배치파일 하나로 무료 온라인 LLM 폴백까지 준비된다. 첫 실행 로그인은 열린 프록시 창에서 진행한다.

---

## D-050: 주석·인용 탭의 블록 선택 및 원문 스냅샷 폴백

> **일부 바뀜(2026-10-11 정리)**: 블록 선택 폴백(`pNN_b01`)·원문 스냅샷 폴백은 코드에 남아 있다. 블록 고르기의 입구는 D-096(내용 트리)으로 바뀌었다.

**날짜**: 2026-05-08

**맥락**: 번역까지 마친 뒤 주석/인용 탭으로 이동하면 드롭다운에 블록이 비거나,
인용 마크의 통합 컨텍스트에서 원문이 비는 e2e 문제가 발견되었다.

**결정**:
- 주석/인용 탭은 TextBlock, LayoutBlock, 이전 탭의 현재 블록, `pNN_b01` 기본값을
  순서대로 사용해 블록 선택을 복구한다.
- 인용 편집기는 원문 드래그 선택으로 즉시 마크 생성 프롬프트를 열고,
  원본 블록을 다시 찾지 못하면 저장된 `source_text_snapshot`으로 컨텍스트를 구성한다.

**영향**: 표점→현토→번역 이후에도 주석/인용 단계가 같은 블록 흐름을 이어받는다.

---

## D-051: 관측 가능성 — LLM 사용 로그 OTel 시맨틱 컨벤션 명명 정렬 (Phase 1)

**날짜**: 2026-05-19
**상태**: 확정 (Phase 1만 적용. Phase 2/3은 [`observability-roadmap.md`](observability-roadmap.md) 참조)

**맥락**: 본 프로젝트는 결정 카드(D-001~D-050)·세션 카드·검증 명령으로 **프로세스 관측 가능성**(process observability)을 잘 갖추고 있지만, **런타임 관측 가능성**(runtime observability)은 `llm_usage_log.jsonl` 한 종류에 그친다. Walking Labs의 "하네스 엔지니어링" 강의 11은 **계층화된 관측 가능성**(layered observability)을 위해 OpenTelemetry로 신호의 모양을 표준화하라고 권한다. 새 도구·SDK 도입은 비용을 동반하므로, *데이터 모델만 먼저 표준에 맞추고 SDK·백엔드는 단계적으로 미루는* 접근을 택한다.

**결정**:

1. **Phase 1: 키 명명만 정렬, 코드·의존성·동작 변경 없음.**
   - [`src/llm/usage_tracker.py`](../src/llm/usage_tracker.py)의 JSONL 각 줄에 OTel GenAI Semantic Conventions 키를 **함께 기록** (이중 기록).
   - 옛 키(`provider`·`model`·`tokens_in`·`tokens_out`·`cost_usd`·`elapsed_sec`·`purpose`·`ts`·`type`)는 다운스트림 호환을 위해 **그대로 유지**.
   - 새 키: `gen_ai.system`·`gen_ai.request.model`·`gen_ai.response.model`·`gen_ai.usage.input_tokens`·`gen_ai.usage.output_tokens`·`gen_ai.operation.name`·`duration_ms`·`@timestamp`·`event.name`·`schema_url`. OTel 표준 없는 비용은 `harness.cost_usd`로 자체 네임스페이스.

2. **Phase 2 (보류): `opentelemetry-sdk` 도입 + 콘솔 익스포터.** 발동 조건은 `observability-roadmap.md`. LLM·OCR·정렬 호출 결정 경계에 수동 span. FastAPI 자동 계측.

3. **Phase 3 (보류): Jaeger/Tempo Docker 부착.** [D-048](#d-048)·[D-049](#d-049)의 외부 서비스 자동 기동 패턴을 그대로 따른다.

4. **벤더 락인 금지**: Datadog·Honeycomb·New Relic 등 SaaS 도입 금지. OTel-호환 백엔드만 허용 (라이선스가 PolyForm Noncommercial이라 유료 SaaS는 어울리지 않음).

**근거**:
- Phase 1은 다운스트림(`get_monthly_summary()`) 코드 한 줄도 안 건드린다. 이중 기록이라 JSONL 줄당 크기가 ~30% 늘지만 분석 도구가 어느 키를 골라도 작동.
- 미래 Phase 2 도입 시 옛 키만 제거하면 끝. 코드 마이그레이션 비용이 0에 수렴.
- OTel은 단일 벤더 제품이 아니라 *데이터 모델 + SDK + OTLP 프로토콜*의 집합이므로 표준화 자체가 락인을 줄이는 방향이다.

**트레이드오프**:
- 채택: 이중 기록 — 무파괴, 점진적.
- 거부 (하드 컷오버): 새 키만 출력하고 다운스트림을 동시에 수정. 깔끔하지만 기존 `llm_usage_log.jsonl` 파일을 한 번 마이그레이션해야 함. 가치 대비 비용 큼.
- 거부 (Phase 2 즉시 도입): `opentelemetry-sdk` 즉시 추가. 의존성 ~200MB 증가, 본 프로젝트의 단일 사용자 데스크톱 사용 패턴에서 ROI가 아직 명확하지 않음.

**검증**:

```powershell
uv run python -c "from src.llm.usage_tracker import UsageTracker; print('import ok')"
uv run python -c "from src.llm.usage_tracker import _OTEL_SCHEMA_URL; print(_OTEL_SCHEMA_URL)"
```

**관련**:
- 로드맵 문서: [`observability-roadmap.md`](observability-roadmap.md)
- 회고에서의 위치: `git show 11944f1:docs/_archive/2026-05-19_retrospective/05_harness.md` H5(검증 명령) · H8(회고 가능한 오류)와 결합
- 강의 11 (Walking Labs): https://walkinglabs.github.io/learn-harness-engineering/ko/lectures/lecture-11-why-observability-belongs-inside-the-harness/

---

## D-052: 드래그 앤 드롭 온보딩 — 경로 설정 없는 첫 시작

**날짜**: 2026-07-17

**결정**:
1. **파일 드롭 = 새 문헌 생성 진입점.** 창 어디에나 PDF/이미지(폴더 포함)를 끌어다 놓으면
   새 문헌 다이얼로그가 파일이 채워진 Step 2 상태로 열린다 (`static/js/drag-drop.js` 신설).
2. **드롭은 경로 참조가 아니라 바이트 업로드.** 기존 `POST /api/documents/create-from-files`를
   그대로 재사용해 `L1_source/`로 복사한다.
3. **doc_id 자동 생성은 서버 책임.** `create-from-files`의 doc_id가 비면 첫 파일명에서
   ASCII 후보를 만들고, 한자/한글뿐이면 `doc_YYYYMMDD`, 충돌 시 `_2`·`_3`을 붙인다.
   제목이 비면 첫 파일명 stem(한자 보존)을 쓴다.
4. **기본 서고 원클릭 확보.** `POST /api/library/quick-start` 신설 —
   `~/Documents/고전서지서고`를 만들거나(없으면) 재사용해 즉시 전환한다.
   서고 미설정 상태에서 드롭하면 프론트가 이를 자동 호출한 뒤 토스트로 위치를 알린다.

**근거**:
- 기존 온보딩은 “서고 설정 열기 → 폴더 선택(tkinter) → init → + 새 문헌 → 파일 추가 →
  doc_id 영문 입력 → 생성”의 6단계 이상이었고, 특히 한자 파일명이면 doc_id 자동 후보가
  빈 문자열이라 연구자가 영문 ID를 지어내야 했다.
- 브라우저 보안상 드롭 파일의 절대 경로는 읽을 수 없다. 그러나 이 플랫폼은 애초에
  원본을 L1_source로 **복사해 불변층으로 격리**하는 설계(platform-v7)라, 경로 참조가
  아닌 바이트 복사가 설계와 정합한다. 원본 이동 시 링크가 끊기는 Zotero식 문제도 없다.
- doc_id 생성을 프론트가 아닌 서버에 두는 이유: 유일성 판정(기존 문헌과 충돌 회피)은
  documents/ 디렉토리를 아는 쪽만 할 수 있다.

**트레이드오프**:
- 채택: 웹앱 유지 + 업로드 복사. 거부 (네이티브 앱 재작성): 드롭 경로 획득·파일 연결은
  얻지만, 라우트 169개·JS 28모듈 이식 비용과 “빌드 도구 없음” 원칙 훼손이 크다.
  나중에 필요하면 pywebview로 현 코드를 그대로 감쌀 수 있다 (되돌리기 쉬운 결정).
- 채택: 드롭 후 Step 2 확인 화면 경유(클릭 1회). 거부 (드롭 즉시 무확인 생성):
  잘못 떨어뜨린 파일이 곧장 git 커밋된 문헌이 되는 위험이 절약되는 클릭 1회보다 크다.

**검증**: `uv run python -m pytest tests/test_onboarding_api.py -q` (API 4건) +
브라우저 실측 (서고 미설정 → 드롭 → quick-start → 생성까지 E2E, 2026-07-17).

**관련**: [D-022](#d-022-gui에서-서고library-관리) GUI 서고 관리 위에 얹힘.
explain-diff: `git show 11944f1:docs/_archive/2026-09-22_sessions/session_dragdrop_onboarding.md`

---

## D-053: 구조 부채 상환 — ID 규칙 단일화 + 경로 검증 통일 + 생성 롤백

**날짜**: 2026-07-17

**배경**: 같은 날의 인지부채 감사(4축 리뷰)가 확인한 구조 부채 3건.
D-052(드래그 앤 드롭 온보딩)가 밟는 땅의 위생 문제였다.

**결정**:
1. **ID 규칙 단일 진실원**: `core/repo_id.py` 신설. 8곳에 복제돼 있던
   `^[a-z][a-z0-9_]{0,63}$`을 파이썬 1곳(이 모듈) + JS 1곳
   (create-document.js `_DOC_ID_PATTERN`, 정본과 짝 명시)으로 수렴.
   기존 이름(`_DOC_ID_PATTERN`·`_INTERP_ID_PATTERN`·`_REPO_ID_PATTERN`)은
   하위 호환 별칭으로 유지.
2. **경로 검증 통일**: `_state.require_repo_path(repo_type, repo_id)` 신설 —
   실패 시 `RepoPathError`를 던지고 server.py의 예외 핸들러가 이 프로젝트
   에러 규약(`{"error": ...}` + 400/500)으로 변환한다. 6개 라우터 ~95지점의
   인라인 `_library_path / "documents" / id` 조립을 1줄 치환으로 대체.
   read 경로도 이제 ID 형식(경로 탈출)을 검증한다. best-effort 루프 2곳
   (source_refs 커밋 해시 보강)은 요청을 거절하지 않도록 `_resolve_repo_path`
   (None 반환)로 처리해 기존 관용 동작을 유지.
3. **create-from-url 롤백**: add_document 성공 이후의 마무리 단계(manifest
   재작성·git commit) 실패 시 문헌 폴더를 정리하고 예외를 재전파 —
   “실패 = 아무것도 안 남음”을 create-from-files와 등가로 보장.
   git.Repo는 with 문으로 열어 Windows 핸들 잠금을 줄였다.
4. **사이드바 갱신 단일화**: create-document.js `_refreshSidebar`가
   workspace.js `loadLibraryInfo`(정본)에 위임. 해시 복원은
   `{restoreHash: false}` 옵션으로 꺼서 생성 직후 화면 재탐색을 방지.

**의도적 보류 — JS 전역 결합(ES 모듈 전환)**: 28개 비모듈 스크립트와
`viewerState` 전역 변이는 남는다. 전환은 전 파일 이식 + 로드 순서 재설계가
필요한 재작성급 변경인데 프론트 테스트가 0건이라 위험/이득이 맞지 않는다.
착수 조건: 프론트 스모크 테스트(최소 초기화·문헌 열람 경로)가 먼저 생겨야 한다.

**행동 변화(의도됨)**: 형식이 잘못된 ID로 read API를 부르면 이전에는
404(“없음”)였지만 이제 400(“형식이 올바르지 않습니다”)이다. 프론트는
`data.error`만 소비하므로 영향 없음. 트래버설 문자가 든 경로는 종전처럼
라우팅 단계에서 404로 걸러지고, 인코딩을 우회해 도달해도 검증에 걸린다.

**검증**: 전체 pytest 490 통과 + 라이브 API 실측(형식위반→400 통일 메시지,
미존재→404 유지, 정상→200; documents·interpretations·reading 라우터 표본).

**관련**: [D-052](#d-052-드래그-앤-드롭-온보딩--경로-설정-없는-첫-시작) ·
explain-diff: `git show 11944f1:docs/_archive/2026-09-22_sessions/session_dragdrop_onboarding.md`

---

## D-054: 문헌 생성 시 기본 해석 저장소 자동 생성 + 시작 창 정리

**날짜**: 2026-07-17

**결정**:
1. **기본 해석 저장소 자동 생성**: `create-from-files`·`create-from-url` 성공 직후
   `<doc_id>_interp`(hybrid, 문헌 제목 승계)를 자동 생성한다
   (documents.py `_auto_create_default_interpretation`). 실패해도 문헌 생성은
   유효하므로 예외를 삼키고 응답 `warning`으로만 알린다. 응답에
   `interpretation_id`가 추가되고 완료 메시지에 표시된다.
2. **시작 창 정리 (start_server.bat)**: 브라우저 오프너를 2초짜리 cmd 창 대신
   숨김 PowerShell(`start /b` + `-WindowStyle Hidden`)로 바꾸고, OpenAI OAuth
   프록시는 **창 없이**(`start /b`) 백그라운드로 돌리며 출력을
   `logs\openai-oauth.log`로 보낸다 — 보이는 창은 메인 서버 창 하나다.
   (1차 시도였던 `start /min` 최소화는 Windows 11 기본 터미널인 Windows
   Terminal이 최소화 지시를 무시해 실패했다 — 2026-07-17 실측. conhost 강제도
   실환경에서 실패해 창 없는 방식으로 확정. 로그인 안내는 로그 파일로 확인하고,
   메인 창을 닫으면 프록시도 함께 종료되어 잔여 프로세스가 없다.)

**근거**:
- 해석 저장소는 표점·번역·주석(L5-L7)의 전제 조건인데, 지금까지는 문헌 등록
  후 해석 탭에서 ID를 지어 수동 생성해야 했다 — doc_id와 같은 종류의 마찰.
  D-052의 “드롭 → 바로 작업”을 완성하려면 이 단계도 없어져야 한다.
  생성 비용은 폴더 골격 + git init 수준으로 저렴하고, 다중 해석 저장소
  모델(독립 해석 작업)과도 충돌하지 않는다 — 기본 하나가 미리 있을 뿐이다.
- `start_server.sh`(macOS/Linux)는 이미 `&` 백그라운드라 변경 불필요.
- 외부 표점 서비스는 모델 가중치를 **첫 표점 호출 때** lazy 로드해 수 분
  걸릴 수 있다. 본체 타임아웃을 60→300초로 늘리고, 상태 확인 엔드포인트
  (`GET /api/llm/punctuation/external/health`)와 경과 시간 진행 표시를 붙여
  “멈춘 게 아니라 로딩 중”임을 보여준다. 진행률(%)은 원리상 알 수 없어
  경과 시간 방식을 택했다.

**트레이드오프**:
- 채택: 항상 자동 생성. 거부 (옵트인 체크박스): 다이얼로그에 선택지를 하나
  더 얹는 것 자체가 이번에 없애려는 마찰이다. 원치 않으면 해석 탭에서
  삭제(휴지통)하면 된다.
- interp_id는 doc_id를 54자로 잘라 `_interp`를 붙인다 — 64자 규칙
  (core/repo_id.py) 안에서 충돌 접미사(_N) 여유를 남기기 위해서다.

**검증**: `tests/test_onboarding_api.py`에 interpretation_id·목록 등재 단언 추가,
전체 pytest 통과. 배치 파일은 수동 실행 확인 필요(창 2개 감소 기대).

**관련**: [D-052](#d-052-드래그-앤-드롭-온보딩--경로-설정-없는-첫-시작) 온보딩의 완결편.

---

## D-055: 추출 모드 — 작업 모드 분리 + 텍스트 레이어 산출물

**날짜**: 2026-07-25

**맥락**: 이 앱은 고서(古書)를 읽기 위해 만들어졌고 상단 탭 10개가 그 작업 순서를
그대로 드러낸다. 그런데 근현대 논문 스캔본에서 텍스트만 뽑으려 할 때 이 의례가 과하다.
수요는 형제 저장소 `cjk-refmanager`에서 나왔다 — 그쪽은 스캔 PDF를 **진단만 하고
넘기기로** 결정했고(비전 OCR을 서지 관리 유틸리티에 넣으면 유틸리티가 파이프라인이 된다),
그 공백을 이 저장소가 받는다.

실측(2026-07-25, 합성 논문 스캔본 3쪽)으로 확인한 마찰:
문헌 등록까지는 이미 **드롭 + 클릭 1회**로 끝난다(D-052·D-054). 병목은 그 다음이다.
텍스트를 얻으려면 《레이아웃 탭 → 자동감지 → OCR → 교정 탭 → OCR 채우기》가
**페이지마다** 필요하고, `POST .../ocr`은 레이아웃이 없으면 200 OK에 `status: partial`,
`errors: ["L3 레이아웃을 찾을 수 없습니다"]`로 **조용히 0건**을 반환한다.
게다가 기본 엔진은 《설치된 것 중 첫 번째》(registry.py)라 논문에도
`ndlkotenocr-full`(고전적 전용, **한글 인식 불가**)이 잡힌다.

**결정**:

1. **가르는 축은 문헌 종류가 아니라 《한 글자씩 교감(校勘)하는 작업인가》이다.**
   `collation`(교감, 탭 10개)과 `extract`(추출, 3개)를 상단 탭 오른쪽 토글로 오간다.
   추출 모드는 교감 전용 탭 7개(**편성·표점·현토·번역·주석·인용·이체자**)를
   `hidden`으로 감출 뿐이다. 모드 전환 함수 `_switchMode`, 각 패널, 저장 데이터는
   **하나도 바뀌지 않는다**. 숨겨진 탭이 활성이면 열람으로 폴백한다
   (제거된 `interpretation` 모드와 같은 방식).

   **왜 《고서/논문》이 아닌가**: 근대 영인본·활자본 문집·한문으로 쓴 논문처럼
   경계가 애매한 자료에서 사용자에게 《이건 둘 중 뭐냐》를 판정하라고 강요하게 된다.
   실제로 그 토글이 하는 일은 문헌 분류가 아니라 《표점·현토·이체자 단계를 쓸 것이냐》다.

   **남기는 셋에는 각각 이유가 있다**:
   열람(원본을 봐야 한다), 레이아웃(드물지만 일본어 세로쓰기 다단은 영역 지정이 필요하다),
   교정(인쇄 품질이 나쁘면 OCR 결과를 손봐야 한다).
   번역·주석·인용은 서지 관리 도구(cjk-refmanager)로 넘길 일이라 여기서 감춘다.

   **판별은 하지 않는다.** 앱이 《이건 논문이다》라고 추측하지 않고 사용자가 직접 고른다.
   자동으로 판단하는 것은 텍스트 레이어 유무뿐이며, 그것은 파일 속성이라 확실히 알 수 있다.
2. **모드는 문헌별로 `localStorage`에 기억한다** (`ctb.profile.<doc_id>`).
   한 서고에 고서와 논문이 섞이므로 문헌을 바꾸면 따라간다.
   문헌 파일에는 **아무것도 기록하지 않는다.**
3. **추출 모드로 바꿀 때 《비어 있는》 해석 저장소는 휴지통으로 옮긴다.**
   문헌을 만들면 해석 저장소가 함께 생기는데(D-054) 추출 작업은 L5-L7을 쓰지 않아
   빈 채로 목록에 쌓인다. 단 **내용이 하나라도 있으면 건드리지 않고** 그 사실을 알린다 —
   모드 전환은 표시를 바꾸는 일이지 데이터를 지우는 일이 아니다.
   삭제가 아니라 휴지통이므로 되돌릴 수 있다.
4. **스캔본 OCR은 《페이지 전면 LayoutBlock 1개》로 푼다** (`src/ocr/full_page_block.py`).
   레이아웃이 **비어 있을 때만** 페이지 전체를 덮는 블록 하나를 만든다. 그러면 기존
   파이프라인이 한 줄도 바뀌지 않고 그대로 돈다. 사람이 잡아 둔 레이아웃은 건드리지 않는다.
5. **권 단위 일괄 OCR** `POST /api/documents/{doc_id}/parts/{part_id}/ocr/batch` (SSE).
   **L2 자체가 체크포인트다** — 결과가 있는 쪽은 건너뛰므로, 끊고 다시 보내면 이어서 돈다.
   별도 상태 파일이 없다. 한글 불가 엔진(`ndlocr`, `ndlkotenocr`, `ndlkotenocr-full`)을
   고르면 **시작 시점에** 경고한다.
6. **산출물은 《텍스트 레이어를 텍스트 레이어 PDF》다** (`src/export/text_layer_pdf.py`).
   사이드카 `.txt`와 달리 복사·Ctrl+F·구조 분석(PageIndex)·참고문헌 추출이 한꺼번에 살아난다.
   `page.insert_text(..., render_mode=3)`(invisible)로 원본 이미지 위에 겹친다.
   출력은 `<문헌>/exports/{part_id}_text.pdf` — **`L1_source/`는 읽기만 한다.**
7. **born-digital PDF는 OCR을 아예 건너뛴다.** 등록 응답과 전용 라우트가
   텍스트 레이어를 진단하고(`born_digital` / `partial` / `scanned`),
   `POST .../text-import/from-text-layer`가 활자를 그대로 L4로 옮긴다.

**근거**:

- **D-004의 미구현분 이행이지 새 결정이 아니다.** D-004는 "층 번호와 실제 작업 순서는
  다를 수 있다"며 경로 B(L2 전체 OCR → L3 → L4)와 경로 C를 이미 유효하다고 못박았고
  "앱은 세 경로를 모두 지원해야 한다"고 적었다. `user-guide.md`도 "이 순서가 필수는
  아닙니다"라고 안내한다. **건너뛰기는 문서화돼 있었는데 UI에서 숨길 방법이 없었을 뿐이다.**
- **D-009의 계약을 깨지 않는다.** `L3 → crop → 엔진 → L2`와 "파이프라인 경유"를 그대로
  지킨다. 전면 블록은 그 계약의 **입력을 채워 줄 뿐**이고, 배치 라우트는 `run_page()`를
  부르는 루프다. 블록이 하나뿐이므로 "OCR이 읽는 순서를 지정한다"는 D-002의 의미론에도 맞다.
- **저장 데이터에 아무것도 추가하지 않으므로** `additionalProperties: false`인 스키마 7종,
  D-018 스냅샷(`schema_version: "1.0"`), 용어 규칙이 전부 무영향이다. 구현 중 스키마가
  실제로 두 번 막아섰고(`analysis_method` enum, `block_id` 패턴 `^p\d+_b\d+$`),
  둘 다 스키마를 고치지 않고 기존 값에 맞췄다.
- **텍스트 레이어 입히기는 새 의존성이 필요 없다.** PyMuPDF 1.27.1이 이미 있고,
  OCRmyPDF·Tesseract는 도입하지 않았다(D-039가 Tesseract를 CJK 정확도로 거부한 바 있다).

**트레이드오프**:

- 채택: **폰트를 임베드하지 않는 PDF 표준 CJK 폰트**(`fontname="korea"`) — 실측 **쪽당 +0.9KB**.
  거부: `TextWriter` + 폰트 임베드 — 같은 텍스트에 **+1,663KB/쪽**, `subset_fonts()`를 써도
  +10.6KB/쪽. 300쪽이면 감당할 수 없다. 대신 CJK CMap을 못 읽는 뷰어를 위해
  `embed_font=True` 옵션을 남겼다.
- 채택: **`localStorage`에 문헌별 프로필.** 거부: manifest에 `document_type` 필드 추가 —
  스키마가 `additionalProperties: false`라 개정이 강제되고 D-018 스냅샷 버전까지 파급된다.
  거부: 서버 설정 키 — `~/.classical-text-browser/config.json`에는 UI 토글을 담는 키가 없다.
- 채택: **전역 기본 엔진은 그대로 두고 요청 단위로 지정.** 거부: `registry`의 기본값을
  `llm_vision`으로 바꾸기 — 고서 사용자의 기본 동작이 바뀐다.
- 채택: **born-digital용 단순 추출 라우트 신설.** 거부: D-037로 봉인된 hwp-import 다이얼로그
  해제 — 그쪽은 "원문+번역+주석을 LLM으로 나눈다"는 다른 목적이고 "아직 안정적이지 않다"는
  D-037의 판단이 유효하다. 논문은 나눌 갈래가 없다. 사이드바 "가져오기" 버튼은
  **추출 모드에서만** 이 새 경로에 연결되고, 교감 모드에서는 봉인 그대로다.
8. **위치는 검출로 따로 얻는다** (`src/ocr/line_detector.py`).
   `llm_vision`은 bbox를 반환하지 않으므로(`llm_ocr_engine.py`) 그것만으로는
   텍스트를 원본 글자 자리에 놓을 수 없다. 그래서 **인식은 LLM Vision이,
   위치는 PaddleOCR 검출이** 맡는 분업을 쓴다. 검출은 《글자가 어디 있는지》만
   보므로 언어와 무관하다.

   **왜 PaddleOCR로 읽지 않는가** (실측 2026-07-25, 국한문 혼용 논문 1쪽):
   `lang=korean`은 한글 479자·**한자 0자**, `lang=chinese_cht`는 한자 202자·
   **한글 0자**를 읽었다. 두 모델이 상보적이라 국한문 혼용은 어느 하나로도
   읽을 수 없다. 반면 검출은 두 경우 모두 같은 위치를 정확히 짚었다.

   **줄 수가 정확히 맞을 때만 위치를 채운다.** 검출과 인식은 줄을 나누는 방식이
   다를 수 있는데, 어긋난 채로 순서를 맞추면 **모든 줄이 밀려** 위치가 없는 것보다
   나빠진다. 개수가 다르면 손대지 않고 순서 배치로 남긴다.

   **임계값은 쪽마다 탐색한다.** 고정값으로는 불가능하다는 것이 실측으로 드러났다 —
   2단 목차는 가로 간격 6% 이하여야 좌우가 갈리는데, 한시 대역이 있는 쪽은
   12% 이상이어야 낱말이 안 쪼개진다. 요구가 모순된다. 그러나 **정답 줄 수를
   이미 알고 있으므로**(LLM이 읽은 줄 수) 그것을 목표로 조합을 훑어 고른다.

   실측(같은 논문 15쪽): 고정 임계값 365/502줄(73%) → 적응적 탐색 **433/502줄(86%)**.
   못 맞춘 69줄은 순서 배치로 남았다. 쪽당 약 8초가 더 든다.

- **알려진 한계**: 검출로 자리를 못 찾은 줄은 왼쪽 여백에서 시작해 세로로 균등
  배치된다(x 고정, y 간격 일정). 그런 줄의 형광은 **한 줄 크기로 정확히 뜨지만
  그 자리에 글자가 없다.** 「위치가 대략적」이 아니라 **「위치가 틀렸다」**가 정확한
  서술이다. 한 줄이라도 그렇게 되면 산출물 메타데이터(`producer`)에
  `page-approximated`로 남겨 이 PDF만 보고도 알 수 있게 한다.
  PaddleOCR가 없는 환경에서는 검출 없이 전부 이 방식이 된다.
- **프론트 테스트 0건**이라는 D-053의 착수 조건에 걸린다. 그래서 변경을 마크업 속성
  추가와 함수 몇 개로 최소화하고 `_switchMode`를 건드리지 않았다. 검증은 jsdom 하네스로
  실제 `index.html` + `workspace.js`를 올려 44건 실측했으나, **이 하네스는 저장소에
  포함하지 않았다**(npm 의존성 도입은 별건). 정식 프론트 스모크 테스트는 여전히 미결이다.
- **`hidden` 속성이 CSS에 져서 탭이 하나도 숨지 않았다** — 구현 중 실제로 겪은 결함이다.
  `hidden`의 기본 동작(`display:none`)은 브라우저 기본 스타일시트라, 작성자 스타일시트의
  `.mode-tab { display: flex }`가 우선순위로 덮어쓴다. 속성은 정확히 붙었고 JS도 정상인데
  화면은 그대로였다. `workspace.css` 맨 위에 `[hidden] { display: none !important }`를
  두어 해결했다. `!important`를 쓴 것은 《이 요소는 지금 의미가 없다》가 어떤 레이아웃
  규칙보다 우선해야 하고, 그러지 않으면 `display`를 지정하는 규칙을 추가할 때마다
  같은 함정을 다시 밟기 때문이다.
  **jsdom은 이 결함을 재현하지 못한다** — 수정을 빼고 돌려도 탭 검사는 통과했다.
  즉 이 부류의 버그는 현재 하네스로 잡히지 않으며, 브라우저 실측이 유일한 수단이다.
- **정적 파일에 `Cache-Control`이 없어 고친 JS·CSS가 반영되지 않았다.** 기본
  `StaticFiles`는 캐시 헤더를 붙이지 않아 브라우저가 `Last-Modified`로 캐시 기간을
  스스로 추정한다. `?v=` 쿼리를 손으로 올리는 방식은 올리는 것을 잊으면 같은 일이
  벌어진다. `_NoCacheStaticFiles`로 `no-cache, must-revalidate`를 붙였다.
  ETag가 함께 나가므로 변경이 없으면 304로 끝나 로컬에서는 비용이 없다.

**검증**: `uv run python -m pytest` — **550 passed**
(기존 490 + 신규 60: `test_text_layer_pdf.py` 19, `test_lite_mode_api.py` 27, `test_line_detector.py` 14).
API는 TestClient로 직접 호출해 응답을 확인했고(진단 3분류, 배치 재개 2/3건너뜀,
입히기 후 `search_for()` 좌표 오차 0.2pt, 원본 무수정, 빈 해석 저장소 정리 시
작업물 보존), 프론트는 jsdom으로 44건 + 부팅 재현(29개 스크립트 전 로드 후
DOMContentLoaded 발생) + CSS 계산 8건 실측. 브라우저 실측으로 최종 확인.

**관련**: [D-004](#d-004-층-번호와-실제-작업-순서는-다를-수-있다) 경로 B·C의 UI 이행.
[D-009](#d-009-ocr-엔진-플러그인-아키텍처) 파이프라인 계약 무손상.
[D-037](#d-037-hwphwpxpdf-가져오기-기능-일시-비활성화) 봉인 유지.
[D-054](#d-054-문헌-생성-시-기본-해석-저장소-자동-생성--시작-창-정리) 생성 흐름 무개입.
explain-diff: `git show 11944f1:docs/_archive/2026-09-22_sessions/session_extract_mode.md`

---

## D-056: LLM 사용 투명성 — 어느 모델로 얼마를 썼는지 보여 준다

**날짜**: 2026-07-26

**맥락**: OCR을 15쪽 돌리는 동안 사용자도 나도 **무엇이 처리하고 있는지 몰랐다.**
폴백 순서(Ollama → OAuth → Gemini → OpenAI → Anthropic)만 보고 《1순위가 무료
로컬이니 비용이 0일 것》이라고 여겼는데, `llm_usage_log.jsonl`을 열어 보니
전부 `gemini-2.5-flash`가 찍혀 있었다.

원인은 `ollama.py`의 비전 기본 모델 `gemma4:e4b`가 **설치돼 있지 않아서**였다.
호출이 실패하면 라우터가 조용히 다음 프로바이더로 넘어가므로 화면에는 아무 표시도
남지 않는다. 실제 금액은 $0.0084(15쪽)로 작았지만, **모르는 채로 유료 API가
소모되고 있었다는 것**이 문제다.

**결정**:

1. **Ollama 비전 모델을 자동으로 고른다.** 기본값이 설치돼 있지 않으면 설치된
   비전 모델 중에서 찾되 **클라우드를 우선**한다(로컬 소형 모델은 이 PC 사양에서
   성능이 떨어진다는 사용자 판단). `.env`의 `OLLAMA_VISION_MODEL`이 있으면 그것을
   먼저 쓴다. 결과는 캐시한다 — 매 쪽마다 `/api/show`를 부르면 OCR이 느려진다.
2. **과금 방식을 프로바이더 속성으로 명시한다** (`BaseLlmProvider.billing_model`).
   `metered`(Gemini·OpenAI·Anthropic) / `subscription`(OpenAI OAuth, Ollama 클라우드) /
   `free`(Ollama 로컬). Ollama는 한 프로바이더에 로컬·클라우드가 섞여 있으므로
   `billing_for_model()`이 모델 이름으로 가른다.
3. **구독 한도 사용을 《무료》라고 표시하지 않는다.** 구독형은 금액이 0으로
   기록되는데 그대로 《$0.00》을 띄우면 공짜로 오해한다. 실제로는 계정 한도를
   쓰고 있다. 호출 횟수·토큰을 보여 주고 《한도가 소모됩니다》라고 적는다.
4. **배치 완료 응답에 이번 실행의 사용량을 싣는다** — 모델, 호출 수, 토큰, 금액,
   과금 방식, 안내 문구. 추출 패널이 그것을 화면에 남긴다.
5. **추출 패널에서 비전 모델을 고를 수 있게 한다.** 목록에 과금 방식을 함께
   적는다(《구독 한도》 / 《종량 과금》 / 《로컬 무료》). 비우면 폴백 순서를 따른다.

**근거**:

- 이 저장소의 사용자는 비개발자 연구자다. 어느 API가 도는지 로그를 뒤져
  확인하라고 할 수 없다. **쓴 자리에서 보여야 한다.**
- 3,358쪽을 돌리면 종량제로는 약 $1.89, 구독형으로는 한도의 상당량이다.
  어느 쪽인지 모르고 시작하면 안 된다.

**트레이드오프**:

- 채택: 남은 한도는 **제공자 대시보드로 안내**. 거부: 앱에서 한도 조회 —
  실측(2026-07-25)으로 확인한 결과 Ollama 클라우드는 응답 헤더에 rate limit
  정보를 주지 않고(`X-RateLimit-*` 없음), 본문에도 사용량·잔여 한도가 없다.
  로컬 `/api/version`·`/api/ps`도 마찬가지다. 조회할 방법이 확인되지 않았으므로
  **있는 것처럼 만들지 않는다.**
- 채택: 비전 모델 **자동 탐지**. 거부: 기본값을 다른 모델로 하드코딩 —
  그 모델이 없는 환경에서 같은 사고가 반복된다.

**검증**: `uv run python -m pytest` — **556 passed**
(신규 4: 과금 분류, 《무료》로 표시하지 않음, 배치 응답의 usage, Ollama 모델별 판정).
실제 확인: Ollama 비전 모델 자동 선택 → `qwen3.5:397b-cloud`,
사용 기록 집계 → `gemini/gemini-2.5-flash` 15회 $0.0084.

**관련**: [D-055](#d-055-추출-모드--작업-모드-분리--텍스트-레이어-산출물) 추출 모드의 OCR 경로에 붙는다.

---

## D-057: 부분 재-OCR — 레이아웃을 고친 쪽을 기계가 찾아낸다

**날짜**: 2026-07-26

**맥락**: 논문 수십 쪽을 한 번에 OCR 하면 대개는 잘 나오지만 몇 쪽은 그렇지 않다.
2단 조판, 한시 원문과 번역이 나란한 쪽, 표가 있는 쪽이다. 이런 쪽은 레이아웃
탭에서 영역을 손으로 나눈 뒤 **그 쪽만** 다시 돌려야 한다.

그런데 배치 OCR은 《L2 결과가 있으면 건너뛴다》가 기본이다(중단 후 이어 돌리기
위해서다 — L2 자체가 체크포인트다). 그래서 손으로 고친 쪽까지 건너뛴다.
사용자 입장에서는 **영역을 나눴는데 결과가 그대로**다. 왜 그런지 화면에
설명이 없다.

**결정**:

1. **레이아웃이 OCR 이후에 바뀐 쪽을 자동으로 다시 돌린다** (`redo_changed_layout`,
   기본 켜짐). 사용자가 어느 쪽을 고쳤는지 기억해 쪽 번호를 입력할 필요가 없다.
2. **판정은 이미 저장된 데이터로 한다.** L2의 각 OcrResult에는 어느 LayoutBlock을
   읽었는지가 `layout_block_id`로 남아 있다. 이 집합과 현재 L3의 `block_id` 집합을
   비교한다 — 전면 블록 1개로 돌린 쪽을 3개로 나누면 집합이 달라진다.
   블록 수는 같고 영역만 조정한 경우는 파일 수정 시각으로 보되 **5초의 여유**를 둔다
   (파이프라인이 L3를 읽은 직후 L2를 쓰므로 시각이 붙어 있다).
3. **확실할 때만 다시 돈다.** `layout_block_id`가 null이거나(경로 B), L3가 없거나,
   판정에 필요한 정보가 부족하면 《안 바뀌었다》로 둔다. 오판의 대가가 비대칭이기
   때문이다 — 잘못 《바뀌었다》고 하면 쪽마다 LLM 호출이 다시 나간다.
4. **실행 전에 규모를 보여 준다** (`GET .../ocr/pending`). 몇 쪽이 미처리이고
   몇 쪽이 레이아웃 수정분인지, 그 쪽 번호가 무엇인지 버튼 옆에 적는다.
5. **수동 지정 경로를 함께 둔다** — 쪽 범위와 강제 재실행(`skip_existing: false`,
   패널의 「이미 처리한 쪽도 다시」)은 **독립된 두 스위치**다. 자동 판정은
   레이아웃이 바뀐 쪽만 찾으므로 《판형은 멀쩡한데 인쇄가 흐려 틀리게 읽힌 쪽》,
   《다른 모델로 다시 해 보고 싶은 쪽》은 사람이 골라야 한다.
   `pages=[12]` + `skip_existing=false` = **12쪽만 무조건 다시**.
   예상 규모 표시도 두 스위치를 함께 반영한다 — 범위를 무시하고 《전체가 다시
   돕니다》라고 말하면 300쪽 문헌에서 한 쪽을 고치려는 사람에게 300회를
   태울 것처럼 보인다. 범위만 지정하고 체크박스를 안 켰을 때는
   《켜세요》라고 안내해 이 경로를 발견할 수 있게 한다.
6. **폴더 배치에 쪽 단위 재개를 넣는다.** 기록 파일(`_load_done`)은 편 단위 재개만
   해 준다. 한 편의 중간에서 멈추면 그 편이 1쪽부터 다시 돌거나(비용 이중 지출)
   문헌 ID 충돌로 영영 실패했다. 문헌이 이미 있으면 다시 만들지 않고, 결과가 있는
   쪽은 건너뛴다.

7. **어느 쪽이 나쁜지 알아낼 수단을 함께 둔다** (`GET .../ocr/overview`).
   1~6은 전부 《12쪽이 나쁘다》를 이미 안다는 전제 위에 서 있었다. 그런데 텍스트를
   보는 경로가 쪽 단위뿐이라 15쪽이면 15번 눌러야 알 수 있고 300쪽이면 불가능하다.
   쪽마다 줄 수·글자 수·좌표 유무·본문 앞머리를 한 번에 돌려주고,
   `empty`(돌았는데 결과 없음) / `not_run`(아직 안 돌림) / `few_chars`(중앙값의
   40% 미만) / `no_position`으로 표시한다.
8. **훑어보기를 남겨 둔 탭으로 잇는다.** D-055는 추출 모드에 열람·레이아웃·교정을
   남겼는데, 정작 추출 패널은 그 탭들이 없는 것처럼 동작했다. 발견한 문제의
   모든 길이 《다시 OCR》로만 이어졌고, **같은 엔진·같은 레이아웃이면 결과도
   대체로 같다.** 행마다 세 갈래를 둔다 — 「대조」→ 교정 탭(원본 옆에서 글자를
   고친다. 몇 글자 오독은 이쪽이 빠르고 확실하다), 「영역」→ 레이아웃 탭
   (2단·표), 행 클릭 → 쪽 범위 편입(엔진·모델을 바꿔 다시 돌릴 때).
   탭 전환은 `_switchMode()`를 직접 부르지 않고 **탭 버튼을 클릭**한다 —
   하이라이트 처리가 `initModeBar()`의 핸들러 안에 있어 직접 부르면 어긋난다.
9. **만들기 전에 《다 봤는가》를 알린다.** 결과에 확신이 있으면 추출 화면에서 바로
   텍스트 레이어 PDF를 만드는 것이 가장 편한데, 그 확신은 쪽마다 대조해야 생기고
   300쪽에서는 기억에 의존하면 반드시 빠뜨린다. 쪽마다 확인 표시를 두고 진행률
   (`3/15쪽 확인`)과 남은 쪽을 산출물 절에 표시한다. **막지는 않고 알리기만 한다.**
   확인 기록은 **localStorage**에 둔다 — 사람의 작업 상태이지 문헌 데이터가
   아니고, 저장소에 넣으려면 스키마를 고쳐야 한다(작업 프로필과 같은 판단, D-055).
   확인 당시의 글자 수를 함께 적어 **다시 OCR 해서 내용이 바뀌면 확인이 저절로
   풀리게** 한다. 안 그러면 보지 않은 결과를 봤다고 기록한 셈이 된다.

**근거**:

- 스키마에 타임스탬프를 넣지 않은 이유: `layout_page` / `ocr_page` 스키마는 둘 다
  `additionalProperties: false`다. 시각 필드를 넣으려면 스키마를 고쳐야 하고
  교환 형식(D-018)에 영향이 간다. **판정에 필요한 정보가 이미 저장돼 있다.**
- 훑어보기를 만들자마자 실제 서고의 15쪽 논문에서 **1·2·3·13쪽이 빈 채로 남아
  있는 것**을 발견했다. 그 전까지 아무도 몰랐다 — 훑어볼 수단이 없었기 때문이다.
  미리보기 덕분에 머리글이 `玄同`이어야 할 쪽이 `友同`으로 읽힌 것도 함께 나왔다.
  **글자 수만으로는 정상으로 보이는 쪽이었다.**
- `few_chars`를 《틀렸다》가 아니라 《봐 두라》로 둔 이유: 표지·간지·참고문헌 쪽은
  원래 글자가 적다. 자동 판정으로 걸러 버리면 정상인 쪽을 다시 돌리게 된다.
  실제 글자 수와 본문 앞머리를 함께 주고 최종 판단은 사람에게 남긴다.
- **통계로 잡히는 것과 잡히지 않는 것을 구분해 화면에 적는다.** 훑어보기가
  잡는 것은 글자 수처럼 숫자로 드러나는 문제뿐이다. 위 `玄同`→`友同` 오독은
  글자 수가 다른 쪽과 같아 표시가 붙지 않는다. 《표시 없는 쪽 = 문제 없는 쪽》으로
  읽히면 훑어보기가 오히려 확인을 방해한다. 그래서 안내문 첫머리에
  《표시가 없어도 틀렸을 수 있습니다》를 넣고 「대조」로 유도한다.
- 빈 쪽 4개를 실제로 열어 보니 **정상적인 본문 첫 페이지**였다(제목·목차·본문·
  각주가 빽빽하다). 글자가 없어서 빈 것이 아니라 호출이 실패한 것이다.
  그래서 `empty`는 《다시 돌리면 나올 가능성이 높은》 쪽으로 안내하고,
  나머지 오독은 《다시 돌려도 대체로 같으니 교정에서 고치라》고 갈라 적는다.
- 중앙값은 **글자가 나온 쪽만** 놓고 낸다. 빈 쪽을 섞으면 기준선이 끌려 내려가
  진짜 부실한 쪽이 정상으로 보인다(위 논문에서 840 → 939).
- 사용자가 원래 구상한 흐름(《특정 쪽만 레이아웃을 다시 잡아 그 쪽만 다시 돌린 뒤
  전체 텍스트를 갱신》) 그대로다. 마지막 《전체 갱신》은 `embed_after`가 권 전체를
  다시 입히므로 이미 성립한다.

**트레이드오프**:

- 채택: 자동 판정. 거부: 쪽 범위를 손으로 입력 — 어느 쪽을 고쳤는지 사람이
  기억해야 하고, 틀리면 조용히 반영되지 않는다.
- 파일 수정 시각을 보조로 쓰므로 git으로 저장소를 다시 받은 직후에는 오판할 수
  있다. `use_mtime=False`로 끌 수 있게 두었고, 최악의 결과는 《불필요하게 한 번 더
  돈다》이지 데이터 손상이 아니다.
- `skip` 블록은 비교에서 제외한다. 포함시키면 집합이 영원히 어긋나 매번 다시 돈다.

**검증**: `uv run python -m pytest` — **598 passed** (신규 30).
수동 지정 경로는 6가지 조합(범위 유무 × 강제 유무)을 실제 마크업·실제 함수로
확인했고, 백엔드가 `pages=[3]` + `skip_existing=false`에서 **3쪽만** 건드리는 것을
회귀로 고정했다 — 범위를 무시하면 300쪽 문헌에서 한 쪽을 고치려다 300회를 태운다.
훑어보기는 실제 서고의 15쪽 논문에 걸어 **1·2·3·13쪽이 비어 있음**을 찾아냈다
(그 전까지 《15쪽 전부 완료》로 알고 있었다 — 훑어볼 수단이 없어 아무도 몰랐다).
훑어보기·검수 UI는 실제 응답을 jsdom에 태워 25가지를 확인 — 살펴볼 쪽 4개 표시,
《좌표 없음》이 모든 쪽에 해당할 때 한 번만 안내, 쪽 클릭 시 이동·범위 편입·해제,
「대조」·「영역」이 탭을 열되 쪽 범위는 건드리지 않음(stopPropagation),
확인 표시가 localStorage에 글자 수와 함께 남고 **내용이 바뀌면 저절로 풀림**.
실제 데이터 확인: 15쪽 논문(`C:\tmp\ctb_ui2`)에서 다시 돌 쪽 `[]` → 사본의 12쪽을
2단으로 나눈 뒤 `[12]`, 사유 《OCR 당시 블록 1개 → 현재 2개》. 2단 레이아웃은
`save_page_layout()`의 스키마 검증을 통과했다. CLI 재개는 가짜 파이프라인으로
확인 — 2쪽까지 돌고 끊긴 뒤 재실행하면 3쪽만 호출된다.

**관련**: [D-055](#d-055-추출-모드--작업-모드-분리--텍스트-레이어-산출물) 추출 모드의 배치 OCR에 붙는다.
[D-009](#d-009-ocr-파이프라인-계약) 계약은 그대로다 — 이 판정은 파이프라인 바깥에서 《돌릴지 말지》만 정한다.

---

## D-058: 배포용 LLM 연결 — 「닿는가」와 「인증됐는가」를 나눈다

**날짜**: 2026-07-26

**맥락**: 배포판에서는 각자 자기 계정으로 LLM을 연결해야 한다. API 키 방식은
《`.env`에 키를 넣으세요》로 끝나지만, 구독형(Ollama 클라우드·OpenAI OAuth)은
**터미널 로그인**이 필요하고 앱이 대신할 수 없다.

더 나쁜 것은 그 중간 상태다. **Ollama 서버는 로그인하지 않아도 뜬다.** 그래서
`is_available()`은 True인데 `:cloud` 모델을 부르면 실패하고, 라우터가 조용히
다음 프로바이더(유료 API)로 넘어간다. D-056에서 실제로 겪은 사고가 이것이다 —
무료로 도는 줄 알았는데 Gemini가 처리하고 있었다.

**결정**:

1. **`GET /api/llm/accounts` 신설.** 프로바이더마다 《닿는가(`reachable`)》와
   《인증됐는가(`authenticated`)》를 **따로** 판정하고, 넷 중 하나로 요약한다:
   `ready` / `needs_signin` / `needs_key` / `offline`.
   `/api/llm/status`는 《가용한가》만 주므로 이 구분을 담을 수 없다.
2. **못 쓰는 프로바이더는 무엇을 해야 하는지 함께 준다** (`setup_kind`, `setup_steps`).
   `env_key`는 키 발급 URL과 `.env` 변수명을, `cli_signin`은 터미널 명령을 그대로 적는다.
   앱이 대신 로그인할 수 없으므로 **화면에 명령이 있어야 한다.**
3. **Ollama의 로그인 계정을 조회한다** (`BaseLlmProvider.account_info()`).
   실측으로 `POST /api/me`가 이메일과 요금제를 준다는 것을 확인했다
   (GET은 405). 조회 수단이 없는 프로바이더는 `None`을 돌려준다 —
   **모르는 것을 안다고 하지 않는다.**
4. **과금 표시는 《실제로 쓸 모델》 기준으로 한다.** Ollama의 클래스 기본값은
   `free`(로컬)지만 이 PC가 실제로 고르는 비전 모델은 `qwen3.5:397b-cloud`다.
   클래스 값을 그대로 띄우면 《로컬 무료》로 보여 D-056의 오해가 재발한다.
   `_pick_vision_model()`을 물어 그 모델의 `billing_for_model()`을 쓴다.
5. **API 키는 응답에 싣지 않는다.** 화면은 《키가 있는가》만 알면 된다.

**곁다리로 고친 것**: `openai_oauth.is_available()`이 포트 10531~10540을
**직렬로** 훑어 프록시가 없으면 20.2초가 걸렸다(실측). 설정 화면이 그동안
멈추고, 이 프로바이더 하나 때문에 나머지 넷의 상태도 못 본다.
포트 스캔과 프로바이더 확인을 모두 `asyncio.gather`로 바꿔 **21.1초 → 2.2초**.

**근거**:

- 배포 시나리오에서 《왜 안 되는지》를 사용자가 스스로 알 수 있어야 한다.
  폴백이 조용히 다음으로 넘어가므로 화면에 표시가 없으면 원인을 알 방법이 없다.
- 이 저장소의 사용자는 비개발자 연구자다. 《OAuth 프록시를 띄우세요》가 아니라
  칠 명령을 그대로 보여 줘야 한다.

**트레이드오프**:

- 채택: 상태 표시 + 명령 안내. 거부: 앱이 로그인을 대행 —
  `ollama signin`·`openai-oauth`는 브라우저 인증을 거치므로 앱이 자격증명을
  다루게 된다. 다루지 않는 것이 안전하다.
- 채택: 조회 수단이 없으면 `authenticated: null`. 거부: 추측으로 채우기.
- **남은 한도는 여전히 알 수 없다.** `/api/me`는 요금제만 주고 사용량·잔여
  한도가 없다(실측 2026-07-26: 응답 헤더에도 `X-RateLimit-*` 없음).
  D-056의 《제공자 대시보드로 안내》 결정은 그대로다.
- 브라우저 육안 확인을 못 했다(Chrome 확장 미연결). 실제 서버 응답 + jsdom으로
  렌더링을 검증했으나, D-055에서 jsdom이 놓친 CSS 결함 같은 것은 이 방법으로
  잡히지 않는다. 프론트 테스트 미결(D-053)이 여기서도 걸린다.

**검증**: `uv run python -m pytest` — **598 passed** (신규 12).
실제 확인: 이 PC에서 Ollama `ready`(로그인한 계정, pro, `qwen3.5:397b-cloud`
→ 구독 한도), OpenAI OAuth `offline`, Gemini·OpenAI `ready`(종량), Anthropic
`needs_key`. 응답에 API 키가 실리지 않는 것을 회귀 테스트로 고정했다.
설정 패널 렌더링은 실제 서버 응답을 jsdom에 태워 5행이 빈 칸 없이 그려지는 것을 확인.

**관련**: [D-056](#d-056-llm-사용-투명성--어느-모델로-얼마를-썼는지-보여-준다)의 연장이다.
D-056이 《쓰고 나서 얼마를 썼나》라면 이것은 《쓰기 전에 무엇으로 도는가》다.


---

## D-059: 설치 프로필 — 무엇에 쓰는지가 이름에 보이게

**날짜**: 2026-07-26

**맥락**: 「논문만 OCR 하려는 사람에게 전체 앱이 무겁고 복잡하지 않겠나」라는
물음에서 시작했다. 재 보니 **기본 설치는 이미 가벼웠다** — 무거운 것은 전부
extra였다(paddle 376.8MB, cv2 133.7MB, 그 전이 의존 165MB).

진짜 문제는 용량이 아니라 **안내**였다. README가
《오프라인 OCR 설치: `--extra ndlkotenocr` (고전적 전용, **권장**)》이라고 적어
두었는데, 그 엔진은 **한글을 인식하지 못한다.** 한글 논문을 하려는 사람이
안내를 따르면 170MB를 깔고 결과도 못 얻는다.
ndlocr / ndlkotenocr / ndlkotenocr-full이 나란히 있어 「오프라인 OCR」로
뭉뚱그려진 것이 원인이다.

**결정**:

1. **PaddleOCR를 기본 번들로 올린다** (약 377MB). 없으면 텍스트는 들어가되
   줄 위치를 몰라 왼쪽 여백에 균등 배치된다 — 검색은 되지만 형광이 글자 없는
   자리에 뜬다(실측: 502줄 중 433줄 제자리 → 0줄). 《설치 안내를 따랐는데
   형광이 엉뚱한 곳에 뜬다》를 기본값으로 두지 않는다. 사용자 판단.
2. **extra 이름을 용도로 짓는다** — `japanese`(일본어 근현대) /
   `classical`(고서) / `classical-gpu`(고서 최고 품질).
   예전 이름은 별칭으로 남겨 기존 스크립트를 깨뜨리지 않는다.
3. **`requires-python`에 상한을 적는다** (`>=3.10,<3.13`).
   원인은 **paddlepaddle**이다 — paddleocr는 순수 파이썬에 `>=3.8`이라 3.13에서도
   설치된다. paddlepaddle이 컴파일 패키지인데 휠이 cp310·cp311·cp312까지만 있다
   (uv.lock 실측). 하한 3.10은 그대로 둔다 — 기본 의존성 **열 개**가 `>=3.10`을
   선언하므로 근거가 있다(fastapi·uvicorn·pymupdf·pillow·jsonschema·google-genai·
   regex·cssselect·fpdf2·python-multipart).
4. **CLI가 OCR 결과를 남기는 것을 기본으로 한다** (`--drop-workspace`로 지움).
   기존 기본값은 지우는 것이었는데, 그러면 《CLI로 빠르게 돌리고 이상하면 GUI로
   검수한다》는 흐름이 **성립하지 않는다.** 볼 것이 없어 OCR을 처음부터 다시
   돌려야 하고 쪽마다 LLM 호출이 다시 나간다.
5. **CLI 출력을 UTF-8로 고정한다.** 한국어 Windows의 cp949 콘솔에서
   `--help`가 `UnicodeEncodeError`로 **죽고 있었다**(실측). 안내문에 《—》가
   들어 있기 때문이다. 도움말을 볼 수 없으면 CLI를 쓸 수 없다.

**근거**:

- 앱을 둘로 나누지 않는다. 하나의 저장소에 **두 진입점**(CLI·GUI)이 있고
  CLI의 산출물이 곧 GUI의 입력이다. 4번이 없으면 그 연결이 끊긴다.
- 이름이 용도를 말하지 않으면 사용자는 문서를 읽어야 알 수 있고, 문서가
  틀리면 그대로 잘못 설치한다. `ndlkotenocr`보다 `classical`이 낫다.

**트레이드오프**:

- 기본 설치가 약 377MB 커진다. 대신 《형광이 엉뚱한 곳에 뜨는》 기본 상태가
  사라진다. 사용자가 용량보다 결과의 쓸모를 택했다.
- Python 3.13을 쓸 수 없다. paddlepaddle이 3.13 휠을 내면 상한을 풀 수 있다.
  이 제약은 원래도 `.python-version`으로 걸려 있었고, 메타데이터에 옮겨 적어
  실패 메시지를 알아볼 수 있게 만든 것이다.
- 작업 서고를 남기므로 디스크를 더 쓴다(실측 문헌당 약 29KB, 대부분 `.git`).
  63편이면 2MB 미만이라 검수 가능성과 바꿀 만하다.

**검증**: `uv run python -m pytest` — **605 passed** (신규 2).
`uv run python -m cli embed-folder X --help`가 정상 출력(이전에는 종료 코드 1로
죽었다). extras 재편 후 `tomllib`로 파싱 확인 — japanese·classical·classical-gpu와
예전 이름 3종이 모두 해석된다.
의존성 무게는 site-packages 실측: paddle 376.8MB, cv2 133.7MB, pymupdf 50.6MB,
pandas 40.6MB, onnxruntime 34.8MB.

**관련**: [D-057](#d-057-부분-재-ocr--레이아웃을-고친-쪽을-기계가-찾아낸다)의 쪽별 검수가
CLI 뒤에 이어지려면 4번이 필요하다.


---

## D-060: 논문 한 편의 경로 — 단계·메뉴·명령을 하나씩 줄인다

**날짜**: 2026-07-26

**맥락**: 추출 모드를 만들면서 탭은 줄였는데(D-055) 나머지는 그대로였다.
사용자가 셋을 짚었다 — 「사이드바 메뉴도 대부분 불필요하지 않나」,
「파일 첨부하면 두 단계씩 내려가야 되던데」, 「논문만 돌릴 사람에게
전체 앱이 무겁고 복잡하지 않겠나」.

**결정**:

1. **권이 하나뿐이면 트리에서 그 단계를 건너뛴다.** 문헌 → 권 → 쪽 구조는
   여러 권으로 나뉜 고서(蒙求 등) 때문에 필요하지만, 논문은 권이 언제나
   하나여서 그 단계가 **아무 정보도 주지 않으면서 클릭만 한 번 더 요구한다.**
   `manifest.parts`는 손대지 않는다 — 표시만 접는다.
   추출 모드 전용 규칙이 아니다. 단권 고서에도 그대로 이득이다.
2. **해석 저장소 전용 사이드바 패널 5종을 추출 모드에서 숨긴다** —
   검증 결과·의존 추적·엔티티·비고·인용 양식. 전부 해석 저장소를 읽거나
   (`interpretation.js`, `{interp_path}/_notes/`) 추출 모드에 없는 탭 전용이다
   (인용 양식 → 인용 탭). 탭과 같은 `data-profile="collation"` 표시를 붙여
   기존 로직이 그대로 처리하게 한다.
   **서고 브라우저·Git 이력·설정은 남긴다** — 셋 다 원본 저장소 쪽이다.
3. **한 줄 진입점 `cli ocr`을 만든다.** `embed-folder`는 「주제 폴더로 정리된
   수백 편」을 전제해 폴더 경로와 `--library`를 모두 요구한다. 한 편만
   처리하려는 사람에게는 그 전제가 전부 장벽이다.

       uv run python -m cli ocr 논문.pdf --execute

   파일 하나를 받아 임시 구조를 만들고, 서고는 `~/Documents/고전서지서고_추출`에
   알아서 잡고, 산출물을 **원본 옆에** `<이름>_text.pdf`로 놓는다.
   작업 서고는 남긴다 — 결과가 이상하면 GUI로 열어 검수해야 하기 때문이다(D-059).

**근거**:

- 앱을 둘로 나누지 않는다. 하나의 저장소에 두 진입점이 있고 CLI의 산출물이
  곧 GUI의 입력이다. 줄일 것은 **앱이 아니라 한 편을 처리하는 데 필요한
  동작 수**다.
- 사이드바 절은 재 보니 **10개 중 9개가 이미 조건부 숨김**이었다. 문제는
  「절이 다 떠 있다」가 아니라 눌러도 쓸모없는 버튼이 남아 있는 것이었다.
  실측하지 않았으면 없는 문제를 고칠 뻔했다.

**트레이드오프**:

- 단권 문헌에서 권 이름(`label`)이 화면에 나오지 않는다. 권이 하나면 그
  이름이 문헌 제목과 사실상 같으므로 잃는 정보가 없다고 봤다.
- 숨긴 패널을 보고 있다가 추출 모드로 바꾸면 서고 브라우저로 되돌린다.
  탭과 같은 처리다 — 안 하면 **돌아올 방법이 없는 화면에 갇힌다.**
- `cli ocr`은 파일을 임시 폴더로 복사한다. 원본을 아카이브로 「옮기는」
  단계가 원본을 건드리지 않게 하기 위해서다. 큰 PDF에서는 복사 비용이 든다.

**검증**: `uv run python -m pytest` — **605 passed**.
트리는 실제 구조로 jsdom 검증 8가지 — 단권은 권 노드 0개·쪽 15개가 한 번에
나오고 문헌 뱃지가 《15p》로 덮이지 않으며, 다권은 권 2개가 그대로 남고
권을 눌러야 쪽이 나온다.
사이드바는 **CSS를 주입해** `getComputedStyle().display === "none"`까지 확인했다
— D-055에서 `display: flex`가 `[hidden]`을 덮어쓴 전례가 있어 속성만 봐서는
부족하다.
`cli ocr`은 실제 논문으로 미리보기 실행 — 파일 하나를 받아 《15쪽, LLM 호출
예상 15회》를 보고하고 아무것도 바꾸지 않는다.

**관련**: [D-055](#d-055-추출-모드--작업-모드-분리--텍스트-레이어-산출물)가 탭에 쓴 방식을 사이드바로 넓힌다.
[D-059](#d-059-설치-프로필--무엇에-쓰는지가-이름에-보이게)가 작업 서고를 남기게 했으므로 `cli ocr` 뒤에 GUI 검수가 이어진다.


---

## D-061: 권 추가 — 문헌은 만든 뒤에도 자란다 (문헌 병합은 설계 필요)

**날짜**: 2026-07-26

**맥락**: D-060이 《권이 하나면 트리에서 그 단계를 접는다》로 가자, 사용자가
곧바로 되물었다 — 「그럼 반대로 단권에서 추가하거나 단권 두 개를 합치는
기능도 있어야겠지?」

재 보니 **둘 다 아예 없었다.** `parts`는 `add_document`와 `create-from-files`
**안에서만** 채워지고, 그 뒤에 손대는 API가 없다. 卷下를 뒤늦게 구하면
문헌을 지우고 처음부터 다시 만드는 수밖에 없었고, 그러면 이미 한 OCR·교정이
전부 사라진다. D-060이 이 문제를 만든 것은 아니지만 **더 드러나게 했다** —
단권 문헌에서 권 줄이 사라지면 《여기에 권을 더한다》는 자리 자체가 없어진다.

**결정 (①만 지금 한다)**:

1. **`POST /api/documents/{doc_id}/parts`** — 이미 있는 문헌에 PDF를 권으로
   더한다. 쪽 수는 열어서 세고, `part_id`는 스키마 패턴(`^[a-z][a-z0-9_]{0,31}$`)을
   지키며 문헌 안에서 유일한 다음 번호를 쓴다.
2. **PDF만 받는다.** 트리가 권을 PDF.js로 연다(`part.file`). 이미지 묶음을
   받으려면 `create-from-files`처럼 PDF로 합치는 처리가 필요한데 그것은 생성
   경로의 몫으로 두고, 여기서는 《이미 PDF인 것을 더한다》만 한다. 경계를 좁게
   두면 이 라우트가 생성 경로와 갈라질 여지가 줄어든다.
3. **같은 이름이 있으면 덮지 않고 `_2`를 붙인다.** 덮으면 앞선 권의 OCR
   결과가 가리키는 원본이 사라진다.
4. **저장 전에 manifest를 스키마로 검증하고, 실패하면 넣은 파일까지 되돌린다.**
   manifest가 깨지면 문헌이 통째로 열리지 않는다. 부분적으로 바뀐 상태를
   남기지 않는다.
5. **트리의 문헌 노드에 「＋」 버튼**(hover 시 노출, 삭제 버튼과 같은 방식).
   더하고 나면 트리를 다시 그리므로, 권이 2개가 되면서 D-060의 접힘이
   저절로 풀린다.

**미결 — ② 문헌 병합은 설계가 필요하다**:

따로 등록해 버린 卷上·卷下를 하나로 합치는 일이다. ①보다 훨씬 무겁고,
정하지 않은 것이 여럿이라 **지금 구현하지 않는다.**

- **쪽 번호가 겹친다.** 두 문헌 모두 L2/L3/L4가 1쪽부터 시작한다. 합치면
  뒤 문헌의 쪽을 밀어야 하는데, 그러면 이미 저장된 파일 이름
  (`{part_id}_page_NNN.json`)과 그것을 가리키는 참조를 전부 다시 써야 한다.
- **해석 저장소를 어떻게 할지 모른다.** 각각 붙어 있으면 둘을 합칠지, 하나를
  버릴지, 둘 다 남길지가 데이터 손실과 직결된다.
- **Git 이력 둘을 어떻게 할지 정해야 한다.** 한쪽을 정본으로 삼으면 다른 쪽의
  작업 이력이 끊긴다.
- **되돌릴 수 없다.** ①은 잘못 더해도 그 권만 빼면 되지만, 병합은 두 문헌의
  구조를 섞는다.

**언제 다시 볼 것인가**: 실제로 겹치는 사례가 생겼을 때, 그 데이터를 보고
설계한다. 지금 상상으로 정하면 실제 사례와 어긋날 가능성이 크다.
그때까지의 대안은 **애초에 여러 권짜리는 등록할 때 파일을 여러 개 넣는 것**이다
— `create-from-files`가 PDF마다 별도 권으로 잡는다.

**근거**:

- 「卷下를 뒤늦게 구했다」가 「이미 따로 등록해 버렸다」보다 훨씬 흔하다.
  흔한 쪽을 먼저 막는다.
- ①이 있으면 ②가 필요한 상황이 줄어든다 — 새로 등록하는 대신 더하면 된다.

**트레이드오프**:

- 이미지를 권으로 더할 수 없다. 새 문헌으로 만든 뒤 합쳐야 하는데 그 《합치기》가
  바로 미결인 ②다. 이미지 묶음을 뒤늦게 더하는 일이 실제로 생기면 그때 2번
  결정을 다시 본다.
- 권 이름을 `window.prompt`로 묻는다. 이 저장소의 다른 다이얼로그와 모양이
  다르지만, 파일 하나를 더하는 데 전용 다이얼로그를 만드는 것은 과하다.

**검증**: `uv run python -m pytest tests/test_add_part.py` — **8 passed**.
쪽 수 자동 인식, 이름 기본값, 같은 이름 충돌 회피, `part_id` 유일성·패턴,
PDF 아닌 것 거부, 없는 문헌 404, 추가 후 manifest 스키마 통과,
**기존 권의 OCR 결과와 원본이 그대로 남는 것**까지 고정했다.
실제 실행으로도 확인 — 蒙求(卷上 3쪽)에 卷下 5쪽을 더해 `vol2`가 붙었다.

**관련**: [D-060](#d-060-논문-한-편의-경로--단계메뉴명령을-하나씩-줄인다)이 접은 단계를 다시 펼 수 있게 한다.


---

## D-062: 폰트 임베드를 기본으로 — 검색되지 않는 한자를 남기지 않는다

**날짜**: 2026-07-26

**맥락**: Ollama로 한 편을 완주한 뒤 산출물을 대조하다 발견했다.
L2에는 있는 글자가 **PDF에서 사라져 있었다.**

```
L2 : 玄同 李安中研究     →  PDF: 玄同 李安中究
L2 : 勸郎合歡酒          →  PDF: 勸合歡酒
```

전수 집계(15쪽 논문): **51종 130자 누락.** `郎`(27회) `儂`(22회) `研`(16회) —
전부 한자이고 하필 **한시 인용문에 몰려 있었다.** Adobe-Korea1 charset에 없는
글자를 `insert_text(fontname="korea")`가 조용히 버린 것이다.

D-055는 이 방식을 《쪽당 +0.9KB, 추출·좌표검색 정상》으로 판단해 골랐다.
그 실측이 틀린 것이 아니라, **시험 텍스트가 우연히 Adobe-Korea1 안에
있었을 뿐**이다. 합성 데이터가 숨긴 결함이 하나 더 있었던 셈이다.

**결정**:

1. **`embed_font=True`를 기본값으로 한다.** 누락이 51종 130자 → **2종 2자**로
   줄고(남은 둘은 OCR이 잘못 읽은 한글 자모 조각이라 폰트 문제가 아니다),
   크기는 **쪽당 +4.9KB**다. 3,358쪽이면 +16MB.
2. **글자 크기를 《실제로 쓸 폰트》로 잰다.** `_fit_fontsize`가 항상 CID 폰트로
   재고 있어, 임베드하면 검색 형광 상자가 **26% 좁아졌다**(270pt 자리에 199pt).
   보이지 않는 텍스트라도 형광의 위치와 길이는 이 크기가 정한다.
3. **비임베드로도 끌 수 있게 남긴다.** 다만 그때는 위 손실을 감수하는 것임을
   docstring과 옵션 설명에 적는다.

**근거**:

- 산출물의 계약은 **《검색되는 PDF》**다(D-055). 연구자가 가장 찾고 싶어 할
  한자가 빠지면 그 계약이 깨진다. 0.9%(130/14,211자)라는 비율이 작아 보여도
  **손실이 균등하지 않다** — 평범한 한글 본문은 멀쩡하고 인용 한문만 빠진다.
- +16MB는 원본 스캔본(수백 MB) 옆에서 무시할 만하다.

**트레이드오프**:

- 파일이 5.4배 커진다(쪽당 0.9KB → 4.9KB). 원래 D-055가 피하려던 것인데,
  당시 계산의 대안은 **subset 없는 임베드(+1,663KB)** 였다. `subset_fonts()`를
  거친 실제 비용은 그보다 두 자릿수 작다.
- **이미 만든 산출물은 전부 이 결함을 갖고 있다.** 다시 만들어야 하지만
  OCR을 다시 돌릴 필요는 없다 — 입히기만 하면 되고 쪽당 1초 안쪽이다.

**검증**: `uv run python -m pytest` — **620 passed** (신규 3).
비임베드에서 **실제로 사라지는 것**까지 회귀로 고정했다
(`test_without_embedding_the_loss_is_real`) — 이 테스트가 깨지면 측정 전제가
달라진 것이므로 기본값 결정을 다시 봐야 한다.
실제 논문 재생성: 누락 51종 130자 → 2종 2자, 733KB,
`李安中研究` 5건 · `大東文化研究` 7건 · `勸郎合歡酒` 1건 · `儂不信` 1건 검색 성공
(고치기 전에는 0건).

**관련**: [D-055](#d-055-추출-모드--작업-모드-분리--텍스트-레이어-산출물)의 폰트 결정을 뒤집는다.


---

## D-063: 실사용에서 드러난 셋 — 없는 함수, 캐시, 겹치는 단위

**날짜**: 2026-07-26

**맥락**: 사용자가 실제로 써 보며 세 가지를 짚었다. 셋 다 자동 검증이
초록이었는데도 화면에서는 안 되던 것들이다.

**결정과 원인**:

1. **`goToPage`가 아예 없었다.** 추출 패널의 「대조」·「영역」·「다음 미확인
   쪽」이 전부 `typeof goToPage === "function"` 가드에 걸려 **조용히 아무
   일도 하지 않았다.** 오류도 콘솔 경고도 없었다.
   쪽 이동은 지금까지 **트리 노드를 클릭하는 것**으로만 됐다
   (`_selectPage`는 docInfo와 노드를 받는 비공개 함수다).
   → `sidebar-tree.js`에 `goToPage(pageNum)`를 만들었다. 노드가 있으면
   클릭해 기존 경로(저장 확인·프로필 전환·하이라이트·`onPageChanged`)를
   그대로 타고, 트리가 접혀 있으면 `_selectPage`를 직접 부른다.
   → 호출부의 《없으면 조용히 넘어가기》를 **화면에 알리기**로 바꿨다.
   가드가 결함을 숨기면 없는 것과 같다.
2. **레이아웃 탭이 늦게 반영됐다.** `loadPageLayout`만 `cache: "no-store"`
   없이 요청하고 있었다 — 저장소의 다른 8곳은 붙어 있고, **교정 탭은 세
   요청 모두 붙어 있다.** 그래서 《교정 탭은 바로 반영되는데 레이아웃만
   늦다》는 증상이 됐다. 배치 OCR이 L3 전면 블록을 새로 만들어도 브라우저가
   예전 응답을 그대로 줬다.
   → `no-store`를 붙이고, 배치 완료 시 텍스트와 함께 레이아웃도 다시 읽는다.
3. **《쪽》이 개수와 번호를 겸했다.** 쪽 범위를 비운 채 《실행하면 3쪽이 돕니다
   — 3쪽 미처리》가 뜨면 《3번 쪽》으로 읽힌다.
   → **개수는 「개」, 번호는 「쪽」**으로 갈랐다.
   《실행하면 쪽 3개가 돕니다 — 아직 안 함: 1, 2, 3쪽》

**함께 정한 것 (사용자 판단)**:

- **Git 이력을 추출 모드에서 숨긴다.** 확인해 보니 추출 흐름에서 원본 저장소에
  커밋되는 것은 문헌 등록·교정 저장·서지정보·권 추가뿐이고,
  **`L2_ocr/`·`L3_layout/`·`exports/`는 추적조차 되지 않는다**(untracked).
  즉 OCR 결과는 애초에 이력에 없다.
- **설정의 원격 저장소 절도 숨긴다.** Git 이력을 숨기는 것과 같은 이유다.
  추출은 산출물 PDF를 밖으로 내보내는 흐름이고, 저장소 동기화는 교감의 관심사다.
  → 추출 모드의 사이드바 아이콘은 **8개 중 2개**(서고 브라우저·설정)만 남는다.

**근거**:

- 셋 다 **자동 검증이 잡지 못한 것**이다. 특히 1번은 내가 검증에서 없는 함수를
  **가짜로 주입해** 통과시켰다. 스텁이 실제 계약과 어긋나면 테스트는 자기
  자신을 검증한다. 그래서 이번 검증은 **실제 `goToPage`를 그대로 실행**한다.
- 2번은 《교정 탭은 되는데 레이아웃만 늦다》는 사용자의 관찰이 원인을 곧바로
  좁혀 줬다. 두 화면의 차이가 `cache` 옵션 하나였다.

**트레이드오프**:

- 트리가 접힌 상태에서 `goToPage`를 쓰면 사이드바 하이라이트가 생기지 않는다.
  화면 이동은 정상이므로 기능은 성립하고, 하이라이트를 위해 트리를 강제로
  펼치는 것은 사용자가 접어 둔 뜻을 거스른다.
- Git 이력을 숨기면 추출 모드에서 교정 이력을 볼 수 없다. 교감 모드로 돌리면
  그대로 보이고, 데이터는 아무것도 지워지지 않는다.

**검증**: `uv run python -m pytest` — **620 passed**.
쪽 이동은 **실제 `goToPage`로** jsdom 검증 11가지 — 트리가 펼쳐졌을 때는
노드 클릭 경로를 타 하이라이트·`onPageChanged`까지 걸리고, 접혔을 때도
PDF 로드가 일어나며, 쪽 번호가 없으면 false를 준다.
사이드바는 CSS를 주입해 숨긴 6개와 원격 저장소 절의 computed display가
`none`인 것, 교감 모드로 돌아오면 8개가 다 보이는 것까지 확인했다.
문구는 6조합(범위 유무 × 강제 유무)을 다시 돌려 《개/쪽》이 섞이지 않는 것을 봤다.

**관련**: [D-060](#d-060-논문-한-편의-경로--단계메뉴명령을-하나씩-줄인다)의 사이드바 정리를 이어간다.
[D-057](#d-057-부분-재-ocr--레이아웃을-고친-쪽을-기계가-찾아낸다)의 「대조」·「다음 미확인 쪽」이 이 수정으로 비로소 동작한다.


---

## D-064: OCR 결과 되돌리기 + 아이콘 줄 접기

> **일부 바뀜(2026-10-11 정리)**: 쪽 백업·자리바꿈 되돌리기·아이콘 줄 접기는 그대로다. 교정 처리는 D-133(사람 교정을 새 글 위로 옮겨 붙임)에서 바뀌었다.

**날짜**: 2026-07-26

**맥락**: 두 가지가 이어서 나왔다.

첫째, **L2는 Git으로 추적되지 않는다**(D-063에서 확인). 모델을 바꾸거나
레이아웃을 고쳐 다시 돌리는 것이 추출 흐름의 일부인데(D-057), 결과가
이전만 못해도 돌아갈 길이 없었다. 그러면 《다시 돌려 보기》가 위험한 선택이 된다.

둘째, 추출 모드의 사이드바 아이콘이 둘만 남자(D-063) **줄 자체가 군더더기**가
됐다. 사이드바는 접을 수 있지만 **아이콘 줄은 접어도 남는다.**

**결정**:

1. **덮어쓰기 직전에 그 쪽의 작업 결과를 한 벌 남긴다** (`ocr/page_backup.py`).
   `<문헌>/.page_backup/{part}_page_NNN/` — 문헌 안에 두므로 옮기거나 지울 때
   함께 따라간다. **되돌아갈 수 있는 것은 직전 한 단계뿐이다** —
   백업은 덮어쓸 때마다 새로 뜨므로 `A → B → C`에서 되돌리면 **B**로 가고
   A는 이미 사라졌다. 《맨 처음 OCR로 되돌리기》가 아니다.
   Git으로 이력을 다 남기지 않는 이유: L2는 쪽마다 수십~수백 KB이고 돌릴
   때마다 통째로 바뀐다. 실제로 필요한 상황은 《방금 돌린 게 이전만 못하다》이고
   그건 한 단계로 해결된다.
1-1. **L2만이 아니라 L4까지 남긴다.** 처음에는 OCR 결과만 남겼는데,
   배치는 `fill_text_layer`로 **L4 교정 텍스트도 덮어쓴다**(교정 탭이 L4를
   읽으므로 채워 줘야 한다). 즉 **손으로 고친 교정이 재실행 때 사라졌다.**
   당시 코드 주석에 《사람이 고친 교정은 안전하다》고 적어 두었는데 사실이
   아니었다. L2만 되돌리면 《OCR은 예전 것인데 교정은 사라진》 어긋난 상태가
   되므로, `L2_ocr` · `L4_text/pages` · `L4_text/corrections` 셋을 함께 다룬다.
   백업 시점에 없던 파일은 되돌릴 때 **지운다** — 안 그러면 《그때 없던 교정》이
   되살아난다.
2. **되돌리기는 자리를 바꾼다** (`POST .../ocr/restore?pages=3`).
   되돌린 뒤 백업을 지우지 않고 현재 결과를 그 자리에 넣는다 —
   **두 상태를 오갈 수 있다.** 어느 쪽이 나은지 비교하다 돌아올 수 있어야 한다.
3. **빈 결과는 백업하지 않는다.** 《돌았는데 아무것도 못 읽은》 쪽으로 되돌릴
   이유가 없고, 남기면 되돌리기 버튼이 쓸모없는 곳에도 뜬다.
4. **아이콘 줄을 접을 수 있게 한다.** 폭을 `--activity-width` 변수로 묶어
   CSS와 JS가 한 곳을 보게 하고(전에는 세 곳에 `48px`이 박혀 있었다),
   접으면 `0px` + `display: none`이 된다.
5. **토글은 모드 바 왼쪽 끝에 둔다.** 줄을 접으면 그 안의 버튼으로는 되돌릴
   수 없다. **되돌릴 수단은 줄 밖에, 항상 보이는 자리에** 있어야 한다.
6. **펼 때는 서고 브라우저로 맞춘다.** 줄을 펴는 행동은 대개 《문헌을 보러
   간다》는 뜻이고 설정은 어쩌다 한 번 쓴다. 접기 직전에 설정을 보고 있었다는
   이유로 다시 설정이 열리면 한 번 더 눌러야 한다.

**근거**:

- 사용자 표현 그대로다 — 《그냥 로컬에다가 json으로 백업해두는 편이 심플》.
  Git에 넣으면 저장소가 부풀고, 정작 필요한 것은 직전 한 단계뿐이다.
- 아이콘 줄은 《접을 수 없는 것》이 아니라 《접을 이유가 없던 것》이었다.
  아이콘이 여덟일 때는 줄이 정보였고, 둘이 되니 여백이 됐다.

**트레이드오프**:

- 백업이 문헌마다 L2 한 벌만큼 디스크를 더 쓴다(쪽당 수십~수백 KB).
  `backup_before_overwrite: false`로 끌 수 있다.
- 되돌리기는 **한 단계**뿐이다. 세 번 돌려 보고 첫 번째로 가고 싶으면
  방법이 없다. 이력을 다 남기는 비용과 바꿨다.
  **설명에서 이 점을 흐리면 안 된다** — 《한 세대만 남긴다》는 표현은
  《맨 처음 것을 남긴다》로 읽힌다. 화면·문서·docstring 모두 《바로 직전》이라고
  적고, `A → B → C → 되돌리기 = B` 예를 함께 둔다.
- 아이콘 줄 접기는 교감 모드에서도 동작한다. 추출 모드 전용으로 막지 않은
  이유는, 아이콘이 여덟이어도 《지금은 넓게 보고 싶다》가 있을 수 있어서다.

**검증**: `uv run python -m pytest` — **633 passed** (신규 13).
백업은 되돌리기·자리바꿈·**직전 한 단계만 유지**(A→B→C에서 B로 감)·빈 결과 제외·백업 없을 때 False,
그리고 **손으로 고친 교정이 함께 되돌아오는 것**과 《백업 시점에 없던 파일은
되돌릴 때 사라지는 것》까지 고정했다.
화면은 되돌릴 수 있는 쪽에만 버튼이 뜨고, 누르면 `?pages=2`로 요청하며,
쪽 범위를 건드리지 않는 것(stopPropagation)을 확인했다. 라우트는 배치 2회 실행 후 `has_backup`이 False → True로 바뀌고
되돌리기가 `{"restored": [1]}`을 주는 것을 확인했다.
아이콘 줄은 CSS를 주입해 접었을 때 `display: none`·폭 변수 `0px`,
**토글이 줄 밖에 있어 접힌 상태에서도 눌리는 것**, 펼 때 서고 브라우저로
전환되는 것, 상태가 다음 실행에 유지되는 것까지 12가지를 확인했다.

**관련**: [D-063](#d-063-실사용에서-드러난-셋--없는-함수-캐시-겹치는-단위)에서 《L2가 이력 밖에 있다》고 적은 것에 답한다.


---

## D-065: 되돌리기의 자리 — 「새 OCR이 더 나쁠 때」 하나

> **일부 바뀜(2026-10-11 정리)**: 《OCR 되돌리기는 새 OCR이 나쁠 때 하나》는 그대로다. 3번 《재적용 안 함》은 D-133에서 《옮겨 붙임》으로 바뀌었다.

**날짜**: 2026-07-26

**맥락**: D-064에서 쪽 되돌리기를 만들고 나서 설명이 계속 꼬였다. 사용자가
같은 것을 여섯 번 다시 물었고, 그때마다 답이 달라 보였다. 원인은 기능이
아니라 **내가 규칙을 두 개로 만들어 놓고 하나처럼 설명한 것**이었다.

**결정**:

1. **백업은 OCR 재실행 때만 뜬다.** 교정 저장에는 두지 않는다.
   한때 《저장할 때마다》로 넓혔다가 되돌렸다 — 교정을 되돌리는 수단은
   교정 탭에 **이미 있고 더 낫다**: 항목별 삭제(고친 글자 하나만)와
   「모두 삭제」(그 쪽 교정 전부). 교정 기록은 《어느 글자를 무엇으로》의
   목록이라 **차수 제한이 없다.** 그 위에 쪽 통째 1단계 스냅샷을 얹으면
   성능은 더 낮으면서 개념만 늘어난다.
2. **용도를 이름과 안내에 박는다.** 버튼은 「OCR 되돌리기」이고,
   **새로 돌린 결과가 이전만 못할 때** 쓴다. 그 하나뿐이다.
3. **「직전 교정을 새 결과에 자동 재적용」은 하지 않는다.**

**왜 재적용을 하지 않는가** (사용자가 제기하고 사용자가 반박한 안):

   같은 글자는 또 잘못 읽힐 확률이 높으니 교정을 다시 적용하는 것이
   이상적으로 보인다. 교정 항목이 `original_ocr → corrected` 형태라
   위치와 무관하게 적용할 수도 있다. 그러나 세 가지로 깨진다.

   - 새 OCR이 **다르게** 틀리면 기록과 안 맞아 재적용이 안 된다
   - 새 OCR이 **맞게** 읽었으면 규칙만 남는다
   - **맞게 읽힌 글자까지 바꾼다** — `1 → 一` 규칙이 본문의 `1998`을 망친다

   이체자 사전 일괄 교정이 안전한 것은 **사람이 고른 대응표를 의도적으로**
   적용하기 때문이다. 한 쪽의 임시 교정을 자동 재생하는 것과는 다르다.
   지금의 《덮어쓰기》는 게으른 선택이 아니라 **보수적인 선택**이다.

**근거**:

- 도구가 하나의 문장으로 설명되지 않으면 그 도구는 잘못 놓인 것이다.
  「방금 한 것 취소」로 만들려다 조건이 붙었고, 「새 OCR이 나쁠 때」로
  좁히니 한 문장이 됐다.
- 이미 있는 수단(교정 목록)보다 못한 것을 새로 얹지 않는다.

**트레이드오프**:

- 교정을 두 번 저장하면 첫 저장 이전으로는 갈 수 없다. 그건 교정 목록의
  일이고, 되돌리기가 감당할 범위가 아니다.
- 재실행 뒤 교정을 다시 하는 수고는 남는다. 자동 재적용의 위험보다 낫다고 봤다.

**검증**: `uv run python -m pytest` — **633 passed**.
실측으로 핵심 흐름을 확인했다 — 1차 OCR 후 교정 → 재실행(교정 덮임) →
되돌리기 → **교정이 돌아온다.**

**관련**: [D-064](#d-064-ocr-결과-되돌리기--아이콘-줄-접기)의 범위를 좁힌다.


---

## D-066: 전체 점검 — API 응답에 캐시 금지를 서버가 붙인다

**날짜**: 2026-07-26

**맥락**: 유틸리티 전체를 훑어 이번 세션에 드러난 결함 부류가 더 남아 있는지
확인했다. 네 가지를 기계적으로 검사했다.

| 검사 | 결과 |
|---|---|
| 정의 없이 `typeof X === "function"`으로 부르는 함수 | **0건** (오탐 1건은 매개변수) |
| 프론트 API 호출 ↔ 백엔드 라우트 짝 (172 ↔ 180) | **0건** (오탐 22건은 정규식이 템플릿·쿼리를 자른 것) |
| 프론트가 읽는 응답 키 ↔ 백엔드가 내보내는 키 | **0건** (오탐 17건은 요청 본문·localStorage·프론트 자체 값) |
| 변하는 데이터를 캐시 지정 없이 읽는 GET | **47건** ← 실제 문제 |

**결정**:

1. **API 응답에 `Cache-Control: no-store`를 붙이는 미들웨어를 둔다.**
   API가 돌려주는 것은 작업 중에 바뀌는 데이터다(OCR 결과·레이아웃·교정·
   진행 상황). 헤더가 없으면 브라우저가 캐시 기간을 스스로 추정한다.
2. **호출부 47곳을 고치지 않는다.** 한 곳씩 붙이면 새로 쓰는 코드에서 또
   빠진다. 서버가 한 번 붙이면 그 부류가 통째로 사라진다.
3. **정적 파일은 `no-cache`를 유지한다.** 내용이 그대로면 304로 끝나
   본문 전송이 없다. API는 매번 달라지는 것이 정상이라 재검증할 값이 없다.
4. 추출 모드에서 **「OCR 채우기」 버튼을 숨긴다.** 배치가 L4를 이미 채워
   두므로 눌러도 같은 값을 다시 넣을 뿐이고, 손으로 고친 교정이 있으면 덮는다.

**근거**:

- D-063에서 레이아웃 탭이 늦게 반영되던 것이 정확히 이 부류였고,
  당시에는 그 한 곳만 고쳤다. 점검해 보니 같은 모양이 46곳 더 있었다.
  **한 곳을 고치고 끝냈으면 나머지는 사고가 날 때까지 남아 있었을 것이다.**
- 오탐이 39건 나온 것도 기록해 둔다. 자동 검사는 《없다》를 증명하지 못하고
  《볼 곳》만 좁혀 준다 — 39건은 사람이 하나씩 확인해 걸러냈다.

**트레이드오프**:

- 모든 API 응답에 헤더가 붙어 조건부 요청(304)의 이득을 포기한다.
  로컬에서 도는 앱이라 왕복 비용이 무시할 수준이고, 《고쳤는데 반영이
  안 된다》가 사라지는 값이 더 크다.

**검증**: `uv run python -m pytest` — **639 passed** (신규 6).
`/api/*`가 성공이든 실패(500)든 `no-store`를 돌려주는 것, 정적 파일은
`no-cache`를 유지하는 것, API가 아닌 경로는 손대지 않는 것을 고정했다.
`ruff check src/ tests/` 전부 통과(세션 내내 남아 있던 기존 2건 포함 정리),
JS 29개 파일 문법 검사 통과.

**관련**: [D-063](#d-063-실사용에서-드러난-셋--없는-함수-캐시-겹치는-단위)에서 한 곳만 고쳤던 것을 전체로 넓힌다.

---

## D-067: 레이아웃은 열면 이미 잡혀 있다 — 좌표는 환산하고, 저장은 앱이 한다

**날짜**: 2026-07-26

**맥락**: 배치 OCR을 돌린 뒤 레이아웃 탭을 열면 블록이 보이지 않았다.
저장 버튼을 누르면 그제야 나타났다. 실제 서고를 열어 보니 원인이 둘이었다.

| 쪽 | `image_width` | 만든 주체 |
|---|---|---|
| 1쪽 | 495 | 사람이 화면에서 저장 |
| 2~15쪽 | **991** | 배치 OCR(`ensure_full_page_block`, 2배 렌더) |

L3의 bbox는 《렌더된 페이지 이미지의 픽셀》 좌표인데, **몇 배로 렌더했는지가
만든 주체마다 달랐다.** 화면은 언제나 PDF 뷰포트(1배) 기준이라 991짜리 블록이
두 배 크기로 그려져 캔버스 밖으로 나갔다. 프론트는 이 차이를 만나면 bbox를
**통째로 고쳐 쓰고** `isDirty = true`로 표시했다 — 그래서 쪽마다 저장이 필요했다.

**결정**:

1. **데이터를 고치지 않고 그릴 때만 환산한다.** `_layoutScale() =
   뷰포트폭 / L3 image_width`를 두고 `_imageToCanvas`·`_canvasToImage`가
   함께 쓴다. L3는 자기 좌표계를 그대로 지킨다.
2. **블록이 0개인 쪽을 열면 「페이지 전면 1블록」을 만들어 곧바로 저장한다.**
   추출 모드만이 아니라 **교감 모드에서도** 그렇게 한다. 쓰기 방향만
   프로필로 가른다(논문 `horizontal_ltr` / 고서 `vertical_rtl`).
3. 블록이 **이미 있으면 절대 건드리지 않는다.** 자동 생성은 0개일 때만이다.

**근거**:

- 좌표계를 고쳐 쓰는 방식은 **L2와의 정합을 깬다.** L2의 줄 bbox는 파이프라인이
  실제 렌더 크기로 저장하고, 텍스트 레이어 PDF는 배율을 `L3 image_width /
  페이지 폭`으로 구한다(`text_layer_pdf._render_scale`). L3만 1배로 다시 쓰면
  좌표를 주는 엔진(Paddle·NDL)에서 글자가 두 배 어긋난 자리에 박힌다.
  **환산해서 그리기만 하면 어느 배율이든 정합이 유지된다.**
- 전면 블록 자동 저장은 D-004가 승인한 경로 B(레이아웃을 먼저 확정하고 OCR)의
  기본값을 앱이 대신 깔아 주는 것이다. 「쪽 전체가 본문」은 논문이든 고서든
  가장 흔한 출발점이고, 300쪽짜리에서 사람이 사각형을 그리고 저장을 누르면
  600동작이 된다. 이상하면 그때 고친다.

**트레이드오프**:

- 교감 모드에서 레이아웃 탭을 **열기만 해도** L3 파일이 생긴다. 되돌리기
  어려운 변화는 아니지만(블록 1개, git 커밋 없음), 《만진 적 없는데 파일이
  생겼다》는 놀람은 남는다. 사람이 그린 블록을 덮을 위험은 없다 — 0개일 때만이다.
- 이번 변경은 **프론트 전용**이라 pytest가 지키지 못한다. jsdom으로 좌표 환산과
  자동 저장을 검증했지만 정식 테스트로 승격하지는 않았다(D-053의 프론트 스모크
  테스트 부채가 그대로 남는다).

**검증**: `uv run python -m pytest` — **639 passed**(회귀 없음).
jsdom 13항목: 2배 L3(991)·1배 L3(495) 모두 블록이 캔버스(743×1041)에 오차 2px
안으로 꼭 맞게 그려지는 것, 그 과정에서 `isDirty`가 서지 않는 것,
`image_width`가 991로 유지되는 것, 블록 0개일 때만 PUT이 한 번 나가고
쓰기 방향이 프로필대로 갈리는 것을 고정했다.

**함께 고친 것**: 추출 패널이 `flex-shrink: 0`이라 부모(`overflow: hidden`)보다
길어지면 아래가 잘렸다 — 「쪽별 검수」를 펼치면 목록 끝과 「검색되는 PDF 만들기」
절이 통째로 보이지 않았다. 높이를 55%로 묶고 패널 안에서 스크롤시킨다.

**관련**: [D-055](#d-055)의 전면 블록 생성을 화면 쪽으로 넓힌다.
[D-053](#d-053)의 프론트 테스트 부채가 여전히 유효하다.

---

## D-068: 산출물은 다시 열어 재야 한다 — 텍스트 레이어가 0.24배로 박혔다

**날짜**: 2026-07-26

**맥락**: 내려받은 텍스트 레이어 PDF에서 드래그가 전혀 되지 않는다는 신고.
파일을 열어 재 보니 텍스트는 **있었다** — 495×694pt 쪽의 왼쪽 아래 구석에,
2.0~2.9pt 크기로.

| | 넣으려던 값 | 실제로 들어간 값 |
|---|---|---|
| 가로 위치 | 40pt | **9.6pt** |
| 글자 크기 | 12pt | **2.88pt** |
| 텍스트가 덮은 넓이 | 쪽의 약 60% | **쪽의 4%** |

두 값 모두 정확히 **0.24배**다. 원본 스캔 PDF의 내용 스트림이 이렇게 시작한다.

```
0.24 0 0 0.24 0 0 cm      ← q 밖에 있고, 되돌리는 Q도 없다
q 2064 0 0 2893 0 0 cm /I0 Do Q
```

스캐너가 2064×2893 픽셀을 495×694pt 종이에 맞추려고 적어 둔 배율이다
(495.36 ÷ 2064 = 0.24). 그 `cm`이 `q…Q` 밖에 있어 **그 뒤에 덧붙이는 모든
것이 0.24배로 줄어든다.** OCR도, 좌표 계산도, 배율 환산도 전부 맞았다.
마지막 《PDF에 써넣기》 한 단계에서만 끌려갔다.

**왜 이제야 드러났나**: `page.insert_text()`는 자기 출력을 `q…Q`로 감싸므로
이 영향을 받지 않는다. **폰트 임베드를 기본으로 바꾸면서(D-062)
`TextWriter` 경로로 갈아탔는데, `TextWriter.write_text()`는 감싸지 않는다.**

**왜 테스트가 못 잡았나**: `tests/test_text_layer_pdf.py`의 시험용 PDF를
**PyMuPDF로 만들었다.** 깨끗한 스트림이라 이 상황이 아예 생기지 않는다.
18개 시험이 전부 초록이었고, D-055는 《좌표 오차 0.2pt》라고, D-062는
《한자 소실 2자》라고 보고했다. 전부 **합성 PDF에서만** 참인 값이었다.

**결정**:

1. **`page.wrap_contents()`로 원본이 남긴 좌표 변환을 끊는다.** 기존 스트림을
   `q…Q`로 감싸 그 안에서 끝나게 한다. 원본 파일은 건드리지 않는다 —
   메모리에 연 사본에만 적용되고, `L1_source/`는 그대로다.
2. **산출물을 다시 열어 잰다**(`_audit_output`). 쪽마다 ①글자 크기 ②텍스트가
   덮은 넓이를 보고, 표본 3쪽은 ③**그 자리에 잉크가 있는지**까지 잰다.
   이상이 있으면 `warnings`에 실려 화면에 **남는다**(토스트가 아니다).
3. **시험용 PDF에 《되돌리지 않은 변환》을 가진 것을 추가한다.** 실제 논문의
   스트림 모양을 그대로 본떴다.

**근거**:

- 「제자리 502줄」 같은 숫자는 **시도의 기록이지 결과가 아니다.** 이번에
  로그도 API 응답도 《30줄 제자리》라고 말했고, 그것은 사실이었다 —
  그 30줄이 어디에 얼마만 하게 놓였는지는 아무도 재지 않았을 뿐이다.
  원본이 이미지뿐인 이상, 확인할 길은 **결과물의 잉크를 재는 것**밖에 없다.
- 실측(박준원 2001, 15쪽): 고친 뒤 글자 7.4~32.6pt, 쪽의 62%를 덮고,
  텍스트가 놓인 자리의 잉크 밀도가 쪽 평균의 **2.7~4.8배**. 고침을 빼면
  0.7배로 떨어지고 검사기가 잡아낸다(양방향 확인).

**트레이드오프**:

- 산출물을 한 번 더 열고 표본 3쪽을 렌더한다. 15쪽에서 1초 미만이고,
  300쪽이어도 표본은 3쪽으로 고정이라 늘지 않는다.
- 잉크 검사는 **좌표를 얻은 쪽에만** 건다. 좌표가 없어 순서대로 늘어놓은
  쪽은 원래 글자 위가 아니므로(이미 알린다) 거짓 경보가 된다.

**되돌릴 수 없는 결과**: **이 고침 이전에 만든 텍스트 레이어 PDF는 전부
쓸 수 없다.** 서고 4개를 훑어 확인했고(최소 글자 1.2~1.8pt) 다시 만들었다.
사용자가 이미 내보낸 파일이 있다면 그것도 다시 만들어야 한다.

**관련**: [D-062](#d-062)의 폰트 임베드 전환이 이 결함을 들여왔다.
[D-053](#d-053)의 《프론트·실물 검증 부채》가 백엔드에도 있었음이 드러났다 —
합성 입력만으로는 파일 형식을 다루는 코드를 지킬 수 없다.

---

## D-069: 릴리스 전 전수 감사 — 조용히 틀리던 넷과 죽은 코드 1,000줄

**날짜**: 2026-07-26

**맥락**: v1.2.0 직전에 저장소 전체를 훑었다. 프론트 27,257줄·백엔드 111개
모듈을 정적 분석 + 정독으로 봤고, **오류를 내지 않고 조용히 틀리는** 부류를
찾는 데 집중했다. D-068이 정확히 그 부류였기 때문이다.

**결정 1 — 다권본에서 엉뚱한 권을 읽던 것을 고친다.**

세 곳(`image_utils.py` · `pipeline.py` · `llm_ocr.py`)이 `L1_source/*.pdf`를
glob 해서 **첫 번째**를 썼다. glob은 순서를 보장하지 않을뿐더러 **part_id를
아예 보지 않았다.** 卷下 5쪽을 OCR 하면 卷上 5쪽 이미지가 엔진에 넘어가고,
오류 없이 그럴듯한 결과가 저장된다. **원본과 텍스트의 대응이 조용히
끊어지는 것**이라 이 저장소가 지키려는 것을 정면으로 때린다.

`resolve_part_pdf(doc_path, part_id)` 하나로 모았다 — manifest가 정본이고,
못 읽을 때만 **이름 순서**로 물러난다. D-061(권 추가)로 다권본이 정상
기능이 된 뒤로 실제 사고 가능성이 열려 있었다.

**결정 2 — 사용자가 고른 LLM 모델이 무시되던 것을 고친다.**

L7 주석 AI 보조 4개 경로가 `llm_router.force_provider = ...`로 **라우터
객체에 속성을 대입**했다. `LlmRouter`에 그런 속성이 없다. 화면에서
《Claude로 돌려라》를 골라도 기본 폴백 순서대로 돌았고, 오류가 나지 않아
알 길이 없었다. `router.call(..., force_provider=...)` 인자로 바꿨다.

**결정 3 — JSON 저장을 원자적으로 한다.**

`Path.write_text()`는 **먼저 파일을 0바이트로 자르고** 쓴다. 그 사이에
정전·강제종료가 나면 `manifest.json`이 빈 파일이 되고 그 문헌은 통째로
열리지 않는다. 커밋 이전이면 되돌릴 길도 없다. `write_json_atomic()`
(임시 파일 → `fsync` → `os.replace`)을 정본으로 두고, 다섯 모듈에
복제돼 있던 `_write_json`이 전부 그것을 부르게 했다.

**결정 4 — 신뢰 경계 밖 문자열을 이스케이프한다.**

이 저장소에는 이스케이프 헬퍼가 이미 13개 있었다. 적용이 빠진 것이다.
가장 뚜렷한 경로: **드롭한 파일명 → 문헌 제목 → 사이드바 `innerHTML`**
(`documents.py:836` → `sidebar-tree.js`). `<img src=x onerror=…>.pdf`라는
이름의 파일을 끌어다 놓으면 스크립트가 돈다. OCR 원문·외부 사전 임포트도
같은 경계 밖이다. 12곳에 적용했다.

**결정 5 — 죽은 코드를 걷어낸다 (약 1,000줄).**

전부 《마크업이 사라졌는데 JS는 null 가드로 조용히 넘어간》 같은 패턴이었다.

| 무엇 | 규모 | 왜 죽었나 |
|---|---|---|
| 해석 저장소 「비교 모드」 | 약 880줄 + CSS 150줄 | DOM id 8개가 index.html에 **하나도 없다** |
| 「L5 종류: ○표점 ○현토」 라디오 | 마크업 + 상태 | 고른 값을 읽는 곳이 비교 모드뿐이었다 — **눌러도 아무 일도 안 일어났다** |
| `_renderVariantList` | 30줄 + CSS | 이체자 관리가 전용 탭으로 옮겨 가며 자리가 사라졌다 |
| `initPanelToggle` · `setupRowResize` | 30줄 | 하단 패널이 사이드바로 옮겨 갔다 |
| `_resolveAiAnnotationRange` · `PdfSeparateRequest` · 도달 불가 `return` 1줄 | — | 리팩터링 잔재 |

`hwp-import.js`(1,035줄)는 **남긴다.** D-037로 봉인된 것이고 AGENTS.md가
《재구현하지 말고 복원할 것》이라고 명시한다 — 죽은 코드가 아니라 잠긴 기능이다.

**근거**:

- 다섯 가지 모두 **자동 테스트가 초록인 채로** 살아 있었다. 테스트는
  단권 문헌·더미 엔진·합성 PDF·성공 경로만 본다. D-068과 같은 구조다.
- 죽은 참조 17건이 전부 `if (!x) return`으로 감싸여 있었다. 예외가 나지
  않으니 《되지 않는다》가 《없다》처럼 보였다. 개발 중에는 `getElementById`
  실패를 경고로 남기는 편이 이 계열을 즉시 드러낸다(후속 과제).

**트레이드오프**:

- 「L5 종류」 라디오는 **화면에서 사라진다.** 실제로는 아무 동작도 하지
  않던 것이라 기능 손실은 없지만, 눈에 보이던 것이 없어진다.
  표점·현토는 상단 작업 탭으로 각각 들어간다.
- 「비교 모드」 880줄을 되살리려면 마크업부터 다시 만들어야 한다.
  삭제 지점마다 《무엇이 있었고 되살리려면 어떻게 하는지》 주석을 남겼다.

**검증**: `uv run python -m pytest` — **655 passed**(신규 10:
다권본 5 + 원자적 쓰기 5). ruff·JS 문법 29개 통과. 임포트 107개 전수 성공
(선택적 의존성 3개 제외). 죽은 참조 17건 → **1건 → 0건**.
XSS는 jsdom으로 실제 페이로드 4종을 넣어 《실행되지 않고 글자로만 보이는 것》을
확인했다(대조군으로 이스케이프 없으면 실제로 `<img>`가 생기는 것도 함께 고정).
다권본은 卷上·卷下 2권을 만들어 **같은 쪽 번호의 이미지가 서로 다른 것**을
직접 확인했다 — 자동 테스트가 못 잡는 자리라 실물로 봐야 한다.
서버를 띄워 화면·정적 파일·API 7종이 200으로 응답하는 것까지 확인했다.

**관련**: [D-068](#d-068)과 같은 부류를 찾으려고 시작한 감사다.
[D-061](#d-061)의 권 추가가 결정 1의 위험을 실제로 열어 두고 있었다.

---

## D-070: 설치는 두 갈래, 엔진 이름은 NDL 그대로

**날짜**: 2026-07-26

**맥락**: README의 빠른 시작이 「저장소 통째로 내려받기」와 「기본 설치만으로
전부 됩니다」를 나란히 적어 두어, 읽는 사람이 **설치가 가벼운 줄로** 읽었다.
실측하면 표준 설치는 **약 828MB**다(paddle 377 · cv2 121 · pymupdf 51 · 나머지).

**결정 1 — 「가벼운 설치」는 두지 않는다.**

PaddleOCR를 빼는 경로는 D-055가 기본 번들로 못박은 것을 정확히 빼는 것이다.
게다가 OCR·PDF를 제외한 나머지 전부가 127MB라 무엇을 빼도 828MB 중 2%다.
갈림길은 기본 설치 안이 아니라 **기본(828MB)과 고서 GPU(+4.5GB)** 사이에 있다.

**결정 2 — 설치 규모와 쓰는 방식을 분리해 안내한다.**

「CLI는 가볍고 앱은 무겁다」는 오해가 있었다. 사실이 아니다 — `ctb` 명령과
웹 앱은 **같은 패키지, 같은 의존성**을 쓴다. 갈리는 것은 설치 규모(표준/가벼운)와
쓰는 방식(명령 한 줄/앱)이고, **둘은 서로 독립**이다. 빠른 시작을
1단계 내려받기 → 2단계 설치(두 갈래) → 3단계 쓰기(두 방식)로 나눴다.

**결정 3 — 오프라인 엔진은 NDL 이름을 앞세운다.**

extra 이름은 용도(`japanese`·`classical`·`classical-gpu`)로 두되, 문서에서는
**NDLOCR-Lite · NDL古典籍OCR-Lite · NDL古典籍OCR Full**을 엔진 이름으로 먼저 쓴다.

- 용도 이름을 붙인 이유(한글 논문에 고전적 전용 엔진을 설치하는 사고)는 그대로 유효하다.
- 그러나 세 엔진은 **일본 국립국회도서관이 CC BY 4.0으로 공개한 것**이고,
  출처 표기는 라이선스 의무다. 이름에서 NDL을 지우면 그 사실이 사라진다.
- 둘 다 적으면 된다 — 무엇에 쓰는지(extra 이름)와 무엇인지(엔진 이름).

**결정 4 — 비교 모드 백엔드를 걷어낸다.**

D-069에서 프론트 880줄을 지우고 백엔드는 「태그와 어긋나지 않게」 두었는데,
그 유예가 곧 잊혀질 부채다. `reading.py`의 `l5_compare`·`l5_compare_at_commit`
두 라우트와 `core.interpretation.get_l5_compare_at_commit()`을 지웠다(**301줄**).
라우트 185 → **183개**. 부르는 곳은 0이었다.

**트레이드오프**:

- 가벼운 설치는 `uv`의 `--no-install-package`에 기대므로 다른 설치 도구를
  쓰면 그대로 옮겨지지 않는다. 대상 사용자가 uv를 쓰는 것이 전제다.
- 828MB는 **개발 의존(pytest·ruff) 포함 실측**이다. 사용자 설치는 조금 더 작다.
- 비교 모드를 되살리려면 백엔드도 다시 써야 한다. 지운 자리에 주석을 남기지
  않았다 — 커밋과 이 카드가 기록이다.

**검증**: `uv run python -m pytest` — **655 passed**(라우트 삭제 후에도 동일).
ruff 통과. 서버를 띄워 화면·정적·API 4종 200 응답, 지운 `l5_compare`가 **404**를
돌려주는 것까지 확인. 용량은 `.venv/Lib/site-packages` 실측
(paddle 376.8MB · cv2 121MB · pymupdf 50.6MB · 전체 828.1MB).

**관련**: [D-055](#d-055)가 paddle을 기본으로 올린 근거는 유지한다.
[D-059](#d-059)의 extra 재편에 NDL 이름을 되살린다.
[D-069](#d-069)가 미룬 백엔드 정리를 끝낸다.

---

## D-071: 표점 컨테이너를 누구나 만들 수 있게 — 그리고 설치 용량을 실측으로

**날짜**: 2026-07-26

**맥락**: 「설치가 무겁다」의 실체를 실물로 재고서야 무엇이 무거운지,
무엇이 문제인지가 갈렸다.

| 무엇 | 문서 기재 | 실측 | 출처 |
|---|---|---|---|
| 기본 `uv sync` | 없었음 | **828MB** | 이 저장소 `.venv` |
| `--extra classical-gpu` | **약 340MB** | **약 4.5GB** | Windows torch 2.6+cu124 실측 |
| 표점 Docker | 없었음 | 본체와 무관 | 외부 모델·별도 서비스 |

**결정 1 — 표점 Dockerfile의 베이스를 인자로 받는다. 이것이 핵심이다.**

베이스가 특정 이미지로 고정돼 있으면 그것이 없는 PC에서는 GPU로 표점을
쓰려 해도 **빌드 자체가 불가능**하다.

```dockerfile
ARG BASE_IMAGE=pytorch/pytorch:2.6.0-cuda12.4-cudnn9-runtime
FROM ${BASE_IMAGE}
```

공식 이미지가 기본이라 GPU만 있으면 누구나 만든다. 이미 torch+CUDA 이미지를
가진 사람은 `BASE_IMAGE`로 넘겨 내려받기 3.5GB를 아낀다.

`docker-compose.yml`의 HuggingFace 캐시 볼륨도 `external: true`라 같은 문제였다 —
그 볼륨이 없는 PC에서는 **볼륨을 찾을 수 없다**며 기동이 실패한다.
이름만 인자로 받게 바꿔 기본은 알아서 만들어지게 했다.

**결정 2 — transformers에 `<5` 상한을 둔다.**

상한 없이 빌드했더니 **5.14.1**이 들어왔다. 이 서비스가 실제로 도는 것을 확인한
조합은 **4.57.3**뿐이다. `AutoModel` import는 5.x에서도 되지만 가중치를 실제로
불러 추론한 적이 없다. 이 저장소의 경험상 NLP 스택의 메이저 상승은 예외가 아니라
**조용한 오작동**으로 나타난다(D-044·D-056). 확인한 뒤에 올린다.

**결정 3 — `--extra classical-gpu`를 「약 4.5GB」로 정정한다.**

13배 틀린 값이 문서 세 곳에 있었다. Windows에서는 CUDA 런타임이 별도
`nvidia-*` 패키지가 아니라 **`torch/lib` 안에 통째로** 들어간다 — 그 폴더
하나가 4,359MB다. Linux도 torch 1,550 + nvidia 2,742 + triton 440 ≈ 4.7GB로 비슷하다.

**결정 4 — 「가벼운 설치」는 성립하지 않는다.**

PaddleOCR를 빼면 D-055가 기본 번들로 정한 것을 빼는 것이 되고, OCR·PDF를 뺀
나머지 전부가 127MB라 다른 무엇을 빼도 828MB 중 2%다. 갈림길은
기본(828MB)과 고서 GPU(+4.5GB)이지 기본 설치 안에 있지 않다.

**검증**: 공식 베이스에서 **실제로 빌드했다**(2026-07-26).
컨테이너 안에서 torch 2.6.0+cu124 · `torch.cuda.is_available()` **True** ·
RTX 3070 Ti 인식 · transformers 4.57.6 확인. 컨테이너를 띄워 `/health` 200
(`ready: true`), `/punctuate` 200 응답까지 확인. `docker compose config`로
기본 경로와 `BASE_IMAGE`·`HF_CACHE_VOLUME` 재정의 경로 양쪽 해석 확인.

**관련**: [D-070](#d-070)의 설치 안내를 실측으로 바로잡는다.
[D-055](#d-055)의 paddle 기본 번들 결정은 그대로다.

---

## D-072: 화면이 옛 버전을 말하고 있었다 — 버전의 정본은 한 곳

> **일부 바뀜(2026-10-11 정리)**: 《버전의 정본은 한 곳》과 `/api/app/version`은 그대로다. 읽는 방식은 `core.updater.current_version`(pyproject 직접)으로 바뀌었다.

**날짜**: 2026-07-26

**맥락**: 사용자가 추출 모드 화면을 캡처해 보냈다. 오른쪽 아래 상태바에
**`v1.1.4`**가 떠 있었다. v1.2.0을 태그하고 릴리스까지 낸 뒤였다.

버전을 적는 곳이 **셋**이었다.

| 어디 | 값 | 누가 고쳤나 |
|---|---|---|
| `pyproject.toml` | 1.2.0 | 릴리스 때 |
| `src/app/server.py` | 1.2.0 | 릴리스 때 |
| `index.html` 상태바 | **1.1.4** | **아무도** |

세 번째는 존재를 몰랐다. `docs/maintenance.md`에 릴리스 절차를 쓸 때도
「버전 올리기: pyproject.toml, server.py **두 곳**」이라고 적었다 —
정본이라고 세운 문서가 이미 틀린 사실을 담고 있었다.

**결정 1 — 버전의 정본을 `pyproject.toml` 하나로 줄인다.**

`server.py`는 `importlib.metadata.version()`으로 설치된 배포판에서 읽고,
화면 상태바는 새 엔드포인트 `GET /api/app/version`에서 받아 채운다.
`index.html`의 하드코딩은 지웠다. **적을 곳이 하나면 어긋날 수 없다.**

**결정 2 — 「실행 대상」 문구를 고친다.**

같은 화면에 「실행하면 쪽 2개가 돕니다」가 떠 있었다. 한국어가 되지 않는다.
D-063에서 《3쪽》이 번호인지 개수인지 애매한 것을 피하려고 《쪽 N개》로 바꿨는데,
애매함을 없애려다 문장을 깨뜨렸다. 개수와 번호를 한 문장에 섞지 않는다.

    실행 대상: 레이아웃 수정: 1, 4쪽 (2쪽)

번호가 앞에 오므로 뒤의 《2쪽》이 번호로 읽힐 여지가 없다.

**근거**:

- 이 결함은 **자동 검사로 잡을 수 없었다.** 하드코딩된 문자열이 문법적으로
  옳고, 테스트는 상태바를 보지 않으며, 정적 검사에 「이 숫자가 낡았다」를
  판정할 근거가 없다. **사람이 화면을 보고서야** 드러났다.
- 그리고 그 사람이 개발자가 아니라 **사용자**였다. 이 저장소의 자동 검증이
  화면에 대해 사실상 아무것도 못 본다는 것을 다시 확인한 셈이다(D-053).

**트레이드오프**:

- `importlib.metadata`는 **설치된** 배포판을 읽는다. `uv sync` 없이 소스만
  두고 돌리면 《unknown》이 된다. 이 저장소는 `uv sync`가 전제이므로 문제되지
  않지만, 실패해도 화면이 죽지 않게 빈 문자열로 물러난다.
- 상태바가 버전을 표시하려면 HTTP 요청 한 번이 더 든다. 로컬 앱이라 무시할
  수준이고, 어긋난 버전을 보여 주는 것보다 낫다.

**검증**: 서버를 띄워 `/api/app/version` → `{"version":"1.2.0"}`,
OpenAPI `info.version` → `1.2.0`, `index.html` 응답에서 주석을 제거하면
`v1.1.4`가 **0건**(상태바 요소는 비어 있고 JS가 채운다)을 확인했다.

**관련**: [D-063](#d-063)의 《개/쪽》 정리가 문장을 깨뜨린 것을 바로잡는다.
[D-053](#d-053) — 화면을 보는 자동 검증이 없다는 부채가 또 실현됐다.

---

## D-073: 3.x 대응 코드가 있는데 한 번도 실행되지 않았다

**날짜**: 2026-08-12

**맥락**: `--engine paddleocr`로 돌리면 「OCR 실패 — 텍스트를 얹은 쪽이
없습니다」만 나왔다. 예외도 traceback도 없다. 원인은 판별 한 줄이다.

```python
if not isinstance(raw_result, list) and hasattr(raw_result, "rec_texts"):
```

PaddleOCR 3.x의 `predict()`는 **이미지별 결과의 리스트**를 돌려준다. 이 조건은
언제나 거짓이 되고, 3.x 파서(`_parse_v3_result`)는 존재만 할 뿐 실행되지
않았다. 2.x 파서가 dict를 순회하며 키(문자열)를 항목으로 받아 「구조 이상」
경고만 남기고 빈 결과를 냈다.

**결정 — 리스트를 벗겨 보고, 속성·키 양쪽으로 읽는다.** 판본에 따라 결과가
객체이기도 dict이기도 하고, `.res` 아래에 한 겹 더 들어가기도 한다. 한쪽만
가정하면 **조용히** 빈 결과가 된다. 좌표는 `rec_polys`를 `dt_polys`보다 먼저
쓴다 — `dt_polys`에는 검출만 되고 인식은 안 된 것이 섞여 텍스트와 짝이
어긋난다.

**근거**: 세 겹이 겹쳐 오래 숨었다.
① 3.x 분기가 **있어서** 대응된 것처럼 보였다.
② 예외 없이 경고 로그만 남아 상위에서는 「실패」로만 보였다.
③ 기본 엔진이 `llm_vision`이고 PaddleOCR은 검출(위치) 전용이라, 인식 경로는
`--engine paddleocr`를 명시할 때만 탄다 — 그리고 도움말이 그것을 말리고 있었다.
사실상 사문화된 경로였다.

**범위**: 검출(위치)은 영향 없다. `line_detector._raw_boxes`는 처음부터 3.x를
올바로 다뤘다. 기존 사용자의 형광·드래그 위치는 정상이었다.

**검증**: 회귀 테스트 13건을 새로 두되, **그 테스트가 이 버그를 실제로 잡는지**
확인했다 — 옛 판별 조건을 되살리면 0줄, 고친 코드는 정상. 모델도 GPU도
네트워크도 필요 없는 순수 파서 테스트다.

**관련**: [D-069](#d-069) — 「조용히 틀리는」 결함의 계보에 하나 더.

---

## D-074: LLM이 《생각한 내용》을 본문으로 구웠다

**날짜**: 2026-08-12

**맥락**: reasoning 모델로 OCR 하면 본문 대신 사고문이 PDF 텍스트 레이어에
박혔다 — 「The user wants me to extract text from the provided image...」.

Ollama는 사고 흐름을 `thinking` 필드로 분리한다. 프로바이더에 「`response`가
비면 `thinking`이라도 쓴다」는 폴백이 있었다. 일반 대화라면 무응답보다 낫다.

**결정 — OCR에서는 이 폴백을 쓰지 않는다.** 호출자가
`allow_thinking_fallback=False`를 주면 빈 결과를 그대로 돌려준다. 그리고 OCR
호출은 `think=False`로 사고를 아예 끈다.

**근거**: OCR에서 사고문 오염은 **빈 결과보다 나쁘다.** 빈 결과는 「실패」로
드러나기라도 하지만, 오염된 PDF는 멀쩡해 보이면서 검색이 안 되고 복사하면
영어 사고문이 나온다. 드러나지 않는 오류가 드러나는 오류보다 비싸다.

또 OCR은 판단이 아니라 옮겨 적기다. 사고를 끄는 편이 결과가 낫다.
실측(qwen3.5:4b, 1쪽): 사고 기본값 → response 0자·thinking 2,742자,
`think=False` → response 1,106자·thinking 0자.

**트레이드오프**: `think=False`를 받으면 응답까지 비우는 모델이 있다는 관찰이
코드 주석에 있었다(텍스트 경로). 비전 경로에서는 실측으로 반대였다. 그래서 둘
다 둔다 — 사고를 끄고, 그래도 비면 오염 대신 실패로 남긴다.

**검증**: 로컬 4B·클라우드 235B 각 1쪽 E2E. 오염 0, 클라우드 모델에서 줄 위치
42개 정상.

---

## D-075: 받아 놓고 쓰지 않던 인자가 형광을 무너뜨렸다

**날짜**: 2026-08-12

**맥락**: Ollama 비전 호출이 `max_tokens`를 인자로 받아 놓고 payload에 넣지
않았다. 응답이 모델 기본값에서 잘리고, 잘린 JSON은 파싱에 실패한다. 그러면
원문 JSON 문자열이 통째로 텍스트 레이어에 박히고, 줄 정보가 없으므로 한
덩어리로 얹힌다 — 서로 다른 y 위치 42개 → **1개**.

**결정 — `options.num_predict`로 넘긴다.** 받은 인자를 쓰지 않는 것은 그 자체로
결함이다. 특히 그 결과가 「조용히 절반만 하고 성공으로 보이는」 형태일 때는.

**관련**: [D-062](#d-062) — 폰트 미임베드로 한자가 조용히 사라지던 것과 같은
계열. 산출물은 만들어지는데 내용이 틀린다.

---

## D-076: 장치와 언어는 고를 수 있어야 한다 — 기본값은 auto

> **일부 바뀜(2026-10-11 정리)**: 장치·언어 옵션과 `auto` 기본은 그대로다. 《단일 venv에서 GPU판으로 교체》는 D-078(`.venv-gpu` 이원화)으로 바뀌었다.

**날짜**: 2026-08-12

**맥락**: `registry.auto_register()`가 `PaddleOcrEngine()`을 인자 없이 만든다.
그래서 CLI로 들어오면 언어와 장치를 **바꿀 방법이 없었다.** 국한문 혼용 한국
논문에 중국어 간체 모델(`ch`)이 걸려 한글이 통째로 빠지는데도 손댈 수 없었다.
그리고 3.x는 `use_gpu` 대신 `device`를 받는데 그 인자를 넘기지 않고 있어,
`use_gpu` 설정 자체가 3.x 경로에서 무시되고 있었다.

**결정 1 — `--paddle-lang`·`--paddle-device`를 연다.** 환경변수
`CTB_PADDLE_LANG`·`CTB_PADDLE_DEVICE`로도 받는다. 호출부를 고치지 않고 바깥에서
지정할 수 있어야 한다.

**결정 2 — 장치 기본값은 `auto`다.** 설치된 paddle이 CUDA 빌드이고 장치가
실제로 보일 때만 GPU를 고른다. **GPU가 없는 환경은 아무것도 지정하지 않아도
예전과 똑같이 동작한다.** 새 옵션이 기존 사용자에게 부담이 되면 안 된다.

**결정 3 — 검출기도 같은 선택을 따른다.** 이걸 맞추지 않으면
`--paddle-device cpu`를 줘도 검출만 GPU로 가서 「CPU로 재본다」가 성립하지
않는다. 옵션이 절반만 듣는 것은 옵션이 없는 것보다 나쁘다.

**근거**: 실측(RTX 3070 Ti Laptop, 200DPI, korean 모델) **CPU 52.1초/쪽 →
GPU 1.0초/쪽**. 513쪽 배치가 7시간 반에서 8분이 된다. 검출은 이 저장소의 필수
경로이므로 이 비용이 전체 처리량을 그대로 결정한다.

**결정 4 — 그래도 GPU판을 기본 의존성으로 올리지는 않는다.**

한 번 올렸다가 되돌렸다. 실측하면 설치가 **828MB → 약 4.3GB**가 된다
(paddle 1,077MB + nvidia-* 런타임 2,708MB). 이 저장소가 별도 opt-in으로 둔
`classical-gpu`(+4.5GB)와 맞먹는 덩치다. **GPU 스택은 언제나 선택으로 둔다**는
방침을 패치 릴리스에서 뒤집을 이유가 없다. 「내 기기를 GPU로 쓰겠다」는 요구는
저장소 기본값을 바꾸지 않고도 충족된다 — 배포판을 교체하면 코드는 그대로
`auto`가 잡는다.

전환 절차와 함정 셋은 `docs/user-guide.md`에 적었다.

- `uv sync`는 정본(CPU판)을 복원하므로 전환이 되돌아간다.
- Windows에서는 sync가 CUDA 런타임까지 지운다 — 휠이 nvidia-* 의존성에 linux
  마커만 달아 두었는데 Windows 빌드도 그 DLL을 찾는다.
  `cublas64_12.dll ... error code 126`.
- `classical-gpu`와 병용하려면 CUDA 버전을 맞춰야 한다. Linux에서 torch와
  paddle이 nvidia-* 런타임을 공유하며 서로 다른 《정확한》 버전을 고정한다.

**교훈**: 「이 기기에서 GPU를 쓰자」와 「모든 사용자가 GPU 스택을 받게 하자」는
다른 결정이다. 앞의 것을 하려다 뒤의 것을 하고 있었다. 용량을 **실측한 뒤에야**
드러났다 — 내려받기 크기(약 2.2GB)만 보고 있었고 설치 크기(4.3GB)는 재지
않았다. 배포 판단은 설치 크기로 한다.

## D-077: 성좌형 대안 구조 — 정본은 파일 계약이고, 이 앱은 그 소비자 중 하나다 (회고)

**날짜**: 2026-08-20

**맥락**: 운양 김윤식 프로젝트(`Downloads/운양`)에서 이 저장소의
NdlkotenOcrEngine을 직접 import해 필사본 3,607쪽을 초벌 OCR하고, 쪽당
JSON(줄 단위 텍스트·`bbox_pdf`·읽기순서 `order`) 하나를 파일 계약으로 정한 뒤,
그 계약만 읽는 **단일 파일 300줄 뷰어**(PDF.js + 오버레이 + 세로쓰기 대조
패널)로 원본↔OCR↔LLM 교감 대조가 성립했다. 「ctb를 애초에 이런 경량 뷰어
기반으로 만들었어야 했나」라는 질문이 나왔다.

**관찰 — 그 뷰어가 가벼울 수 있었던 이유는 이 저장소가 무거움을 이미 흡수했기
때문이다**: ① 읽기 전용이라 쓰기 경로(교정 저장·Git 이력·스키마 검증·해석
병존)가 통째로 없다. 「행 하나 고쳐서 저장」이 붙는 순간 그 답을 제대로 내면
ctb를 닮아간다. ② NDL 업스트림 호환(class 1 하드코딩)·XY-Cut·의존성 지뢰밭은
이 저장소가 이미 풀어 둔 것을 import 한 줄로 가져갔다. ③ 쪽·줄·bbox·읽기순서를
파일로 고정하는 발상 자체가 L2/L3 설계의 문법이다.

**결정 — 재작성하지 않는다. 대신 방향을 명문화한다**: 정본은 앱이 아니라
**파일 계약**이고, 이 앱은 그 계약의 (가장 두꺼운) 소비자다. 외부의 얇은
소비자(경량 뷰어·일회성 스크립트)가 같은 데이터를 읽는 구성은 설계 위반이
아니라 **의도된 사용법**이다. `ctb ocr` 한 줄 CLI를 나중에 붙였던 것도 같은
끌림의 증거다. 후속 후보(백로그): 운양식 쪽 단위 JSON(외부 계약)과 L2
`ocr_page` 스키마 사이의 왕복 변환기 — 성사되면 무거운 쓰기 경로(사람
교정·이력)는 ctb가, 빠른 열람·대조는 외부 얇은 도구가 맡는 분업이 된다.

**교훈**: 「경량」은 유지되는 성질이 아니라 출발 상태다(그 뷰어도 회전 0 전제,
CDN 의존, 단일 파일이라는 부채의 씨앗을 이미 품고 있다). 무게를 비교할 때는
UI가 아니라 **쓰기 경로와 계약의 무게**를 비교한다. 그리고 얇은 도구가 쉽게
태어날 수 있는가는 그 자체로 파일 계약의 품질 지표다.

## D-078: GPU는 별도 환경이다 — 단일 venv 수동 스왑 폐기, `.venv`/`.venv-gpu` 이원화

**날짜**: 2026-08-20

**맥락**: D-076은 GPU 문제를 두 층으로 나눠 실행 층(장치 `auto`)은 자동화했지만,
설치 층은 「단일 venv에 GPU판 수동 교체 + 함정 문서화」로 남겼다. user-guide에
「`uv sync`를 돌리면 되돌아갑니다」라고 적어 둔 것이 그 증거다 — **문서화된
반복 함정은 설계 결함의 자백이다.** 실제로 2026-08-20 운양 프로젝트 작업 중
`uv sync --extra ndlkotenocr` 한 번에 수동 설치된 paddlepaddle-gpu가 증발했고,
이어 `uv run`의 락 복원이 수동 상향(huggingface-hub·safetensors)을 두 차례
되돌렸다. 같은 사고 계열이 세 번 났다.

**결정 — 환경을 두 개로 이원화하고, 선택은 기계가 한다**:

- `.venv` = **CPU 정본.** 락파일과 항상 일치. `uv sync`·`uv run` 자유.
- `.venv-gpu` = **GPU 환경.** `UV_PROJECT_ENVIRONMENT=.venv-gpu uv sync --extra
  ndlkotenocr --extra classical-gpu`(락 기반) 위에 paddlepaddle-gpu만 오버레이.
  이 환경에는 `uv sync`·`uv run` **금지** — python 직접 호출만.
- `start_server.bat`이 실행 시 `nvidia-smi`로 감지해 자동 선택한다. 사용자가
  고를 것은 없다.

**함정 실측 두 가지**(재발 방지용 기록): ① `uv pip`은
`UV_PROJECT_ENVIRONMENT`를 무시하고 기본 `.venv`에 설치한다 — `.venv-gpu`
조작에는 반드시 `--python .venv-gpu\Scripts\python.exe`. ② `uv run`은 실행 전
락 기준 동기화로 환경을 되돌린다 — GPU 환경 실행은 python 직접 호출.

**교훈**: 「수동 상태 + 그것을 지우는 도구 + 경고 문서」의 삼각형은 언젠가
반드시 무너진다. 상태가 도구와 싸우게 두지 말고, 도구가 존중하는 단위(별도
환경)로 상태를 분리한다. 이 결정은 처음 GPU 전환을 설계한 시점(D-076,
2026-08-12)에 내렸어야 했다.

---

## D-079: 셀 수 있는 것은 기계가 센다 — 문서 수치 드리프트 검사

**날짜**: 2026-09-01

**맥락**: `server.py` 머리말이 라우트 수를 documents 34·interpretations 23·
llm_ocr 14로 적은 채 실제(40·25·20)와 오래 어긋나 있었다. 릴리스 절차에
`/doc-sync` 게이트가 이미 있지만 그것은 **「문서를 봤는가」를 강제할 뿐**
숫자가 맞는지는 사람 눈에 의존한다. 그리고 사람 눈은 이 종류를 놓친다 —
문법적으로 옳고, 테스트는 초록이고, 화면에도 아무 일이 없다(D-072와 같은 계열).

**결정 — 셀 수 있는 사실은 코드에서 세어 문서와 대조한다.**

`scripts/check_doc_drift.py`가 라우터별 라우트 수·라우트 총수·라우터 모듈 수·
JS 모듈 수·스키마 수(그룹별 포함)·테스트 파일 수를 실측하고,
README.md·AGENTS.md·CLAUDE.md·`docs/maintenance.md`·
`docs/architecture-diagrams.md`·`server.py` 머리말의 수치와 대조한다.
어긋나면 `파일:줄 — 문서 값 ≠ 실측 값`을 출력하고 종료 코드 1.

**결정 — 새 게이트를 늘리지 않고 기존 관문에 얹는다.**

`tests/test_doc_drift.py`로 pytest에 편입했다. 릴리스 절차 1단계가 이미
「pytest 전부 통과」이고, `feat`·`refactor`·`release` 커밋에는 doc-sync 게이트가
걸려 있다. 게이트를 하나 더 만들면 지켜야 할 관문만 늘고 실제로는 잊힌다.

**무엇을 세지 않는가** (이 선택이 이 결정의 핵심이다):

| 세지 않는 것 | 왜 |
|---|---|
| 줄 수(38,633줄 같은 것) | 한 줄만 고쳐도 바뀐다. 거의 매 커밋이 빨개지는 게이트는 곧 무시되고, 무시되는 게이트는 없는 것만 못하다 |
| 테스트 **건수**(671) | pytest를 실제로 돌려야 안다(14분). 정적으로 지킬 수 없다 |
| `DECISIONS.md`·`docs/releases/` | 거기 수치는 **「그때 그렇게 검증했다」는 기록**이지 현재 상태에 대한 주장이 아니다. 과거 기록을 현재값으로 고치는 것은 동기화가 아니라 역사 위조다 |

**검증**: 붙이자마자 **몰랐던 드리프트 둘**을 잡았다.
① `AGENTS.md`의 `reading.py (26 라우트)` — 실제 24. 이 결정이 겨냥한 바로 그
사고가 다른 문서에서 조용히 재발해 있었다.
② `AGENTS.md`의 「테스트 39파일」 — 실제 41.

검사기가 정말 잡는지도 따로 시험했다(`test_scanner_actually_catches_drift`) —
일부러 틀린 문장을 넣어 탐지를 확인한다. D-073에서 「분기가 존재만 하고 한 번도
실행되지 않은」 것을 겪었으므로, **검사기가 살아 있다는 것 자체를 시험한다.**
전체 671건 통과·ruff 통과.

**한계**: 문서의 주장은 정규식으로 찾으므로 `CLAIM_PATTERNS`에 없는 표현으로
적은 수치는 보지 못한다. 새 종류의 수치를 문서에 쓸 때 패턴도 함께 늘려야 한다.
지킬 수 없는 수치는 **애초에 문서에 적지 않는 편**이 낫다 —
`maintenance.md` 3장의 「655개가 통과해도」를 건수 없는 문장으로 바꾼 이유다.

**관련**: [D-072](#d-072) — 「사람이 화면을 보고서야 드러났다」의 반대편.
사람이 봐야만 하던 것 중 셀 수 있는 부분을 기계로 옮겼다.
[D-073](#d-073) — 시험이 그 결함을 실제로 잡는지까지 확인하는 관행.

---

## D-080: 이체자 사전은 지식이고 정책은 문헌의 것이다 — 3층 관계 강도, 본문 무수정

**날짜**: 2026-09-02

**맥락**: `resources/variant_chars.json`(약 3,000 표제자·3,084쌍, 거의 전부
간체→정자)은 정렬 엔진이 OCR과 확정본의 차이를 「이체자」와 「오독」으로 가르는
데만 쓰인다. 본문을 바꾸는 코드는 없다. 이 상태는 옳다 — 그런데 두 압력이 있었다.

① 외부 저장소(`Song-yiJung/korean-modern-document-ocr`)는 시스템 프롬프트에
구자체 보존 쌍(臺/台, 佛/仏 …)과 유사 자형 쌍(開/圓, 螭/龜 …)을 하드코딩해 품질을
올린다. 같은 방식을 여기 들이면 **자료가 바뀔 때마다 코드를 고쳐야** 하고,
「臺가 맞다」고 배운 모델이 원본에 台가 찍혀 있어도 臺로 **과교정**한다.

② 교육부 『異體字字典』과 『漢語大字典』의 이체자 관계를 텍스트로 뽑아 둔
`cjkvi/cjkvi-variants`를 찾았다. 24,749·29,291줄. 그런데 그 안에는 `上→二`,
`丘→业`, `丫→亞`, `一→壹`처럼 통가·차자 수준의 넓은 관계가 「이체자」로 들어
있다. 이것을 정렬 엔진의 동치로 그대로 쓰면 OCR이 丘를 业으로 잘못 읽은 것이
「이체자, 정상」으로 분류되어 **오독이 숨는다.**

**결정 1 — 사전은 「같은 글자인가」를 판정하는 지식이고, 본문을 고치는 규칙이
아니다.** 어떤 층의 사전으로도 L2·L4 본문을 재작성하지 않는다. 정자화가 필요한
자리는 검색과 정렬 비교의 「보기」 층이다. 신자체·간체를 정자로 일괄 치환하는
기능은 만들지 않는다. 일괄교정은 지금처럼 사람이 글자 쌍 하나·권·쪽 범위를
지정하고 미리보기를 본 뒤 실행하는 형태를 유지한다.

**결정 2 — 관계 강도를 세 층으로 나누고, 동치 판정은 좁은 층만 쓴다.**

| 층(`_tier`) | 출처 | 정렬 엔진에서의 취급 |
|---|---|---|
| `strict` 확정 동자 | Unihan `kZVariant`, 사용자 등록 쌍, 문헌별 승인 쌍 | `variant`로 분류(노랑) |
| `loose` 넓은 이체 | 교육부·漢語大字典 추출본, Unihan `kSemanticVariant`·`kSpecializedSemanticVariant` | `mismatch`로 두되 `variant_hint="loose"` 표시 |
| `script` 문자 체계 차이 | OpenCC 간체표·대만·홍콩 변형표·일본 신자체표, Unihan `kSimplifiedVariant`·`kTraditionalVariant` | `mismatch`로 두되 `variant_hint="script"` 표시 |

`_tier`가 없는 기존 사전 파일은 `strict`로 읽는다 — 지금까지의 판정이 바뀌지
않는다.

**결정 3 — 어느 관계까지 「같은 글자」로 볼지는 문헌 단위 정책이다.** 15세기
목판본 교정에서 竝과 並은 같은 글자지만, 자형 자체를 연구하는 문헌에서는
구별해야 한다. 그래서 `loose`·`script` 쌍을 사람이 승인하면
`documents/{doc_id}/variant_approvals.json`에 **그 문헌 안에서만** `strict`로
승격된다. 전역 사전으로 올라가지 않는다. A 문헌의 승인이 B 문헌의 판정을 바꾸면
안 된다.

**결정 4 — 출처를 파일 단위로 남기고, 배포에 포함하는 것은 라이선스가 명확한
것만.** 생성 스크립트 `scripts/build_variant_dicts.py`가 사전 파일마다 `_source`
(URL·파일명·가져온 날짜·라이선스)를 기록한다.

| 자료 | 파일 | 라이선스 | 취급 |
|---|---|---|---|
| Unicode Unihan | `Unihan_Variants.txt` (Unihan.zip, unicode.org/Public/UCD/latest/ucd/) | Unicode License (재배포 허용) | 스크립트로 생성, 저장소 포함 가능 |
| OpenCC (BYVoid/OpenCC) | `data/dictionary/STCharacters.txt`·`TWVariants.txt`·`HKVariants.txt`·`JPShinjitaiCharacters.txt` | Apache-2.0 | 스크립트로 생성, 저장소 포함 |
| cjkvi/cjkvi-variants | `twedu-variants.txt`(교육부 異體字字典 추출)·`hydzd-variants.txt`(漢語大字典 추출)·`jp-old-style.txt`(JIS 구자체, IVS 선택자 포함)·`cjkvi-variants.txt`·`ucs-scs.txt` | **저장소에 LICENSE·README 없음.** 한 파일 머리에 "Copyright (c) 2014 CJKVI Database"만. 원자료(교육부 사전·漢語大字典) 이용 조건 별도 | `--cjkvi` 옵션으로 사용자가 로컬에 내려받아 `loose`·`script` 층으로 쓴다. **저장소에 포함하지 않는다** |
| 교육부 異體字字典 원본 | 웹 전용 (dict.variants.moe.edu.tw) | 공개 데이터 없음 — data.gov.tw에 요청만 올라와 있음 | 직접 수집하지 않는다 |
| 한국고전종합DB 이체자 정보 | 웹 조회 (db.itkc.or.kr) | 다운로드·API 여부 확인 못 함 | 보류 |

**근거**: 이체자의 우주는 끝이 없지만 **한 책 안에서 실제로 나타나는 쌍은 몇십
개로 수렴**한다. 사전이 완전할 필요가 없는 이유다 — 사전에 없는 쌍은 「불일치」로
떨어지고, 사람이 보고 이체자라고 판단하면 그 문헌에 등록한다. 이미 사전 파일
머리말이 "사용자가 직접 쌍을 추가하며 사전을 성장시킨다"고 적고 있다. 이 설계는
불완전성을 전제로 하므로 끝이 없다는 사실이 문제가 되지 않는다.

**행초(行草)는 이 결정의 범위 밖이다.** 흘림체는 자형 대응이 아니라 인식 문제고,
그 도구는 사전이 아니라 학습 데이터·모델·문맥·사람이다. 서법자전류 사이트는
글자별 필적 이미지 갤러리여서 텍스트 파이프라인이 쓸 수 없다. 행초의 처리
경로는 [D-082](#d-082)의 정밀 판독 단계에 둔다. 「이체자 사전을 더 채우면
흘림체가 풀린다」는 기대가 생기지 않도록 여기 적어 둔다.

**트레이드오프**: `loose`·`script` 쌍이 `mismatch`로 남으므로 정렬 화면의 빨강이
늘 수 있다. 대신 힌트가 붙어 「사전에 관계가 있으니 승인할지 보라」는 신호가
된다. 오독을 숨기는 것보다 빨강이 많은 편이 낫다.

**관련**: [D-012](#d-012-정렬-엔진--difflib--이체자-보정) 정렬 엔진의 이체자 보정에
층을 더한 것. [D-081](#d-081) 프롬프트에는 이 사전을 넣지 않는다.

---

## D-081: OCR 프롬프트는 조립한다 — 도메인 목록 하드코딩 대신 저장소 안의 데이터를 잇는다

**날짜**: 2026-09-02

**맥락**: `llm_vision` 엔진이 한 블록을 읽을 때 모델에 도달하는 것은
「고전 텍스트 OCR 전문가」 한 줄 페르소나·규칙 5개·JSON 형식·서사 방향·언어가
전부였다. 그런데 이 시스템은 모델에게 말해 주지 않은 것을 이미 갖고 있었다.

| 있는 것 | 어디에 | 전달되던가 |
|---|---|---|
| 제목·연대·문자 체계·판종 | L1 `bibliography.json` | 아니오 |
| 블록 종류(본문·협주·판심제…) | L3 `block_type` — 파이프라인이 블록별로 잘라 넘기면서 **버렸다** | 아니오 |
| 이체자 사전 | `resources/variant_chars*.json` — 사후 분류에만 | 아니오 |
| 다른 엔진의 같은 블록 결과 | L2 | 아니오 |
| 불확실성 | 없음. 모든 글자 신뢰도를 **0.9 상수**로 채웠다 | — |

비교 대상 `korean-modern-document-ocr`는 반대편 극단이다 — 2,000자 시스템
프롬프트에 시대·문서 종류·인명·사찰명·구자체 쌍·유사 자형 쌍·조사서 8개
필드·인장 처리·환각 규약을 전부 적었다. 효과의 방향은 맞다. 그러나 불국사 자료
하나를 위한 하드코딩이라 다른 자료에는 손으로 고쳐야 하고, 그 저장소의 샘플에서
Flash 모델이 프롬프트에 적힌 인명 `長尾欽彌`를 무시하고 `長尾崎氏`로 쓴 것이
보여 주듯 **목록이 길어도 준수가 보장되지 않는다.**

**결정 — 프롬프트를 다섯 조각으로 조립한다 (`src/ocr/ocr_prompt.py`).**

1. **고정 정책** (짧게): 보이는 대로 옮기고 정규화하지 않는다 / 확신 없는 글자
   뒤 `[?]` / 판독 불가 `□` / 장서인·광곽·여백 잡음은 옮기지 않는다 / JSON만.
2. **문헌 지침**: 서지에서 자동 생성한 2~3문장(연대·문자 체계·판종) +
   `manifest.ocr_guidance`(선택, 사용자가 서고에서 적는 자유문). 스키마에 선택
   필드로 추가. 기존 문헌은 필드가 없어도 그대로 열린다.
3. **블록 지침**: `block_type`에 따른 한 줄. `resources/block_types.json`의 설명을
   쓴다. "이 영역은 협주다 — 작은 글자 2행을 오른쪽 행부터 읽어라."
4. **자형 주의 목록**: 문헌별 승인 쌍([D-080](#d-080)) 상위 N개. "이 둘은
   헷갈리기 쉬우니 자형을 다시 보라"는 **주의 목록**이지 정규화 지시가 아니다.
5. **앵커**: 같은 블록의 엔진 결과가 있으면 "1차 인식 결과, 참고만 하라"로 첨부.

`[?]`는 엔진이 파싱해 해당 글자의 confidence를 낮춘다. 0.9 상수는 없앤다.

**근거**: 외부 저장소가 손으로 적은 것의 네 가지가 이 저장소 안에 데이터로
있다. 데이터에서 조립하면 자료가 바뀌어도 코드가 바뀌지 않는다. 소형 로컬
모델(1순위 프로바이더)은 긴 규칙 목록에서 지시 준수가 떨어지므로 규칙은 짧게,
효과가 더 확실한 앵커와 블록 종류에 투자한다.

**검증 계획**: 조립 결과는 단위 시험으로 고정한다. 정확도 효과는
[D-084](#d-084)의 CER로 잰다 — 목록 유무로 CER이 실제로 좋아지는지는 측정
전까지 알 수 없다.

**관련**: [D-074](#d-074-llm이-생각한-내용을-본문으로-구웠다) 사고 끔 정책은
유지. [D-082](#d-082) 앵커는 승급 사다리 1단계의 재료.

---

## D-082: 대량 OCR은 승급 사다리다 — 엔진 전량, 기계적 선별, 앵커 있는 LLM 교정, 정밀 판독, 사람

**날짜**: 2026-09-02

**맥락**: 두 엔진 계열의 성질이 다르다. PaddleOCR·NDL은 GPU에서 쪽당 초 단위,
글자별 **실제** 신뢰도와 좌표를 낸다. LLM Vision은 쪽당 수십 초에 비용이 들고
좌표가 없지만 문맥을 읽고 한글·수기를 처리한다. 외부 저장소는 「Vision API 전량
→ Gemini 교정 전량 → 사람」인데, 그쪽은 1차 엔진이 거칠어 전량 교정이 필요했다.
여기는 엔진이 더 좋으므로 선별이 가능하다. 그리고 추론(thinking)은 항상 켜기엔
비효율이지만 배제할 수도 없다.

**결정 — 전역 스위치가 아니라 승급 사다리.** 각 단계는 앞 단계의 수용 기준을
통과하지 못한 항목만 받는다.

| 단계 | 처리 | 사고 | 대상 | 수용 기준 |
|---|---|---|---|---|
| 0 | 엔진 OCR (Paddle·NDL) | 없음 | 전량 | 신뢰도 ≥ 임계 |
| 1 | LLM 교정 — 블록 이미지 + 엔진 결과(앵커) | 끔 | 선별된 블록 | 앵커와 정렬 일치율 높음, `[?]` 없음 |
| 2 | LLM 정밀 판독 — 블록 이미지 + 앵커 + **앞뒤 문맥** | 켬, 예산 분리 | 1단계 불합격, 사람이 지정한 블록 | 1·2단계 일치, 또는 `[?]`로 자리 표시 |
| 3 | 사람 | | 2단계 불합격 + `[?]` 자리 | |

**선별(1단계 입구)은 기계적이고 LLM을 부르지 않는다.** 전부 이미 있는 데이터다:
엔진 신뢰도가 임계 아래인 줄, `block_type`이 협주·수기인 블록, 한글이 포함된
문헌에 한글 미지원 엔진을 쓴 쪽(이미 경고를 내는 조건), 사용자가 표시한 쪽.

**행초는 2단계다.** 흘림체는 자형 하나만 보고는 풀리지 않는다. 그 부분을 잘라
내되 **앞뒤를 최대한 함께** 준다 — 같은 쪽의 앞뒤 블록 텍스트, 있으면 앞뒤 쪽의
확정본(L4). 모델이 이미지와 문맥을 동시에 놓고 추론해야 "이 획이 무엇인가"가
정리된다. 그래서 2단계만 사고를 켠다. 1단계는 옮겨 적기라 사고가 값을 내지
않는다([D-074](#d-074-llm이-생각한-내용을-본문으로-구웠다)의 관찰).

**결과는 초안이다.** 교정 결과는 L2를 덮지 않고 L4 초안으로 들어가며, 정렬
엔진이 앵커와의 차이를 보여 준다. 1·2단계가 같은 답을 내면 자동 수용, 다르면
사람에게 두 답을 나란히 보인다.

**표본 감사**: 선별에서 빠진 쪽 중 무작위 일부를 1단계에 넣어 엔진과의 CER을
재면, **신뢰도가 높은데 틀리는 유형**을 잡을 수 있다. 위 기준으로는 절대 안
잡히는 경우다.

**사용자에게 노출하는 것은 둘.** 일괄 실행 패널의 「LLM 교정: 끔 / 선별만 /
전체」, 그리고 검토 화면에서 블록 하나를 골라 누르는 「정밀 판독」. 사고를 켜는
결정을 기계가 자동으로 하는 경로와 사람이 한 블록에 명시적으로 하는 경로가 둘
다 필요하다.

**대상 비율 추정치는 적지 않는다.** 근거가 없다. 구조상 2단계는 「선별된 것 중
다시 불합격한 것」에만 가므로 전체 대비 소수라는 것까지만 말할 수 있다.

**덧붙임 (2026-09-17) — 화면에서 내렸다.** 구현을 결정문과 대조하니 단계(선별·1단계·
2단계·적용)는 돌지만 **이음**이 없었다: ① 1단계 불합격 블록이 2단계로 자동으로 올라가지
않는다(일괄은 모드 하나로 끝나고, 화면은 모드를 보내지도 않아 늘 1단계). ② 2단계 수용
기준 「1·2단계 일치」가 없다 — 두 모드 모두 앵커와만 견준다. ③ 정밀 판독이 같은 쪽의
앞선 초안 파일을 통째로 덮어쓴다(가짜 엔진으로 재현). ④ 일괄 뒤 불합격 블록을 사람에게
보이는 자리가 없다 — 초안은 실행 직후에만 그려지고 쪽을 옮기면 다시 읽지 않는다.
⑤ 표본 감사는 「전체」 모드 말고는 없다. 그래서 「LLM 교정(선별)」·「정밀 판독(선택)」·
추출 패널의 「LLM 교정」을 화면에서 뺐다. `ocr/correction_pass.py`와 `/ocr/correct`
라우트, `ocr-panel.js` 처리기는 그대로다. 되살리는 순서는 ③ → ④ → ①·②.

**덧붙임 (2026-09-18) — 이음을 넣고 되살렸다.** ③ 초안은 블록 단위로 병합한다
(`merge_draft`; `applied_blocks`는 합집합). ④ 쪽을 열 때 초안을 다시 읽고(`_loadCorrectionDraft`),
`GET …/ocr/correction-review`가 사람이 볼 초안이 남은 쪽을 센다(`list_review_pages`) —
화면 「검토할 쪽」, 일괄 완료 메시지의 `review_pages`. 일괄이 자동 수용 블록을 L4에
넣으면 `mark_applied`로 초안에 적는다. ① `mode="ladder"`(기본): 1단계를 돌리고
`rejected_block_ids`(결과는 있는데 수용도 적용도 안 된 블록)만 2단계로 올린다. 일괄은
`llm_correction_mode` 기본이 `ladder`이고 L2를 새로 만든 쪽은 옛 초안을 버린다(`fresh=True`).
② 2단계 판정은 1단계 답이 있으면 **두 단계의 일치**(`_judge_stage2`, `accept_basis="stages"`,
`text_agreement` ≥ 0.9·`[?]`·`□` 없음)이고 1단계 답은 `stage1`에 남아 화면이 두 답을
나란히 보인다. 1단계 답 없이 곧장 정밀 판독을 누르면 앵커 기준(`accept_basis="anchor"`).
⑤ 표본 감사는 아직 없다 — 「전체」 모드가 대신한다.

**같은 날 교차검증(Claude 리뷰 셋) 뒤 고친 것.** ㉠ 표의 2단계 수용 기준 「또는 `[?]`로 자리
표시」는 **구현하지 않는다** — `[?]`·`□`가 하나라도 있으면 1단계도 2단계도 수용하지 않고
3단계(사람)로 보낸다(1단계가 `□`를 세기만 하고 안 보던 비대칭도 없앴다). 자리는 화면에서
글자 단위로 표시한다(`_correctedTextNode`). 표는 그대로 두고 이 문단이 우선한다. ㉡ 초안은
어느 L2를 보고 만든 것인지 지문(`l2_fingerprint`, sha1)을 적는다 — OCR을 다시 돌린 뒤의 초안은
`draft_is_stale`이 잡아 화면은 「적용」을 감추고, `apply_draft`는 거부(409)하며, 검토 목록에서
빠지고, 새 실행은 그 위에 병합하지 않는다. 일괄에서 후보가 0이면 옛 초안 파일을 지운다.
㉢ 회계 불변식 `pending + accepted + errors + applied = blocks`: 빈 답은 오류, 적용 뒤 다시
읽어 답이 달라진 블록은 충돌(`applied_text` 대조)로 pending, 깨진 초안 파일은 목록에 《깨짐》으로
선다. 검토 목록과 일괄의 `review_pages`는 같은 잣대 `needs_human`(pending·errors·accepted)을
쓴다. ㉣ 2단계가 터지면 저장된 1단계 초안을 돌려주고(`stage2_error`) 일괄은 디스크의 초안을
회계에 넣는다. ㉤ 일괄 회계가 중첩 함수 안의 import 때문에 NameError로 조용히 0이 되던 것을
고쳤고, 그 경로를 `tests/test_lite_mode_api.py`가 가짜 비전 엔진으로 잰다. ㉥ 사다리로 돈
초안은 `run_mode="ladder"`를 남긴다(`mode`는 마지막 단계). ㉦ 추출 패널의 비용 줄과 옵션
라벨이 《블록마다 1~2회(2단계는 추론 켬)》를 고지한다.

**2차 리뷰(수정분 재검토) 뒤 더 고친 것.** ㉧ 지문은 L2 파일 전체가 아니라 《블록 id + 앵커
글자》의 sha1이다 — 회전·좌표·다른 블록이 바뀌어도 앵커가 그대로면 초안은 유효하다. 지문이
없는 초안(이전 형식)은 **낡은 것으로 본다**(실서고에 0건이라 잃을 것이 없고, 보수적인 쪽이
안전하다). ㉨ 낡은 초안은 검토 목록에서 감추지 않고 `stale`로 올린다(깨짐과 같은 잣대).
㉩ 충돌 블록(적용 뒤 답이 바뀐 것)에 「적용」을 누르면 L4의 옛 적용문(`applied_text`)을
새 답으로 바꾼다 — 자리를 못 찾으면 《전에 적용했다》는 기록만으로 성공이라 하지 않고
`not_found`. ㉪ 전체 2단계 실패(`stage2_error`)는 초안 파일에 남고 일괄 경고에도 오르며,
블록 단위로 2단계가 한 번 터진 블록은 다시 올리지 않는다(사람에게 둔다). ㉫ `eval_cer`도
낡은 초안은 재지 않는다. ㉬ 화면: 경고 머리글은 한 줄 제한 없이 보이고, 불확실·판독불가
글자는 공백을 보존한 채 글자 단위로 붉게 표시하며, 편집기에 저장 안 한 수정이 있으면
「적용」을 막는다(적용 뒤 저장이 교정을 지우기 때문).

**동시성 (2026-09-19).** 초안 파일을 《읽고 → 고치고 → 쓰는》 곳(`run_correction`의 병합 저장·
`apply_draft`·`mark_applied`·`discard_draft`·일괄의 L4 채우기)을 쪽 단위 `RLock`(`draft_lock`)으로
묶었다. `run_correction`은 LLM을 기다린 뒤 잠금 안에서 파일을 **다시 읽어** 병합한다(D-127과
같은 규칙) — 정밀 판독이 도는 동안 사람이 「적용」을 눌러도 `applied_blocks`가 남는다. 일괄의
L4 채우기와 적용 라우트는 executor 스레드에서 잠금을 잡는다(이벤트 루프 스레드에서 RLock을
잡으면 같은 스레드의 다른 코루틴을 막지 못하고, 기다리면 서버가 멈춘다). 한 프로세스 안의
잠금이다 — CLI는 교정 패스를 부르지 않으므로 프로세스 간 잠금은 두지 않았다. 둘이 각각 막는
것이 다르다: 《LLM을 기다리는 동안 들어온 적용》은 저장 직전의 다시 읽기가 막고, 《두 적용이
같은 순간에 읽고 쓰는》 창은 잠금이 막는다 — 잠금을 빼고 두 블록을 여섯 스레드로 동시에
적용하면 20회 중 20회 `applied_blocks`가 유실됐고, 잠금을 두면 0회였다(2026-09-19 실측,
`TestConcurrency`가 두 시나리오를 고정한다).

**관련**: [D-055](#d-055-추출-모드--작업-모드-분리--텍스트-레이어-산출물) 배치
OCR에 붙는다. [D-065](#d-065-되돌리기의-자리--새-ocr이-더-나쁠-때-하나) 교정
전 백업 규칙을 따른다. [D-083](#d-083) 2단계의 사고 예산 회계.

---

## D-083: 추론을 켜고도 답이 나오게 — 사고 예산과 답변 예산을 분리하고, 답변은 스키마로 강제하고, 잘림은 감지한다

**날짜**: 2026-09-02

**맥락**: [D-074](#d-074-llm이-생각한-내용을-본문으로-구웠다)는 OCR에서 사고를
끄고 사고문 폴백을 막았다. 옳은 응급 처치였지만 원인은 사고 자체가 아니었다.
코드를 다시 읽으니:

- Ollama 비전 경로의 `num_predict=max_tokens`(기본 4096)는 **사고와 답변의
  합산 상한**이다. 사고가 다 쓰면 답변 자리가 없다. D-074가 본 「thinking
  2,742자, response 0자」가 이것이다.
- 비전 경로는 `format`을 설정하지 않았다. 텍스트 경로 `call()`은
  `response_format="json"`이면 `format:"json"`을 넣는데 `call_with_image()`에는
  그 분기가 없고, `LlmOcrEngine`은 `response_format`을 넘기지도 않았다. 답변이
  구조로 제약되지 않으니 사고를 켜면 추론 문장이 답변 자리로 흘러나온다.
- Ollama 프로바이더는 응답의 `done_reason`을 어디서도 읽지 않았다. Gemini·OpenAI는
  `finish_reason`으로 잘림을 예외로 올리는데(D-033) Ollama만 조용히 성공했다.
- Gemini 비전 경로는 `thinking_config`도 `response_mime_type`도 없었다. 2.5
  계열은 기본으로 사고하고 사고 토큰이 `max_output_tokens`에 포함된다.
  Anthropic 경로는 `response.content[0].text`를 읽어 사고를 켜면 첫 블록이
  thinking 블록이라 깨진다. OpenAI 경로는 `reasoning_effort`를 제어하지 않았다.

**결정 — 세 원칙.**

1. **예산 분리.** 호출자가 `thinking_budget`을 주면 프로바이더가 답변 예산에
   **더해서** 상한을 잡는다. Ollama `num_predict = max_tokens + budget`,
   Gemini `max_output_tokens = max_tokens + budget` + `thinking_budget`,
   Anthropic `max_tokens > budget_tokens`, OpenAI `max_completion_tokens`에
   추론 포함 + `reasoning_effort`(추론 모델에만).
2. **스키마 강제.** 비전 경로도 `response_format="json"`을 받아 Ollama `format`
   (스키마 객체 허용), Gemini `response_mime_type`, OpenAI `response_format`을
   건다. 사고는 별도 필드에 남고 답변만 제약된다.
3. **잘림 감지 → 사고 끈 재시도.** Ollama `done_reason=="length"`, Anthropic
   `stop_reason=="max_tokens"`를 Gemini·OpenAI와 같이 예외로 올린다.
   `LlmOcrEngine`은 사고 켠 호출이 잘리면 **한 번** `think=False`로 다시 부르고,
   그래도 비면 실패로 남긴다. **OCR 경로에는 thinking 필드를 본문으로 쓰는 폴백을
   두지 않는다**(D-074 유지). Anthropic은 `type=="text"` 블록만 모아 텍스트로 삼는다.

   > **정정(2026-09-22).** 이 문단이 한때 「어떤 경우에도 두지 않는다」로 적혀 있었고
   > `CLAUDE.md`도 「어디에도 없다」로 받아 적었다. **사실이 아니다** — Ollama
   > 프로바이더에는 폴백이 셋 있다(`providers/ollama.py` 텍스트·스트리밍·비전).
   > `response`가 비고 `thinking`만 찼을 때 그것을 본문으로 쓴다. 사고에 `num_predict`를
   > 다 쓴 reasoning 모델의 방어책이고, 비전 경로는 `allow_thinking_fallback=False`로
   > 끌 수 있다(OCR이 그렇게 부른다). 다른 세 프로바이더에는 없다.
   >
   > 막으려던 것은 **OCR이 사고문을 판독 결과로 저장하는 것**이었는데, 문장이 전역
   > 금지처럼 적혀 그 문서를 믿은 호출자가 사고문을 결과로 받게 됐다. 범위를 적지 않은
   > 금지는 지킬 수 없는 약속이 된다(Codex 교차검증 지적).

**기본값은 D-074 그대로 사고 끔이다.** 사고를 켜는 것은 [D-082](#d-082) 2단계와
사용자가 명시한 호출만이다.

**검증**: 페이로드 구성·잘림 예외·텍스트 블록 추출·재시도 사다리를 단위
시험으로 고정. Ollama의 `format` 스키마가 사고와 공존한다는 점과 Gemini 2.5의
토큰 회계는 문서 지식에 근거하며 이 세션 환경에는 Ollama 서버가 없어 실측하지
못했다 — D-074가 했던 것처럼 로컬 4B 모델 1쪽으로 response·thinking 글자 수를
재는 것이 첫 실측 항목이다.

---

## D-084: 프롬프트를 바꿨으면 재야 한다 — L4 확정본을 정답으로 CER을 계산한다

**날짜**: 2026-09-02

**맥락**: 외부 저장소는 연구자 가이드에 「Vision 87~90%, Gemini 93~96%, 검증 후
98%+」를 적었지만 저장소 안에 측정 스크립트도 결과도 없다. 「기대값」이라고
스스로 표기했다. 이 저장소도 D-081·D-082·D-083으로 프롬프트와 흐름을 바꾸는데,
바꾼 뒤 「정말 나아졌는가」를 잴 도구가 없었다. `alignment.accuracy()`는
있었지만 평가 하네스로 묶여 있지 않았다.

**결정 — `scripts/eval_cer.py`.** 사람이 확정한 L4를 정답으로 삼아 L2(엔진
결과)와 교정 초안의 글자 오류율(CER)을 쪽별·엔진별로 계산한다. 정렬은 기존
`align_texts()`를 재사용하고 이체자는 [D-080](#d-080)의 층을 따라 `strict`만
일치로 센다. 출력은 표와 JSON.

**근거**: 프롬프트 공학의 주장은 전부 가설이다. D-081의 「자형 주의 목록이
도움이 된다」, D-082의 「사고는 2단계에서만 값을 낸다」, 둘 다 같은 쪽을 두
설정으로 돌려 CER을 비교해야 결론이 난다. 재지 않으면 외부 저장소와 같은
자리에 서게 된다.

**한계**: 정답이 L4이므로 사람이 교정을 끝낸 쪽에서만 잴 수 있다. 그것이 맞다 —
이 도구는 회귀 검사기이지 벤치마크가 아니다.

**관련**: [D-079](#d-079-셀-수-있는-것은-기계가-센다--문서-수치-드리프트-검사)
같은 태도 — 셀 수 있는 것은 기계가 센다.

---

## D-085: 교감 뒤에는 내용으로 찾아간다 — 내용 트리(1단계)와 내용 단위 저장(2단계)의 분리

> **일부 바뀜(2026-10-11 정리)**: 《저장은 쪽, 보기는 내용》과 2단계 길 선택은 그대로다. 내용 트리·TextBlock 저장은 D-092·D-097·D-098(경계 목록·문헌>권>단위)로 바뀌었다.

**날짜**: 2026-09-02

**맥락**: 원본 층(L1~L4)은 물리적 원본을 따르므로 쪽 단위일 수밖에 없다. 그런데
해석 층(L5 표점·현토, L6 번역, L7 주석)도 전부 `{part}_page_NNN` 파일이고, 화면도
`viewerState.pageNum`으로 불러온다. 내용 단위인 TextBlock은 이미 있다 —
`work_id`·`sequence_index`·`source_refs`(쪽·레이아웃 블록·글자 범위)를 갖고 여러
쪽에 걸칠 수 있다. 그런데 방향이 한쪽뿐이었다. 「이 쪽에 어떤 TextBlock이 있나」
(하단 엔티티 탭)는 있고, 「이 TextBlock이 어느 쪽에 있나 → 거기로 가기」는 없었다.
사이드바 트리도 쪽 목록만 있었다. 그래서 교감이 끝난 뒤에도 쪽을 넘기며 내용을
찾아야 했고, 한 문단이 두 쪽에 걸치면 표점·번역이 두 파일에 나뉘었다.

**결정 1 — 두 단계로 나누고, 1단계는 저장 형식을 건드리지 않는다.**

1단계(이 결정으로 구현): **내용 축을 《보기》로 얹는다.**

- 사이드바에 「내용」 섹션 — Work → TextBlock을 `sequence_index` 순으로, 미리보기
  글자와 **쪽 배지**(source_refs의 쪽들). 두 쪽에 걸친 블록은 배지가 둘이다.
- 블록을 누르면 `source_refs[0].page`로 이동하고(`goToPage`), 레이아웃이 뜨면 해당
  `layout_block_id`를 선택·강조한다. 배지를 누르면 그 쪽으로.
- 쪽이 바뀌면 그 쪽에 있는 블록이 트리에서 굵게 표시된다(반대 방향 동기화).
- `GET /api/interpretations/{id}/contents` — `blocks/`·`works/`를 읽어 묶기만 한다.
- `SourceRef`에 선택 필드 `part_id` 추가. 다권본에서 쪽 번호만으로는 어느 권인지
  모른다. 편성 요청의 `part_id`를 참조마다 채운다. 예전 참조에는 없어 그때는 현재
  권으로 간다.

2단계(별도 결정): **읽기·해석을 내용 단위로.** TextBlock 하나를 고르면 원문을
`source_refs`의 글자 범위로 L4에서 잇고, 표점·번역·주석도 같은 범위로 이어 보이는
블록 읽기 화면. 여기 갈림길이 있다.

| 길 | 장점 | 비용 |
|---|---|---|
| 쪽 파일 유지 + 화면에서 잇기 | 저장 형식 무변경, 되돌릴 수 있음 | 편집(표점 넣기)을 두 쪽 파일에 나눠 써야 함 — 구현이 까다롭다 |
| L5~L7을 TextBlock id로 저장 | 구조가 깔끔, 편집이 단순 | 기존 해석 저장소 **마이그레이션 — 되돌릴 수 없다** |

**근거**: 1단계는 오늘 있는 데이터(`source_refs`)만으로 되고 어떤 파일 형식도
바꾸지 않는다. 2단계는 되돌릴 수 없는 변경을 포함할 수 있으므로 실제 문헌에서 두
쪽에 걸친 블록을 몇 개 만들어 본 뒤 정한다 — 상상으로 정하지 않는다(D-061과 같은
태도). 1단계와 2단계는 택일이 아니라 순서다.

**검증**: `list_contents()`의 묶기·순서·쪽 배지·문헌 필터를 단위 시험으로 고정.
화면 연결(해석 선택·편성 변경·쪽 이동 시 갱신)은 JS 문법 검사만 — 이 저장소에는
프런트 테스트가 없다.

**결정 2 (2026-09-02 추가) — 글 단위는 잠정적이다. 그래서 저장은 쪽, 보기는 내용.**

글 단위는 파일의 속성이 아니라 해석이다. 조목이 번호로 나뉜 유서나 시제가 선 문집은
단위가 눈에 보이지만, 연속 서사·서간·필사본 잡록은 어디서 끊는지가 연구자의 판단이고
두 연구자가 다르게 끊을 수 있다. 문헌마다 다르고, 한 문헌 안에서도 작업이 진행되며
바뀐다. 그래서 「단위가 무엇인가」를 미리 정하게 하지 않는다.

- **처음에는 쪽이 곧 단위다.** 단위가 안 보이는 문헌은 쪽마다 TextBlock 하나로
  시작한다(자동 편성 `from-source`·Work 자동 생성이 이미 있다). 내용 트리는 쪽
  목록과 같아지고, 잃는 것은 없다.
- **구조가 보이는 곳부터 쪼개고 합친다.** 전체를 다 끊을 필요가 없다.
- **두 층이 필요한 문헌(권·편 → 조목)은 Work를 권·편 단위로 여러 개 둔다.** 스키마를
  바꾸지 않고 트리가 2단이 된다. Work가 《작품 하나》여야 한다는 규칙은 없다.
- 경계 후보의 기계 제안(공격·대두·시제·조목 번호·판심제 변화)은 나중 일이고,
  초안→검토→확정(D-010)을 따른다.

이 사실이 2단계의 갈림길을 정한다. 단위가 자꾸 바뀐다면 L5~L7을 TextBlock 아이디로
저장하는 길은 나쁘다 — 블록을 쪼개거나 합칠 때마다 표점·번역을 나눠 옮겨야 하고 그
이동은 되돌릴 수 없다. **쪽 파일에 두고 글자 범위로 잇는** 방식이면 블록을 아무렇게나
다시 끊어도 표점·번역은 제자리에 있고 화면만 다시 잇는다. 편집이 두 쪽 파일에 나뉜다는
비용은 구현의 번거로움이지 데이터의 위험이 아니다. 2단계는 이 길로 간다.

**순서**: 실제 문헌에서 쪽 단위로 자동 편성하고 쪼개기·합치기를 몇 번 해 본 뒤 2단계
(블록 읽기 화면)를 시작한다.

**관련**: [D-005](#d-005) source_ref는 항상 추적한다 — 이 결정이 그 필드를 처음으로
《거꾸로》 쓴다. [D-061](#d-061-권-추가--문헌은-만든-뒤에도-자란다-문헌-병합은-설계-필요)
실제 사례가 생겼을 때 설계한다.

---

### 배포·설치
- [ ] Google Drive + .git 충돌 회피 가이드 → Phase 10 이후
- [ ] 비개발자용 Git 번들링 또는 Git-free 모드 → Phase 10 이후

### 문헌 구조
- [ ] **문헌 병합** — 따로 등록한 卷上·卷下를 하나로 합치기.
      쪽 번호 충돌, 해석 저장소 둘의 처리, Git 이력 둘의 처리를 정해야 한다.
      되돌릴 수 없는 작업이라 상상으로 정하지 않고 **실제 사례가 생겼을 때**
      그 데이터를 보고 설계한다. 상세: [D-061](#d-061-권-추가--문헌은-만든-뒤에도-자란다-문헌-병합은-설계-필요)
      대안: 여러 권짜리는 등록할 때 파일을 여러 개 넣으면 된다.

### 전체
- [ ] 라이선스/공개 범위
- [ ] 프로젝트 이름

## D-086: 쪽 단위 OCR 엔진은 언제나 쪽 전체에 돌린다 — 블록 크롭을 넘기지 않는다

**날짜**: 2026-09-02
**상태**: 확정

### 배경

사용자가 「화면에서 古典籍 OCR이 PaddleOCR보다 못한다」고 보고했다. 원본
ndlkotenocr-lite와 이쪽 구현을 파일 단위로 대조했다(RTMDet 전처리·PARSeq 정규화·
문자셋·임계값 모두 일치). 차이는 모델이 아니라 **엔진에 넘기는 이미지**였다.

- 원본은 언제나 **쪽 전체**에 RTMDet(1280×1280, 쪽 단위로 학습)을 돌려 행을 찾고,
  행 크롭을 PARSeq에 넣는다.
- 이쪽 파이프라인은 「블록이 쪽의 70% 이상을 덮고 전체 블록을 처리할 때만」 쪽 단위였다.
  블록을 몇 개만 그린 쪽, 한 블록만 다시 돌리기(`run_block`) — 실제 작업의 대부분 —
  는 **블록 크롭**을 `recognize()`에 넘겼다. 크롭 경로는 여기에 그레이스케일·JPEG q85·
  긴 변 1600px 축소(`preprocess_for_ocr`)까지 얹었다.
- 좁은 크롭 위에서 RTMDet은 행을 못 찾거나 잘못 찾고, 못 찾으면 블록 전체를 한 행으로
  PARSeq에 넣는 폴백으로 떨어졌다.

합성 세로쓰기 한문 쪽(8열×22자, 산세리프 CJK 글꼴)으로 실측:

| 경로 | CER |
|---|---|
| 쪽 전체 → 블록 1개 | 0.087 |
| 쪽 전체 → 8열 블록에 배정 | 0.087 |
| **열 크롭 + 전처리 (v1.2.2 실제 경로)** | **0.447** |
| 열 크롭, 전처리 없음 | 0.335 |
| 3열 묶음 크롭 + 전처리 | 0.098 |
| 쪽 전체, 해상도 1/2 | 0.106 |

합성 이미지라 절대값은 참고용이지만, 크롭 경로가 5배 나쁘다는 방향은 분명하다.

커버리지 조건이 있던 이유는 따로 있었다. 행 배정 규칙이 「어느 블록에도 안 들어가는
행은 가장 가까운 블록에 준다」여서, 블록이 쪽 일부만 덮으면 선택하지 않은 영역의
글자가 결과에 섞였다. 즉 배정 규칙의 결함을 파이프라인 조건으로 막다가 더 큰 결함을
만든 것이다.

### 결정

1. `supports_page_level=True`인 엔진(NDL 셋)은 **언제나** 쪽 전체에 탐지를 돌린다.
   `block_ids`가 있으면 그 블록들만 넘기고 결과는 기존 L2와 병합한다. 커버리지 조건과
   `_blocks_cover_page`는 없앤다.
2. 행 배정은 `src/ocr/line_block_match.py` 하나로 모은다(세 엔진에 복사돼 있던 것).
   규칙: 중심점을 품는 블록 → 없으면 행 넓이 50% 이상이 들어가는 블록 → 그래도 없으면
   **버린다**. 가장 가까운 블록에 주는 폴백은 없다.
3. `recognize()`(크롭) 경로는 쪽 단위가 예외로 실패했을 때의 폴백으로만 남는다.

### 남은 것

- **실제 스캔으로 재측정.** 합성 이미지 결과다. 사람이 확정한 L4가 있는 쪽에서
  `scripts/eval_cer.py`로 엔진별 CER을 다시 잰다.
  - **2026-09-03 시도 — 잴 수 없었다.** 천진담초(doc_20260902) 35·36쪽에 L4가 있어
    `eval_cer.py --pages 35-36`을 돌리니 ndlkotenocr-full CER 0.0%(382자)가 나왔다.
    0%는 정확해서가 아니라 **그 L4가 엔진 결과를 그대로 채운 것**이기 때문이다
    (`corrections.json`의 교정 0건). 사람이 확정한 쪽은 아직 한 쪽도 없다. 운양 DB에도
    천진담초 정본 텍스트는 없다(운양집·속집만 ITKC 원문이 있다). 재측정은 사람이 몇 쪽을
    교정한 뒤에만 가능하다 — 교정이 끝난 쪽에서 같은 명령을 다시 돌린다.
- PDF 렌더 배율 2.0(`load_page_image_from_pdf`)은 원본 스캔이 300dpi 이상이면 그보다
  낮다. 실측에서 해상도 절반이 CER을 0.087→0.106으로 올렸다. 스캔 PDF는 내장 이미지를
  그대로 꺼내 쓰는 것이 맞다 — 별도 결정.
- 크롭 경로의 `preprocess_for_ocr`(그레이스케일·JPEG)는 PaddleOCR·LLM에는 그대로다.
  PaddleOCR에 미치는 영향은 재지 않았다.

## D-087: 스캔 PDF는 내장 이미지 해상도로 렌더한다 — L2에 좌표계를 기록한다

**날짜**: 2026-09-02
**상태**: 확정

### 배경

OCR용 쪽 이미지는 PDF를 배율 2.0(144dpi)으로 렌더한 것이었다. 글자만 있는 PDF에는
충분하지만 스캔 PDF는 보통 300dpi 이상의 이미지를 담고 있어, 원본 화소의 절반 이하만
엔진에 갔다. D-086 실측에서 해상도 절반이 CER을 0.087→0.106으로 올렸다. 원본
ndlkotenocr-lite는 스캔 파일을 그대로 읽는다.

배율을 그냥 올릴 수 없었던 이유: L2의 bbox는 렌더 이미지의 픽셀 좌표인데 L2에 그
이미지 크기가 기록되지 않았다. 텍스트 레이어 내보내기(D-068)는 L3의 image_width나
하드코딩 2.0으로 배율을 되짚고, 블록 하나만 다시 돌릴 때의 L2 병합은 좌표계가 같다고
가정한다. 배율이 쪽마다 달라지면 이 둘이 조용히 틀어진다.

### 결정

1. `load_page_image_from_pdf`는 기본으로 `native_render_scale(page)`를 쓴다 — 쪽 넓이의
   절반 이상을 덮는 내장 이미지의 화소 밀도(넓이의 제곱근, 회전 무관). 최소 2.0, 긴 변
   4000px 상한. 이미지를 직접 꺼내지 않고 **그 배율로 렌더**한다 — 회전·자르기가 있어도
   좌표계가 지켜진다.
2. L2에 `image_width`·`image_height`를 기록한다(스키마 추가, 선택 필드). bbox는 그 크기의
   픽셀이다. 기록이 없는 옛 파일은 PDF 뷰포트×2.0으로 본다.
3. L2 병합(블록 부분 재실행) 때 옛 결과의 크기가 다르면 bbox를 새 크기로 환산한다.
   한 파일 안에 두 좌표계가 섞이지 않는다.
4. 텍스트 레이어 내보내기의 배율은 L2 기록 → L3 image_width → 2.0 순으로 구한다.

### 영향

- 되돌릴 수 없는 변화 없음. 옛 L2는 그대로 읽히고, 다시 돌린 쪽부터 기록이 생긴다.
- 스캔 PDF의 OCR 시간이 늘 수 있다(이미지가 커진다). NDL 행 탐지는 1280px로 줄여 쓰고
  행 크롭은 32px 높이라 탐지·인식 자체는 같고, PNG 변환·크롭 비용만 는다.
- L3 좌표는 영향 없다 — `prepare_page`가 L3 image_width와 실제 크기의 비로 언제나 환산한다.

## D-088: 글 단위 경계 제안 — 신호는 코드에, 어휘는 문헌 설정에

> **일부 바뀜(2026-10-11 정리)**: 《신호는 코드, 어휘는 문헌 설정》·《제안은 저장하지 않는다》는 그대로다. 신호 목록은 D-117(층계)·D-119(발견기)로 바뀌었다.

**날짜**: 2026-09-02
**상태**: 확정 (천진담초 1종으로 첫 시험 전)

### 배경

D-085로 내용 트리가 생겼지만 TextBlock을 글 단위로 만드는 편성은 여전히 손으로
블록을 합치고 쪼개는 일이었다. 일기·사행록·담초처럼 글마다 표제가 서는 문헌은 경계
신호가 뚜렷해 기계가 제안할 수 있다. 첫 시험 자료는 『天津談草』(1881-11~1882-07,
36회차). 운양 김윤식 텍스트 데이터베이스 세션에서 확인한 표제 형식:

- 구조 `[干支][月]日 + 장소|상대 + 談草|談略|筆談|口談`. 干支가 있는 표제는 3건뿐이고
  나머지는 「是月○日」이나 일자만 적어 앞 회차에서 달을 물려받는다.
- 별행 + 약 2자 내려쓰기. 본문 열 20~21자, 표제 열 8~14자.
- 상위 단위(권·월) 표제는 없다. 앞부분 「天津奉使緣起」는 front matter.
- 어려운 경계: 본문 속 날짜 문장(「三月廿一日李中堂以筆談問曰」), 일자만 있는 표제의
  달 넘김(3-22 다음 「十二日」은 4-12), 표제 뒤 참석자 부기·OCR 중복 꼬리.

사용자가 바로 짚은 문제: **談草·筆談은 이 자료의 어휘다.** 코드에 넣으면 다음 문헌에서
쓸모가 없거나 오탐을 낸다. D-080(이체자 사전)·D-081(프롬프트)에서 정한 태도와 같다 —
지식은 데이터, 정책은 문헌의 것.

### 결정

1. **문헌 무관 신호만 코드에 둔다** (`src/core/segmentation.py`).
   - 날짜 문법: 干支·月·日·是月·是日·翌日·朔·晦·初·廿. 한자 수사 파서.
   - 날짜 사슬: 달이 없으면 물려받고, 일자가 앞보다 작으면 달을 올린다. 달이 두 달 넘게
     뛰거나 거꾸로 가면 신뢰도를 내린다 — 본문 속 날짜가 여기서 걸린다.
   - 형식: 같은 쪽의 본문보다 눈에 띄게 짧은 행, L2 bbox가 있으면 한 글자 이상 내려쓰기.
     절대값이 아니라 쪽 안의 중앙값과 비교한다(판식마다 다르다).
2. **문헌 설정은 `manifest.segmentation_rules`** (스키마 선택 필드, 화면에서 편집).
   `title_words`(표제를 끝맺는 어휘), `suppress`(표제로 보지 않을 행), `max_title_chars`,
   `min_confidence`. 기본값은 어휘·억제 모두 빈 목록 — 날짜+형식만으로도 일기류는 돈다.
3. **제안은 저장하지 않는다.** `POST …/segmentation/propose`는 신뢰도·근거가 붙은 후보와
   구간을 돌려주고, 사용자가 승인한 구간만 `POST …/segmentation/apply`가 TextBlock으로
   만든다. 출처는 쪽마다 `char_range`를 가진 `source_refs` — 「3쪽 12행부터 4쪽 5행까지」가
   그대로 남는다. D-085 결정 2(단위는 잠정적, 저장은 쪽·보기는 내용)의 첫 구현이다.
4. 편성 탭에 「경계 제안」 패널. 후보마다 체크·신뢰도·근거·쪽 이동·「억제」(문헌 규칙에
   추가). 합치기·쪼개기는 남기되, 글 단위 나누기의 기본 경로는 이 패널이다.
5. OCR 패널에 「권 전체 OCR」. 일괄 OCR이 추출 프로필에만 있어 고서에서는 쪽마다 눌러야
   했다. 편성은 권 전체 확정본이 있어야 시작되므로 고서 흐름에도 둔다(D-086 덕에 레이아웃
   없는 쪽을 쪽 전면 1블록으로 돌려도 NDL 엔진은 손해가 없다).

### 첫 실측 (2026-09-03, 천진담초 208쪽)

권 전체를 NDL古典籍 TrOCR(GPU)로 OCR해 L4를 채우고(35·36쪽 외에는 사람 교정 없음),
규칙 `title_words=[談草, 談略, 筆談, 口談]`로 제안한 뒤 운양 DB `cheonjin_sessions.csv`의
회차 35건(front 제외)과 대조했다. 대조 기준은 같은 쪽·행 차 1 이내.

| | 재현 | 정밀 | 채택 제안 |
|---|---|---|---|
| 조정 전 | 35/35 | 35/51 (0.686) | 51 |
| 조정 후 | 35/35 | 35/42 (0.833) | 42 |

**오탐의 종류와 처방** — 모두 문헌 무관 문법이라 코드에 넣었다(가중치는 실측 뒤 정함).

| 오탐 | 예 | 처방 |
|---|---|---|
| 간행 정보·두주(頭註)의 날짜 조각 | 1쪽 「十日」, 4쪽 「七月十日」, 31쪽 「廿一日」(본문 두 열 사이의 3자 행), 111쪽 「十一日」 | `no_title_word` −0.25: 문헌이 표제 어휘를 정했는데 날짜만 있는 행. 어휘 없는 일기류(title_words 비어 있음)에는 적용하지 않는다 |
| 앞 회차와 같은 날짜를 되적은 행 | 101쪽 「初四日…談草」 다음 102쪽의 「四日」(0.95) | `same_day_repeat` −0.35: 어휘 없이 앞 회차와 같은 날 |
| 어휘가 서술어로 쓰인 자리 | 27쪽 「李中堂以筆談問曰」, 71쪽 「以上口談使通」, 187쪽 「…并闕日記故談草無一見存者」 | `word_in_clause` −0.3: 어휘 바로 앞이 以·以上·故·而·則·乃·遂·因·其 |
| 날짜 없는 긴 행의 어휘 | 108쪽 「同北洋大臣衙門筆談事情及海關談略」(16자) | 날짜 없고 짧은 행 신호도 없으면 `long_line` −0.25 |
| 같은 날 표지 「同日」 | 147쪽 「同日向夕許涑文來訪筆談」, 197쪽 「同日移麟德口談略」 | 是日과 같은 《같은 날》 표지로 읽는다 |

**남은 오탐 7건 중 6건은 정답 CSV 쪽의 누락으로 의심된다** — 신뢰도 1.0(날짜+어휘+짧은 행+내려쓰기)이고
앞뒤 회차 사이에 날짜가 맞는다: 115쪽 「十三日馬觀察談略」, 121쪽 「二十一日海關署談草」, 164쪽
「六月初七日許涑文談略」, 181쪽 「二十七日海關署談畧」, 147쪽·197쪽의 「同日…」 두 건. 이 여섯을
정답으로 치면 정밀 41/42다. **사람이 원본을 보고 확인해야 한다** — DB 쪽을 고칠 일이지 제안기를
더 조정할 일이 아니다. 진짜 오탐은 11쪽 「天津談草」(책 이름 표제, 첫 회차 3행 위) 하나다.

**행이 1 어긋난 3건**(26·135·141쪽)은 OCR 행 분할이 DB 쪽 텍스트와 다른 것이지 경계 오류가
아니다. 「談畧」(181쪽)은 어휘 「談略」과 이체자라 어휘 신호를 못 받고 형식 신호로만 0.70이
됐다 — 어휘 대조에 이체자 strict 층(D-080)을 쓰는 것은 아직 안 했다.

### 남은 것

- 어휘 대조에 이체자 사전(strict)을 적용해 「談畧」이 「談略」으로 잡히게.
- 정답 CSV 누락 의심 6건을 사람이 확인해 DB에 반영. 그 뒤 재현·정밀도 재계산.
- 책 이름 표제(「天津談草」)는 front/volume 층위로 구분하는 신호가 없다. 목차가 있는 문헌은
  D-089가 卷 층위를 주지만, 일기류는 사람이 억제 목록에 넣는 것이 지금의 답이다.
- 표제 꼬리(참석자 부기·OCR 중복)에서 장소·상대를 깨끗하게 뽑는 것은 규칙으로 어렵다.
  LLM 보조는 「규칙이 놓친 경계」를 묻는 자리에만 둔다.
- 경계 편집기(연속 본문에서 행 사이를 눌러 경계를 넣고 빼기)는 이 패널의 다음 형태다.

## D-089: 목차를 경계 신호로 — 판별·추출은 규칙과 LLM, 본문 대조는 순서를 지키는 정렬

**날짜**: 2026-09-02
**상태**: 확정 (운양집 중간본·운양속집으로 첫 시험 전)

### 배경

D-088의 경계 제안은 날짜·형식 신호로 추정한다. 그런데 목차가 있는 문헌(한국문집총간류
문집 1,251종이 모두 그렇다)은 《글이 어디서 시작하는가》를 편자가 이미 적어 두었다. 사용자
제안: 권 전체를 로컬 OCR한 뒤라면 LLM이 목차를 감지해 참고하게 할 수 있다.

### 결정

1. **LLM은 두 곳에만**: 어느 쪽이 목차인지 판별(규칙이 먼저, LLM은 보조), 목차 쪽 텍스트에서
   항목(제목·층위·葉 번호)을 구조화. 전체 OCR이 끝난 뒤라 **텍스트만** 넘긴다 — 비전 불필요,
   로컬 소형 모델로 충분. JSON 강제, 사고 끔(D-083). 실패하면 규칙 추출로 물러난다.
2. **본문과의 대조는 LLM에 묻지 않는다.** 목차 순서와 본문 순서는 같으므로 항목마다 본문 행
   첫머리와의 유사도를 재고 《순서를 지키는 정렬》(동적 계획법, 건너뛰기 감점)로 한 번에 맞춘다.
   결정적이고 근거(유사도)가 남고 비용이 없다. 미끼 행(뒤 항목과 같은 제목이 앞에 있는 경우)도
   순서 제약으로 걸러진다.
3. 대조된 행은 경계 제안에서 가장 강한 신호(+0.5+0.2×유사도). 날짜·형식이 없어도 후보가 된다.
   목차 쪽 자체는 본문 후보에서 뺀다(그 짧은 행들이 모두 경계로 잡힌다). 卷·篇 층위(level 1)는
   `kind="volume"`으로 표시해 Work 층으로 올릴 수 있게 한다.
4. **목차에 있으나 본문에서 못 찾은 항목**을 따로 보인다. 쪽 누락·OCR 실패·제목 오독이 여기서
   드러난다 — 경계 제안의 부산물이지만 교감에 바로 쓸 수 있는 점검 목록이다.
5. 목차 쪽은 사용자가 직접 지정할 수 있다(자동 판별이 틀리면 그게 가장 빠르다).

### 한계

- 고서 목차 제목은 본문 표제와 자주 다르다(줄여 쓰기, 卷만 적기). 대조는 《같음》이 아니라
  《가장 비슷하고 순서가 맞음》(유사도 0.6 이상). 책 이름이 앞에 붙은 상위 표제(「雲養集卷之一」)는
  포함 관계로 잡는다.
- 목차의 葉 번호는 PDF 쪽 번호와 다르다(앞 장·판심·양면 스캔). 힌트로만 둔다.
- 시 본문 쪽(짧은 행이 많다)이 목차로 오인될 수 있어 판별 문턱을 0.7로 두고 앞쪽 20쪽만 본다.

### 첫 실측 (2026-09-03, 운양집 중간본 1책 = 卷1·2, 103쪽)

권 전체를 NDL古典籍 TrOCR로 OCR한 뒤 「목차 감지」·「목차 감지(LLM)」·본문 대조를 돌렸다.
이 책의 목차는 **총목(雲養集總目)** — 序 끝에 이어 9쪽 중간에서 시작해 13쪽까지, 卷별로
詩集·문체 이름과 **편수**(葉 번호가 아니라 「詩一百九十八首」「賦五」)를 적고, 13~14쪽에 篇數
목록이 한 번 더 온다. 16卷 전체를 적으므로 이 책(卷1·2)에는 앞 10개 항목만 본문이 있다.

**처음에는 하나도 못 잡았다**(`toc_pages=[]`). 세 가지 이유, 모두 고쳤다.

| 문제 | 실측 | 처방 |
|---|---|---|
| NDL 엔진이 일본 신자체로 읽는다 | 「雲養集総目」「第一巻」 — 표지어 總目·卷 정규식이 안 맞음 | 표지어·卷 정규식·유사도 대조 전에 巻→卷·総→總·録→錄 등 글자 치환(`_kanji_norm`) |
| 목차가 쪽 중간에서 시작 | 9쪽 = 序 꼬리 6행 + 총목 10행 → 짧은 행 비율 0.63 | 목차 시작 표지(目錄·總目) 줄부터 점수를 잰다. 항목 추출도 그 줄부터 |
| 둘째 쪽부터는 표지어·葉 번호가 없다 | 10~13쪽 점수 0.63~0.70, 문턱 0.7에 걸려 끊김 | 첫 쪽만 0.7로 고르고, 이어지는 쪽은 짧은 행 비율 ≥0.9면 잇는다. 본문 첫 쪽(14쪽, 卷之一·著·校正 뒤에 본문 열)은 0.81이라 여기서 끊긴다 |

고친 뒤 판별 [9, 10, 11, 12, 13] — 정답과 같다. 항목 추출(규칙)은 序 꼬리를 버리고 붙은
편수를 `count`로 떼며(「賦五」→ 賦·5), 편수만 남은 조각(「三十」)은 항목으로 치지 않는다.

**본문 대조**(유사도 0.6, 순서 정렬): 이 책 범위의 集 8개 중 7개가 운양 DB
`article_anchors_munjip.csv`의 첫 기사 위치와 같은 쪽에 붙었다(擊磬集 14쪽, 昇平館集 33, 松屋雜詠 41,
健齋集 44, 雲嶽飮泉集 49, 江北唱和集 51, 北山集 63). 못 찾은 하나는 混游漫吟(25쪽) — 총목과 본문의
OCR이 「混游」「湿游」로 서로 다르게 틀렸다. **못 찾은 항목 목록**은 94건인데 卷3~16의 항목이라
이 책에 없는 것이 맞다 — 다권본은 卷 층위(level 1) 대조 결과로 《이 책은 어느 卷까지》를 먼저
알고 그 뒤 항목은 《다른 책》으로 표시해야 목록이 쓸모 있어진다(남은 것).

짧은 제목이 아무 행에나 붙는 오대응이 있었다(「月」→89쪽, 「同六」→98쪽, 「三十」→68쪽). 유사도
0.6은 3자 이상에서만 뜻이 있다 — **1자는 행 전체가 그 글자일 때, 2자는 행 첫머리가 정확히 같고
행이 6자 이하일 때만** 대응한다.

**LLM 경로**는 두 번 실패한 뒤에야 돌았다. ① Ollama 기본 텍스트 모델(gemma4:e4b)이 이 기계에
없다(404). ② Gemini 2.5 flash는 목차 5쪽(항목 100여 개)의 JSON이 max_tokens 4096에서 잘렸고,
쪽 하나씩 넘겨도 잘렸다 — **텍스트 경로가 D-083의 사고 예산 회계를 빠뜨려** 기본 사고가 출력
상한을 삼킨 것이다(비전 경로만 고쳐져 있었다). 텍스트 `call`·`call_stream`에 같은 회계를 넣고,
JSON을 요구하는 호출은 think 미지정을 《끔》으로 보게 했다. 목차 구조화는 쪽마다 따로 부르고
실패한 쪽만 규칙으로 물러난다. 고친 뒤 Gemini가 5쪽을 17초에 구조화했고(92항목), 대조 결과는
규칙과 같은 集 8건이다. 규칙 추출이 이미 같은 답을 내므로 이 문헌에서 LLM은 이득이 없다 —
葉 번호·층위가 뒤섞인 목차에서 다시 볼 일이다.

**문턱 판단**: 판별 0.7은 첫 쪽에는 맞다(9쪽 0.92, 본문 쪽 ≤0.22). 이어지는 쪽에는 맞지 않아
연속 규칙(짧은 행 비율 0.9)을 따로 두었다. 대조 0.6은 3자 이상에서 맞다(대응 7건 모두 0.67 이상,
0.67은 OCR 오독 1자 「撃磬集↔撃努集」).

### 남은 것

- 다권본: 卷 층위 대조로 《이 책의 범위》를 정하고 범위 밖 항목은 《다른 책》으로 표시.
- 篇數 목록처럼 목차가 두 번 오는 판식 — 두 번째 목록은 항목이 아니라 편수 확인용.
- 대조된 卷 경계로 Work를 자동 생성해 트리를 2단으로 만드는 것(지금은 kind 표시까지).

## D-090: 경계 색인 — 별도 데이터가 아니라 TextBlock 위치의 《보기》다

> **일부 바뀜(2026-10-11 정리)**: 《경계 엔티티는 없다》는 D-092에서 뒤집혔다(경계 목록이 정본, 단위는 그 보기). 2단계 글자 단위 앵커 규칙은 경계 목록에서 그대로 쓰인다.

**날짜**: 2026-09-02
**상태**: 확정 (1단계 행 단위. 글자 단위는 2단계)

### 배경

사용자: 「인덱싱은 쪽 번호에 그치면 안 된다. 정확도 높은 위치에서 TextBlock의 경계를
찾아야 하고, 그 자리를 색인한다는 개념이다.」 처음 구현은 경계를 독립 엔티티(Boundary)로
두고 TextBlock을 파생시켰다. 사용자가 되물었다: 「경계 색인과 TextBlock이 별개 개념이면
오히려 혼란스럽지 않을까.」 맞았다. 같은 사실(「3쪽 2행부터 4쪽 5행까지」)이 두 곳에 있고,
편성 탭의 합치기·쪼개기·리셋은 경계를 모르므로 두 데이터가 어긋날 길이 열려 있었다.
TextBlock의 `source_refs`에는 이미 쪽·글자 범위가 있다. 경계의 앵커는 그것을 행으로 다시
적은 것에 불과했다. 같은 날 접었다.

### 결정

1. **경계 엔티티는 없다.** 위치의 정본은 `TextBlock.source_refs`(쪽·`char_range`) 하나.
   글자 범위가 행보다 정밀하므로 2단계(글자 단위)도 이 필드로 간다. 행 번호는 저장하지 않고
   읽을 때 쪽 텍스트에서 계산한다(`segmentation.anchor_from_refs`). 그래서 합치기·쪼개기·
   경계 옮기기 어느 경로로 바꿔도 색인이 어긋나지 않는다.
2. 경계의 나머지 속성 — 종류(toc·date·어휘·manual·front·volume)·층위·상태·신뢰도·근거·
   어느 확정본 기준인지(`l4_commit`)·L2 행 좌표 캐시 — 는 `TextBlock.metadata.anchor`.
3. **「경계 색인」은 보기다.** `GET …/boundaries`는 TextBlock을 원본 위치 순서로 늘어놓고 행
   앵커를 계산해 돌려준다. 경계 제안을 거치지 않고 편성 탭에서 만든 블록도 같은 목록에 선다.
   CSV 내보내기(`…/boundaries/export.csv`, article_index 관례 열)도 이 보기에서 만든다.
4. **경계 옮기기는 이웃과 함께** (`PUT …/boundaries/{text_block_id}`, 행 단위). 시작을 뒤로
   밀면 앞 블록의 끝이 늘고, 두 블록의 본문·출처가 다시 이어진다. 내용 트리의 ▲▼.
5. **앵커를 이미지 위에 표시.** 시작 행의 L2 bbox를 점선으로. L2·L3 좌표계는 image_width 비로
   환산(D-087). L4 행 수와 L2 행 수가 어긋나면 좌표를 만들지 않는다.
6. **행 단위 먼저.** 글자 단위가 필요한 판식은 확인됐다 — 澹齋日錄류 일기는 「○七日…」처럼 ○
   표지와 날짜가 열 중간에 오고 개행이 없다. 2단계의 첫 시험 자료. `char_range`가 정본이므로
   스키마 변경 없이 제안기가 행 안 오프셋을 채우면 된다.

### 2단계 — 글자 단위 앵커 (2026-09-03 구현)

澹齋日錄류 판식(개행 없이 「…○七日晴…○八日雨…」)을 위해 경계를 **(행, 행 안 글자)**로 넓혔다.
스키마는 바뀌지 않았다 — 위치의 정본은 그대로 `source_refs.char_range`이고, 행 단위였던 것은
글자 오프셋 0·행 끝(None)인 특수 경우가 됐다. 옛 블록은 그대로 읽힌다.

| 층 | 무엇이 바뀌었나 |
|---|---|
| 제안 | 행마다 후보 자리를 둘로: 행 첫머리(0)와 행 안의 ○+날짜 자리(`_line_candidates`). ○ 뒤에 날짜 문법이 있을 때만 후보다 — ○만으로는 구두점과 구별할 수 없다. ○+날짜는 `mark` +0.25이고 긴 행·어휘 없음 감점을 받지 않는다(이 판식은 행이 본문만큼 길다). 형식·목차 신호는 행 첫머리에만 |
| 구간 | `spans[].start.char_offset`·`end.char_end`(exclusive, None=행 끝). 다음 경계가 행 중간이면 이 구간은 같은 행의 그 글자 앞에서 끝난다. 편성 탭 JS도 같은 규칙으로 구간을 다시 만든다 |
| 적용 | `span_to_text_and_refs`가 첫 행·끝 행을 글자에서 자르고 `char_range`를 그만큼 옮긴다 |
| 색인 | `anchor_from_refs`가 `start.offset`·`end.offset`을 돌려준다(끝이 행 끝이면 None). 경계 색인 API·내용 트리·CSV는 그대로 이 값을 받는다 |
| 옮기기 | `PUT …/boundaries/{id}`의 `start`·`end`에 `offset`. 시작이 행 중간이면 앞 블록은 같은 행의 그 글자 앞에서 끝나고, 끝이 행 중간이면 뒤 블록은 그 글자에서 시작한다. ▲▼(행 단위)로 옮기면 오프셋은 행 첫머리·행 끝으로 돌아간다 |
| 이미지 | `anchor_bbox(offset, offset_end)`가 행 bbox를 **글자 비율**로 자른다 — 세로쓰기는 위아래, 가로쓰기는 좌우. 글자 좌표가 없으므로 추정이며, 행 길이가 고르지 않은 필사본에서는 몇 자 어긋날 수 있다 |

실제 澹齋日錄 스캔은 서고에 아직 없어 합성 행으로 고정했다(`tests/test_segmentation.py::TestCharAnchors`,
`test_char_boundary_apply_and_move_via_api`). 첫 실물에서 볼 것: ○ 표지의 OCR 판독률(○를 〇·口·日로
읽으면 후보를 놓친다), 한 행에 두 날 이상이 들어가는 빈도, 비율 추정 bbox의 어긋남.

### 남은 것 (2단계 이후)

- 澹齋日錄 실물로 ○ 판독률과 bbox 비율 추정 검증. 필요하면 ○ 대신 《날짜 문법만》으로도 행 안 후보를 잡는 규칙.
- L4가 바뀐 뒤 앵커 재대조(`l4_commit`이 다르면 경계 행 텍스트로 다시 찾기).
- 승인 전 제안을 세션 사이에 남기는 작업 파일. CSV 가져오기. 목차 스킬 패키지(D-089 후속).

## D-091: PaddleOCR 워커 — torch와 paddle은 한 프로세스에 못 산다, 그러니 나눈다

**날짜**: 2026-09-02
**상태**: 확정

### 배경

Windows `.venv-gpu`에서 torch 2.6.0+cu124와 paddlepaddle-gpu 3.3.1은 각각 혼자서는 뜨지만
한 프로세스에서는 뒤에 뜨는 쪽이 `cudnn_cnn64_9.dll` WinError 127로 죽는다. 둘이 서로 다른
판의 cuDNN 9 DLL을 들고 오고(`torch/lib`, `nvidia/cudnn/bin`), Windows는 같은 이름의 DLL을
먼저 올라온 것으로 재사용하기 때문이다. 앱은 엔진 등록 때 NDL古典籍 Full(torch)을 먼저
읽으므로 GPU 환경에서는 늘 PaddleOCR이 사용 불가였다. 2026-08-20 실측에서는 torch
2.7.x+cu126(paddle과 같은 cublas 핀)도 같은 이유로 죽었다 — torch가 cuDNN을 휠 안에 묶어
오는 Windows에서는 pip로 판을 맞출 길이 없다. **둘 다 뜨는 교집합 버전은 확인된 것이 없다.**

사용자 선택: 「NDL古典籍 TrOCR은 GPU 환경에 두고, PaddleOCR은 .venv(CPU)에서 쓴다.」

### 결정

1. **PaddleOCR을 별도 프로세스에서 돌릴 수 있게 한다** (`src/ocr/paddle_worker.py`). 부모는
   `CTB_PADDLE_PYTHON`이 가리키는 파이썬(보통 `.venv`)을 자식으로 띄우고 stdin/stdout JSON
   한 줄씩으로 ping·recognize를 주고받는다. 자식은 같은 `PaddleOcrEngine` 코드를 in-process로
   돈다. 결과는 `OcrBlockResult.from_dict`로 되돌린다. 자식이 죽으면 한 번 다시 띄운다.
2. `start_server.bat`은 `.venv-gpu`에서 torch가 뜨면 그 환경을 고르고, `.venv`가 있으면
   `CTB_PADDLE_PYTHON`을 `.venv`의 파이썬으로 놓는다. torch 없이 paddle만 뜨면 in-process
   GPU PaddleOCR. 둘 다 안 뜨면 `.venv`(CPU).
3. 드롭다운의 PaddleOCR 툴팁에 「별도 프로세스(.venv CPU, Python x, paddle y)」가 보인다.
   `doctor.bat`은 cuDNN 충돌을 판정하면 이 경로를 안내한다.
4. 같은 파이썬을 가리키면 워커를 쓰지 않는다(`CTB_PADDLE_FORCE_WORKER=1`은 시험용).

### 비용·한계

- 워커 경로의 PaddleOCR은 CPU다. GPU로 PaddleOCR을 돌리려면 그 환경에서 torch를 빼야 한다.
  → **2026-09-10 덧붙임에서 풀림**: 워커를 `.venv-gpu` 파이썬 + torch 차단으로 띄우면 GPU다. torch를 빼면
  NDL古典籍 Full이 죽으므로 빼지 않는다(doctor 권고에서도 걷어 냈다).
- 이미지가 base64로 한 번 오간다 — 블록 크롭 크기에서는 무시할 만하다.
- Linux는 nvidia-* pip 패키지를 공유하므로 판을 맞출 수 있을지 모르나 실측하지 않았다.

### 덧붙임(2026-09-10) — 워커도 GPU로: 충돌은 《한 프로세스》이지 《GPU》가 아니다

이 결정 뒤 1주일 동안 GPU PC의 PaddleOCR은 .venv(CPU) 워커에서 돌았다. 「GPU에서만」이라고 연 쪽 훑어보기(D-126)의
180° 판정도 그래서 CPU였고(3쪽 101초), 사용자는 이것을 《GPU로 실행되게 하란 말이야》로 지적했다. 충돌은 torch와 paddle
GPU판을 **한 프로세스에** 올릴 때만 난다. 워커를 **.venv-gpu 파이썬 그대로** 띄우고 워커 안에서 torch import만 막으면
(`CTB_PADDLE_BLOCK_TORCH=1` → `sys.modules["torch"] = None`, paddlex는 torch 없이 뜬다) paddle은 GPU로 돈다. 실측:
속몽구 가운데 조각 하나 CPU 4~6초 → GPU 0.06초(첫 호출 8초), 판정 같음(바로 선 조각 88자·0.96, 뒤집은 조각 36자·0.38).
그래서 .venv-gpu에 `paddlepaddle-gpu`가 있으면 GPU 워커를 먼저 띄우고, 안 뜨면(ping 실패) 전처럼 `CTB_PADDLE_PYTHON`
(.venv CPU)로 내려가며 그 이유를 엔진 정보에 적는다. `CTB_PADDLE_GPU_WORKER=0`으로 끈다. torch 없이 paddle만 있는
.venv-gpu는 원래부터 서버 안에서 GPU였다. 남긴 것: Paddle이 《cuDNN 9.9로 빌드됐는데 9.5가 잡혔다》고 경고한다 — 결과는
CPU와 같았지만 계속 지켜본다. 2026-09-03에 워커를 .venv-gpu로 띄웠다 죽은 뒤 《torch를 막고 띄우는》 길을 확인하지
않은 채 CPU로 정했고, 그 사실을 알리지도 않았다.

**같은 날 두 번째 — onnxruntime도 GPU판으로.** 사용자: 《gpu에서 전부 충돌 안 하고 쓸 수 있게 하는 방법은 없어?》.
`.venv-gpu`의 onnxruntime이 CPU판이라 みんなで翻刻·NDL古典籍 Lite·NDLOCR은 GPU PC에서도 CPU였다. 임시 폴더에
onnxruntime-gpu 1.24.4를 받아 새 프로세스 다섯 경우(torch 먼저·ORT 먼저·preload 유무·paddle 워커)로 잰 결과 전부
GPU로 돌고 어느 순서도 죽지 않았다 — cuDNN 충돌은 torch↔paddle 사이의 일이고 ORT GPU판은 둘 어느 쪽과도 산다.
단 하나, torch보다 ORT를 먼저 쓰면 `preload_dlls` 없이는 첫 세션이 조용히 CPU였다(RTMDet providers가 CPU만).
그래서 `ocr/ort_device.py`가 《CUDAExecutionProvider가 보이면 cuda + preload 한 번》을 한 곳에서 정하고 엔진 셋이
그것을 쓴다(`CTB_ORT_DEVICE=cpu|cuda`로 강제). 실측 한 쪽: みんなで翻刻 22초 → 6초, 古典籍 Lite 1.6~3.6초 → 3초
(작은 모델이라 이득 없음). 환경은 CPU판을 빼고 GPU판을 넣는다 — 같은 디렉터리를 두 배포판이 제공해 같이 두면
덮어쓴다(cv2와 같은 함정). doctor가 `.venv-gpu`의 provider를 보고 CPU판이면 바꾸는 명령을 알린다.



## D-092: TextBlock을 없앤다 — 층위 있는 경계 목록이 단위의 정본이고, 단위의 id는 시작 경계에 붙는다

**날짜**: 2026-09-03
**상태**: 확정 · 구현됨 (같은 날 — 코어 `core/boundaries.py`, 엔티티 보기, 삽입·삭제·옮기기·쪼개기 API, 내용 트리·편성 탭)

### 배경

D-085·D-088·D-090을 거치며 《글 단위》는 TextBlock이었고 경계는 그 위치의 보기였다(D-090).
실측(천진담초·운양집) 뒤 사용자가 되물었다: 임의 행·행 중간에 경계를 넣을 수 있다면
TextBlock 자체가 필요한가. 기사 안에서만 TextBlock을 쓰는 안도 검토했으나 단위 《종류》가
둘이 되어 규칙·UI·참조가 두 벌이 된다. 필요한 것은 종류가 아니라 **깊이**(卷·기사·문답·협주)다.

TextBlock이 지금 하는 일을 갈라 보면: ① 단위의 id(관계·태그·L5~L7의 `tb:UUID`가 가리킨다),
② 위치(`source_refs`), ③ 제목·종류·상태 메타, ④ 본문 복사본(`original_text`), ⑤ Work 안 순서.
④는 L4에서 잘라 올 수 있고 ⑤는 위치 순서와 같다. 남는 것은 ①②③이고, 이것은 《경계》에
그대로 붙일 수 있다. 경계와 TextBlock이 같은 사실을 두 번 적는 문제(D-090 배경)는 TextBlock을
없애야 진짜로 사라진다 — 끝 위치를 저장하지 않으면 《옮기기 = 이웃 재잇기》 코드도 사라진다.

### 결정

1. **단위의 정본은 권마다 하나의 경계 목록**이다: `core_entities/boundaries/{document_id}__{part_id}.json`
   (D-097에서 `documents/{document_id}/boundaries/{part_id}.json`으로 옮겼다).
   항목은 `{id, level, start: {page, line, offset}, title, kind, status, work_id, anchor_text, meta}`.
   끝은 저장하지 않는다 — **같은 층위 이상의 다음 경계 앞까지**가 그 단위다.
2. **id는 시작 경계에 붙는다.** 합치기 = 뒤 경계 삭제(앞 id가 남는다). 쪼개기 = 경계 삽입(새 id는
   뒤 단위에). 옮기기 = 그 경계의 start만 바꾼다(이웃은 저절로 따라온다). 관계·태그·L5~L7의
   `tb:UUID`는 그대로 풀린다 — 마이그레이션이 TextBlock id를 경계 id로 물려주기 때문이다.
3. **층위**: 층위 n 경계를 넣고 지워도 층위 < n 의 id는 변하지 않는다. 내용 트리는 층위대로 접힌다.
   처음에는 숫자에 뜻을 붙였다(1 = 卷·편, 2 = 기사, 3 이상 = 조각). 아래 《사용자 결정 1》에서 깊이(level,
   제한 없음)와 역할(role)로 갈랐으므로, 이 숫자 해석은 **role이 빈 옛 데이터의 추정 규칙**으로만 남는다.
4. **본문은 저장하지 않는다.** 읽을 때 L4를 경계 사이로 잘라 만든다 — 교감이 자동 반영된다.
   대신 경계는 `anchor_text`(그 자리의 앞뒤 글자 몇 자)를 갖고, L4 커밋이 달라지면 오프셋이 아니라
   그 글자로 자리를 다시 찾는다(D-090 《남은 것》이 필수가 됐다). 못 찾으면 상태를 `stale`로 표시하고
   사람이 옮긴다 — 조용히 틀린 자리를 가리키지 않는다.
5. **TextBlock 엔티티(`blocks/`)는 없앤다.** `GET …/entities/text_block(…)`은 한 판 동안 경계 목록에서
   만든 **읽기 전용 보기**로 남긴다(표점·번역·주석 편집기의 블록 선택이 이것을 읽는다).
   쓰기 경로(`from-source`·`compose`·`split`·`reset`)는 경계 삽입·삭제·옮기기 API로 대체한다.
6. Work는 그대로다(서지 정보를 가진 엔티티). 경계 목록의 `work_id`가 Work를 가리킨다.

### 마이그레이션 (손실 없음, 되돌릴 수 있음)

- 옛 `blocks/*.json` → 각 TextBlock의 첫 `source_refs`에서 시작 경계를 만든다. id·제목·종류·상태·
  work_id·`metadata.anchor`는 그대로 옮기고 층위는 `anchor.level`(없으면 2). 끝 위치는 버린다
  (다음 경계가 정한다) — 옛 블록 사이에 틈이 있었으면 그 틈은 앞 단위에 들어간다는 뜻이다.
- `blocks/`는 지우지 않고 `blocks_migrated_v1/`로 옮겨 둔다. 해석 저장소는 Git이므로 되돌릴 수 있다.
- 열 때 `boundaries/`가 없고 `blocks/`가 있으면 자동으로 변환한다(한 번, 커밋 남김).
- 경계 없는 옛 참조(`char_range: null`인 쪽 단위 블록)는 쪽 첫 행 오프셋 0으로 옮긴다.

### 영향

- 되돌릴 수 없는 변화 **있음**: 옛 판은 `boundaries/`를 모른다. v1.3부터 연 서고를 v1.2.x로 열면
  단위가 비어 보인다(읽기 층 파일 자체는 그대로).
- 사라지는 코드: 이웃 재잇기, split/reset, TextBlock 본문 복사·동기화.
- 새로 필요한 것: 경계 CRUD API, 층위 접힘 트리, 앵커 재대조, 편성 탭의 《경계 넣기/지우기/층위》.

### 구현 메모 (2026-09-03)

- `core/boundaries.py`: 파일·정렬·단위 계산(`compute_units` — TextBlock 모양의 보기)·재대조(`rematch`)·
  CRUD·마이그레이션. 스키마 `schemas/core/boundaries.schema.json`.
- `core/entity.py`: `text_block` 조회·생성·갱신이 경계 목록을 읽고 쓴다. 옛 호출자(apply·from-source·
  자동 편성)가 만들던 TextBlock dict는 첫 출처의 쪽·`char_range[0]`으로 경계가 된다. `source_refs`를
  바꾸는 갱신은 《옮기기》다. 보기를 읽을 때 L4 커밋이 다르면 `anchor_text`로 재대조한다.
  (2026-09-30 보탬) 재대조 결과 `l4_commit` 값만 달라졌으면 파일에 쓰지 않는다 — 다음에 읽어도 같은 자리를
  찾는다. 위치·앵커·상태가 실제로 바뀔 때만 저장하고 그 파일 하나만 원본 저장소에 커밋한다. 전에는 L4와
  무관한 커밋에도 모든 경계를 다시 써서, 화면을 열기만 해도 작업 트리가 더러워졌다(경계 273개).
- API: `POST …/boundaries`(넣기 = 쪼개기), `DELETE …/boundaries/{id}`(지우기 = 앞 단위에 합치기,
  가리키던 태그는 `dangling_tags`로 알림), `PUT …/boundaries/{id}`(start·level·title; end는 《다음 경계
  옮기기》로 해석). `text_block/split`은 조각 텍스트로 자리를 찾아 경계를 넣고 원본 id를 첫 조각에 남긴다.
  `text_block/reset`은 경계를 deprecated로 — 단위는 사라지되 id는 남는다.
- 화면: 내용 트리가 층위대로 들여쓰고(L1 굵게), 행마다 ▲▼·층위(L1→L2→L3)·×(합치기), 머리에
  《경계 넣기》(쪽·행·글자·층위·제목). 편성 탭의 단위 목록은 제안 패널이 열리면 접힌다.
- 내용 트리의 `layout_block_ids`는 이제 비어 있다 — 단위가 LayoutBlock을 기억하지 않는다. 쪽 이동과
  시작 행 점선(bbox 캐시)은 그대로다.
- 같은 날 사용자 피드백 뒤: 화면 용어를 《단위/권·기사·조각》으로, 층위 3+는 기사 아래 접음, 쪽 배지는 시작 쪽
  하나, 시작 행 점선은 항상 보이는 별도 캔버스(`anchor-overlay`)에, 목차 감지(LLM) 모델 선택기 연결(전에는
  인자 없이 불러 늘 《자동》), 같은 자리·층위 삽입은 멱등(재적용으로 77 → 148이 된 실측).
- 《적용 뒤 사이드바에 안 뜸》의 원인은 구간마다 권 전체 L4를 다시 읽던 적용의 속도(43구간 30초)였다.
  적용을 단일 패스로, 권 텍스트는 3초 캐시. headless Chrome으로 흐름을 재현해 확인했다.
- 화면 정리: 쪽 격자·섹션 접기(서지 기본 접힘)·근거 한글 칩·문턱 아래 숨김. 규칙에 `reference_text`
  (해제·참고)를 두어 목차 감지(LLM) 프롬프트에 넣는다 — 규칙 판별은 읽지 않는다.
- 적용의 뜻을 《체크 상태 = 트리》로 바꿨다(replace: proposal | all | none). 제안에서 온 경계는
  `metadata.source="proposal"`로 표시해 다음 적용 때 바꿔치기 대상이 된다. 사이드바 「자동 트리」
  (`POST …/segmentation/auto`)가 목차·해제·들여쓰기·위치를 합쳐 개요를 한 번에 세우고, 트리는 층위대로
  중첩(Workflowy식)해 그린다 — 사용자 요청 2026-09-03.
- 층위 추정(`segmentation._assign_levels`): 목차 층위 우선, 나머지는 들여쓰기 최빈값 기준(얕으면 1, 깊으면 3).
  절대값 문턱을 안 쓰는 이유는 판식마다 표제의 내려쓰기가 다르기 때문(천진담초 2자, 문집 頂格). 목차가 있는
  책은 목차 항목만 기본 선택(사용자 요청 — 날짜·형식 후보는 목차 없는 일기류용). 지정 프로바이더가 죽어
  있으면 목차 LLM은 쪽마다 되풀이하지 않고 한 번만 알린다.

- **깊이·역할 분리**(아래 《사용자 결정 1》, 같은 날 구현): 경계 항목에 `role`이 붙는다
  (`container`·`article`·`fragment`, null이면 깊이로 추정 — `boundaries.role_for_level`). `level`은 상한이
  없다(⇥로 얼마든지 들어간다). 제안은 `segmentation._assign_roles`가 깊이를 정한 **뒤** 따로 매긴다 —
  卷 표제·얕은 들여쓰기는 container, 깊은 들여쓰기는 fragment, 나머지는 article. 들여쓰기를 하나도 모르는
  문헌에서도 돌도록 깊이 추정과 다른 함수로 뗐다(들여쓰기가 없으면 그 함수가 먼저 돌아가 버린다).
  화면: 내용 트리 행의 ▣(묶음)··(조각) 표시와 「묶음/기사/조각」 돌려 바꾸기 단추, 제안 행의 역할 선택기 +
  깊이 숫자칸, ⇥ 상한 해제. 표점·현토·번역·주석·인용 편집기의 블록 이름도 깊이가 아니라 역할에서 온다.
  `PUT …/boundaries/{id}`에 `role`(셋 중 하나가 아니면 400). 규칙 패널은 해제·참고 텍스트를 앞에 두고
  표제 어휘·억제·글자수를 《고급 규칙》으로 접었다(사용자 결정 3).

- 사용자가 써 보고 지적한 둘(같은 날 저녁): ① **역할 전환이 느리다** — 저장(경계 파일 + git 커밋)과
  트리 다시 읽기가 합쳐 1.2초였다(경계 90 실측: PUT 0.9초 + 내용 0.3초). 역할은 단위의 끝도 중첩도
  바꾸지 않으므로 그 행만 다시 칠하고 저장은 뒤로 보낸다(실패하면 트리를 다시 읽어 되돌린다).
  연타는 마지막 값 하나로 합친다. 화면 반영 10밀리초 미만. 곁들여 PUT도 시작이 안 움직였으면 L2
  좌표를 다시 재지 않고, 이미 읽은 권 텍스트를 `_boundary_rows`에 물려준다(0.9 → 0.7초).
  ② **편성 탭에 옛 흐름이 남아 있다** — 「교정된 LayoutBlock (소스)」 목록과 「합치기」를 없앴다
  (`_renderSourceBlocks`·`_toggleBlockSelection`·`_mergeSelectedBlocks`). 「무엇을 고르면 단위가
  되는가」를 묻는 화면인데 단위는 이제 경계가 정한다. 자동 편성은 남긴다 — 고르기가 필요 없고,
  글 단위가 잘 안 보이는 문헌의 출발점이다.

### 사용자 결정 (2026-09-03 저녁)

1. **깊이와 역할을 뗀다.** 《조각은 원래 문단이었는데 3단이 기사인 책도 있다》는 모순은 숫자에 뜻을 붙인
   탓이다. 깊이(level)는 Workflowy처럼 제한 없는 중첩이고, 뜻은 역할(`role`: container 묶음 / article 기사 /
   fragment 조각)이 갖는다. 자동 트리는 목차 상위·얕은 들여쓰기 → container, 날짜·표제 → article, 깊은
   들여쓰기 → fragment로 놓고 사람이 행에서 바꾼다. role이 비면 깊이로 추정(옛 데이터 호환).
2. **내부 별명(`text_block`·`tb:UUID`)은 지운다 — D-093.** 별명이 남으면 《text_block이라 부르는데 실은 경계
   목록》이라는 두 겹 이름이 굳어 스파게티가 된다(사용자 우려). 역할 정리를 마친 직후, ① API·엔티티 이름을
   `unit`으로, ② 표점·현토·번역·주석·인용 쪽 파일과 태그의 `tb:UUID`·`block_id`를 스크립트로 한 번에(id는 그대로,
   접두어만), ③ 읽기 쪽만 한 판 동안 옛 접두어 허용, ④ 그다음 판에서 `text_block` 경로 삭제.
3. **규칙(표제 어휘·억제)은 없애지 않고 《고급》으로 접는다.** 천진담초의 정밀도 0.69 → 0.83이 네 단어 덕이고,
   목차 없는 일기·담초·사행록은 날짜 말고 기댈 신호가 이것뿐이다. 해제·참고 텍스트가 기본 입력이다.

### 쪼개기는 《기사 안》만 나눈다 (2026-09-03 저녁, 사용자 명시)

`entities/unit/split`이 새 경계를 **원본과 같은 층위**로 넣고 있었다. 그래서 쪼개기가 늘
《기사를 둘로 가르는》 일이 되었고, 화면 문구(「문단으로 나눕니다」)와 어긋났다. 사용자가
쓰다가 《기사 내부를 쪼개는 건지 별도 기사로 쪼개는 건지 구분이 없다》고 지적했다.

**결정**: 쪼개기는 **언제나 한 단 안쪽**(원본 level + 1, 역할 `fragment`)이다. 고르는 스위치를
두지 않는다 — 《별도 기사로 나누기》는 사이드바 「내용」의 《＋ 경계 넣기》에서만 한다.
한 가지 일이 두 곳에서 되면 어느 쪽을 쓴 것인지 헷갈리고, 결과(트리 모양)가 달라진다.

이 규칙 덕에 원본 기사는 **쪼개지지 않고 조각들을 품는다** — 기사에 붙은 번역·주석이
그대로 남는다. 화면은 가운데 모달로 띄우고(긴 본문을 패널 밑에서 다루기 어려웠다),
《이 기사 안을 문단으로 나눕니다 — 새 기사는 만들지 않습니다》라고 적는다.

### 남은 것

- ~~D-093 이름 마이그레이션(위 2).~~ → D-093에서 마쳤다(2026-09-03).
- ~~층위 1(卷) 경계를 자동으로 만드는 것.~~ → D-095에서 본문의 卷 표제를 직접 잡는다.
- ~~해제에서 LLM이 표제 어휘를 뽑는 것.~~ → D-095에서 해제 + 본문 표본으로 뽑는다.
- ~~경계 넣기 폼은 쪽·행·글자를 손으로 적는다.~~ → D-094에서 원본 이미지를 찍어 채우게 했다. 교정 텍스트에서 글자를 눌러 넣는 것도 D-095에서 됐다.

---

### 덧붙임(2026-09-11) — 역할(묶음/기사/조각)은 화면에서 물러났다

사용자: 「어차피 깊이를 숫자로 재니까 묶음/기사/조각 이 용어 없애도 되지 않을까」. 코드를 보니 맞았다 — 단위의
범위·끝·트리 모양은 전부 깊이가 정하고(같은 깊이 이상의 다음 경계가 끝), 역할이 동작을 바꾸는 곳은 「단위
손보기」의 《아래 단위를 품음》 경고 하나뿐이었다. 나머지(③의 「기사 2단」, 사이드바 역할 단추, 편집기의 《#12
기사 · 제목》, 쪼개기의 《조각》)는 이름표였다. 위 《사용자 결정 1》(깊이와 역할을 뗀다)은 《3단에 기사가 오는 책》을
위한 것이었지만, 그 뒤 그 뜻을 쓰는 기능이 생기지 않았으므로 사용자가 배워야 할 개념 하나만 남아 있었다.

- 화면: ③은 「2단」만, 행 옆 도구는 깊이만, 사이드바 역할 단추와 「경계 넣기」의 역할 칸 제거, 편집기 목록은
  《#12 · 제목》, 「단위 손보기」·쪼개기 창은 《단위 안을 한 단 깊게 나눕니다》, 「지금 경계」 요약은 《1단 1 · 2단 9》.
  행의 모양(1단 굵게·3단↑ 흐리게·머리표)은 깊이로만 정한다.
- 파일: `role` 칸은 지우지 않는다(스키마·옛 서고 호환). 화면이 값을 보내지 않으므로 서버가 깊이로 어림해
  채운다(`role_for_level`). 화면은 저장된 role을 읽지 않는다 — 옛 서고에서 사람이 정해 둔 역할이 있어도 깊이로만
  보인다. `PUT …/boundaries/{id}`의 role 변경 API는 남아 있되 화면에서 부르지 않는다.
- 잃는 것: 3단에 《글》이 오는 책에서 그것이 문단이 아님을 화면이 말해 주지 못한다. 시스템이 둘을 다르게 다루는
  데가 없으므로 기능 손실은 없다. 다시 필요해지면 role 칸이 그대로 있다.

## D-093: 내부 이름을 `unit`으로 — 《text_block이라 부르는데 실은 경계 목록》을 없앤다

**날짜**: 2026-09-03
**상태**: 확정 · 구현됨 (같은 날 — 엔티티 종류·API 경로·스키마·화면·시험·문서)

### 배경

D-092가 TextBlock 저장을 없애고 경계 목록을 단위의 정본으로 삼았지만, 조회 이름은 `text_block`으로
남겨 두었다. 사용자가 바로 지적했다 — 별명이 남으면 《text_block이라 부르는데 실은 경계 목록》이라는
두 겹 이름이 굳어 스파게티가 된다. 미루지 말자는 것이 D-092 《사용자 결정 2》였다.

### 착수 전에 확인한 것 — 계획의 절반은 할 일이 없었다

D-092가 세운 네 단계 중 ②(저장 파일의 `tb:UUID`를 스크립트로 일괄 치환)와 ③(읽기 쪽 옛 접두어
한 판 허용)은 **전제가 틀렸다.** 실제로 세어 보니:

- 파이썬 어디에도 `tb:`를 만들거나 자르는 코드가 **없다**(0곳).
- `tb:`는 편집기 JS 다섯(표점·현토·번역·주석·인용)이 드롭다운 `<option value>`에만 붙였다가
  fetch 직전에 떼어낸다(34곳 전부).
- 실제 서고(`고전서지서고`)에 `"block_id": "tb:` 는 **0건**. 저장된 값은 처음부터 맨 UUID다.

그래서 데이터 마이그레이션이 없고, 되돌릴 수 없는 변화도 없다.

### 결정

1. **엔티티 종류는 `unit`(단위)이다.** `ENTITY_TYPES`·`SCHEMA_FILES`의 키, 조회·생성·갱신의 분기,
   응답의 `entity_type`이 모두 `unit`.
2. **API 경로**: `POST …/entities/unit/{from-source,compose,split,reset}`. 경로 파라미터도 `unit_id`,
   요청 필드도 `original_unit_id`·`unit_ids`.
3. **화면 접두어는 `unit:`**. 드롭다운 값만 쓰는 접두어이고 저장되지 않는다(위 배경).
4. **스키마 파일 이름은 `unit.schema.json`**(옛 `text_block.schema.json`). `$id`·제목·설명도 함께.
5. **옛 이름을 받아 주는 자리는 한 곳뿐**이다 — `entity.LEGACY_ENTITY_TYPES = {"text_block": "unit"}`와
   `normalize_entity_type()`. 공개 함수 넷(create·get·update·list)이 첫 줄에서 부른다. **v1.4에서 지운다.**
   왜 한 곳인가: 별명이 여러 자리에 흩어지면 그것 자체가 사용자가 걱정한 스파게티다.

### 하지 않은 것 — 저장 파일의 `block_id`

표점·현토·번역·주석·인용 쪽 파일과 태그가 단위를 가리키는 필드 이름은 `block_id` 그대로 두었고,
표점·현토 파일 이름의 `_blk_` 조각도 그대로다. 이유:

- 필드 이름을 바꾸면 **저장 형식이 바뀐다.** 이미 표점·번역 작업을 한 서고에서 파일 이름이 어긋나면
  그 작업이 조용히 안 보이게 된다 — 자동 테스트가 못 잡는 자리다(maintenance §1).
- 지금 서고에는 해당 파일이 0건이라 당장 손해가 없지만, 다른 서고를 생각하면 마이그레이션과
  읽기 쪽 폴백이 필요하다. 이름 하나를 위해 되돌리기 어려운 변경을 붙일 이유가 없다.
- `block_id`는 《단위를 가리키는 id》라는 뜻이 문맥에서 분명하고(스키마 설명에 적었다), 지금 이름과
  모순되지 않는다. 정말 바꾸려면 옮기는 스크립트와 함께 별도 결정으로 한다 — `docs/backlog.md` B-003.

### 영향

- 되돌릴 수 없는 변화 **없음**. 저장 형식·파일 이름·id 어느 것도 바뀌지 않았다.
- 바깥에서 `…/entities/text_block`을 부르던 것이 있으면 목록·조회·갱신은 별명으로 계속 동작하고,
  `entities/text_block/split` 같은 **하위 경로는 동작하지 않는다**(경로 자체가 `unit`으로 바뀌었다).
- `src/ocr/**`의 `text_block` 25줄은 건드리지 않았다 — NDL OCR의 레이아웃 클래스 이름이고 이것과 무관하다.

---

## D-094: 원본 이미지에서 자리를 찍어 경계를 넣는다 — anchor_bbox의 역

**날짜**: 2026-09-03
**상태**: 확정 · 구현됨 (같은 날 — `position_at_point`, `…/pages/{n}/position-at`, 내용 트리의 《찍기》)

### 배경

D-092의 《경계 넣기》는 쪽·행·글자를 숫자로 묻는다. 그런데 고서는 이미지로 읽는다 — 확정본의
몇 번째 행인지를 사람이 세어야 하는 것은 도구가 할 일을 사람에게 미룬 것이다(사용자 제안,
`docs/backlog.md` B-002).

반대 방향은 이미 있었다. 내용 트리가 경계의 `anchor.bbox`를 《캔버스 폭 ÷ L2 `image_width`》로
환산해 시작 행에 점선을 그린다(D-090·D-092, `contents-tree.js`의 `anchor-overlay`). 필요한 것은
그 환산의 역 하나다.

### 결정

1. **역환산은 서버가 한다** — `segmentation.position_at_point(doc, part, page, x, y, image_width)`.
   L4 행 번호(빈 행 포함)와 L2 행(비어 있지 않은 행만)의 대응은 이미 `anchor_bbox`가 푸는
   문제다. 화면에서 다시 풀면 두 곳이 어긋난다. 행 수가 맞지 않으면 `None` — 틀린 자리를
   주는 것보다 안 주는 게 낫다(`anchor_bbox`와 같은 태도).
2. **화면 좌표를 그대로 받는다.** `image_width`에 캔버스 폭을 넘기면 서버가 L2 폭으로 환산한다.
   쪽 전체를 렌더하므로 가로·세로 비율이 같다. 배율 2.0을 하드코딩하지 않는다(D-087).
3. **찍은 점이 행 밖이면 가장 가까운 행**을 고르고 `inside: false`로 알린다. 세로쓰기는 열
   사이 여백이 넓어 《아무것도 안 됨》보다 낫고, 사람은 어느 행이 잡혔는지 미리 본다.
4. **찍자마자 넣지 않는다.** 글자 번호는 《행 길이 × 비율》의 추정이라(글자마다 좌표가 없다)
   협주·부기가 섞인 행에서 한두 자 어긋난다. 찍으면 폼의 쪽·행·글자를 채우고 그 자리의
   글자 여덟 자와 점선을 보여 주며, 넣기(＋)는 사람이 누른다.
5. 마우스를 받는 자리는 **앵커 캔버스**다. 이미 PDF 위에 꼭 맞게 겹쳐 있고 평소에는
   `pointer-events: none`이므로, 《찍기》를 켠 동안만 `auto`로 바꾸면 된다.

### 영향

- 새 라우트 하나(202). 저장 형식은 그대로.
- 한계: 글자 번호는 추정이다(위 4). 회전한 쪽은 다루지 않는다 — 점선 그리기와 같은 한계다.
- ~~다음: 교정 텍스트에서 글자를 눌러 넣는 것.~~ → D-095에서 했다(서버에 묻지 않고 바로 센다).

---

## D-095: 卷은 본문에서 직접, 표제 어휘는 해제·본문에서, 긴 해제는 골라서, 자리는 교정 텍스트에서도

**날짜**: 2026-09-03
**상태**: 확정 · 구현됨 (같은 날 — D-092 《남은 것》 셋을 한꺼번에)

### 1. 卷 표제를 본문에서 직접 잡는다

**문제**: 卷(묶음) 경계는 목차 대조로만 생겼다. 목차가 없는 문헌, 목차의 卷 항목이 본문 행과
유사도 0.6을 못 넘는 문헌에서는 트리에 묶음이 하나도 서지 않는다. 게다가 《목차가 있는 책은
목차 항목만 기본 선택》(D-092)이 들어오면서, 卷이 목차에 없으면 통째로 빠졌다.

**결정**: `segmentation.volume_head()` — 행이 **卷 이름으로 끝나면** 卷頭로 본다.
`卷之一`·`第一卷`·`卷一`·`附錄`·`續集`·`別集`·`補遺`·`外集`·`拾遺`, 그리고 서명이 앞에 붙은
`雲養集卷之一`. NDL 계열 엔진의 신자체(巻)는 정자로 맞춘 뒤 본다(`toc.kanji_norm`).

왜 《행 끝》인가: 卷頭는 짧은 한 행이고 卷 이름이 그 행을 끝맺는다. 본문 속의 卷은 말이 이어진다.
운양집 실측에서 이 구분이 「卷螺巾車」(제목 속 卷)·「弁諸卷首乎余曰序者所」(본문)·
「第一卷詩一百九十八首」(총목의 편수 꼬리)를 모두 걸렀다.

잡힌 행은 `kind="volume"`, 신뢰도 +0.75, 깊이 1, 역할 container. **《목차 항목만》 기본 선택에서도
살아남는다** — 화면(`_isTocProposal`)과 서버(`auto`의 `chosen`)가 같은 규칙을 쓴다.

**같은 卷 이름이 또 나오면 판심(版心)이다.** 고서는 판심에 卷 이름을 잎마다 되풀이해 적고 OCR이
그 열을 행으로 읽는다 — 운양집 실측에서 「卷之一」이 14·18·21·25쪽에 나왔다. 되풀이는 신뢰도를
0.6 깎고 `volume_repeat`로 표시해 문턱 아래로 내린다(卷 하나가 네 조각으로 갈리는 것을 막는다).
실측 결과: 卷 후보 8 → 승인 4(卷之一 14쪽·附錄 33쪽·卷之二 51쪽·목차 대응 1), 판심 되풀이 4는 탈락.

### 2. 표제 어휘를 해제·본문에서 뽑는다

**문제**: 표제 어휘(談草·筆談·口談)는 문헌마다 다르고 사람이 해제를 읽고 찾아 적었다.
천진담초의 정밀도 0.69 → 0.83이 그 네 단어에서 나왔다(D-092) — 값은 큰데 진입이 막혀 있었다.

**결정**: `segmentation.extract_title_words_llm()` + `POST …/segmentation-rules/suggest`.
해제(`reference_text`)와 **본문의 짧은 행 표본**(`sample_heading_lines` — 권 전체에서 고르게
예순 개)을 함께 보낸다. 해제만으로는 《이 책이 무엇으로 표제를 끝맺는가》가 드러나지 않는 일이 많다.

안전장치 둘:
- **표본에 실제로 있는 말만 받는다.** LLM이 그럴듯한 한자어를 지어내면 규칙이 오염되고,
  그 규칙으로 만든 경계는 누구도 되짚지 못한다. 억제 목록은 《표제처럼 보이는 행》이라 표본
  밖도 받는다.
- **저장하지 않는다.** 후보를 칩으로 보여 주고 누른 것만 규칙 칸에 붙는다. 지식은 데이터,
  판단은 사람의 것이다.

JSON 강제, 사고 끔(D-083). 실패는 예외가 아니라 `meta["error"]` — LLM이 없어도 손으로 적는 길이 남는다.

**실측 (2026-09-03, ollama `qwen3.5:cloud`, 표본 60행)**

| 문헌 | 표제 어휘 | 억제 후보 | 걸린 시간 |
|---|---|---|---|
| 천진담초 | `談草`·`談畧` | 판권 네 줄(「京城信紙物商会印行」·전화번호 등) | 4.6초 |
| 운양집 1책 | `集`·`歌`·`詠`·`賦` | 판심·총목 줄(「卷之一」·「第十四卷」 등) | 3.6초 |

천진담초는 사람이 찾아 적었던 네 단어(談草·筆談·口談·談略) 가운데 표본에 든 것을 그대로 집었다
(`談畧`은 `談略`의 NDL 자형). 판권 줄을 억제 후보로 올린 것은 사람이 놓치던 자리다 — 표제처럼
짧고 頂格이라 형식 신호로는 표제로 보인다. 문집(운양집)은 장르 표지(集·歌·詠·賦)를 골랐는데
`集` 하나만으로는 너무 넓어, 여기서도 넣을지는 사람이 정한다는 설계가 맞다.

### 3. 긴 해제는 앞을 자르지 말고 《쓸모 있는 데》를 고른다

**문제**(사용자 지적, 같은 날): 해제가 아주 길 수 있다. 한국고전종합DB의 운양집 해제
(`ITKC_BT_0650A`)를 실측하니 **23,894자·94문단**이었다. 저장 상한은 8,000자, 프롬프트에
넣는 것은 앞 4,000자였다.

그런데 한국문집총간류 해제는 **《저자 생애 → 교유 → 간행과 권별 내용》** 순으로 쓰인다.
운양집 해제에서 「3. 《운양집》의 간행과 그 권별 내용」은 **40번째 문단(43% 지점)**에서
시작한다. 앞 4,000자는 17문단까지이므로 「권1에는…」부터 「권15에는…」까지가 **하나도**
들어가지 않았다 — 정확히 쓸모 있는 데만 버리고 있었다.

**결정**: `toc.reference_excerpt(text, limit)`.
- 저장은 통째로 한다(스키마 상한 8,000 → 100,000자). 자르는 것은 프롬프트에 넣을 때뿐이다.
- 고르는 법: ① 머리 몇 문단(서명·저자 — 문헌을 가리키는 데)은 늘 남긴다. ② 나머지는
  《권 번호가 보이는가》(+3), 《목차·편차·간행·수록·부록·속집 같은 말이 있는가》(말마다 +2)로
  점수를 매겨 높은 것부터 넣는다. ③ 넣는 순서는 **원문 순서**다 — 권1·권2… 서술은 순서
  자체가 정보다. ④ 건너뛴 자리는 「…(중략)…」으로 표시해 LLM이 빠진 데가 있음을 알게 한다.
- 목차 감지(D-089)와 표제 어휘 뽑기가 같은 함수를 쓴다. 프롬프트 몫은 4,000 → 8,000자.

**실측**: 운양집 해제 23,894자 → 8,099자로 간추렸고, 「권N」 언급 26개 중 **20개(권1~권15)가
남았다.** 옛 방식은 0개였다.

끝까지 흘려 본 것(ollama `qwen3.5:cloud`, 4.3초): 모델이 근거로 「해제에 명시된 소제목들
(격경집, 습유만음, 면양행음집, 동둔고 등)」을 들었다. 이 이름들은 해제의 **권별 서술에만**
나오는 것이므로(43% 지점 이후), 간추리기가 실제로 그 대목을 넘겼음을 보여 준다.

### 4. 교정 텍스트에서도 자리를 찍는다

D-094가 원본 이미지를 찍게 했다. 교정 텍스트(오른쪽 패널)는 좌표를 행으로 옮길 필요가 없으므로
**서버에 묻지 않는다** — 글자의 `data-idx`에서 행·글자를 바로 센다.

한 가지 어긋남을 보정한다: `data-idx`는 교정 **전** 텍스트의 번호이고 확정본(L4)은 교정을 적용한
것이다. 같은 행에서 앞선 교정의 길이 차이를 더한다. 미리보기는 교정을 적용한 글자로 보여 준다.

《찍기》가 켜져 있는 동안만 이 경로가 산다 — 꺼져 있으면 글자를 누르면 교정 대화상자가 열린다(그대로).

### 영향

- 라우트 하나 더(203). 저장 형식은 그대로(해제 상한만 8,000 → 100,000자).
- 한계 셋:
  - 卷 감지는 《행 끝》 규칙이므로 卷 이름이 행 가운데 오는 판식은 못 잡는다. 그런 문헌은
    목차 대조나 손으로 넣는 길이 남는다.
  - 숫자가 없는 이름(附錄·續集·別集…)은 판심 조각을 처음 만났을 때 걸러낼 근거가 없다.
    운양집 33쪽의 「附錄」이 그 예다 — 승인되지만 사람이 체크를 빼면 된다.
  - D-089의 목차 대조가 짧은 본문 행에 잘못 붙는 것은 그대로다(「第八卷」 ↔ 「第八」, 유사도 0.6).
    이것은 卷 감지가 아니라 대조의 문턱 문제이므로 여기서 손대지 않았다.

---

## D-096: 단위는 「내용」 트리에서 고른다 — 편집기의 블록 드롭다운을 없앤다

**날짜**: 2026-09-04
**상태**: 확정 · 구현됨 (표점·현토·번역·주석·인용 다섯)

### 배경

해석 편집기 다섯은 저마다 《블록 선택》 드롭다운을 가졌다. 사용자가 쓰다가 《표점 탭 이후로
묶음 선택이 제대로 작동하지 않는다》고 했고, 이어서 《드롭다운도 번거로우니 없애고 왼쪽
사이드바 트리에서 고르면 저절로 그 기사를 표점·현토·번역·주석하게 하자》고 했다.

드롭다운이 어긋난 까닭 둘:

1. **쪽으로 걸렀다.** `entities/unit?page=N`으로 지금 쪽에 걸친 단위만 담았다. 그런데 단위는
   여러 쪽에 걸치고(D-092 — 끝은 다음 경계가 정한다), 쪽을 넘기면 목록이 통째로 바뀐다.
   묶음처럼 수십 쪽에 걸친 단위는 어느 쪽에서 보느냐에 따라 있다 없다 했다.
2. **첫 번째를 저절로 골랐다.** 목록이 바뀔 때마다 《#1》이 선택되어, 사람이 고른 것이 조용히
   다른 것으로 바뀌었다. 어느 대목인지 모른 채 표점이 찍힐 수 있는 자리다.

### 결정

1. **고르는 자리는 사이드바 「내용」 트리 하나다.** 트리 행을 누르면 그 단위가 《지금 단위》가
   되고, 편집기 다섯이 따라간다. 트리는 전체 구조를 보며 고르는 자리이고, 「#3 기사 …」라는
   이름만 늘어놓은 드롭다운보다 어느 대목인지 알기 쉽다.
2. **알림은 DOM 이벤트(`unit-selected`)로 보낸다.** 편집기 다섯이 서로를 모르고, 파일을 읽는
   순서에도 매이지 않는다.
3. **`<select>`는 감춰서 남긴다.** 편집기마다 이미 《고르면 불러온다》는 길이 있고, 저장·되돌리기가
   그 위에 얹혀 있다. 그 길을 그대로 쓰면 다섯 곳을 새로 짤 필요가 없다. 트리가 값을 넣고
   `change`를 흘려 보낸다. 화면에는 《지금 단위》 이름표만 보인다.
4. **목록은 권 전체를 담는다**(쪽으로 거르지 않는다). 트리에서 고른 단위가 지금 쪽에 없을 수
   있기 때문이다 — 고르면 그 단위의 첫 쪽으로 함께 이동한다.
5. **저절로 고르지 않는다.** 아무것도 고르지 않았으면 이름표가 《사이드바 「내용」에서 기사를
   고르세요》라고 말한다.

### 해석 저장소는 자기 문헌의 경계만 받는다 (2026-09-04)

**사고**: 운양집의 해석 저장소 안에 천진담초의 경계 파일(42개)이 들어가 있었다. 화면에서
문헌을 바꿔도 앞 문헌의 해석 저장소가 그대로 붙어 있었고(같은 날 《자동 연동》으로 고침),
그 상태로 적용하자 엉뚱한 저장소에 쓰였다.

**결정**: 경계를 쓰는 길(`segmentation/apply`·`segmentation/auto`·`POST …/boundaries`)은
`dependency.json`의 `source.document_id`와 요청의 `document_id`가 다르면 **400**으로 거절한다
(`_wrong_document`). 저장소는 《어느 문헌의 해석인가》를 이미 알고 있었는데 보지 않고 있었다.
화면이 또 어긋나도 데이터는 갈리지 않는다. `dependency.json`이 없는 옛 저장소는 막지 않는다 —
막을 근거가 없다.

### 역할 추정값은 파일에 적지 않는다 (2026-09-04, 사용자 물음에서)

옛 경계는 `role`이 비어 있고 읽을 때 깊이로 어림한다(`role_for_level`). 이것을 한 번 훑어
파일에 적어 둘까 물었다가 **철회했다.** 비어 있다는 것은 《모른다》가 아니라 《아직 아무도 정하지
않았다》는 정보다. 적어 넣으면 기계가 어림한 값이 사람이 정한 값처럼 굳고, 나중에 추정 규칙이
좋아져도 옛 데이터가 따라오지 않는다. 본문을 저장하지 않고 L4에서 잘라 오는 것과 같은 태도다.

대신 둘을 한다: ① 새로 만드는 모든 길이 실제 값을 적는다(자동 편성이 `role`을 안 넘기고
있었다 — `article`로 고쳤다) ② 어림한 값은 화면에서 흐리게·「(추정)」으로 보여 준다
(`role_estimated`). 역할 단추를 한 번 누르면 그때 실제 값이 저장되므로 표시가 저절로 사라진다.

### 편성 탭은 《지금 경계》부터 보여 준다 (2026-09-04, 사용자 지적)

편성 탭을 열면 「경계 제안」을 누르기 전까지 화면이 비어 있었다. 저장된 경계는 사이드바
「내용」에만 있었으므로 **양쪽이 어긋나 보이고**, 「매번 새로 제안해서 적용해야 하나」로
읽혔다. 실제로는 제안이 판단 자료일 뿐이고(D-088 — 저장하지 않는다) 적용한 경계는 이미
남아 있다. 화면이 그 사실을 말하지 않은 것이 문제였다.

**결정**: 편성 탭의 기본 화면은 《지금 경계》다 — 저장된 경계를 제목·역할·깊이·쪽으로 죽 세우고,
머리에 「44개 — 묶음 1 · 기사 42 · 조각 1」을 적는다. 「경계 제안」을 누르면 그 자리를 제안
목록에 내주고, 닫으면 돌아온다.

**양쪽은 같은 것을 가리킨다.** 여기서 행을 누르면 사이드바 「내용」의 같은 행을 누른 것과
똑같이 동작하고(같은 단위가 골라지고 그 쪽으로 간다), 사이드바에서 고르면 이쪽 표시도 따라온다.
《어긋나 보인다》는 느낌 자체를 없애는 것이 이 변경의 요점이다.

### 곁들여 고친 것 — 편집기가 기사 첫 쪽만 보여 주던 문제 (2026-09-04)

같은 날 사용자가 《기사 전체가 아니라 첫 페이지만 뜬다》, 《쪽 중간에 기사가 나뉘는 것이
반영되지 않는다》고 했다. 편집기 다섯이 단위의 `source_refs`를 받아 **쪽마다 교정 텍스트를
다시 받아 이어 붙이고** 있었는데, 그 코드가 두 곳에서 어긋났다:

- `if (texts.length === 0)`으로만 담아 **첫 쪽 하나만** 들어갔다. `layout_block_id`로 블록을
  집는 앞 갈래가 v1.3부터 언제나 실패하기 때문이다(단위는 LayoutBlock을 기억하지 않는다).
- `char_range`를 보지 않아 **쪽 중간에서 시작·끝나는 경계가 무시**되고 쪽 전체가 들어갔다.

**고친 방법은 그 코드를 지우는 것이다.** v1.3부터 단위는 본문을 저장하지 않고 읽을 때 L4에서
잘라 온다(D-092). 서버가 준 `original_text`가 이미 《지금 교정본》이고 글자 단위 경계도 반영돼
있다. 화면이 다시 이어 붙일 이유가 없었다 — 옛 주석(《original_text는 편성 시점 스냅샷》)이
D-092 이전의 사실을 붙들고 있어 남아 있던 코드다.

실측(천진담초): 「是月三十日督著談草」(14~22쪽, 176자째 시작) 424자 → **1,670자**.
「辛巳十一月二十八日…」(11쪽 22자째 시작) 825자, 묶음 「天津談草」(11~62쪽) 11,424자 모두 맞다.

### 영향

- 편성이 안 된 문헌에서 LayoutBlock 폴백 드롭다운도 함께 사라진다. v1.3부터 단위가 정본이므로
  (D-092) 먼저 경계를 놓는 것이 맞는 길이다.
- 목록을 권 전체로 담으므로 요청이 쪽마다 하나에서 한 번으로 줄었다.
- 한계: 단위가 아주 많은 권에서는 감춘 select에 옵션이 그만큼 들어간다(천진담초 43개, 운양집 90개).
  화면에 그리지 않으므로 눈에 띄는 비용은 아니다.

---

## D-097: 편성은 원본 저장소의 것이다 — 문헌 하나를 고르면 편성까지, 해석은 그 다음부터

**날짜**: 2026-09-04
**상태**: 채택
**관련**: D-092(경계 목록이 단위의 정본), D-093(이름을 unit으로), D-085(내용 트리),
core-schema-v1.3

### 문제

사용자 지적(2026-09-04): 「편성 단계부터 해석 저장소를 쓰니까 **이름과 실제가 괴리**된다.
편성까지는 원문 단계인데. 매번 해석 저장소를 선택하는 것도 번거롭다 — 처음에 문헌만 하나
고르면 쭉 그대로 연동되는 방식이어야 한다.」

v1.3.0까지의 모습:

- 경계 목록은 `interpretations/{id}/core_entities/boundaries/{doc}__{part}.json`
- API는 `/api/interpretations/{id}/segmentation/…`·`/api/interpretations/{id}/boundaries…`
- 그래서 화면은 문헌을 고른 **뒤 해석 저장소를 또 골라야** 편성 탭이 열렸고,
  한 문헌에 해석 저장소가 둘이면 **같은 편성을 두 번** 해야 했다

편성이 하는 일은 「이 원문이 어디서 글이 바뀌는가」를 정하는 것이다. 그것은 원문에 대한
판단이지 해석이 아니다. 표점·현토·번역·주석이라야 해석이다.

### 결정

**편성은 원본 저장소(문헌)의 것으로 옮긴다.** 편성을 연결고리로 삼아 표점 탭부터 해석
저장소가 담당한다(사용자 표현 그대로).

| 무엇 | 어디로 |
|---|---|
| 경계 파일 | `documents/{doc_id}/boundaries/{part_id}.json` |
| 커밋 | 그 **문헌** 저장소 (`core.boundaries.git_commit_boundaries`) |
| API | `/api/documents/{doc_id}/boundaries…`·`/segmentation/…`·`/composition/…` |
| 라우터 | `src/app/routers/composition.py` (새 모듈, 11 라우트) |

**왜 `L4_text/` 안이 아니라 문헌 루트인가**: 경계는 L4의 일부가 아니라 L4 《위》의 구조
판단이다. L4 안에 두면 재OCR·교정 되돌리기·쪽 백업(D-065)의 사정권에 들어가
「텍스트를 다시 뽑았더니 편성이 사라졌다」가 일어난다.

**원본이 바뀌면 해석이 흔들리지 않는가** — 사용자 답: 그것이 의도한 설계다.
「원본이 고쳐지면 그 뒤의 해석도 모두 연동되어 고치도록 해야 하는 게 맞다. 그래서 내가
GitHub의 fork/upstream을 예로 든 것이다. 애초에 커밋 그래프가 있는 이유가, 원본이 바뀌었는데
이전 버전의 원본을 참조하는 경우를 보존하고 보여 주기 위해서였다.」
해석 저장소는 `dependency.json`의 `base_commit`으로 「어느 편성을 보고 해석했는가」를 가리키고,
경계마다 `l4_commit`·`anchor_text`로 재대조한다(D-092 결정 4). 그 장치가 이미 있다.

**원본 하나에 해석 저장소 여럿이면 편성을 공유한다** (사용자 확인). 저장소마다 다른 편성이
필요하다면 그것은 원본이 갈린 것이므로 문헌을 갈라야 한다.

### 마이그레이션 — 열 때 한 번, 자동

`core.boundaries.move_boundaries_to_document()`가 저장소를 열 때(`entity._ensure_boundaries`)
한 번 돈다. D-092의 `blocks/` → 경계 목록 마이그레이션과 같은 방식이다.

- 해석 저장소의 `core_entities/boundaries/*.json` → 그 문헌의 `boundaries/{part}.json`
- 옛 폴더는 **지우지 않고** `core_entities/boundaries_migrated_v2/`로 이름만 바꾼다
- 문헌에 이미 경계 파일이 있으면 **덮어쓰지 않는다** — 먼저 옮겨진 것이 그 문헌의 편성이다
  (한 문헌에 해석 저장소가 여럿일 때 나중에 열린 쪽이 먼저 것을 지우면 안 된다)
- **남의 문헌 파일은 옮기지 않는다.** 화면 버그로 섞여 들어간 것을 그 문헌의 편성으로
  삼으면 안 된다(실측 2026-09-04 — 운양집 저장소에 천진담초 경계 42개가 들어가 있었다)
- 문헌·해석 양쪽에 커밋을 남긴다

### 남의 문헌에 쓰는 것을 막는 자리를 옮겼다

편성 API는 이제 경로가 문헌이므로 「남의 문헌을 가리킬」 방법 자체가 없다. 대신 해석 저장소를
통해 단위를 만드는 길(`entities/unit/from-source`·`compose`)은 여전히 `source_refs`의 문헌을
믿는다 — 검사를 라우터에서 `core.entity._create_boundary_from_unit`으로 옮겨,
`dependency.json`이 말하는 문헌과 다르면 거절한다.

### Work는 어떻게 되는가

Work(저작)는 해석 저장소의 엔티티다. 편성이 문헌으로 내려왔으므로 경계의 `work_id`는
**있어도 되고 없어도 되는** 값이 되었다.

- 옛 서고: 경계마다 이미 값이 있고, 새 경계는 그 권(없으면 그 문헌)이 쓰던 값을 이어 쓴다.
  트리 묶음이 그대로 보인다.
- 새 문헌: `null`이 되고 「내용」 트리에서 《(Work 미배정)》으로 묶인다. 편성 자체는 영향 없다.

~~경계에서 `work_id`를 아주 걷어내고 트리를 문헌 > 권 > 단위로 바꾸는 것은 별도 결정으로 남긴다
(백로그).~~ → 같은 날 D-098에서 했다.

### 옛 API 경로는 남기지 않았다

계획 단계에서는 「옛 경로를 한 판 별명으로」 두려 했으나, 별명을 두려면 `interp_id → doc_id`
해석이 다시 필요해 D-097이 없애려는 결합이 그대로 남는다. 유일한 사용처가 이 저장소의 화면이고
같은 커밋에서 함께 고치므로 옛 경로는 지웠다. **브라우저를 새로 고쳐야 한다**(옛 JS가 캐시에
남아 있으면 404).

### 영향

- 편성 탭·「내용」 트리가 해석 저장소 없이 동작한다. 문헌·권만 고르면 된다.
- 경계를 고친 이력이 **문헌 저장소**에 남는다. 옮기기 전에는 해석 저장소에 커밋했는데,
  파일이 그쪽에 없어졌으므로 그대로 두었다면 편성을 고쳐도 이력이 남지 않았을 것이다.
- 해석 저장소를 지워도 편성은 남는다. 반대로 문헌을 지우면 편성도 함께 간다 — 맞는 방향이다.

---

## D-098: 내용 트리는 「문헌 > 권 > 단위」 — 경계에서 Work를 뗀다 (옛 백로그 B-004, 지워짐)

**날짜**: 2026-09-04
**상태**: 채택 (사용자 승인: 「트리를 문헌>권>단위 OK(문헌마다 다르겠지만)」)
**관련**: D-097(편성은 원본 저장소의 것), D-092(경계 목록), D-085(내용 트리)

### 문제

D-097이 편성을 문헌으로 옮긴 뒤에도 경계 항목에는 `work_id` 칸이 남아 있었고, 사이드바
「내용」 트리는 그것으로 묶었다. **문헌의 데이터가 해석 저장소의 엔티티를 가리키는** 어긋난
참조다 — 한 문헌에 해석 저장소가 여럿이면 그중 하나의 Work만 가리키고, 새 문헌은 가리킬
것이 아예 없어 「(Work 미배정)」이라는 뜻 없는 묶음이 생겼다.

### 결정

| 무엇 | 전 | 후 |
|---|---|---|
| 트리 | Work > 단위 | **문헌 > 권 > 단위** |
| 경계의 `work_id` | 저장했다 | **없앤다.** 읽을 때 조용히 버린다 |
| 단위의 차례 | Work마다 0부터 | **권마다 0부터** |
| API | `GET /api/interpretations/{id}/contents` | **`GET /api/documents/{doc}/contents`** |

응답도 바뀐다: `{works, unassigned, total_blocks}` → `{document_id, title, parts:
[{part_id, title, unit_count, units}], total_units}`.

**저작이 여럿인 문집은 어떻게 되는가**: 층위 1의 《묶음(container)》 경계가 그 일을 한다.
D-092가 깊이에 제한을 두지 않았으므로 集 > 卷 > 기사 > 협주가 그대로 트리의 층위다.
Work로 묶던 것보다 문헌의 실제 짜임에 가깝다 — Work는 《몇 번째 해석이 이것을 무슨 저작으로
보는가》이지 원문의 구조가 아니다.

~~**Work 엔티티 자체는 남긴다.**~~ → 같은 날 D-099에서 없앴다. (그때의 판단: 만들기·목록·자동 생성 API는 그대로다. 다만 단위가 그것을
가리키지 않으므로 지금은 아무것도 참조하지 않는다 — 무엇에 쓸지(관계의 범위, 서지 연결)는
따로 정한다. 쪽 엔티티 목록(`entities/page/{n}`)의 `works`는 빈 목록이 된다.)

### 마이그레이션 — 읽을 때 버린다

경계 스키마는 `additionalProperties: false`라 `work_id`가 남아 있으면 다음 저장에서 반드시
걸린다. 그래서 따로 도는 마이그레이션을 두지 않고 `load_doc_boundaries`가 읽을 때
`work_id`를 버린다 — 다음 저장 때 파일에서 사라진다. 잃는 것은 없다(Work는 해석 저장소에
그대로 있고, 트리는 더 이상 그것으로 묶지 않는다).

### 곁들여 고친 것 — 빨간 네모가 자동 맞춤을 따라가지 않던 문제

사용자 지적: 「영역 크기 조절할 때마다 pdf도 자동 맞춤이 되는데 빨간 네모 선택 영역이 그
자동맞춤을 못 따라가네.」

시작 행 점선(D-090)은 PDF 캔버스 위에 겹친 `#anchor-overlay` 캔버스에 그린다. 그 캔버스는
**단위를 고를 때 한 번** PDF 캔버스에 맞춰 두고 끝이었다. 패널을 접거나 펴면 `_autoFit()`이
다시 돌아 PDF가 새 크기로 그려지는데(실측: 816px → 1238px) 점선 캔버스는 816px 그대로여서
네모가 옛 자리에 작게 남았다.

고친 방법 둘: ① `_renderPage()` 끝에서 점선도 다시 그린다(줌·맞춤·쪽 이동·회전) ②
`ResizeObserver`로 PDF 캔버스 크기 변화를 지켜본다 — 크기가 바뀌는 길이 여럿이라 원인마다
손대는 대신 《바뀌면 다시 그린다》로 잡았다.

---

## D-099: Work 엔티티를 없앤다 — 자리가 틀린 껍데기였다

**날짜**: 2026-09-04
**상태**: 채택 (사용자 질문 「지금 work 엔티티가 빈 채로 여기저기 떠돌아다니고 있는 거네?
없애는 게 더 깔끔하고 나으려나?」 → 없애기로)
**관련**: D-097(편성은 원본 저장소의 것), D-098(트리를 문헌 > 권 > 단위로)

### 무엇이 남아 있었나 (실측 2026-09-04)

- 서고의 Work는 **문헌마다 1개, 자동 생성된 것**뿐. 내용은 `title`(문헌 제목 그대로)·
  `status: draft`이고 `author`·`period`는 `null` — 문헌 manifest·`bibliography.json`이
  이미 가진 것의 사본이다.
- D-098 뒤로 Work를 가리키는 것은 **`Concept.scope_work` 하나**뿐이고, 서고의 Concept은 0건.
- 엔티티 탭의 「단위 만들기」 폼에는 아직 **「소속 Work」 드롭다운 + 「Work 자동 생성」 단추**가
  있었다. 눌리고 값도 보내지는데 서버가 무시했다 — 사용자가 무언가 했다고 믿게 만드는 죽은 UI다.
- 스냅샷의 `"work"` 절은 이름만 같고 다른 것이다(두 manifest에서 모은 메타데이터). 의존 아님.

### 왜 없애는가 — 비어서가 아니라 자리가 틀려서

Work의 유일하게 그럴듯한 미래 용도는 **이본 대조**(같은 작품의 여러 판본을 잇기)인데,
그러려면 Work는 문헌들 **위**(서고 수준)에 있어야 한다. 지금 구조는 해석 저장소 **안**에
하나씩이라, 이본 대조를 만들 때 어차피 다시 설계해야 한다. 그때 필요한 필드를 알고 새로
세우는 편이 낫고, 그 사이에 빈 껍데기가 화면에서 거짓말을 하지 않는다.

### 결정

| 무엇 | 어떻게 |
|---|---|
| 엔티티 유형 | `ENTITY_TYPES`·`SCHEMA_FILES`에서 `work` 제거 |
| 스키마 | `schemas/core/work.schema.json` 삭제 (코어 7 → 6, 전체 20 → 19) |
| 라우트 | `POST …/entities/work/auto-create` 삭제 (202개로) |
| 화면 | 엔티티 탭의 Work 유형·만들기 폼, 단위 폼의 Work 드롭다운·자동 생성 단추 삭제 |
| `Concept.scope_work` | **`scope_document`로 옮김** — 지금 문맥에서 「작품」에 해당하는 것은 문헌이다. Concept이 0건이라 무손실 |
| 쪽 엔티티 목록 | 응답에서 `works` 칸 삭제 |
| 옛 데이터 | 저장소를 열 때 `core_entities/works/` → **`works_removed_v1/`** 로 이름만 바꾸고 커밋. 지우지 않는다 |
| `unit.schema.json`의 `work_id` | **빠뜨렸다가 2026-09-07에 걷어냈다.** required·properties에 남아 있었는데 사흘간 아무것도 빨간불을 켜지 않았다 — 단위는 v1.3부터 파일이 아니라 읽기 보기라(D-092) 어떤 저장 경로도 이 스키마로 검증하지 않고, D-101의 「검증 결과」 패널도 파일만 잰다. 옛 서고에는 영향이 없다(옛 `text_block` 파일은 열 때 경계로 옮기며 `work_id`를 버린다). 재발 방지: `tests/test_boundaries.py::TestWorkIsGone`이 ① 없앤 엔티티를 가리키는 `<이름>_id`·`scope_<이름>`이 코어 스키마에 남지 않는지 ② 실제 읽기 보기가 `unit.schema.json`에 맞는지 검사한다 |

### 되돌리려면

해석 저장소는 Git이다. `works_removed_v1/`에 제목·저자가 그대로 있으므로, 이본 대조를
설계할 때 참고할 수 있다. 다만 그때의 Work는 서고 수준의 다른 물건이 될 것이다.

### 곁들여 — 스냅샷의 `work` 절을 `source_info`로

JSON 스냅샷(`core/snapshot.py`)의 최상위 `"work"` 절은 **엔티티가 아니라** 「이 스냅샷이
어느 문헌·해석의 것인가」를 담은 머리말이다(document_id·title·parts·bibliography·
interpretation_id·interpreter). 엔티티 Work를 없앤 뒤로는 이름만 같은 다른 것이 남아
더 헷갈리므로 **`source_info`로 바꿨다**.

- 마침 문서·스키마(platform-v7 §11.2, `exchange.schema.json`)가 같은 뜻으로 이미
  `source_info`를 쓰고 있었다 — 이름을 바꾸는 편이 문서에 **가까워지는** 쪽이다.
- 쓰기는 새 이름만, **읽기는 두 이름을 다 받는다**(`snapshot.source_info(data)`).
  이미 내보낸 스냅샷이 가져오기에서 깨지면 안 된다.

이 과정에서 **교환 형식이 두 벌**임을 발견했다 — `exchange.schema.json`은 파이썬 어디서도
참조하지 않고 모양도 구현과 다르다. 검증에 쓰이지 않으므로 깨진 스냅샷을 막지 못한다.
정리는 백로그 B-005(→ D-100에서 했다. 번호는 그 뒤 다른 항목에 다시 쓰였다).

---

## D-100: 교환 형식의 정본은 스키마 하나 — 문서·구현·검증이 갈라지지 않게 (옛 백로그 B-005, 지워짐)

**날짜**: 2026-09-04
**상태**: 채택 (사용자 지시: 「서로 불일치하지 않게 하나로 통일 정리하는 것이 여러모로
나을 것 같아. 나중에 하려면 더 골치아프잖아. 일종의 one single source of truth 같은 거지.」)
**관련**: D-099(Work 삭제 — 스냅샷의 `work` 절 이름 바꾸다 발견)

### 문제 — 교환 형식이 두 벌이었다

| | 문서·스키마 (`exchange.schema.json`, platform-v7 §11.2) | 구현 (`core/snapshot.py`) |
|---|---|---|
| 머리말 | `export_info` + `source_info` | `export_timestamp` + `platform_version` + `work` |
| 본문 | `parts` + `pages` + `corrected_text` + `corrections` | `original` + `interpretation` |
| 덤 | 없음 | `variant_characters` + `annotation_types` |

게다가 **그 스키마를 파이썬 어디서도 읽지 않았다.** 그래서 둘이 다르다는 사실이 드러나지
않았고, 검증은 `snapshot_validator.py`에 손으로 적은 규칙 넷뿐이었다 — 모르는 칸이 들어가도,
필수 칸이 빠져도 통과했다. 문서를 믿고 만든 외부 도구는 가져오기가 되지 않았을 것이다.

### 결정 — 구현을 정본으로 삼고, 그 모양을 스키마에 적고, 검증이 그것을 쓴다

**정본은 `schemas/exchange.schema.json` 하나다.** 세 갈래가 모두 그것을 향한다:

1. **스키마를 구현에 맞춰 다시 썼다.** 실제로 도는 것이 구현이고, 이미 내보낸 스냅샷이
   바깥에 있을 수 있으므로 형식을 바꾸는 쪽이 아니라 적는 쪽을 고쳤다. `schema_version`은
   1.0 그대로다 — 형식이 바뀐 것이 아니라 《적힌 것》이 실제와 맞춰진 것이다.
2. **검증기가 그 스키마를 쓴다.** `validate_snapshot()`이 jsonschema로 구조를 보고,
   기계 문구를 사람 말로 옮겨 errors에 담는다. 스키마가 말할 수 없는 것 — L5~L7의
   `block_id`가 L3에 있는가, 주석 `type`이 정의돼 있는가 — 만 손 규칙으로 남겼다.
3. **시험이 「내보낸 것이 스키마를 통과하는가」를 고정한다**(`tests/test_snapshot.py`).
   구현을 바꾸고 스키마를 안 고치면 그 자리에서 빨간불이 된다 — 이것이 두 벌로 갈라지는 것을
   막는 장치다. 문서(platform-v7 §11.2)는 이제 스키마의 요약이라고 스스로 밝힌다.

### 옛 이름은 스키마에 넣지 않는다

v1.3 이전 스냅샷은 머리말이 `work`다(D-099). 스키마에 두 이름을 다 넣으면 **정본이 둘이 된다** —
대신 `normalize_snapshot()`이 검증·가져오기 **전에** 지금 이름으로 옮긴다. 옛 파일은 그대로
가져와지고, 스키마는 한 가지만 안다.

### 확인

`build_snapshot()` 결과가 스키마를 위반 0으로 통과한다(실측). 모르는 칸을 하나 넣으면
검증이 그것을 짚는다. 옛 이름 스냅샷도 검증 통과·가져오기 성공.

### 곁들여 — 물린 폴더는 담지 않는다

실서고 스냅샷을 실제로 떠 보니 `core_entities`가 `blocks_migrated_v1`·
`boundaries_migrated_v2`·`works_removed_v1` **셋뿐**이었다(실측 2026-09-04). 마이그레이션이
「되돌릴 수 있게」 남긴 흔적을 엔티티로 착각해 담고 있었고, 가져오면 남의 서고에 죽은 폴더가
되살아났다. 스냅샷에서 뺐다 — 천진담초 0.30MB → 0.24MB, `core_entities`는 비게 되었다
(그 저장소에 살아 있는 엔티티가 실제로 없다).

### 층 안쪽도 `$ref`로 물렸다 (사용자 확인: 「그거 그렇게 놔둬도 문제없는 거 확실해?」)

처음에는 층 안쪽(L3 쪽·교정 기록·서지·dependency·코어 엔티티)을 `additionalProperties: true`로
열어 두었다. **열어 둘 이유가 없었다** — 그것들은 이미 각자 스키마가 있으므로 다시 베끼는 대신
`$ref`로 물면 정본이 갈라지지 않는다. `$id`가 파일 이름뿐이라 기본 해석기로는 못 찾으므로
`schemas/` 아래를 훑어 레지스트리를 만들어 넘긴다(`snapshot.exchange_validator()`).

물린 것: `layout_page` · `corrections` · `bibliography` · `dependency` · 코어 엔티티
(`tag`·`concept`·`agent`·`relation`; 모르는 폴더는 통과 — 옛 서고·실험).

**L5~L7만 `$ref`를 걸지 않았다.** 내보내기가 항목마다 `_source_path` 도장을 찍는데
`interp/*.schema.json`이 `additionalProperties: false`라 그것을 거부한다. 도장을 없애려면
형식을 바꿔야 하고, 페이지 스키마에 도장을 허용하면 그 스키마가 두 문맥을 기술하게 된다.
대신 **검증이 두 자리에 있다**: ① 파일은 저장할 때 이미 그 스키마로 검증된다
(`core/punctuation.py`·`hyeonto.py`·`translation.py`·`annotation.py`가 `validate()`를 부른다)
② 시험이 「스냅샷 항목에서 도장을 뗀 것이 제 스키마를 지키는가」를 본다. 검증이 빠진 것이
아니라 자리가 나뉜 것이고, 스키마 설명에 그 사실을 적어 두었다.

**물리자마자 드러난 것**: 시험 픽스처가 만들던 L3 블록·교정 기록·서지·dependency·L5~L7이
**전부 제 스키마를 어기고 있었다**(`block_id: "blk_001"`는 `^p\d+_b\d+$`가 아니고,
dependency는 필수 칸 넷이 빠졌고, 표점은 `marks` 대신 `punctuated_text`를 썼다). 아무도
검증하지 않았으므로 여태 몰랐다 — 픽스처를 진짜 모양으로 고쳤다. 실서고 데이터는 처음부터
어기지 않았다(L3 311쪽 위반 0, 실측).

### 남은 것

- L2(OCR)는 여전히 담지 않는다 — L4가 있으면 다시 만들 수 있다. 스키마 설명에 적어 두었다.
- `interp_manifest.schema.json`은 아직 코드에서 쓰이지 않는다(참조 0건).
- 같은 감사에서 `snapshot.PLATFORM_VERSION`이 **"1.1.4"에 멈춰** 있는 것을 찾았다 — 상수로
  적어 두어 릴리스 때 함께 고쳐지지 않았고, v1.2.x 내내 스냅샷마다 거짓 판을 적고 있었다.
  `pyproject.toml`에서 읽게 고쳤다(「적는 곳은 하나」 — 릴리스 절차 7).

---

## D-101: 「검증 결과」 패널을 실제로 만든다 — 스키마를 《적어 둔 것》에서 《확인하는 것》으로

**날짜**: 2026-09-04
**상태**: 채택 (사용자 지시: 「비고패널 검증결과패널 다 고친 다음에」)
**관련**: D-100(교환 형식의 정본은 스키마 하나)

### 문제

왼쪽 아이콘 줄의 「검증 결과」는 v1.2까지 **「스키마 검증 결과가 여기에 표시됩니다 (향후 구현)」**
안내문뿐이었다. 아이콘은 있는데 아무 일도 하지 않는다.

그 사이에 스키마가 실제로 지켜지지 않는 일이 여러 건 있었고, **아무도 몰랐다**:
교환 형식 스키마와 구현이 다른 것(D-100), 시험 픽스처가 만들던 데이터가 전부 스키마를
어기고 있던 것, 스냅샷이 적는 앱 판이 "1.1.4"에 멈춰 있던 것. 셋 다 예외를 던지지 않았다.

### 결정

**서고 파일이 제 스키마를 지키는지 사람이 언제든 눌러 볼 수 있게 한다.**
`core/validation.py` + `GET /api/documents/{doc}/validation` + 사이드바 패널.

- 문헌: manifest · 서지 · L2 인식결과 · L3 레이아웃 · L4 교정기록 · 경계 목록
- 해석: manifest · 의존 · L5~L7 · 인용 마크 · Tag/Concept/Agent/Relation
- 어긋난 곳을 **파일 · 위치 · 무엇이 틀렸나**로 보여 준다. 고치지는 않는다 — 읽고 알리기만.

**무엇을 검사하지 않는가**: 참조 무결성(이 id가 저기 있는가)은 보지 않는다. 스키마가 말할 수
있는 것만 본다 — 경계를 흐리면 「검증」이 무엇인지 모호해진다.

**두 가지 예외**를 두었다. 이것이 없으면 패널이 늘 빨간불이라 아무도 안 본다:

1. **아직 만들지 않은 층은 어긋남이 아니다.** 없는 자리는 건너뛴다.
2. **마이그레이션이 남긴 《물린》 폴더는 재지 않는다**(`blocks_migrated_v1/` 등). 옛 형식
   그대로인 것이 당연하다.

### 만들자마자 잡은 것

천진담초 경계 파일에 `work_id`가 46건 남아 있었다. D-099가 **읽을 때 버리게** 했지만 파일에는
그대로였다 — 다음 저장 때까지 남는다. 「검증 결과」가 그것을 46건으로 짚었다.

고친 방법: 읽으면서 버린 것이 있으면 그 자리에서 파일에 굳힌다(`doc_units`). 옛 서고를 한 번
열면 저절로 정리된다. 실측: 천진담초 424 파일 검사 → 어긋남 46 → 열고 난 뒤 0.

### 곁들여 — 비고 패널이 죽어 있었다

같은 점검에서 사이드바 여덟 패널을 하나씩 열어 보다가 찾았다. `notes-panel.js`가
`viewerState.interpId`를 읽는데 **그런 칸이 없다**(해석 저장소 id는 `interpState.interpId`).
그래서 저장소를 골라도 「해석 저장소를 선택하면…」만 조용히 띄우고 불러오지도 저장하지도
않았다. 그 칸을 읽는 파일이 이것 하나뿐이라 언제부터인지도 짚을 수 없다.

**이것이 「검증 결과」 패널이 필요한 이유의 축소판이다** — 오류를 내지 않고 틀리는 코드는
사람이 열어 보기 전까지 드러나지 않는다. 다만 프론트에는 아직 그런 자동 검사가 없다
(인지 부채 감사 9.4).

---

## D-102: 연결 설정을 화면에서 — `.env`를 메모장으로 열지 않게

> **일부 바뀜(2026-10-11 정리)**: 연결 설정을 화면에서 넣는 것은 그대로다. 《extra 설치·OAuth 로그인은 앱이 하지
> 않는다》는 D-106·D-107에서 화면 단추로 바뀌었다. `.env`는 UTF-8·한글 cp949 둘 다 읽는다(backlog B-050).

**날짜**: 2026-09-05
**상태**: 채택 (사용자 지시: 「설치 단계부터 extra 적용 여부, oauth 로그인, api 키 설정(추후에도
.env에 직접 입력하지 않고 gui로 설정 가능해야 함), ollama 연결 등을 모두 할 수 있어야지」)
**관련**: D-056(구독형과 종량형을 화면에서 구분)

### 문제

v1.3.0까지 API 키를 넣는 길은 **`.env`를 직접 여는 것**뿐이었다. 처음 쓰는 사람에게
「메모장으로 .env를 열어 `ANTHROPIC_API_KEY=…`를 적으세요」는 넘기 어려운 문턱이고,
BOM·cp949로 저장해 LLM 라우터 초기화가 통째로 실패한 사고도 있었다.

첫 실행 화면도 비어 있었다 — 서고를 만들고, 어떤 OCR 엔진이 깔렸는지 알아내고, 키를 넣어야
비로소 쓸 수 있는데 그 셋을 안내하는 자리가 없었다.

### 결정

**설정 패널에서 키를 넣고, 첫 실행에는 마법사가 셋을 안내한다.**

| 무엇 | 어디에 |
|---|---|
| API 키 저장 | `POST /api/settings/llm-keys` → **서고 루트의 `.env`** |
| 어떤 키가 있나 | `GET /api/settings/llm-keys` — **값이 아니라 《있는가》와 끝 네 글자**만 |
| Ollama 확인 | `GET /api/settings/ollama` — 사람에게 묻지 않고 직접 닿아 본다 |
| 첫 실행 | 마법사 3단계 — 서고 · 글자 인식 엔진 · AI 연결 |

**왜 서고 루트인가**(프로젝트 루트가 아니라):
- 앱을 새 판으로 갈아도 키가 남는다 — 서고는 앱 폴더 밖에 있다.
- 서고마다 다른 계정을 쓸 수 있다.
- 프로젝트 루트 `.env`는 그대로 읽히고(우선순위는 `llm/config.py`) 이 길은 건드리지 않는다.

**값을 돌려주지 않는다.** 화면·API·로그 어디에도 키 전체가 나가지 않는다. 사람이 「내가 넣은
그 키가 맞다」를 알아볼 만큼만(끝 네 글자) 보여 준다. 시험이 이것을 고정한다.

**다른 줄을 건드리지 않는다.** 아는 열쇠만 갈아 끼우고 주석·다른 설정은 그대로 둔다.
쓰기는 임시 파일에 쓴 뒤 바꿔치기한다 — 도중에 죽어도 반쪽 파일이 남지 않는다.

### 하지 않은 것

> 같은 날 D-106·D-107이 아래 둘을 뒤집었다 — 이제 앱이 「설치」·「시작·로그인」 단추로 한다.

- **extra 설치를 앱이 실행하지 않는다.** 마법사는 어떤 엔진이 되고 무엇이 왜 안 되는지 보여
  주고 `uv sync --extra ocr` 명령을 적어 준다. 수 GB를 받는 일을 화면 뒤에서 돌리면 실패했을 때
  사람이 손쓸 데가 없고, 진행 상황을 제대로 보여 주려면 그것대로 큰 일이다.
- **OAuth 로그인을 앱이 대신하지 않는다.** 터미널 로그인이 필요한 것은 `setup_steps`로 안내만
  한다(D-056에서 정한 구분 그대로).

---

## D-103: 앱 안에서 새 판을 확인하고 받는다

**날짜**: 2026-09-05
**상태**: 채택 (사용자 질문: 「구버전만 가진 사람이 직접 깃허브 저장소에 들어오지 않고도
자동으로 업데이트 하게 하는 것도 가능한가?」 → 가능하다)

### 결정

설정 패널의 「앱 업데이트」에서 GitHub Releases를 보고, 새 판이면 앱 안에서 받는다.

- `GET /api/app/update-check` — 지금 판 · 최신 판 · 릴리스 제목 · **되돌릴 수 없는 판인가**
- `POST /api/app/update` — `git pull --ff-only` → `uv sync`. 판 번호가 같아도 원격 커밋이 앞서면
  받는다(`commits_behind`, 2026-09-05). `uv sync`에는 `.ctb-extras.json`에 적힌 extras를 전부 넘겨
  설치한 엔진이 빠지지 않게 한다(D-106).

### 안전장치 — 무엇을 하지 않는가

1. **서고를 건드리지 않는다.** 서고는 앱 폴더 밖이고 이 코드는 앱 저장소만 다룬다.
2. **작업 트리가 더러우면 받지 않는다.** 고친 파일이 있으면 그 목록을 보여 주고 멈춘다 —
   사용자가 고친 코드를 조용히 덮어쓰는 일이 없어야 한다.
3. **저절로 받지 않는다.** 확인은 눌러서, 받기도 눌러서. 물어보는 창에서 한 번 더 확인한다.
4. **되돌릴 수 없는 판은 그렇다고 말한다.** 릴리스 본문에 「되돌릴 수 없는 변화 — 있음」이
   있으면 붉게 알린다. v1.3.0처럼 서고 형식을 바꾸는 판이 실제로 있었다.
5. **오프라인이 정상이다.** 확인이 실패해도 까닭만 담고 화면은 그대로 돈다.
6. **fast-forward가 안 될 때만, 조건부로 `git reset --hard origin/main`.** main 브랜치이고 로컬
   커밋이 없을 때만(2026-09-05 추가 — 다른 PC에서 태그를 옮긴 뒤 받기가 막혔다). 로컬 커밋이
   있으면 그 사실을 보여 주고 멈춘다.

### Git 사본이 아니면

zip으로 받은 폴더는 앱 안에서 받을 수 없다. 그때는 「새 판 zip을 받아 덮어쓰세요 — 서고는 앱
폴더 밖이라 영향이 없습니다」라고 안내한다. 설치 exe를 내는 판에서는 이 자리가 그쪽 경로로
바뀔 것이다.

---

## D-104: 이체자 사전은 서고에 산다 — 작업물을 앱 폴더에 쓰지 않는다

**날짜**: 2026-09-05
**상태**: 채택
**관련**: D-102(연결 설정도 서고에), D-103(앱 업데이트)

### 어떻게 드러났나

v1.3.0 스크린샷을 찍으려고 이체자 두 쌍(録/錄, 礼/禮)을 넣었더니 **저장소의
`resources/variant_chars.json`이 바뀌었다.** 사용자가 화면에서 한 일이 앱이 들고 다니는
기본 자료를 고친 것이다.

그 자리에 쓰면 두 가지가 깨진다:

1. **앱 업데이트가 막힌다.** 방금 넣은 자동 업데이트(D-103)는 「작업 트리가 더러우면 받지
   않는다」가 안전장치다. 이체자를 **하나만 넣어도** 그 조건에 걸려 새 판을 받을 수 없다.
   기능을 만들자마자 실사용에서 못 쓰게 되는 셈이었다.
2. **서고마다 다른 사전을 쓸 수 없다.** 사전은 문헌·시대에 따라 달라지는 판단이다.

### 결정

이체자 사전은 **서고의 `resources/`**에 산다. 처음 쓰는 서고에는 앱 기본 사전을 한 번
복사해 넣고, 그 뒤로는 서고의 것만 고친다. 앱이 들고 다니는 원본은 **읽기 전용**이 된다.

> 같은 날 D-105로 《앱 기본 사전 복사》는 없어졌다 — 앱은 OpenCC 힌트 사전만 들고 온다.

- 서고가 아직 정해지지 않았으면(설정 전) 앱 폴더를 그대로 읽는다 — 읽기만 하는 상황이다.
- 사전 캐시의 열쇠를 이름에서 **경로**로 바꿨다. 이름만으로 잡으면 서고를 바꿔도 앞 서고의
  사전이 돌아온다.
- `core/library.py`는 이미 서고에 `resources/`를 만들고 있었고, 스냅샷도 서고의
  `variant_chars.json`을 먼저 본다 — 원래 의도가 서고였는데 `alignment.py`만 따르지 않았다.

### 같은 부류

D-102가 API 키를 서고로 옮긴 것과 같은 규칙이다: **사람이 만든 것은 서고에, 앱이 들고 다니는
것은 앱에.** 앱 폴더에 쓰는 것이 남아 있으면 업데이트가 그것을 밟는다.

---

## D-105: 손으로 쌓은 이체자 사전은 공개 저장소에 두지 않는다 — 히스토리에서도 지웠다

**날짜**: 2026-09-05
**상태**: 채택
**관련**: D-080(사전 층·출처), D-104(사전은 서고에)

### 어떻게 드러났나

v1.3.0 스크린샷 `09_variant.png`에 이체자 사전의 쌍 스무 개와 「3005자 / 1543쌍」이 그대로
찍혀 있었다. 확인해 보니 **`resources/variant_chars.json`(3,003자·1,543쌍)이 2026-02-15
「Phase 10-3 — 정렬 엔진」 커밋부터 공개 저장소에 있었다** — 약 7개월.

「분명히 제외했던 기억」은 맞았지만 대상이 달랐다. D-080(2026-09-02)의 `.gitignore` 규칙은
`resources/variant_chars_cjkvi_*.json` — 라이선스가 확인되지 않은 cjkvi 파생본 — 하나였고,
그보다 반 년 앞서 들어간 사용자 사전은 어떤 규칙에도 걸리지 않았다. 그때는 사전 정책 자체가
없었다.

### 결정

1. **`resources/variant_chars.json`을 저장소에서 빼고 `.gitignore`에 넣는다.** 앱이 들고
   다니는 사전은 OpenCC(Apache-2.0)에서 기계로 만든 `variant_chars_opencc_script.json`
   하나뿐이다.
2. **히스토리에서도 지운다**(`git filter-repo` → force-push, 태그도 다시 쓴다). 이미 받아 간
   사본(clone·fork·캐시)은 되돌릴 수 없다 — 이 조치가 막는 것은 **앞으로의** 배포다.
   그래도 《저장소에서는 지워 놓았다》가 필요해 사용자가 골랐다. 모든 커밋 해시가 바뀌므로
   기존 clone은 다시 받아야 한다.
3. 서고에는 사용자 사전 `variant_chars.json`을 **빈 파일로 만들어 둔다.** 파일이 있어야
   목록에 뜨고 활성으로 잡힌다. 없는 채로 두면 활성 사전 폴백이 OpenCC 힌트 사전(script 층)을
   골라 거기에 확정 쌍을 쓰게 된다 — 테스트로 잡았다.
4. 앱이 들고 오는 `variant_*.json`은 **전부** 서고에 옮겨 심는다. D-104 첫 판은
   `variant_chars.json` 하나만 옮겨서, 서고를 정하면 OpenCC 사전이 목록에서 사라졌다.
5. `test_setup_settings.py`가 `resources/variant_chars.json`이 **없음**을 단언한다. 누가
   다시 넣으면 거기서 막힌다.

원본은 저장소 밖에 사본을 두었고, 서고의 「이체자」 화면 ▸ 가져오기(JSON·CSV)로 되돌려
넣는다.

### 강제 푸시 뒤에도 남는 것 (실측 2026-09-05)

`git filter-repo` → `push --force` 뒤에 GitHub API로 확인하니 **옛 커밋 SHA로는 사전이
그대로 받아졌다** — `contents/resources/variant_chars.json?ref=ff8c963`가 97,494바이트를
돌려줬다. 히스토리 재작성은 《도달 가능한》 이력만 바꾸고, 서버에 남은 dangling 객체는
GitHub가 GC하기 전까지 SHA만 알면 열린다. 완전히 지우려면 GitHub Support에
《remove cached views / dangling commits》 요청을 보내야 한다(GitHub 문서 《Removing
sensitive data from a repository》). 기존 clone·fork를 가진 사람은 다시 받아야 한다.

### 교훈

`.gitignore`에 규칙이 《있다》는 기억은 그 규칙이 《무엇을》 잡는지와 다르다. 민감한 파일은
ignore 규칙이 아니라 **없음을 단언하는 테스트**로 지킨다 — 규칙은 조용히 빗나가지만 테스트는
소리를 낸다.

---

## D-106: 엔진 추가 설치는 화면의 단추 하나 — 터미널 명령을 시키지 않는다

**날짜**: 2026-09-05
**상태**: 채택
**관련**: D-103(앱 업데이트), D-078(GPU는 별도 환경), D-102(처음 설정 마법사)

### 왜

처음 설정 마법사 2단계가 고서 엔진을 넣으려면 「앱 폴더에서 `uv sync --extra classical`을
실행하세요」라고 적어 두었다. 이 앱의 사용자는 터미널을 쓰지 않는다 — 그 문장에서 끝난다
(2026-09-05 지적). 게다가 마법사와 `install.bat`이 적은 이름(`ocr`·`ocr-full`)은
pyproject에 **없는** extras였다.

### 결정

- `POST /api/app/extras/{name}/install`이 `uv sync --extra …`를 뒤에서 돌리고,
  `GET /api/app/extras`가 무엇이 깔렸는지·지금 도는지·로그 꼬리를 준다. 마법사 2단계가
  이것을 쓴다. `install.ps1`은 서버가 없는 시점이라 `uv sync --extra`를 직접 돌리고, 기록은
  첫 실행 때 probe로 만들어진다.
- **uv sync는 적지 않은 extras를 지운다.** 고른 것을 앱 루트 `.ctb-extras.json`(gitignore)에
  기록하고, 업데이트(D-103)와 추가 설치가 언제나 기록 전부를 넘긴다. 기록이 없으면 지금 깔린
  것을 자식 프로세스 import로 짚어 처음 기록을 만든다. 이 기록이 없던 v1.3.0 첫 판의
  업데이트는 고서 엔진을 뽑아 버렸을 것이다.
- 깔렸는지 확인은 **자식 프로세스**로 한다. 서버 프로세스에서 import하면 그 DLL이 붙어
  버린다(cuDNN 충돌, D-091).
- `classical-gpu`는 거부한다 — torch 계열은 `.venv-gpu`에(D-078). 화면은 사용자 가이드
  7-A.6-2로 안내한다.
- 설치가 끝나면 엔진 등록 캐시를 비워 `/api/ocr/engines`가 새 엔진을 짚는다. 한 번도 import되지
  않은 모듈은 다시 import할 수 있으므로 서버를 껐다 켤 필요가 없다.

---

## D-107: ChatGPT 계정 로그인은 단추 하나 — 로그 파일을 열게 하지 않는다

**날짜**: 2026-09-05
**상태**: 채택
**관련**: D-102(연결 설정 GUI), D-106(엔진 설치 GUI)

### 왜

「OpenAI (OAuth)」는 키 없이 ChatGPT 구독으로 쓰는 길이다. 프록시(openai-oauth, Node)가
로그인을 대신하는데 `start_server.bat`이 창 없이 띄우므로, 로그인이 필요할 때 사람이 보는
것은 `logs/openai-oauth.log`뿐이었다 — 사용자 가이드 8.3이 《로그를 보세요》라고 적어 두었다.
이 앱의 사용자는 로그를 열지 않는다(2026-09-05 지적).

### 결정

- `POST /api/settings/oauth/start`가 프록시를 띄우고(`npx -y openai-oauth --port …`), 출력에서
  《ready at …》 줄과 로그인 주소(https, 내 컴퓨터가 아닌 것)를 건진다.
  `GET /api/settings/oauth`가 npx 유무·떠 있는가·준비됐는가·로그인 주소·로그 꼬리를 준다.
- 설정 ▸ LLM 연결과 마법사 3단계의 OpenAI(ChatGPT) 카드에 「시작·로그인」 단추와
  「브라우저에서 로그인 열기」 링크가 붙는다. 프록시가 스스로 브라우저를 열어도 링크는
  같이 둔다 — 안 열린 경우를 위해.
- `start_server.bat`이 이미 띄운 프록시(10531~10540)가 있으면 그것을 쓴다. 두 벌 띄우지 않는다.
- 프록시 출력은 전처럼 `logs/openai-oauth.log`에도 덧붙인다 — 사람이 보던 자리를 옮기지 않는다.
- 같은 날 함께: 키를 저장하면 `llm-accounts-changed` 이벤트로 모든 모델 드롭다운·추출
  패널·마법사가 다시 채워진다(전에는 새로고침해야 했다). OpenAI·Claude 모델 목록은
  API에서 받는다 — 손으로 적은 목록은 반년이면 낡는다.

---

## D-108: UI 폰트는 내려받지 않는다 — 첫 화면 7MB의 76%가 폰트 하나였다

**날짜**: 2026-09-05
**상태**: 채택
**관련**: D-103(업데이트), 저사양 기기 최적화 요청(2026-09-05)

### 실측

첫 화면(문헌을 열기 전)을 headless Chrome으로 재니 **요청 51개·6,998KB**였다. 그 가운데
`PretendardGOVVariable.woff2`(unpkg) 하나가 **5,279KB** — 76%. Spoqa Han Sans(jsdelivr, 한자
전용 5종) 176KB, onnxruntime-web(CDN) 90KB, JS 32개 163KB, CSS 166KB. 앱 자체는 1.7MB다.

「저사양 노트북에서 굉장히 느리다」의 첫 원인이 코드가 아니라 **폰트 내려받기**였다.
`font-display: swap`이라 글자는 시스템 폰트로 먼저 뜨지만, 느린 회선에서는 몇 초 뒤 폰트가
바뀌며 화면이 다시 그려지고, 오프라인이면 매번 실패를 기다린다. 캐시는 브라우저가 지우면
끝이고, CDN `@latest`는 캐시 자체가 짧다.

### 결정

- `@font-face`를 없애고 `--font-ui: sans-serif` — **브라우저에 설정된 기본 글꼴**을 쓴다.
  처음에는 `local()`로 Pretendard → 맑은 고딕 순을 적었는데, 사용자가 《맑은 고딕 말고
  브라우저에서 설정한 폰트로》라고 했다. 글꼴 취향은 앱이 아니라 사람의 것이다.
  본문 창(교정·표점)은 원래 serif 계열이라 영향 없다.
- `font-family: "AppFont"`만 단독으로 적은 다섯 자리를 `var(--font-ui)`로.
- 결과: **6,998KB → 1,541KB**(−78%), 요청 51 → 49. 로컬 회선이라 load 시간은 0.69초 그대로 —
  줄어든 것은 《회선이 느릴 때의 대기》다.

### 남긴 것

- onnxruntime-web(90KB + 쓸 때 wasm)은 `koten-layout-detector.js`만 쓴다. 첫 화면에서 빼고
  그 기능을 쓸 때 읽어 오면 90KB 더 준다 — 이번에는 손대지 않았다.
- 모드를 오가는 동안 `ERR_INSUFFICIENT_RESOURCES`가 다섯 번 났다. 첫 화면에서는 나지 않는다.
  어느 요청인지는 별도로 짚는다.

---

## D-109: 설정 화면 9초의 정체 — localhost, 인스턴스 캐시, 직렬 포트 탐색

**날짜**: 2026-09-05
**상태**: 채택
**관련**: D-056(조용한 폴백), D-102(설정 GUI), D-107(OAuth 프록시)

### 실측

설정 화면을 열 때 부르는 API를 하나씩 재니(`/api/llm/accounts` 9.5초 등) 원인이 셋이었다.

| 원인 | 어디 | 얼마 |
|---|---|---|
| `http://localhost:11434` — Windows가 IPv6(::1)를 먼저 시도, Ollama는 IPv4에만 | Ollama 기본 주소(config·env_settings·provider) | **호출마다 2.0초** (`127.0.0.1`은 0.04초) |
| Ollama 비전 모델 고르기(모델마다 /api/show + 《살아 있나》 호출)가 **라우터 인스턴스**에 캐시 | 키를 저장할 때마다 라우터가 새로 생겨 캐시 소멸 | 2~10초, 열 때마다 |
| OAuth 프록시 포트 10개를 차례로, 제한 2초 | AnySign4PC가 잡고 답하지 않는 10531 | 포트마다 2초 |

### 결정

- 로컬 서비스 주소는 **`127.0.0.1`**. `localhost`는 쓰지 않는다(CLAUDE.md 파일 다루기 표).
- Ollama 모델 목록·비전 모델 선택은 **프로세스 전체가 공유**하는 캐시(주소별, 10분).
  비전 판별(/api/show)은 모델마다 동시에 묻는다.
- 설정 화면은 모델 고르기를 **1.5초까지만** 기다린다. 못 고르면 《확인 중》으로 보내고 뒤에서
  마저 골라 캐시에 둔다.
- 프록시 포트는 제한 0.7초로 **동시에** 찔러 보고, 찾은 포트를 기억한다.
- 결과: 첫 호출 9.5 → 1.5초, 이후 0.3초. Ollama 감지 2.0 → 0.05초.

### 교훈

「느리다」는 폰트 하나로 끝나지 않았다. 재지 않은 것은 고칠 수 없다 — API마다 시간을 찍는
스크립트(`/c/tmp/prof*.py` 계열)를 릴리스 전에 한 번 돌리는 편이 낫다.

---

## D-110: ChatGPT 계정(OAuth) 비전 호출은 Responses API로

**날짜**: 2026-09-06
**상태**: 채택
**관련**: D-056(조용한 폴백), D-107(OAuth 프록시)

### 어떻게 드러났나

B-006 실측을 위해 `--model openai_oauth:gpt-5.4-mini`로 15쪽을 읽히자 전부 500 —
`URL scheme must be http or https, got data:`. openai-oauth 프록시(2.0.0)는 chat.completions의
`image_url: data:…`를 상류에 그대로 넘겨 거부당한다. 같은 이미지를 **Responses API**의
`input_image`로 보내면 받는다(직접 확인: chat 500 / responses 200 / http URL 200).
즉 《gpt는 OAuth로》 쓰는 사용자에게 LLM OCR이 통째로 막혀 있었고, 라우터는 조용히 다음
프로바이더(유료 API)로 넘어갔다 — D-056의 사고 그대로.

### 결정

- `OpenAiOAuthProvider.call_with_image`를 Responses API(`client.responses.create`, `input_image`
  data URI, `instructions`, `max_output_tokens`, JSON은 `text.format`)로 재정의한다.
  잘림(`status=incomplete`)·빈 JSON은 실패로 드러낸다(D-083 원칙).
- 프록시가 `text`·`reasoning` 인자를 모르면 그것만 빼고 한 번 더 보낸다.
- 유닛 테스트(가짜 클라이언트)가 요청 꼴을 고정한다: `input_image` + `input_text`.

### 교훈

이 경로는 릴리스 전 실제로 한 번도 돌려 보지 않았다 — 텍스트 호출만 확인했다.
비전 경로 다섯 종(D-083)은 프로바이더마다 실제 이미지 한 장을 보내는 검증이 릴리스 절차에 있어야 한다.

---

## D-111: 시작 행 좌표는 《읽을 때》 글자로 다시 찾는다 — 위치↔텍스트 연동은 끊기면 안 된다

- 날짜: 2026-09-06
- 상태: 확정

### 무엇이 끊겨 있었나

「내용」 트리에서 기사를 누르면 원본 이미지에 시작 행 점선이 떠야 한다(D-090). 실측(사본 서고,
続蒙求分註)에서는 11개 경계 어느 것을 눌러도 점선이 없었다. 두 원인이 겹쳤다.

1. `anchor_bbox`는 L4(확정본) 행과 L2(OCR) 행의 **수가 같을 때만** 대응시켰다. 교정으로 두 행이
   한 행으로 합쳐진 쪽(L2 11행·L4 10행)에서는 그 쪽 전체가 None이었다.
2. 경계의 `bbox`는 넣기·옮기기·적용 때만 캐시한다. 그 전에 만든 경계에는 값이 없고, 읽기 경로는
   없는 채로 화면에 보냈다.

사용자 지적 그대로다 — 《위치랑 텍스트랑 연동시키는 게 제일 핵심 기능인데》. OCR 때 좌표는
기록돼 있었으니 빠진 것은 **대응을 잃었을 때의 복구**였다.

### 결정

1. **행 수가 어긋나면 글자로 찾는다.** `anchor_bbox`·`collect_document_lines`는 L4 행 글자와
   L2 행 글자의 유사도(공백 제거, `difflib`, 0.6 이상)로 닮은 L2 행을 고른다. 닮은 행이 없으면
   그대로 None — 틀린 좌표보다 안 보여 주는 게 낫다는 원칙은 유지한다.
2. **bbox가 없는 경계는 읽을 때 잰다.** `doc_units`가 메모리에서 채운다. 파일에는 쓰지 않는다 —
   읽기 경로에서 원본 저장소를 바꾸지 않고, 못 잰 것은 다음에 다시 시도한다.
3. **문헌을 열자마자 누른 쪽을 그린다.** PDF를 새로 받을 때 자동 맞춤이 《현재 쪽(기본 1)》을
   먼저 그려 무거운 스캔에서는 몇 초 동안 표지가 보였다. 맞춤 전에 현재 쪽을 요청한 쪽으로
   놓고, 같은 PDF를 두 번 받지 않게 진행 중인 로드를 재사용한다(`pdf-renderer.js`).

### 하지 않은 것

- L4 행마다 L2 행 id를 저장하는 구조(교정기가 행을 합칠 때 대응을 같이 옮기는 것). 더 정확하지만
  저장 형식이 바뀐다. 글자 대조가 실측에서 11/11을 잡았으므로 이번 판은 여기까지.

### 이름

모드 탭이 오른쪽 세로 줄로 간 뒤(2026-09-04) 이름도 《인덱스》로 바꿨다(사용자 제안) — 책 옆에
붙이는 인덱스 갈피와 같은 모양이라 그 이름이 맞다. 「서브탭」(대조·일괄 등 패널 안의 것)은 그대로다.

---

## D-112: 새 판은 켤 때 저절로 받는다 — zip 설치도 git 사본으로 바꿔 같은 길을 탄다

> **일부 바뀜(2026-10-11 정리)**: 《마커가 있으면 reset --hard》는 바꾼 순간의 파일 지문과 견줘 **그 뒤 고친 파일이
> 없을 때만** 맞춘다. 지문이 없는 옛 마커는 다른 파일을 설정 폴더 `update-backup/`에 남긴 뒤 맞춘다(backlog B-052).

- 날짜: 2026-09-06
- 상태: 확정 (D-103의 《저절로 받지 않는다》를 좁힌다)

### 무엇이 문제였나

1. 설치 안내가 《zip 내려받기 → install.bat》이라 다른 PC의 앱 폴더에는 `.git`이 없다. 판 번호가
   같은 고친 판은 커밋으로 비교하는데(D-103 보완, 2026-09-05) 비교할 것이 없어 언제나 《최신》이었다.
   사용자 보고: 《커밋이 바뀌어도 버전 같다고 업데이트가 안 돼》.
2. 새 판이 잦은 동안 사람이 매번 「새 판 확인」→「받기」를 눌러야 했다(B-007).

### 결정

1. **zip 폴더를 git 사본으로 바꾼다** (`ensure_git_checkout`) — `git init` → origin → `fetch --depth=50`
   → `reset --mixed origin/main`. **파일은 건드리지 않는다.** 그러면 `git status`의 차이가 곧 《zip
   시점 이후 바뀐 것》이다. `.ctb-from-zip` 마커를 남겨 「받기」가 그 차이를 사용자 수정으로
   오해하지 않고 `reset --hard origin/main`으로 맞춘다(한 번뿐, 마커 삭제). 「새 판 확인」과
   「받기」 어느 쪽이든 처음 만나는 곳에서 바꾼다.
2. **켤 때 저절로 받는다** — `start_server.bat`·`.sh`가 서버를 켜기 전에 `core.updater.auto_update_cli`를
   부른다. 켜기 전이라 도는 코드가 바뀌는 일이 없다. 조건: git 사본(zip이면 바꾼 뒤) · 받을 것 있음 ·
   손으로 고친 파일 없음. 무슨 일이 있어도 종료 코드 0 — 서버 켜기를 막지 않는다.
   끄기: `CTB_NO_AUTO_UPDATE=1`.
3. **열어 둔 앱은 알리기만 한다** — 세션마다 한 번 저절로 확인해 토스트를 띄운다. 받는 것은 사람이
   누를 때만(D-103 그대로) — 도는 서버의 코드를 뒤에서 바꾸지 않는다.
4. `working_tree_dirty`는 **추적하지 않는 파일을 세지 않는다.** logs·.env 같은 것 때문에 《고친 파일이
   있다》고 거부하던 것을 없앤다. pull은 그 파일들을 덮어쓰지 않고, 겹치면 git이 스스로 거부한다.

### 되돌릴 수 없는 판

자동 받기도 D-103의 《되돌릴 수 없는 변화 — 있음》 표시를 따른다. 지금은 그 판도 받는다 — 서고
형식 이행은 《처음 여는 순간》 앱이 하고 옛 파일을 남기므로(D-092·D-097). 동의 절차가 필요해지면
여기서 좁힌다.

### 한계

- **v1.3.0 이전 판으로 설치한 zip 폴더**에는 이 길이 없다. 그 폴더만 이번 한 번 새 zip을 덮어써야
  한다. 그 뒤로는 저절로 된다.
- 셸로 `git`을 부른다 — Git이 없는 PC(설치 스크립트를 안 거친 손 설치)는 《git이 없습니다》로 알린다.

실측(2026-09-06): 178cf13에 맞춘 얕은 사본 → `commits_behind` 4·`update_available` True.
같은 커밋의 `git archive` 폴더(.git 없음) → 바꾸기 성공·`zip_differs` True. `tests/test_updater.py`.

### 덧붙임(2026-09-10) — 서버 재시작은 도는 배치를 죽이고, 화면은 그것을 《끝남》처럼 보였다

`start_server.bat`은 `--reload`라 `src/`의 파이썬 파일이 바뀌면 서버가 스스로 다시 뜬다(2026-09-03).
그 재시작이 **도는 중인 권 전체 OCR을 끊는다** — 실측: honkoku 배치가 1~16쪽을 2~4분씩 읽고 17쪽의
레이아웃까지 만든 14:33:56 직후, 14:36:13의 코드 편집으로 서버가 다시 떠 배치가 사라졌다. 화면은
스트림이 《complete》 없이 닫히면 진행 막대만 지우고 아무 말도 하지 않아, 사용자는 《한 바퀴 다 돌았는데
16쪽뿐》으로 보고 다른 엔진으로 다시 돌렸다. 고침: 교감·추출 두 배치 화면이 《완료》 없이 끊기면
《N/M쪽(p쪽)까지 보고 멈췄습니다 — 서버가 다시 떴을 수 있습니다. 같은 엔진으로 다시 누르면 이어서
돕니다》라고 경고한다. 재시작 자체를 막지는 않는다 — 개발 PC 밖에서는 `src/`가 바뀌는 일이 없다.
개발 중에는 실서고 `L2_ocr`에 몇 분 안에 쓰인 파일이 있으면 `src/` 편집을 미룬다(메모리에 남김).

---

## D-113: 설치 파일 하나(CTB-Setup.exe) — 앱을 통째로 담지 않고 《설치만 하는》 exe

- 날짜: 2026-09-06
- 상태: 확정 (B-004)

### 결정

`installer/ctb_setup.py`를 PyInstaller로 한 파일 exe로 만든다(약 11MB, 표준 라이브러리 + tkinter).
창 하나에서 설치 폴더·글자 인식 엔진을 고르면 ① 릴리스 태그의 소스 zip을 받아 풀고 ② `install.ps1`을
돌리고(엔진 선택은 `CTB_INSTALL_PICK` 환경 변수로 넘겨 묻지 않는다) ③ 바탕화면에
「고전서지 브라우저」 바로 가기를 만들고 ④ 「지금 실행」으로 켠다. `--auto --dir --pick`으로 창 없이도
돌아 자동 검증에 쓴다(`--auto`는 바로 가기를 만들지 않는다 — 아래 한계). 빌드는 `scripts/build_installer.ps1`(uvx pyinstaller — 앱 .venv에 넣지 않는다).

### 왜 앱을 통째로 담지 않는가

OCR 스택(약 830MB)을 exe에 넣으면 판마다 그 크기를 다시 받아야 하고, 자동 업데이트(D-112 — git 사본 +
`uv sync`)와 어긋난다. 설치 파일은 《처음 한 번》만 맡고, 그 뒤는 앱이 스스로 갱신하는 편이 사용자에게
가장 적게 시킨다. 설치 파일이 받는 것은 릴리스 태그 zip이라 《릴리스 안 된 커밋》을 받지 않는다.

### 한계

- 서명이 없어 Windows Defender SmartScreen이 막을 수 있다 — 「추가 정보」 ▸ 「실행」. 가이드 0장에 적었다.
- Windows 전용. macOS·Linux는 `install.sh`.
- 실측(2026-09-06): 격리 HOME에서 `--auto`로 설치 → `install.ps1` 완료 → 바로 가기 생성까지 확인.
  **그 검증이 실제 바탕화면에 임시 폴더를 가리키는 아이콘을 남겼다** — 바탕화면 경로는 HOME이 아니라
  Windows(`GetFolderPath('Desktop')`)에 묻기 때문이다. 그래서 `--auto`는 바로 가기를 만들지 않는다
  (`--shortcut`으로 켠다). 같은 날 로그에 uv·PaddleX의 ANSI 색 코드(`[32m`)가 글자로 남는 것도
  고쳤다(`_ANSI` 제거).

---

## D-114: Ollama 기본 비전 모델은 클라우드 — 그리고 《어느 모델을 받을지》는 사람이 고른다

- 날짜: 2026-09-06
- 상태: 확정

### 결정

`OllamaProvider.DEFAULT_MODELS["vision"]`을 `gemma4:e4b`(로컬, 9.6GB)에서 **`gemma4:cloud`**로 바꾼다.
비전 모델이 없는 PC가 처음 받는 것, `install.ps1`·`install.sh` 5-1이 등록하는 것, 설정 카드가 저절로
받기 시작하는 것이 전부 이 값이다. 그리고 설정 ▸ LLM 연결 ▸ Ollama 카드(처음 설정 마법사도 같다)에
**후보 목록**(`GET /api/settings/ollama/catalog`)을 두어 클라우드·로컬 어느 것이든 골라 받게 한다.
후보는 `src/llm/ollama_catalog.py` — 내장 목록(2026-09-06 registry.ollama.ai 매니페스트로 이름·크기 실측)
+ ollama.com 검색 페이지(비전·클라우드)에서 읽은 새 이름(1시간 캐시). 검색 페이지에 없는 내장
클라우드 후보는 《은퇴했을 수 있음》으로 표시만 한다. 「직접 입력…」으로 목록에 없는 이름도 받는다.

### 왜 클라우드가 기본인가

- 로컬 기본은 처음 켠 PC가 **9.6GB를 받기만 하는** 시간이 된다. 설치 안내가 《약 5GB》라고 적었지만
  실제 매니페스트는 9.6GB였다(실측). 사양이 낮은 PC에서는 받아도 느리다 — 이 PC에서 클라우드 모델을
  앞세우던 `_pick_vision_model`의 판단(《로컬 소형 모델은 성능이 낮다》)과 같은 이유다.
- 클라우드 모델은 `ollama pull`이 매니페스트(약 300B)만 받아 몇 초에 끝난다(실측: `glm-5.3-flash:cloud`
  pull 성공, 이 PC). 대신 **ollama.com 로그인이 있어야 돈다** — 그래서 카드의 「로그인」과 짝이다(D-107 연장).

### 왜 《고르게》 하는가

기본이 클라우드면 로그인하지 않을 사람은 로컬 모델이 필요하고, 기본이 로컬이면 사양이 낮은 PC는
클라우드가 필요하다. 어느 쪽이 맞는지는 PC와 사람이 정한다(2026-09-06 지시: 《기존 PC에 없는 경우도
있잖아. 선택해서 pull 할 수 있게》). 그래서 《기본 하나를 받아 주는 단추》가 아니라 **목록에서 고르는 단추**다.

### 고르는 순서의 변화

`_pick_vision_model` 2단계(《기본이 설치돼 있으면 그것》)는 기본이 클라우드일 때 **한 번 불러 본다**.
로그인이 없거나 은퇴했으면(410) 실패하고, 3·4단계(다른 클라우드 → 로컬)로 내려간다. 로컬 기본은
종전처럼 목록에 있으면 그대로 쓴다. 이 PC 실측: `gemma4:cloud`·`gemma4:e4b` 둘 다 있을 때 로그인이
있으면 클라우드, 없으면 로컬로 내려간다.

### 화면 문구

《모델 없음》은 기본이 클라우드면 《내려받는 파일은 없고 몇 초면 등록됩니다. 쓰려면 「로그인」 —
로그인하지 않을 PC는 아래 「모델 받기」에서 내 PC용 모델을 고르세요》라고 말한다. 《로그인 필요》의
안내도 터미널 명령(`ollama pull gemma4:e4b`)이 아니라 카드의 두 단추를 가리킨다.
`ollama pull`이 찍는 커서 제어열(`[K`, `[?25h`)은 진행 문구에서 지운다.

### 한계

- 후보의 크기는 2026-09-06 매니페스트 값이다. 판이 바뀌면 어긋날 수 있다 — 화면 값은 《대략》이다.
- ollama.com 검색 페이지의 이름에 `:cloud` 태그가 없는 것도 있다(`mistral-large-3`은 404). 검색 페이지에서
  새로 찾은 이름만 레지스트리 매니페스트를 HEAD로 확인해(3초, 프로세스 캐시) 404면 목록에서 뺀다.
  네트워크가 없어 확인을 못 하면 남겨 두고, 받기가 실패하면 진행 문구에 까닭이 남는다.
- 클라우드 기본을 《불러 보는》 확인은 왕복 한 번(최대 20초)이다. 설정 화면은 1.5초만 기다리고
  뒤에서 마저 고른다(기존 《확인 중》 길).

### 후속(2026-10-06) — 설치 5-1이 Ollama가 꺼져 있으면 영원히 멈추던 것

**무엇이 있었나.** 릴리스 직전 설치 검증에서 CTB-Setup이 `[5-1] Ollama 기본 비전 모델 확인`에서 28분 동안 멈춰 강제 종료됐다.
`install.ps1`의 `(& ollama list 2>$null | Out-String)` — Ollama가 깔려 있으나 꺼져 있으면 `ollama list`가 Ollama 앱
(`ollama app.exe --hide`)을 스스로 띄우고, 그 앱이 출력 파이프를 물려받아 닫지 않아 EOF가 오지 않는다(원인은 프로세스 나무·기록에서
추론, 신뢰도 보통). 가짜 `ollama.cmd`(남는 자식이 파이프를 붙잡는 것)로 옛 줄을 떼어 돌리면 그 자식의 수명(30초)만큼 정확히 기다렸다.
v1.4.2 사용자도 같은 조건이면 겪는다.

**결정.** 5-1단계를 `scripts/install_ollama_step.ps1`로 떼고 `ollama list`를 쓰지 않는다.
- 모델 목록은 HTTP `GET /api/tags`(3초 제한, `OLLAMA_HOST`가 있으면 그 주소)로 읽고, 닿지 않으면 《Ollama가 꺼져 있다 — 나중에 켜면
  된다》로 넘어간다. 앱을 깨우지 않는다.
- `ollama pull`은 시간 제한(기본 180초, `CTB_OLLAMA_PULL_TIMEOUT`)이 있는 별도 프로세스이고 **핸들을 물려주지 않는 셸 실행**
  (UseShellExecute, 숨긴 창)이다. 출력을 파일로 돌리는 `Start-Process -Redirect…`도 상속 가능한 핸들 전부를 물려줘, 손자가 이 창의
  파이프를 붙잡아 똑같이 기다렸다(재현 31초). 시간이 넘으면 `taskkill /T`로 나무째 끝낸다. 대가로 등록 진행 글은 보이지 않는다.
- `install.sh`도 같은 방향 — `curl --max-time 3 …/api/tags`, 등록은 `timeout 180`(없으면 그대로). 옛 판의 《kimi가 이미 있으면
  「떠 있지 않아 건너뜁니다」를 찍던》 분기 오류도 함께 고쳤다.

| 지키는 시험 (`tests/test_install_ollama_probe.py` 10건 — 소스 되돌리면 6 실패) | |
|---|---|
| `ollama list`가 설치 스크립트 셋에 다시 생기지 않는다 / install.ps1은 `ollama`를 직접 부르지 않는다 | `test_no_ollama_list_in_installers` · `test_install_ps1_does_not_call_ollama_directly` |
| 목록은 시간 제한 있는 HTTP, 등록은 핸들 안 물려주는 시작 / .ps1 BOM | `test_step_reads_tags_over_http_with_timeout` · `test_install_sh_reads_tags_with_timeout` · `test_ps1_is_utf8_with_bom` |
| (Windows) 꺼짐은 명령을 부르지 않고 바로 넘어감 · 켜짐에서 남는 자식(40초)을 기다리지 않음 | `test_step_skips_quickly_when_ollama_is_off` · `test_step_pull_does_not_wait_for_lingering_children` |

## D-115: 날짜는 열·면·쪽 경계를 넘어 읽는다 — 그리고 규칙은 확정본이 있는 쪽만 본다는 것을 화면이 말한다

**날짜:** 2026-09-06
**상태:** 확정
**관련:** D-088(경계 제안), D-090(행 중간 ○+날짜), 浩齋辰巳日錄(장서각 PB6B-104, 석인본 2책) 실측

### 무엇이 있었나

浩齋辰巳日錄(임진왜란 일기, 1면 10행 20자, 《날짜의 바뀜은 ○, 달이 바뀔 때만 행갈음》)에 「권 전체 OCR」을
돌리고 「자동 트리」를 눌렀는데 「목차 없음 · 후보 0 중 0개」가 나왔다. 사용자는 《목차가 없어서 규칙을 못
찾는가》 했다. 아니었다 — 목차가 없을 때가 오히려 날짜·권점 규칙이 쓰이는 경우다. 휴지통에 남은 문헌을 보니
**L2(OCR)는 77쪽, L4(확정본)는 초서 序 한 쪽**이었고, 규칙은 L4만 읽으므로 날짜 340개를 두고 서 열 줄만 보았다.

원인은 고서 흐름의 「권 전체 OCR」 단추가 `fill_text_layer: false`를 보내 L4를 채우지 않은 것이다. 같은 라우트의
기본값(추출 흐름)은 true다. 단추 위 주석은 《텍스트 레이어 PDF를 만들지 않는다》라고 적혀 있었다 — L4 복사(`fill_text_layer`)와
PDF 입히기(`embed_after`)를 헷갈린 자리였다.

### 결정

1. **「권 전체 OCR」은 L4를 채운다**(`fill_text_layer: true`). 사람이 고친 L4는 서버가 덮지 않는다 — 건너뛴 쪽은
   여기 오지 않고, 레이아웃이 바뀌어 다시 도는 쪽은 **확정본이 《전 OCR을 그대로 옮긴 것》과 다르면**(손으로 고쳤거나
   텍스트 가져오기로 온 것) OCR만 새로 하고 확정본은 두며 경고에 적는다(Codex 지적 2026-09-07 반영). 새 OCR로
   바꾸려면 교정 인덱스의 「OCR 채우기」. 편성·자동 트리는 L4만 읽는다는 원칙은 그대로다 — 경계는 확정본의 글자 위치에 앵커되기 때문이다.
2. **자동 트리 응답에 `pages_total`·`pages_with_text`**를 넣고, 일부 쪽에만 L4가 있으면 화면이 《확정본이 있는 쪽 1/77,
   나머지는 규칙이 읽지 못했다》고 경고한다. 확인창도 《확정본(L4)이 있는 쪽에서 목차·卷頭·날짜·○권점·들여쓰기를 찾는다》고
   말한다 — 날짜·권점 규칙이 있다는 사실이 화면에 없었다.
3. **날짜는 행 경계를 넘어 읽는다.** 세로쓰기 고서는 열이 20자로 고정되어 날짜 조각이 열·면·쪽 경계에서 갈린다.
   열 경계와 쪽 경계는 같은 문제다(이 책은 PDF 한 쪽이 펼친 두 면이라 면 경계가 쪽 경계와 겹치기도 한다) —
   구현은 《권 전체 행 목록에서 앞뒤의 비어 있지 않은 행》을 보므로 어디서 갈려도 같은 길을 탄다.
   - `date_wrap`: 「…○三十|日雨…」 — ○(또는 月)+숫자가 행 끝에 걸리고 다음 행이 「日」로 시작하면 날짜다.
     숫자만 남은 행 끝(「凡三十」)은 수량일 수 있어 ○이나 月을 요구한다.
   - 앞 행 끝의 ○: 「…事○|八日啓…」 — 표지가 앞 열 끝에 남고 날짜가 다음 열 첫머리에 온 꼴. ○+날짜로 친다(긴 행 감점 없음).
   - `after_short`: 앞 행(같은 쪽)이 열 **용량**보다 3자 이상 짧게 끝났으면 이 행은 행갈음으로 시작한 글이다 —
     「二月一日晴…」 같은 월초 행이 긴 행 감점(−0.25)을 받지 않고 +0.15를 받는다. 용량은 그 쪽의 가장 긴 행(중앙값+3 상한)이다.
     중앙값을 쓰지 않는 이유: OCR이 20자 열을 19자로 읽는 쪽이 많아 17자 열이 《2자 짧음》으로 보여 걸리지 않았다.
     쪽의 첫 행에는 주지 않는다(앞 쪽에서 이어지는 열일 수 있다). 날짜 없는 행에는 점수를 주지 않는다.
   - 월초의 사슬 예외: 달 이름을 적은 「八月一日」에 행갈음·○ 신호가 있으면 `date_jump`를 매기지 않는다. 사슬은 OCR이
     「二十日」을 「二日」로 읽으면 달을 잘못 넘기고(`month_rolled`), 그 뒤 진짜 월초가 《달이 거꾸로 간다》며 떨어졌다
     (93쪽본 실측: 八·九·十·十一·十二月 월초 전부).
4. **편성 탭은 무엇이 LLM을 부르는지 표시한다.** 규칙 도구(경계 제안·목차 감지·자동 편성·적용)와 LLM 도구(목차 항목
   구조화·표제 어휘 뽑기)가 한 패널에 있어 헷갈렸다(사용자 지적 2026-09-07). 텍스트를 모델에 보내는 단추에만
   `LLM` 표지(`.llm-tag`)를 붙이고, 규칙 단추의 도움말은 《규칙만 (LLM 안 씀)》으로 시작한다. 패널 머리에 한 줄
   범례를 두고, 목차 요약에는 《(규칙)》·《(LLM)》을, 자동 트리 토스트에는 《규칙만》·《LLM 구조화(모델)》을 적는다.
   해제·참고 텍스트 칸에는 《LLM 단추만 읽고 규칙은 읽지 않는다》고 적었다. 원칙: 표시가 없는 것은 모델을 부르지 않는다.

### 실측

| 대상 | 전 | 후 |
|---|---|---|
| 浩齋辰巳日錄 65쪽본 4쪽(한 면 8일, 세 NDL 엔진 모두) | 7/8 채택 | 8/8 채택 + 「二月一日」 월초 1 |
| 浩齋辰巳日錄 93쪽본 L2 77쪽(날짜 후보 352) | 303 채택 | 333 채택 (`date_wrap` 35·`after_short` 20) |
| 천진담초 208쪽(운양 DB 회차 36건) | 재현 36/36 · 채택 42 | 재현 36/36 · 채택 42 (변화 없음) |

93쪽본 수치는 L2 텍스트를 L4처럼 넣은 것이고 정답 대조는 없다 — 남은 미채택 19건 중 14건은 앞 열 끝의 ○를 OCR이
빠뜨렸거나 쪽의 첫 행인 월초(「二月一日朝向賑濟所…」 63쪽 0행)다. 사람이 원본을 보고 정답을 만들기 전까지는
《후보 중 채택 비율》만 적는다.

### 한계

- 쪽의 첫 행에 온 월초는 `after_short`를 받지 못한다. 앞 쪽 마지막 행 길이를 넘겨 보면 잡히겠지만, 앞 쪽에서
  이어지는 열과 가를 근거가 없다.
- ○가 앞 열 끝에서 OCR에 빠지면 그 날짜는 긴 행으로 남는다. 「제안」 패널에서 사람이 체크하는 길은 그대로다.
- 권점(○)만 있고 날짜가 없는 판식(문집·잡록의 조목 구분)은 여전히 규칙이 없다 — ○만으로는 구두점과 가를 수 없다.
  문헌 설정에 `use_mark`(기본 끔)와 빈도 게이트를 두는 안은 남겨 둔다.

## D-116: 경계 규약은 코드가 아니라 전문에서 찾는다 — 신호 목록이 편성의 입구다

> **일부 바뀜(2026-10-11 정리)**: 《규약은 전문에서 센다》(`rule_induction`)는 그대로다. 신호 목록은 D-117·D-119로 넓어졌다.

**날짜:** 2026-09-07
**상태:** 확정
**관련:** D-088(경계 제안), D-089(목차), D-115(날짜 행 넘김), 浩齋辰巳日錄·天津談草·雲養集 눈가림 실측

### 무엇이 있었나

浩齋辰巳日錄의 「○+날짜」를 잡으려고 D-115에서 규칙을 보강했는데, 사용자가 되물었다 — 《책마다 이렇게
코드에 규칙을 넣을 것인가? 다음 책은 다른 표지를 쓸 텐데.》 맞는 말이다. D-088은 《표제 어휘·억제 목록은
문헌 설정(데이터)》이라고 정했지만, 그 설정을 **사람이 알아내서 적어야** 했다. 목차가 없는 책이 훨씬 많고,
연구자가 판식을 읽고 「談草」를 골라 적는 것은 프로그램이 할 일이다.

편성 탭도 입구가 셋(경계 제안·목차 감지 규칙/LLM·자동 편성)에 사이드바 「자동 트리」까지 있어 《어느 것을
눌러야 하는가》가 화면에 없었다.

### 결정

1. **규약은 전문에서 센다** — `core/rule_induction.py`. 코드에는 《글의 시작 표지는 책 안에서 되풀이된다》는
   사실과 신호를 세는 함수만 둔다. 후보 《신호 가족》(행머리 날짜·○+날짜·卷頭·짧은 행 끝 2자·행머리 글자의
   편중·짧은 행·행갈음·내려쓰기)마다 전문에서 나온 자리를 모으고 《횟수 × 간격의 고름 × 날짜 사슬》로 점수를
   매긴다. 《쪽마다 한 번, 같은 행 자리》에 되풀이되는 것(판심·엽수·인쇄소 도장)은 종이의 규약이라 버린다.
   OCR이 못 읽은 □는 어휘 후보에서 뺀다. 확정본(L4)이 없는 쪽은 OCR(L2)로 센다 — 규약을 세는 데는
   글자 몇이 틀려도 되지만 제안·적용은 L4만 읽는다는 D-088 원칙은 그대로다.
2. **결과는 데이터다** — `manifest.segmentation_rules`에 `signals`(날짜·권점·卷頭·짧은 행·행갈음·내려쓰기 스위치),
   `title_words`, `head_words`(행머리 어휘 — title_words의 행머리판), `furniture`(판심 행), `toc_llm`, `origin`
   (induced·manual)을 더했다. 빠진 스위치는 켜진 것이라 옛 규칙 파일과 호환된다. `propose_boundaries`는 이 스위치를
   따른다 — 신호를 《끄는》 길은 이것뿐이고, 코드에 책 이름은 없다.
3. **편성 탭은 흐름 하나** — 「경계 제안」을 누르면 ① 전문을 세어 《이 책의 신호》 목록을 체크박스(횟수·점수 막대·
   보기)로 보이고 ② 저장된 설정(없으면 권고)으로 후보를 보인다. 「후보 보기」는 체크 상태를 저장하고 다시 제안,
   「골라 적용」은 체크한 후보만, 「전부 적용해 새로 세우기」는 설정을 저장하고 `/segmentation/auto`로 개요를
   새로 세운다(확인창 없음 — Git으로 되돌릴 수 있고, 신호를 골라 놓고 누르는 단추다). 목차는 신호 목록의 첫 줄이다
   (체크·쪽 입력·「LLM으로 구조화」 스위치). LLM은 그 스위치와 어휘 줄의 「해제·본문에서 뽑기」 둘뿐이다.
   「목차 감지 (규칙)/LLM」 단추 둘과 「자동 편성」(쪽의 레이아웃 블록마다 경계 하나)은 없앴다.
4. **사이드바 「자동 트리」는 바로 가기로 남긴다** — 같은 서버 경로를 부르고, 저장된 규칙이 없으면 먼저 전문에서
   찾아(주 신호를 하나라도 권고했을 때만) 저장한 뒤 세운다. LLM은 되묻지 않고 저장된 `toc_llm`을 따른다.
   토스트가 《이 책의 규약을 찾아 저장했습니다: ○ 권점 + 날짜, 짧은 행이 「談草」로 끝남》처럼 무엇을 켰는지 말한다.
5. **권고의 문턱** — 주 신호는 가장 센 것과 그 40% 이상(횟수 4 이상). 행머리 글자는 《짧은 행 비율 ½ 이상》일 때만
   (「天」이 天津談草 표제와 본문의 「天下」에 같이 걸렸다). 보조 신호는 나온 만큼 켠다 — 혼자 후보를 만들지 않으므로
   켜 두어도 잘못 걸리는 것이 없고, 세 쪽짜리 표본에서 끄면 날짜 표제가 《긴 행》 감점으로 떨어졌다. 주 신호를 하나도
   못 골랐으면(표본이 작을 때) 주 신호는 기본값(켬)으로 두고 저장하지 않는다 — 확정본이 늘면 다음에 다시 센다.

### 실측 (눈가림 — 코드에 책 이름 없음)

| 책 | 상위 신호(점수순 — 《권고》라 적은 것만 자동으로 켜짐) | 도출 규칙으로 제안 |
|---|---|---|
| 浩齋辰巳日錄 93쪽본(OCR 77쪽 = L4 1쪽 + L2 76쪽) | ○+날짜 311(사슬 0.99), 행갈음, 날짜 32, 행머리 「有」 29(有詩 — 짧은 행 편중이라 권고) | L4 없음 |
| 浩齋辰巳日錄 65쪽본(L4 64쪽) | ○+날짜 482(사슬 0.97), 행갈음, 날짜 59, 행머리 「有」 20(권고) | 후보 615 · 채택 577 |
| 天津談草 208쪽 | 행갈음·짧은 행·내려쓰기, 날짜 63, 「談草」 25; 판심 「京城…」「取次…」 버림 | 재현 **36/36** · 정밀 36/43 (손 규칙 36/42) |
| 雲養集 1책(NDL) | 내려쓰기·짧은 행, 날짜 103, 행머리 「東」「右」「第」「御」「贈」, 卷頭 13 | 후보 224 · 채택 154 (목차 있는 책이라 자동 트리는 목차만) |

天津談草의 나머지 6건은 談略·同日 회차(CSV 누락 의심, D-088 표)와 「天」 1건이다.

### 한계

- 짧은 행만으로는 후보를 세우지 않는다. 시집처럼 《제목 = 짧은 행》이고 목차도 없는 책은 아직 규칙이 없다 —
  시의 마지막 행도 짧아서 짧은 행 하나로는 가를 수 없다. 통계로 안 갈리는 책은 LLM에 《시작 자리의 공통점》을 묻고
  정해진 패턴 종류로 받아 같은 설정에 넣는 길(계획 C)이 남아 있다.
- 신호 목록은 권 단위로 센다. 권마다 판식이 다른 책은 권마다 다른 설정이 필요하지만 규칙은 문헌 하나에 하나다.

## D-117: 규약 찾기는 층계다 — 목차 → 시각 → 텍스트 → LLM → 사람, 그리고 편성 탭은 답 한 줄

**날짜:** 2026-09-07
**상태:** 확정
**관련:** D-116(규약 도출), D-089(목차), D-115(LLM 표시 원칙), 네 책 눈가림 실측

### 무엇이 있었나

D-116의 도출기는 신호 가족 8종을 같은 점수식에 넣고 순위만 매겼다. 사용자가 물었다 — 《목차나 들여쓰기,
기호처럼 눈에 띄는 게 있으면 그걸 제일 먼저 포착하지 않을까?》 그리고 《목차가 있으면 목차를 맨 먼저 봐야 하지
않나?》. 맞는 말이었고, 코드는 그 순서를 반만 지켰다. 자동 트리는 고를 때 목차를 먼저 썼지만 **세기는 목차
쪽까지 전문을 다 셌다** — 운양집에서 권고된 행머리 「東」「第」의 보기가 총목(9~13쪽)의 행이었다. 목차의 짧은
행을 본문 규약으로 《배운》 것이다. 기호는 ○+날짜만, 내려쓰기는 보조로만 보아 《눈에 띄는 것》이 뒤로 밀렸다.

### 결정

1. **층계.** 사람이 책을 펼쳤을 때 보는 순서로 세고, 위 단이 확실하면 아래 단은 보조로만 남긴다.
   - 1단 **목차** — 목차 쪽을 찾고(규칙) 항목을 본문과 대조해 **80% 이상·3항목 이상**이면 목차가 규약. 여기서 멈춘다.
     목차 쪽은 아래 단에서 **세지 않는다.** 대조가 약하면 《목차 n항목 중 m 대조(약함)》을 답에 적고 내려간다.
   - 2단 **시각 신호** — 되풀이되는 기호(○뿐 아니라 한자·숫자·문자·구두점이 아닌 글자 전부 — `symbols`)와
     내려쓰기 단독(`indent_alone`). 기호 자리는 날짜가 없어도 후보가 된다(`symbol:X` 근거, +0.5).
   - 3단 **텍스트 패턴** — 날짜 문법, 짧은 행 끝 어휘, 행 첫머리 글자(D-116 그대로).
   - 4단 **LLM** — 사람이 「LLM에 묻기」 창에서 《시작 표지 묻기》를 고르면(못 찾은 책에서 특히). 기본은 표본 행
     (짧은 행·행갈음 뒤·내려쓴 행 ≤ 80줄)만 보내고 답은 **정해진 종류**(행머리 어휘·행끝 어휘·기호·없음)로만 받는다.
     표본 범위는 넷 — 《시작 자리 80줄》(기본) · 《+앞뒤 한 행》(제목인지 시의 끝구인지 문맥이 있어야 보이는 표지) ·
     《6쪽 통째》(행 중간 아무 데나 오는 「又」「按」처럼 자리에 규칙성이 없는 표지) · 《권 전체》(클라우드 모델용).
     보내기 전에 《N줄 · M자》를 창에 보인다(실행 게이트는 도구 층에 — 전역 규칙 11). 표면 표지가 아예 없는
     산문에서 모델에게 경계를 찍게 하는 것은 규약 찾기가 아니라 다른 기능이라 이 창에 넣지 않는다(사용자 합의
     2026-09-07 — 《UI가 복잡해지는 게 걱정》이라 선택 상자 하나와 크기 한 줄만 더했다). 모델이 경계를 찍지 않는다 — 《규칙
     후보》를 말하면 코드가 전문에서 세어(넷 이상·간격 고름) 되풀이되는 것만 신호 목록에 넣고, 켤지는 사람이 정한다.
     `POST /segmentation/signals/llm`.
   - 0단 — 사람이 찍는다.
   자동 트리(사이드바)와 「전부 적용해 새로 세우기」(편성 탭)는 같은 서버 경로로 1~3단을 돈다. 2·3단에서 규약을
   골랐을 때만 저장한다 — 목차는 규칙에 적을 것이 없고 제안 때마다 다시 본다. LLM 여부는 §4.
2. **《표지는 줄지어 오지 않는다》를 점수에 넣는다.** 가족의 자리 중 바로 앞 행도 같은 가족인 비율(adjacent)이
   0.5를 넘으면 덩어리(협주·두주·시 본문·목차)라 감점하고 규약으로 고르지 않는다. 내려쓰기 단독은 더 엄격하다
   (연속 0.2 이하·밀도 30% 이하) — 네 책 눈가림에서 내려쓴 행의 연속 비율이 0.4~0.5로 전부 덩어리였는데 0.5
   문턱을 통과해 천진담초 정밀도가 65/240으로 무너졌다.
3. **편성 탭은 답 한 줄.** 「경계 제안」을 누르면 《이 책의 규약: 시각 신호: 기호 「○」 217회 — 2단》 한 줄과 후보
   목록, 단추 셋(닫기·골라 적용·전부 적용해 새로 세우기)만 보인다. 신호 목록(체크박스)·목차 줄·어휘 더하기·
   참고·억제는 《자세히 · 고치기》에 접혀 있고, 층계가 잘못 골랐을 때만 펼친다. 0단이면 《자세히》가 열린다.
   **모델을 부르는 자리는 답 줄의 「LLM에 묻기」 단추 하나다.** 누르면 창에서 《목차 항목 구조화(설정, 목차 쪽
   텍스트만) · 해제·본문에서 표제 어휘 뽑기(표본 ≤60줄) · 시작 표지 묻기(표본 ≤80줄)》를 골라 「묻기」 한 번으로
   돈다. 처음에는 구조화 스위치·뽑기 단추·표지 단추 셋을 따로 두었고 표지 단추는 0단에서만 보였는데, 《단추가
   어디 있느냐》와 《LLM 단추가 여럿이면 헷갈리니 그렇게 하지 말라 했다》(사용자 2026-09-07)로 하나로 모았다.
   못 찾은 책(0단)이면 창의 《시작 표지 묻기》가 기본으로 켜져 있다. 저장된 설정이 이번 권고와 다르면(예: D-116 때 저장한 뒤
   층계가 바뀜) 답 줄에 「권고대로」 단추가 나와 체크를 권고로 되돌린다 — 저장은 「후보 보기」·「전부 적용」이 한다.
4. **사이드바 「자동 트리」는 언제나 LLM 없음.** 층계 1~3단(규칙)만 돌고 멈춘다. 저장된 `toc_llm`이 켜져
   있어도 부르지 않는다(`use_llm_toc: false`) — 배지 없는 단추가 모델을 부르면 《표시 없는 것은 LLM을 안 쓴다》
   (D-115)에 예외가 생기고, 그 예외를 설명하는 문장이 문서마다 따라다닌다. 목차 항목 구조화에 모델을 쓰려면
   스위치가 보이는 편성 탭에서 「전부 적용해 새로 세우기」를 누른다(클릭 하나 더 — 사용자 결정 2026-09-07,
   《긴가민가하지만 코드가 더 깔끔하다》). 규약을 이번에 새로 찾아 저장했을 때는 토스트에 답 한 줄(《이 책의
   규약: …》)을 함께 적는다 — 저장된 규칙으로 세운 때는 세지 않으므로 답 줄도 없다.

### 실측 (눈가림 — 코드에 책 이름 없음)

| 책 | 목차(1단) | 멈춘 단 | 답 | 도출 규칙으로 제안 |
|---|---|---|---|---|
| 浩齋辰巳日錄 93쪽본(L2 76쪽) | 없음 | 2단 | 기호 「○」 152회 · 「◯」 98회 | L4 없음 |
| 浩齋辰巳日錄 65쪽본 | 없음 | 2단 | 기호 「○」 217회 · 「◯」 158회 (+ 날짜·○+날짜 사슬 0.9↑ 함께 켬) | 후보 613 · 채택 580 |
| 天津談草 | 없음 | 3단 | 날짜 63회 · 「談草」 25회 | 재현 **36/36** · 정밀 **36/42** (손 규칙과 같음) |
| 雲養集 1책(NDL) | 9~13쪽, 102항목 중 **9 대조(약함)** | 3단 | 날짜 103회 · 행머리 「右」「御」「贈」 | 후보 178 · 채택 137 |

천진담초는 D-116(36/43)보다 좋아졌다 — 「天」이 short_frac 게이트로 빠지고 target 3단만 켜져 손 규칙과 같아졌다.
운양집의 목차 대조 9/102는 **별개의 문제**다(NDL 신자체·OCR 오독·葉 번호 꼬리) — 층계는 《약함》을 적고
텍스트 단으로 내려갔고, 자동 트리의 《목차 항목만 고르기》(toc_only)는 D-089 그대로라 트리는 목차 9 + 卷頭로 선다.
대조 자체를 손보는 것은 D-089의 후속이다.

### 한계

- 시집처럼 제목이 그냥 짧은 행이고 접두·접미 어휘도 기호도 없는 책은 4단(LLM)도 《없음》이라 답한다. 사람이
  찍은 자리들에서 규약을 다시 찾는 길(《찍은 것에서 배우기》)은 아직 없다.
- 기호 후보는 OCR이 기호를 어떻게 읽느냐에 달린다. 浩齋에서 ○·◯가 둘로 갈린 것처럼 변형 글자가 여럿이면 각각
  따로 세고 따로 켠다.
- 내려쓰기는 L2 bbox가 있어야 보인다. 텍스트 가져오기로 온 문헌은 2단의 내려쓰기를 못 본다.

## D-118: 사고를 끈 JSON 호출의 답이 JSON이 아니면 사고를 켜 한 번 더 — 모델 이름이 아니라 행동으로

**날짜:** 2026-09-07
**상태:** 확정
**관련:** D-074·D-083(사고는 기본 끔), D-114(Ollama 클라우드 모델), D-117 4단

### 무엇이 있었나

편성 탭 「LLM에 묻기」에서 `glm-5.3:cloud`를 고르자 《JSON 응답을 해석할 수 없습니다》가 났다. 소형 호출로
재현하니 이 모델은 `format: json`과 `think: false`를 받으면 **추론을 본문(response)에 영문으로 써 내려가고**
JSON을 내지 않는다(1024토큰을 다 쓰고 length로 끝). `think`를 안 보내면 추론이 `thinking`에 3,200자 쌓이고
본문이 빈다. `think: true`면 추론은 `thinking`으로 빠지고 본문에 `{"title_words": ["談草"], …}`가 온다.

우리 JSON 호출(목차 구조화·표제 어휘·시작 표지·교정 초안)은 D-083에 따라 사고를 끈다. 사고를 끌 수 없는
모델에서는 그 호출이 전부 실패한다.

### 결정

- Ollama 프로바이더의 `call`에서 **JSON을 강제했고 사고를 껐는데 답이 JSON으로 읽히지 않으면**, 사고를 켜
  같은 요청을 **한 번만** 더 보낸다. 판단은 답의 모양(`_looks_like_json` — 앞뒤 군말을 걷어 낸 뒤 파싱)이지
  모델 이름이 아니다. 기본은 여전히 사고 끔이고, 다시 부른 호출의 답도 JSON만이다(사고 텍스트를 본문으로 쓰지
  않는다는 D-083의 규칙은 그대로). 경고 로그로 어느 모델이 그랬는지 남긴다.
- 비용: 그런 모델에서만 호출이 한 번 늘고, 사고 토큰이 붙는다. 다른 모델은 바뀌지 않는다.
- 《행머리 ○》처럼 모델이 기호를 행머리 어휘로 답하면 기호 가족으로 합친다(verify_pattern) — 같은 것이
  신호 목록에 두 줄로 뜨지 않게.

### 한계

- 사고를 켜도 JSON을 못 내는 모델은 그대로 실패하고 화면에 《JSON 응답을 해석할 수 없습니다》가 남는다.
- 스트리밍 호출(`call_stream`)에는 넣지 않았다 — JSON 강제 호출은 모두 비스트리밍이다.

## D-119: 신호 《종류》를 코드에서 없앤다 — 발견기 하나: 어느 자리에 어떤 문자열이 편중되어 되풀이되는가

**날짜:** 2026-09-07
**상태:** 확정
**관련:** D-116(규약 도출), D-117(층계), 네 책 눈가림 실측

### 무엇이 있었나

D-116·D-117의 도출기는 《신호 종류》를 코드가 정했다 — 행머리 날짜·○+날짜·卷頭·행 첫머리 1자·짧은 행 끝 2자·
기호·내려쓰기 단독·판식 셋, 열한 가지. 값(有·談草·○)은 책에서 왔지만 《행 첫머리 1자를 본다》는 결정은 제가
세 책을 보고 고른 것이었다. 사용자가 세 번 물었다: 《이거 다 하드코딩 규칙이냐》, 《11종류가 특정 문헌에 과적합돼
보인다》, 그리고 《내가 말했는데 안 하고 넘어가는 건 시한폭탄이다》 — D-117에서 《종류를 없애고 발견기로》를 제안해
놓고 층계만 넣고 종류를 8 → 11로 늘렸기 때문이다.

### 결정

1. **코드에 남는 것은 셋.** ① 판식 물리(짧은 행·행갈음·내려쓰기·bbox), ② 발견기 하나 — 《자리 × 되풀이
   문자열》, ③ 층계 순서(목차 → 시각 → 텍스트 → LLM → 사람). 그 밖의 《종류》는 없다.
2. **발견기.** 자리는 셋: 행 첫머리(head)·행 끝(tail)·기호 뒤(after). 문자열은 《접은 글자》 1~4자. 접기는
   언어 지식이지 책의 규칙이 아니다 — 한자 수사 → N, 天干 → G, 地支 → Z, 그 밖은 그대로. 그래서 「二十八日」
   「十日」은 같은 꼴 《N日》이 되고 「一、」「二、」는 《N、》가 된다. 가족(자리, 꼴)마다 나온 행을 모아
   횟수(4↑)·**편중**(그 자리 횟수 ÷ 기대 횟수 = 전문 빈도 × 행 수 ÷ 글자 수, 3배↑)·간격의 고름·밀도·연속·
   판심(쪽마다 같은 자리)으로 고른다. 긴 꼴이 짧은 꼴의 80%를 설명하면 짧은 꼴을 버리고(「有詩」가 「有」를),
   같은 자리에서 행이 80% 겹치는 두 꼴은 점수 높은 쪽만 남긴다.
3. **문법은 《찾은 뒤의 판정》에만.** 찾은 꼴의 보기 행 중 80% 이상이 날짜 문법이면 `signals.date`, 기호 뒤가
   날짜면 `signals.mark`, 행 끝이 卷 이름이면 `signals.volume`으로 배정하고 같은 스위치로 판정된 꼴들은 하나로
   합친다(「翌日」「初N日」「同日」 → 《행 첫머리 날짜》 90회). 접은 글자가 든 꼴은 템플릿(`head_templates`·
   `tail_templates`), 아니면 어휘(`head_words`·`title_words`), 기호는 `symbols`. 저장 형식은 D-116·D-117 그대로.
4. **표제는 행마다 다르다.** 가족의 행들이(접은 글로) 절반 이상 같은 글이면 표제 규약이 아니라 판권·두주·되풀이
   표기다 — 天津談草의 「同」 54행(판권 문구 「同十一日」 13행 + 「同」 25행)이 그렇게 걸러졌다. 이 판정 없이는
   두주 후보가 날짜 사슬을 흐려 재현이 34/36으로 떨어졌다. 날짜뿐인 행 끝 꼴(《N日》 한 줄짜리 두주)도 표제
   규약이 아니다.
5. **3단 선택은 1위 점수의 60% 이상, 최대 여섯.** 40%로 두면 문집에서 31가족이 켜졌다.
6. 날짜 문법에 「同十一日」(같은 달의 11일)을 더했다 — 同은 《같은》이라는 말이지 책의 규약이 아니다.

### 실측 (눈가림 — 코드에 책 이름·글자 없음)

| 책 | 멈춘 단 | 발견기가 찾은 것 | 제안 |
|---|---|---|---|
| 浩齋辰巳日錄 65쪽본 | 2단 | 기호 「○」 217 · 「◯」 158 · 기호 뒤 날짜 325 · 행 첫머리 날짜 65 | 후보 615 · 채택 583 |
| 天津談草 | 3단 | 행 첫머리 날짜 67(是月N日·N月初N·N日海関·同N日) · 행 끝 「談草」 26. 「同」 54는 되풀이로 제외 | 재현 **36/36** · 정밀 **36/42** (손 규칙과 같음) |
| 雲養集 1책 | 3단(목차 9/102 약함) | 행 첫머리 날짜 90 · 행 끝 「共賦」 36 「韻」 24 「也」 25 · 행 첫머리 「右」 32 「同」 30 | 후보 305 · 채택 183 |

D-117의 열한 종류가 세던 것이 전부 발견기의 값으로 다시 나왔고, 종류 이름은 코드에 없다.

### 한계

- 발견기는 《되풀이되는 표면 문자열》만 본다. 시집처럼 제목이 그냥 짧은 행인 책은 여전히 4단(LLM)·찍기다.
- 「也」처럼 문장 종결이 행 끝에 몰리는 문집에서는 종결 조사가 규약처럼 보일 수 있다. 정답 색인이 없는 운양집은
  판단 보류 — 사용자가 《자세히 · 고치기》에서 끄면 된다.
- 접기 표(수사·干支)는 한문 고서의 언어 지식이다. 다른 문자 체계(한글·가나)의 책은 접기 표를 더해야 한다.

### 보정 (2026-09-08, Codex gpt-6-astra 교차검증)

Codex는 크레딧이 두 번 떨어져 수정은 못 했지만 결함 주장을 회귀 테스트 16개로 남겼다. 코드와 대조해 13건을
받고 3건은 설계 근거로 거절했다. 네 책 재현은 전후가 같다(36/36·36/42, 305/183, 615/583).

받은 것:
- **글자 목록이 하나 남아 있었다.** 행 끝 꼴을 버릴 때 `_DATE_FOLD_CHARS`(N月日初是同…)로 갈랐다 — 이 결정의
  §1을 어긴 것이다(「和而不同」의 「同」이 날짜 글자라는 이유로 버려졌다). 이제 《가족 행의 80% 이상이 행 전체가
  날짜 문법인가》로 판정한다. 날짜 문법은 `parse_date_head` 하나다.
- 판정 표본은 가족 **전체**다(앞 40행만 보면 책 앞쪽이 날짜, 뒤쪽이 어휘인 가족을 날짜로 잘못 판정한다).
  기호 뒤 가족은 한 행에 기호가 여럿일 때 **그 꼴이 붙은 자리만** 본다(「●又本文●初一日」의 「●又」가 뒤쪽 날짜로
  mark가 되지 않게).
- 발견기·제안기 모두 **접은 뒤에 자른다** — 원문 8·12자를 먼저 자르면 긴 수사(「一千二百三十四、」)가 《N》으로
  접혀 뒤의 「、」를 못 본다.
- `rules_from_signals`는 이번 셈에 안 나온 저장값(손으로 넣은 어휘)을 **보존**하고, 목록에 나왔는데 고르지 않은
  값만 뺀다. `rules_are_empty`는 템플릿만 있는 규칙도 《정한 것》으로 본다(안 그러면 자동 트리가 덮어쓴다).
- `verify_pattern`(LLM 후보 확인)은 발견기와 같은 `_solid`로 권고를 정한다 — 전에는 연속 비율을 안 봐서
  「又山」「又川」처럼 줄지어 오는 덩어리가 권고됐다. 「□」가 든 값은 거른다.
- 정렬에 id 타이브레이크(발견기 dict 순서에 결과가 달리지 않게), 편중은 전문에 없는 꼴이면 0, 행이 넷 미만이어도
  목차가 결정적이면 1단.

거절한 것(테스트는 《정한 행동》을 고정하게 고쳐 남겼다):
- **문법 가족에도 판심 필터를 적용하라** — 판심은 《쪽마다 한 번 같은 자리에 같은 글》이다. 날짜는 행마다 다른
  글이라, 한 쪽에 한 기사인 일기를 판심으로 버리게 된다. 밀도 문턱(`_solid`)은 문법 가족에도 그대로 적용된다.
- **월만 있는 날짜(「三月春」)도 되풀이 판정에 세라** — 같은 달의 시제를 판권의 《같은 날짜 되풀이》로 오판한다.
- **mark를 끄면 앞 열 끝 ○ 뒤의 행 첫머리 날짜도 사라져야 한다** — 행 첫머리에 온 날짜는 date 스위치의 것이다.
  mark를 끄면 ○ 보너스만 잃는다. 제안기 주석이 반대로 적혀 있어 고쳤다.

### 보정 2 (2026-09-08, Codex 2회차 — 층계 바깥의 층)

1회차가 발견기 안쪽을 봤다면 이번은 그 바깥 — 라우터·표본·판심·화면 문구다. Codex는 또 크레딧이 끊겼고
(140,812 토큰), 남긴 실패 테스트 여덟을 코드와 대조해 전부 받았다. 네 책 재현은 그대로다.

- **판심 판정이 층을 섞으면 틀렸다.** 「쪽 안 같은 자리」를 원본 행 번호로 견줬는데, L4는 빈 행을 세고 L2는
  세지 않는다. 확정본이 일부 쪽에만 있는 문헌(浩齋 93쪽본)에서 같은 물리 자리가 다른 번호가 되어 판심이
  안 걸렸다. 이제 《그 쪽에서 비어 있지 않은 몇 번째 행인가》로 견준다(`_page_ordinals`). 원본 번호는 좌표라
  고치지 않는다.
- **사람이 적은 목차 쪽은 항목을 못 읽어도 목차다.** 전에는 항목 추출이 실패하면 목차가 없던 일이 되어 그
  쪽의 짧은 행을 본문 규약으로 셌다. 1단의 뜻(목차를 배우지 않는다)에 어긋난다.
- **목차 대조는 한곳에서.** 라우터의 `_toc_signal_for`가 코어 `toc_signal`을 통째로 베껴 두고 있었다(대조·
  본문 제외·decisive 판정). 코어에 `toc_pages` 인자를 주고 라우터는 요청 필드만 옮긴다.
- **모델 오답이 500이 됐다.** `{"patterns": 1}`처럼 목록이 아닌 답에 `[:8]`을 걸어 TypeError가 그대로 올라갔다.
  이제 《patterns가 목록이 아닙니다》로 알린다. 문자열 답은 조용히 《못 찾음》이 되던 것도 오류로 바꿨다.
- **규칙 저장 실패도 500이었다.** `save_segmentation_rules`의 docstring은 《ValidationError는 호출한 쪽이
  400으로 바꾼다》고 적어 두었는데 자동 트리만 그러지 않았다. 어느 필드가 스키마와 어긋났는지 짚어 400으로 준다.
- **《앞뒤 한 행》 표본은 JSON 한 줄로.** 「앞 ／ ▶후보 ／ 뒤」는 원문에 같은 글자가 있으면 경계가 모호하다.
  `{"before","candidate","after"}`로 보낸다 — 글자 수가 약 1.5배가 되지만 이 범위는 기본이 아니고, 보내기 전에
  《몇 줄·몇 자》를 화면이 먼저 보인다(D-117 4단).
- **목차로 결정한 책에 《표지를 찾지 못했다》고 적었다.** 1단은 저장할 텍스트 규칙이 없는 것이지 실패가 아니다.

내가 함께 고친 것(Codex 지적 밖):
- 모듈 머리말이 아직 D-117의 《신호 종류》 표를 싣고 있었다 — 이 결정과 정면으로 어긋나는 설명이 코드 안에 남아
  있었다. 발견기와 판정으로 다시 썼다.
- 2단 문턱이 이름 없는 `0.4`였다(3단은 `_STAGE3_KEEP`). `_STAGE2_KEEP`으로 이름과 근거를 준다 — 기호의 이체
  (○ 217·◯ 158)를 함께 켜야 해서 3단보다 너그럽다.
- 요약 줄의 날짜 꼴 순서가 **실행마다 달랐다**(`sorted(set(...), key=-len)`은 길이가 같으면 집합 순서를 따른다).
  《긴 것 먼저, 같으면 사전순》으로 못 박았다.

### 보정 3 (2026-09-08, Codex 3회차 — 쓰는 길·목차)

앞 두 번이 《찾는》 쪽을 봤다면 이번은 《쓰는》 쪽이다 — 경계는 원본 저장소의 정본이라 여기서 잃으면
커밋을 되돌리는 수밖에 없다. Codex는 네 번째로 크레딧이 끊겼고(155,832 토큰), 남긴 실패 시험 여섯을
대조해 전부 받았다. 소스만 되돌려 여섯이 실제로 실패함을 확인했다.

- **앵커를 다시 찾을 때 행갈음을 넘지 못했다.** `anchor_text`는 개행을 빼고 저장하는데(`anchor_text_at`)
  `rematch`는 개행이 든 원문에서 그대로 찾았다. 그래서 확정본을 고쳐 행갈음이 달라지면 앵커가 《없다》가
  되어 경계가 통째로 `stale`이 됐다 — 다시 찾으라고 만든 기능이 정작 행이 바뀌었을 때 듣지 않았다.
  개행을 뺀 문자열에서 찾고 원문 오프셋 표로 자리를 되돌린다.
- **경계를 옮길 때는 중복 검사가 없었다.** `insert_boundary`는 《같은 자리·같은 층위》를 막지만
  (D-092, 운양집 77 → 148의 원인) `move_boundary`에는 그 검사가 없어, ▲▼로 다른 경계 위에 올려놓으면
  같은 자리에 경계가 둘 생겼다. 이제 거절하고 400으로 《다른 행으로 옮기거나 그 경계를 먼저 지우세요》.
- **적용이 반쯤 되면 있던 경계만 잃었다.** `/segmentation/apply`는 바꿔치기로 **먼저 지우고** 넣는다.
  구간 하나를 확정본에서 못 찾으면 지우기는 다 되고 넣기는 덜 된 채로 저장됐다. 이제 하나라도 못 찾으면
  아무것도 쓰지 않고 400으로 되돌린다(제안한 뒤에 확정본이 바뀌면 행 번호가 어긋난다는 안내와 함께).
- **해제가 개행 없이 붙으면 통째로 버려졌다.** `reference_excerpt`는 문단 단위로 고르는데, 웹에서 복사한
  해제는 문단이 하나라 그 하나가 예산을 넘어 전부 탈락했다 — 권별 서술이 뒤에 있는 해제에서 정작 필요한
  데가 사라졌다. 예산을 넘는 문단만 문장으로 쪼갠다.
- **행이 갈린 표제를 목차가 못 맞췄다.** 두 행을 이었을 때 표제와 **정확히** 같으면 첫 행을 경계로 삼고
  다음 항목은 둘째 행 뒤부터 찾는다. 대조 점수도 다시 재지 않고 후보의 점수를 쓴다.
- 「목차 항목 구조화」도 저장 전 해제를 쓴다(「시작 표지 묻기」와 같은 계약) — 모달의 《해제 N자를 함께
  보냅니다》가 세 선택지 모두에서 참이 된다.

내가 함께 고친 것:
- **「전부 적용해 새로 세우기」가 묻지 않고 다 지웠다.** 이 단추는 `replace="all"` — 이 권의 살아 있는
  경계를 손으로 넣은 것까지 지운다. 사이드바 「자동 트리」는 《단위 N개를 지웁니다. 계속할까요?》를 묻는데
  여기만 묻지 않았다. 같은 확인을 붙이고, 손으로 넣은 것도 지워진다는 말을 더했다.

### 雲養集 목차 9/102 — 알고리즘이 아니라 자료다 (2026-09-08 실측, D-089 후속)

D-119 표의 《목차 9/102 약함》을 직접 재 보았다. **정렬을 빼고 순서를 무시해도 천장이 21이다.**

| 유사도 문턱 | 본문 어딘가에 그만큼 닮은 행이 있는 항목 |
|---|---|
| 1.00 | 6 / 102 |
| 0.80 이상 | 12 / 102 |
| 0.60 이상 | 21 / 102 |

세 가지가 겹쳤다. ① **목차는 集 전체의 것이고 이 책은 1책뿐이다** — 「第三卷」「第十一卷」「第十五卷」
「第十六卷」의 본문이 여기 없다. ② **양쪽 OCR이 같은 제목을 다르게 읽었다** — 목차 「撃努集」 ↔ 본문
「撃蒼集」, 「松屋維詠」 ↔ 「松屋雑詠」, 「従斎集」 ↔ 「健斎集」. ③ 같은 제목이 목차에 두 번 나오는데
(「昇平館集」·「續昇平館集」) 본문 행은 하나뿐이라 순서를 지키는 정렬이 하나만 놓을 수 있다.

즉 대조기는 《있는 것》 12개 중 9개를 찾았다. 문턱을 낮추면 몇 개를 더 얻지만 ②의 OCR 오독과 ①의 없는
권을 아무 데나 붙일 위험이 같이 커진다. 정답 색인이 없으므로 **고치지 않고 한계로 적어 둔다** — 이 책에서
목차가 규약이 되지 못하는 것은 옳은 판단이고, 층계는 그래서 3단으로 내려간다.

## D-120: 판식(版式)은 글자가 아니라 좌표에서 읽는다 — 판심·두주는 종이의 규약이다

**날짜:** 2026-09-08
**상태:** 확정
**관련:** D-116(규약 도출)·D-117(층계)·D-119(발견기), KORMARC 300▼b

### 무엇이 있었나

발견기(D-119)는 《되풀이되는 문자열》만 본다. 그래서 종이의 규약에 두 번 걸렸다.

- **판심제를 못 잡는다.** 쪽마다 장차가 붙어 「浩齋辰巳日錄二」「…三」으로 달라지니 되풀이가 아니다.
  浩齋辰巳日錄 두 판 모두 판심 목록(`furniture`)이 **비어 있었다**.
- **두주를 표제로 센다.** 난외의 작은 주 「同日」「四月十三日」이 행 첫머리 어휘 후보로 올라왔다.
- 게다가 `furniture`는 **글자가 정확히 같아야** 걸린다. 天津談草의 판권 한 줄이 OCR에 따라
  「京城鍾路…」「京城縫路…」 등 여섯으로 갈려 여섯 항목으로 등록됐고, 일곱 번째 오독은 통과한다.

그런데 그 셋은 **자리와 크기로 한눈에 다르다.** 실측(2026-09-08, 浩齋65의 L2 좌표):
본문은 키가 같은 열이 139픽셀 간격으로 서고, 판심 자리만 678~1194픽셀(4.3배)이 벌어지며,
두주는 높이 47~100으로 본문 열(1730)의 **0.03~0.05배**다.

### 결정

`src/core/page_format.py`가 좌표에서 판식을 읽어 행마다 라벨(`body`·`pansim`·`margin`)을 붙인다.
발견기는 `body`만 세고, 화면은 무엇을 뺐는지 한 줄로 말한다. **행을 지우지는 않는다.**

1. **판심 = 열 사이가 유난히 벌어진 자리.** 본문 열의 중심을 늘어놓고 간격의 중앙값을 잰 뒤,
   그 2.5배를 넘는 자리를 접은 자리로 본다. 반엽 하나씩 찍은 스캔은 벌어진 데가 없어 None이 된다.
2. **《판식이 일정한 책》에서만 판정한다.** 판심이 쪽의 절반 이상에서 잡히고, 좌우 열 수의 으뜸 값이
   그 쪽들의 4분의 1 이상이어야 한다. 통과하지 못하면 **아무 라벨도 붙이지 않는다.**
   자신 없을 때 잠자코 있는 쪽이, 본문을 두주로 잘못 빼는 것보다 낫다.
3. **두주는 《아주 작고, 본문처럼 윗변에서 시작하지도 않는》 행.** 크기 문턱은 본문 열의 0.25배다 —
   0.6배로 자르면 D-117의 내려쓴 별행 표제(시집)와 天津談草의 「天津奉使縁起」가 함께 빠진다.
   실제로 첫 판이 그렇게 만들어져 天津談草 본문의 22%, 雲養集의 48%를 난외로 몰아냈다.
4. **코드에 책마다의 값은 없다.** 판심이 어디인지·열이 몇인지·본문 열의 키가 얼마인지는 전부 그
   책의 좌표에서 잰다. 문턱은 모두 《그 책에서 잰 값에 대한 비율》이다(D-119와 같은 원칙).
5. 좌표가 없는 행은 `unknown`이고 본문처럼 다룬다 — 텍스트로 가져온 문헌에서 아무것도 망치지 않는다.

### 실측 (네 책 눈가림)

| 책 | 판식이 일정한가 | 잰 행자수 | 뺀 행 | 제안 |
|---|---|---|---|---|
| 浩齋辰巳日錄 65쪽본 | **예** (61/64쪽에서 판심) | **반엽 10행** | 판심 자리 24 · 두주 83 | 615·583 (그대로) |
| 浩齋辰巳日錄 93쪽본 | **예** (73/77쪽) | **반엽 10행** | 판심 자리 9 · 두주 66 | L4가 1쪽뿐 |
| 天津談草 | 아니오 | — | 0 | 재현 36/36 · 정밀 36/42 (그대로) |
| 雲養集 1책 | 아니오 | — | 0 | 305·183 (그대로) |

**국립중앙도서관 KORMARC(KOL000019624)의 300▼b가 「四周雙邊 半郭 19.1 x 14.6 cm, 10行20字
註雙行, 上2葉花紋魚尾」다.** 좌표에서 잰 《반엽 10행》이 목록과 같다. 목록을 보지 않고 잰 값이므로
서로가 서로의 검산이 된다.

### 한계·다음

- 판심 띠 안에 든 행을 `pansim`이라 부르지만, 그중 일부는 판심제가 아니라 접은 자리 근처의 조각이다.
  라벨은 《판심 자리》라고만 말한다.
- 제안기(`propose_boundaries`)는 아직 이 라벨을 보지 않는다. 지금은 **규약을 찾을 때만** 뺀다 —
  그래서 네 책의 제안 수가 그대로다. 제안에도 반영할지는 실사용을 보고 정한다.
- `printing_info`(서지의 판식 칸)와 맞대어 검증하는 것은 다음 일이다. 지금 서고의 네 책은 그 칸이
  비어 있고, 파서도 국립중앙도서관 표기의 「註雙行」(注가 아니라 註)·「上2葉花紋魚尾」를 못 읽는다.

### ②·③ 목록과 맞대기 (2026-09-08)

D-120 ①은 좌표만 본다. Codex 교차검증(4회차)이 그 전제를 정확히 짚었다 — **《되풀이되는 넓은 틈》만으로
접은 자리를 확정할 수는 없다.** 반엽 하나씩 찍은 스캔에 빈 열이 규칙적으로 있으면 좌표가 같아 보인다.
그 반론을 코드로 없애는 대신 **독립된 근거를 들여왔다.** 목록(KORMARC 300▼b)의 행자수는 좌표와 무관하게
사람이 적은 값이라, 확인도 반증도 된다.

- **파서를 국립중앙도서관 표기까지 넓혔다.** 어미를 표로 나열하던 것을 조각의 조합(자리+향+잎 수+무늬)으로
  읽는다 — 나열표는 조합 하나가 빠질 때마다 못 읽고, 실제로 KOL000019624의 「上2葉花紋魚尾」가 통째로
  빠졌다. 「註雙行」(注가 아니라 註)도 읽는다. 기존 표의 출력은 그대로 재현한다.
- **서지 화면에서 판식을 붙여 넣는다.** 목록의 형태사항 한 줄을 그대로 넣으면 저장할 때 서버가 갈라
  담는다(파서가 한곳이라 화면과 어긋나지 않는다). 목록 레코드가 없는 필사본도 사람이 적어 같은 이득을 본다.
- **저장이 판식을 지운다.** 서지 저장 요청 모델에 `printing_info`·`publishing`·`extent`가 없어서, 화면에서
  제목만 고쳐도 그 셋이 사라졌다(`save_bibliography`는 받은 dict를 통째로 쓴다). 세 칸을 더하고, 보낸 칸만
  덮어쓰도록(`exclude_unset`) 고쳤다 — 화면이 모르는 칸은 지우지 않는다.
- **맞대기.** `compare_with_catalog`가 목록의 행 수와 좌표에서 잰 좌우 열 수를 견주어 한 줄로 답한다.
  어긋나도 고치지 않는다 — 어느 쪽이 틀렸는지는 사람이 판단할 일이고, 어긋났다는 사실 자체가 《이 문헌의
  OCR이 열을 놓쳤거나 붙였다》는 신호다. 편성 탭이 그 줄을 보인다.

실측(浩齋辰巳日錄 65쪽본, KOL000019624):

```
목록에서 갈라 담은 것 : 사주쌍변 · 19.1 × 14.6 cm · 반엽 10행 20자 · 주쌍행 · 상이엽화문어미
좌표에서 잰 것        : (10, 10)
맞댄 결과             : 같습니다
```

목록을 보지 않고 잰 값과 목록이 같다. 둘은 서로 독립이므로 이것이 검산이다.

### 판식 모듈 교차검증 (2026-09-08, Codex 4회차 — 크레딧 안에서 끝남)

일곱 건을 실패 시험 → 수정 순으로 받았다. 좌표가 뒤집히거나 넓이가 0인 행은 두주가 아니라 `unknown`으로
두고, 가로쓰기의 축·시작 변을 바로잡고, 길이·윗변 기준을 《긴 본문 후보》에서만 재고(두주가 많으면 기준이
오염된다), 같은 넓이의 틈이 둘이면 판심을 유보하고, 중복 좌표를 지우고 열을 세고, 판심 편차를 쪽 폭의
중앙값으로 잰다(좌표를 평행이동만 해도 판정이 뒤집혔다). 네 책 재현은 그대로다.

## D-121: 규칙 변경은 《재서 보이고 승인받는》 한 관문을 지난다 — 사람·통계·LLM이 같은 문으로

**날짜:** 2026-09-09
**상태:** 확정 (첫 단계만 구현)
**관련:** D-116~D-119(규약 도출), D-117 §4(모델의 말은 세어 확인한다)

### 무엇을 하려는 것인가

사용자가 여러 차례에 걸쳐 그린 그림은 이렇다. 편성은 책마다 사정이 너무 달라 체크박스만으로는
모자라니, **말을 주고받으며 단계적으로** 좁혀 가고 싶다. 그 대화는 두 방향이다.

- 시스템 → 사람: 「권점 기호 두 가지는 같은 것이니 합칩시다」
- 사람 → 시스템: 「談草로 끝나는 게 표제야」 — 연구자가 이미 아는 것을 말한다

두 방향은 결국 같은 것에 모인다. **`segmentation_rules`에 대한 변경 하나**다. 그래서 고리는 하나고
입구가 둘이다. 그리고 어느 입구로 들어오든 **같은 검산**을 받아야 한다 — 이 프로젝트는 이미 LLM의 말을
전문에서 세어 되풀이되지 않으면 버린다(D-117 `verify_pattern`). 사람의 말도 같은 예의로 대한다.

### 결정

`src/core/rule_preview.py`의 `preview_rule_change()`가 그 관문이다. 규칙 둘을 받아 제안을 각각 세고
견준다. **아무것도 저장하지 않는다.**

    후보 615 → 608 · 채택 583 → 575 · 빠지는 자리 8
    바꾸는 것: symbols −◯
    빠지는 자리 8: 12쪽 二 · 14쪽 十 · 17쪽 二十 …
    [이대로 적용]

말할 때의 규칙 둘:

1. **뜻 없는 차이는 말하지 않는다.** 목록은 《늘고 준 것》으로만 말한다 — 순서만 바뀐 것은 변경이 아니다.
2. **스위치는 《적힌 값》이 아니라 《듣는 값》으로 견준다.** 안 적힌 스위치는 켜진 것이므로,
   그대로 보이면 「None → False」처럼 사람이 못 알아볼 말이 된다.

### 단계

이번에 놓은 것은 **배관과 첫 입구**다.

- 배관: `preview_rule_change` + `POST /segmentation/preview` + 편성 탭의 「바꾸면?」(D-122에서 단추는 없앴다 — ③ 머리의 《바뀐 것》이 같은 관문을 자리로 견준다)
- 첫 입구: 화면의 체크 상태(사람이 손으로 고른 것)

남은 입구는 순서대로 이렇다. 셋 다 이 관문을 그대로 쓴다.

1. **사람이 말로**: LLM은 말을 규칙 변경으로 옮기기만 한다. 옮기지 못한 것은 **그대로 말해야 한다** —
   「권2부터는 卷頭로」(범위)·「날짜 앞에 ○가 있을 때만」(조건)은 지금 규칙으로 표현할 수 없다.
   조용히 비슷한 것으로 바꿔치기하면, 사람은 말했다고 여기는데 시스템은 다른 일을 한다.
2. **재서 아는 제안**: 기호 변이형 합치기 같은 것. 浩齋 실측에서 ○(217)과 ◯(158)을 합치면 간격의
   고름이 0.92·0.87 → 0.96으로 오른다 — LLM 없이 코드가 말할 수 있다.
3. **읽어야 아는 제안**: 「이 책은 일기라 날짜가 기사 경계다」·「「也」는 종결어미지 표제가 아니다」.
   여기서 LLM이 제 몫을 한다.

### 왜 《채팅으로 직접 고치기》가 아닌가

제안은 안전하고 실행은 위험하다. 모델이 경계를 직접 만들거나 지우면 D-117의 확인 관문과 D-092의
정본 계약이 함께 무너진다. 반면 **제안 → 코드가 셈 → 사람이 승인**은 지금 구조 그대로다. 채팅 화면은
이 관문을 감싸는 껍데기이지 그것을 대신하는 것이 아니다.

### 곁들여 고친 것

- 전역 이름 충돌: 이 저장소의 JS는 모듈이 아니라 전역 스크립트라, 파일이 달라도 이름이 겹치면 나중에
  읽힌 쪽이 이긴다. `_renderPreview`가 `punctuation-editor.js`의 같은 이름에 가려져 **아무 일도 일어나지
  않았다.** 새 전역 함수는 도메인을 붙여 짓는다(`_renderRulePreview`).

### 두 번째 입구 — 사람이 말로 (2026-09-09)

`src/core/rule_talk.py`가 연구자의 문장을 규칙 변경으로 옮긴다. 저장하지 않고 경계도 만들지 않는다 —
옮긴 결과는 `preview_rule_change`가 재고 사람이 승인한다(같은 관문).

- **모델은 정해진 칸 이름과 연산(add·remove·set)만 쓴다.** 아는 칸이 아니면 코드가 되돌린다.
- **옮기지 못한 말은 반드시 돌려준다.** 지금 규칙에는 범위도 조건도 없어 「권2부터는 卷頭로」·
  「날짜 앞에 ○가 있을 때만」을 표현할 수 없다. 비슷한 칸으로 조용히 바꿔치기하면 사람은 말했다고
  여기는데 시스템은 다른 일을 한다 — 이 대화에서 되풀이해 확인된 위험이다.
- **사람의 말도 세어 본다.** 어휘를 더하라는 말은 전문에서 몇 번 나오는지 함께 보인다. 0번이면 이
  책의 말이 아니다(오타이거나 다른 책의 기억). 버리지는 않고 사람이 보고 정한다.
- 화면은 「LLM에 묻기」 창의 넷째 선택지다 — **모델을 부르는 단추는 여전히 하나뿐**이다(D-117 §3). (D-122에서 ①의 칸으로 꺼냈다 — 흐름의 첫 자리이기 때문이다.)

### 화면 문구 걷어내기 (2026-09-09, 사용자 지적)

《이것저것 요소가 너무 많다》. 실제로 재 보니 편성 패널 347자, 「LLM에 묻기」 창 663자가 설명 문단으로
차 있었다. **보이는 글자는 《무엇》만, 《왜》는 툴팁으로** 옮겼다 — 편성 패널 145자, 창 200자.

화면에 찍히는 문장도 같이 줄였다. 「뺀 것」 줄이 네 마디를 이어 붙여 200자가 넘었는데, 수만 말하고
(「뺀 것 — 판심 문구 2가지 · 날짜뿐 1가지 · 판심 24행 · 두주 83행 · 반엽 10행 · 목록과 일치(10행)」)
어떤 행을 뺐는지는 툴팁이 보인다. `page_format.describe()`와 `compare_with_catalog()`의 문장도
짧게 고쳤다.

### D-121 후속 — 《바뀐 것》은 「적용」이 쓸 것에서만 센다 (2026-10-05)

**겪은 것.** 저장된 경계가 없는 권에서 ③의 《바뀐 것》이 《새로 잡히는 자리 27》이라 하는데 체크는 45였다
(확신 27 + 「판정 들이기」·손으로 체크한 애매한 후보 18). 《바뀐 것》은 저장된 경계가 없으면 **채택
후보(accept 대역)**를 《규칙으로 센 기준》과 견줬고, 「적용」은 **체크한 행**을 저장한다(체크 = 트리,
D-122). 같은 화면의 두 숫자가 다른 집합을 셌다. D-137 이전부터 있던 어긋남이고(escalate가 생긴
D-129부터), headless 확인에서 드러났다.

**고친 것.** `composition-editor.js::_planApply(data, checked, boundaries)` 하나가 《적용이 쓸 것》을
계산한다 — 구간(체크한 행 + 그 앞에 글이 남으면 「(앞부분)」)·지울 id(체크를 뺀 저장된 행)·새로 세움·지움.
`_renderDiff`(미리 보기)와 `_applyProposals`(요청)가 **둘 다 이것을 부른다.** 숫자는 서버와 같은 4칸 키
(쪽·행·글자·깊이, `_span_key`·`_boundary_key`)로 센다 — 그래서 《깊이만 바꾼 행은 새로 선다》·《첫 행의 체크를
빼도 「(앞부분)」이 같은 자리·깊이에 서서 지워지지 않는다》처럼 서버가 실제로 하는 일을 그대로 말한다.
《규칙으로 센 기준》(`proposeState.baseline`·`baselineKind`)은 없앴다 — 규칙이 바뀌면 후보가 다시 서고 새
자리의 체크로 드러나므로, 따로 들고 있던 기준은 《적용과 다른 숫자》를 만드는 일만 했다.

**체크만 숫자를 바꾼다.** 손 체크·「판정 들이기」·「저장된 판정 불러오기」·상위 N 손잡이는 체크를 바꾸므로
`_refreshApplyState → _renderDiff`로 바로 다시 센다. 「2차 아니오 숨기기」·「문턱 아래 보기」는 표시일 뿐이라
숫자가 그대로다.

**시험.** `tests/test_composition_apply_plan_js.py` — 화면 함수의 구간을 **진짜 apply 라우트**에 보내
`new`·`removed`·dry_run의 `would_create`가 미리 보기와 같은지 본다((a) 저장된 경계 없음 + 애매한 후보 체크,
(b) 저장된 경계 일부 해제 + 깊이 변경). headless(가짜 판정·소켓 가드·CTB_CONFIG_DIR 격리)에서도
(a) 미리 보기 40 = 쓴 경계 40, (b) +2·−3 = 서버 new 2·removed 3을 확인했다.

---

## D-122: 편성 탭은 ①②③ 한 흐름이다 — 단추 넷, 저장 자리 하나

**날짜:** 2026-09-09
**상태:** 확정
**관련:** D-088(경계 제안), D-116·D-117(규약 도출·답 한 줄), D-121(규칙 변경의 관문), D-092(경계가 정본)

### 왜

사용자가 새 화면을 직접 써 보고 한 말: 「되긴 되는데 처음 보는 사람한테는 어떻게 써야 할지 감이 안 올 것
같아. … 지금은 “그래서 이제 어딜 눌러야 되는 거지??”라는 느낌을 더 많이 준다.」 그리고 바라는 절차를
그대로 적었다 — ① 아는 것을 말로 넣는다(목차·제목이 없으면 없다고 먼저 전제하고 경계 표지가 무엇인지)
② 뽑힌 규칙 중 원하는 것만 체크 ③ 목록을 전체나 Shift 범위로 골라 **한 번에** 계층 조정(몇백 개를
하나씩은 비효율).

지난 화면(D-117 §3)은 《할 수 있는 것》을 다 늘어놓았다. 「경계 제안」을 눌러야 패널이 열리고, 머리에 단추
셋(닫기·골라 적용·전부 적용해 새로 세우기), 답 줄에 「LLM에 묻기」, 접힌 《자세히 · 고치기》 안에 「바꾸면?」
「후보 보기」, 후보 행마다 역할 select·깊이 input·「억제」. 저장 시점도 셋으로 흩어져 있었다(「후보 보기」가
규칙 저장, 「골라 적용」이 경계, 「전부 적용」이 둘 다 + 서버 auto). 각각은 이유가 있었지만 합치면 《지금
무엇을 해야 하는가》를 말하지 않는 화면이었다.

### 결정

한 패널에 번호 붙은 세 단계가 위에서 아래로 항상 보인다. **단추는 넷**: ①「말로 넣기」·「더 묻기…」,
②「후보 보기」, ③「적용」.

1. **① 이 책은 어떻게 나뉘나** — 탭을 열면 스스로 센다(`_startFlow`, 규칙만). 「찾은 규약: …」 한 줄
   아래에 《말로》 칸이 있다(D-121 두 번째 입구를 창의 넷째 선택지에서 여기로 꺼냈다 — 흐름의 첫 자리다).
   자리 표시자가 사용자가 말한 쓰는 법을 그대로 보인다: 《목차와 제목이 없다. 기사는 ○ 뒤의 날짜로 시작한다》.
   옮긴 것은 ②의 체크·손으로 넣은 행·참고 칸에 **바로** 들어가고(`_checkFromRules` — 처음 읽기와 같은 함수)
   ③이 다시 선다. 옮기지 못한 말은 그 아래 붉게 그대로. L4가 없으면 여기서 붉게 말한다.
2. **② 규칙 고르기** — 옛 《자세히 · 고치기》를 접기에서 꺼내 항상 펼친다. 「후보 보기」는 **저장하지 않는다**
   (propose 라우트는 규칙을 받기만 한다). 목차 줄의 체크가 곧 규칙의 `signals.toc`다(새 스위치 — 「목차가
   없다」는 전제를 규칙에 적을 자리. `_SIGNAL_KEYS`·스키마·rule_talk·propose·auto·preview가 다 같은 스위치를
   본다).
3. **③ 후보 고르기** — **체크(경계가 될 것)와 행 선택(한꺼번에 고칠 것)은 다른 상태다**(Codex 지적: 583개를
   체크해 둔 채 그중 12개만 골라 깊이를 바꿔야 한다). 행 클릭 = 선택, Shift = 보이는 순서로 범위, Ctrl = 하나씩.
   위 줄(붙박이)에서 역할·깊이·체크·해제·억제를 고른 행 전부에. 행의 역할·깊이는 글자로만(「기사 2단」).
   모든 상태는 index가 아니라 **자리 키**(`쪽:행:글자`)로 들어 규칙을 고쳐 다시 세어도 남는다.
4. **《바뀐 것》** — 저장된 규칙(없으면 권고)으로 센 채택 후보(`baseline`)와 지금 후보를 자리로 견주어
   《새로 잡히는 자리 N · 빠지는 자리 M》과 그 자리들을 ③ 머리에 보인다. 「후보 615 → 608」 같은 수만으로는
   자리가 바뀐 것을 못 잡는다(Codex 반대 의견을 받아들였다). 「바꾸면?」 단추는 없앴다 — 같은 관문이다.
5. **「적용」 하나가 저장한다** — 규칙과 경계를 **한 요청**으로(`/segmentation/apply`에 `rules`). 경계를 쓴
   뒤에 규칙을 저장하므로 경계가 실패했는데 규칙만 남는 일이 없다(두 요청이면 그렇게 된다 — Codex 지적).
   지울 수는 `dry_run`으로 먼저 세어 **실제 수**로 묻는다(《경계 584개를 세우고, 지금 경계 중 2개를 지웁니다》).
   같은 자리·깊이의 경계는 끼워 넣기가 옛것을 돌려주므로 역할만 바뀐 것은 옮겨 적는다(`role_changed`).
6. **낡은 후보는 적용하지 못한다** — ②의 칸이 후보를 셀 때와 다르면(규칙 JSON 견줌) 「적용」이 잠기고
   《규칙이 바뀌었습니다 — 「후보 보기」로 다시 세우세요》가 뜬다. 사람이 규칙을 고쳐 놓고 옛 후보를 적용하면
   《말한 것과 다른 일》이 된다.

없앤 것: 「경계 제안」 단추, 「닫기」, 「골라 적용」·「전부 적용해 새로 세우기」(→「적용」), 「바꾸면?」,
범례 문장, 「목차 항목만 ↔ 전부」 토글(→「전체」 체크박스), 행마다의 역할·깊이·억제, 《자세히 · 고치기》
접기, 창의 넷째 선택지. 《지금 경계》는 접이식 한 줄(수만).

### 잰 것

복사본 서고(浩齋 65) headless: ① 자동 셈 → ③ 583행. 행 2~6 Shift 범위 → 「선택 5」 → 깊이 3 「바꾸기」 →
다섯 행이 3단. 신호 하나 끄기 → 「적용」 잠김 → 「후보 보기」 → 후보 604 · 《빠지는 자리 12》(자리 목록 포함),
깊이 3단은 그대로 남음. 「말로 넣기」 《목차와 제목이 없다. 기사는 ○ 뒤의 날짜로 시작한다》 → 《목차 끔 · 짧은
행 끔》. 「적용」 → 확인창 《경계 584개를 세우고, 지금 경계 중 2개를 지웁니다》 → 584개. 콘솔 오류 0, 4xx 0.

### 한계·남긴 것

- 《규칙만 저장》은 없다 — 저장은 「적용」뿐. 사이드바 「자동 트리」는 저장된 규칙(없으면 다시 도출)으로
  서버가 세므로, ③에서 손본 체크·깊이는 재현하지 않는다. 손본 것을 남기려면 「적용」이다.
- 「전체」는 **보이는** 후보만(문턱 아래는 펼쳐야 든다). Shift 범위도 보이는 순서다.
- 《바뀐 것》의 기준은 이 화면에서 처음 센 후보(저장된 규칙 또는 권고)이고 「적용」이 기준을 옮긴다 —
  서버 `preview_rule_change`는 API로 남아 있되 화면은 자리 키로 직접 견준다.
- 협주(註雙行)·D-121 ③④(재서 아는 제안·읽어야 아는 제안)는 그대로 남아 있다.

### 같은 날 고친 것 둘 (사용자 보고 2026-09-09)

- **교정 탭 「일괄」 《실행》이 적용되지 않았다.** `apply_batch_corrections`가 쪽마다
  `L4_text/corrections/*.json`에 항목만 적고 **확정본 본문(`L4_text/pages/*.txt`)은 그대로** 두었다.
  교정 탭이 보고 편집하는 것은 그 본문이라 화면에는 아무 변화가 없었고, 미리 보기는 그 기록으로
  《이미 고친 자리》를 빼서 두 번째부터는 찾지도 못했다. 이제 본문을 고치고(`save_page_text`) 기록은
  덧붙이며, 미리 보기는 본문만 본다(글자가 남아 있으면 안 고친 것). 실행 뒤 보고 있는 쪽의 편집기를
  다시 읽어 옛 글로 되돌려 저장하는 일을 막는다. `tests/test_alignment_page.py::TestBatchCorrectionWritesL4`.
- **90° 회전에서 가로·세로 맞춤이 안 맞고 왼쪽이 잘렸다.** 회전은 래퍼의 CSS transform인데 transform은
  배치를 바꾸지 않는다 — 래퍼는 여전히 w×h 자리를 차지한다. 보정 마진의 부호가 반대여서(세로 +, 가로 −)
  배치 상자가 그림보다 좁아지고, 가운데 정렬(`margin:auto`)이 그 상자를 기준으로 하니 그림이 왼쪽의
  스크롤로 닿지 않는 자리로 밀려났다. 맞춤도 돌리기 전 크기로 재고 있었다. 이제 마진은
  `-(h−w)/2 (h−w)/2`(세로 쪽·가로 쪽 모두 같은 식), 맞춤은 돌린 뒤 모양(`_rotatedSize`)으로 재며, 돌리면
  맞춤을 다시 잰다. 돌린 동안은 왼쪽 정렬이다. 회전은 **저장하지 않는다** — 화면의 것이다. 저장하려면
  권마다 각도를 manifest에 두고 OCR·좌표(L2 bbox·앵커)도 그 각도로 돌려야 하므로 따로 결정할 일이다.

### Codex 구현 리뷰(2026-09-09)에서 고친 것

설계 브리프에 이어 diff도 Codex(gpt-6-astra)에 맡겼다. Important 6·Minor 2, 전부 실측 근거가 있어 반영했다.
① 억제한 자리의 체크가 남아 화면만 꺼지고 적용은 되던 것 — 다시 셀 때와 일괄 체크에서 억제 자리를 뺀다.
② 요청 중 규칙을 고치거나 문헌을 바꾸면 옛 응답에 새 지문이 붙던 것 — 요청 세대·문헌·권을 고정하고
지문은 **보낸 입력**(규칙 + 목차 쪽)으로 만든다(`_formDigest`). ③ 「말로 넣기」가 바꾼 `min_confidence`·
`furniture`가 폼을 거치며 저장본 값으로 되돌아가던 것 — 초안 규칙(`signalState.draft`)을 바탕으로 쓴다.
④ 목차 쪽 칸을 고쳐도 캐시된 목차로 세던 것 — 칸이 바뀌면 다시 찾고 지문에도 든다. ⑤ 대조 0건인 책에서
preview는 목차 쪽을 본문에 넣고 propose는 빼던 것 — 둘 다 《항목이 있으면 뺀다》. ⑥ `dry_run`이 실패해도
확인 없이 적용하던 것 — 세지 못하면 멈춘다. Minor: `indent_alone`만 켠 저장본을 화면이 권고로 덮던 것,
죽은 분기·옛 안내 문구. 남긴 것: 경계 저장과 규칙 저장은 한 요청이지만 **원자적이지는 않다**(경계 커밋 뒤
규칙 저장 실패는 경고로 알린다).

사용자 질문 《말로 물을 땐 LLM 뭘로 선택하는 거야?》(2026-09-09) — 모델 드롭다운이 「더 묻기…」 창 안에만 있어
「말로 넣기」만 쓰는 사람은 무엇이 도는지 볼 수 없었다. 두 단추가 공유하는 조건이므로 ①의 단추 줄로 옮겼다.

### v1.4.0 뒤 실측(2026-09-10) — 《세는 중》 36초의 자리

릴리스 뒤 설치본에서 탭을 열고 ③이 뜨기까지 10~36초가 걸렸고, 헤드리스 검증은 90초 안에 행을 보지 못했다.
JS 긴 작업은 0이었고 전부 서버였다. 원인은 규칙이 아니라 **행 수집**: `collect_document_lines`가 권의
전체 쪽(196)을 돌며 쪽마다 `get_corrected_text` → manifest 4번 읽기 + `resolve()` 3번을 했다. 확정본은
20쪽뿐이었고, 편성 탭은 이 수집을 《내용 트리·경계 목록 둘·신호·목차·후보》 여섯 요청에서 되풀이했다.
고침: 확정본 파일이 없는 쪽은 열지 않는다(파일이 없으면 빈 글로 버려지므로 결과는 같다 — 행·후보·트리의
지문 동일 확인). 수집 2.5초 → 0.1초, 탭 클릭에서 후보까지 0.8초. 규칙 도출(`induce_signals`) 자체는
0.09초였다 — 《느리면 알고리즘부터 의심》이 틀렸던 사례. 남긴 것: 쪽마다 manifest를 다시 읽는
`get_corrected_text`의 구조는 그대로다(확정본이 많은 권은 여전히 쪽 수에 비례한다).

---

### 덧붙임(2026-09-11) — 해제 칸을 ①로 합침 · 못 찾은 목차 항목 찾아 넣기 · ③의 말

사용자: 「해제 넣는 칸을 굳이 따로 두지 말까? "이 책은 어떻게 나뉘나"에 해제 등 자연어로 된 규칙을 모두 쓰라고
하는 게 나으려나」 — 그리고 「'체크'랑 '선택'이 별도인 거 이해하는 데 시간이 좀 걸렸어」, 「"목차에는 있으나
본문에서 못 찾음" 부분은 해당 부분 찾아서 경계 후보로 삽입할 수 있도록」.

1. **해제 칸은 없다 — ①의 칸 하나.** 해제(`reference_text`)는 세 LLM 경로에 《판단에만 쓸 것》으로 들어가는
   참고였고, 「말로 넣기」는 지시를 규칙으로 옮기는 입구였다. 둘을 다른 칸에 두는 유일한 이유는 《남의 서술과
   내 지시를 모델이 구분 못 한다》는 것인데, 그 위험은 이미 D-121의 관문이 막는다 — 어떤 변경도 ③의 《바뀐 것》을
   지나 「적용」을 눌러야 저장된다. 그래서 ①의 칸에 해제를 붙여 넣고 그 위나 아래에 《어떻게 나뉘는지》를 쓰게
   했다. 저장은 전처럼 `reference_text`(「적용」). rule_talk에는 《책 소개는 참고로만 읽고 나뉨을 말한 문장만
   옮기며, 소개 문장은 unsupported가 아니라 note 한 줄》을 더했고, 12,000자를 넘으면 양끝을 남기고 가운데를
   줄인다(`squeeze_said` — 사람이 쓴 문장은 맨 위나 맨 아래에 온다). 옮기지 못한 말이 넷 이상이면 접어 보인다
   (돌려주되 화면을 덮지 않는다). ②의 해제 칸과 「더 묻기…」 창의 「해제 칸으로」 단추는 없앴다 — 그 단추가
   생긴 이유가 《해제가 딴 데 있어서》였다. 화면에서 「해제」라는 말이 사라졌다.
2. **못 찾은 목차 항목은 찾아 넣는다.** `align_toc_to_body`는 순서를 지키고 0.6 이상만 받으므로 OCR이 제목을
   틀렸거나 순서가 어긋난 항목은 《못 찾음》으로만 남았다. 이제 propose 응답의 `unmatched[].near`에
   `locate_title`(느슨한 유사도 0.35↑·행 안 포함 0.8·순서 무시) 상위 3행이 오고, ③ 위의 노란 상자에서
   제목 칩 → 비슷한 행 → 「여기서 시작」을 누르면 그 자리가 ③의 후보로 선다(체크된 채, 표지 《목차·찾아
   넣음》, 확신도 0.6, 역할은 목차 층위대로). 같은 항목은 한 자리만이고, 「후보 보기」로 다시 세어도 남는다
   (`proposeState.located`, D-125의 LLM 답과 같은 방식). 자동으로 경계가 되지는 않는다 — 저장은 「적용」.
   비슷한 행이 없으면 그렇게 말하고 사이드바 「경계 넣기」를 가리킨다.
3. **③의 말.** 「체크」·「해제」 단추는 「☑ 경계로」·「☐ 경계에서 빼기」로, 「전체」는 「전체 ☑」로, 머리에
   《☑ = 경계가 됨 · 행을 누르면 골라서 한꺼번에 바꿈》 한 줄을 붙였고, 고른 행이 있으면 《고른 행 N개 — 오른쪽
   도구가 이 행들에 듭니다》로 말한다. 「해제」는 解題와 《체크 해제》로 같은 화면에서 두 뜻이었다.

### 덧붙임 2(2026-09-11) — ③은 《지금 경계 + 새 후보》다 · 도구는 누른 행 옆에

사용자가 닫았다 다시 연 화면을 보였다: 사이드바 「내용」에는 경계 27개(목차·LLM 구조·찾아 넣은 것)가 있는데
③에는 규칙이 잡은 행머리 꼴 후보만 서 있었다. 《구조를 통째로 묻기》의 답과 「여기서 시작」은 저장하지 않으므로
닫으면 사라지고, ③은 규칙으로 새로 센 목록이었기 때문이다. 이 상태에서 「적용」을 누르면 《전에 제안으로 만든
경계 중 이번 체크에 없는 것》을 지우므로, 확인창의 《지금 경계 중 20개를 지웁니다》를 무심코 지나면 세운 것을
잃는다. 사이드바와 ③이 다른 것을 보이는 화면은 《어딜 눌러야 하나》(D-122)에 답하지 못한다.

1. **③의 바탕은 저장된 경계다.** 후보를 셀 때 이 권의 살아 있는 경계를 읽어(`compState.currentBoundaries`)
   ③에 먼저 세운다 — 같은 자리의 후보가 있으면 그 행에 《지금 경계》 표지를 얹고 제목·역할·깊이는 저장된 것
   (사람이 확정한 것)으로, 없으면 행을 더한다(확신도 100%, 손으로 넣은 것은 《손으로 넣음》 표지). 저장된 행은
   처음부터 체크돼 있고, 새 후보는 저장된 경계가 하나라도 있으면 체크 없이 선다. **아무것도 안 건드리고
   「적용」하면 아무 일도 없다.** 닫았다 열어도 ③과 사이드바가 같다.
2. **《바뀐 것》은 저장된 경계와 견준다** — 저장된 경계가 있으면 《체크한 것 vs 저장된 것》으로 《새로 세울
   자리 N · 지울 자리 M》이고, 체크를 바꿀 때마다 다시 센다(적용하면 정확히 그것이 일어난다). 경계가 없는
   책은 전처럼 규칙 기준이다.
3. **「적용」은 지목한 것만 지운다** — `replace="listed"` + `drop`(체크를 뺀 저장된 행의 id). 손으로 넣은 것도
   체크를 빼면 지워지므로 「손으로 넣은 경계도 정리」 체크박스는 없앴다. 행 목록에 없는 자리(목차 쪽 등)의
   경계는 ③에 서지 않고 건드리지도 않는다. dry_run이 《새로 설 수》(`would_create`: 같은 자리·층위에 살아
   있는 경계가 없는 구간)를 세어 확인창이 《새로 N개를 세우고 M개를 지웁니다》로 말하고, 응답의 `new`가 실제로
   새로 선 수다(같은 자리를 다시 보낸 것은 세지 않는다). 커밋도 새로 선 것·지운 것·역할 바뀐 것이 있을 때만.
4. **도구는 누른 행 아래에.** 위 줄의 붙박이 도구 대신, 행을 누르면 그 행 바로 아래 한 줄로 《이 행에: 역할·
   깊이·바꾸기·☑ 경계로·☐ 경계에서 빼기·억제》가 뜨고, Shift·Ctrl로 여러 행을 잡으면 《고른 N행에:》가 된다.
   같은 요소를 DOM에서 옮기므로 단추의 이벤트는 그대로다(목록을 다시 그리기 전에 보관함으로 되돌린다).
   《선택》이라는 상태를 배우지 않아도 《누르면 고칠 수 있다》만 알면 된다.
5. **발이 행을 덮는다.** 실제 브라우저(720px 창)에서 《도구가 안 뜬다》(사용자 보고) — 붙박이 발(「적용」 줄)이
   마지막 보이는 행을 덮어 그 행을 누르면 발이 받았고, 도구가 그 행 아래 서면 발 밑에 가려졌다(headless 900px에서는
   위쪽 행만 눌러 못 봤다). 목록 끝에 발 높이만큼 여백을 두고, 도구는 `scroll-margin`을 알고 `scrollIntoView`로
   발·머리 줄 위로 굴려 보인다. 내장 브라우저에서 행 클릭 → 도구 588~613px, 발 627px — 가리지 않음을 확인했다.
   **진짜 원인은 따로 있었다**(사용자가 두 번째로 보고): 도구 요소를 고른 행 아래로 《옮겨》 두는데, 「후보 보기」·
   `_startFlow`·오류 경로가 목록을 `innerHTML`로 다시 쓰면서 그 안의 도구까지 지웠다 — 그 뒤로는 《고른 행 1개》만 뜨고
   도구는 영영 없었다. 목록을 비우는 세 곳이 먼저 도구를 보관함으로 거두고, `_ensureRowTools`가 없어진 도구를 원본
   markup으로 다시 만들어 손을 단다(안전망). 헤드리스 회귀: 「후보 보기」 뒤·「여기서 시작」 뒤·도구를 일부러 지운 뒤
   모두 행을 누르면 도구가 선다(`ui_d122_add2.py`).
6. **「단위 손보기」는 고른 기사를 잡는다.** 사용자: 《기사 단위 하나를 선택하면 그 안에서 더 작은 조각을 나눠야 하지
   않나》. 쪼개기는 이미 《원본 기사 안에 한 단 깊은 조각 경계를 넣는 일》이었지만(D-092), 사이드바 「내용」에서
   고른 것과 이어져 있지 않았고 패널의 「쪼개기」 단추는 창이 닫혀 있으면 아무것도 못 했다. 이제 `unit-selected`가
   그 기사를 손보기 대상으로 잡아 제목에 《고른 기사 #3 「…」 → 「쪼개기」로 그 안을 나눕니다》로 보이고, 단추가
   그 기사의 쪼개기 창을 연다(탭을 늦게 열어도 기억했다가 잡는다).

## D-123: 회전은 권의 속성이다 — 옆으로 스캔된 책은 돌린 이미지가 좌표계다

> **일부 바뀜(2026-10-11 정리)**: 권의 `rotation`·L2·L3 도장·출력 /Rotate는 그대로다. 회전은 D-126에서 쪽 범위(`rotation_ranges`)로도 넓어졌다.

**날짜:** 2026-09-10
**상태:** 확정
**관련:** D-087(L2 image_width 배율), D-068(텍스트 레이어 산출물 검사), D-065(OCR 백업)

### 왜

옆으로 스캔된 책(족자·가로형)이 있다. 지금까지 회전은 뷰어의 CSS transform일 뿐이라 서버는 몰랐고,
OCR은 누운 이미지를 받아 깨졌다 — 엔진은 글자가 바로 선 것을 전제하므로 세로쓰기 책을 90° 누인 채로
넣으면 세로 열이 가로 줄로 검출되고 글자마다 90° 돌아가 인식이 무너진다. 사용자 결정: 회전을 저장하고
OCR도 돌린 이미지로 한다. 그러면 회전은 《화면 설정》이 아니라 **권의 속성**이고, 그 뒤의 모든 좌표
(L2 bbox·L3 레이아웃·앵커·내보내기)는 돌린 이미지를 기준으로 해야 한다.

### 결정

1. `manifest.parts[].rotation` ∈ {0, 90, 180, 270} — 《바로 세우려면 시계 방향으로 몇 도》. PDF /Rotate·
   PDF.js와 같은 부호다. 없는 옛 manifest는 0으로 읽는다(스키마 default는 런타임 값이 아니다).
   `core.document.part_rotation()`이 유일한 읽기 자리, `set_part_rotation()`이 쓰기(스키마 검증·원자적).
2. **서버의 쪽 이미지는 돌린 것이다.** `load_page_image_from_pdf`가 manifest를 읽어 PIL로 돌린다
   (`rotate_page_image` — PIL은 반시계가 양수라 부호를 뒤집는다). 개별 이미지 파일 경로·LLM 썸네일·
   레이아웃 감지 이미지도 같은 함수를 지난다. `native_render_scale`은 넓이와 긴 변으로 재므로 회전에
   불변이다.
3. **L2·L3에 `rotation` 도장을 찍는다.** 크기만으로는 180°나 정사각형의 90°를 가를 수 없다(Codex 지적).
   도장이 지금 회전과 다르면 파이프라인은 레이아웃을 늘여 쓰지 않고 거부하고(《다른 회전에서 만들어졌습니다》),
   부분 재OCR은 옛 L2를 섞지 않으며, 낡음 판정(`layout_changed_since_ocr`)이 재실행 대상으로 잡는다.
   **지우지는 않는다.**
4. **화면은 PDF.js `rotation`으로 그린다** — 캔버스 좌표가 곧 돌린 이미지 좌표라 오버레이·앵커가 그대로
   맞는다. 뷰포트를 만드는 곳(그리기·맞춤·레이아웃 편집기·OCR 저장)이 모두 `pdfViewport()` 하나를 쓴다.
   툴바 ↺↻은 임시(CSS)이고, 「저장」이 (저장값+임시값)을 권에 적은 뒤 CSS를 명시적으로 푼다. 임시 회전의
   마우스 좌표 되돌리기(`_canvasCoords`)는 AABB 폭·높이 바뀜을 먼저 되돌린 뒤 배율을 곱한다 — 전에는
   순서가 반대라 비정사각형에서 틀렸다.
5. **저장 단추는 먼저 묻는다** — `GET …/parts/{part}/rotation`이 L2·L3가 있는 쪽의 합집합 수를 주고, 있으면
   《N쪽은 다시 OCR해야 합니다 (지우지는 않습니다)》로 확인한다. `PUT`이 저장하고 커밋한다.
6. **텍스트 레이어 PDF는 출력 복사본의 /Rotate를 올린다** — 다른 뷰어에서도 저장한 방향으로 열리고, 표시
   공간이 곧 L2 좌표계가 된다. 글자는 표시 공간에서 자리를 잡고 `derotation_matrix`로 쪽 공간에 옮기며,
   글자 방향은 줄마다 TextWriter의 morph(그 점 둘레, 회전 부분의 역행렬)로 세운다. 부호는 실제 PDF에서
   잰 시험이 고정한다(M은 거꾸로 섰고 ~M이 맞았다). `_ink_check`도 bbox를 `rotation_matrix`로 옮겨 잰다.
   원본 L1은 그대로다.

### 잰 것

- `tests/test_part_rotation.py` — PIL 왕복으로 `unrotate_point` 부호 고정, 돌린 이미지 크기, 옛 manifest 0,
  옛 L3 거부, 낡음 사유, 내보내기 산출물에서 글자 자리·방향·잉크 비율(> 1.5).
- headless(복사본 서고): 임시 90° → 「저장」 → 캔버스가 PDF.js 회전으로 다시 그려지고 CSS transform이
  풀리며 라벨 《저장 90°》, 다른 쪽에서도 유지, 되돌려 저장.
- 복사본에서 ndlkotenocr 1쪽: L2·L3에 rotation 90, 돌린 크기(4000×2799·1661×1162)로 저장. 글은 세로쓰기를
  누인 채 읽은 것이라 당연히 틀렸다 — 회전은 《세우는》 쪽으로 저장해야 한다는 뜻이다.

### 한계

- 회전을 바꾸면 옛 L2·L3는 화면 오버레이에 그대로 그려질 수 있다(거부는 파이프라인·낡음 판정에서만).
  사용자가 확인창의 《다시 OCR》을 따르는 것이 전제다.
- OCR 도중 회전을 바꾸면 L2 도장은 저장 시점의 manifest 값이다 — 작업 시작 시점 값을 들고 다니지는 않는다.
- 텍스트 레이어 가져오기(`text-import/from-text-layer`)는 원본 PDF의 좌표를 읽으므로 회전과 무관하다.

---

## D-124: みんなで翻刻OCR(honkoku-ocr-py)을 엔진으로 — くずし字는 인쇄 판본과 다른 모델이 읽는다

**날짜:** 2026-09-10
**상태:** 확정
**관련:** D-043(NDL古典籍OCR-Lite), D-086(쪽 전체 검출 → 블록 배정), D-123(회전한 이미지가 좌표계)

### 왜

사용자 요청. NDL 계열은 인쇄·판본에 강하고, 붓으로 흘려 쓴 くずし字·변체가나 필사본은 橋本雄太의
「みんなで翻刻OCR」(브라우저판, CC BY 4.0, 본문 plain micro CER 0.075 공표)이 낫다. mkpoli의
[honkoku-ocr-py](https://github.com/mkpoli/honkoku-ocr-py)(MIT, 0.3.0)가 같은 가중치(kuzushiji v18)를
Python/onnxruntime으로 옮겨 `OCR().process(image)` 한 줄로 행 좌표(원본 이미지 좌표)·읽기 순서·표기를 준다.
행 검출기가 NDL古典籍OCR-Lite와 같은 RTMDet-s라 두 엔진의 결과를 행 단위로 맞댈 수 있다.

### 결정

1. `src/ocr/honkoku_engine.py` — `engine_id="honkoku"`, 쪽 단위 인식(`recognize_page`: 검출 → XY-Cut →
   인식 → `match_lines_to_blocks`)과 블록 크롭 인식. 레이아웃 탐지는 제공하지 않는다(행만 찾고 블록 종류를
   가르지 않는다 — NDL 엔진의 몫). 등록 순서는 NDL古典籍OCR-Lite 다음, NDLOCR-Lite 앞.
2. **저장하는 글은 원문 글자뿐이다.** 라이브러리의 `plain`은 태그만 벗겨 후리가나 읽기까지 본문에 잇는다
   (실측 「化物（ばけもの）」→「化物ばけもの」). `body_text(raw)`가 루비는 밑글자만, 返り点·送り仮名는 버리고,
   割書는 좌우를 잇고, 縦点은 「ー」로 둔다. Koji 기법 전체는 행의 `koji` 칸에 남긴다(스키마의 행은
   additionalProperties). 글자 신뢰도는 행 검출 신뢰도로 대신한다(모델이 글자 확률을 내지 않는다).
3. 설치는 `uv sync --extra honkoku`(honkoku-ocr-py, onnxruntime ≥1.21, onnx). 모델 289MB는 첫 사용 때
   받아 SHA-256을 대조한다. 장치는 `HONKOKU_OCR_DEVICE`, 없으면 onnxruntime에 CUDA 프로바이더가 있을 때만 cuda.

### 잰 것

.venv에서 실제 모델로 1쪽(1163×1661px, 인쇄 일본어 교재 — くずし字가 아니라 품질은 뜻이 없고 배관만 본다):
모델 받기 28초, 처리 85.6초(encoder fp32 67초·decode 11초), 행 30개, 좌표는 원본 크기 그대로.
`tests/test_ocr_honkoku.py`가 대역으로 행 → 블록 배정·본문 추출·좌표 변환·등록 순서를 고정한다.

### 한계

- CPU에서는 한 쪽에 1분 넘게 걸린다(fp16 encoder를 CPU가 fp32로 돌린다). GPU가 없는 PC에서는 권 전체보다
  쪽 단위로 쓰는 것이 맞다.
- honkoku-ocr-py의 CER은 미공표(브라우저판과 encoder 정밀도·보간이 달라 《행에 따라 다르다》고 적혀 있다).
  우리 책으로 재지 않았다 — `scripts/eval_cer.py`로 L4 확정본이 있는 권에서 재면 된다.
- Codex 교차검증은 생략했다 — 워크스페이스 크레딧 소진(2026-09-10).

### 설치 선택지 (같은 날 덧붙임)

처음 커밋은 엔진과 문서만 넣고 **설치 길을 빠뜨렸다**(사용자 지적). 설치 자리는 넷이다 — 앱 안 「설치」
단추(`core/extras.py` KNOWN_EXTRAS, probe는 `honkoku_ocr` — onnxruntime만 보면 고서 엔진을 깐 PC에서
《깔려 있다》고 잘못 말한다), `install.ps1`·`install.sh`의 4번 선택지(고서·일본어·くずし字 + 모델 미리
받기 `honkoku-ocr --download`), `CTB-Setup`의 라디오 단추와 `--pick 4`, 안내서 §2의 `uv sync --extra honkoku`.

실측(2026-09-10): `scripts/build_installer.ps1`로 CTB-Setup.exe(12MB)를 다시 빌드하고 `CTB_SETUP_ZIP`을
main 아카이브로 두어(기본값은 v1.3.0 태그 zip — 4번이 없는 옛 install.ps1을 받는다) 격리 폴더에
`--auto --pick 4`로 돌렸다. 시작 13:02:49 → 종료 13:04:06(캐시된 휠·모델 덕에 77초), 종료 코드 0,
128 패키지(honkoku-ocr-py 0.3.0·onnx·onnxruntime 1.24.2 + PaddleOCR 스택), PaddleOCR·みんなで翻刻 모델
넷 SHA-256 대조, 설치된 .venv에서 엔진 목록에 honkoku가 사용 가능으로 뜨고 앱 안 extras 상태도 셋 다
깔림·기록됨. 다음 릴리스에서 `ZIP_URL`의 태그를 올려야 배포판이 이 선택지를 받는다.

---

## D-125: 구조를 통째로 묻기 — 모델은 위치를 만들지 않고 고르기만 한다

**날짜:** 2026-09-10
**상태:** 확정
**관련:** D-117(4단 LLM은 표본만·답은 정해진 종류), D-121(규칙 변경의 관문), D-122(①②③ 한 흐름), D-092(경계가 정본), D-094(찍은 자리 → 행·글자)

### 사용자 요청

《OCR된 텍스트만 내보내기 해서 LLM에게 재구조화해 달라고 하면 훨씬 잘 할 것 같다. 그걸 CTB 안에서, 내보내기와
달리 **기존의 이미지-문자열 위치를 모두 보존하면서** 할 수 없을까?》 (2026-09-10)

### 문제

규칙(D-116~D-119)은 되풀이되는 표지(○·날짜·卷·행 첫머리 어휘)가 있는 책에서 잘 듣는다. 문집·잡록처럼 표제가
제각각인 책은 표지가 없어 규칙이 못 잡고, 4단(D-117)도 《되풀이되는 표지》를 묻는 것이라 답이 비어 있다.
사람은 전문을 읽으면 어디서 글이 바뀌는지 안다. 모델도 그렇다. 그런데 텍스트를 《내보내기》로 뽑아 밖에서 물으면
답을 (쪽·행·글자) 자리와 이미지 위 점선으로 되돌릴 길이 없다.

### 결정

1. **모델이 위치를 만들지 않고 고르기만 하게 한다.** 행마다 `p8-L3` 번호를 붙여 텍스트만 보내고(좌표·이미지
   없음), 답은 《어느 행에서 새 글이 시작하는가》의 번호 목록이다. 코드가 실제 행인지 확인해 ③의 후보와 같은
   모양(쪽·행·글자 0·제목·깊이·역할·근거 `llm:structure`)으로 바꾼다. 후보가 지금 ③에 서는 것과 같은 자리이므로
   「적용」이 만드는 경계·앵커 글자·점선·재대조·되돌리기가 전부 그대로 된다 — 위치 보존은 《시키지 않아서》 된다.
2. **답은 검증을 지나야 후보가 된다.** 없는 행·빈 행·되풀이는 버리고 《버린 수》를 화면에 적는다. 제목이 그 행의
   글자가 아니면 버리지 않고 행의 글자로 바꾼다 — 자리가 정본이고 제목은 사람이 고친다. 확신도는 모델의 자신감이
   아니라 고정 0.6(중간)이다(D-117과 같은 태도). 규칙 후보와 같은 자리를 가리키면 그 후보에 근거만 보태고 0.8로
   올린다(두 출처가 가리켰다). 사람이 억제한 자리는 모델이 가리켜도 되살리지 않는다.
3. **자리는 「더 묻기…」의 네 번째 선택지다.** 규칙 ②와 별개로 돌고 결과만 ③에 합쳐진다. 저장은 여전히 「적용」
   한 곳(D-122). 보내기 전에 《권 전문 N행·M자·호출 K번》을 보인다 — 실행 게이트를 도구 층에(전역 규칙 11).
4. **긴 권은 쪽 경계에서 7,000자 묶음으로 나눠 묶음마다 한 번 부른다.** 로컬 모델의 문맥(8k 토큰)에도 들어가는
   크기다. 묶음 하나가 실패하면 그 묶음만 비고 나머지 답은 살린다. 묶음 경계의 글은 앞뒤에서 이어질 수 있다고
   모델에 말하지만, 겹침(overlap)은 두지 않았다 — 겹치면 같은 행이 두 답에 나와 세는 것이 흐려진다.
5. **확정본(L4)만 본다.** 제안·적용이 L4만 읽는다(D-088). L2로 보완하는 규칙 도출과 달리, 여기서 가리킨 자리는
   곧 경계가 되므로 확정본에 없는 행을 가리키게 해서는 안 된다.

### 하지 않는 것

- 행 중간 경계(D-090 2단계)는 만들지 않는다 — 행 첫머리만. 「○七日」처럼 열 중간에서 날이 바뀌는 판식은 규칙이
  잡는다.
- 모델의 답을 규칙(`segmentation_rules`)으로 저장하지 않는다. 이 답은 《이 권의 자리》이지 《이 책의 규약》이 아니다.
- 자동 트리(사이드바)는 이 길을 쓰지 않는다 — 사람이 창에서 고를 때만 모델을 부른다.

### 구현

`src/core/structure_llm.py`(묶음 나누기·번호 붙이기·검증·호출), `POST /api/documents/{doc}/segmentation/structure/llm`
(`dry_run`이면 크기만), 화면은 `proposeState.llm`에 답을 두고 `_proposeBoundaries`가 규칙 후보와 합친다
(`_mergeLlmProposals`). 근거 표지 《LLM 구조》. 시험 `tests/test_structure_llm.py`(번호 왕복·쪽 경계 묶음·검증의
버림/제목 바꿈·묶음 실패 생존·라우트 dry_run·가짜 모델로 라우트).

### 실측 (2026-09-10, 속몽구분주 권4 — 확정본 20쪽, 글이 있는 행 225, 3,889자, 묶음 1개)

| 모델 | 시간 | 결과 |
|---|---|---|
| Ollama `kimi-k3:cloud` 1회 | 13초 | 가리킨 15자리 전부 실제 행. 손 경계 10편 중 표제 행 6개를 정확히, 나머지는 본문 첫 행 등 |
| Ollama `kimi-k3:cloud` 2회(화면) | 13초 | 가리킨 10자리 전부 실제 행. 표제 행 8개 정확, 1개는 규칙 후보와 같은 자리(근거 합침), ③ 후보 12 → 21 |
| Ollama `glm-5.3:cloud` | 69~109초 | 실패 — JSON 대신 영문 추론을 써 내려간다. D-118의 《사고 켜 다시 부르기》도 사고가 예산을 다 써 response가 빈다 |
| Ollama `gemma4:e4b`(로컬) | 39초 | 실패 — `{}`만 돌려준다 |

배운 것: **모델을 고르는 것이 결과를 가른다.** 짧은 표본에는 되던 glm-5.3:cloud가 권 전문에는 추론만 쓴다.
그래서 실패 문구가 「모델」 드롭다운으로 안내한다. D-118의 다시 부르기는 사고 예산을 답변 예산에 **더하도록**
고쳤다(`ollama.py` — 안 더하면 긴 입력에서 사고가 4096을 다 쓴다). 그래도 glm-5.3:cloud는 이 길에서 실패한다 —
모델 이름을 코드에 적지 않는다는 원칙(D-118)대로 화면이 다른 모델을 권할 뿐이다.

### 남긴 것

- Codex 설계 브리프는 크레딧 부족으로 받지 못했다(관례상 먼저 받는다 — [[ui-linear-flow-where-to-click]]).
- 답의 《깊이》는 모델이 권 전체를 한 번에 보지 못하면 묶음마다 어긋날 수 있다(1단 묶음이 앞 묶음에만 있는 경우).
  사람이 ③에서 범위 선택으로 한꺼번에 고친다(D-122).

---

## D-126: 회전은 쪽 범위로도 — 책 중간의 다른 구간, 그리고 쪽마다 알맞은 엔진을 훑어보기가 권한다

> **일부 바뀜(2026-10-11 정리)**: 쪽 범위 회전은 그대로다. 「판독 계획」 단추는 D-132 「말로 지시」 ① 자동 스캔으로 바뀌었다.

**날짜:** 2026-09-10
**상태:** 확정
**관련:** D-123(회전은 권의 속성), D-124(みんなで翻刻OCR), D-117·D-125(LLM은 정해진 답만, 코드가 확인), D-055(권 전체 OCR)

**덧붙임(2026-09-21) — 이름을 「판독 계획」으로 바꿨다.** 아래 본문의 「훑어보기」·「쪽 훑어보기」는
옛 이름이다(코드·화면·사용자 안내서는 모두 바꿨고, 이 기록만 그대로 둔다 — 결정문을 고쳐 쓰면
그때 무엇을 정했는지가 사라진다). 바꾼 까닭 둘. ① 추출 모드의 「쪽별 결과 훑어보기」(D-055)와 이름이
겹쳐 사이드바와 뷰어 툴바에 같은 말이 둘 있었다. ② 「훑어보기」는 **무엇이 나오는지**를 말하지 않는다 —
이 기능의 산출물은 《회전이 다른 구간》과 《구간별 엔진 계획》이고, 「권 전체 OCR」 옆의 체크도
《판독 계획대로》라야 읽힌다. 식별자(`page_survey`·`survey-*`·라우트 `rotation/suggest`)는 그대로다.
모달 안의 실행 단추만 「계획 세우기」다(창 제목이 「판독 계획」이므로 같은 말을 두 번 쓰지 않는다).

### 사용자 요청

《책 중간에 90도 회전을 번복해야 하는 부분이 존재하고… 훈점이 달린 건 honkoku ocr이 더 잘할 것 같기도 해서
고민이 돼》 → 《쪽 범위 지정도 좋고, LLM에게 스캔하게 한 후 제안해주는 것도 좋아》 → 《방향 판단이랑 추천 엔진 판단도
함께… 근현대 활자본이면 ndl ocr lite, 손글씨면 ndl koten ocr full, 훈점 등이 있으면 honkoku… 한글이 있다면 LLM 비전》
→ 《한 페이지에 한글+훈점 텍스트가 다 있는 식으로 충돌한다면, 직접 해당 페이지에서 영역별 OCR 해야한다고 알려주도록》
(2026-09-10, 182쪽 강의 교재를 honkoku·ndlocr로 읽던 중).

### 문제

D-123은 회전을 권 하나에 값 하나로 두었다. 옆으로 스캔된 책은 그것으로 충분했지만, 책 중간에 접은 그림·가로 표·
뒤집힌 낙장이 있으면 세워 둔 90°가 원래 바로 선 쪽에도 적용되어 그 구간의 OCR이 엉뚱해진다. 또 한 권 안에 활자·
손글씨·훈점 단 쪽이 섞이면 엔진 하나로 권 전체를 읽는 것이 맞지 않는데, 어느 쪽이 어느 종류인지 사람이 182쪽을
넘기며 찾아야 했다.

### 결정

1. **회전은 권의 값 + 쪽 범위 목록이다.** `parts[].rotation`은 그대로 두고 `parts[].rotation_ranges:
   [{from, to, rotation}]`(양 끝 포함, 1부터)을 더했다. 읽는 함수는 `page_rotation(doc, part, page)` 하나 —
   범위에 들면 그 값, 아니면 권의 값. 쪽 이미지를 여는 곳·L2/L3에 도장을 찍는 곳·도장을 견주는 곳(파이프라인·
   낡음 판정)·썸네일·텍스트 레이어 내보내기가 **모두 이것**을 읽는다. `part_rotation`만 읽는 곳이 남으면 그 자리만
   범위 구간에서 좌표계가 어긋나므로, 호출자를 전부 바꿨다.
2. **저장은 같은 「저장」 단추, 옆에 쪽 범위 칸.** 비우면 권 전체(범위는 지운다 — 《전체》가 새 기준이다), 《37-52》면
   그 쪽만. 범위끼리 겹치면 새 것이 이기고, 권의 값과 같은 조각은 목록에서 빠지며, 인접한 같은 값은 합친다. 결과
   파일의 도장은 이미 쪽마다 찍히므로 나머지 장치(거부·다시 OCR 경고·백업)는 그대로 쓴다.
3. **훑어보기 — 방향은 코드가 재고, 모델은 글의 종류만 답한다**(D-117·D-125와 같은 태도). 쪽마다 두 가지를
   본다. (a) 방향: 잉크 투영 프로필의 **자기상관**(글줄 간격의 주기성)으로 《바로 섰다 / 누웠다》를 잰다 —
   모델을 부르지 않는다. 비전 모델에게도 방향을 묻지만, 투영이 모름(백지·그림·표)일 때만 그 답을 쓴다.
   (b) 종류: 비전 모델에 썸네일을 보여 여섯(활자·판본·손글씨·훈점·한글·백지, **목록**)만 받는다. 코드가 《지금
   회전과 다른 쪽》을 연속 구간으로 묶고(바로 선 쪽이 나오면 끊고, 모름은 끊지 않는다 — 모름은 《못 봤다》이지
   《바로 섰다》가 아니다), 종류를 **설치된 엔진** 중에서 대응시킨다: 활자 → NDLOCR, 판본 → 古典籍 Lite,
   손글씨 → 古典籍 Full, 훈점 → みんなで翻刻, 한글 → LLM 비전(없으면 다음 후보). 한 쪽에 종류가 둘 이상이면
   (한글+훈점) 엔진을 고르지 않고 《영역을 나눠 영역별로 OCR》하라고 따로 돌려준다 — 쪽 단위 엔진으로는 풀 수
   없는 일을 푼 척하지 않는다. 보내기 전에 《N쪽·호출 K번》을 묻는다(실행 게이트는 도구 층에).
   **누운 쪽은 90°인지 270°인지 투영으로 못 가린다** — 《원래(0°)로》, 권이 0°면 《시계 90°》를 추정으로 내고,
   화면이 그 구간의 첫 쪽을 **제안한 회전으로 돌려 보인 채** 묻고, 아니라면 반대쪽을 한 번 더 보인다. 확인한
   것은 같은 저장 길(`applySavedRotation`)로 적고, 엔진 구간은 고른 하나를 교감 탭 「권 전체 OCR」 칸에 넣는다.
4. **「권 전체 OCR」에 쪽 범위와 《된 쪽도 다시》를 두었다.** 배치 라우트는 전부터 `pages`·`skip_existing`을
   받았고 화면에 칸이 없었을 뿐이다. 훈점 구간만 みんなで翻刻으로 다시 읽는 일이 이것으로 된다.

### 하지 않는 것

- 쪽 하나 안의 영역별 회전은 두지 않는다 — 그 수준은 레이아웃 블록의 일이다.
- 훑어보기 결과를 저장하지 않는다. 다시 누르면 다시 본다.
- 모델의 《자신감》을 쓰지 않는다. 답이 정해진 값이 아니면 모름이다.

### 구현

`core/document.py`(`page_rotation`·`part_rotation_ranges`·`set_part_rotation(pages)`·`_merge_rotation_ranges`),
호출자 일곱(`image_utils`·`full_page_block`·`pipeline`×3·`layout_staleness`·`text_layer_pdf`·`llm_ocr` 썸네일·
`save_page_layout`), 라우트 GET/PUT `rotation`(`pages`·`from`·`to`), `POST …/rotation/suggest`(llm_ocr),
`core/page_survey.py`, 스키마 `rotation_ranges`, 화면(`savedRotationFor`·쪽 범위 칸·「훑어보기」·교감 배치의
쪽 범위·「된 쪽도 다시」). 시험 `tests/test_part_rotation.py::TestPageRanges`·`tests/test_page_survey.py`.

### 실측 (2026-09-10, 속몽구분주 권4 복사본)

- **비전 모델의 방향 판정은 믿을 수 없다.** 9·10쪽을 90° 눕혀 두고 물었더니 gemma4:cloud(자동 선택)는
  9쪽을 upside_down, 10쪽을 upright라고 답했다(둘 다 틀림). kimi-k3:cloud는 `max_tokens=200`이 사고에 다 소모돼
  잘렸다 — 800으로 올리고 `think=False`를 준다. 그래서 방향은 코드가 잰다.
- **투영의 변동계수(분산)는 반반이었다.** 쪽 위의 검은 띠 하나가 행 프로필을 흔들어 8쪽(바로 선 쪽)을 누웠다고
  했다. **자기상관(주기성)**은 6~25쪽을 0°·90°로 돌린 40판정을 모두 맞혔다(비율 1.9배 이상 vs 0.58배 이하 —
  문턱 1.5배). 오츠 문턱을 쓴다(고정 128은 누런 종이를 잉크로 센다).
- 화면 흐름: 9~10쪽을 90°로 저장 → 「훑어보기」(3쪽, 11초) → 《9~10쪽을 0°로》를 미리보기와 함께 묻고 저장 →
  범위 비워짐 → 엔진 추천 《고서 판본 → 古典籍 Lite》 가 「권 전체 OCR」 칸에 들어감 → 그 칸으로 9~10쪽만
  paddleocr로 다시 읽음(2쪽 처리, 도장 0°). 콘솔 오류·4xx 없음.

### 남긴 것

- Codex 설계 브리프는 크레딧 부족으로 받지 못했다.
- 훑어보기는 쪽마다 모델을 한 번 부른다(종류 판정) — 182쪽이면 클라우드 모델로 10분쯤. `stride`(몇 쪽마다
  하나)를 라우트가 받지만 화면에는 아직 두지 않았다. 방향만 알고 싶으면 모델 없이도 되지만, 지금은 한 흐름이다.
- 종류 판정의 정확도는 모델에 달렸다(속몽구 3쪽은 《고서 판본》으로 맞았다). 훈점·손글씨의 구분은 더 재야 한다.

### 덧붙임(2026-09-10 저녁) — 구간별 엔진 계획, 180°, 확인창 한 번

사용자 지적 셋: 《권 전체 OCR을 하면서 해당 쪽 범위는 권한 엔진이 수행하게 되는 거야?》(아니었다 — 한 번에 엔진
하나), 《180도를 판별 못 하는 건 치명적》, 《일일이 “이대로 저장할까요?”가 굉장히 번거롭다》.

1. **구간별 엔진 계획.** 배치 라우트가 `engine_plan: [{from, to, engine_id}]`를 받아 쪽마다 계획의 엔진으로
   돈다(없는 엔진은 기본 엔진으로 내리고 경고). 훑어보기가 계획을 만들어 「권 전체 OCR」 옆에 《훑어보기
   계획대로 · 1~36쪽 활자 → NDLOCR · 37~52쪽 훈점 → みんなで翻刻 · 지우기》로 보이고, 켜진 채 그 단추를
   누르면 계획의 쪽만 계획의 엔진으로 한 번에 돈다. 쪽 범위를 손으로 적으면 그 쪽이 우선이고 엔진은 여전히
   계획을 따른다. 종류가 섞인 쪽은 계획에서 빠진다. 진행 표시에 쪽마다 엔진이 찍힌다.
2. **180°와 90/270은 OCR 점수로 가린다.** PaddleOCR 3.x의 문서 방향 모델(`PP-LCNet_x1_0_doc_ori`)을 먼저 재
   봤는데 세로쓰기 한문에는 쓸모가 없었다 — 바로 선 쪽을 270°, 90°와 180°를 같은 값으로 답했다(40판정 중
   맞은 것 22, 그것도 우연). 대신 쪽 가운데 60% 조각을 후보 각도로 돌려 PaddleOCR에 넣고 《글자 수 × 평균
   신뢰도》를 견준다: 속몽구에서 바로 선 조각 88자·1.0, 180° 뒤집은 조각 36자·0.4로 또렷이 갈린다. PaddleOCR은
   세로쓰기의 0°와 270°를 스스로 바로잡아 그 둘은 같은 점수가 나오지만, 투영이 《섰다/누웠다》를 먼저 가르면
   후보가 둘로 준다 — 선 쪽은 0°·180°, 누운 쪽은 +90°·+270°(틀린 쪽은 곧 180°) — 그래서 넷 다 된다.
   PaddleOCR이 없으면(워커 포함) 전처럼 추정으로 내려간다. 쪽당 PaddleOCR 두 번이라 CPU에서 쪽당 20초쯤
   (실측 3쪽 76초, 비전 모델 포함). 보내기 전 창에 이 수를 보인다.
3. **확인창은 한 번.** 판정이 확실한 구간은 《회전이 다른 구간 N개: … 모두 저장할까요?》 하나로 묻는다.
   미리보기·반대쪽 묻기는 OCR 점수를 못 쓴 《추정》 구간에만 남는다. 엔진 계획은 묻지 않고 넣는다 — 실행은
   어차피 「권 전체 OCR」을 눌러야 한다.

4. **GPU 환경에서만**(2026-09-18 덧붙임의 `orientation_only`는 예외 — 방향만은 CPU에서도 연다).
   쪽마다 OCR을 두 번 돌리므로 CPU에서는 182쪽에 한 시간이다. 사용자 지시(《그 기능은
   gpu에서만 지원하는 걸로 해》)대로 서버가 GPU 환경(.venv-gpu, torch가 CUDA를 봄)일 때만 연다 —
   `core.env_doctor.gpu_runtime()`. CPU 환경이면 라우트가 dry_run부터 400으로 막고, 화면은 엔진 목록의
   `gpu_runtime`으로 「훑어보기」 단추를 숨긴다. 쪽 범위 회전 저장과 구간별 엔진 계획(손으로 적는 것)은 CPU에서도 된다.
   처음 구현에서는 GPU 서버에서도 PaddleOCR 판정이 CPU 워커(.venv)에서 돌았다(3쪽 101초) — 《GPU에서만》이라 해 놓고
   CPU로 돈 것이다. 사용자 지적 뒤 워커를 GPU로 옮겼다(D-091 덧붙임): 3쪽 20초, 조각 하나 0.06초. 남은 시간은 대부분
   비전 모델(글의 종류) 호출이다.

실측(화면, 속몽구 복사본): 9~10쪽을 90°로 저장 → 「훑어보기」 3쪽 76초 → 확인창 하나(《9~10쪽 → 0°》) → 저장 →
범위 비워짐 → 계획 《8~10쪽 고서 판본 → 古典籍 Lite》 → 드롭다운은 paddleocr인 채 「권 전체 OCR」 → 3쪽이
계획의 엔진(ndlkotenocr)으로 읽힘, 9쪽 도장 0°. 콘솔 오류·4xx 없음. 시험: `test_batch_follows_engine_plan_per_page`·
`test_ocr_scores_pick_the_readable_candidate`.

5. **모델은 고른다 — 창 하나로.** 처음 화면은 prompt(범위) → confirm(횟수)의 대화창 사슬이었고, 모델을 고를 자리가
   없어 `getLlmModelSelection()`을 id 없이 불러 언제나 《자동》(이 PC에서는 Ollama gemma4:cloud)으로 갔다. 사용자
   (《모델 당연히 고르게 해야지… UI 너무 복잡할 것 같으면 모달 띄워서 모델 고르게 해》, 2026-09-10). 도구 모음에
   드롭다운을 하나 더 두면 회전 단추 줄이 넘치므로 모달로 — 쪽 범위·모델(`llm-model-select`라 편성 ①과 같은
   목록, 비전 모델만)·《N쪽 — 비전 모델 N번 + PaddleOCR M번》(범위를 고칠 때마다 dry_run) 세 줄과 「훑어보기」 단추.
   대화창 사슬은 그 창이 대신하고, 결과 알림에 어느 모델이 답했는지(`provider:model`)를 적는다 — 라우트는 이미
   응답에 `provider`·`model`을 넣고 있었고 화면이 버리고 있었다.
   같은 날 레이아웃 탭의 계획 표시도 고쳤다 — 구간을 《 · 》로 한 줄에 이어 붙여 패널 폭을 넘어 옆으로 잘렸다(사용자
   지적). 단추 줄(`.ocr-buttons`)이 감싸게 하고 계획은 한 줄 전체를 차지하며 구간마다 한 줄로 보인다.

6. **모델 벤치마크와 그 뒤의 셋(2026-09-11).** 사용자가 gpt-5.5(OAuth)로 훑어보기를 돌리자 쪽당 15~30초였다 —
   추론 모델이라 25토큰짜리 답에 500토큰을 생각에 쓴다(실서고 로그 321건). 《Ollama의 다른 모델은?》에 답하려고
   라우트와 같은 프롬프트·인자로 표본 10쪽(속몽구 판본 3·백지 1, 한글 논문 2, 일본어 활자 교재 2, 浩齋 석인본 2;
   정답은 축소판을 보고 매김)을 잰 결과:

   | 모델 | 종류 정답 | 쪽당(중앙값) | 두드러진 오류 |
   |---|---|---|---|
   | kimi-k3:cloud | 7/10 | 1.5초 | 활자·붓글씨를 판본으로 |
   | gemma4:cloud | 5/10 | 1.3초 | 백지를 손글씨로, 없는 종류를 덧붙임(한글 논문에 판본) |
   | minimax-m3:cloud | 5/10 | 2.2초 | 판본에 훈점을 지어냄(→ みんなで翻刻으로 감) |
   | qwen3-vl:235b-cloud·gemma3:27b-cloud | — | — | 은퇴(410) |

   그래서 셋을 바꿨다. (a) **훑어보기 기본 모델은 kimi-k3:cloud** — 화면 모달이 목록에 있고 은퇴가 아니면 미리
   고른다(`SURVEY_DEFAULT_MODEL`). 앱 전체 기본(gemma4:cloud, D-114)은 그대로다 — 벤치마크는 종류 판정만
   잰 것이고 OCR·레이아웃 경로는 재지 않았다. 설치 스크립트 5-1이 kimi-k3:cloud도 등록한다. (b) **은퇴 모델
   표시** — `/api/tags`는 은퇴한 클라우드 모델도 올려 두어 《●사용 가능》으로 보였고 고르면 쪽마다 410이었다.
   레지스트리 매니페스트 HEAD가 404면 은퇴(실측 0.2~0.4초, 프로세스 캐시, 오프라인이면 표시 안 함)로 보아
   `retired`를 붙이고 라우터가 《○ (은퇴한 모델)》로 내려 화면이 고를 수 없게 한다. (c) **섞임 판정의 짝** —
   종류가 둘이면 무조건 섞였다고 해서 한글 논문(활자+한글)이 매 쪽 《영역별로 읽으세요》였다. 한 엔진이 함께
   읽는 짝(`COMPATIBLE`: 활자+한글 → LLM 비전, 판본+훈점·손글씨+훈점 → みんなで翻刻)은 짝의 대표 종류로
   엔진을 고르고, 한글+훈점처럼 짝이 아닌 것만 섞임이다(사용자 지정 그대로).
   그리고 **진행 막대**(사용자 요청 《훑어보기도 프로그레스 바 표시를》) — 라우트가 `stream: true`면 「권 전체
   OCR」과 같은 SSE(`start`·쪽마다 `page`·`complete`)를 보내고, 모달이 닫히지 않은 채 《3/20쪽 — 9쪽 고서 판본 →
   ndlkotenocr》로 올라간다. 완료 없이 끊기면 실패로 올린다(배치와 같은 이유 — 조용히 《다 된 것》처럼 보이면
   안 된다). stream을 켜지 않은 호출(시험·CLI)은 전처럼 JSON 하나다.

### 덧붙임(2026-09-18) — 「권 전체 OCR」의 《돌아간 쪽은 세워서》: 방향 잡기를 OCR 단추 안으로

사용자 질문: 《하나의 PDF 안에 90도 돌려서 봐야 할 내용과 그렇지 않은 내용이 병존한다면 어떻게 해야 쉽고 간편하게
OCR을 진행할 수 있을까?》 답은 이미 있었다(쪽 범위 회전 + 훑어보기). 그런데 《좀 덜 복잡하게 하는 방법은 없을까?》.

**복잡한 진짜 이유**: 방향 잡기가 OCR과 다른 단추·다른 창에 있었다. 훑어보기는 《방향》과 《글 종류(엔진)》를 한
창에 묶었는데, 방향은 코드가 재고 종류만 비전 모델이 본다. 방향만 필요한 사람도 모델 고르기·LLM 호출·GPU
게이트를 다 지나야 했다.

**설계 한 줄**: 「권 전체 OCR」에 《돌아간 쪽은 세워서》 체크(기본 켬)를 두고, 켜져 있으면 실행 직전에 훑어보기
라우트를 `orientation_only`로 한 번 불러(LLM 없음·GPU 게이트 없음) 구간을 기존 저장 경로로 저장한 뒤 OCR을 잇는다.

1. **라우트** `rotation/suggest`가 `orientation_only: true`를 받는다 — 비전 모델을 부르지 않고
   (`calls: 0`, `engines: []`, `mixed: []`; 라우터 객체는 엔진 목록 초기화가 llm_vision에 붙이느라 생길 수
   있으나 호출은 없다), 투영으로 《섰다/누웠다》만 가른다. **누운 쪽에서만** PaddleOCR 점수로 90/270을
   가르고, 그것도 **GPU에서만**(`gpu_runtime()`) — CPU거나 점수가 못 가르면(1.3배 안·PaddleOCR 없음)
   추정(`guess`)으로 두어 화면이 미리보기로 묻는다. 바로 선 쪽의 180° 검사는 하지 않는다: 쪽마다 OCR 둘은 CPU에서 한 시간이고(2026-09-10
   사용자 지시), 이 기능의 이름이 《세우기》다. 라우트 수는 그대로다(D-079).
2. **화면** — 레이아웃 탭 「권 전체 OCR」 옆 《돌아간 쪽은 세워서》(기본 켬). 누르면 배치 확인창 한 번 → 진행 막대에
   《3/20쪽 — 9쪽 누움》 → 찾은 구간을 훑어보기와 **같은 창**으로 묻고(`_confirmRotationRanges`로 뽑아 둘이
   공유 — 묻는 말이 두 곳에서 달라지면 사람은 다른 기능으로 여긴다) → 저장 → OCR. 취소하면 회전 없이 OCR을
   잇는다. 쪽 범위를 《3,7,10-12》처럼 적었으면 [최소, 최대]로 잰다 — 회전은 권의 속성이라 사이 쪽에 저장돼도 옳다.
   미리보기는 뷰어(`viewerState`·`pdfState` 둘 다)가 그 권을 보고 있을 때만 — 그 사이 다른 문헌으로 갔으면
   확정 구간만 묻고 추정 구간은 건너뛴다(저장하지 않는다). 화면 코드(`autoOrientForOcr`)를 못 불러오면
   조용히 건너뛰지 않고 토스트로 알린다.
3. **전면 블록의 회전 도장** — 회전을 저장한 쪽을 배치가 다시 돌 때, 옛 전면 블록(L3)이 남아 있으면 파이프라인이
   《다른 회전의 레이아웃》이라 거부하고 사람이 손으로 지워야 했다. `ensure_full_page_block`이 **전면 블록
   하나뿐인 레이아웃**(`is_full_page_layout`, 형태 판별)의 도장이 지금 회전과 다르면 지금 회전으로 **치수만
   다시 잰다** — 폭·높이·bbox·도장만 새것이고 블록의 쓰기 방향·종류·skip과 `analysis_method`는 옛것을 옮긴다
   (Codex 지적: 형태로만 판별하므로 사람이 만진 전면 블록도 걸린다 — 통째로 다시 만들면 그 손질이 사라진다).
   블록이 여럿인 레이아웃은 그대로 두고 거부되게 둔다(D-123) — 잃을 것이 있는 쪽이다. 같은 이유로
   `layout_changed_since_ocr`는 L3가 없고 L2만 있는 쪽도 L2의 도장이 지금 회전과 다르면 《바뀜》으로 본다 —
   아니면 옛 좌표계의 L2가 《이미 결과가 있다》로 건너뛰어졌다.
4. **`sideways_target`의 180° 결함(기존)** — 권이 180°일 때 누운 쪽에 0°를 제안하면 후보 둘(0°·180°)이 모두
   여전히 누운 것이었다. 누움은 지금 회전 ±90°이므로 권이 90°·270°일 때만 0°를, 아니면 90°를 제안한다.

**하지 않은 것**: 한 쪽 **안**에 세로 본문과 가로 표가 섞인 경우 — 쪽 회전으로는 못 풀고 블록 단위 회전은 없다.
실제 자료에 나오면 그때 정한다.

**검증**: `tests/test_page_survey.py`(CPU — 모델을 부르면 실패하는 가짜, 점수 안 잼·guess / GPU — 누운 쪽에서만
후보 둘·sure / manifest에 page_count 없음), `tests/test_full_page_block_rotation.py`(전면 블록 재생성·손 레이아웃
보존). **headless Chrome E2E**(격리 서고·`CTB_CONFIG_DIR`, .venv CPU, PaddleOCR): 세로 줄무늬 3쪽 중 2쪽만 가로로
만든 PDF → 「권 전체 OCR」 한 번 → 확인창 둘(배치·2쪽 미리보기 《90°로》) → `rotation_ranges [2~2 → 90°]` 저장 →
세 쪽 OCR 완료, L2·L3 도장 0/90/0. 이 E2E가 잡은 것: `add_document`로 만든 문헌은 manifest에 `page_count`가
없어 훑어보기 라우트가 《쪽 수를 몰라》 400이었다(배치 라우트의 `_resolve_page_count`로 통일 — 훑어보기 단추도
같은 400을 냈을 자리). 실제 고서 PDF로 누운 구간을 세운 실측은 아직 없다.

## D-127: Codex 교차검증(2026-09-16) 반영 — L7 주석 경로의 계약 다섯

**날짜**: 2026-09-16
**상태**: 확정

**배경**: a0f47a6 기준 Codex 독립 리뷰(`korean-humanities-dist/_codex-review-2026-09-12/out-ctb.md`, 11건)를
건마다 재현 시험을 먼저 쓰고 고쳤다. 11건 전부 실재했다(해당 없음 0). 여기에는 《무엇을 고쳤나》보다
**앞으로 지킬 계약**을 적는다 — 같은 자리에서 되풀이되지 않게.

1. **저장은 《지금 파일》 위에 병합한다** (Critical ①). LLM을 기다리는 라우트는 기다린 뒤 파일을 **다시 읽고**
   그 위에 병합해 저장한다(`_merge_generated_into_page`). 아까 읽은 데이터를 저장하면 기다리는 동안 들어온
   수동 주석이 오류 없이 사라진다. 잠금(asyncio.Lock)과 견줘 재읽기를 택했다 — 라우트는 `async def`이고
   재읽기~저장 사이에 `await`가 없어 단일 이벤트 루프에서 끼어들 수 없다. 그 사이에 await를 넣게 되면 그때
   잠금으로 올린다. 2·3단계 생성기는 `merge=False`로 LLM 항목만 돌려주고 병합은 라우터가 한다.

2. **L5·L6·L7 저장도 `write_json_atomic()`** (Critical ②). 표점·현토·번역·주석 저장 함수 넷이 `write_text`로
   덮어썼다. D-069의 규칙이 해석 저장소에는 적용되지 않은 채 남아 있었다.
   `tests/test_interp_layers_atomic_write.py`가 넷 모두 《갈아 끼우는 순간 죽어도 예전 파일이 남는지》 본다.

3. **주석 좌표(`target.start/end`)는 코드포인트가 정본이다** (③). 서버(Python `len`)가 그렇게 세고, 화면은
   `_annChars()`(= `Array.from`)로 맞춘다 — `.length`·`[i]`·`.slice`는 UTF-16 단위라 확장 한자(𠀀, CJK 확장 B)가
   앞에 하나만 있어도 그 뒤 주석이 한 칸 어긋나고 서로게이트 반쪽이 찍힌다. 렌더링·선택·표점 합성·AI 범위 보정
   전부 같은 자를 쓴다. `indexOf` 결과(UTF-16)는 `_annCpIndex`로 되돌린다. 시험은 node로 실제 함수를 돌린다
   (`tests/test_annotation_editor_js.py`, `tests/js_harness.py` — 첫 프론트 시험이다).

4. **주석 API는 권(`part_id`)을 쿼리로 받는다** (④). 조회만 받고 추가·수정·생성은 `"main"`을 박아 두어
   다권본의 둘째 권 주석이 첫째 권 파일에 들어갔다. 화면은 `_annPartQuery()`로 뷰어가 연 권을 모든 주석
   호출에 붙인다. 함수를 직접 부르는 시험은 `part_id="main"`을 명시해야 한다 — FastAPI의 `Query(...)` 기본값은
   요청 때 해석된다. L5·L6 라우터(reading.py)의 같은 고정 15곳도 같은 날 같은 방식으로 풀었다 —
   공용 도우미 `interpPartQuery(sep)`(sidebar-tree.js, viewerState 옆)를 표점·현토·번역·인용 편집기의
   L5·L6 호출 22곳이 붙인다. 시험은 `tests/test_reading_router_part.py`(본문에 `part_id = "main"`이
   다시 생기면 잡는 잠금 포함).

5. **LLM 답의 항목 목록은 공통 파서 하나로 꺼낸다** (⑥·⑦·⑪). `core/llm_json_items.parse_llm_items()` —
   울타리 벗기기·`{…}` 추출·잘린 답 복구·**기형 항목(null·문자열) 거부**를 한 곳에서 하고, `status`
   (`ok`·`recovered`·`no_json`)와 버린 개수를 돌려준다. 사전형 주석 파서와 일반 주석 파서는 이것의 껍질이다
   (전에는 갈라져 같은 잘린 답에 1건·0건). 생성 단계 셋은 `GeneratedAnnotations`(list 하위형)에 진단을 얹어
   돌려주고 라우터가 응답 `diagnostics`에 실어, 화면이 《완료》와 《부분 완료(답이 잘려 건짐·기형 N개 버림)》를
   가른다. 좌표 검증(`_build_annotation_from_raw`)은 예외 대신 None — 항목 하나가 정상 항목 전부를 500으로
   끌고 가면 안 된다. 정규화 순서는 뒤집기 → 음수 자르기((0,−1)이 (−1,0)이 되던 것).

그 밖에 — **범주가 바뀌면 유형도 따라간다**(⑧: 병합·수정 둘 다, 범주가 그대로면 사람이 고른 유형을 지킨다),
**단위 계산의 행 색인은 권마다 한 번**(⑨: `boundaries.LineIndex`, 시험은 `==` 호출 횟수를 세어 O(N²)을 잡는다),
**사전 펼침 카드의 모든 문자열은 이스케이프**(⑤), **사전 저장 실패는 화면에**(⑩: 4xx/5xx·네트워크, 폼은 그대로).

---

## D-128: 커넥톰 리포지토리에서 가져올 것 셋 — 버전은 출력에, 매핑은 내부에, 질의는 좁게

**날짜**: 2026-09-20 (4·5항 구현 2026-09-21 · 1~3·6~13항 구현 2026-09-21)
**상태**: 확정(방침) · **1~13항 전부 구현됨**

> **4·5항 구현 위치는 이 저장소가 아니라 `jt725/scripts/graph_two_stage.py` 다.** 이 저장소는
> 로컬 단일 사용자 도구라 neuPrint 의존성을 싣지 않기로 했고(위 배경), 커넥톰 대조가 필요한
> 실험은 개인 환경의 볼트에서 한다. 여기 들어오는 것은 **규칙이지 코드가 아니다** —
> `Relation` 에 `weight` 를 두고 순회에서 임계로 거른다는 계약이 그것이고, 그 계약이
> 실제로 작동한다는 증거가 아래 실측이다.

> **1~3·6~13항은 이 저장소에 구현됐다**(2026-09-21). 이쪽도 `neuprint-python`·API·토큰은
> 들어오지 않았고 그 측정에서 나온 규칙만 왔다. 항별 판정·근거 파일은 이 항 끝의
> 「구현 기록」을 본다. 4항이 말한 `Relation.weight` 자리는 11항(부호)과 **함께** 생겼다 —
> 무게와 부호는 따로 둘 수 없다는 것이 11항의 관찰이기 때문이다.
>
> 7항은 「설계 근거로 쓰지 않는다」는 **금지**라서 만들 기능이 없다. 대신 그 금지가
> 지켜지는지를 재는 시험을 두었다 — 금지도 이행 여부를 물을 수 있어야 한다.

**배경**: 커넥톰 리포지토리(neuPrint / male-cns:v1.0)의 데이터 운영 규약을 이 저장소의
Unit·Tag·Concept·Agent·Relation 층에 접목할 수 있는지 살폈다. 결론부터 — **규약 셋은 가져오고
전달 방식은 가져오지 않는다.** neuPrint는 서버·다중 데이터셋·다중 사용자 환경이라 규약을
사용자 입력으로 강제하는데, 이 도구는 `install.bat`·`installer/`로 배포되는 **로컬 단일 사용자**
도구다. 같은 목적을 사용자 부담 0으로 달성하는 쪽을 택한다. neuPrint 자체(API·계정·토큰·
`neuprint-python`)는 이 저장소에 들어오지 않는다 — 개인 실험 환경에만 둔다.

1. **데이터 버전은 《입력》이 아니라 《출력》에 각인한다.** neuPrint는 `Client(..., dataset='male-cns:v1.0')`
   으로 버전을 안 주면 연결조차 안 된다. 목적은 옳다 — 「이 결과가 어느 시점 데이터에서 나왔는가」를
   나중에 지목할 수 있어야 논문에 쓴다. 그러나 코퍼스를 하나 쓰는 사람에게 매번 스냅샷 ID를 요구하는 것은
   **얻는 것 없이 진입 비용만 늘린다.** 그래서 **내보내기·인용·보고서에 코퍼스 스냅샷 해시를 자동으로
   붙이고** 사용자는 아무것도 입력하지 않는다. `core-schema-v1.3`은 **스키마** 버전이지 **데이터**
   버전이 아니다 — 지금 없는 것이 후자이고, 그 자리를 출력 쪽에서 채운다.

2. **Concept 승격·병합 때 구 ID를 죽이지 않는다.** 커넥톰은 뉴런이 병합·분할되면 구 bodyId → 신 bodyId
   매핑을 릴리스 노트에 남긴다. 남기지 않으면 그 ID를 인용한 과거 논문의 참조가 조용히 끊긴다.
   `Promotion Flow`에서 Concept이 승격·병합될 때 **정확히 같은 일**이 일어나는데 지금 스키마에는 그
   매핑의 자리가 없다. `Relation`에 `supersedes` 계열 서술어를 두거나 별도 매핑 테이블을 둔다.
   사용자에게 보이지 않는 내부 장부이므로 부담은 0이다.

3. **질의 API는 좁게, 그러나 《좁게》는 저장이 아니라 질의에서만이다.** neuPrint는 노드 17,087·엣지
   46,700 규모를 `fetch_neurons`·`fetch_adjacencies` 둘로만 노출한다. 임의 순회를 열어주지 않는 것이
   핵심이다 — 스키마가 커져도 사용처가 터지지 않는다. 다만 이것은 **접근 경로**의 이야기이고, 아래
   4~6번이 말하는 **저장 내용**과 혼동하면 안 된다. `core-schema-v1.3.md` §6.1
   `Predicate Rules (Core Stability Rule)`이 서술어 축에서 같은 일을 한다.

### 연결 구조에서 가져올 것 — 세 계통 실측(2026-09-20)에 근거한다

neuPrint API로 **씨앗 60개씩 조건을 맞춰** 세 계통의 출력 엣지를 받아 쟀다. 처음에는 하행뉴런만
보고 결론을 냈다가, 《그 계통이 유비로 적절한가》라는 물음에 답하지 못해 두 계통을 더 쟀다.
**그 확인이 결론 하나를 뒤집었다** — 아래 6번.

> **이 항의 모든 수치는 재생산 가능하다.** `jt725/scripts/cns_structure_stats.py --all` 이 아래 표
> 넷(발산·수렴·구획화·극성)을 그대로 다시 뽑는다. 2026-09-20 대조에서 36개 셀이 전부 일치했다
> (「뉴런당 ROI 수」만 방향별 표기 대 통합 중앙값 차이). neuPrint 토큰이 필요하고 읽기 전용이다.
> **작성자를 믿는 대신 돌려서 확인하라는 뜻이다** — 이 항은 세 번 고쳐졌고 그중 둘은 측정 오류였다.
> 4·5항의 구현·검증 수치는 `jt725/scripts/graph_two_stage.py --suite` 가 같은 방식으로 다시 뽑는다
> (약 3분, 외부 LLM 호출 0건). 보고서는 `jt725/brain/sessions/reviews/2026-09-21-graph-two-stage.md`.

아래 표는 **타입 전수**다(2026-09-20 재측정). 초판은 계통당 씨앗 60개였는데, 그 표본이
DNge\*의 파트너 수를 2배 부풀렸다(발산 541→279, 수렴 610→258) — 앞쪽 60개가 우연히 고차수
뉴런이었다. KCg-m·Tm9은 60개와 전수가 사실상 같았다. **표본이 흔든 것은 파트너 수뿐이고
무게 분포는 세 계통 모두 안정적이었다.**

| 측정 (전수) | DNge\* (운동출력) n=429 | **KCg-m (버섯체 연합) n=1,342** | Tm9 (시각전달) n=1,771 |
|---|---:|---:|---:|
| 출력 파트너 수 중앙값 | 279 | 282 | 45 |
| 무게 1~2인 엣지 비율 | 56.4% | **82.6%** | 54.4% |
| 상위 3 파트너 무게비중 | 13.1% | 17.4% | 31.9% |
| 상위 10% 엣지 무게비중 | **59.4%** | 45.3% | 42.6% |
| 최빈 ROI 무게비중 | (아래 단서 참조) | (아래 단서 참조) | (아래 단서 참조) |

### 구획화 — primary ROI 기준 전수 (확정)

ROI는 세 번 쟀다. ① 60씨앗 `fetch_adjacencies` ② 전수 `roiInfo` 무제한 파싱 → 26~42%로 떨어짐
③ 전수 `roiInfo` **primary ROI 제한**. ②가 틀린 것이었다 — neuPrint ROI는 계층 구조라 부모·자식이
중복 계상되고, 계통당 비primary 키 22만~118만 개가 분모를 부풀렸다. ③이 ①과 몇 %p 안쪽으로
일치하므로 **초판 수치가 옳았다**.

| 최빈 primary ROI 무게비중 (전수) | 발산 | 수렴 | 뉴런당 ROI 수 중앙값 |
|---|---:|---:|---:|
| KCg-m (연합) n=1,342 | **83.2%** | **62.1%** | 5~6 |
| DNge\* (운동출력) n=429 | 43.0% | 68.7% | 8~9 |
| Tm9 (시각전달) n=1,771 | 87.2% | 85.8% | 2 |

**계통마다 비대칭의 방향이 반대다.** 연합 구조는 62.1% 넓게 모아 83.2% 좁게 내보내고, 하행뉴런은
68.7% 좁게 모아 43.0% 넓게 뿌린다. 시각 전달은 양쪽 다 좁다(85.8% / 87.2%, ROI 2개).
**구획 규칙은 계통의 임무를 따른다** — 연합은 수집을 열고, 출력 경로는 배포를 연다.

**이 저장소의 유비는 KCg-m이다.** 버섯체 케니언세포는 연합·기억 구조이고, 지식 그래프가 하는 일과
성격이 같다. 하행뉴런은 뇌→신경삭으로 **내보내는 통로**라 유비가 아니다.

4. **약한 관계를 지우지 말고 무게를 붙인다.** 세 계통 모두 무게 1~2인 엣지가 과반이고(54.4~82.6%),
   연합 구조에서 가장 높다(82.6%). (2026-10-11: 이 문장은 초판 표본 수치로 남아 있어 바로 위 전수 표에
   맞췄다.) 정교함은 《연결을 적게 두는 것》이 아니라 **《많이 두고 무게로
   가르는 것》**에서 나온다. 「그래프가 비대하다 → 병합해서 줄인다」는 본능과 정반대다.
   `Relation`에 `weight`를 두고 **순회 시 임계로 거른다** — 저장 시 병합하지 않는다.
   병합은 되돌릴 수 없고 임계는 되돌릴 수 있다. **세 계통에서 모두 성립하는 유일한 성질이다.**

   > **구현·검증(2026-09-21).** `jt725/scripts/graph_two_stage.py --mode ablation`. 약한 엣지를
   > 실제로 **지웠을 때** 잃는 것을 도달률·고립 노드·최대 도달집합으로 쟀다. 위키 `wiki/`
   > 전수 4,485쌍에서 무게 1 링크(전체의 56%)를 지우면 도달률이 **70.6% → 23.2%**(무방향
   > 98.6% → 79.4%), 고립 노드가 5 → 31 로 는다. 4항은 이 저장소의 실데이터에서 재현된다.
   >
   > **다만 「세 계통에서 모두 성립」은 도달률까지 확장되지 않는다.** 무게 분포(약한 다수)는
   > 세 계통 모두에서 성립하지만, **그것이 도달률을 만드는지**는 갈린다 — 같은 제거를 했을 때
   > 손실이 위키 −47.4%p · DNge\* −6.0%p · **KCg-m 0.0%p** 다. KCg-m 동종 induced subgraph 는
   > 엣지의 87%를 지워도 도달률이 안 변한다(평균 출력차수 197 — 우회로가 남는다).
   > **반증이 아니라 범위 문제다**: 4항의 처방(지우지 말고 임계로 거른다)은 그대로 유효하고,
   > 손해가 가장 큰 쪽이 하필 우리처럼 성긴 그래프(위키 평균 차수 4.6)라는 것이 요지다.
   > 「약한 연결이 도달률을 만든다」를 커넥톰의 보편 성질로 적으면 안 된다.

5. **2단 순회.** 강한 엣지로 주 경로를 잡고 막히면 약한 엣지로 떨어진다. 임계 하나를 인자로
   노출하면 같은 저장소가 《정밀 탐색》과 《폭넓은 탐색》 둘 다가 된다. 단, 상위 10%가 가진 무게가
   계통마다 42~62%로 달라 **임계값 자체는 데이터에서 정해야 한다** — 상수로 박지 않는다.

   > **구현·검증(2026-09-21).** 같은 파일의 `two_stage()`. 「강한 엣지로 주 경로, 막히면 약한
   > 엣지로」를 **사전식 최단경로**로 구현했다 — 키가 `(약한 엣지 사용 수, 홉 수)` 인
   > Dijkstra다. 약한 엣지를 **버리지 않고 비싸게** 만드는 것이 핵심이고, 그래서 도달률이
   > 떨어지지 않는다. 최적성은 무작위 소규모 그래프 300개에서 전수 탐색과 대조해 확인했다
   > (`--selftest`, 불일치 0건).
   >
   > | 그래프 (θ) | 단순 BFS(상한) | 강한 엣지만 **버림** | **2단 순회** | 경로 강한엣지 비율 |
   > |---|---:|---:|---:|---|
   > | 위키 `wiki/` (θ=2) | 70.6% | 23.2% | **70.6%** | 45.2 → **72.5%** |
   > | KCg-m (θ=6) | 49.7% | 33.0% | **49.7%** | 1.3 → **76.8%** |
   > | DNge\* (θ=19) | 100.0% | 21.3% | **100.0%** | 8.5 → **60.8%** |
   >
   > 기준선을 함께 두면 「굵은 것만 따라가면 된다」가 얼마나 나쁜지가 보인다 — 최대무게 우선은
   > 위키 11.0% · KCg-m 1.0% · DNge\* 7.0% 밖에 못 닿는다.
   >
   > **임계를 상수로 못 박는다는 것은 이렇게 나타난다**: 같은 분위수 q=0.9 가 위키에서 θ=3,
   > KCg-m 에서 θ=3, DNge\* 에서 **θ=19** 다. 해석된 θ 는 출력에 함께 찍는다.
   >
   > **사람이 고르지도 않는다 — 규칙이 고른다 (2026-09-21).** 처음 구현은 분위수 `q` 를
   > 사람이 주고 「훑기」 표를 보며 골랐는데, 그러면 5항을 분위수까지만 지키고 **분위수 자체는
   > 사람이 박는** 셈이다. 게다가 쓸 만한 q 가 위키 0.75 · DNge\* 0.9 · KCg-m 0.99 로 갈려
   > 공통 상수가 없다 — q=0.75 를 커넥톰에 쓰면 θ 가 1~2 로 잡혀 엣지 대부분이 《강함》이 되고
   > 2단 순회가 단순 BFS 로 퇴화한다. 그래서 선정을 규칙으로 옮겼고 그것이 이제 **기본값**이다
   > (`--q auto`). 규칙은 **「2단 경로의 강한엣지 비율이 과반인 가장 큰 θ」** —
   > 「주 경로가 실제로 강한 엣지 위를 지나는, 가장 엄격한 임계」라는 뜻이다.
   >
   > | 그래프 | 규칙이 고른 θ | 그 전에 손으로 고른 값 |
   > |---|---:|---|
   > | 위키 `wiki/` | 2 | q=0.75 → 2 |
   > | 위키 볼트 전체 | 2 | q=0.75 → 2 |
   > | KCg-m 동종 induced | 6 | q=0.99 → 6 |
   > | KCg-m 2홉 폐포 | 41 | q=0.99 → 41 |
   > | DNge\* 동종 induced | 19 | q=0.9 → 19 |
   > | KCI 인용망 | 1 | 퇴화(무게 전부 1) |
   >
   > **여섯 값을 모두 재현한다.** 규칙도 기댓값도 한 사람이 만들면 자기채점이므로, 다른 세션이
   > 자기 훑기 표에서 독립으로 5/5 를, 선정기를 따로 구현해 값싼 세 그래프 3/3 을 확인했다.
   > 재현 산출물(`--suite`)도 **규칙 경로로 돈다** — 손으로 골랐던 상수는 실행에서 빠지고
   > 기대값으로만 남아 어긋나면 표 머리말에 찍힌다. 산출물이 규칙을 안 쓰면, 규칙이 망가져도
   > 재현이 침묵한다.
   >
   > 위키에서 쓸 만한 θ 가 2 하나뿐인 사정은 그대로다 — θ=3 이면 강한 엣지가 11.7% 밖에
   > 안 남아 주 경로를 만들 재료가 없다. 규칙이 고르는 값이 바로 그 2 다.
   >
   > **11항과 충돌한다는 것을 여기 적어 둔다.** 이 구현에는 부호가 없다. 11항이 경고한
   > 「반박이 가장 밀집한 자리를 지지와 똑같이 세는」 상태에 그대로 걸려 있고, 위키 링크에
   > 부호가 없어 지금은 잴 수도 없다. `Relation` 에 부호가 생기면 사전식 키의 3번째 자리에 넣는다.

6. **출력 구획은 실제로 벽에 가깝다 — 3번을 살린다. (전수 확정)** 하행뉴런만 봤을 때(43.0%)는
   《구획은 사전확률일 뿐》으로 읽혔으나, 그것은 구획을 건너 배포하는 것이 임무인 계통이라 그렇다.
   연합·감각 계통은 **83.2%·87.2%로 출력 무게의 대부분이 자기 구획에 머문다.** 따라서 범위는
   순위 가중치가 아니라 **주소의 일부**로 두는 쪽이 유비에 맞는다. 다만 아래 9번대로 **이것은
   출력 쪽 규칙이다.**

7. **파트너 수·집중도는 일반 원칙이 아니다.** 전수 기준으로 출력 파트너 수가 45~282로 6배,
   상위 3 집중도가 13.1~31.9%로 2.4배 차이난다. 「커넥톰은 이렇다」고 말할 수 있는 값이 아니므로
   설계 근거로 쓰지 않는다. (초판에서는 12배·3배로 적었는데, 60씨앗 표본이 DNge를 부풀린 값이었다.
   **차이가 줄어도 결론은 같다** — 계통 간 편차가 커서 못 쓴다.)

### 수렴(입력) 측정 — Concept 승격 규칙의 근거

같은 씨앗으로 들어오는 엣지도 쟀다. 발산과 다른 이야기를 한다.

전수 기준이다(수렴 → 발산 순으로 적는다).

| 측정 (전수) | KCg-m 수렴 → 발산 | DNge\* 수렴 → 발산 | Tm9 수렴 → 발산 |
|---|---:|---:|---:|
| 파트너 수 중앙값 | 269 → 282 | 258 → 279 | 34 → 45 |
| 무게 1~2 비율 | 84.0% → 82.6% | 55.9% → 56.4% | 68.8% → 54.4% |
| 상위 3 무게비중 | 19.2% → 17.4% | 14.9% → 13.1% | 46.0% → 31.9% |
| 상위 10% 엣지 무게비중 | 47.1% → 45.3% | **62.6% → 59.4%** | 48.7% → 42.6% |

8. **수렴 임계는 《개수》가 아니라 《무게》로 잡는다.** 「출처가 몇 개 모이면 Concept으로 올리는가」를
   개수로 정하면 안 된다는 것이 이 표의 요점이다. 연합 구조는 입력 파트너가 269개나 되지만 그중
   84.0%가 무게 1~2, 즉 잡음 바닥이다. 개수를 세면 아무 개념이나 승격되고, 무게 상위 꼬리를 보면
   실제 기여자만 남는다(상위 10%가 입력 무게의 47.1%). (2026-10-11: 초판 표본 수치 276·83.5%·48.3%를
   위 전수 표 값으로 바로잡았다.) `Promotion Flow`의 승격 조건은
   **출처 수가 아니라 가중 기여도**여야 한다.

9. **넓게 모아서 좁게 내보낸다 — 연합 구조에 한한 규칙이다. (전수 확정)** 연합 구조에서 최빈
   primary ROI 비중이 **수렴 62.1% · 발산 83.2%**로 21%p 갈린다. 입력은 구획을 넘어 들어오고
   출력은 자기 구획에 머문다. Concept 승격이 하는 일과 같은 형태다 — 출처(Layer 1)는 어디서든
   오고, 합성된 개념은 한 영역에 속한다. **6번은 출력 쪽 규칙이고 입력 수집에는 적용하지
   않는다**; 수집을 구획으로 막으면 연합이 일어나지 않는다.

   **비대칭의 방향이 계통마다 반대라는 것이 이 항의 근거다.** 하행뉴런은 수렴 68.7% · 발산
   43.0%로 **좁게 모아 넓게 뿌린다** — 연합 구조와 정확히 거꾸로다. 시각 전달은 양쪽 다 좁다
   (85.8% / 87.2%, 뉴런당 ROI 2개). 즉 《구획을 어디에 두는가》는 커넥톰의 보편 규칙이 아니라
   **그 계통의 임무를 따른다.** 이 저장소의 임무는 연합이므로 연합 구조의 방향을 따른다.

10. **어느 계통도 《깔때기》가 아니다 — 초판의 대조를 철회한다.** KCg-m은 입출력이 거의
    대칭이고(269↔282, 84.0%↔82.6%, 19.2%↔17.4%) 그 부분은 전수에서도 유지된다. 그러나 초판은
    하행뉴런을 「610→541로 모아서 내보내는」 대조군으로 삼았는데, **전수로는 수렴 258 · 발산 279로
    오히려 발산이 크다.** 60씨앗이 만든 착시였다. 파트너 수로 《모은다/편다》를 말할 수 있는 계통은
    셋 중 없다.

    남는 차이는 **무게 집중도**다 — 상위 10% 엣지가 가진 무게가 DNge 59~63%인 데 비해
    KCg-m 45~47%, Tm9 43~49%다. 하행뉴런은 파트너를 줄이는 것이 아니라 **소수 파트너에 무게를
    몰아준다.** 따라서 Concept 층은 《요약해서 줄이는 단계》가 아니라 같은 폭을 유지하며
    **가중치가 재배치되는** 단계로 본다 — 결론은 초판과 같되 근거가 파트너 수에서 무게로 바뀐다.

### 극성 측정 — Relation 에 부호가 필요한 이유

`consensusNt` 로 입력 시냅스 무게의 구성을 쟀다. 초파리 기준으로 ACh는 흥분, GABA·히스타민은 억제,
글루탐산은 주로 억제이나 맥락 의존이라 따로 둔다. 도파민·옥토파민·세로토닌은 조절계다.
《강연결》은 무게 5 이상으로 잘랐다(임의 절단이며 값 자체가 결론은 아니다).

| 입력 무게 구성 | KCg-m (연합) | DNge\* (운동출력) | Tm9 (시각전달) |
|---|---:|---:|---:|
| 흥분 | 74.7% → 강연결 65.1% | 58.0% → 58.3% | 53.3% → 52.9% |
| 억제 | 12.0% → **27.7%** | 27.2% → 27.5% | 35.0% → **42.5%** |
| 글루탐산(모호) | 0.5% | 12.1% | 11.1% |
| 조절 | **12.5%** | 0.2% | 0.0% |

11. **Relation 에는 부호가 있어야 하고, 부호는 《강한 엣지》에서 가장 중요하다.** 연합 구조에서 억제는
    전체 무게의 12.0%인데 강연결만 보면 27.7%로 두 배 넘게 뛴다(시각 전달도 35.0%→42.5%).
    **약한 연결은 대체로 흥분성이고 강한 꼬리에 반대 방향이 몰려 있다.** 4·5번대로 《강한 엣지로 주
    경로를 잡는》 순회를 부호 없이 구현하면, 반박이 가장 밀집한 자리를 골라 지지와 똑같이 세는 셈이
    된다. 무게와 부호는 **함께** 저장한다.

12. **지지/반박 외에 《조절》 종류가 따로 있다.** 조절계 입력은 연합 구조에만 유의미하게 존재한다
    (KCg-m 12.5%, 나머지 0%대). 이것은 내용을 주장하지 않고 **다른 연결의 무게를 바꾸는** 입력이다.
    이 저장소에도 대응물이 이미 있다 — 출처 신뢰도, 「이 판정은 폐기됨」, holder 표시 같은 것들이
    Relation 이 아니라 각 층에 흩어져 있다. 연합 층(Concept)에만 조절 입력이 붙는다는 것이
    관찰이므로, **Concept 층에 한해** 조절형 Relation 을 1급으로 두는 것이 유비에 맞는다.

13. **부호를 이진으로 강제하지 않는다.** 글루탐산이 두 계통에서 11~12%인데 초파리에서 그 극성은
    실제로 맥락 의존이다. 「지지 아니면 반박」으로 몰아넣으면 그 11%가 거짓 신호가 된다.
    부호는 《지지 / 반박 / 맥락의존 / 불명》을 담을 수 있어야 한다.

**측정의 한계**: 극성 표는 **처음부터 타입 전수**였다(Cypher 집계, KCg-m 입력 엣지 360,579개).
초판에 「계통당 씨앗 60개」라고 적었던 것은 발산·수렴에만 해당하고 극성에는 틀린 단서였다 —
바로잡는다. `consensusNt` 는 시냅스별 실측이 아니라 뉴런 단위 예측·합의값이다. 글루탐산의 극성은
학계에서도 확정적이지 않으므로 위 표에서 따로 두었고 억제에 합산하지 않았다.
강연결 절단(무게 5)은 임의값이다.

**이 항목 전체의 방법론 교훈**: 60씨앗 표본이 한 계통(DNge\*)에서 파트너 수를 2배 부풀렸고,
그 위에서 《모아서 내보낸다》는 대조를 세웠다가 전수 재측정으로 철회했다. **씨앗을 편의로 고르면
그 편의가 결론이 된다.** 계통 간 대조를 근거로 쓸 때는 전수이거나, 최소한 무작위 표본이어야 한다.

**가져오지 않는 것**: neuPrint의 계정·토큰 계층(로컬 단일 사용자 도구에 인증 계층은 비용만 는다),
데이터 버전의 필수 인자화(1번의 이유), 원격 API 의존(이 저장소는 로컬에서 완결되어야 한다).

> **2026-09-21 개정 — 「원격 API 의존 없음」을 부분적으로 되돌린다.**
> 배포되는 앱은 여전히 로컬에서 완결된다. 다만 **만드는 쪽**에는 커넥톰을 다시 잴
> 길이 필요하다 — 기준값이 낡았는지 확인할 방법이 「작성자를 믿는 것」뿐이면 안 되기
> 때문이다. 그래서 기능을 둘로 갈랐다(`src/core/connectome.py`):
>
> - **기록된 기준값 대조** — 의존성 없음. 배포본에서도 돈다. 서고의 관계 분포를
>   연합 구조의 실측값과 나란히 놓는다. **판정하지 않는다** — 「82% 닮았다」 같은
>   점수를 내놓으면 그 숫자를 올리는 것이 목표가 되고, 커넥톰은 참고 좌표이지
>   목표가 아니다.
> - **살아 있는 재측정** — extra `connectome`(`neuprint-python`) + 토큰이 있어야 한다.
>   **`install.ps1`의 $pick 1~4 어느 가지에도 그 extra가 없다.** 설치 파일을 받은
>   사람에게는 선택지로도 보이지 않고, 없으면 라우트가 400에 「이 설치에 포함되지
>   않았습니다」를 담아 답한다(판독 계획이 CPU 환경에서 하는 것과 같은 모양).
>
> 배포에서 빠지는 것을 시험이 지킨다(`tests/test_connectome.py::TestExcludedFromDistribution`) —
> extra 이름을 설치 선택지에 슬쩍 넣는 것은 diff 한 줄이라 사람 눈으로는 지나간다.
>
> 같은 날 `jt725/scripts/cns_structure_stats.py`로 네 표를 다시 뽑아 **D-128의 24개
> 수치가 전부 일치**함을 확인했다(발산·수렴 13초, 구획화·극성 30초 — 읽기 전용).
> 이 항의 「작성자를 믿는 대신 돌려서 확인하라」는 단서가 실제로 지켜진 셈이다.
생물학 쪽에서 비유로만 남는 것도 명시해 둔다 — 스파이킹 동역학, 가소성, 신경조절은 《계속 돌아가는
물리계》의 성질이라 문서 저장소에 옮길 대응물이 없다.

### 구현 기록 (2026-09-21)

`neuprint-python`·API·토큰은 **들어오지 않았다.** 가져온 것은 그 측정에서 나온 규칙뿐이다.
시험은 `tests/test_d128.py` 38건.

| 항 | 판정 | 어디에 |
|---|---|---|
| 1 데이터 버전은 출력에 각인 | 구현 | `src/core/corpus_version.py` · 붙는 자리 다섯: 교환 스냅샷(`core/snapshot.py::build_snapshot`), 사전 내보내기(`core/annotation_dict_io.py::export_dictionary`), 인용 내보내기(`routers/annotation.py` citation-marks/export), 경계 CSV(`routers/composition.py` boundaries/export.csv), 텍스트레이어 PDF 메타데이터(`export/text_layer_pdf.py`) |
| 2 구 ID를 죽이지 않는다 | 구현 | `src/core/entity_id_map.py`(장부) · `core/entity.py::merge_concepts` · `get_entity`가 옛 id를 새 id로 안내 |
| 3 질의 API는 좁게 | 이미 충족 + 못 박음 | 읽기 문은 셋뿐이었다(`get_entity`·`list_entities`·`list_entities_for_page`) — 순회 엔드포인트가 없다. `core/entity.py::QUERY_SURFACE`로 규약을 적고 시험으로 고정 |
| 8 승격은 개수가 아니라 무게 | 구현(저울이고 잠금장치가 아니다) | `src/core/promotion.py` · `promote_tag_to_concept`이 `evaluate_promotion`을 거친다. **판정은 기록하되 막지 않는다** — 무게가 모자라도 연구자가 누르면 승격되고 `concept_features.promotion`에 `eligible: false`가 남는다. 막으려면 `require_weight=True`. 표만 보면 잠긴 줄 알기 쉬워 적어 둔다 |
| 9 넓게 모아 좁게 내보낸다 | 구현 | `promotion.gather_sources`는 문헌으로 거르지 않고, Concept은 `scope_document` 하나를 갖는다. 적용 **범위**는 `SCOPE_BLIND_COLLECTION_NOTE` |
| 10 깔때기가 아니다 | 구현 | 승격이 Tag를 지우거나 합치지 않음을 시험으로 고정하고, 줄어든 《수》 대신 무게 배치를 `concept_features.promotion`에 적는다 |
| 11 부호는 강한 엣지에서 중요 | 구현 | `relation.schema.json`에 `weight`·`polarity`를 함께 두고, `core/relation_polarity.py`의 `strong_edges`·`unsigned_strong_relations`. 임계는 상수가 아니라 `suggest_strong_threshold`가 분포에서 정한다 |
| 12 조절은 따로 있는 종류 | 구현 | `relation.schema.json`의 `mode: modulate` + `object_type: relation`. 연합 층 밖을 가리키면 `validate_relation_semantics`가 거부한다 |
| 13 부호를 이진으로 강제하지 않는다 | 구현 | `polarity` enum 넷(support·refute·context_dependent·undetermined). 적히지 않은 것을 지지로 읽지 않는다(`polarity_of`) |
| 6 출력 구획은 벽에 가깝다 | 구현 | `src/core/concept_scope.py` — 범위는 순위 가중치가 아니라 **주소**다. 다른 문헌의 개념은 순위가 낮아지는 것이 아니라 목록에 들어오지 않고, 전역(null)은 모든 주소에 걸린다. `list_entities`의 `scope_document` 필터와 목록 라우트의 `?scope=`. **이것이 입력 쪽으로 번지지 않는 것**을 `test_collection_side_is_not_walled`가 지킨다 |
| 7 파트너 수·집중도는 근거가 아니다 | 구현(금지의 이행) | 구현할 기능이 아니라 **판정에 들어가지 못하게 하는 일**이다. `promotion.METRICS_NOT_USED_FOR_VERDICT`에 이름을 적고, 잡음 출처를 500개 더해도 판정이 흔들리지 않는지·집중도만 다른 두 묶음이 같은 판정을 받는지를 `TestPartnerCountIsNotEvidence`가 잰다 |
| 4·5 | 이 저장소 밖 | 위키 순회 쪽(`jt725/scripts/graph_two_stage.py`). 4항이 계약으로 적어 둔 `Relation.weight` 자리는 11항과 **함께** 생겼다 — 무게만 있고 부호가 없으면 반대 방향이 몰린 강한 꼬리를 지지와 똑같이 세게 되기 때문이다 |

**구현하며 드러난 것**

1. **CSV의 머리말 줄은 산출물을 깬다.** 경계 CSV에 코퍼스 해시를 주석 한 줄로 얹었더니
   열 이름이 둘째 줄로 밀려 `test_segmentation.py`가 바로 걸렸다. 이 파일에는 이미
   `l4_commit`이라는 《행별 출처》 열이 있어 그 옆에 `코퍼스` 열로 붙였다. 각인은 《파일에
   남기는 것》이 목적이지 《맨 위에 두는 것》이 목적이 아니다.

2. **승격 무게는 확정본(L4)이 있어야 잰다.** 무게 도출이 「그 단위가 이 개념을 몇 번
   건드렸는가」이므로, L4가 없는 저장소에서는 값이 Tag 수로 떨어진다 — 그것이 곧 8항이
   막으려는 《개수로 세기》다. 떨어진 값이 잡음 바닥(1~2) 아래라 **열리지 않고 닫히는** 쪽이라는
   것을 시험으로 고정했다(`test_without_confirmed_text_it_fails_closed`).

3. **장부는 Relation이 아니라 별도 테이블이어야 했다.** `Relation`에 `supersedes` 서술어를
   두는 쪽을 먼저 봤으나 셋이 걸렸다 — ① `/entities/relation` 목록이 화면에 그대로 뜨므로
   내부 장부가 연구자가 보는 관계 목록을 오염시킨다(2항은 《보이지 않는 장부》라고 못 박았다)
   ② `subject_type` enum이 `agent|concept` 둘뿐이라 Tag 승격을 담지 못한다 ③ 옛 id를 물을
   때마다 `relations/*.json`을 전수 훑어야 한다. 그래서 `core_entities/id_map.json` 하나다.

4. **새 필드를 더하자 《화면이 그것을 지우는》 자리가 생겼다.** `entity-manager.js`의
   `_collectFormData`가 Concept을 저장할 때 `concept_features: null`·`metadata: null`을
   무조건 보내고 있었다. 예전에는 둘 다 늘 비어 있어서 무해했는데, 8항의 승격 근거가
   `concept_features.promotion`에 들어가는 순간 **연구자가 설명 한 줄만 고쳐도 그 기록이
   통째로 사라지는** 길이 됐다. 예외도 경고도 없다. 저장 계층에 필드를 더할 때는
   **그 필드를 쓰지 않는 기존 화면 코드가 무엇을 보내는지** 함께 봐야 한다
   (`tests/test_entity_manager_js.py`가 이 자리를 지킨다).

5. **규약이 코드에만 있으면 쓰이지 않는다.** 처음에는 `merge_concepts`를 코어 함수로만
   두었다. 그런데 병합할 길이 화면에 없으면 장부는 영영 비어 있고, 2항은 「구현했다」고
   적혀 있지만 실제로는 아무 일도 하지 않는다. 라우트(`entities/concepts/merge`)와
   목록의 「합치기」 단추까지 가야 규약이 데이터가 된다.

6. **「원래 깨져 있는 시험」은 없었다 — 시험이 설치되지 않은 extra에 의존하고 있었다.**
   전체 슈트의 실패 넷(`test_ocr_honkoku` 3 · `test_page_survey` 1)을 두 세션이 각각
   「기존 실패」와 「동시 실행 경합」으로 오진했다. **둘 다 틀렸다.** 원인은 둘:
   ① `honkoku_engine._process`가 잡을 예외(`ModelSetupError`)를 가져오려고
   `honkoku_ocr`을 **무조건** import해서, 「모델 없이 계약만 잰다」고 적어 둔 시험이
   가짜 OCR을 넣었는데도 `ModuleNotFoundError`로 죽었다.
   ② `test_page_survey`의 `FakeVision`에 `providers`가 없어 `llm_vision`이 조용히
   《사용 불가》로 떨어졌고, 그래서 훈점 엔진 후보가 전부 사라져 **선택 extra가 설치된
   환경에서만 통과하는 시험**이 됐다.
   둘 다 고쳤다(없으면 《결코 맞지 않는》 예외 대역 · 비전 지원 프로바이더 대역).
   교훈은 **「환경이 다르면 답이 다르다」를 먼저 의심하는 것**이다 — main 체크아웃
   `.venv`에는 onnxruntime이 있고 워크트리 `.venv`에는 없어서 두 환경이 다른 답을 냈다.

7. **목록은 장부를 보지 않았다 — 브라우저로 눌러 봐야 드러났다.** `get_entity`만
   `id_map`을 읽고 `list_entities`는 읽지 않아서, 화면 《목록》에서는 이미 합쳐진 개념에
   「합치기」 단추가 그대로 남고 《→ 새 ID》 표시도 뜨지 않았다. 시험 47건이 전부 초록이었고
   `get_entity` 경로만 재고 있었기 때문이다. **한 규칙을 여러 읽기 문이 나눠 쓰면, 시험이
   그중 하나만 재는 한 나머지는 조용히 빠진다.**

### 독립 검증 (2026-09-21) — Codex는 두 번 다 끊겼고, 서브에이전트가 대신했다

**Codex 교차검증은 두 번 다 결론을 내지 못했다.** 1차는 프롬프트의 「모지바케가 보이면
멈추라」가 너무 넓어 PowerShell 오류 출력이 깨진 것을 보고 중단했고(74,059 토큰),
프롬프트를 소스 파일로 한정해 다시 돌린 2차는 **크레딧 소진**으로 끊겼다(73,507 토큰).
중단 직전 「승격 가중치의 대체 계산」과 「병합 후 엔티티 저장 경로」를 의심 지점으로
지목했는데, **앞의 것이 실제 결함이었다.**

크레딧이 회복되기 전이라 **격리 워크트리의 서브에이전트**에게 같은 네 축 질문을 주되
작성자의 결론은 감추고 맡겼다(작성자 ≠ 검증자를 다른 방법으로 지킨 것이다).
그 검증이 아래를 찾았고 전부 고쳤다.

| 발견 | 무엇이 틀렸나 | 고침 |
|---|---|---|
| **① 승격이 《개수》로 열렸다** (Important) | 확정본이 없으면 무게가 `Tag 수`로 떨어졌다. **한 단위에 같은 표면형 Tag가 셋이면 무게 3.0**으로 임계를 그대로 넘는다 — 8항이 막으려던 바로 그것이 복원된다. 확정본이 **있어도** 표면형이 문자 그대로 일치하지 않으면(이체자·신자체) 같은 자리로 떨어지므로 예외가 아니라 상시 경로였다 | 대체 계산을 없앴다. 못 재면 `measured: false` · 무게 0이고 승격 근거가 되지 않는다. 「재 봤더니 0」과 사유 문구를 나눴다 |
| **② 순환 병합** (Important) | B→A 뒤 A→B를 코어가 막지 않아 장부에 순환이 섰다. 조회는 멎지 않지만 **《대체되지 않은》 개념이 하나도 남지 않아** 화면에서 되돌릴 길이 사라진다(삭제 금지라 장부를 지울 수도 없다). 화면 필터가 유일한 방어였는데, 라우트 직접 호출과 낡은 탭에서 뚫린다 | `merge_concepts`가 이미 대체된 목표를 거부한다 — 장부가 본체이므로 방어도 장부 쪽에 둔다 |
| **③ 고리 따라가기 복제** (Minor) | `resolve_id`와 `_annotate_superseded`가 같은 규칙을 각각 구현했고 **이미 갈라져 있었다**(한쪽만 순환에 경고) | `entity_id_map.follow_chain` 하나로. 복제가 되살아나면 시험이 잡는다 |
| **④ 깨진 장부를 덮어쓴다** | 검증자는 「장부가 깨지면 2항이 조용히 꺼진다」까지 봤는데, 그보다 나쁜 것이 있었다 — 그 뒤 첫 병합이 `record_mapping`으로 파일을 새로 써서 **남아 있던 매핑을 영영 지운다** | 읽기는 빈 장부로 잇되(서고는 열려야 한다) **쓰기를 막는다** |
| **⑤ 잔여** | `metadata.weight` 오타가 승격 전체를 영어 traceback으로 떨어뜨림 · `source_ids` 중복이 「2건 합쳤다」로 거짓 보고 | 각각 감싸기·중복 제거 |

**가장 값진 발견은 「시험이 초록인데 동작이 틀린 자리」였다.** `test_without_confirmed_text_it_fails_closed`가
Tag 30개를 **서로 다른 단위 30개에** 하나씩 흩어 놓고 「닫힌다」를 확인하고 있었다. 그
배치에서만 무게가 바닥에 깔린다 — 시험이 고정한 것은 코드의 성질이 아니라 **픽스처의
성질**이었고, 독스트링은 「그 성질을 여기 고정한다」고 적고 있었다. 지금은 개수가 위력을
발휘할 수 있는 배치(한 단위에 몰아 주기)로 잰다.

검증자가 `rejected`로 돌려보낸 것도 기록해 둔다(되풀이 올라오지 않게): 주입 키
(`superseded_by`)가 디스크에 닿는 경로 없음 · `_digest`는 플랫폼을 넘어 안정적 ·
`?scope=`의 빈 문자열과 없음은 구분됨 · 6항과 9항이 서로 새지 않음 · 새 모듈 사이 순환
import 없음.

### 사각지대 실측 (2026-09-22) — 초록은 「돌았다」가 아니다

Codex 교차검증이 또 크레딧에 막혀(세 번째) 기다리는 동안, **사람 눈이 아니라 기계로**
같은 질문의 일부에 답했다. 시험 전체(1,495건)가 도는 동안 `sys.monitoring`의 `PY_START`로
D-128 모듈 여섯 + `entity.py`의 **함수 진입**을 기록했다. 이 저장소가 古典籍 Lite·Full의
사각지대를 찾은 것과 같은 방법이다(CLAUDE.md 「올릴 때 절차」 3).

줄 커버리지로는 보이지 않는 것을 묻는다 — 「import돼서 `def` 줄이 실행됐다」가 아니라
**「그 함수의 본문이 한 번이라도 돌았는가」**다. 결과는 69개 중 60개 진입, 안 도는 것 아홉.

| 안 도는 것 | 성격 | 한 일 |
|---|---|---|
| `connectome.measure_reference`·`_share` | **시험에서는 안 돈다**(자동 시험이 neuPrint 에 붙지 않는다). 「neuprint가 없어서」라고 적었다가 **틀린 것으로 드러났다** — 이 PC 에는 extra 와 토큰이 있어 게이트가 열린다 | 손으로 돌렸고 **결함 둘이 나왔다**(아래 절). 시험은 질의문과 상수를 검사한다 |
| `connectome._token_from_file` | **덮을 수 있었는데 안 덮었다.** neuprint 없이도 도는 코드다(파일을 읽고 파싱할 뿐). 비밀을 다루는데 시험이 환경변수 쪽만 덮고 있었다 | 시험 7건. 그중 하나는 `_token_present`와 **두 파서가 어긋나는지**를 잰다 |
| `concept_scope.address_of`·`resolve_by_label` | **죽은 코드.** 부르는 곳이 어디에도 없다 | 걷어냈다 — 아래 |
| `entity_id_map.successors` | **죽은 코드.** `predecessors`는 시험이 쓰는데 이쪽은 아무도 안 쓴다 | 걷어냈다 |
| `entity.py:153 _get_source_head_commit` | **중복 정의** — `interpretation.py:232`와 본문이 같다(Phase 8부터, D-128과 무관) | 백로그로 넘긴다. `entity.py`가 `interpretation.py`를 들이면 순환 import 위험이 있어 한 줄로 끝나지 않는다 |
| `entity.auto_create_units_from_text` | **죽은 코드** — 부르는 곳 없음(D-128과 무관) | 백로그 |
| `entity.create_unit_from_source` | 라우트(`interpretations.py:676`)가 부르는데 시험이 한 번도 안 들어간다(D-128과 무관) | 백로그 |

**`resolve_by_label`을 지운 이유를 남긴다.** 이 모듈의 계약은 「**거르기만 하고 정렬하지
않는다** — 정렬하는 순간 범위가 순위를 만들어 6항이 버린 쪽으로 간다」인데, 같은 모듈의
그 함수가 `sorted(hits, key=…scope_document…)`로 **정렬하고 있었다.** 독스트링은 「범위 밖은
애초에 목록에 없으니 걸러진 뒤의 순서 이야기다」라고 변론했고 그 변론에도 일리가 있다.
그래도 지웠다 — **죽은 코드가 규칙의 예외를 품고 있으면, 다음 사람이 변론을 읽지 않고
배선한다.** 「같은 라벨이 문헌마다 다른 개념일 수 있다」는 문제는 여전히 참이므로,
필요해지면 6항을 다시 열고 결정으로 남긴 뒤 만든다.

**그리고 시험이 초록이면서 놓치고 있던 것이 하나 더 있었다 — 라우트는 있는데 화면이
없었다.** `connectome-comparison`을 부르는 곳이 `src/app/static/` 전체에서 0건이었다.
D-128 후속을 「구현됨」으로 적은 것은 거짓이 아니지만(라우트는 돈다), 이 저장소의 사용자는
비개발자 연구자이고 **URL을 손으로 치는 것은 기능이 아니다.** 게이트가 400에 담는 한국어
사유도 「화면에 그대로 띄울 수 있어야 한다」고 적어 두었는데 띄우는 곳이 없어 그 목적이
미달이었다.

**단추를 처음에는 해석 도구 바(`interp-toolbar`)에 붙였다가 옮겼다 — 그 도구 바가
죽어 있었기 때문이다.** 붙여 놓고 headless Chrome 으로 눌러 보니 보이지 않았고,
조상을 거슬러 올라가 보니 `#interp-panel` 자체가 **어느 모드에서도 `display:none`**
이었다. 그 패널을 여는 것은 `_switchMode("interpretation")` 하나인데
`data-mode="interpretation"` 탭이 index.html 에 없다 — 해석 편집기가 표점·현토·번역·
주석·인용 다섯으로 갈라지면서(D-096) 남은 자리로 보인다. 그래서 그 도구 바의 기존
단추 둘(「단위 만들기」·「LLM에게 요청」)과 공용 「저장」까지 함께 보이지 않는다.
**이것은 D-128과 무관한 기존 결함이고 백로그로 넘긴다**(B-008). 커넥톰 단추는 살아
있는 엔티티 사이드바의 「+ 새 엔티티」 옆에 둔다.

여기서 배운 것: **「시험이 JS 에서 라우트 이름을 찾았다」는 「사람이 누를 수 있다」가
아니다.** 앞선 병합 검증이 `interpState` 를 손으로 넣는 우회를 썼기 때문에 이 죽은
패널을 보지 못했다. 화면 검증은 사용자가 걷는 길 — 문헌 펼치기 → 쪽 열기 → 패널 열기 —
을 그대로 걸어야 한다.

시험 11건을 더했고 **여덟 가지를 실제로 깨뜨려 빨간불을 확인했다** — 화면이 라우트를 안
부르면 · 단추 id가 사라지면 · 사유를 한 줄로 뭉개면 · 항목 이름을 화면이 스스로 적으면 ·
기준값을 화면에 박으면 · 줄을 합쳐 총점을 만들면 · 두 토큰 파서가 갈라지면 · 따옴표를 안
벗기면. 전부 빨강으로 바뀌었다.

### 살아 있는 재측정이 정본과 다른 자로 재고 있었다 (2026-09-22)

화면이 생기고 나서야 **「기준값 다시 재기」를 실제로 눌러 볼 수 있었다.** 그때까지
`measure_reference`는 시험에서 한 번도 돌지 않았고(neuprint 미설치를 이유로 《못 재는
자리》로 적어 두었다), 실은 이 PC 에는 extra 와 토큰이 **있어서** 게이트가 열린다.
눌러 보니 숫자가 이렇게 나왔다.

| 칸 | 기록된 값 | 고치기 전 재측정 | 고친 뒤 재측정 |
|---|---:|---:|---:|
| 지지 | 74.7% | **22.0%** | 74.73% |
| 반박 | 12.0% | 12.1% | 12.05% |
| 모호 | 0.5% | 0.2% | 0.47% |
| 조절 | 12.5% | **65.2%** | 12.53% |
| 강연결 지지 | 65.1% | (재지 않음) | 65.06% |
| 강연결 반박 | 27.7% | (재지 않음) | 27.65% |

질의가 정본(`jt725/scripts/cns_structure_stats.py::polarity_table`)과 **네 군데** 달랐다.

| 자리 | 정본 | 이쪽 | 결과 |
|---|---|---|---|
| 신경전달물질 | `consensusNt`(합의값) | `predictedNt`(기계 예측) | 조절 12.5% → 65.2% |
| 무게 | `w.weight IS NOT NULL` | 조건 없음 | — |
| 계통 대조 | `=~`(전체 일치) | `STARTS WITH`(접두) | `KCg-m*` 변종까지 끌어옴 |
| 분모 | `unclear`도 센다 | nt가 null인 행을 버림 | 「아는 것들 사이의 비율」이 됨 |

**그리고 더 나쁜 것이 있었다 — 거짓 이름표.** `measure_reference`가
`{**RECORDED_REFERENCE, "source": "직접 질의"}`로 돌려주어, 실제로 다시 잰 것은
`polarity` 하나인데 `noise_share`·`top10_share`·`polarity_strong` 세 줄에까지
「방금 쟀다」가 붙었다. 대조 다섯 줄 중 **셋이 거짓**이 되는 자리다. 무게 분포는
부호 집계 질의로 뽑을 수 없으므로 애초에 이 함수가 잴 수 없는 값이다.

고친 뒤 다시 재니 여섯 칸 모두 **±0.0005 안**에서 기록된 값과 맞는다(기록값이 소수
3자리로 반올림된 수준). 이것으로 두 가지가 동시에 확인됐다 — 질의가 틀렸었고,
**D-128에 기록된 기준값은 정확하다**(2026-09-22 살아 있는 데이터베이스로 독립 재확인).

배운 것을 코드에 남겼다. 주석에 「정본과 같아야 한다」고 적어 두었지만 네 군데가
달라진 것을 아무도 몰랐다 — **주석은 코드를 지키지 못한다.** 그래서 질의를
`POLARITY_QUERY` 상수로, 분류를 `NT_CLASSES`·`STRONG_CUT`으로 꺼내고 시험이 그것을
검사한다(정본 스크립트는 이 저장소 밖에 있어 의존할 수 없다). 다시 잰 칸은
`LIVE_FIELDS`로 밝히고, `compare()`가 줄마다 `reference_live`를 붙여 화면이 ◆로
표시한다 — 「다시 재기」를 누른 사람이 다섯 줄 전부 새 값이라고 여기지 않게.

여기에도 **열 가지를 깨뜨려 빨간불을 확인했다**(기계 예측값으로 되돌리기 · 무게 조건
빼기 · 접두 대조 · 분모에서 모르는 것 빼기 · 질의 칸 이름 어긋나기 · 글루탐산을
억제에 합산 · 강연결 절단 바꾸기 · 기록된 값에 거짓 이름표 · 줄이 출처를 안 밝힘 ·
화면이 표시를 안 그림).

**이 측정의 한계를 밝힌다.** 「들어갔다」는 「제대로 잰다」가 아니다 — 한 번 들어갔어도
분기 절반이 안 돌 수 있고, 시험이 값을 확인하지 않아도 진입은 기록된다. 이 측정이 짚는
것은 **초록인데 한 줄도 안 도는 자리**뿐이고, 그 이상을 주장하면 안 된다. 그리고 **다른
모델의 눈은 아직 없다** — Codex 교차검증은 2026-09-22 기준 세 번째로 크레딧에 막혀
예약 대기 중이다(프롬프트는 발견을 즉시 파일에 적게 고쳐 두었다 — 두 번 다 죽으면서
아무것도 남지 않았기 때문이다).
---

## D-129: 경계 판정을 편성에 붙인다 — 두 길을 다 돌리고, 어느 쪽도 문지기로 쓰지 않는다

> **일부 바뀜(2026-10-11 정리)**: 판정을 편성에 붙이는 방식은 그대로다. 본문 판정의 주는 D-136에서 decider로 갔다가 D-139에서 다시 Jev(decider v1.1은 폴백).

**날짜**: 2026-09-21(설계·구현) · **2026-09-22 확정**
**상태**: 확정 · **구현됨**(미결은 아래 「아직 안 한 것」 — 실서고 화면 검증) · **2026-09-27 Jev 1차 거름망 적용**(아래 「적용 기록」)

> 설계 초안은 `docs/design-boundary-judge.md`, 실측 전문은 `git show 11944f1:docs/_archive/2026-09-22_sessions/session_jev_structure.md`.
> 이 항은 그 초안을 결정으로 받아들인 것이고, **초안에 없던 것을 더하지 않았다** — 더한 것은
> 「무엇이 그 주장을 지키는가」(맨 아래 표)와 그것을 얻으려다 드러난 구멍 하나뿐이다.

**배경**: 판정 모델(TypeSafe Jev)은 글을 만들지 않고 《예·아니오 확률》과 《고르기》만 돌려준다.
지어낼 자리가 형식에 없다는 뜻이라, D-125가 생성 모델에게 맡긴 《글이 시작하는 행 고르기》를
이 모델로 다시 물을 수 있다. 문제는 그 답을 기존 규칙 층계(D-116·D-117·D-119)와 **어떻게
합치느냐**였고, 두 책에서 재 보니 합치는 방식이 결과를 뒤집었다.

**한 줄**: 두 길(규칙·모델)을 다 돌리고, 어느 쪽도 문지기로 쓰지 않으며, 둘이 얼마나
어긋나는지를 사람에게 보이고, 고르는 일은 사람이 한다.

### 채택한 것

**1. 규칙 후보로 모델의 답을 거르지 않는다 — 후보 집합은 합집합이다.**
천진담초(일기류)에서는 《규칙 ∩ 모델》이 가장 좋았다(정밀 0.729 → 0.875, 재현 0.972 유지).
그 결과만 보고 교집합을 택했으면 문집에서 무너졌다 — 운양집_01에서 같은 구성은 **재현
0.880 → 0.176**이다. 규칙 후보로 거르는 순간 규칙의 재현(0.183)을 그대로 물려받기 때문이다.
**규칙이 못 보는 책에서는 모델도 함께 눈이 먼다.** 규칙은 가산점이지 문지기가 아니다.
합치는 자리는 화면의 `_mergeLlmProposals` 하나다 — 같은 자리면 근거만 보태고(규칙 근거를 지우지
않는다), 새 자리면 후보로 더하며, **사람이 억제한 자리는 모델이 가리켜도 되살리지 않는다.**

**2. 문턱은 상수가 아니라 이 책에서 뽑는다.**
운양집_01에서 0.8이 들었던 것은 0.8이 특별해서가 아니라 **0.94와 0.77 사이가 비어 있었고**
0.8이 그 빈 구간에 떨어졌기 때문이다. `derive_toc_threshold()`가 확률 높은 것부터 내려가며
**자기 검증**(고른 행에서 제목이 실제로 시작하는가 — 코드가 공짜로 확인한다)이 깨지는 직전에서
자른다. 같은 책에서 0.94를 내놓고 고정 0.8과 **같은 14건**을 고른다(오답 0). 달라지는 것은
절벽이 다른 곳에 있는 책에서다. 답이 다섯 개도 안 되면 절벽을 말할 근거가 없으므로 그때만
0.8로 물러서고, 요청이 숫자를 주면 그 값으로 고정한다(비교·재현용).
왜 분위수가 아닌가: 백분위는 분포와 무관하게 **언제나 같은 비율을 자르므로** 고른 것이 대부분
맞는 책에서는 맞는 자리까지 잘라 낸다.

**3. 자기 검증은 확률과 다른 관문으로 따로 선다.**
확률 문턱 하나만 두면, 답이 적어 문턱이 0.8로 물러설 때 **자기 검증에 실패한 답이 그대로
들어온다**. 반대 배치를 시험에 걸어 찾았다(답 4개에서 엉뚱한 행 하나가 통과했다). 그래서
`toc_picks_to_proposals`가 확률과 무관하게 `sim < 0.85`인 답을 세우지 않는다.
한계는 남긴다 — 「續昇平館集」이 「昇平館集」 행을 고르는 접두 관계는 여기서 떨어지고,
그 자리는 규칙·본문 판정 후보로 사람에게 남는다.

> **얼마나 《다른》 관문인지 쟀다(2026-09-22, 호출 0건, 정렬 세션의 방법 — 라벨 없이 순위 상관만
> 보면 두 지표가 같은 순서를 내는지 알 수 있다).** 운양집_01의 고름 25건에서 **`prob ↔ sim`
> 순위 상관 +0.804**로 **둘은 꽤 같이 움직인다.** 상위 8건 집합 일치도는 4/8이라 정작 중요한
> 상단에서는 갈린다.
>
> **그리고 이 책에서는 자기 검증이 한 번도 구속하지 않았다** — 확률 0.8을 통과했는데 자기
> 검증에서 떨어진 것이 **0건**이다(반대는 3건: 「續昇平館集」·「○雲嶽飮泉集」 등이 sim은 높은데
> 확률에서 떨어졌다). 이 관문이 실제로 무언가를 막은 것은 **반대 배치 시험 안에서뿐**이다.
> 그러니 「확률만 두면 샌다」는 **성질로는 참이지만 이 책에서 자주 일어나는 일이 아니다.**
> 없애자는 뜻은 아니다 — 답이 적어 문턱이 물러서는 책에서 도는 안전장치이고 공짜다. 다만
> **《두 관문이 늘 서로 다른 일을 한다》고 읽으면 안 된다.**
>
> 덤으로 `sim ↔ top_sim` 상관이 **+0.996**이다 — 사실상 한 값이다. 모델이 대개 1위 후보를
> 고르기 때문이다. `top_sim`을 함께 기록하는 것은 《없음》으로 답한 항목을 볼 때만 뜻이 있다.
>
> 해상도: n=25라 **4%보다 드문 쌍은 이 상관이 못 본다.**

**4. 후보는 코드가 만들고 모델은 고르기만 하되, 《없음》을 반드시 선택지에 둔다.**
없는 것을 고르게 하면 지어내기를 강요하는 셈이다. 실제로 잘못 고른 4건은 전부 《첫 글자가 같은
행》이었다. 선택지 밖의 답을 말하면 코드가 《없음》으로 되돌린다. 목차 대조를 choice로 바꾸니
운양집_01에서 **9 → 14항목**이 되었고 그 14개는 제목이 고른 행에서 실제로 시작했다(불일치 0).
본문에 없는 75항목에는 《없음》을 골랐다(문턱 0.8에서 100%). 83회 호출 · $0.0022.

**대조군으로 확인했다(2026-09-22, 84회 · $0.0022).** 제목 A를 묻되 후보는 다른 항목 B의 것을
주면 정답은 거의 언제나 《없음》이다. 달성 가능한 최대치(빌린 창에 A의 진짜 행이 든 쌍을 뺀 값)가
98.8%인데 **관측이 98.8% — 천장에 붙었다**(천장 쌍을 빼면 83/83 = 100%). 실제 조건의 《없음》
비율 69.9%와 **+30.1%p** 갈리므로, 모델이 유사도 1위를 기계적으로 집는 것이 아니다. 자기검증과
확률을 **둘 다** 통과한 헛것은 0건이다. 유일하게 《없음》이 아닌 답은 바로 그 천장 쌍이었고
(「擊磬集」의 진짜 행이 빌린 창에 우연히 들어 있었다) 모델이 그것을 맞게 골랐다.
전문은 `git show 11944f1:docs/_archive/2026-09-22_sessions/session_jev_structure.md`의 「대조군」 절.

**5. 목차가 답하는 층과 본문 판정이 답하는 층을 나눈다.**
총목이 답하는 것은 권·集(층위 1~2)이고 본문 판정이 답하는 것은 그 안의 낱글이다. 같은 층에
두면 트리가 《集과 작품이 형제》인 꼴이 된다. `nest_under_toc`이 각 본문 후보 앞에 선 가장 가까운
목차 후보의 층위 + 1을 준다. **목차 후보가 하나도 없으면 아무것도 바꾸지 않는다**(일기류에서는
본문 판정이 곧 낱글의 층이다).

**6. 사람에게는 문턱이 아니라 《상위 몇 개》를 묻는다.**
0.7이라는 숫자는 사람에게 뜻이 없다. 손잡이는 개수로 묻고 코드가 확률 내림차순으로 자른다.
움직이면 목록이 그 자리에서 늘고 준다(D-121의 《미리 보기》와 같은 태도). 그러려면 확률이
브라우저에 있어야 하므로 응답에 행마다의 확률을 실어 보낸다 — **다시 부르지 않는다.**

**7. 모델의 확률은 `confidence` 축이지 `weight` 축이 아니다.**
D-128 11항에서 `Relation`의 두 축이 갈라졌다 — `weight`는 《관계가 얼마나 굵은가》, `confidence`는
《그것이 참인가》다. 판정 모델의 확률은 뒤엣것이다. 화면의 확신도 칸(규칙의 고정 0.6·가산점)과도
섞지 않는다. 척도가 다른 둘을 한 칸에 넣으면 사람이 비교할 수 없다 — 모델 확률은 배지와
정렬에만 쓴다. 임계도 같은 이유로 다른 질문이다: `suggest_strong_threshold()`(무게 분포의
90분위)가 답하는 것은 《두꺼운 꼬리가 어디부터인가》이고, 여기의 문턱이 답하는 것은
《어느 확신도부터 믿을 만한가》다.

**8. 두 길이 얼마나 어긋나는지 한 줄로 보이되, 그 값으로 아무것도 자동으로 바꾸지 않는다.**
밀도비·합의율 둘을 화면이 계산한다(서버에 새 상태를 두지 않는다 — 규칙 후보 수·모델 후보 수·
겹친 수가 이미 브라우저에 있다). 이 줄은 **판정이 아니라 모름의 표시**다: 어느 쪽이 틀렸는지
그 값은 말해 주지 않는다. 경계값(2배·80%)은 **임시다** — 책 둘에서 나온 값이라 아직 가설이고,
정답이 없어도 재는 값이라 서고의 아무 문헌에서나 모을 수 있으므로 모아서 정한다.

**9. 라우트를 늘리지 않고 저장하지 않는다.**
기존 `POST …/segmentation/structure/llm`(D-125)이 `engine: "llm" | "jev"`(기본 `"llm"`)를 받는다.
라우트가 늘면 CLAUDE.md·AGENTS.md의 숫자와 기계 검사(D-079)까지 함께 고쳐야 하는데 얻는 것이
없다. 확률도 경계도 저장하지 않는다 — 「적용」이 만드는 것은 지금과 같은 경계 목록뿐이다(D-122).
보내기 전에 《몇 행·몇 질문·몇 번·얼마》를 세어 보이고 사람이 누른다(전역 규칙 11).

### 버린 것 (되풀이 올라오지 않게 적는다)

| 버린 길 | 왜 |
|---|---|
| **규칙 후보 ∩ 모델**(교집합) | 1항 — 천진담초에서만 좋고 문집에서 재현이 0.18로 무너진다 |
| **Jev를 `LlmRouter`에 넣기** | 라우터의 계약은 《프롬프트 → 글》이고 Jev에는 글이 없다. 화면 「모델」 드롭다운도 생성 모델을 고르는 자리다 |
| **`llm_pipeline`의 클라이언트를 가져다 쓰기** | 이 앱은 `CTB-Setup.exe`로 배포되는 독립 앱이라 남의 저장소를 의존성으로 가질 수 없다 — 아래 참조 |
| **책 종류를 분류해 설정을 고르기**(일기류·문집…) | 고전 문헌의 경우의 수는 열거되지 않는다. 분류가 틀리면 설정이 통째로 틀린다 |
| **어긋남 값으로 무언가를 자동으로 켜고 끄기** | 8항 — 그 값은 누가 틀렸는지 말해 주지 않는다 |
| **Jev에게 층위·제목을 만들게 하기** | 만들지 않는 모델을 쓰는 이유가 사라진다. 제목은 그 행의 글자, 깊이는 사람 몫 |
| **Jev를 판독 계획(D-126)에 쓰기** | 벤더 문서가 **텍스트 전용·CJK 정확도 낮음**을 밝힌다. 비전 자리에는 못 쓴다 |
| 새 단추·새 저장 자리·새 라우트 | D-122의 한 흐름을 깬다 |

### 클라이언트가 두 벌이라는 것 (2026-09-22 확인)

`src/llm/jev.py`는 `llm_pipeline`의 `llm_runtime/jev_decisions.py`와 **같은 계약을 따로 구현한
것**이다(다른 세션이 알려 왔다). 지울 수 없다 — 이 앱은 `CTB-Setup.exe`로 배포되는 독립 앱이라
남의 저장소를 의존성으로 가질 수 없고, `importlib`로 읽어 오는 길도 설치본에는 없다. 벤더링이
불가피한 중복이므로 **한쪽만 고치면 안 된다**는 것을 여기 적어 둔다.

지금 갈리는 자리는 하나다: **429·529 백오프가 이쪽에만 있다**(1초·×2·3회). 다만 그 값은
**실측이 아니라 안전빵**이다 — 이쪽 누적 306회, 저쪽 111회 모두 간격 없이 쏘고 **429를 한 번도
보지 못했다.** 처음 429가 나면 그때의 누적 호출 수·경과 시간을 남겨야 값을 고칠 근거가 생긴다.
방어 다섯(`cost`가 bool일 때·토큰이 문자열일 때·키 파일의 줄 끝 주석·`KEY=" "`·`uncosted_calls`)은
**양쪽이 독립으로 같은 자리에 닿았다**.

### 아직 안 한 것 · 열린 질문

- **실서고 화면 검증(①→②→③→적용)을 못 했다.** 확정본(L4)이 있는 문헌이 지금 서고에 없다.
  화면 경로는 아래 표의 js 시험 다섯이 함수 단위로 지키고 있으나, 그것은 **브라우저에서 한
  흐름으로 도는 것**을 본 것이 아니다. 문헌이 생기면 그때 본다.
- 층위를 《목차가 1~2, 본문 판정이 3》으로 나누는 것은 운양집 1책에서만 쟀다(9 → 14).
  총목이 集을 나열하지 않는 책, 총목이 두 층인 책에서는 다시 재야 한다.
- 규칙 후보와 모델 후보가 **한 행 차이로 어긋날 때**(제목 행 vs 그 아래 첫 행) 어느 쪽을 세울지.
  운양집 정답 CSV가 딱 이 어긋남을 갖고 있었다.
- 모델을 한 번도 부르지 않은 문헌에서는 ①의 어긋남 줄이 아예 없다. 그 상태를 《모름》으로 보일지
  아무 말도 하지 않을지.
- **자기검증은 한 방향으로만 선다.** 후보를 고르는 자(`toc_candidates`)와 검증하는 자
  (`SELF_CHECK_MIN`)가 같은 `title_similarity`이고, 측정기의 항목 분류(`PRESENT`)도 같은 값
  0.85를 쓴다. 그래서 「잘못 고른 것」은 잡지만 **정답 행이 상위 6개 밖에 있으면 영영 보이지
  않는다.** 위 대조군도 **지어내기**만 재고 **놓침**은 재지 못한다.
  **놓침은 서지로 쟀다**(2026-09-22, 호출 0건): `db/unyangjip_works.csv`의 《권》 열은 ITKC
  메타데이터라 본문 글자와 무관하다. 운양집_01(卷1·2)에서 **서지가 《이 책》이라는데 《없음》이라
  한 것은 0건**이고, 《없음》 58건 중 23건은 서지가 《다른 권》이라고 확인해 준다. 즉 실제 조건의
  《없음》 69.9%는 《수확량 30%》가 아니라 **이 책에 없는 것을 없다고 한 것**이다
  (`eval_boundary_judge.py biblio`). **다만 그 주장이 서는 범위는 83건 중 65건(78.3%)**이고,
  나머지 18건은 서지가 아무 말도 하지 않는다 — 놓침이 숨을 수 있는 곳이 거기다. n≈84라 **최소
  검출 단위가 1.2%p**이므로 「0건」은 「0%」가 아니라 **「1.2% 미만」**이다. 양성 팔도 심은 것이
  없다(우연히 생긴 1건 + 서지가 확인해 준 16건뿐) — 「**창에 있는데도** 못 찾는가」는 창이
  겹치는 쌍을 설계로 20~30개 심어야 재진다. 그때 **총목에 두 번 적힌 이름 아홉은 뺀다**:
  우연히 생긴 그 1건(「擊磬集」)이 하필 중복 항목이라 본문 대응 자리가 여럿이었고, 그런 항목은
  아무 창을 빌려도 걸릴 확률이 높아 대표성이 없다.
- **자동 대조를 한 겹 더 쌓지 않는다.** 서지가 말하지 않는 18건을 편집 거리로 메우고 싶어지는데,
  이 자료가 반례다 — 「昇平館集」과 「續昇平館集」은 거리가 작고 **서로 다른 작품**이다(3항의 접두
  한계와 같은 자리). 이 코퍼스에서 한 글자가 의미를 나르므로(續·附·又·并) 편집 거리는 판독
  오류와 별개 작품을 구별하지 못한다. 사각지대를 줄이는 대신 그만큼의 오탐이 생긴다.
- **덮개를 넓히면 새로 덮인 부분의 품질이 낮다.** 서지 대조를 그룹 한 열에서 그룹+기사명 두 열로
  넓히자 사각지대가 줄면서 **그 새 층에서 헛것이 나왔다**(이름 2,077개라 「三首」가 우연히 걸려
  卷6 표제가 《이 책》으로 분류됐다). 그래서 `biblio`가 판정마다 **어느 열이 덮었는지**를 함께
  찍는다 — 느슨한 층에서만 잡힌 것은 약한 증거다.
- **문턱이 서지와 같은 답을 냈다(2026-09-22).** 서지가 《다른 권》이라는데 모델이 고른 3건
  (0.70·0.72·0.73)이 **전부 도출 문턱 0.94 밖**이라 후보로 서지 않았다. 유사도만 보는 문턱과
  본문 글자를 안 보는 서지가 **독립인데 같은 답**을 냈다 — D-129의 문턱이 가진 유일한 외부
  검증이다. 셈 단위 주의: 위 4항의 「14건」은 **항목** 수이고, 총목이 같은 集을 두 권에 적어
  자리로 접히므로 ③에 서는 후보는 **8자리**다(0.8과 0.94가 항목·자리 모두 같다).
- `starts`의 《모르는 자리》 제외는 무작위가 아니다(앵커 CSV가 나쁜 자리에 몰려 있고 그 자리가
  어려운 사례와 상관될 수 있다). 제외 건수·비율을 표에 늘 함께 찍고, 제외 없이 채점한 값을
  민감도 띠로 병기하는 것이 남은 일이다(커넥톰 세션 권고, 2026-09-22).

### 적용 기록 — Jev 1차 거름망 (2026-09-27)

계약 정본은 claude-skills `docs/JEV-SIEVE.md`다. Jev의 답은 최종 판정이 아니라 **1차 거름망**이고,
확신 양 끝만 기계가 처리하며 가운데 대역은 버리지도 확정하지도 않고 상위 판정자에게 넘긴다.
이 앱의 상위 판정자는 **편성 화면의 사람**이다 — 이 결정의 한 줄(《고르는 일은 사람이 한다》)과
같은 방향이라 새 원칙이 아니라 **빠져 있던 구현**이다.

**감사가 찾은 것(인계 메모 head-repo `docs/handoff_ctb-jev-sieve.md`).** 본문 판정은 문턱 0.5
하나로 잘라, 0.55와 0.98이 똑같이 미리 체크되고 0.5 아래는 `meta.nouls`에만 남았다. 목차 판정은
문턱 아래이면서 자기 검증을 통과한 답과 《없음》 답을 **개수만** 응답에 실었다 — `toc_picks_to_proposals`
의 docstring은 《버리지 않는다, 화면이 상위 몇 개로 더 보일 수 있다》고 적고 있었지만 화면에 닿는
길이 없었다(JS 어디에도 `nouls`·`toc_meta`를 읽는 곳이 없음을 확인했다). 그래서 6항의 《상위 몇 개》
손잡이도 문턱을 통과한 집합 안에서만 움직였다.

**바꾼 것**

| 자리 | accept (미리 체크) | escalate (체크 해제 후보) | reject |
|---|---|---|---|
| 본문 판정 `ask_structure_jev` | noul ≥ 0.85 | 0.5 < noul < 0.85 | noul ≤ 0.5 — `meta.nouls`에만 |
| 목차 판정 `toc_picks_to_proposals` | 자기 검증 통과 + 확률 ≥ 책별 절벽(2항) | 자기 검증 통과 + 절벽 아래 | 자기 검증 실패(3항) |
| 목차 《없음》 답 | — | 자리가 없어 후보가 될 수 없다 → `toc.unplaced` 제목 목록 | — |

- 후보마다 `band`를 싣고 `accepted`는 accept에서만 참이다. 화면은 원래 `accepted`인 것만 미리
  체크하므로 escalate는 자연히 체크 해제로 선다. 「애매한 후보 N개 보기」 토글 뒤에 서고(기본은
  숨김 — 규칙의 《문턱 아래 보기》와 같은 태도), 행에 《애매 0.62》 배지가 붙는다. 규칙의 문턱 아래
  후보와는 토글을 나눴다 — 이쪽은 모델이 반쯤 가리킨 자리다.
- 6항의 《상위 몇 개》 손잡이는 이제 escalate까지 내려간다(확률이 있는 후보 전부가 순위에 든다).
- `_mergeLlmProposals`는 같은 자리면 `accepted = true`로 올렸다. escalate 답은 **근거만 보태고**
  채택으로 올리지 않는다 — 규칙이 버린 후보를 모델의 애매한 답이 채택으로 끌어올리면 거름망이
  거기서 깨진다.
- 층(5항)을 세우는 것은 **accept 목차 자리뿐**이다. 체크 해제로 선 자리가 본문 후보의 깊이를
  정하면 사람이 고르지 않은 경계가 트리를 만든다.
- 어긋남 줄(8항)의 《모델이 찾은 자리》는 accept만 센다. `band`가 없는 옛 응답만 예전 기준(0.7).
- 응답 필드: `toc.above_threshold`는 옛 이름 그대로 《미리 체크되는 수》이고,
  `toc.escalated`·`toc.unplaced`·`bands`·`accept_at`·`reject_at`을 덧붙였다. **`meta.threshold`
  하나는 없앴다**(두 임계로 대체) — 저장소 안에서 읽는 곳이 없음을 `src`·`scripts`·`tests` 검색으로
  확인했다. 저장소 밖 소비자는 없다(라우트는 이 앱 화면만 부른다).
- `eval_boundary_judge.py starts --threshold`의 뜻이 《채택 문턱》에서 《후보 하한》(reject_at)으로
  바뀌었다. 0.85 이상을 주면 부르기 전에 멈춘다.
- 대역은 **반올림 전 확률로 한 번만** 정한다. 처음 구현은 `meta.nouls`의 4자리 값으로 후보의 대역을
  다시 판정해 0.84996이 accept로 미리 체크됐다(Codex 최종 리뷰). NaN·무한은 《답하지 못함》으로 뺀다.
- 대역 규칙은 llm_pipeline `llm_runtime/jev_sieve.band()`와 같다(임계값 자체는 확신 대역,
  답이 없으면 `none`). 의존성으로 들이지 않고 `structure_llm.jev_band`로 옮겨 두었다 — 위
  《클라이언트가 두 벌》 절과 같은 이유다.

**임계의 근거 — 저장 측정으로 다시 쟀다(호출 0건).** 2026-09-21에 남긴 확률 파일(천진담초 2,266행·
정답 36, 운양집 1책 2,313행·정답 142)을 대역별로 셌다.

| 임계 (reject, accept) | 천진담초 accept / escalate / reject (정답) | 운양집 accept / escalate / reject (정답) |
|---|---|---|
| (0.15, 0.85) — 계약의 흔한 잠정값 | 35(30) / **360(6)** / 1,871(0) | 152(87) / **1,299(52)** / 862(3) |
| (0.3, 0.85) | 35(30) / 134(6) / 2,097(0) | 152(87) / 648(50) / 1,513(5) |
| **(0.5, 0.85) — 채택** | 35(30) / **67(6)** / 2,164(0) | 152(87) / **310(50)** / 1,851(5) |
| 지금까지(≥ 0.5 전부 미리 체크) | 107 | 486 |

0.15~0.5 구간 약 1,250건 중 정답은 2건이라, 하한을 0.5로 올려도 사람이 볼 정답은 6→6·52→50이고
볼 건수는 1/5이다. 0.15였으면 운양집에서 체크 해제 후보가 1,299개 서서 《고르게》 한다는 목적이
무너진다(사용자 결정 2026-09-27).
**감수한 것**: 계약의 흔한 잠정값(0.15) 대비 운양집 정답 **2건**이 reject로 빠진다(천진담초 0건).
이 거름망 **이전 동작**(`p >= 0.5`가 후보) 대비로는 **정확히 0.5인 행**이 새로 빠진다 — 계약이
《하위 임계 이하 reject》라 경계값은 reject 쪽이다. 저장 측정에서 그런 행은 천진담초 5·운양집 24건이고
**정답은 0건**(운양집 6건은 정답 CSV의 《모름》)이다. 위 표의 《지금까지 107·486》과 accept+escalate
합계 102·462의 차이가 그 5·24건이다. 이 밖에 이번 변경이 한 일은 0.5~0.85를 《미리 체크》에서
《체크 해제 후보》로 옮긴 것이다. 빠지는 자리는 `meta.nouls`에 남으므로 하한을 다시 내리려면
다시 부르지 않고 잰다. (처음에 《새로 빠지는 후보 없음》으로 적었다가 Codex 최종 리뷰가 경계값을
짚어 고쳤다.)

**《미리 체크》의 예외 — `band`·`accepted`·체크는 서로 다른 상태다.** 서버가 정하는 것은 `band`와
`accepted`까지이고, 체크는 화면이 정한다. accept만 미리 체크되는 것은 **그 자리가 ③에 처음 설 때**
뿐이다: 저장된 경계가 있는 권(`hasSaved`)에서는 새 후보를 아무것도 미리 체크하지 않고, 같은 권을
다시 물었을 때 전에 있던 자리(`prevKeys`)는 새 대역과 무관하게 **앞의 체크를 그대로 잇는다**. 그래서
전에 자동 체크된 자리가 다시 물어 escalate가 되어도 체크가 남고, 전에 체크하지 않은 규칙 후보가
Jev accept와 합쳐져도 체크되지 않는다. 사람이 고른 것을 지우지 않으려는 기존 설계이고, 지금 상태에는
《자동 체크냐 사람의 체크냐》를 가를 정보가 없다 — 가르려면 체크의 출처를 따로 들고 있어야 한다
(열린 일). 목차는 같은 측정에서 accept 14 · escalate 3 · reject 8 ·
《없음》 77이다. 운양집 accept 정밀이 0.57로 낮게 나오는 것은 정답 CSV의 《모름》 582행이 섞여서다.

**임계가 책마다 달라야 하는가 — 열린 질문.** 두 책에서 하한 0.5는 같이 들었지만, 정답이 escalate
안 어디에 몰리는지는 달랐다(천진담초는 6건 중 5건이 0.8~0.85, 운양집은 0.5~0.85에 고루).
상한을 잘못 잡으면 《미리 체크냐 체크 해제냐》만 바뀌고 버려지는 것은 없으므로, 책마다 달라져야
하는 값은 주로 상한이다. 목차처럼 책별로 뽑으려면 정답표 없이 잴 신호가 있어야 하는데, 본문
판정에는 목차의 자기 검증 같은 공짜 신호가 없다(규칙 후보와의 일치는 1항이 버린 길이다). 쓸 수
있는 신호는 **사람이 체크해 적용한 경계**다 — 1권에서 사람이 고른 결과로 이 책의 대역별 정답률을
재고 2권부터 임계를 옮긴다. 그러려면 `nouls`를 저장해야 하는데 9항은 저장하지 않기로 했다.
그래서 이번에는 고정 잠정값으로 두고 이 경로를 다음 일로 남긴다. 책이 늘면 같은 방법(저장 확률
→ 대역별 셈)으로 다시 잰다.

### 주장과 그것을 지키는 시험 — **전부 깨뜨려 빨간불을 보고 적었다**

산문으로 적은 결정은 코드가 바뀌어도 문장만 남는다. 그래서 항마다 시험 이름을 붙이되,
**이름만 붙이지 않고 그 주장을 실제로 깨뜨려 빨간불을 한 번 보고 나서 적었다**
(규율의 근거는 `docs/maintenance.md`의 「주장을 지킨다는 시험은 깨뜨려 빨간불을 본 뒤에 적는다」).
2026-09-22에 18가지로 깨뜨렸고 **18가지 모두 빨간불**이었다. 거름망 행(2026-09-27)은 11가지로
깨뜨려 **11가지 모두 빨간불**이었다(반올림·NaN 둘은 Codex 지적 뒤 더함) — 그 과정에서 라우트 시험의 목차 항목이 모두 층위 1이라
《층은 accept 목차로만》을 깨뜨려도 초록인 구멍이 나와, escalate 항목을 층위 2로 바꿔 메웠다.

**이 표를 만들다가 구멍이 하나 나왔다.** 1항 — 이 설계의 핵심 결정 — 을 지키는 시험이 **없었다.**
합치는 자리 `_mergeLlmProposals`에 시험이 한 건도 없어서, 교집합으로 바꿔도 아무것도 깨지지
않았다. 초안의 검증 계획(§7-1)이 《합집합 시험을 더한다》고 적어 둔 것이 그대로 남아 있던 것이다.
시험을 먼저 쓰고(`test_screen_keeps_rule_places_when_the_model_answers`) 세 가지로 깨뜨려
빨간불을 본 뒤에 이 표를 적었다. **계획에 적힌 것과 코드에 있는 것을 견주는 일을 사람이 하지
않으면 아무도 하지 않는다.**

| 항 | 주장 | 시험 (`tests/test_structure_jev.py`) |
|---|---|---|
| 1 | 규칙 후보를 거르지 않는다(합집합) · 억제한 자리를 되살리지 않는다 | `test_screen_keeps_rule_places_when_the_model_answers` |
| 2 | 문턱을 이 책의 절벽에서 뽑는다 | `test_threshold_is_derived_from_this_book_not_a_constant` · `test_threshold_finds_a_low_cliff_where_the_constant_keeps_nothing` |
| 2 | 답이 다섯도 안 되면 0.8로 물러선다 | `test_threshold_falls_back_when_there_is_too_little_to_go_on` |
| 2 | 전부 통과하면 아무것도 자르지 않는다 | `test_threshold_keeps_everything_when_nothing_fails_the_self_check` |
| 3 | 자기 검증이 확률과 **다른 관문**으로 선다 | `test_self_check_gate_holds_even_when_the_threshold_falls_back` · `test_nothing_is_kept_when_even_the_best_answer_fails_its_own_check` |
| 4 | 《없음》이 선택지에 늘 있다 | `test_toc_matching_refuses_when_nothing_fits` |
| 4 | 선택지 밖의 답은 《없음》으로 되돌린다 | `test_toc_matching_ignores_an_answer_that_is_not_one_of_the_choices` |
| 5 | 본문 후보가 목차 경계 아래 층으로 내려간다 | `test_body_proposals_nest_under_the_nearest_toc_boundary` |
| 5 | 목차가 없으면 층위를 건드리지 않는다 | `test_without_a_toc_the_levels_stay_as_they_are` |
| 6 | 《상위 몇 개》는 확률 내림차순으로 자른다 | `test_screen_ranks_model_candidates_by_probability` |
| 7 | 판정 모델·목차 대조의 자리를 《모델이 가리킨 자리》로 센다(배지·정렬) | `test_screen_treats_judge_places_as_model_places` |
| 8 | 많이 다를 때만 《많이 다릅니다》라고 한다 | `test_screen_tells_when_the_two_paths_disagree` |
| 9 | `engine="jev"`가 **같은 라우트**로 들어오고 답을 합칠 자리에 둔다 | `test_screen_asks_the_judge_engine_and_keeps_the_answer` |
| 9 | 보내기 전에 《몇 번》을 세고, 상한을 넘으면 한 건도 쏘지 않는다 | `test_size_counts_calls_before_sending` · `test_gate_refuses_before_the_network` |
| — | 묶음 하나가 실패해도 나머지 답을 잃지 않는다 | `test_one_failed_call_does_not_lose_the_others` |
| 거름망 | 세 대역 — escalate는 후보로 싣되 체크 해제, reject만 뺀다 | `test_bands_decide_and_scores_are_kept_for_rescoring` |
| 거름망 | 임계값 자체는 확신 대역(0.85 accept · 0.5 reject), 답 없음은 `none` | `test_band_edges_belong_to_the_confident_bands` · `test_edge_values_on_the_real_path` |
| 거름망 | 대역은 반올림 전 확률로 정한다 · NaN·무한은 답이 아니다 | `test_band_is_decided_before_rounding` · `test_non_finite_answers_are_not_answers` |
| 거름망 | 목차 절벽 아래(자기 검증 통과)는 체크 해제 후보로 선다 · 같은 자리면 accept가 남는다 | `test_toc_picks_below_the_threshold_stand_unchecked` · `test_a_repeated_toc_title_keeps_the_confident_band` |
| 거름망 | 라우트가 escalate 후보와 《없음》 제목을 싣고, 층은 accept 목차로만 세운다 | `test_route_carries_escalate_and_unplaced_toc_titles` |
| 거름망 | 애매한 답은 합쳐도 채택으로 올라가지 않는다 | `test_screen_does_not_promote_an_escalated_place` |
| 거름망 | 《없음》 제목이 화면에 목록으로 선다(글자는 textContent) | `test_screen_lists_toc_titles_without_a_place` |

**재측정은 호출 없이 된다.** `scripts/eval_boundary_judge.py starts|toc --score`가 저장해 둔 확률
파일로 위 숫자를 다시 뽑는다 — 외부 호출 0건 · 비용 0.

## D-130: cp949 콘솔에서 죽는 자리를 한 곳에서 막는다 (2026-09-22)

**무엇이 일어났나.** v1.4.0을 실제로 깔아 `doctor.py`를 돌리니 죽었다 —
`UnicodeEncodeError: 'cp949' codec can't encode character '\u2014'`.
`doctor.bat`은 **환경이 이상할 때 사용자가 누르는 것**이라, 설명이 가장 필요한
순간에 파이썬 트레이스백이 뜬다.

**왜 아무도 몰랐나.** 이 PC는 사용자 환경변수 `PYTHONUTF8=1`이 레지스트리에
박혀 있어 **겪지 않는다.** 받는 사람 PC에는 없다. 「내 PC에서 잘 돌았다」가
증거가 못 되는 드문 자리다. 전체 시험 1,578건도 초록이었다 — 시험은 자기
프로세스 안에서 돌고, 그 프로세스는 UTF-8이다.

**무엇을 했나.** 정의를 `src/core/console.py` 한 곳에 모으고, 배포되는 진입점이
그것을 부르게 했다. 홀로 도는 exe(`installer/ctb_setup.py`)만 예외로 같은 처리를
직접 품는다 — 표준 라이브러리만으로 돌아야 해서 이 저장소를 import할 수 없다.

**규약의 정본은 이 저장소에 없다.** `hw725/claude-skills`의
`skills/hanmun-research-assistant/SKILL.md`(본문)와 `scripts/check_cjk_text_contract.py`
(AST 판정기)가 정본이고, 조항은 E1(파일 I/O 인코딩)·E2(`Path.read_text`/`write_text`)·
E3(콘솔 고정)·R1(CJK 정규식)이다. 여기서는 **불러 쓴다** —
`tests/test_doc_drift.py::test_cjk_contract_is_clean`. 판정을 두 곳에 두면 반드시
어긋난다(실제로 자체 탐지기를 만들었다가 `fitz.open()`·`path.open("rb")`·지역 함수
`read_text()`를 위반으로 읽어 거짓 5건을 냈다).

`src/ocr/ndlocr/`는 뺀다 — 국립국회도서관 CC-BY-4.0 벤더링 원본이다.
**무엇을 빼는지 호출 자리에 적는다**(`--exclude '*/ndlocr/*'`). 조용히 빼면
그것이 다음 사각지대가 된다.

**부르는 것만으로는 부족하다 — 먼저 불러야 한다.** `ctb_setup.py`는 고정을
`parse_args()`·`gui()` **뒤**에 두고 있어 `--auto` 경로에서만 실행됐다. 사용자가
exe를 더블클릭하는 GUI 경로는 고정 없이 돌았다. 시험도 「`reconfigure` 문자열이
있는가」만 보아 이것을 구조적으로 볼 수 없었다 — **닿는다 ≠ 돈다.** 이제 진입
함수 안에서 고정이 첫 출력·인자 파싱보다 앞인지 본다.

**조용히 쌓인 빚 — 같은 판에서 갚았다.** v1.4.0 태그 트리는 `ruff` 0건인데
HEAD는 **64건**이었다(직접 세었다: `git archive`로 두 트리를 풀어 각각 검사).
그 사이 86커밋 동안 **ruff를 부르는 자동 관문이 없었다** — 릴리스 체크리스트
2단계에만 손으로 적혀 있었고, 전체 시험 1,578건 중 어느 것도 ruff가 아니었다.
「검사를 몇 번이나 돌렸는데 왜 이제 나오느냐」의 답이 이것이다.

처음에는 기준선을 박아 《늘어나는 것만》 막으려 했다(`tests/test_lint_does_not_grow.py`).
같은 날 64건을 다 고쳐 기준선은 비었고, **빈 기준선은 「어느 파일이든 0」을 뜻한다.**
고치는 방법은 한 가지가 아니었다 — 코드 줄은 `ruff format`, 주석·docstring은 접기,
코드 안의 긴 문자열은 암시적 이어붙이기(값은 그대로), **시험이 비교하는 문자열은
손대지 않고 그 문자열 하나만 면제**. 마지막 것이 요점이다: 줄 길이를 맞추려고
검사 대상을 바꾸면 본말이 뒤집힌다.

접는 데도 함정이 둘 있었다. ruff는 글자 수가 아니라 **표시 폭**으로 잰다(한자·한글은
2칸) — `len()`으로 세면 66자짜리 줄을 「이미 짧다」로 보고 한 줄도 접지 못한다.
그리고 **여러 줄 문자열 안의 줄에는 `# noqa`를 붙일 수 없다** — 그 자리에서는 주석이
아니라 문자열의 내용이 되어, 검사는 그대로 걸리고 문자열만 더러워진다. 다만 거기서
「파일 전체를 끈다」로 가면 과하다: ruff는 그 진단을 **닫는 따옴표 줄로 옮겨** 보므로
닫는 줄에 붙이면 그 문자열 하나만 면제된다(교차검토 지적, 실측으로 확인).

### D-130 덧붙임 — 전 과정을 걸어 보고 찾은 둘 (2026-09-22)

「아무것도 모르는 사람이 처음부터 끝까지 쓸 수 있는가」를 실제로 걸었다(격리 서고에
표본 PDF 를 넣고 등록 → 레이아웃 → OCR → 확정본 → 편성 → 해석 → 내보내기). **그 전까지
이 경로 전체를 한 번에 걸어 본 적이 없었다.**

**① 끌어다 놓기가 영문 이름 PDF 를 거절했다.** `create-from-files` 는 이미지 묶음
PDF 를 `<doc_id>.pdf` 로 저장하려고 그 이름을 예약하는데, **이미지가 없어도** 예약했다.
`doc_id` 를 비워 보내면 서버가 첫 파일 이름에서 만들므로 `report.pdf` → doc_id=`report`
→ 예약 `report.pdf` → 올린 PDF 도 `report.pdf` → 자기 자신과 충돌.

왜 안 드러났나: 기존 시험이 전부 **한글 이름**(`舊注蒙求.pdf`)을 썼다. 한글이면 저장명이
`doc_YYYYMMDD_pdf1.pdf` 로 바뀌어 충돌하지 않는다. **시험 표본이 한쪽으로 치우쳐 있으면
그 반대쪽은 없는 것과 같다.**

**② 한글 제목 해석을 JSON 으로 내보내면 500 이었다.** HTTP 헤더는 latin-1 로 인코딩된다
(starlette `init_headers`). `Content-Disposition` 파일명에 제목을 그대로 넣어
`UnicodeEncodeError` 가 났다. 이 저장소의 문헌은 제목이 거의 다 한글이라 **사실상 늘
실패하던 기능**인데 시험이 한 건도 없었다. RFC 5987(`filename*=UTF-8''…`)로 고쳤다.

**부수:** 「서고가 설정되지 않았습니다」를 500 → **409**(133곳). 서고가 없는 것은 처음 켠
사람의 정상 상태다(PDF 를 떨어뜨리면 `quick-start` 가 자동으로 만든다). 500 은 서버
잘못이라는 뜻이라, 처음 화면이 늘 빨간 콘솔을 내면 **진짜 오류 하나가 묻힌다.**

**걸어 보며 나온 「실패」 열 건 중 여덟은 내 시험 스크립트의 잘못이었다** — 없는 라우트,
빠뜨린 필수 칸, 틀린 id 형식. 제품의 오류 메시지가 그때마다 정확히 짚어 주었다
(`'id' is a required property`·`'b1' does not match '^p\d+_b\d+$'`). 검증 도구가 낸
실패를 제품 결함으로 보고하지 않으려면 **라우트와 모델을 코드에서 읽고** 걸어야 한다.

## D-131: 복잡한 스캔본은 《말 → 작업 계획 → 확인 → OCR → 결과 되들이기》로 (2026-09-30)

**배경.** 182쪽짜리 강의 교재(「日本語文語文講讀敎材」) 한 권에 90° 누운 2쪽 펼침, 선 활자,
초서 필사본, 가로쓰기, 일본어 편지에 **세로쓰기 한글 번역**이 붙은 사진본, 훈점 한문, 표가
섞여 있었다. 앱에는 이것을 표현할 부품이 흩어져 있었다 — 쪽 범위 회전(D-126), 구간별 엔진
계획(D-126 덧붙임), 판독 지침(D-081). 그런데 **쓰기 방향은 한 번의 일괄 OCR에 하나**였고,
부품을 한 권에 맞춰 짜는 입구가 없어 쪽마다 단추를 눌러야 했다. 결과를 장(章) 단위 문서로
내보내는 길도, LLM이 만든 교정·번역을 되들이는 길도 없었다.

**한 줄.** 연구자는 자기 책을 이미 안다 — 그것을 말로 적게 하고, LLM은 **정해진 칸으로
옮기기만** 하며, 코드가 확인하고, 사람이 보고 적용한다. 결과는 한 벌의 JSON으로 되돌아온다.

### 채택한 것

**1. 작업 계획은 데이터다 (권마다 `read_plan/{권}.json`, 원본 저장소).** 쪽 구간마다 회전·엔진·쓰기 방향·
건너뛰기, 장 목록(PDF 쪽·제목·층위), 판독 지침. 스키마는 `schemas/source_repo/read_plan.schema.json`.
문헌 폴더에 두어 Git 이력이 남는다(편성과 같은 이유, D-097). 계획을 적용하면 회전은
manifest의 쪽 범위 회전으로, 지침은 `ocr_guidance`로 들어간다 — **새 저장 형식을 만들지 않고
기존 칸을 채운다.**

**2. 입구는 셋, 핵심 함수는 하나.** 화면의 「말로 지시」(뷰어 도구 모음), CLI `ctb read`,
그리고 계획 JSON을 직접 쓰는 사람·에이전트. 셋이 `core/read_plan.py`·`ocr/read_book.py`를
같이 쓴다. **주 사용자는 화면을 쓴다** — CLI는 밤새 돌리거나 에이전트가 부를 때의 입구다.

**3. 옮기지 못한 말은 반드시 돌려준다 (rule_talk와 같은 규약, D-121).** 모델이 모르는 엔진·
범위 밖 쪽·틀린 회전을 적으면 코드가 그 구간을 버리고 `unsupported`에 이유를 적는다. 겹친
구간도 알린다. 누운 쪽이 어느 쪽으로 누웠는지 말하지 않았으면 모델은 지어내지 않고 그 말을
돌려준다(프롬프트에 적어 두었다).

**4. OCR 실행은 기존 《권 전체 OCR》이 한다.** 진행 표시·중단·덮기 전 백업·사람이 고친 L4 보호가
거기 있다. 바꾼 것은 한 가지 — `engine_plan` 항목이 `writing_direction`을 실을 수 있게 했다
(세로·가로가 섞인 책). 화면은 계획을 적용하면 `setOcrEnginePlan`으로 《판독 계획대로》를 건다.

**5. 되돌림은 《답 한 벌 → 기존 층》이다 — 강독 노트용 저장 스키마는 만들지 않는다.**
처음에는 `reading_note.schema.json`을 새로 두고 노트를 문헌 폴더에 통째로 저장했다. 사용자가
짚었다(2026-09-30): 《강독할 때마다 노트 형식이 달라질지도 모르는데, 기존 원본·해석 저장소의
스키마로 재구성할 수는 없나.》 형식마다 저장 스키마를 두면 형식이 바뀔 때마다 데이터를 옮겨야 한다.
그래서 LLM(이 세션의 Claude Code·외부 모델·사람)이 돌려주는 JSON은 **프롬프트의 답 형식**으로만
두고(`core/reading_ingest.check_answer` — 다른 LLM 기능의 JSON 답과 같은 자리), 들일 때 이미
있는 층에 나눠 담는다:

| 답의 칸 | 들어가는 층 |
|---|---|
| `corrections`(쪽 전체 교정문) | L4 확정본 — 원본 저장소 |
| `chapter`·`sections[].heading` | 편성 경계 — 장은 층위 1, 문서 항목은 2~ (D-092·D-097) |
| `segments[].ko` | L6 번역 항목 — 단위 안 글자 범위(끝 포함) |
| `segments[].terms` | L7 사전형 주석 — headword·headword_reading·category(Grammar 등)·dictionary_meaning |
| 해제·서지·요점·문서 정보·`check` | L7 비고(`note`) 주석 — 장 또는 항목 단위 |
| `corrections[].hand_page` | 작업 계획의 쪽 이름표 — 규칙과 다른 쪽만 낱쪽으로 |

**사람의 작업을 지키는 규칙**: 사람이 고친 L4는 덮지 않는다(《마지막 커밋이 이 들이기였나》로
LLM이 쓴 L4만 가려 덮는다). 다시 들이면 **이 들이기가 넣은 항목(draft_id `reading-import`)만**
바꾸고, 경계는 제목·층위로 다시 찾아 자리만 옮긴다 — id가 그대로여서 번역·주석이 가리키는 단위가
바뀌지 않는다. 지우는 것은 **이 답이 다룬 쪽** 안에서 답에 나오지 않은 옛 들이기 경계뿐이다
(처음에 장 전체로 넓혔다가, 壹을 세 답으로 나눠 들이자 앞 답의 경계가 14·13개씩 사라졌다).
구획 원문은 공백·줄바꿈을 무시하고 찾고, 못 찾으면 앞뒤 8자로, 그래도 못 찾으면 가장 긴 공통
부분을 닻으로 한 근사(일치율 0.8 이상)로 찾는다. 근사로 찾은 구획은 따로 세어 알린다 — 대부분
字體 차이(稅/税·尙/尚)였다.

**6. 노트는 저장하지 않고 층에서 다시 조립한다 (`export/reading_note.assemble_notes`).** 원문은
**지금 L4**에서 자르므로 교정 탭에서 고치면 그대로 반영되고, 번역 당시 원문과 달라진 구획에는
《국역을 다시 볼 것》이 붙는다. 형식은 `render_wiki`·`render_markdown`만 고치면 바뀐다. 미디어위키
강독 노트는 사용자가 쓰던 형식(항목 → 구획 → 원문 → 접히는 국역 표 → 어휘·문법 → 독해 요점)을
따른다. 장별 원문 내보내기(`export/text_export`)는 계획의 chapters로 장을 나누고 — 펼침 쪽은 앞
장의 끝과 새 장의 시작이 한 쪽에 있어 **제목 글자로 쪽 안 자리**를 찾는다 — 글자는 고치지 않고
잡음 줄 빼기(손글씨 쪽 번호·접힌 자리 선, 뺀 수를 센다)와 세로 열 잇기만 한다. 쪽 표시는
《PDF p.46 · 교재 42면》처럼 **PDF 쪽과 계획의 쪽 이름표를 함께** 적는다(사용자 요청 — 인쇄된 원본
쪽수는 본문에 남는다). 코퍼스 해시(D-128 1항)를 찍는다.

**번역 프롬프트를 사용자 지침으로 보완했다.** 사용자가 CCTI 번역에 쓰던 지침 — 검토된 용어
사전을 근거로, 그 정의와 문형 해석(특히 의도·희망·전언·완료·반문·판단)을 우선, 평이한 현대어,
의미 추가 금지, 이두는 한국어 조사·어미로 — 을 앱의 AI 번역(`_state._LLM_PROMPTS["translation"]`)
규칙으로 옮기고, 번역 요청이 자리(해석 저장소·쪽·단위)를 알리면 서버가 그 단위의 **L7 사전형 주석
중 원문에 나오는 표제어**를 《확정 용어 풀이》로 원문 앞에 싣는다(`reading._translation_input`).
번역 편집기의 AI 번역이 자리를 넘긴다. 번역이 용어 풀이와 따로 놀면 같은 말이 한 노트 안에서
두 뜻으로 옮겨지기 때문이다. 에이전트 지침(강독 결과를 만드는 쪽)에도 같은 규칙을 썼다.

**7. 지엽적 기능 정리 — 화면이 부르지 않던 LLM 레이아웃 분석 셋을 지웠다.**
`/api/llm/analyze-layout`·`compare-layout`·`drafts/{id}/review`와 `core/layout_analyzer.py`·
`llm/prompts/layout_analysis.yaml`. 초안이 메모리에만 있어 서버를 다시 켜면 사라졌고, 승인해도
L3에 쓰지 않았으며, 화면 JS의 호출이 0건이었다. 다른 후보(커넥톰 대조·읽기 보조선·인용 양식
패널)는 사용자에게 물었고 **두기로 했다**(2026-09-30). HWP 가져오기는 봉인만 된 것이라(D-037)
후보에서 뺐다.

### 하지 않은 것 — 그리고 왜

- **화면에서 LLM에게 강독 결과를 만들게 하는 단추를 두지 않았다.** 한 장(수십 쪽)의 교정·번역·
  어휘는 쪽 이미지를 직접 보며 몇십 분 도는 일이라 한 번의 호출로 되지 않는다. 지금은 에이전트
  (Claude Code 세션)가 만들고 화면은 **들이기**만 한다.
- **사전형 주석 생성 프롬프트(`annotation_dict_stage*.yaml`)는 한문 기준 그대로다.** 候文의
  활용·조동사 풀이를 기본으로 요구하면 한문 문헌의 결과가 달라진다. 문헌마다 지침을 고르는 자리(판독
  지침 D-081처럼)를 두는 것이 순서이고, 후속 과제다.

### 실측 (2026-09-30, 강의 교재 182쪽)

- NDLOCR(.venv-gpu) 쪽당 약 3초. 1~69쪽 67쪽 실패 0, 70~132·155~182쪽 91쪽 실패 0.
- 훈점 한문(172쪽)은 NDLOCR이 훈점 기호를 빼고 본문을 바르게 읽었다.
- 한글 번역이 섞인 사진본(133~154쪽)은 NDL 엔진이 한글을 못 읽어(《LEI》·《刊刊刊…》) LLM 비전
  구간으로 두었으나, **Ollama 클라우드 월 한도가 이미 차 있어 22쪽 모두 429로 실패했다.** 실패는
  쪽마다 이유와 함께 모아 알린다(`read_pages`의 `failed`). 이 구간은 세션 에이전트가 이미지에서
  직접 판독해 강독 결과의 `corrections`로 채운다.
- 투영 방향 판정(`orientation_by_projection`)은 이 책의 70~182쪽 113쪽 중 86쪽을 《모름》으로 냈고, 《누움》 20쪽 가운데는 실제로 선 사진본(136~152쪽)이 섞여 있었다
  (흐린 사진본·손글씨·표; 60dpi 렌더 기준이라 해상도를 올리면 달라질 수 있다 — 재지 않았다).
  **방향은 사람이 말로 준다** — 이 결정이 말 입구를 둔 이유 중 하나다.

### 보완 — 노트 모양은 《틀》로 준다 (2026-09-30)

사용자 지시: 강의 메모용 칸을 따로 만들 필요는 없다 — 수업이나 스터디를 할 때마다 조금씩 달라진다.
원래 의도는 《틀을 주면 기존 원문·번역·주석을 그 틀에 맞게 재구성》하는 것이었다. 그래서 한 번 넣었던
강의 전용 칸(`lecture` → L7 비고 라벨 《강의》)을 되돌리고, 모양을 코드에서 떼었다.

- `export/note_template.py`: 틀은 Jinja2 **샌드박스**(파일·파이썬 내부 접근 막힘, 자동 이스케이프 끔 —
  결과는 위키·마크다운 글이지 HTML이 아니다). 연구자는 틀 문법을 몰라도 된다 — 예시 노트 한 편을
  `template_from_example`이 LLM 한 번으로 틀로 바꾼다. 모델에게는 쓸 수 있는 이름표(`FIELDS`)만 주고
  《내용은 변수로, 고정 글만 남겨라》고 한다. 코드는 본보기 노트로 틀을 돌려 보고(`check_template`),
  층의 내용이 하나도 안 들어가는 《틀》(예시를 베낀 것)은 점검에 걸린다.
- 라우트 둘: `POST .../note-template/from-example`(저장하지 않음, 미리보기 동봉)·`POST .../export/notes`
  (틀 + 확장자 → 장별 zip). CLI `ctb read --template <파일> --template-ext md`. 화면은 ③의 접힌 칸.
- **틀은 저장하지 않는다.** 파일로 받아 두고 다시 올린다. 저장 형식을 늘리지 않는다는 D-131의 원칙을
  모양에도 적용한 것이다. 기본 모양(`render_wiki`·`render_markdown`)은 그대로 둔다.
- 노트에만 필요한 줄(강의 메모·《수업에서 읽음》 표시)은 새 칸 없이 항목의 《문서 정보》·장의 《해제 덧붙임》에
  글로 넣는다. 복습용과 예습용은 해석 저장소를 둘로 나눠(`lecture_2026_reading`·`lecture_2026_review`)
  한쪽을 고쳐도 다른 쪽이 바뀌지 않게 했다.
- 의존성: `jinja2`를 직접 의존으로 올렸다(이미 torch 경유로 잠겨 있던 3.1.6 — 잠금 파일은 두 줄만 늘었다).

### 리뷰 반영 (2026-09-30, Codex 39건 · 문서 교차 확인 14건)

Codex(diff 내장·탐색 금지, 81k 토큰)와 문서 교차 확인 에이전트가 따로 **사람 작업 보호의 구멍**을 짚었다.
코드로 확인해 받아들인 것:

- **L4 보호가 커밋 제목만 봤다(Critical).** 편집기 저장은 커밋하지 않고 교정 탭은 corrections만 커밋하므로
  《마지막 커밋이 들이기》는 사람의 수정을 가리지 못했다. 이제 작업 파일이 그 커밋과 같고 교정 기록이 비어
  있어야만 덮는다.
- **들인 번역·주석을 사람이 고쳐도 재들이기가 지웠다.** 번역·주석 수정이 초안 표식(draft_id)을 떼게 하고,
  재들이기는 표식이 있고 status가 draft인 것만 바꾼다.
- **경계**: 제목만으로 권 전체에서 재사용하던 것을 《이 답이 다룬 쪽 가까이, 가까운 것부터》로 좁혔다(捌의
  「同返事」처럼 같은 제목이 되풀이된다). 지우는 범위를 최소~최대 쪽이 아니라 **다룬 쪽 집합**으로, 대조에
  실패한 항목의 경계와 사람 번역·주석이 가리키는 경계는 지우지 않는다. 경계가 다른 쪽으로 옮겨지면 옛 쪽의
  초안도 치운다(모든 쪽 파일을 본다). 사람 경계가 같은 자리에서 돌아오면 제목을 고치지 않는다.
- **대조**: 앞뒤 8자만 맞으면 받던 것에 《사이 전체 일치율 0.85》를, 근사 대조에 《앞뒤로 잘려 나간 글자
  max(2, 10%) 이하》를 더했다. 순서 없이 다시 찾을 때 이미 다른 구획이 받은 자리와 겹치면 받지 않는다.
  그 대가로 이 책에서 자리를 못 찾은 구획이 약 1,700개 중 10개로 늘었다 — 엉뚱한 자리에 붙는 것보다 낫다.
- **답의 모양을 쓰기 전에 끝까지 본다**(중첩 형식·쪽·층위). 해석 저장소 id·권 id를 경로 이탈과 다른 문헌
  저장소로부터 막는다.
- **계획**: 권마다 파일(`read_plan/{권}.json` — 둘째 권이 첫째 권의 장을 덮지 않게). 열린 범위(《5-》)는 닫힌
  범위로 저장. skip "false"·회전 90.9·층위 0을 비슷한 값으로 바꾸지 않고 문제로 알린다. 저장된 계획도
  불러올 때 확인을 거쳐 화면에 준다. 화면은 모든 값을 이스케이프하고, 계획을 문헌·권에 묶어 다른 문헌으로
  옮긴 뒤 옛 계획이 적용되지 않게 한다.
- **번역 프롬프트**: 사전형 주석을 《확정(reviewed·accepted)》과 《검토 전(draft)》으로 나눠 싣는다 — 사용자
  지침은 《검토 완료된 용어사전》을 우선하라는 것이었다.
- CLI의 L4 보호 판정을 OCR **전**으로(뒤에 하면 L2가 바뀌어 판정이 뒤집힌다), 노트 파일 이름에 장 순번,
  다운로드 대체 파일 이름 정제, CLI 안내 문구(《보여 주기만》 → 《저장했다, OCR은 안 돌렸다》).

**받지 않은 것**: 손으로 적은 쪽 범위가 계획보다 우선하는 것(18번)은 D-126의 의도된 동작이다. 지운 라우트의
남은 호출자(31번)는 화면 JS 0건을 grep으로 확인했다. **한계로 남긴 것**: 경계를 **옮길** 때 사람의 번역·주석이
가리키던 글자 범위는 다시 맞추지 않는다(지우지는 않는다). 재들이기로 다시 만든 번역·주석의 id는 새로 생긴다.
계획 적용 중 회전 구간 저장이 중간에 실패하면 앞 구간은 남는다(확인은 모두 쓰기 전에 끝나므로 형식 오류로는
생기지 않는다).

### 무엇이 이 주장을 지키는가

| 주장 | 시험 |
|---|---|
| 틀린 칸은 버리고 이유를 돌려준다 | `tests/test_read_plan.py::TestPlan::test_bad_items_are_dropped_with_reasons` |
| 겹친 구간을 알린다 | `TestPlan::test_overlap_is_reported` |
| 모델이 지어낸 엔진은 《옮기지 못한 말》이 된다 | `TestPlan::test_words_unknown_engine_goes_to_unsupported` |
| 말 → 계획은 저장하지 않는다 | `test_from_words_does_not_save` |
| 적용은 회전 범위·지침·계획 파일을 쓴다 | `test_apply_plan_saves_rotation_guidance_and_plan` |
| 강독 결과는 새 저장 파일 없이 L4·경계·L6·L7로 가고, 사람이 고친 L4는 덮지 않으며, 다시 들여도 번역·경계가 늘지 않는다 | `test_answer_goes_into_existing_layers_and_note_is_reassembled` |
| 세로 열 끊김·字體 차이가 있어도 구획을 찾고, 엉뚱한 곳엔 붙이지 않는다 | `TestNote::test_locate_ignores_column_breaks`·`test_locate_tolerates_variant_glyphs` |
| AI 번역은 그 단위의 확정 용어 풀이(원문에 나오는 표제어만)를 싣고, 자리가 없으면 원문만 보낸다 | `test_answer_goes_into_existing_layers_and_note_is_reassembled`(끝부분) |
| 들이기 뒤 사람이 고친 L4(커밋 안 됨)·번역은 다시 들여도 그대로다 | `test_human_work_survives_reimport` |
| 답의 모양은 쓰기 전에 거절되고, 해석 저장소 id의 경로 이탈을 막는다 | `test_answer_shape_checked_before_any_write` |
| 계획 값을 비슷한 값으로 바꾸지 않고, 열린 범위는 닫아 저장한다 | `TestPlanStrict` |
| 머리·꼬리만 맞거나 앞뒤가 크게 다른 글은 붙이지 않는다 | `TestLocateStrict` |
| 잡음 줄 판정·제목으로 쪽 안 장 경계 | `TestExport::test_noise`·`test_chapter_anchored_inside_spread` |
| 위키는 강독 노트 형식(접히는 국역) | `TestNote::test_wiki_matches_reading_note_shape` |

## D-132: 「판독 계획」을 「말로 지시」의 자동 스캔으로 합치고, 결과 쪽 일은 교정 탭으로 (2026-10-02)

**배경.** 사용자가 물었다: 《‘판독 계획’이랑 ‘말로 지시’랑 겹치는 것 같은데.》 코드를 보니 겹쳤다. 둘 다
《쪽 구간별 회전 + 구간별 OCR 엔진》을 만들어 **같은 칸**(`setOcrEnginePlan` — 「권 전체 OCR」의 엔진 계획)에
넣었고, 회전도 둘 다 `rotation_ranges`로 저장했다. 둘을 차례로 쓰면 **나중 것이 앞의 것을 조용히 덮었다.**
다른 점은 근거뿐이었다 — 판독 계획은 이미지를 재고(투영·PaddleOCR·비전 모델, GPU에서만), 말로 지시는
사람의 말을 LLM이 칸으로 옮긴다(이미지는 안 본다). 그래서 말이 틀려도 이미지로 확인할 길이 없었다.

사용자가 처음 낸 안은 《말로 지시 하나만 남기고, 자동 스캔한 내용을 ‘말로 적으세요’ 칸에 넣기》였다.

### 채택한 것

**1. 입구는 「말로 지시」 하나, 스캔은 그 창의 ①.** 「판독 계획」 단추와 그 창(`survey-overlay`)을 걷었다.
창은 ① 자동 스캔 → ② 말로 덧붙이기 → ③ 계획 확인·적용이다.

**2. 스캔 결과는 글이 아니라 계획 칸으로 바로 들어간다 — 사용자 안에서 이것만 바꿨다.** 측정값(회전·엔진)은
코드가 잰 숫자다. 문장으로 풀어 《말》 칸에 넣으면 LLM이 다시 칸으로 옮기면서 쪽 번호를 밀 수 있다 —
**지어낼 수 없던 값이 지어낼 수 있는 값이 된다.** 화면에서도 어느 값이 측정이고 어느 값이 LLM이 옮긴 것인지
가릴 수 없고, 《옮기지 못한 말은 돌려준다》(D-121)도 흐려진다(돌려받은 문장이 누구의 말이었는지 모른다).
그래서 라우트 `rotation/suggest`에 `as_plan`·`base_plan`을 더하고(라우트 수는 늘리지 않았다),
`read_plan.plan_from_survey`가 측정을 계획으로 바꾼다. 말(`plan_from_words`)은 그 계획을 `base_plan`으로
받아 고칠 데만 고친다 — 프롬프트에 《메모가 《스캔:》으로 시작하는 구간은 잰 값이니 말하지 않았으면 두라》를
적었다.

**3. 사람이 정한 것이 이긴다.** 계획에서 《건너뜀》으로 둔 쪽은 스캔이 건드리지 않는다. 모델이 《백지》·《섞임》이라고
답해도 사람이 설정을 적은 쪽은 건너뜀으로 바꾸지 않는다. 스캔 범위 밖의 쪽은 계획 그대로. 계획에 없던 쪽 가운데
백지와 종류가 섞인 쪽(한글+훈점처럼 엔진 하나로 못 읽는 쪽)은 건너뜀이 되고, 스캔은 했지만 아무것도 못 잰 쪽은
지금 회전·쓰기 방향에 맞는 기본 엔진으로 채우되 메모 《스캔: 못 잼 — 기본값》을 단다(메모가 없으면 잰 쪽과
구별되지 않는다 — 문서 검토 지적).

**4. 확인 창 대신 계획 표의 「보기」·「반대로」.** 판독 계획은 저장 직전에 confirm 창을 띄우고 《추정》 구간은
뷰어를 돌려 보이며 물었다. 합친 창은 저장을 「적용」 하나로 모으므로, 표의 줄마다 《구간 첫 쪽을 그 회전으로
그린 작은 그림》(「보기》 — 창이 뷰어를 덮으므로 따로 그린다, `renderPageThumb`)과 《+180°》(「반대로」)를 둔다.
말로 적은 구간에도 쓸 수 있어 《말이 틀려도 확인할 길이 없다》가 함께 풀렸다. 말이 스캔과 다른 회전을 적은
쪽은 표 위에 《말과 스캔이 다른 쪽》으로 짚는다.

**5. GPU 게이트는 그대로, 단추는 하나.** 종류 판정(비전 모델 + PaddleOCR)은 GPU에서만이다(사용자 지시
2026-09-10). CPU 서버에서는 같은 「스캔」이 `orientation_only`로 **방향만** 재고, 창에 그렇게 적는다 —
단추를 숨기지 않는다.

**6. 결과 쪽 일(옛 ③)은 교정 탭 《들이기·내보내기》 서브탭으로.** 계획 창은 《OCR 전에 무엇을 어떻게 읽을지》를
정하는 곳이고, 들이기·내려받기는 OCR·교정이 끝난 뒤 확정본(L4)을 다루는 일이다(사용자 지시: 《교정 탭이나
다른 곳으로》). 화면 말에서 《강독》을 뺐다 — 사용자: 《내가 줬던 건 단지 하나의 예시였을 뿐이야. 그냥 논문
OCR해서 텍스트 레이어 PDF로 만들고 … 텍스트 전문으로부터 PDF 양식 때문에 생긴 개행만 삭제하고 마크다운
같은 걸로 옮길 수 있잖아.》 노트 파일 이름도 `강독_…` → `노트_…`. 라우트 이름(`reading-notes`)과 해석 저장소
id(`<문헌>_reading`)는 저장된 데이터가 가리키므로 그대로 두었다. 《논문》 모드의 추출 패널에도 《3. 텍스트로
내려받기》를 달았다 — 그 패널은 OCR → 텍스트 레이어 PDF의 한 흐름이라 마크다운이 그다음 칸이다.

**7. 《판면 줄바꿈만 지우기》를 가로쓰기 논문에 맞게.** 전에는 세로 한문용 규칙 하나(열을 그대로 붙임,
쪽마다 따로)였다. 가로쓰기는 빈칸으로 잇고, 쪽을 넘는 문단은 하나로 잇고(이음매에 《[PDF p.N]》), 쪽마다
되풀이되는 머리글은 뺀다. 쓰기 방향은 계획 → L2 → 한글 비율 순으로 쪽마다 정한다. `export/text?single=true`가
전문 한 파일을 준다.

**8. 꺾인 어절은 같은 문헌 안의 근거로 (`WordEvidence`).** 사용자가 보여 준 김일렬 「擬人體文學 硏究」
(doc_20260917)로 돌려 보니 《언제나 빈칸》은 틀렸다 — 옛 국한문 조판은 글자 단위로 양쪽을 맞춰 줄이 어절
한가운데서 꺾인다(《그대|로》, 《있|다》, 《對象|에다가》). 사전 없이 **줄 가운데 어절**(판면에 꺾이지 않은 온전한
어절)을 근거로 쓴다. 차례대로, 먼저 걸린 것이 이긴다: 이은 꼴이 줄 가운데에 나오면 붙임 → 한글 다음 한자면
띄움 → 한자 다음 한글(어근 + 토씨)이면 붙임 → 앞 줄 끝이 홀로 선 적 없는 한자 한 글자면 붙임 → 다음 줄 첫
한글 조각이 두 자 이하이고 다른 어절 안에 든 횟수가 홀로 선 횟수의 세 배 이상이면 붙임 → 앞 줄 끝 어절이나
다음 줄 첫 어절 가운데 **하나라도** 홀로 선 적이 있으면 띄움 → 근거가 없으면 그 문헌의 조판 습관(근거가
분명한 자리의 다수). 정본은 `WordEvidence` 독스트링이다. 이 논문에서
양쪽이 글자인 줄 경계 310곳을 눈으로 훑어 본문 오류 열댓 곳(눈대중 — 정답 자료가 없다). 처음 《언제나
빈칸》은 꺾인 어절 대부분을 갈랐다.

**9. 문단 끝은 좌표가 있으면 좌표로 (`line_geometry`).** 양쪽 맞춤은 한자·띄어쓰기가 많은 줄의 글자 수가
적어, 글자 수로 《가득 찬 줄》을 재면 꽉 찬 줄을 문단 끝으로 오판한다(위 논문의 《3). 準擬人法 … (5)》 줄).
L2에 줄 bbox가 있고 L4와 줄 수가 같으면 《줄 끝이 그 OCR 블록에서 가장 먼 줄 끝의 글자 1.5개 안인가》·《줄 머리가
블록의 가장 앞 머리보다 들어갔나》로 가른다(판면 전체가 아니라 블록 기준이다).
**위 논문은 LLM 비전으로 OCR해 L2에 좌표가 없다** — 그래서 이 판정은 그 논문에서 쓰이지 않았고, 시험만 지킨다.

### 릴리스 전 검토 반영 (2026-10-02)

문서 검토 에이전트 둘과 Codex(gpt-6-astra, effort medium, 미커밋 diff를 프롬프트에 넣고 탐색 금지 —
76,084 토큰으로 완주)가 찾은 것 가운데 코드를 바꾼 것. 11건 모두 코드에서 사실로 확인했다.

| 지적 | 고친 것 |
|---|---|
| 사람이 설정을 적은 쪽이 《백지》·《섞임》이면 건너뜀으로는 안 바꾸지만 회전·엔진은 측정값으로 덮었다 | 그런 쪽은 설정을 통째로 지키고 메모만 단다 |
| 섞인 쪽이 기본 엔진으로 계획에 남았는데 OCR 패널은 《계획에서 뺌》이라 말했다 | 섞인 쪽은 건너뜀(계획에서 뺌) — 화면 말과 같게 |
| 스캔했지만 못 잰 쪽이 메모 없이 기본 엔진으로 들어가 잰 쪽과 구별되지 않았다 | 메모 《스캔: 못 잼 — 기본값》 |
| 측정 행 하나가 이상하면(`target: "unknown"`, `page: True`) 예외로 계획 전체를 버렸다 | 그 행만 건너뛰고 `problems`로 알린다 |
| 스캔·말 응답이 그 사이 고친 계획(반대로·JSON)을 덮었다 — 문헌 키만 견줬다 | 계획 세대 번호(`gen`)를 두고 보낼 때와 다르면 응답을 넣지 않는다. JSON 칸 입력도 세대를 올린다 |
| JSON에서 구간 순서를 바꾸면 표의 「보기」·「반대로」가 다른 구간을 건드렸다 | 표가 JSON과 다르면 먼저 표를 맞추고 다시 누르게 한다 |
| 「반대로」로 표를 다시 그리면 《옮기지 못한 말》·《뺀 칸》 경고가 사라졌다 | 경고를 상태(`warn`)로 들고 있다 |
| 한 줄뿐인 OCR 블록은 그 줄이 《가장 먼 끝》이라 언제나 가득 참 → 다음 쪽과 붙었다 | 한 줄 블록은 문단 끝으로 본다 |
| 확정본이 없는 쪽을 건너뛰거나(1→3쪽) 쓰기 방향이 바뀌어도 문단을 이었다 | 바로 앞 쪽이고 방향이 같을 때만 잇는다 |
| 쪽을 넘어 이을 때 앞 글에 이미 들어간 쪽 표시가 다음 판정의 《앞 줄 끝 어절》에 섞였다 | 표시 없는 글(`clean_last`)로 판정하고 표시는 이음매에 따로 넣는다 |
| 줄이 몇 안 되는 쪽에서 숫자만 다른 본문 줄이 머리글로 빠졌다 | 여섯 줄 미만인 쪽은 머리글 판정에 넣지 않고, 뺀 줄 수를 응답 머리(`X-CTB-Running-Lines`·`X-CTB-Noise-Lines`)로 화면에 알린다 |
| 어절 근거의 조판 습관 집계가 빈 줄로 나뉜 두 줄도 이웃으로 셌다 | 빈 줄을 경계로 둔다 |
| `_glue`에 빈 둘째 글을 주면 IndexError | 입구에서 막는다 |

남긴 한계(Codex 축 4에서): L2와 L4의 **줄 순서**가 같다는 보증은 줄 수가 같다는 검사뿐이다.
「적용」 요청이 도는 1초 남짓 사이에 고친 JSON은 적용 응답이 덮는다(스캔·말과 달리 세대 검사를 하지
않았다 — 적용은 사람이 누르는 마지막 단추라 그 사이 편집은 드물다고 봤다).

### 하지 않은 것

- **스캔 결과를 《말》 칸에 글로 넣기**(사용자 원안) — 2의 이유.
- **스캔이 사람이 건너뜀으로 둔 쪽을 아예 재지 않기.** 지금은 재고 버린다(호출이 그만큼 든다). dry_run 셈과
  실제 호출을 맞추는 일이 따로 생겨 미뤘다.
- **꺾인 어절에 사전·LLM 쓰기** — 판정자가 없는 일을 모델에 넘기지 않는다(에이전트 작업 계약 3). 근거가 문헌
  안에만 있어 생기는 한계는 user-guide 5.0-3에 적었다.

### 지키는 시험

| 주장 | 시험 |
|---|---|
| 스캔은 계획 칸으로 바로, 사람의 건너뜀·범위 밖 쪽은 그대로, 추정 표시, 섞인 쪽은 빼고 알림, 사람이 적은 쪽은 백지·섞임이어도 그대로 | `test_scan_plan_and_text_join.py::test_scan_fills_plan_directly_and_keeps_human_choices`·`test_scan_mixed_page_is_flagged_and_left_out`·`test_scan_keeps_human_setting_on_blank_or_mixed_page` |
| 라우트 `as_plan`은 저장하지 않고 계획을 돌려준다 | `test_page_survey.py::test_route_as_plan_puts_measurements_into_plan` |
| CPU 스캔(방향만)은 쓰기 방향에 맞는 엔진으로 채우고 못 잰 쪽에 메모를 단다(라우트 연결은 시험 없음) | `test_scan_orientation_only_uses_fallback_engine_and_writing`·`test_default_engine_for_writing` |
| 가로쓰기 빈칸·하이픈·번호 매김·쪽을 넘는 문단·머리글 | `test_horizontal_*`·`test_latin_hyphen_word_is_rejoined`·`test_paragraph_continues_across_pages_with_inline_marker`·`test_running_headers_are_dropped` |
| 꺾인 어절 근거 | `test_word_evidence_rejoins_broken_korean_words` |
| 좌표가 있으면 좌표가 이긴다, 줄 수가 다르면 안 쓴다 | `test_horizontal_lines_join_with_space`·`test_indent_starts_paragraph_and_quote_only_once` |
| 쓰기 방향은 계획 → OCR → 어림 | `test_page_directions_plan_then_ocr_then_guess` |
| 전문 한 파일 | `test_read_plan.py::test_answer_goes_into_existing_layers_and_note_is_reassembled`(single=true) |
| 이상한 측정 행은 그 행만 빼고 알린다 | `test_scan_bad_rows_are_reported_and_good_rows_kept` |
| 확정본이 빠진 쪽·쓰기 방향이 바뀐 쪽에서는 잇지 않는다 | `test_no_join_across_missing_page_or_direction_change` |
| 잇기 판정에 쪽 표시가 섞이지 않는다 | `test_join_decision_never_sees_page_marks` |
| 한 줄 블록은 가득 참으로 보지 않는다 | `test_single_line_block_is_not_treated_as_full` |
| 줄이 적은 쪽의 숫자만 다른 본문 줄은 머리글이 아니다 | `test_short_pages_keep_number_only_differences` |

## D-133: 확정본을 다시 써도 사람 교정은 남는다 — 교정을 새 글 위로 옮겨 붙인다 (2026-10-02)

**배경.** 사용자 보고: 《텍스트 자유교정하고 저장했더니 전혀 반영이 안 되고 교정하기 전으로 되돌아가는데.》
저장은 됐다(교정 파일·git 커밋 둘 다 있었다). 되돌아간 것은 **보이는 것**이었다. 그리고 같은 종류를 전수로
세어 보니 《보이는 것》만이 아니라 **실제로 어긋나는 길**이 더 있었다.

L4는 두 겹이다 — 확정본 파일(`L4_text/pages/*.txt`)과 그 위에 얹는 교정 기록(`L4_text/corrections/*.json`,
자유 편집이면 교정본 `corrected_text`까지). 교정은 《확정본의 몇 번째 글자》를 가리킨다.

| 무엇이 | 어떻게 어긋났나 |
|---|---|
| 교정 탭 「글자 교정」 보기 | 교정의 **첫 글자 하나만** 바꿔 그렸다. 자유 편집이 만드는 넣기·지우기·여러 글자 바꾸기를 못 그려, 다시 열면(기본 보기) 원문이 거의 그대로 보였다 |
| 자유 편집 저장 뒤 화면 상태 | 교정 목록은 서버가 diff로 만드는데 화면은 저장 전 목록을 들고 있었다. 「글자 교정」↔「자유 편집」을 오가면 옛 목록으로 글을 만들어 textarea에 넣었고, **그대로 또 저장하면 고친 것이 실제로 지워졌다** |
| 저장 안 한 자유 편집 | 「글자 교정」을 다녀오면 사라졌다(목록이 되기 전이다) |
| 확정본을 다시 쓰는 길 6곳 | 권 전체 OCR의 확정본 채우기·텍스트레이어 가져오기·LLM 교정 적용·일괄 교정·작업 계획 OCR·열람 탭 저장. 교정 파일을 그대로 두어, 교정이 엉뚱한 자리를 가리키거나(조용히 안 먹음) 저장된 교정본이 새 확정본을 통째로 가렸다 |
| 일괄 교정 | 미리 읽어 둔 목록으로 교정 파일을 다시 써서 자유 편집 교정본을 지웠다 |
| 텍스트레이어 PDF(《L4》 원천) | 교정 전 확정본을 실었다 |
| 쪽 이동·창 닫기 | 저장 안 한 교정·표점·현토·레이아웃 편집을 경고 없이 버렸다(경고는 열람 탭 편집기만 했다) |

### 채택한 것

**1. 확정본을 쓰는 단일 함수(`save_page_text`)가 교정을 새 글 위로 옮겨 붙인다(`_plan_corrections_rebase`).**
쓰는 길마다 따로 막으면 다음에 생기는 길이 또 빠진다 — 그래서 모든 길이 지나는 한 곳에 둔다.
방법은 **글자 단위 3-way 병합**(`_three_way`)이다 — 옛 확정본을 바탕으로 사람 판(교정본)과 기계 판(새 확정본)을 합친다.
한쪽만 고친 자리는 그 고침을 쓰고(사람이 안 건드린 자리의 기계 고침이 들어온다), 둘이 같은 자리를 건드렸으면
그 자리 묶음 전체를 **사람 판으로 쓴다 — 사람이 이긴다.** 둘이 똑같이 고쳤으면 한 번만 들어간다.
같은 자리에 서로 다른 글을 **넣기만** 했으면 겹친 것이 아니라 둘 다 넣는다(기계 앞·사람 뒤 — 사람이 넣은 글은
뒤따르는 원문 글자에 붙는다). 옛 글이 비어 있으면(빈 쪽을 사람이 옮겨 적은 뒤 OCR이 채운 경우) 사람 판이 통째로 이긴다.
교정 목록은 새 확정본 기준 diff로 다시 만들고, 유형·비고는 **자리와 교정문이 맞는** 옛 항목에서 옮겨 온다.
옛 글에 맞지 않는 항목(일괄 교정의 《이미 반영》 기록 등)은 지우지 않고 char_index를 비운 **기록**으로 남긴다
(다시 적용되지 않는다). 블록·행 좌표 교정(옛 형식)은 자리를 옮길 수 없어 그대로 둔다.
옮길 내용은 **글을 쓰기 전에** 계산하고, 교정 파일이 깨져 있으면 글은 쓰고 결과에 `corrections_rebase_error`로 알린다
(일괄 작업이 권 중간에 멈추지 않게).

첫 구현은 《사람 구간의 자리를 옮기고, 기계 구간과 겹치면 넓혀서 사람 조각으로 덮기》였다. 교차 검토(같은 날)가
probe로 둘을 잡았다: 넓힌 범위 안에서 **사람이 손대지 않은 옛 글자가 지워졌고**(옛 `ABCDE` · 사람 `AbCdE` ·
기계 `AXYZE` → `AbdE`), 같은 글자를 둘 다 넣으면 **두 번 들어갔다**(`AB` → `AXXB`). 3-way 병합으로 바꿨다.

**왜 《교정을 지운다》나 《확정본 쓰기를 막는다》가 아닌가.** 지우면 사람 일이 사라진다(git에 남아도 사용자는
모른다). 막으면 OCR을 다시 돌려 나아진 글이 영영 안 들어온다. 옮겨 붙이면 둘 다 산다 — 기계가 고친 자리는
들어오고 사람이 고친 자리는 남는다.

**2. 화면은 서버가 저장한 것을 다시 읽는다.** 저장 뒤 교정 목록을 다시 받아 그린다. 저장 안 한 자유 편집이
있으면 「글자 교정」으로 넘어가지 못하게 한다. 「글자 교정」 보기는 교정 범위를 통째로 교정문으로 그리고,
지운 글은 흐린 취소선으로 남겨 눌러 되돌릴 수 있게 한다.

**3. 쪽 이동·창 닫기는 미저장 편집을 묻는다**(`_unsavedEditorNames`). 쪽 이동은 실제로 버려지는 것(열람·교정·
레이아웃)만, 창 닫기는 모두. 《버리고 이동》을 고르면 표시를 내린다(안 내리면 쪽마다 또 묻는다). 교정 탭은 다른 탭에
갔다 와도 같은 쪽의 미저장 교정을 다시 읽어 덮지 않는다(`loadedKey`). 저장 응답을 기다리는 사이에 쪽을 옮기거나
글자 교정을 더 고쳤으면(`editSeq`) 저장 뒤 다시 읽기가 지금 상태를 덮지 않는다.

**4. 열람 탭은 교정이 있는 쪽이면 《교정 전 글》이라고 밝힌다.** 열람 탭 편집기는 확정본 자체를 고치는 자리라
교정본을 보여 줄 수 없다(보여 주고 저장하면 교정이 두 번 얹힌다).

**5. 《말로 지시》 계획대로 돌 때는 《돌아간 쪽은 세워서》를 잠근다.** (같은 날 사용자 지적 — 회전을 두 곳이 따로
정했다.) 계획은 이미 ① 자동 스캔으로 재고 ③에서 사람이 확인해 회전을 저장했다. 다시 재면 같은 것을 두 번 묻고,
계획이 **가로쓰기 구간**으로 둔 쪽은 글줄이 가로라 투영이 《누웠다》로 보아 90° 회전을 제안할 수 있으며,
[최소, 최대] 범위로 재므로 계획이 건너뛴 쪽까지 잰다.

### 남은 것

- 옮겨 붙인 교정 파일은 그 자리에서 커밋하지 않는다(쓰는 길마다 커밋 대상이 다르다). 다음 교정 저장이 함께 커밋한다.
- 기계와 사람이 겹친 자리 묶음은 사람 판이므로, 기계가 **그 묶음 안에서** 바로잡은 다른 글자는 들어오지 않는다.
- 쪽을 옮길 때의 경고는 교정·레이아웃·열람 편집기만 본다. 표점·현토는 단위에 매여 쪽을 옮겨도 버려지지 않는다
  (창을 닫을 때는 모두 본다). 레이아웃 탭을 다녀오면 다시 읽는지(교정 탭은 이번에 막았다)는 보지 않았다.

### 시험

| 주장 | 시험 |
|---|---|
| 글자 교정 보기 = 교정본(넣기·지우기·여러 줄 바꾸기) | `tests/test_correction_saves.py::test_char_view_shows_the_freetext_result` |
| 기계가 다시 써도 사람 자리는 남고 다른 자리는 들어온다 | `test_machine_rewrite_keeps_freetext_correction` |
| 3-way 병합(사람이 둔 글자 보존·같은 넣기 한 번·빈 쪽·떨어진 고침 둘 다) | `test_three_way_merge` |
| 같은 자리에 서로 다른 글을 넣기만 했으면 둘 다(기계 앞) | `test_insert_at_same_spot_keeps_both_once` |
| 겹친 자리는 사람이 이긴다 | `test_human_wins_where_both_changed` |
| 맞지 않는 항목은 기록으로 남는다 / 깨진 교정 파일이 확정본 쓰기를 막지 않는다 | `test_stale_records_become_history_not_deleted`·`test_broken_corrections_file_does_not_block_text_write` |
| 글자 교정도 자리가 밀리면 따라가고 유형·비고가 남는다 | `test_char_corrections_follow_shifted_text` |
| 일괄 교정이 자유 편집 교정본을 지우지 않는다 | `test_batch_correction_keeps_freetext_result` |
| 저장 뒤 동기화·미저장 전환 막기·쪽 이동 경고·계획 잠금 | 시험 없음 — headless Chrome으로 확인(2026-10-02, 복사본 서고) |

### 후속(2026-10-05) — 병합의 경계와 《옮겼다/못 옮겼다》 알림 (6206fc0)

**결함.** 검토 탐침이 《겹친 자리는 사람이 이긴다》의 가장자리 넷을 잡았다. ① OCR을 다시 돌려 쪽 글이 통째로 바뀌었는데
사람이 한 글자를 고쳐 두었으면, 겹친 묶음이 쪽 전체라 사람 판이 옛 글 전체를 되살렸다(열람 탭은 새 글, 교정 탭·내보내기는
옛 글). ② 기계가 지운 범위의 끝에 사람이 넣은 글이 엉뚱한 줄 뒤에 붙었다. ③ 같은 자리에 사람 `之`, 기계 `之也`를 넣으면
`之也之`가 됐다. ④ 같은 자리의 넣기·바꾸기를 [넣기, 바꾸기] 순서로 두면 서버는 바꾸기를 건너뛰고 화면은 둘 다 그렸다.

**바꾼 것.**

1. **쪽 단위로 맞춰 볼 수 없으면 병합하지 않는다.** 맞춤 정도(공통 글자 수 / 짧은 쪽 길이)가 **0.35 미만**이면 사람 교정을
   지우지 않고 교정 목록의 《기록》(자리 없는 항목)으로 옮기고 새 글을 쓴다(`_UNMERGE_SIMILARITY`). 근거는 실제 서고(doc_2026,
   읽기 전용) 실측 — 같은 책의 **서로 다른 쪽 342쌍**(앞 600자)이 p95 0.13·최대 0.33. 같은 쪽을 배치가 바뀐 채 다시 OCR한
   30쌍은 0.09～0.53이었다.
2. **묶음 단위 《2배+2》 규칙.** 겹친 묶음에서 사람 판을 쓰면 버리는 기계 고침이 사람이 바꾼 양의 2배+2글자를 넘을 때는 사람 판을
   쓰지 않는다(그 묶음의 사람 고침은 기록으로, `_HUMAN_WINS_FACTOR`·`_HUMAN_WINS_SLACK`). 위 30쌍에 한 글자 고침을 심어 본
   **150회**에서 옛 판 병합이 새 글에 없는 옛 글을 8～672자 되살렸다. D-133의 겹침 예(사람 2자·기계 3자)와 《같은 자리를 서로
   다르게 읽음》(2자·2자)은 사람 판으로 남는다.
3. **지운 범위 경계의 넣기는 충돌**로 본다(바꾸기 범위의 경계는 전처럼 이웃한 고침으로 둘 다 산다).
4. **같은 자리 넣기가 앞뒤 조각이면 긴 쪽 하나**만 넣는다(`之`/`之也` → `之也`).
5. **같은 자리 넣기·바꾸기 순서를 서버(`_apply_corrections_to_text`)와 화면(글자 교정 보기)이 같게** 적용한다.
6. **알림.** `save_page_text`의 응답 `corrections_rebased`·`corrections_unmerged`·`corrections_rebase_error`를 여러 쪽 길은
   `rebase_notice(page, result)`로 모아 `corrections_notices`로 돌려주고, 화면은 `workspace.js::notifyCorrectionsRebase`가 두 모양
   모두를 토스트로 띄운다(옮김 info, 못 옮김 warning, 교정 파일 오류 error). 6206fc0이 단 길: 열람 탭 저장·OCR 패널 저장·LLM 교정
   적용·일괄 교정·텍스트레이어 가져오기.

**알림이 없던 길(2026-10-06).** 쪽별 응답을 버리던 길 다섯에 같은 소식을 달았다 — 확정본 채우기(`/ocr/fill-text`, 화면
`fillEmptyPageText`·추출 패널의 「다음 미확인 쪽」·「대조」), 권 전체 OCR의 L4 채우기(`/ocr/batch` 마지막 `complete` 이벤트 —
「말로 지시」 작업 계획의 OCR도 이 길이다; 화면 `_runPartOcr`·`_runExtractOcr`), 강독 결과 들이기(`reading_ingest.apply_corrections`의
`notices` 인자 → `ingest_answer` 응답, 화면 `_cxImportNote`), 기존 문헌에 HWP 가져오기(`import_hwp_text_to_document` 응답, 화면
`_executeHwpImport`). 화면이 없는 CLI 작업 계획 OCR(`ocr.read_book.read_pages`)은 반환값 `corrections_notices`에 싣고 `ctb read`가
찍는다. HWP로 **새 문헌**을 만드는 길(`create_document_from_hwp`)은 옮길 교정이 없어 달지 않았다. headless Chrome(복사본 서고,
외부 연결 차단)에서 교정 탭을 눌러 빈 확정본이 채워질 때 《7쪽: 사람 교정을 새 글 위로 옮겨 붙였습니다.》 토스트가 뜨는 것을 봤다.

| 지키는 시험 (`tests/test_correction_rebase_edges.py` 30건 — 6206fc0의 18건 + 알림 길 12건) | |
|---|---|
| 통째로 바뀐 쪽은 옛 글을 되살리지 않고 기록으로 / 작은 재OCR은 병합 | `test_whole_page_reocr_does_not_resurrect_old_text` · `test_whole_page_reocr_moves_freetext_correction_to_history` · `test_small_reocr_still_merges` |
| 지운 범위 경계 넣기는 충돌 / 앞뒤 조각은 긴 쪽 / 서버·화면 순서 일치 | `test_insert_at_deletion_boundary_conflicts` · `test_same_spot_insert_prefix_not_duplicated` · `test_server_apply_order_matches_screen` |
| 알림 도우미·일괄 교정 쪽별 소식 | `test_notify_helper_shows_toasts` · `test_batch_correction_reports_rebase_per_page` |
| 알림 없던 길 — 서버 응답 | `test_fill_text_route_reports_rebase` · `test_batch_ocr_complete_event_carries_notices` · `test_read_pages_cli_reports_rebase` · `test_reading_notes_route_reports_rebase` · `test_hwp_import_reports_rebase` |
| 알림 없던 길 — 화면 호출부 | `test_fill_empty_page_text_notifies` · `test_screen_callers_pass_response_to_notify`(6곳) |

## D-134: 이미지를 받는 판정 모델(Perplexity Decider)을 들이고, 판정 모델 키를 화면에서 넣는다 (2026-10-02)

> **→ D-142(2026-10-17)에서 바뀜**: 판정 모델은 OpenRouter 하나로 부르고 모델은 설정에서 고른다. Perplexity 직결은 《추가 예정》.

> **일부 바뀜(2026-10-11 정리)**: 판정 모델 키를 화면에서 넣는 것은 그대로다. 《기본 모델은 바꾸지 않는다》는
> D-135에서 이미지 판정 기본이 clef 사슬로 바뀌었다.

**배경.** 사용자: 《비전+결정 모델 도입을 하긴 해야겠어. 일반 LLM은 너무 느려. 어차피 새로 가입해야 하니 제일 좋은
모델로 추천해줘. … 신규 사용자가 gui로 계정정보 넣을 수 있도록 하는 것까지 절대 잊지 말고.》
자동 스캔(D-132)의 《무슨 글인가》는 생성형 비전 LLM(kimi-k3:cloud)에 자유 JSON을 받아 왔다 — 쪽당 1.5초, 표본 10쪽 정답
7/10. 판정 모델(D-129)은 Jev 하나였고 **텍스트 전용**이라 이 자리에 못 썼다.

### 후보 (2026-10-02, 업체 문서 기준 — 정확도는 업체 벤치마크이고 우리 책으로 잰 값이 아니다)

| | Perplexity decider-27b | Cloudflare Clef 27B / Clef-flash 9B | Jev |
|---|---|---|---|
| 이미지 | 받는다(state 배열, 한 장 ≈ 2MP) | 받는다(최대 4장, 장당 16MP) | 안 받는다 |
| 업체 벤치마크 종합 | 85.7% | 추론에서 Jev보다 낮다(GPQA 48 대 78) | 84.5% |
| 문맥 | 262K | 64K | 32K |
| 입력 100만 토큰당 | $0.04(출력 무료) | $0.24 / $0.09 | $0.042 |
| 계정 정보 | API 키 하나 | 계정 ID + API 토큰(권한 둘) | 키 |

**채택: Perplexity decider-27b.** 정확도·값·문맥이 가장 낫고, 계정 정보가 키 하나라 《처음 쓰는 사람이 화면에서 넣는다》가
가장 쉽다. Clef는 빠르지만(중앙값 0.2초) 추론이 약하고 계정 정보가 둘이다. **어느 업체도 CJK·고서 이미지 정확도를 밝히지
않는다**(Jev만 《CJK는 낮다》고 밝힌다). 그래서 기본 모델로 올리지 않고 선택지로 둔다 — 재고 나서 올린다.

### 채택한 것

**1. 클라이언트는 한 벌을 물려받는다.** `llm/decider.py::DeciderClient(JevClient)`. 상한(게이트)·백오프·토큰/비용 세기는
`jev.py` 한 곳에 두고, 주소·모델 id·이미지 싣는 법(`_body`)만 바꾼다. 둘로 복제하면 한쪽만 고쳐진다(Jev 클라이언트가 이미
llm_pipeline과 두 벌이라 생긴 일 — 메모리 typesafe-jev-limits). 같이 넣은 것: 429의 `Retry-After`를 따르기, 판정 모델 호출도
**서고 LLM 사용 기록**에 남기기(전에는 Jev 호출이 어디에도 안 남아 《이번 달 얼마》에서 빠졌다), **Jev에 이미지를 주면 보내기 전에
거부**(Jev는 base64를 글자로 읽어 오류 없이 엉뚱한 답을 낸다 — 2026-10-02 실측).

**2. 큰 이미지는 보내기 전에 줄인다**(`fit_image`). 한 장 32×32 타일 2,048개를 넘으면 오류가 바로 오지 않고 1분 뒤 504가 온다(문서).
쪽마다 1분을 버리지 않게 한다.

**3. 종류는 《종류마다 예/아니오》, 방향은 《고르기》.** 한 쪽에 종류가 둘일 수 있어(한글+훈점) 고르기 하나로 물으면 하나만 답한다.
noul은 서로의 답을 보지 않고 병렬로 평가된다. 백지가 《있다》면 나머지를 지운다(모순이고 백지 판정이 더 싸다). 문턱 0.5는
《아니오보다 예가 낫다》일 뿐 **잰 값이 아니다** — 확률을 `per_page[].decider`에 그대로 실어 접지 않는다.
측정은 `scripts/eval_decider_survey.py`(`--run` 없이는 보내지 않고 `--max-pages` 기본 60).
방향은 지금처럼 **투영(코드)이 먼저**이고 모델 답은 투영이 모름일 때만 쓴다 — 그대로다.

**4. 판정 모델 키를 화면에서 넣는다.** 설정 ▸ **판정 모델** 칸(Perplexity·TypeSafe). 판정 모델은 LLM 라우터에 들지 않아
(계약이 《프롬프트 → 글》이 아니다, D-129) 《LLM 연결》 목록에 나오지 않으므로 따로 둔다. 키는 기존 키 저장 길(D-102 —
서고 `.env`, 값은 돌려주지 않고 끝 네 글자만)에 `perplexity`·`typesafe`를 더했다. **Jev도 이제 서고 `.env`를 읽는다** —
전에는 앱 밖의 개인 파일(`~/.claude/data/triage/.env`)과 환경변수만 봐서, 화면에 칸을 만들어도 Jev는 《키 없음》이었을 것이다.
Decider는 그 개인 파일을 보지 않는다(남의 키를 쓰지 않게). 「연결 확인」은 질문 하나를 실제로 보낸다 — 형식만 맞고 결제가
안 된 키가 흔해서 불러 봐야 안다. 상태 라우트 `GET /api/settings/decision-models`(library 라우터, 라우트 1개 늘었다).

**5. 자동 스캔의 《종류 판정 모델》에 《판정 모델 — Perplexity Decider》를 붙인다**(`data-extra-options="vision-decider"`,
값 `decider:decider-27b` → `force_provider="decider"`). 키가 없으면 선택지가 꺼지고, 라우트는 보내기 전에 《설정 ▸ 판정 모델》을
알려 준다. dry_run이면 어림 비용(쪽당 2,400토큰, 문서 단가)을 보인다. 결과에 실제 쓴 토큰·비용(`decider_usage`)이 찍힌다.

### 하지 않은 것

- **기본 모델을 바꾸지 않았다.** 우리 책으로 재기 전이다(전역 규칙 11 — 측정은 사람이 비용을 보고 승인한다). **→ D-135에서 바뀜**(키가 있으면 이미지 판정 기본이 clef).
- **GPU 게이트를 풀지 않았다.** 종류 판정 자체는 원격이라 GPU가 필요 없지만, 같은 경로의 180° 점수(PaddleOCR)가 CPU에서 한 시간이다.
  《CPU에서도 판정 모델로 종류만》은 따로 정할 일이다.
- Jev를 Decider로 갈아 끼우지 않았다(Decider는 문맥이 8배라 편성의 구조 묻기에도 쓸 수 있다 — 같은 자로 재고 정한다). **→ D-136에서 바뀜**(본문 판정 기본이 OpenRouter 경유 decider, Jev는 폴백·목차 대조). **→ D-139에서 다시 바뀜**(Jev 주·decider v1.1 폴백).

### 시험

| 주장 | 시험 |
|---|---|
| 문서 계약대로 보낸다(주소·Bearer·모델·이미지 자리·최상위 칸) | `tests/test_decision_models.py::test_decider_request_matches_documented_contract`·`test_decider_image_is_real_base64` |
| 큰 이미지는 타일 상한 안으로 | `test_big_image_is_shrunk_below_tile_limit` |
| 서고 `.env` 키를 둘 다 읽고, 환경변수가 이긴다 / Decider는 개인 파일을 안 본다 | `test_keys_come_from_library_env`·`test_decider_does_not_read_jev_personal_key_file` |
| 키는 **이름 순서가 먼저**(서고 .env의 OPENROUTER 키가 키 파일의 TYPESAFE 키를 이기지 않는다) | `test_key_name_order_beats_source_order` |
| Jev에 이미지 → 보내기 전 거부 | `test_jev_refuses_images_before_sending` |
| Retry-After | `test_retry_after_is_honoured` |
| 사용 기록 | `test_decision_calls_are_logged_to_library_usage` |
| 답 해석(문턱·백지·형 아닌 답) | `test_parse_decider_answers_threshold_and_blank` |
| 설정 라우트·키 저장(값 비노출) | `test_settings_route_lists_models_and_saves_keys` |
| 자동 스캔이 판정 모델로 돈다(키 없음 400·dry_run 비용·확률 실림) | `test_survey_with_decider_uses_probabilities` |
| 화면 배선(선택지·설정 칸) | `test_scan_select_offers_decider_option` — 배선만 본다. 눌러서 도는지는 headless로 확인 |
| 실제 정확도 | **없음** — 키가 생기면 `scripts/eval_decider_survey.py`로 잰다 |

## D-135: 이미지 판정의 기본을 Cloudflare clef로 — Decider는 선택지로 남긴다 (2026-10-04)

> **→ D-142(2026-10-17)에서 바뀜**: 이미지 판정은 설정에서 고른 모델(기본 decider v1.2) → kimi-k3. Cloudflare 무료 몫 단계와 clef 사슬은 쓰지 않는다(Cloudflare 직결은 《추가 예정》).

**배경.** 사용자 결정(2026-10-04): 자동 스캔의 이미지 판정 자리(D-134에서 Perplexity `decider-27b`)에 Cloudflare Workers AI
`@cf/cloudflare/clef`(27B, System One 판정 모델, 이미지를 받는다)를 쓰고, **Cloudflare 키가 있으면 그것을 기본으로** 한다.
Cloudflare 토큰·계정 id는 이 PC의 Windows 사용자 환경변수(`CLOUDFLARE_API_TOKEN`·`CLOUDFLARE_ACCOUNT_ID`)에 이미 있다.

**D-134와 어긋나는 점 — 먼저 적어 둔다.** D-134는 Clef를 《추론이 약하고(업체 벤치마크 GPQA 48 대 78) 계정 정보가 둘》이라
기본에서 뺐다. 그 사실은 바뀌지 않았다. 바뀐 것은 (1) 무료 몫(하루 10,000 neurons ≈ clef 입력 약 458K 토큰 — 사용자 전달 문서
요약, 실측 아님)이 있어 이 PC에서는 사실상 공짜이고, (2) 계정 정보 두 개는 이미 환경변수에 있으며, (3) **두 업체 모두 고서
이미지 정확도를 재지 않았다** — 어느 쪽을 기본으로 둬도 《잰 값 없이 기본》이라는 처지는 같다. 그래서 기본을 사용자 결정대로
옮기고, 정확도는 `scripts/eval_clef_survey.py`로 잰 뒤에 다시 본다. 단가만 보면 clef($0.24/M)가 Decider($0.04/M)의 6배다 —
무료 몫을 넘기면 Decider가 싸다.

### 채택한 것

**1. `llm/clef_cf.py::ClefClient(JevClient)`** — D-134처럼 한 벌을 물려받는다. 바뀐 것: 주소는 계정 id로 만든다
(`…/accounts/{id}/ai/run/@cf/cloudflare/clef`), 본문은 `{model:"clef", state, questions, images:[data URL]}` — 이미지는 Decider와
달리 **state 안이 아니라 최상위 `images`**다. 응답은 `{"result": {...}, "success": true}`로 싸여 오므로 벗긴다 — 안 벗기면
usage가 안 보여 **0토큰(《공짜》)으로 기록**된다. 이를 위해 `JevClient`에 갈고리 둘을 냈다: `_resolve_key()`(키 출처를 더함)·
`_unwrap()`(응답 벗기기). Jev·Decider의 동작은 그대로다.

**2. 이미지 상한은 보내기 전에 지킨다**(`fit_image_clef`). 최대 4장(넘으면 거부 — 호출 수를 쓰지 않는다), 장당 16MP·디코드
4MiB(넘으면 줄인다), 합계 8MiB(장수로 몫을 나눠 줄인다), 본문 13MiB(넘으면 거부). PNG·JPEG·WebP 밖의 형식은 JPEG로.
Decider의 `fit_image`(타일 1,900개 ≈ 2MP)보다 넉넉하다 — 자동 스캔은 어차피 긴 변 2000px로 보낸다(`_load_page_image`).

**3. 키**: `CLOUDFLARE_API_TOKEN`·`CLOUDFLARE_ACCOUNT_ID`를 `env_settings.MANAGED_KEYS`(`cloudflare`·`cloudflare_account`)에
넣어 설정 ▸ 판정 모델에서 두 칸으로 넣는다(`extra_keys`). 찾는 순서는 환경변수 → 서고·프로젝트 `.env` → **Windows 사용자
환경변수(HKCU\Environment)**. 마지막 것은 레지스트리를 직접 읽는다 — 키를 넣기 **전에** 뜬 서버는 `os.environ`에 그 값이 없다.
토큰과 계정 id가 **둘 다** 있어야 《키 있음》이다(하나만 있으면 주소를 만들 수 없다). Jev의 개인 키 파일은 보지 않는다.

**4. 기본은 화면이 고른다 — 서버의 뜻은 바꾸지 않는다.** 라우트(`rotation/suggest`)는 `force_provider="clef"`면 clef,
`"decider"`면 Decider, 없으면 전처럼 생성 비전 LLM(kimi-k3)이다. `/api/settings/decision-models`가
`default_image_provider: "clef"`(Cloudflare 키가 있을 때)를 주고, 「말로 지시」 ① 자동 스캔의 《종류 판정 모델》이 **처음 채울
때 한 번** 그것을 고른다. 서버 기본을 바꾸지 않은 이유: 이 PC는 Windows 환경변수에 키가 있어, 서버가 《키 있으면 clef》로
돌면 force_provider 없이 이 라우트를 부르는 시험이 **실제 Cloudflare를 부를** 길이 생긴다. 사람이 다른 것을 고른 뒤 목록을
다시 채울 때(키 저장 이벤트)는 그 선택을 지킨다. (2026-10-05 후속: OpenRouter 키만 있어도 — `clef_available`, 아래 《후속》)

**5. 질문·파서는 공용.** `page_survey.decider_questions`·`parse_decider_answers`를 그대로 쓴다 — 판정 모델 공통 계약이다.
종류 문턱 0.5는 **여전히 잰 값이 아니다**(`DECIDER_CONTENT_THRESHOLD`). 응답의 `per_page[].decider`(확률)와 `decider_usage`
이름도 그대로 둔다 — 업체 이름이 아니라 《판정 모델의 답》 칸이다.

### 재는 법 — 사람 라벨 없이 만든 정답지 (`scripts/eval_clef_survey.py`)

- **방향**: 바로 선 것을 확인한 쪽 8개를 코드가 90/180/270°로 돌린 사본을 만든다 — 정답이 구성으로 정해진다. 쪽마다 원본
  1장 + 돌린 사본 2장(각을 돌아가며) = 24장, 호출 24회.
- **종류**: 책 단위로 종류가 알려진 문헌의 쪽만 — 舊注蒙求攷異提要(내각문고, 목판)·KOL000000571(목판)·浩齋辰巳日錄(D-126
  벤치마크의 《석인본》)·天津談草(규장각, 필사) 두 쪽·한글 학술 논문 세 편. 대부분 서고 **휴지통**(`.trash/documents`)에 있다.
  애매한 종류(내각문고본의 훈점, 규장각 이미지에 얹힌 한글·활자 표시)는 《재지 않음》으로 둔다. **한계**: 《이 쪽이 바로 섰다》·
  《이 종류가 보인다》는 Claude가 축소판을 보고 확인한 것이지 사람이 확인한 것이 아니다. 훈점·백지 양성 표본이 없다. 8쪽으로는
  문턱을 정하지 않는다.
- `--run` 없이는 보내지 않는다(쪽을 그리고 본문을 만들어 상한만 검사). 계획(2026-10-04 dry-run): 이미지 24장·호출 24회·어림
  입력 71,190토큰(**가정**: MP당 1,000토큰 + 질문 400 — clef의 이미지 토큰 수는 문서에 없다), 명목 $0.017, 하루 무료 몫의 16%.
  결과는 `logs/eval_clef/<UTC>.jsonl`(한 장씩 바로 쓴다 — `--resume`으로 잇는다)과 `.summary.json`(방향 정확도·각별, 종류마다
  정확도·정밀도·재현율, 지연 중앙값·p90).

### 시험이 지키는 것 (`tests/test_clef_cf.py`, 네트워크 없음)

| 주장 | 시험 |
|---|---|
| 주소·Bearer·본문 모양(`images` 최상위·state는 글 그대로)·응답 벗기기·usage가 셈에 들어감 | `test_body_shape_url_and_unwrap` |
| 이미지 없으면 `images` 칸 없음 / `success:false`는 실패 | `test_no_images_field_without_images` · `test_success_false_is_failure` |
| 5장 이상은 보내기 전에 거부 | `test_more_than_four_images_refused_before_sending` |
| 16MP·4MiB·형식 / 합계 8MiB·본문 13MiB | `test_fit_image_limits` · `test_total_image_bytes_shared_across_images` |
| 키 순서(환경변수 > 서고 .env > Windows 사용자 환경변수), 토큰만으로는 《키 없음》 | `test_key_resolution_order` · `test_token_without_account_is_not_a_key` |
| 사용 기록에 cloudflare·clef로 남는다 | `test_clef_is_logged_as_cloudflare` |
| 설정이 키 있을 때 기본 clef를 알린다 / 자동 스캔이 clef 확률로 돈다(키 없음 400·dry_run 비용) | `test_settings_default_image_provider_is_clef_with_keys` · `test_survey_with_clef_uses_probabilities` |
| 실제 정확도 | **부분** — 아래 《후속》 |

**후속(2026-10-05).**

- **첫 평가 결과**(`eval_clef_survey.py --run`, 2026-10-04·05 두 번): 24장 중 **12장이 413**(code 5021, 《예상 입력+출력 208,453토큰 > 문맥 65,536》). `MAX_IMAGE_PIXELS`(16MP)는 서버가 *받는* 한도였고 모델 문맥과는 별개였다. 답한 12장은 종류 쪽 단위 9/12(종류별 57/60)·방향 8/12, 두 날 결과가 완전히 같았다(재현성). 정답은 사람 라벨이 아니다(방향은 돌려 만든 것, 종류는 책 단위 출처 + 축소판 확인).
- **문맥을 지킨다**: 기본 `DEFAULT_IMAGE_PIXELS = 2MP`로 줄여 보내고, 그래도 문맥 초과 413이면 오류문의 예상 토큰 수에 비례해 픽셀 상한을 줄여 **1회** 다시 보낸다(`ClefClient.ask`). 이미지가 없는 413은 다시 보내지 않는다.
- **폴백**(사용자 지시 《clef 무료량을 넘으면 폴백》): 자동 스캔에서 clef 호출이 실패하면 **그 쪽부터 화면의 종류 판정 기본 비전 모델**(`page_survey.SURVEY_FALLBACK_MODEL` = `ollama:kimi-k3:cloud`, work-order.js 기본값과 같다)로 넘기고 결과에 `fallback: "clef→vision"`을 싣는다. 지정하지 않으면 라우터 기본(gemma4)으로 가므로 명시한다.
- **교체 기준**(사용자 2026-10-05 《정확하고 빨라야 교체》): clef의 종류 정확도가 kimi-k3 이상이고 **동시에** 쪽당 시간이 짧아야 과금(Workers Paid)을 검토한다. 기준선은 `eval_clef_survey.py --engine vision`(같은 24장·같은 2MP·자동 스캔과 같은 프롬프트·파서).
- **바이트도 문맥을 먹는다(2026-10-05)**: 24장이 모두 ≈1.96MP였는데 JPEG 252~304KB는 전부 답하고 434~531KB는 전부 413. 실제 청구는 쪽당 ≈1,850토큰이다 — 서버의 문맥 사전 검사가 이미지를 바이트로 어림한다. `DEFAULT_IMAGE_BYTES = 300KB`로 맞춘다(같은 쪽 300KB·200KB 모두 통과 실측). 따라서 무료량은 **하루 ≈250쪽**, 과금해도 1,000쪽 ≈ $0.44.
- **같은 24장 비교(2MP·300KB, 2026-10-05)**: kimi-k3 종류 21/24(종류별 126/129)·방향 18/24·1.99초 / clef(OpenRouter) 20/24(123/129)·15/24·**1.39초** / Perplexity decider(OpenRouter) 19/24(123/129)·13/24·1.50초. 교체 기준(정확도 이상 **그리고** 더 빠름)은 충족하지 못했으나(1장 차이, 표본상 우연 범위) **사용자 결정으로 clef 기본·kimi 폴백 유지**. OpenRouter 판정 API는 이미지를 `state` 배열의 `image_url`로만 받는다(최상위 `images`는 무시 — 색 시험). DeciderClient는 보내기 전에 다시 인코딩해 300KB가 ≈470KB로 되돌아가므로 OpenRouter clef 평가에서는 그 재인코딩을 끈다(`eval_clef_survey.py --engine or-clef`).
- **clef 사슬(2026-10-05 사용자 결정 — 《무료량으로 커버하기엔 한계, 소진 시 OpenRouter로》)**: 자동 스캔의 clef는 **Cloudflare clef(무료) → OpenRouter clef(유료 크레딧, `OpenRouterClefClient`) → 기본 비전 모델(kimi-k3)**. 한 단계가 실패하면 같은 쪽을 다음 단계로 다시 묻고 뒤 쪽도 그 단계부터 쓴다. Cloudflare 키가 없고 OpenRouter 키만 있으면 2단계부터 시작한다(그때는 폴백 표시 없음). 결과 `fallback`: `cloudflare→openrouter` · `cloudflare→openrouter→vision` · `clef→vision`, `decider_usage`는 쓴 클라이언트를 합치고 `by_provider`에 각각을 남긴다. 폴백을 다른 판정 모델(decider)로 두지 않은 이유 — 같은 24장에서 decider는 kimi보다 종류 19 대 21·방향 13 대 18로 낮고 0.5초 빠를 뿐이다. 시험: `test_openrouter_clef_body_puts_image_in_state_array` · `test_survey_chain_cloudflare_to_openrouter` · `test_survey_chain_falls_through_to_vision`. 시험은 이 PC의 개인 키 파일에 진짜 OpenRouter 키가 있으므로 `_openrouter_clef`를 가짜로 바꾼다.
- **시험이 진짜 Ollama를 부르고 있었다**: 폴백 시험이 `llm_ocr._get_llm_router`만 바꿨는데 라우트는 함수 안에서 `app._state`에서 가져와 진짜 라우터가 불렸다(결과 모델이 gemma4로 나와 드러났다). `app._state._get_llm_router`를 바꾸도록 고쳤다. Jev로 넘기지 않는 이유 — Jev는 텍스트 전용이고 이미지를 base64 글자로 읽는다(2026-10-02 실측). Decider(`force_provider="decider"`)는 예전처럼 실패한 쪽만 《못 잼》.
- **알려진 함정**(head-repo `docs/clef-vs-jev-20261003/`): Workers AI는 **질문이 여럿이면 state를 자른다** — 같은 글에 질문 1개는 입력 3,317토큰·인젝션 0.95, 질문 2개는 2,509토큰·0.17. 자동 스캔은 state가 짧은 고정문(`DECIDER_STATE`)이라 걸리지 않지만, 긴 글을 여러 질문과 함께 보내는 자리에 clef를 쓰면 안 된다.

| 지키는 시험 | |
|---|---|
| 기본 2MP / 문맥 초과 413 축소 1회 재시도 / 이미지 없는 413은 재시도 안 함 | `test_default_image_cap_is_two_megapixels` · `test_context_overflow_413_shrinks_and_retries_once` · `test_413_without_images_is_not_retried` |
| clef 실패 → 기본 비전 모델로 폴백, `"clef"`를 라우터에 넘기지 않음 | `test_survey_falls_back_to_vision_llm_when_clef_fails` |

**후속 — OpenRouter 키만 있어도 화면에서 clef를 고른다(2026-10-05).** 자동 스캔 라우트(`llm_ocr._decision_client`)는 위
《clef 사슬》대로 Cloudflare 키가 없고 OpenRouter 키만 있으면 OpenRouter clef부터 시작하는데, 설정 라우트의
`default_image_provider`와 화면(workspace.js)의 clef 옵션 활성은 **Cloudflare 칸의 `has_key`만** 보았다. 그래서 OpenRouter
키만 있는 사람은 clef를 고를 수 없고 kimi-k3로만 판정됐다 — 서버와 화면이 같은 조건을 두 곳에서 따로 계산한 탓이다.
고친 것: `/api/settings/decision-models`가 **한 곳에서** `clef_available`(Cloudflare 키 또는 OpenRouter 키)·`clef_via`
(`cloudflare`·`openrouter`·없음, 사슬이 시작하는 곳)를 계산해 내주고 `default_image_provider`도 그것으로 정한다. 화면은
`clef_available`만 보고, 라벨은 `clef_via`로 《Cloudflare 무료 몫 → OpenRouter》 또는 《OpenRouter 경유·유료》를 말한다. 키가
둘 다 없으면 전처럼 흐린 옵션 + 기본은 자동(창을 열면 kimi-k3). 자동 스캔의 키 없음 400 안내도 《Cloudflare 또는 OpenRouter》를
말한다(`needs_key`는 그대로 `cloudflare`). 키 이름 구조(`OpenRouterClefClient.KEY_NAMES = ("OPENROUTER_API_KEY",)`)는
건드리지 않았다 — TypeSafe 키가 OpenRouter로 나가는 길은 여전히 없다. **같이 드러난 것**: headless로 실제 화면을 눌러 보니
키 조합 넷 모두 「말로 지시」 창을 열면 `openWorkOrder`의 kimi-k3 기본이 미리 고른 clef를 덮어썼다 — D-135의 《키가 있으면
clef가 기본》이 화면에서 한 번도 살아남지 못하고 있었다(Ollama 목록에 kimi-k3:cloud가 있는 PC에서). 목록이 clef를 미리
골랐으면(`clefDefaulted`) 창을 열어도 지킨다. 다시 잰 값(가짜 키·외부 호출 차단, Ollama 목록에 kimi-k3 주입): 키 없음 —
clef 비활성·창 열면 kimi-k3 / OpenRouter만 — 활성·기본 clef / Cloudflare만 — 활성·기본 clef / 둘 다 — 활성·기본 clef.

| 지키는 시험 | |
|---|---|
| 키 조합 넷에서 `clef_available`·`clef_via`·`default_image_provider`가 맞고 자동 스캔 라우트의 판정과 같다 | `test_clef_availability_matches_survey_route` |
| 이 PC의 진짜 키(환경변수·레지스트리·개인 키 파일·프로젝트 .env)가 막혔다 — 거짓 초록 방지 | `test_ambient_keys_are_blocked` |
| 키 없음 400 안내가 OpenRouter도 말한다 / 화면이 `clef_available`을 쓰고 창 열기가 clef를 덮지 않는다 | `test_survey_without_any_clef_key_says_both_keys` · `test_screen_uses_server_clef_available` |

### 후속(2026-10-05) — 미리 세기가 사슬·비용을 말하고, 넘어감과 실패를 나누고, 상한은 묻기 수로 (960a729)

**결함(리뷰 143).** 자동 스캔의 미리 세기(dry run)가 판정 모델의 사슬과 유료 몫을 말하지 않았고, 결과는 《다음 단계로 넘어감》과
《답을 못 받음》을 한 목록에 섞어 화면이 폴백을 실패처럼 보였다. 호출 상한은 HTTP 요청 수(`calls_made`)로 세어, Cloudflare의
문맥 초과 413 축소 재전송·429 백오프가 쌓이면 상한(쪽 수 + 5)이 절반쯤에서 차고 남은 쪽이 유료 OpenRouter로 밀려났다.
측정 스크립트 `eval_clef_survey.py`는 `DeciderClient(api_key=None, url=OpenRouter)`를 만들어 DeciderClient가 스스로 찾은
`PERPLEXITY_API_KEY`를 openrouter.ai로 보냈다(사용 기록 업체도 perplexity로 잘못 남았다).

**바꾼 것.**

1. **미리 세기가 고른 모델을 보내고** 응답에 `chain`(사슬 단계별 키 유무)·`cost_usd_max`(유료 단계가 첫 쪽부터 다 맡을 때의 상한)를
   싣는다. 화면(work-order.js)이 사슬과 비용을 그린다. 키가 없으면 `needs_key`를 싣고 화면이 설정 단추를 보인다 — 스트리밍
   응답에서도 이 값이 남는다.
2. **결과에 `fallback_steps`와 `failures`를 따로.** `fallback_steps`는 사슬이 다음 단계로 넘어간 자리(그 쪽은 다음 단계가 답했다),
   `failures`는 답을 못 받은 쪽·멈춤이다. 화면 요약은 넘어감을 경고로 보이지 않는다. 옛 서버의 오류만 있는 응답도 여전히 경고한다.
3. **호출 상한은 묻기 수(`asks_made`)로 센다.** 같은 묻기를 고쳐 다시 보내는 것(clef 413 축소)은 `JevClient._send`에 얹어 묻기
   하나로 센다. HTTP 요청 수(`calls_made`)는 사용 보고용으로 따로 남는다(`usage()`의 `calls`·`asks`).
4. **상한에 닿으면 폴백 업체로 넘기지 않는다.** 상한은 《더 쏘지 말라》라서, 실패로 보고 유료 OpenRouter나 비전 모델로 넘기면 뜻이
   무너진다 — 그 쪽부터 모델 호출을 멈추고 방향만 잰다.
5. **`eval_clef_survey.py`는 앱 사슬 2단계와 같은 `OpenRouterClefClient`**를 쓰고, 키가 없으면 바로 끝낸다. 업체 클라이언트에 남의
   url을 넘기지 않는다(시험이 scripts/ 전체를 본다).

| 지키는 시험 (`tests/test_scan_cost_and_chain_ui.py` 17건 — 되돌리면 17 실패, headless 12/12) | |
|---|---|
| 미리 세기의 사슬·비용·키 조합 넷 | `test_dry_run_clef_chain_both_keys` · `test_dry_run_clef_openrouter_only_is_paid_from_first_page` · `test_dry_run_clef_cloudflare_only_has_no_paid_step` · `test_dry_run_clef_without_keys_says_needs_key` |
| 넘어감과 실패를 나눔 / 상한에 닿으면 유료 폴백 대신 멈춤 | `test_result_separates_fallback_from_failures` · `test_gate_exceeded_stops_instead_of_paid_fallback` |
| 화면 — 모델 선택 전송·사슬 비용·요약·needs_key 유지 | `test_js_dry_run_sends_model_selection_and_shows_chain_cost` · `test_js_dry_note_openrouter_only_and_no_key` · `test_js_summary_shows_fallback_not_as_failure` · `test_js_summary_failures_still_warn` · `test_js_summary_old_server_error_only_still_warns` · `test_post_survey_stream_keeps_needs_key` |
| 429 재시도·413 축소 재전송은 상한을 쓰지 않는다 | `test_429_retry_does_not_eat_the_cap` · `test_clef_413_shrink_resend_is_one_ask` |
| 측정 스크립트 키 오송 | `test_eval_openrouter_client_never_uses_perplexity_key` · `test_eval_openrouter_client_is_openrouter_clef` · `test_scripts_do_not_hand_foreign_urls_to_vendor_clients` |

### 후속(2026-10-06) — 키도 비전 모델도 없는 PC에서 미리 세기가 사실을 말한다

설치 검증(새 PC 흉내 — 키 없음, Ollama 닿지 않음)에서 자동 스캔의 미리 세기가 두 가지를 숨겼다.
- **《자동》·비전 모델 항목** — 닿는 비전 프로바이더가 하나도 없어도 《비전 모델 3번 … 쪽마다 몇 초》라고만 했다(누르면 쪽마다 실패).
  이제 dry_run이 `_vision_readiness`로 라우터의 가용성 확인(`is_available_cached`, 실제 스캔이 거르는 것과 같은 판정)을 5초 안에
  재어 `vision_checked`·`vision_ready`를 싣고, 없으면 `no_vision`. 화면은 《쓸 수 있는 비전 모델이 없습니다》·《고른 비전 모델(…)이
  닿지 않습니다》로 말한다. 시간 안에 못 재면 《모름》이라 말하지 않는다. 닿는 것과 《그 모델이 깔렸고 로그인됐다》는 다르다 — 그것은 재지 않는다.
- **clef 사슬의 끝(기본 비전 모델)** — Ollama가 닿지 않아도 `has_key: true`였다. Ollama에는 키가 없으므로 `has_key`는 `None`,
  닿는지는 `reachable`(True/False, 못 재면 None)로 따로 싣고 화면은 《지금 닿지 않음 — Ollama를 켜야 이 단계가 돕니다》를 붙인다.

| 지키는 시험 (`tests/test_no_key_notices.py` 13건 중 b·c 9건 — 소스 되돌리면 a·b·c 합쳐 9 실패, headless 키 없음·Ollama 닿지 않음에서 확인) | |
|---|---|
| 닿는 비전 프로바이더 없음 / 고른 것만 잰다 / 방향만이면 재지 않는다 | `test_b_auto_with_no_vision_provider_says_so` · `test_b_forced_provider_checks_only_that_one` · `test_b_orientation_only_does_not_probe` |
| 화면 안내 | `test_b_scan_note_says_no_vision_model` · `test_b_scan_note_unchanged_when_vision_ready` |
| 사슬 끝은 《키 있음》이 아니다 · 닿는가 | `test_c_clef_chain_vision_step_is_not_claimed_as_keyed` · `test_c_clef_chain_vision_step_reachable` · `test_c_scan_note_says_last_step_unreachable` · `test_c_scan_note_reachable_has_no_warning` |

## D-136: 편성 본문 경계 판정의 기본을 OpenRouter 경유 Perplexity decider로 — Jev는 폴백과 목차 대조 (2026-10-05)

> **→ D-139(2026-10-11)에서 바뀜**: decider v1이 OpenRouter에서 폐기돼 주 판정자를 다시 Jev로 두고 decider v1.1은 폴백(0.997/0.69). 아래 《기본은 decider》·0.95/0.35는 그때의 기록이다.

**배경.** 사용자 결정(2026-10-05): 편성 《판정 모델로 고르기》의 본문 판정(`structure_llm.ask_structure_jev`, D-129)을 TypeSafe Jev에서
**OpenRouter로 부르는 Perplexity decider**(`perplexity/pplx-decider-v1-27b`, `https://openrouter.ai/api/alpha/decisions`)로 바꾼다.
근거는 같은 정답·같은 질문으로 저장해 둔 행별 확률(head-repo `docs/clef-vs-jev-20261003/scripts_or/{decider,jev}/ctb_*.json`,
`eval_boundary_judge --save` 형식)이다 — 정답 대조 F1 천진담초 decider 0.846 대 Jev 0.818, 운양집 1책 0.814 대 0.743(사용자 전달
수치. 아래 문턱 표는 같은 파일을 이 결정에서 다시 계산한 것이다).

### 채택한 것

**1. `llm/openrouter_decider.py::OpenRouterDecisionClient(JevClient)`.** 주소·모델·키 이름만 바꾼다(본문 `{model, state, questions}`,
응답 `{answers, usage{input_tokens, cost}}` — 감싸기 없음, cost는 게이트웨이 값이 정본). **`KEY_NAMES = ("OPENROUTER_API_KEY",)`** —
`JevClient.KEY_NAMES`는 `TYPESAFE_API_KEY`가 맨 앞이라 그대로 물려받으면 TypeSafe 키가 OpenRouter로 나간다(2026-09-21 401 사고의
거울상). 찾는 순서는 Jev와 같다: 환경변수 → 서고·프로젝트 `.env` → 개인 키 파일 `~/.claude/data/triage/.env`. Perplexity 직결
`DeciderClient`(D-134)를 쓰지 않은 이유: 측정이 OpenRouter 경유였고 주소·모델 id·키가 모두 다르다 — 잰 길로 부른다. 이미지는
측정하지 않은 길이라 보내기 전에 거부한다. 설정 ▸ 판정 모델에 《Perplexity decider (OpenRouter 경유)》 칸(`MANAGED_KEYS["openrouter"]`)을 더했다.

**2. 기본과 폴백.** 라우트(`composition._structure_jev`)는 OpenRouter 키가 있으면 decider를 주 판정자, Jev를 폴백으로 둔다.
`ask_structure_jev(..., fallback=)`는 **주 모델 호출이 실패한 그 호출만** 폴백에 다시 묻는다 — 다음 호출은 다시 주 모델부터다
(한 번의 429·5xx로 권 전체가 Jev로 넘어가지 않게). 실패는 `logger.warning`과 `meta.notes`에 남고, 폴백이 답했으면 `error`가
아니다. OpenRouter 키가 없으면 Jev가 주 판정자(폴백 없음), 둘 다 없으면 400(`needs_key: "openrouter"`).
meta에 `answered_by`(`업체:모델` → 호출 수)·`fallback_calls`·`fallback_lines`([쪽, 행] — 폴백이 답한 행)·`thresholds`(모델별 문턱)를,
후보에 `judge`(그 행을 판정한 모델)를 싣는다. `nouls`의 모양([쪽, 행, 확률])은 그대로 둔다 — `eval_boundary_judge --score`가
읽는다. 대신 문턱이 모델마다 달라 섞인 nouls를 한 문턱으로 다시 재면 틀린다는 것을 `fallback_lines`로 가린다.
사용량은 두 클라이언트를 합친 `usage`와 모델별 `usage_by`. 근거 표지(`jev:structure`·`toc:jev`)와 요청의 `engine: "jev"`는
**이름을 바꾸지 않았다** — 저장된 경계와 화면이 그 문자열을 읽는다. 뜻은 《판정 모델 길》이다.

**3. 문턱을 모델마다 — `structure_llm.JUDGE_THRESHOLDS`.** Jev의 0.85/0.5를 decider에 대면 accept 정밀이 천진담초 0.745·운양집
0.680으로 떨어진다(decider는 Jev보다 확률이 위로 몰린다). 같은 저장 파일에서 다시 골랐다(호출 0건 — `load_truth`·`score`를
`eval_boundary_judge`에서 그대로 가져와 계산. 정답 36·145자리, 《모르는 자리》 7·469행은 세지 않는다).
기준(사용자 지시): **accept 정밀은 Jev(0.85)보다 낮지 않게, reject로 잃는 정답은 Jev(0.5)보다 많지 않게.**

| | accept 정밀(천진·운양) | accept 맞음 | escalate 행수 | escalate 안 정답 | reject로 잃은 정답 |
|---|---|---|---|---|---|
| Jev 0.85 / 0.5 | 0.833 · 0.786 | 30 · 88 | 69 · 217 | 6 · 52 | 0 · 5 |
| **decider 0.95 / 0.35** | **0.923 · 0.797** | 24 · 102 | 131 · 424 | 12 · 38 | **0 · 5** |
| (decider 0.94 상한) | 0.824 · 0.792 | 28 · 114 | | | |
| (decider 0.38 하한) | | | | | 0 · 6 |

- 상한 0.95는 기준을 지키는 가장 낮은 값이다(0.94면 천진담초 0.824 < 0.833). 0.97이면 정밀 1.0·0.87이지만 accept가 16·69로 준다.
- 하한 0.35는 《Jev와 같이 5개 잃음》의 끝이다. 운양집 정답 중 decider 확률이 0.33·0.364인 자리가 있어 **여유가 얇다** — 0.3이면
  4개만 잃고 escalate가 153·500행으로 는다. 화면 부담을 줄이는 쪽을 골랐고, 책이 늘면 다시 잰다.
- 대가: escalate(체크 해제 후보)가 Jev의 약 2배다. 천진담초는 decider 확률이 낮은 정답이 없어(최저 0.81) reject 손실이 0이다.
- **폴백(Jev)이 답한 호출에는 Jev 문턱(0.85/0.5)을 그대로 댄다**(`judge_thresholds(client)` — 클라이언트의 `PROVIDER`로 고른다. 후속에서 《모델이 먼저》로 고쳤다 — OpenRouter 경유 Jev).

**4. 목차 대조(`toc.match_toc_entries_jev`)는 Jev에 남긴다 — decider로 잰 적이 없다.** 저장 측정은 《글이 시작하는 행》(starts)만
했다. 목차 대조의 문턱은 `derive_toc_threshold`가 Jev 확률의 《자기 검증이 깨지는 직전》으로 뽑는 것이라 모델을 바꾸면 그 절벽
모양부터 다시 봐야 한다. 이 결정 당시에는 Jev 키가 없으면 목차 대조는 건너뛰고 `toc.skipped`로 알렸다(본문 판정은 decider로 돈다).
**후속(아래)으로 바뀜**: OpenRouter 키만 있어도 목차 대조는 OpenRouter 경유 Jev로 돈다. `toc.skipped`는 TypeSafe 키도 OpenRouter 키도
없을 때만 남는데, 그때는 본문 판정도 키가 없어 400이므로 실제로는 거의 오지 않는다.

### 하지 않은 것

- 실제 호출로 다시 재지 않았다(저장 파일만). 문턱 표는 두 책뿐이고, 운양집 정답 CSV에는 《모름》 행이 많아 정밀이 낮게 나온다(D-129).
- OpenRouter 단가는 재지 않았다 — `usage.cost`가 오면 그 값을, 없으면 Perplexity 직결 단가 $0.04/M로 어림한다.
- 기존 Jev 클라이언트의 `KEY_NAMES`에 `OPENROUTER_API_KEY`가 세 번째로 들어 있는 것(Jev 쪽에서 남의 키를 빌릴 수 있는 길)은
  이 결정의 범위 밖이라 그대로 두었다. **→ 후속(2026-10-05)에서 고침** — 아래 《후속》.

| 지키는 시험 (`tests/test_openrouter_decider.py`, 네트워크 없음) | |
|---|---|
| TypeSafe 키만 있으면 OpenRouter는 《키 없음》, 둘 다 있어도 헤더에는 OpenRouter 키만 | `test_typesafe_key_is_never_sent_to_openrouter` · `test_openrouter_key_comes_from_the_personal_file_and_only_it_is_sent` |
| 기본 주소·모델·본문 모양·cost | `test_default_endpoint_and_model_are_the_measured_ones` |
| 실패한 호출만 Jev로, 누가 답했는지·Jev 문턱 / 폴백 없으면 오류 / 호출마다 다시 주 모델부터 | `test_failed_call_falls_back_to_jev_and_records_who_answered` · `test_without_fallback_a_failed_call_stays_an_error` · `test_fallback_is_per_call_not_sticky` |
| 모델별 문턱(0.95/0.35 대 0.85/0.5) | `test_thresholds_follow_the_model_that_answered` |
| 라우트: 기본 decider / 실패 시 Jev / 키 없으면 Jev / dry-run이 판정자를 알림 | `test_route_defaults_to_the_decider` · `test_route_falls_back_to_jev_when_the_decider_fails` · `test_route_uses_jev_when_there_is_no_openrouter_key` · `test_dry_run_names_the_judge` |

라우트를 부르는 기존 시험(`test_structure_llm.py`·`test_structure_jev.py`)은 OpenRouter 클라이언트를 키 없는 가짜로 바꿨다 —
이 PC는 개인 키 파일에 실제 OpenRouter 키가 있어 막지 않으면 시험이 실제로 부른다.

### 후속(2026-10-05) — 어떤 키도 남의 주소로 나가지 않는다: OpenRouter 키만 있으면 Jev도 OpenRouter 경유로

**결함.** `llm/jev.py`의 `KEY_NAMES = ("TYPESAFE_API_KEY", "JEV_API_KEY", "OPENROUTER_API_KEY")`. OpenRouter 키만 있는 사람은
`JevClient.has_key`가 참이 되어 ① 편성 목차 대조 ② decider가 실패한 호출의 폴백이 **OpenRouter 키를
`https://api.typesafe.ai/v1/systemone`으로** 보냈다(401). ③ 설정 《판정 모델》의 TypeSafe 칸도 《키 있음》으로 보였고
「연결 확인」이 같은 키를 TypeSafe로 보냈다. 위 《하지 않은 것》이 범위 밖으로 남긴 자리다.

**사용자 결정(2026-10-05).** OpenRouter 키만 있으면 Jev를 OpenRouter 경유로 부른다 — 주소 `https://openrouter.ai/api/alpha/decisions`,
모델 `~typesafe/jev-latest`. llm_pipeline 정본(`llm_runtime/jev_decisions.py` `PROVIDERS["openrouter"]`)이 이미 쓰는 길이고 계약
(본문 `{model, state, questions}`·응답 `{answers, usage}`·키 `OPENROUTER_API_KEY` 하나·`usage.cost` 정본)을 그대로 맞췄다.

**바꾼 것.**

1. `JevClient.KEY_NAMES = ("TYPESAFE_API_KEY", "JEV_API_KEY")` — TypeSafe 키는 TypeSafe로만, OpenRouter 키는 OpenRouter로만.
2. `openrouter_decider.OpenRouterJevClient(OpenRouterDecisionClient)` — 모델만 `~typesafe/jev-latest`, 단가 어림 $0.042/M(Jev와 같다,
   `usage.cost`가 오면 그 값), 텍스트 전용(이미지는 보내기 전에 거부), `JUDGE_FAMILY = "jev"`.
3. `jev.make_jev_client(library_root, max_calls, …)` — TypeSafe 키가 있으면 직결 `JevClient`, 없고 OpenRouter 키가 있으면
   `OpenRouterJevClient`, 둘 다 없으면 키 없는 `JevClient`. 둘 다 있으면 직결이 먼저다(측정한 기본 길이고, OpenRouter 크레딧을 본문
   decider 몫으로 남긴다). 클래스는 부를 때 모듈에서 찾는다(시험이 가짜로 바꿔 끼운다).
4. **`JevClient(`를 만들던 곳(src 전수, scripts·tests 제외)** — `app/routers/composition.py::_structure_jev`(목차 대조·폴백) →
   `make_jev_client`로 바꿨다. `app/routers/library.py::api_decision_models`의 TypeSafe 칸은 **의도적으로 직결 `JevClient` 그대로** —
   그 칸은 《TypeSafe 키가 있는가·TypeSafe 주소로 되는가》를 묻는 자리라 경유 클라이언트로 바꾸면 3번 결함이 거꾸로 돌아온다.
   그 밖에 src에서 `JevClient`를 직접 만드는 곳은 없다(`decider.py`·`clef_cf.py`·`openrouter_decider.py`는 물려받기만).
   `scripts/eval_boundary_judge.py`의 `JevClient(...)` 셋은 범위 밖이라 그대로 — KEY_NAMES가 바뀌어 이제 TypeSafe 키 없이는
   《키 없음》으로 멈춘다(전처럼 OpenRouter 키를 TypeSafe로 보내지 않는다).
5. **문턱은 모델의 것** — `structure_llm.judge_thresholds`가 업체(`PROVIDER`)보다 먼저 `JUDGE_FAMILY == "jev"`나 모델 이름
   `~typesafe/…`를 본다. OpenRouter 경유 Jev는 PROVIDER가 decider와 같은 《openrouter》라 업체로만 가르면 decider 문턱(0.95/0.35)을
   받는다. 목차 대조의 `derive_toc_threshold`는 같은 Jev 확률이라 그대로.
6. 표지 — 판정 표지는 `openrouter:~typesafe/jev-latest`(answered_by·thresholds·usage_by·후보 `judge`). 목차 후보에도 `judge`를,
   `toc.judge`·dry-run `toc_judge`를 더했다. 화면 `_judgeName`은 `openrouter:~typesafe/`를 decider보다 먼저 가려
   《TypeSafe Jev (OpenRouter 경유)》로 읽고, 결과 줄·크기 안내가 목차 대조를 맡은 Jev를 괄호로 밝힌다.
7. 설정 《판정 모델》 — TypeSafe 칸 has_key는 TypeSafe 키만. 응답에 `jev_via: "typesafe" | "openrouter" | None`(편성 라우트와 같은
   조건을 한 곳에서), OpenRouter로 부를 때는 TypeSafe 칸 안내(role) 끝에 《지금은 TypeSafe 키가 없어 OpenRouter 키로 Jev를 부릅니다》.
   「연결 확인」은 has_key가 거짓인 칸을 부르지 않으므로 OpenRouter 키가 TypeSafe 주소로 나갈 길이 없다.
8. 400 안내(《키는 제 주소로만 갑니다 …》)와 `toc.skipped`(《직결 또는 OpenRouter 경유 … 둘 다 없어》)를 새 동작에 맞췄다.
   OpenRouter 키 하나로 decider와 폴백 Jev가 둘 다 OpenRouter로 가는 것은 괜찮다(모델이 다르다 — 사용자 결정 4항).

**시험** — `tests/test_jev_via_openrouter.py` 21건(네트워크 없음). 실제 키 차단은 `test_clef_availability.py`와 같다(환경변수·
Windows 사용자 환경변수·개인 키 파일·프로젝트 .env를 막고 서고 .env만). 더해 **모든 판정 클라이언트의 기본 opener를 가짜로**
(`JevClient.__init__.__kwdefaults__["opener"]`) 끼워 실제로 나간 요청의 URL과 Bearer 키를 잡는다 — 막지 못한 길이 있어도 밖으로
나가지 않는다.

| 키 | 본문 판정 | 폴백 | 목차 대조 Jev | 설정 TypeSafe has_key · jev_via |
|---|---|---|---|---|
| 없음 | 400(요청 0건) | — | — | 거짓 · None |
| TypeSafe만 | `JevClient` → typesafe 주소·TS 키 | 없음 | `JevClient` → typesafe·TS 키 | 참 · typesafe |
| OpenRouter만 | decider → openrouter·OR 키 | `OpenRouterJevClient` | `OpenRouterJevClient` → openrouter·OR 키, **typesafe 주소 0건** | 거짓 · openrouter |
| 둘 다 | decider → openrouter·OR 키 | `JevClient`(직결) | `JevClient` → typesafe·TS 키 | 참 · typesafe |

모든 경우에 《typesafe 주소에는 TS 키만, openrouter 주소에는 OR 키만》을 요청마다 단언한다(`Wire.assert_keys_stay_home`).
OpenRouter만 + decider 402 → OpenRouter 경유 Jev가 대신 답하고 0.9가 **accept**(Jev 문턱, decider 문턱이면 escalate)
(`test_decider_failure_falls_back_to_openrouter_jev_with_jev_thresholds`). 「연결 확인」(check=true)도 같은 단언.
**고치기 전으로 되돌리면**(KEY_NAMES에 OPENROUTER 복귀 + composition·library·structure_llm·화면을 HEAD로, 새 클래스·함수만 남김)
21건 중 13건이 실패한다. 기존 시험 `test_structure_llm.py::test_route_jev_says_so_when_there_is_no_key`는 OpenRouter 경유 Jev도
키 없는 가짜로 막도록 한 줄 더했다(안 막으면 이 PC의 개인 키 파일로 실제 호출이 나간다).

**실제 호출 1회(사용자 승인, 2026-10-05).** 이 PC의 OPENROUTER_API_KEY(개인 키 파일)로 `OpenRouterJevClient`에 질문 하나(noul,
《이 글은 인사말인가?》 / state 《안녕하세요.》): HTTP 200, 응답 모델 `typesafe/jev-1.13-20260917`, usage `input_tokens 281 ·
output_tokens 20 · cost $0.0000118`, 답 `{"noul": 0.98}`(확률 하나, System One 모양 그대로). 입력은 수십 자였지만 청구 토큰은
281이다 — 게이트웨이·모델 쪽 고정 몫이 있다는 뜻이고(추정), 사전 어림 《$0.00001 미만》을 조금 넘었다.

### 후속(2026-10-06) — Codex 리뷰 반영: 4건 수용·1건 거절

Codex 리뷰가 남긴 실패 시험 5건(`tests/test_codex_review_judge.py`, 키·소켓·레지스트리·개인 키 파일 차단 fixture)을 판정했다.

**수용 4건.**
1. (Minor) **주소 재정의가 다른 판정 업체를 가리키면 키를 싣지 않는다.** `JEV_BASE_URL=https://openrouter.ai/…`이면 TypeSafe 키가
   OpenRouter로 나갔다. `jev.VENDOR_HOSTS`(typesafe.ai·openrouter.ai·perplexity.ai·api.cloudflare.com)로 주소의 업체를 가려, 클래스의
   PROVIDER와 다르면 `ask`가 보내기 전에 `url_points_to_other_vendor`(detail에 어느 변수가 어디를 가리키는지)로 거부한다. 규칙은
   `JevClient.__init__` 한 곳이라 하위 클래스 다섯(OpenRouter decider·OpenRouter Jev·OpenRouter clef·Decider·Cloudflare clef)이 제
   `URL_ENV`로 같은 규칙을 받는다. 같은 업체 주소와 모르는 호스트(자체 게이트웨이, `gateway.ai.cloudflare.com`)는 그대로 허용한다 —
   llm_pipeline 정본의 《JEV_BASE_URL 은 직결 공급자에만 듣는다》와 같은 방침. 생성은 막지 않는다(키 유무 조회가 깨지지 않게).
2. **보내기 전 로컬 거절은 상한을 쓰지 않는다.** clef 본문 13MiB 초과처럼 `_body`에서 거절된 묻기도 `asks_made`를 올려, 상한 1회
   클라이언트는 다음 정상 요청을 못 보냈다. 이제 `_send`가 본문을 다 만든 뒤 **실제로 보내기 직전에** 센다(413 축소 재전송은 여전히
   묻기 하나).
3. **`gate(n)`은 남은 예산과 견준다**(상한 − 이미 쓴 묻기). 호출부(`composition._structure_jev`·`eval_boundary_judge.py`·
   `eval_clef_survey.py`)는 모두 새 클라이언트에서 부르므로 동작이 같다.
4. **비용 모름을 0달러로 보이지 않는다.** 서버의 `decider_usage`(와 `by_provider[]`)에는 이미 `uncosted_calls`가 실려 있었으나
   화면(`work-order.js::_woUsageText`)이 읽지 않아 usage 없는 유료 응답이 《유료 청구 $0》으로 보였다. 이제 《유료 청구 모름(비용 모름
   N회)》 또는 《$X 이상(비용 모름 N회 포함)》으로 말한다(Cloudflare 명목값도 같다).

**거절 1건** — 《쪽별 decider 확률이 화면에 안 보인다》. 확률을 `per_page[].decider`에 싣는 것은 측정·검토용이고(`llm_ocr.py`
《확률을 실어 둔다 — … 측정·검토용》, D-134), 화면은 문턱으로 접은 종류만 보이는 것이 설계다. 시험은 《확률이 상태(row.decider)에
그대로 남는다》를 고정하도록 바꿨다(`test_scan_keeps_judge_probabilities_in_state`).

| 지키는 시험 (`tests/test_codex_review_judge.py` 11건 — 소스만 되돌리면 10 실패, headless 14/14) | |
|---|---|
| 다른 업체 주소로 키를 보내지 않는다 — Jev / 하위 클래스 6종(같은 업체·게이트웨이는 허용) | `test_vendor_url_override_must_not_receive_typesafe_key` · `test_every_judge_url_env_refuses_other_vendor` |
| 로컬 거절은 상한을 쓰지 않는다 / 게이트는 남은 예산 | `test_local_body_rejection_does_not_spend_ask_cap` · `test_gate_checks_remaining_budget` |
| 비용 모름 ≠ $0 | `test_screen_distinguishes_missing_cost_from_zero` |
| 확률은 상태에 보존(화면 표시 없음이 설계) | `test_scan_keeps_judge_probabilities_in_state` |

### 후속(2026-10-06) — 키가 없으면 미리 보기가 먼저 말한다

설치 검증(키 없는 PC)에서 《판정 모델로 고르기》 미리 보기가 《13행 · 질문 13개 · 호출 1번 · 약 $0.000069 · TypeSafe Jev》로만 말했고,
누르면 400(《판정 모델 키를 찾지 못했습니다》)이었다. dry_run 응답에 `has_key`(본문 판정자 키 유무)와, 없으면 실제 실행의 400과 같은
`needs_key: "openrouter"`를 싣고, 화면(`_updateLlmJudgeNote`)이 크기 뒤에 《키 없음: 설정 → 《판정 모델》에서 OpenRouter 키(또는
TypeSafe 키)를 넣어야 돕니다》를 붙인다. 시험 `tests/test_no_key_notices.py`의 `test_a_*` 4건(되돌리면 3 실패).

### 후속(2026-10-06) — 직결이 거절되면 묻는 도중에 OpenRouter로 넘어간다

TypeSafe 크레딧이 바닥나 직결이 402(`billing_error`)를 돌려주었다. `make_jev_client`는 **시작할 때 키로만** 고르므로,
두 키를 다 넣은 사람의 목차 대조와 decider 폴백 Jev가 같은 모델이 OpenRouter에 있는데도 전부 실패했다. 사용자 지시(같은 날,
yoon 정렬에서): 《typesafe jev 안 되면 바로 openrouter로 폴백》.

- `JevClient`(`PROVIDER == "typesafe"`, 기본 주소)가 HTTP로 거절되면 그 자리에서 `OpenRouterJevClient`를 만들어 **같은 묻기**를
  다시 보내고, 그 뒤 묻기는 그 클라이언트로만 보낸다(묻기마다 402를 다시 받지 않게). 429·529 백오프는 종전대로 먼저 돈다.
- 고르는 규칙(위 후속 《어떤 키도 남의 주소로》)은 그대로다 — 넘어가는 클라이언트는 OPENROUTER_API_KEY만 OpenRouter 주소로 보낸다.
  OpenRouter 키가 없으면 종전처럼 실패한다. `JEV_BASE_URL`로 자체 게이트웨이를 가리켰거나 `fallback=False`면 넘어가지 않는다.
  OpenRouter decider·Jev 자신이 거절되면 더 잇지 않는다.
- **상한은 하나다** — 거절된 묻기는 청구되지 않았으므로 `asks_made`에 두 번 세지 않고, OpenRouter 쪽이 새 예산을 갖지 않게 묻기 수를
  맞춰 넘긴다. `usage()`는 둘을 합치고 `via_openrouter`(0·1)를 싣는다.
- 《누가 답했나》(`judge_label`)가 읽는 `PROVIDER`·`model`은 넘어간 뒤 `openrouter`·`~typesafe/jev-latest`가 된다. 문턱은 Jev의
  것 그대로(`JUDGE_FAMILY = "jev"`).

같은 날 llm_pipeline 정본(`llm_runtime/jev_decisions.py`·`bookmark_pipeline/jev_triage.py`)과 dansa-research `jev_client.py`에도
같은 규칙을 넣었다. 시험 `tests/test_jev_via_openrouter.py` ④ 4건.

## D-137: 애매한 후보 2차 판정은 《붙여 넣기》 길로 — 앱은 외부 모델을 부르지 않는다 (2026-10-05)

**배경.** 사용자 결정(2026-10-05). 본문 판정(D-129·D-136)의 escalate 대역은 체크 해제로 서서 사람이 하나씩 고른다.
decider 문턱(0.95/0.35)에서 그 수는 천진담초 131행·운양집 1책 424행이다(D-136 표). 사람이 볼 목록을 줄이는 2차 판정이 필요했다.

**측정(2026-10-05, 사용자 세션).** 같은 지시문(아래 1)으로 Claude에게 후보와 앞뒤 문맥을 주고 물었다:
참 시작 50 중 **48을 지키며** 사람이 볼 목록을 **555 → 74**(87% 감소)로 줄였다. 같은 재현(참 시작 유지 수)을 decider 확률만으로
자르면 **133**이 남는다. 이것은 Claude의 상한 측정이다 — 다른 채팅 LLM으로는 재지 않았다. Ollama `glm`·`kimi`는 사고(thinking)를 켜면
너무 느려 **끝까지 재지 못했다**(값 없음).

### 채택한 것

**1. 앱은 이 기능에서 외부 모델을 부르지 않는다.** 내보내기(`core/escalate_review.export_chunks`)는 《지시문 + 후보 JSON 줄
`{id, before ≤4행, text, after ≤2행}`》인 글 덩어리를 ≤100개씩 만들 뿐이다(화면은 클립보드에 복사, 단추에 《1/3》). 이유:
- 다른 사용자는 각자 쓰는 채팅 LLM(Claude·ChatGPT·Gemini…)에 복사·붙여 넣기로 쓴다 — 키·모델·비용·게이트를 하나 더 들이지 않는다.
- 이 PC는 Claude Code/Desktop 세션이 같은 일을 한다(`scripts/escalate_review.py`, CLAUDE.md 《Claude 세션에서》). 측정이 Claude였다.
- 외부 모델은 사용자가 그 실행에 이름을 댈 때만, 그 한 번만 쓴다 — 기본값이 아니다.

지시문은 측정한 것을 사람에게 보이는 부분만 한국어로 옮겼다: 새 글(기사·시·일기의 한 날·산문 한 편)이 text 행에서 **시작**하는가,
《yes》는 그 행이 새 글의 첫 행(표제·제목)일 때만, 《no》는 이어지는 본문·글 안의 행·되풀이 머리글·글 안의 주석, 문맥 행을 쓸 것,
책 종류 힌트(일기: 날짜로 시작하는 표제 행, 문집: 제목 행 — 모르면 둘 다), 답은 JSON만 `{"answers":[{"id","start":"yes"|"no","conf"}]}`로
모든 id에. **JSON 계약의 키·값은 영어 그대로** — 어느 모델이 답해도 한 파서로 읽어야 한다. **확률은 싣지 않는다** — 판정 모델의
숫자를 보이면 그것에 기대어 답한다.

**2. 들이기는 대조만 한다 — 모델이 행을 더할 수 없다.** `parse_answers`가 울타리·설명 문장을 건너뛰고 답 객체를 모두 찾는다(덩어리 여럿의
답을 이어 붙여도 읽힌다; 못 찾으면 공통 파서 `parse_llm_items`로 잘린 답을 건진다). 후보에 없는 id는 **거부**, 빠진 id는 **누락**
(답이 닿은 덩어리 안에서만 센다 — 1/3만 붙였을 때 2/3·3/3을 누락으로 세면 《모델이 200개를 빠뜨렸다》로 읽힌다), start가 yes/no가
아니거나 id가 없는 항목은 **모양 틀림**으로 건너뛴다. 되풀이는 먼저 온 답을 쓴다.

**3. 결과는 체크 제안뿐이다.** 《예》 → 체크(대역은 escalate 그대로, 《2차: 예》), 《아니오》 → 체크 해제 + 《2차: 아니오》(「2차 아니오 N개
숨기기」로 가림). 애매한 후보에만 얹는다 — 확신 후보·규칙 후보의 체크는 바꾸지 않는다. **경계 저장은 지금처럼 「적용」뿐**이다
(D-125·D-129의 《판정자가 없는 작업은 제안만》).

**4. 메모는 서고 루트에 — 문헌 저장소 밖.** `<서고>/.escalate_review/<문헌>/<권>.json`에 후보 목록과 들인 판정을 둔다. 서버 없이 도는 CLI가
《화면이 방금 세운 애매한 후보》를 알 길이 이것뿐이라서다. 판정 실행(`composition._remember_escalate`)과 화면 내보내기가 적고, CLI와
화면 「저장된 판정 불러오기」(`GET segmentation/escalate`)가 읽는다. 문헌 폴더에 두지 않은 이유: 다음 교정 커밋의 `git add -A`가 이
메모를 끌고 들어간다. 확정본이 바뀌어 행 글자가 달라진 자리의 옛 판정은 버린다(다른 글에 대한 답이다). 라우트 셋이 늘었다(편성 17 → 20,
전체 234).

### 하지 않은 것

- 앱 안에서 2차 판정 모델을 부르는 길(OpenRouter·Ollama 등). 비용·게이트·키가 또 늘고, 측정된 것은 Claude뿐이다.
- 2차 판정의 conf로 자르기 — 숫자는 기록·표시만 한다(D-129와 같은 태도).
- 목차 대조의 escalate도 같은 목록에 섞여 나간다(질문이 같다 — 《이 행에서 새 글이 시작하는가》). 따로 재지는 않았다.

| 지키는 시험 (`tests/test_escalate_review.py`, 네트워크 없음) | |
|---|---|
| 문맥 앞 4·뒤 2행(빈 행 건너뜀, 쪽 넘김), 확률 칸 없음 | `test_items_carry_context_but_never_probabilities` |
| ≤100개 덩어리·《1/3》 표지·JSON 계약·책 종류 힌트 | `test_export_splits_into_chunks_of_at_most_100_and_states_the_contract` |
| 울타리·설명 섞인 답, 없는 id 거부, 모양 틀림, 되풀이, conf 범위 | `test_import_reads_fenced_json_with_prose_and_validates_ids` |
| 누락은 답이 닿은 덩어리 안에서만, 덩어리 답 이어 붙이기 | `test_missing_counts_only_the_chunks_the_answer_touched` |
| 라우트 왕복이 경계 파일을 바꾸지 않음, 메모는 문헌 밖 | `test_route_round_trip_suggests_only_and_saves_no_boundary` · `test_import_without_candidates_explains_what_to_do` |
| 판정 실행이 escalate를 메모에 적음 | `test_judge_run_remembers_escalate_candidates` |
| CLI 내보내기 → 판정 → 들이기 → 화면 불러오기 | `test_cli_round_trip` |

### 후속(2026-10-05) — 판정 들이기를 단단하게 (9173673)

**결함.** 들이기는 붙여 넣은 글을 믿었다. 지시문의 예시 id가 실제 후보와 겹칠 수 있었고, 내보낸 글을 그대로 다시 붙이면 예시
답이 판정으로 들어갔다. 다른 권의 답을 붙여도 id 모양이 같으면 받았다. 깊게 중첩된 글은 파서를 `RecursionError`로 죽였고 길이
상한이 없었다. `--doc`·`--part`에 `..`을 주면 서고 밖에 메모를 썼다. 화면 목록을 좁혀 내보내면 목록 밖의 들인 판정이 지워졌고,
결과 줄은 《상위 N》에 가려 체크되지 않은 후보까지 체크로 셌다.

**바꾼 것.**

1. 지시문 예시 id는 **쪽 0(`p0-L0`)** — 후보가 될 수 없다. **내보낸 글을 그대로 붙이면**(머리 《[애매한 후보 2차 판정 —》) 거부한다.
2. 묶음 머리에 **문헌·권 표지 `esc-xxxxxx-N`**(문헌·권의 짧은 지문 + 묶음 번호)을 싣고, 다른 문헌·권의 표지가 붙은 답은 거부한다.
   표지 없는 답은 받되 거부가 절반을 넘으면 경고한다.
3. 깊은 중첩의 `RecursionError`를 잡고 **길이 상한 2,000,000자** — 라우트는 500이 아니라 400으로 답한다.
4. **경로 이탈 거부** — 문헌·권 id는 폴더 이름 하나만(`check_path_id`), CLI와 라우트 모두. 거부할 때 서고 밖에 아무것도 쓰지 않는다.
5. **목록 밖 판정 보존** — 좁힌 목록으로 내보내도 확정본의 행·글이 같은 들인 판정은 지우지 않는다(글이 바뀐 자리만 버린다).
   화면에는 지금 후보의 것만 준다(`current_verdicts`). 같은 id에 다시 답하면 《다시 판정 N》(뒤집힌 수 포함)으로 알린다.
6. **결과 줄 체크 수** — 실제로 체크된 수와 《상위 N》에 가려 체크되지 않은 수를 따로 센다.

| 지키는 시험 (`tests/test_escalate_review_hardening.py` 20건 — HEAD 소스로 되돌리면 20 실패, headless 12/12) | |
|---|---|
| 예시 id `p0-L0` / 내보낸 글·지시문 되울림 거부(라우트 400) | `test_example_id_in_instructions_can_never_be_a_candidate` · `test_pasting_the_exported_chunk_back_is_refused` · `test_answer_that_echoes_instructions_is_refused` · `test_route_refuses_self_paste_with_400` |
| 문헌·권 표지 / 다른 권 거부 / 표지 없음 경고 | `test_chunks_carry_a_short_batch_tag_and_the_doc_and_part` · `test_answer_with_another_volumes_tag_is_refused` · `test_untagged_answer_is_accepted_but_warns_when_most_ids_are_rejected` |
| 깊은 중첩·거대 붙여 넣기 | `test_deeply_nested_paste_does_not_crash_the_parser` · `test_route_answers_400_not_500_for_deep_or_huge_paste` |
| 경로 이탈 거부(저장 경로·CLI·라우트) | `test_store_path_refuses_ids_that_leave_the_library` · `test_cli_refuses_parent_doc_and_writes_nothing_outside` · `test_routes_refuse_parent_part_id` |
| 목록 밖 판정 보존 / 다시 판정 수 / 지금 후보의 판정만 | `test_export_with_a_narrower_list_keeps_verdicts_outside_it` · `test_reanswering_the_same_id_is_reported_as_rejudged` · `test_get_route_returns_only_current_candidates_verdicts` |
| 결과 줄 체크 수 | 화면 — headless로 확인(9173673) |

## D-138: NDL古典籍OCR 출력의 신자체는 엔진 인공물 — 1:1 확정 글자만 정자로 되돌린다 (2026-10-07)

**맥락**: NDL古典籍OCR Full(`ndlkotenocr-full`)로 『속음청사』 한 쪽을 돌리자 원본의 정자(學·傳·歲)가
신자체(学·伝·歳)로 나왔다. 일본 번각(翻刻) 관례로 학습한 엔진이라 **원본에 찍힌 글자가 아니라 엔진이
만든 형태**다. 같은 쪽을 기존 교정본과 글자 순서 무관 대조하면 재현율 0.441·정밀도 0.539였고, 차이의
일부가 이 신자체였다. 사용자 결정(2026-10-07): 《엔진 출력 단계, 1:1만》.

**D-080과의 관계**: D-080 결정 1은 《어떤 층의 사전으로도 L2·L4 본문을 재작성하지 않는다. 신자체·간체를
정자로 일괄 치환하는 기능은 만들지 않는다》다. 그 결정이 막으려던 것은 **원본에 찍힌 글자**를 사전으로
바꿔 과교정하는 일(원본 台 → 臺)이다. 이 결정은 그 범위를 좁힌다 — **엔진이 체계적으로 만드는 인공물은
그 엔진의 출력에서만** 되돌린다. 다른 엔진 출력과 L4 본문에는 D-080이 그대로다.

**결정**
1. 적용 대상은 `ndlkotenocr`·`ndlkotenocr-full` 두 엔진의 출력뿐(`src/ocr/script_normalize.py` `ENGINES`).
2. **1:1로 확정되는 글자만 바꾼다.** 표는 OpenCC `JPShinjitaiCharacters.txt`(Apache-2.0, 커밋 `6aa8c54`)에서
   `scripts/build_shinjitai_table.py`가 만든 `resources/jp_shinjitai_seiji.json`. 바꾸는 조건: 후보가 자기 자신을
   뺀 정자 하나뿐 · 자기 자신이 후보에 없음 · 신자체 글자가 Big5 상용자(1단계)가 아님. 293자 변환, 110자 보류.
   보류 예: 弁(辨·辯·瓣 — 후보 여럿), 内(内·內 — 자기 자신도 후보), 欠·余·芸·台(한문의 상용자 — 원본이
   그 글자일 수 있다). Big5 1단계 판정은 《정자 문헌에서 독립 글자로 흔히 쓰이는가》의 가장 싼 근사다.
3. **기록하고 되돌릴 수 있게 한다.** 바꾼 자리(줄·글자 위치·원래 글자)와 보류 자리를 블록 ID별로 L2
   `ocr_config.script_normalize`에 쌓는다. 글자 객체(OcrCharacter)는 스키마가 추가 필드를 받지 않아서이고,
   `ocr_config`는 추가 필드를 허용하므로 **스키마·저장 형식 변경이 없다**(기존 서고 그대로 열림).
   `script_normalize.revert_block`이 기록으로 원래 출력을 되살린다. 블록 일부만 다시 인식해 합칠 때는 다시
   인식하지 않은 블록의 기록을 이어받는다.
4. 적용 지점은 `OcrPipeline._save_ocr_result` 한 곳(페이지 단위·블록별 경로가 모두 지남)과
   `recognize_block`(교정 패스 — L2에 바로 저장하지 않아 기록은 남기지 않는다).

**실측** (2026-10-07, RTX 3070 Ti, `.venv-gpu`, 『속음청사』 1책 3쪽, 기존 교정본과 글자 순서 무관 대조):

| 쪽 | 바꿈 | 보류 | 재현율 전→후 | 정밀도 전→후 |
|---|---|---|---|---|
| p0034 | 29 | 8 | 0.441→0.483 | 0.539→0.591 |
| p0010 | 13 | 2 | 0.644→0.686 | 0.618→0.658 |
| p0020 | 12 | 0 | 0.523→0.560 | 0.543→0.581 |

바뀐 글자는 모두 교정본 쪽 형태와 같은 방향이었다. 보류에 **為**가 자주 나온다 — 為는 대만 상용자라 보류지만
이 교정본은 爲를 쓴다. 한국 고문헌의 為→爲는 D-080 결정 3(문헌 단위 승인)으로 넘기는 것이 맞고, 그 연결은
아직 없다(보류 표시만 남는다). 재현율·정밀도가 0.5 안팎인 나머지 차이는 읽기 순서·교정본 범위(본문만인지)·
오인식이 섞인 값이라 엔진 정확도로 읽지 않는다 — 정확도는 `scripts/eval_cer.py`로 따로 잰다.

**지키는 시험**: `tests/test_script_normalize.py` 7건 — 표 판정 규칙(1:1만·보류 6자), 블록 변환과 되돌리기 왕복,
대상 엔진 한정, L2 저장 시 기록·스키마 통과, 다른 엔진 무변경, 일부 재인식 시 기록 이어받기.

**후속 — 보류 글자를 문헌 승인으로 잇는다 (같은 날, 사용자 요청)**: 보류 목록의 **為**는 대만 상용자라 일괄로는
못 바꾸지만 한국 고문헌은 爲를 쓴다. 이것은 문헌마다 다른 판단이므로 D-080 결정 3의 문헌 승인
(`documents/{doc_id}/variant_approvals.json`)에 잇는다.
- OCR 할 때: `_save_ocr_result`가 그 문헌의 승인 쌍을 읽어, 보류 글자의 후보 가운데 승인된 것이 **딱 하나**면
  바꾼다. 기록은 `changed` 항목 끝에 `"approved"` 표지를 붙여 일반 변환과 가른다. 둘 이상이 승인돼 있으면 보류로 둔다.
- 이미 OCR 한 쪽: 승인은 대개 OCR 뒤에 한다. `scripts/apply_script_approvals.py --library … --doc …`가 저장된 L2의
  보류 자리만 승인 쌍에 맞춰 바꾼다 — 기본은 미리보기, `--apply`일 때만 쪽마다 `page_backup` 백업 후 쓴다.
  그 자리의 글자가 기록과 다르면(사람이 이미 고쳤다) 건너뛴다. **L4(교정 텍스트)는 건드리지 않는다**(결정 1).
- 교정 패스(`recognize_block`)는 문헌 id를 받지 않아 승인 변환을 하지 않는다(1:1 변환만).
- 시험 3건 추가(승인 문헌에서만 변환·되돌리기, 파이프라인의 승인 읽기, 기존 L2 반영의 미리보기 무쓰기·사람 수정 자리
  건너뛰기·백업). 합계 10건.

## D-139: 편성 본문 경계 판정을 다시 Jev 주로 — Perplexity decider v1.1은 폴백 (2026-10-11)

> **→ D-142(2026-10-17)에서 바뀜**: 《주·폴백》 구도는 기본값으로 남고(텍스트 jev-1.14·폴백 decider v1.2), TypeSafe 직결과 《직결 → OpenRouter 경유》 선택은 없어졌다. 모델은 설정에서 고른다.

**배경.** D-136이 본문 판정의 주로 둔 `perplexity/pplx-decider-v1-27b`의 OpenRouter 엔드포인트가 사라졌다(호출 시 404
《No endpoints found》). 10/8에 올라온 v1.1(`pplx-decider-v1.1-27b`)을 같은 정답으로 다시 쟀다(head-repo
`docs/clef-vs-jev-20261003/README.md` 《재측정 (2026-10-11)》, 재채점 `scripts/ctb_band_select.py`·`ctb_hi_thresholds.py`, 호출 0건).

- decider는 **질문마다 state를 다시 과금한다**(같은 3,000자 state에 질문 10개면 ≈10배). ctb는 요청 하나에 질문 약 80개를
  묶으므로 책 1권에 Jev 0.56M 토큰($0.024) 대 decider 9.37M 토큰(v1 $0.39 → v1.1 $0.19).
- v1.1은 확률이 위로 쏠려 D-136의 0.95/0.35로는 헛것이 는다(천진담초 accept 정밀 0.766). D-136과 같은 기준
  (《accept 정밀은 Jev(0.85)보다 낮지 않게, reject로 잃는 정답은 Jev(0.5)보다 많지 않게》)으로 다시 고르면 **0.997/0.69**
  — 같은 계산이 폐기된 v1에서 0.95/0.36을 재현한다. 0.997은 경계값이다(0.996이면 천진담초 정밀이 Jev 아래).

| 대역 | accept 정밀 천진 / 운양 | 잃은 정답 | 넘기는 행 | 책당 |
|---|---|---|---|---|
| Jev 0.85/0.5 | 0.917 / 0.786 | 0 / 5 | 73 / 326 | $0.024 |
| v1 0.95/0.36 (폐기) | 0.962 / 0.797 | 0 / 5 | 131 / 563 | $0.39 |
| v1.1 0.997/0.69 | 0.957 / 0.838 | 0 / 4 | 58 / 506 | $0.19 |

이 표의 Jev 줄(천진 정밀 0.917, 넘기는 행 73·326)은 D-136 표(0.833, escalate 69·217)와 다르다. 정답 CSV가
그사이 바뀌었고(천진담초 36→39자리, head-repo README 《재측정》 절) 이 표는 바뀐 정답으로 다시 채점한 것이다.
운양집 《넘기는 행》이 D-136의 escalate 행수보다 큰 까닭(《모르는 자리》를 세는지 등)은 근거 문서에 적혀 있지 않아
**확인하지 못했다.** 그러니 값은 **같은 표 안에서만** 견준다 — D-129·D-136·D-139 표끼리 숫자를 맞대지 않는다.

**결정(사용자, 2026-10-11).** 비용 대비 차이가 미미하므로 싼 쪽을 주로 둔다 — **본문·목차 모두 Jev가 주**, OpenRouter 키가
있으면 decider v1.1이 **Jev가 실패한 호출만** 대신 답한다. 폴백이 답한 묶음은 0.997/0.69, Jev가 답한 묶음은 0.85/0.5
(문턱은 답한 모델의 것 — `judge_thresholds`, D-136 그대로).

**구현.**
- `composition.py::_structure_jev`: `body_judge = jev`, `fallback = decider if decider.has_key`. 게이트는 Jev에 목차 + 본문,
  폴백에 본문 전부(최악). OpenRouter 키 하나면 `make_jev_client`가 OpenRouter 경유 Jev를 주므로 주는 늘 Jev다.
- 사용량 합계가 《주 + Jev》만 세고 있어, decider가 폴백이 되자 그 비용이 `usage`·`usage_by`에서 빠질 자리였다 —
  주·목차·폴백을 같은 객체는 한 번만 세어 합친다.
- 미리 보기(dry_run)에 `fallback_judge`·`fallback_cost_usd_max`(Jev가 모두 실패해 decider가 본문을 떠맡을 때의 최대)를
  따로 돌려주고 화면이 괄호로 보인다 — decider 비용은 Jev의 몇 배라 《약 $X》 하나로는 위험이 안 보였다.
- `openrouter_decider.OPENROUTER_DECIDER_MODEL = "perplexity/pplx-decider-v1.1-27b"`,
  `structure_llm.DECIDER_ACCEPT_AT/REJECT_AT = 0.997/0.69`.
- 시험: `tests/test_openrouter_decider.py`(폴백 방향·문턱·라우트 기본 Jev·Jev 실패 시 decider·dry_run 판정자),
  `tests/test_jev_via_openrouter.py`(키 조합별 주·폴백·목차 판정자, Jev 실패 시 decider 문턱).
- 화면 문구(편성 「더 묻기…」 설명·설정 《판정 모델》의 OpenRouter 칸 역할)와 user-guide·module-map·CHECKPOINTS를 고쳤다.

**되돌릴 수 없는 것 없음** — 저장 형식은 그대로다. 판정 결과(후보)는 저장되지 않고 사람이 「적용」한 경계만 남는다.

## D-140: 화면 라이브러리를 앱에 함께 싣는다 — 인터넷 없이 PDF가 뜨게 (2026-10-11)

**배경.** 2차 전수(S-20261011-185238)가 찾았다: `index.html`이 PDF.js·d3·onnxruntime-web을 CDN(cdnjs·d3js.org·jsDelivr)에서
불러오고 `pdf-renderer.js`의 워커·`koten-layout-detector.js`의 wasm 경로도 CDN이었다. 인터넷이 없는 첫 실행에서는 PDF가
뜨지 않을 것으로 보이는데(추정 — 재지 않았다), user-guide FAQ·architecture-diagrams는 《오프라인에서 동작》이라 적고 있었다.

**결정(사용자, 2026-10-11 — 세 갈래 중 《앱에 함께 싣기》).** 셋을 `src/app/static/vendor/`에 둔다.

| 폴더 | 판 | 크기 | 라이선스 |
|---|---|---|---|
| `pdfjs/` | pdfjs-dist 3.11.174 (`pdf.min.js`·`pdf.worker.min.js`) | 약 1.4MB | Apache-2.0 |
| `d3/` | d3 7.9.0 | 약 0.3MB | ISC |
| `onnxruntime-web/` | 1.21.0 (`ort.min.js`·`ort-wasm-simd-threaded.{mjs,wasm}`) | 약 13MB | MIT |

- 받을 때 jsDelivr 목록의 sha256과 맞춰 보았다. 판·출처는 `vendor/README.md`, 라이선스 파일은 폴더마다. ctb 자신은
  PolyForm Noncommercial이고 이 셋은 **각자의 라이선스**를 따른다(README 《함께 싣는 제3자 라이브러리》).
- ort는 `wasm` 실행기만 쓰므로 jsep판(23.9MB)은 싣지 않았다. 브라우저 레이아웃 탐지 모델(`static/models/*.onnx`,
  37MB)은 git 밖이고 없으면 GitHub에서 받는다 — 모델까지 있어야 오프라인 탐지가 된다.
- **MIME 형식을 서버가 못박는다**(`server.py`): Windows의 파이썬 `mimetypes`는 레지스트리를 따라가 이 PC에서 `.mjs`가
  `text/plain`으로 나갔다(실측). 브라우저는 모듈 스크립트를 text/plain이면 거부하므로 `.js`·`.mjs`·`.wasm`을 직접 등록한다.

**대가.** 저장소·배포 zip이 약 15MB 커진다. 판을 올리려면 `vendor/README.md` 표와 세 자리의 경로를 함께 고친다.

**시험.** `tests/test_sweep_20261011.py::test_screen_libraries_are_served_locally_with_browser_mime_types`
(화면이 바깥 CDN을 부르지 않는다·파일과 라이선스가 있다·서버가 브라우저가 받는 MIME으로 내보낸다).
오프라인에서 실제로 PDF가 뜨는지는 릴리스 전 화면 검증(네트워크를 막은 headless Chrome)에서 잰다.

## D-141: 서지 스키마에 목차·해제 칸을 더한다 — KORCIS 서지가 저장되게 (2026-10-12)

**배경(B-079).** KORCIS 매퍼는 2026-04-15(67aecd7)부터 목차 팝업과 해제 팝업을 읽어 `contents`(목록)·`abstracts`(글)를
서지에 실었다. 값이 없어도 키는 늘 실린다. 그런데 `bibliography.schema.json`은 `additionalProperties: false`이고 이 두 칸이
없어, `save_bibliography`의 스키마 검증이 KORCIS 서지를 매번 거부했다(URL 가져오기 → 《서지정보 저장 실패》, 400). 시험
`test_korcis.py::test_schema_compliance`는 이름과 달리 JSON 직렬화만 봐서 반년 동안 초록이었다. 2026-10-12 시험 중복
정리에서 이 시험에 실제 스키마 검증을 더하자 처음 빨개졌다.

**결정(사용자, 2026-10-12 — 《스키마에 두 칸 추가》).** 매퍼가 일부러 모은 목차·해제를 버리지 않고 스키마에 담는다.
`contents`: `[{title, page}]` 또는 null, `abstracts`: 글 또는 null. 수동 저장 모델(`BibliographySaveRequest`)에도 두 칸을
더했다 — 저장은 기존 서지 위에 병합(`exclude_unset`)하므로 모델에 없어도 옛 값은 남지만, 없으면 이 두 칸을 새로 넣거나
고치거나 비울 수 없다(`test_bibliography_request_accepts_every_schema_field`가 모델과 스키마의 칸을 맞춰 지킨다).

**되돌릴 수 없는가.** 아니다 — 더하기만 했다. 옛 서지 파일은 두 칸이 없어도 그대로 통과한다.
화면은 아직 두 칸을 따로 보이지 않는다(저장만 된다).

**시험.** `tests/test_sweep_20261011.py::test_korcis_bibliography_saves_with_contents_and_abstracts`(팝업 있음·없음),
같은 종류 `test_every_mapper_output_key_is_in_the_bibliography_schema`(서지 파서 7개의 출력 키가 스키마에 있는가 —
매퍼 원문의 dict 글자에서 읽으므로 `bib["x"] = …`처럼 나중에 붙이는 키는 못 본다).

## D-142: 판정 모델은 OpenRouter 목록에서 고른다 — 텍스트 Jev 1.14·이미지 decider v1.2 (2026-10-17)

**배경.** 판정 모델은 쓰는 자리마다 업체·모델이 코드에 박혀 있었다 — 편성 본문 판정은 Jev(TypeSafe 직결 → 없으면
OpenRouter 경유 `~typesafe/jev-latest`)가 주이고 decider v1.1이 폴백(D-139), 자동 스캔의 이미지 판정은 clef 사슬
(Cloudflare 무료 → OpenRouter clef → 기본 비전 모델, D-135)이거나 Perplexity 직결 decider-27b(D-134). 설정 ▸ 판정 모델은
키만 받고 모델은 고를 수 없었다. 업체 넷의 키 조합마다 길이 달라 화면·서버·시험이 그 조합을 따로 셌다.

**결정(사용자, 2026-10-17).** 《https://openrouter.ai/models?output_modalities=decisions 여기서 고를 수 있도록 하고
기타 플랫폼은 추가 예정으로 기입. 디폴트로 텍스트는 jev 1.14, 이미지는 decider v1.2. 둘 다 오픈라우터에서 고르는 거야.》
되물어 정한 셋:
1. **직결 키는 쓰지 않는다** — 서고 `.env`에 TypeSafe·Perplexity·Cloudflare 키가 있어도 판정은 OpenRouter로만.
   직결 클라이언트 코드(`jev.JevClient`·`decider.DeciderClient`·`clef_cf.ClefClient`)는 지우지 않고 설정 칸에
   《추가 예정》으로 적는다.
2. **텍스트 폴백도 고른다**(편성 본문 판정에서 실패한 호출만 — 목차 대조는 폴백하지 않는다) — 칸 셋: 텍스트(기본 `typesafe/jev-1.14`), 텍스트 폴백(기본 `perplexity/pplx-decider-v1.2`,
   빈 값 = 폴백 없음), 이미지(기본 `perplexity/pplx-decider-v1.2`).
3. **이미지 판정이 실패하면 기본 비전 모델(kimi-k3)로** — 사슬은 《고른 모델 → 비전 모델》 둘. 호출 상한(JevGateExceeded)은
   전처럼 넘기지 않고 멈춘다.

**구현.**
- `src/llm/decision_models.py`(새 모듈): 기본값, 고름 읽기·저장(앱 설정 `config.json`의 `decision_models` — 서고가 아니라
  앱 하나에), id 모양 검사(`^~?[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._:-]*$` — 화면에서 온 값이 요청 본문·로그에 그대로
  들어가므로), OpenRouter 목록(`/api/v1/models?output_modalities=decisions`, 키 없이 받음, 한 시간 캐시, 실패하면 앱에 든
  목록 — 예외 없음. 처음 28개였고 2026-10-18 목록에서 빠진 `perplexity/pplx-decider-v1.1-27b`를 빼 27개), `make_decision_client`.
- `openrouter_decider.OpenRouterModelClient`: 모델 id를 받는 하나의 클라이언트. 단가·이미지 수용은 목록에서, 이미지는 state
  배열의 image_url(decider 타일 상한과 300KB 안으로 줄임), 목록이 《텍스트만》이라 하면 보내기 전에 거부, 목록에 없는 모델은
  막지 않는다. `judge_family(model)`이 문턱 계통을 정한다.
- 문턱(`structure_llm.judge_thresholds`): Jev 계열 0.85/0.5, decider 계열 0.997/0.69, **잰 적 없는 다른 모델은 Jev 값**.
  전에는 업체(`PROVIDER == "openrouter"`)로 decider 값을 주었는데, 모델을 고를 수 있게 되면 업체가 계통을 말해 주지 않는다.
- 라우트: 편성 `_structure_jev`는 고른 텍스트·폴백 모델로, 자동 스캔은 `force_provider="decision"`(옛 값 `clef`·`decider`는
  같은 길로 받는다 — 열어 둔 화면이 400이 되지 않게). 설정 `GET /api/settings/decision-models`가 OpenRouter 한 줄·
  `platforms`(OpenRouter + 추가 예정 셋)·`selection`·`catalog`·`image_available`을 내고, **`POST`가 새로 생겼다**(라우트 234 → 235,
  library 30 → 31). 화면: 설정 칸의 드롭다운 셋(`setup-panel.js::_decisionModelPicker`), 자동 스캔 옵션 하나
  (`"decision:decision"`, 활성은 서버의 `image_available`만 본다).

**잰 것과 안 잰 것.** Jev 1.14·decider v1.2는 **우리 책으로 재지 않았다** — 문턱은 같은 계통 앞 판(Jev 최신판·decider v1.1)의
값을 빌렸다. 쪽당 비용 어림은 2,400토큰 × 목록 단가(decider v1.2 $0.02/M → 1,000쪽 약 $0.05)이고 실측이 아니다. 시험은
모두 가짜 opener·가짜 클라이언트로 돈다. **실제 호출은 2026-10-17에 한 번씩 했다**(사용자 승인, 합계 $0.000034 —
사용 기록 실측): 목록 주소는 키 없이 27개를 돌려줬고 두 기본 id가 다 있었다. `typesafe/jev-1.14` 텍스트 noul 둘이
0.5초에 답했고(351토큰 $0.0000147), `perplexity/pplx-decider-v1.2`가 이미지 state 배열을 받아 방향 choice와 noul 여섯에
2.3초에 답했다(978토큰 $0.0000196) — 형식이 통한다는 확인이지 정확도가 아니다(이미지는 합성 활자 쪽). 첫 시도에
429가 한 번 나 백오프 뒤 지나갔다. **목록은 jev-1.14의 입력을 《글·이미지》로 적는다** — 옛 Jev가 텍스트 전용이던
것(D-134)과 다르다. 코드는 목록을 따르므로 jev-1.14를 이미지 칸에 고르면 이미지를 보낸다. 그 판정 품질은 재지 않았다.

**되돌릴 수 없는가.** 아니다. 저장 형식은 앱 설정에 칸 하나를 더했을 뿐이고(없으면 기본값), 서고 파일은 바뀌지 않았다.
직결을 다시 켜려면 `make_decision_client`에서 플랫폼을 가르면 된다.

**대체.** D-134(Perplexity 직결 decider)·D-135의 clef 사슬·D-139의 《Jev 직결 → OpenRouter 경유》 선택은 이 결정으로 대체된다.
D-139의 《Jev 주·decider 폴백》 구도와 문턱 값은 기본값으로 남는다.

**시험.** `tests/test_decision_model_selection.py`(새로 — 기본값·저장·검증·목록·클라이언트 계약·문턱 계통·POST 라우트),
`test_jev_via_openrouter.py`·`test_openrouter_decider.py`·`test_decision_models.py`·`test_clef_availability.py`·`test_clef_cf.py`·
`test_scan_cost_and_chain_ui.py`·`test_structure_llm.py`·`test_structure_jev.py`의 라우트 시험을 이 뜻으로 고쳤다
(키 격리 — 다른 업체 키가 OpenRouter로 나가지 않고 TypeSafe 주소로는 요청이 0건 — 는 그대로 잰다).

## D-143: 《자동》 기본 모델을 이 PC가 쓰는 모델로 — Ollama kimi-k3:cloud·ChatGPT 계정 gpt-6.1-sol, 앞 순위 실패를 드러낸다 (2026-10-18)

**무엇이 있었나.** 「모델」 칸이 《자동(폴백순서)》이면 라우터가 Ollama → OpenAI(OAuth) → Gemini → OpenAI →
Anthropic 순으로 공급자마다 **기본 모델**로 부른다. 앞 두 공급자의 기본이 처음 넣은 그대로였다 — Ollama 텍스트
`gemma4:e4b`(`6935260`, 2026-04-15), OAuth `gpt-5.4-mini`(`92bd6f8`, 2026-04-16). 이 PC에는 클라우드 모델만 있어
Ollama는 404 `model 'gemma4:e4b' not found`, OAuth는 메시지 없는 500을 냈고, 답은 3순위 Gemini에서 왔다(강의 시연
2026-10-18, 연습 서고). **라우터는 앞 순위 실패를 모아 두기만 하고 모두 실패했을 때만 알렸다** — 화면·서버 기록에
남지 않았고, 흔적은 사용 기록의 공급자 이름뿐이었다. 사용자가 《고쳤다》고 기억한 것은 다른 자리였다(자동 스캔
`WO_SCAN_DEFAULT_MODEL`·훑어보기 `SURVEY_FALLBACK_MODEL`·비전 기본 `gemma4:cloud`, D-114).

**결정(사용자 답 2026-10-18).**
1. Ollama 텍스트 기본(번역·JSON·표점·주석 포함) `kimi-k3:cloud`. 실측에서 「말로 넣기」 JSON이 된 모델이다(같은 말에
   `glm-5.3:cloud`는 JSON 해석 실패, `glm-5.2:cloud`는 재지 않음). 비전 기본(`gemma4:cloud`, D-114)은 그대로.
2. ChatGPT 계정 기본 `gpt-6.1-sol`. 추론 강도는 **호출자가 정하지 않으면 medium** — think=False(사고 끔, D-074 — OCR·말로 넣기·목차·편성·판독 계획·노트 틀·교정 패스가
   보낸다)는 low, 명시한 강도는 그대로. 그래서 medium이 실제로 가는 것은 호출이 따로 정하지 않은 글 작업(번역·주석 등)이다. 전에는 텍스트 호출이 강도를 아예 보내지 않았고, 비전은 None도 low였다. gpt-6 계열을
   `_is_reasoning_model`에 더했다(빠지면 강도가 조용히 빠진다). medium 이상을 보낼 때는 추론 몫(기본 4,096토큰,
   D-083)을 상한에 더한다 — 추론 토큰도 같은 상한에서 빠져 긴 JSON이 잘리기 때문이다.
3. 서고 .env `OLLAMA_TEXT_MODEL`·`OPENAI_OAUTH_MODEL`·`OPENAI_OAUTH_EFFORT`가 이긴다. **설정 화면에서도 고른다** —
   「LLM 연결」의 Ollama·OpenAI(OAuth) 카드에 「자동 모드 기본 모델」(·「추론 강도」) 칸, 고르면 바로 서고 .env에
   쓴다(`core.env_settings`, 셋은 비밀이 아니라 `PLAIN_KEYS`로 값이 응답에 실린다. 강도는 다섯 값만, 모델은 이름 모양만 받는다).
4. 앞 순위 실패를 드러낸다 — 응답의 `LlmResponse.fallback`([{provider, model, error}]), 서버 경고 기록(`llm.router`),
   API 응답 머리 `X-CTB-LLM-Fallback`(미들웨어 `server._llm_fallback_header`가 요청마다 깐 목록에 라우터가 적는다,
   `llm/fallback_notice.py`), 화면 토스트(`toast.js`가 fetch 한 곳에서 머리를 본다). 라우트마다 꼬리표를 붙이지 않은
   것은 LLM을 부르는 라우트가 여럿이라 새 라우트에서 또 빠지기 때문이다. **한계**: 스트리밍(SSE) 응답과 응답 뒤에 도는
   작업(배치 OCR)은 머리가 먼저 나가 화면 알림이 없다 — 서버 기록에만 남는다. 사용 기록 JSONL에는 넣지 않았다.
5. **기본 모델이 목록에 없으면 부르지 않는다** — Ollama 설치 목록(`/api/tags`), OAuth 프록시 `/v1/models`. 《목록에 없다》로
   실패해 다음 순위로 넘어가고 위 4로 드러난다. 사람이 「모델」 칸에서 고른 모델은 막지 않는다(목록보다 새 모델일 수 있다).
   목록을 못 받으면 막지 않고 부른다(확인 실패를 《없다》로 오판하지 않는다). 설정 카드에도 《목록에 없어 건너뜁니다》가 적힌다.

**인계 문서와 다르게 확인한 것.** 인계는 《응답 없는 10531 포트를 ctb의 포트 탐색이 먼저 잡는다》고 적었으나,
`/v1/models`를 물어 보니 10531은 3초 동안 응답이 없었고(타임아웃) 10532는 0.02초에 200과 `gpt-6.1-sol` 등 8개를 냈다.
`_probe_port`는 0.7초 안의 200만 받고 `start_server.bat`도 응답 본문을 보므로 **지금 코드는 10531을 고르지 않는다** —
포트 탐색은 고치지 않았다(사용자 답: 《기본 모델이 목록에 없으면 알림》만). **10531을 잡은 것은 프록시가 아니라
`AnySign4PC.exe`(전자서명 보안 프로그램)다** — 인계의 《프록시가 둘》은 틀렸고, ChatGPT 프록시는 10532의 node 하나다.
연습 서고 .env는 `OPENAI_OAUTH_BASE_URL=http://127.0.0.1:10532/v1`로 맞다(한때 《/v1이 빠졌다》고 적었으나 값을 가리려던
sed가 경로까지 자른 출력을 잘못 읽은 것이었다). 그래서 OAuth 500의 원인으로 남는 것은 기본 모델 `gpt-5.4-mini`가 프록시
목록에 없었던 것이다(위 5가 막는다, 실제 호출로 다시 재지는 않았다). 어느 프로세스도 끄지 않았다(사용자 답).

**실제 호출(사용자 승인, 2회, 금액 0 — 구독 한도).** 공급자를 고르되 모델은 주지 않아 기본 모델 길을 태웠다.
OAuth: `gpt-6.1-sol`이 chat.completions에 `reasoning_effort=medium`·`max_completion_tokens` 4,296(200 + 추론 몫 4,096)을
첫 시도에 받아 4.2초에 JSON 한 줄로 답했다(입력 31·출력 18토큰). Ollama: `kimi-k3:cloud`가 4.3초에 같은 JSON으로 답했다
(169·190토큰). 형식이 통한다는 확인이지 품질 측정이 아니다.

**고치지 않은 것.** 종량 과금 OpenAI(4순위)의 기본 `gpt-5.4-mini`(`openai_provider.py`) — 이번 결정은 ChatGPT 계정만 정했다.
`SKIP_FOR_PURPOSES`(자동 모드 표점·주석에서 Ollama를 건너뜀) — 기본이 대형 클라우드 모델이 됐지만 그 두 기능의 품질을
kimi-k3로 잰 적이 없고, 풀면 답을 내는 공급자가 바뀐다.

**되돌릴 수 없는가.** 아니다. 기본값 두 상수와 .env 세 줄이다. 저장 형식(서고 파일)은 바뀌지 않았다.

**대체.** D-010·D-047의 기본 모델 서술. D-056(조용한 폴백을 드러낸다)의 원칙을 텍스트 자동 폴백까지 넓힌다.

**시험.** `tests/test_default_models_20261018.py`(계약 C-003 — 기본값·.env·추론 강도·목록에 없는 기본 모델·폴백 꼬리표
(응답·기록·머리·화면 문구)·설정 키·카드 정보). 고치기 전 20/21 실패를 영수증으로 남겼다(통과한 하나는 《사람이 고른
모델은 막지 않는다》 — 지금도 맞는 보호 시험).

**릴리스 리뷰(같은 날, Codex 1회 + 검토 에이전트 둘)가 찾아 고친 것.** 모두 《고친 것이 사람에게 닿지 않는》 모양이었다.
1. 설정 저장은 `_llm_router`만 버렸다 — 이미 만든 LLM OCR 엔진은 옛 라우터를 쥐고 있어 새 기본 모델·강도·키를 몰랐다.
   저장 때 그 엔진에 새 라우터를 끼운다. 같은 저장에서 《자동》 결과 캐시(열쇠가 모델 이름이 아니라 `auto`)도 비운다 —
   안 비우면 10분 동안 옛 모델의 답이 나왔다.
2. 폴백 꼬리표가 작업 스레드에서 사라졌다 — `run_in_executor`와 OCR 엔진의 `threading.Thread`는 요청 컨텍스트를 넘기지
   않는다. `asyncio.to_thread`(같은 기본 실행기, 컨텍스트 복사)와 `contextvars.copy_context().run`으로 바꿨다.
   스트리밍·배치·`BackgroundTasks`는 여전히 머리에 실을 수 없다(서버 기록만) — SSE 사건이나 작업 상태 칸이 다음 일이다.
3. Ollama `/api/tags`의 503 오류 JSON을 《모델 0개》로 읽어 기본 모델을 막고 빈 목록을 캐시에 남겼다 — 실패는 예외로
   올린다. 은퇴한 클라우드 모델은 카드처럼 라우터도 《없다》로 본다(부르면 410).
4. OAuth 목록이 성공적으로 비어 있으면(`[]`) 막지 않았다 — 못 받은 것(None)과 가른다. think를 비운 호출이 준
   `thinking_budget`을 무시하고 4,096을 더했다 — 준 값을 쓴다. 같은 꼬리표 줄이 단위 수만큼 되풀이됐다 — 한 번씩만.
   설정 저장의 422 까닭이 《HTTP 422》로만 보였다 — detail을 읽는다.
5. 문서: 표점이 Ollama로 간다는 서술(SKIP_FOR_PURPOSES와 반대), 강도 low를 OCR에만 적은 것, 《모든 PC》처럼 쓴 옛 기본
   서술을 고쳤다. 첫 화면에서 OAuth 칸이 빠졌던 것은 프록시가 아직 안 떠 `reachable=False`가 30초 기억된 탓으로 보인다
   (검토 추정, 신뢰도 보통 — 재현하지 않았다).
시험 9개를 C-003 파일에 더했고, 고치기 전 사본에서 9개 모두 실패하는 것을 확인했다.

**작업 화면 「모델」 칸의 기억(같은 날, 사용자 지적).** 설정의 기본 모델만 남고 작업 화면 칸 여덟은 새로고침하면
《자동》으로 돌아가, 작업마다 다른 모델을 쓰는 길이 사실상 없었다 — 이 결정을 내면서 놓친 결함이다(사용자: 《처음부터
문제 없게 했어야》). 칸마다 `localStorage`의 `ctb.llmModel.<칸 id>`에 기억하고, 처음 채울 때 되살린다
(`workspace.js::_restoreLlmChoice`). 기억한 모델이 목록에 없거나 쓸 수 없으면 《자동》으로 두고 경고 토스트를 띄운다 —
조용히 다른 모델이 답하게 두지 않는다. 서고 `.env`가 아니라 브라우저에 두는 것은 이것이 사람 손의 편의이고 칸이
여덟이라 서고 설정을 늘리지 않으려는 것이다(그 대가: 다른 PC·브라우저에서는 다시 고른다). 되살린 칸에는
사람이 고른 것과 같은 `dataset.picked`를 붙인다 — 「말로 지시」 창은 이 표지가 없으면 열 때 종류 판정 칸을 기본
모델로 덮어, 되살린 선택이 창을 처음 여는 순간 사라졌다(자체 검토로 찾음 — Codex 리뷰는 크레딧 소진으로 끊겼다).
시험 `tests/test_model_choice_memory_20261018.py`(계약 C-004, 고치기 전 5/5 실패).

**이미지 기본도 kimi-k3:cloud(같은 날, 사용자 지적).** 인계는 《Ollama 기본》을 glm-5.2·glm-5.3·kimi-k3 가운데서
고르라고 했는데, 이 결정은 그것을 글 작업에만 적용해 묻고 이미지 기본 `gemma4:cloud`(D-114)를 그대로 두었다
(사용자: 《이미지도 kimi나 glm 5.2 쓰라니까》). 세 후보 가운데 이미지를 받는 것은 kimi-k3:cloud뿐이다 — Ollama
`/api/show`의 capabilities가 kimi-k3 `vision·thinking·completion·tools`, glm-5.2·glm-5.3 `thinking·completion·tools`
(2026-10-18 실측, 모델 호출 없음). 그래서 `ollama_catalog.DEFAULT_VISION_MODEL`을 kimi-k3:cloud로 바꿨고, 설치
5-1단계(`scripts/install_ollama_step.ps1`)도 gemma4:cloud와 kimi-k3:cloud를 따로 받던 것을 kimi-k3:cloud 하나로
줄였다. `OLLAMA_VISION_MODEL`로 바꾸는 길과, 기본이 죽었으면 설치된 비전 모델(클라우드 → 로컬)로 내려가는
D-114의 고르기는 그대로다. 이미 gemma4:cloud를 받아 둔 PC는 kimi-k3가 없으면 그것으로 내려간다. 시험
`tests/test_vision_default_20261018.py`(계약 C-005, 고치기 전 3/3 실패). 옛 기본을 단언하던 시험 넷
(`test_llm_accounts` 셋·`test_install_ollama_probe` 하나)은 새 기본에 맞췄다.

**글 기본이 없으면 받아 둔 glm으로 대신(같은 날, 사용자 결정).** 이미지 기본은 설치된 비전 모델로 내려가는데
글 기본은 kimi-k3:cloud가 목록에 없으면 Ollama를 통째로 건너뛰었다. 사용자 결정 《그 순서로》에 따라 기본이 없으면
받아 둔 `glm-5.2:cloud` → `glm-5.3:cloud` 순으로 대신 부르고(`OllamaProvider.TEXT_SUBSTITUTES`·`_resolve_text_model`),
대신한 사실을 요청의 폴백 알림(화면 토스트)·서버 경고에 남긴다. 설정 카드도 《대신 무엇으로 가는가》를 보인다
(`_default_model_info`의 `substitute`). **로컬 모델로는 대신하지 않는다** — 소형 로컬은 긴 JSON 답을 깨뜨리기 쉽고
품질이 낮다. 사람이 `.env`·설정에서 고른 모델이 없을 때도 대신하지 않는다(고른 것을 말없이 바꾸지 않는다). 시험
`tests/test_text_fallback_20261018.py`(계약 C-006, 고치기 전 4/7 실패 — 나머지 셋은 《대신하지 않는다》 쪽이라
고치기 전에도 참이다). 기존 시험 하나(`test_ollama_default_missing_from_installed_list_fails_without_calling`)는
목록에 glm-5.3이 있어 이제 대신 부르므로, 후보가 없는 목록으로 바꿨다.

## D-144: CI를 붙인다 — 빠른 계층 pytest를 main에 올릴 때마다 빈 Windows 서버에서 (2026-10-20)

**무엇이 있었나.** 시험은 110파일·빠른 계층 2,124건(2026-10-20 이 PC 실측, 10분 23초 전부 통과)인데 누구도
자동으로 돌리지 않았다. 커밋 대부분을 AI가 만들므로, 한 곳을 고치다 다른 곳을 깨뜨려도 사람이 직접 돌려 보기
전에는 드러나지 않는다. 외부 저장소 평가(2026-10-20)도 《시험은 있는데 아무도 돌리지 않는다》를 첫 약점으로 짚었다.

**결정(사용자 《ctb 먼저 진행》 2026-10-20).**
1. `.github/workflows/tests.yml` — main push·PR·수동 실행 때 `uv sync --frozen` 뒤 `pytest -m "not slow"`.
   공개 저장소라 Actions 시간은 무료다.
2. **서버는 `windows-latest`.** 사용자 PC와 같은 OS이고, `PYTHONUTF8`을 일부러 켜지 않는다 — 이 PC는 켜 두어
   cp949 사고가 가려지는데(「파일 다루기」 표의 `force_utf8_console` 줄) 빈 서버에서는 드러난다.
3. slow·network 시험, `.venv`에만 있는 선택 의존(ONNX·torch — extras)과 실제 OCR 모델 품질은 CI 밖이다.
   이것들이 없어서 실패하는 시험이 첫 실행에서 나오면 시험 쪽에 건너뜀 조건을 단다(CI를 느슨하게 하지 않는다).
4. 완료 영수증(`scripts/receipt.py`)은 그대로다 — CI는 영수증을 대신하지 않고, 영수증 이후의 회귀를 잡는다.

**첫 실행(2026-10-20, run 39401714920).** 2,120 통과·1 실패·4 건너뜀, 9분 50초. 실패는
`test_ocr_paddle.py::test_recognize_real` — 빈 서버에 PaddleX 모델 캐시가 없어 받으려다 conftest의 네트워크
차단에 걸렸다(《No model hoster is available》). 이 PC는 `~/.paddlex/official_models`에 캐시가 있어 내내 통과했다 —
《내 PC에서 잘 돌았다》의 한 예다. 시험이 PaddleOCR에게 지금 판의 모델 이름을 물어(`_get_ocr_model_names`)
캐시에 없으면 이유를 밝히고 건너뛰게 했다. 빈 캐시(`PADDLE_PDX_CACHE_HOME`을 빈 폴더로)에서 건너뜀, 이 PC에서 통과를 둘 다 확인했다.

## D-145: 게이트를 CI 하나로 — main 보호, 필수 검사 `fast`, doc-sync 토큰 면제 (2026-10-21)

**무엇이 있었나.** 커밋 검사가 세 겹이었다 — 이 PC의 doc-sync 5분 토큰(커밋 도구에만 걸림), 완료 영수증
(`scripts/receipt.py`, 에이전트가 보고할 때만), D-144의 CI(push 뒤에만, 막지는 못함). 어느 것도 《모든 경우에 걸리는
하나》가 아니었다.

**결정(사용자 《ctb도 claude-skills와 같은 방식으로》 2026-10-21 — claude-skills `docs/CI.md` 《게이트를 하나로》와 같다).**
1. `main`을 보호한다 — PR로만 바뀌고, 필수 검사 `fast`(tests.yml)를 통과해야 병합된다. 관리자도 예외 없다.
2. `fast`가 영수증과 같은 검사를 한다 — 빠른 계층 pytest(금지 패턴·문서 드리프트 시험 포함)에 더해 `ruff check src/ tests/`·
   `scripts/check_doc_drift.py`를 단계로 더했다.
3. 완료 영수증 첨부 의무를 내린다 — `receipt.py`는 PR 전에 미리 돌려 보는 도구로 남는다. 완료 보고는 CI 실행 번호와 결론.
4. `.github/doc-sync-ci` 표지 — doc-sync 커밋 게이트 세 구현이 이 저장소에서는 토큰 없이 통과시킨다(claude-skills `95571b7`).
5. slow·network 시험과 실제 OCR 모델 품질은 여전히 CI 밖이다(D-144) — 그 영역을 바꾸면 PR 전에 이 PC에서 돌린다.

## D-146: OpenAI OAuth는 남은 사용량을 먼저 보고, 넘친 몫은 Claude로 (2026-10-27)

**무엇이 있었나.** 《자동》의 2순위 OpenAI(OAuth, ChatGPT 구독)는 남은 사용량을 모른 채 불렀다. 같은 계정을 Codex CLI와
다른 배치도 쓰므로 앱이 한도를 다 쓰면 다른 일이 막히고, 한도가 차면 401·429 따위로 실패한 뒤 3순위 Gemini(유료)가 답했다.

**결정(사용자 지시 2026-10-27).** 《앞으로 모든 openai oauth 쓸 때마다 codex /status 로 남은 사용량을 확인하고 적절하게
작업을 들어가란 말이야》, 《남은 사용량이 감당 못할 거 같으면 자동으로 네가 마저 처리하도록 하란 말이야》(《네가》 = Claude),
《코덱스 없으면 클로드로 넘기도록 해》.
1. **부르기 전에 읽는다** — `llm/oauth_quota.py`(정본은 yoon의 `oauth_quota.py`, 손대지 않는 사본)가 `codex app-server`의
   `account/rateLimits/read`를 부른다(읽기 전용). 문지기 `openai_oauth_provider.OAuthQuotaGuard`가 첫 호출 전·20회마다·5분마다
   다시 읽는다 — 같은 계정을 남도 쓰므로 우리 호출 수만으로는 모자라 시간으로도 묶는다.
2. **막는 조건** — 5시간·7일 창 중 적게 남은 쪽이 예비 10% 이하, 조회 실패(모름), 사용 불가 표지, 호출이 받은 한도 오류
   (401·402·403·429·quota 문구). 막히면 `OAuthQuotaError`를 내고 프록시를 부르지 않는다. 막힌 뒤 5분이 지나면 다시 읽어 풀린다.
3. **넘긴다** — 라우터의 `ProviderQueue`가 `OAuthQuotaError`를 보면 남은 순서에서 Claude 쪽(`claude_cli` → `anthropic`)을 맨
   앞으로 당긴다. Gemini·OpenAI 종량이나 Ollama로 돌리지 않는다. 사람이 OAuth를 고른 호출은 `_claude_overflow`가 Claude 쪽으로
   보내고(고른 모델은 OAuth 모델이라 넘기지 않는다), Claude도 못 하면 사유를 모두 올린다. 사유는 D-143의 폴백 알림에 실린다.
   `_state._call_llm_text`의 자체 순회도 같은 큐를 쓴다.
4. **`claude_cli` 공급자를 새로 둔다** — `claude -p --tools "" --no-session-persistence`, 본문은 표준 입력, 텍스트만
   (비전 넘침은 Anthropic 키). `OVERFLOW_ONLY`라 평소 순서에서는 건너뛴다 — 배포판 PC에 `claude`가 깔렸다고 그 구독을
   Gemini 앞에서 쓰게 하지 않는다. 모델은 `.env` `CLAUDE_CLI_MODEL`, 비우면 CLI 기본.
5. **`codex`가 없는 PC** — 남은 양을 읽을 수 없으니 OAuth 자리에서 곧바로 Claude 쪽을 당긴다(프록시가 떠 있어도 부르지
   않는다). `codex`는 있는데 프록시만 안 뜬 PC는 평소 순서를 둔다.
6. Ollama 1순위는 그대로다. `cli embed-folder`는 끝에 남은 사용량과 넘긴 건수를 한 줄 남긴다(새로 읽지 않는다).

**대가.** OAuth 첫 호출과 재조회 때 `codex app-server`를 띄워 몇 초가 든다. 넘침분은 Claude Code 로그인 계정이나 Anthropic
키의 한도·요금을 쓴다. 설정 화면에는 남은 사용량이 아직 보이지 않는다(라우터 상태 응답의 `quota` 칸까지만).

**되돌릴 수 있는가.** 그렇다. 저장 형식은 바뀌지 않았다.

**시험.** `tests/test_oauth_quota_first_20261027.py`(계약 `oauth-quota-first`, 16개 — 단독 실행은 `FAIL:` 줄),
`tests/test_oauth_no_codex_20261027.py`(8개, `codex` 없는 PC). `tests/conftest.py`에 넉넉히 남은 가짜 조회기를 깔아
다른 시험이 실제 계정을 읽지 않게 했다. 고치기 전 코드(origin/main `3b9bd65`)에 대면 16/16 실패 — 15개는 새 이름이 없어
가져오기에서, 1개(기본 순서에 `claude_cli`가 없음)는 단언에서 실패했다. `codex`·`claude`를 PATH에서 뺀 빠른 계층도 통과했다
(CI와 같은 조건, 2026-10-28).

## D-147: 화면의 글자층 PDF는 교정본으로 굽고, 세로쓰기는 열을 따라 쓴다 (2026-10-28)

**무엇이 있었나(B-085).** v1.4.5 릴리스 E2E — 운양집 3쪽(세로쓰기 목판)을 격리 서고에서 권 OCR → 교정 1곳 → 글자층 PDF.
1. `.venv-gpu` 서버에서 줄 위치 검출이 쪽마다 실패했다(《partially initialized module `'paddle'`》). paddleocr(paddlex)가
   torch를 끌어오면 torch의 cuDNN 9 DLL과 paddle GPU판이 한 프로세스에서 부딪친다(D-091과 같은 벽). 인식은 D-091부터 워커에서
   돌았지만 줄 검출만 서버 프로세스 안에 남아 있었다. 그래서 좌표가 없는 교정본 줄은 positioned 0 / approximated 90이었다.
2. 세로쓰기 쪽의 L2 글자층이 열마다 가로 한 줄로 쓰여, 열 폭에 맞추느라 1pt 안팎으로 줄어 열 아래 끝에 얹혔다(쪽마다 《드래그로
   선택되지 않습니다》 경고). 글자층에 세로쓰기 처리가 없었다.
3. 추출 패널의 「텍스트 레이어 PDF 다시 만들기」(`body: {}`)와 권 OCR 뒤 자동 굽기가 API 기본값 `l2`(OCR 원본)로 구워,
   검수에서 저장한 교정(衆→巖)이 화면으로 만든 PDF에 없었다.

사용자 지시(2026-10-28): 《결함은 당연히 고쳐야지》 — 이번 판의 퇴행이 아니라는 것은 남겨 둘 이유가 아니다.

**결정.**
1. **화면의 두 길은 교정본으로 굽는다** — 단추는 `{"source_layer": "l4"}`를 보내고, 권 OCR의 `embed_after`도 `l4`.
   API 기본값 `l2`는 그대로 둔다(바깥 호출·CLI 호환).
2. **교정본 줄 수가 OCR 줄 수와 같으면 OCR 줄 상자를 그대로 쓴다.** 권 OCR이 L4를 L2에서 줄 그대로 옮기므로, 글자를 고쳐도
   줄 자리는 같다(`text_export.line_geometry`와 같은 전제). 다르면 좌표 없음 → 줄 검출 → 순서 배치(예전 그대로).
   확정본이 아예 없는 쪽(L4 파일도, 저장한 교정 글도 없음)은 L2 글을 넣고 그 쪽 번호를 경고로 알린다 — 교정본을 골랐다고
   그 쪽 글이 빠지면 안 된다.
3. **세로 열은 열을 따라 쓴다.** 두 글자 이상이고 높이가 폭의 1.5배 이상인 줄 상자를 세로 열로 본다. PyMuPDF에는 WMode 1
   쓰기가 없어, 가로 글줄을 시계 방향 90° 돌려 쓴다(OCRmyPDF가 세로 줄을 넣는 방식). 크기는 《글꼴 높이(어센더−디센더) =
   열 폭》, 길이는 열 높이에 맞게 진행 방향으로만 늘린다 — n번째 글자가 열의 n번째 칸에 선다. 회전 쪽·CropBox 쪽은 B-081
   행렬을 그대로 거친다. 쪽이 세로쓰기인지는 L2 줄 상자 모양의 다수결, 없으면 L2·L3의 `writing_direction`.
4. **줄 검출도 워커에서 돈다**(D-091의 연장). 서버가 PaddleOCR 워커 모드(`CTB_PADDLE_PYTHON`)면 같은 워커에 `op: detect`를
   보낸다. 설정이 없어도 paddle GPU판과 torch가 함께 깔린 파이썬이면 같은 파이썬을 torch를 막은 워커로 띄운다. 세로쓰기 쪽은
   검출 조각을 열(오른쪽 → 왼쪽, 열 안에서 위 → 아래)로 묶는다.
5. **세로쓰기 쪽의 잉크 검사(D-068)는 종이 기준 문턱과 1.0배로.** 목판의 옅은 회색 획은 고정 문턱 128 아래로 거의 떨어지지
   않아, 열에 꼭 맞게 놓아도 스캔 가장자리의 검은 띠 때문에 0.6～1.0배가 나왔다. 쪽 중앙값보다 40 이상 어두운 화소(128 이상)를
   잉크로 보고, 열이 쪽을 거의 덮어 안팎 차가 작으므로 최소 배율을 1.0으로 둔다. 운양집 3쪽 실측: 제자리 1.24～1.31배,
   열 폭의 0.7만큼 밀면 0.63～0.82배. 가로쓰기는 128·1.3배 그대로.

**대가.** 교정에서 줄을 합치거나 나눠 줄 수가 달라진 쪽은 검출 자리를 순서대로 쓴다 — 사람이 지면에서 떨어진 두 열을 한 줄로
합치면 그 뒤 열들의 글이 한 열씩 밀린다(운양집 3쪽에서 일부러 두 열을 합쳐 재 보니 28열 중 3열만 같은 글, 2026-10-28). 좌표 없는
세로 줄(검출도 실패한 쪽)은 여전히 가로 순서 배치다. 1.0배 문턱은 한 책(운양집)으로 정했다(신뢰도 보통).

**되돌릴 수 있는가.** 그렇다. 저장 형식은 바뀌지 않았다. 이미 만든 PDF는 다시 만들어야 새 방식이 들어간다.

**시험.** `tests/test_b085_1_line_detection_gpu.py`(계약 B-085-1, 실제 `.venv-gpu`에서 torch를 먼저 올리고 3줄 검출 포함),
`tests/test_b085_2_vertical_text_layer.py`(B-085-2), `tests/test_b085_vertical_ink_audit.py`(B-085-2b),
`tests/test_b085_3_embed_uses_corrections.py`(B-085-3). 고치기 전 코드(HEAD)에 대면 각각 3·2·1·4개가 실패했다
(`contract verify --only … --against HEAD`, `PYTHONPATH=src` — 편집 설치 `.pth`가 작업 트리 src를 가리켜서). 실물: GPU·CPU
서버 둘 다 화면 단추를 눌러 구운 PDF에 巖何品이 들어가고 衆何品이 없으며, 1쪽 25줄이 모두 제 L2 상자에 15.9pt 이상으로
선다(2026-10-28).

## D-148: 강독 결과의 표점본·현토본은 L5로 — 끼운 글자만 떼어 담는다 (2026-11-10)

**무엇이 없었나.** 강독 결과(D-131)의 답 형식에는 표점·현토를 실을 칸이 없었다. 그래서 바깥에서 만든 표점본·현토본(연구
작업대의 대기실에 든 역주 원고 등)을 들일 길이 번역(L6)·주석(L7)에만 있었고, L5는 화면에서 손으로 찍거나 AI 표점을 단위마다
돌려야 했다.

**정한 것.**
1. 구획(`segments[]`)에 선택 칸 둘을 더한다 — `punct`(원문에 표점 부호를 끼운 글)와 `hyeonto`(원문에 한글 토를 끼운 글).
   둘은 따로 준다(L5가 표점·현토를 따로 저장한다). 답 형식이지 저장 형식이 아니다 — 새 스키마는 없다.
2. 들이기는 그 글에서 **끼운 글자만 떼어** L5 항목으로 옮긴다(`split_inserted` → `punct_marks`·`hyeonto_items`).
   글자 좌표는 단위 기준 코드포인트다. 여는 부호(「『《〈 등)는 뒤 글자의 `before`, 나머지는 앞 글자의 `after`.
   토는 앞 글자의 `after`(맨 앞이면 첫 글자의 `before`), `category`는 null.
3. **짐작하지 않는다.** 원문 글자가 하나라도 다르거나(이체자·오독), 모자라거나, 받지 않는 글자가 끼어 있으면 그 구획의
   그 칸은 넣지 않고 `l5_unplaced`로 알린다. 표점 칸은 유니코드 구두점만, 현토 칸은 한글(음절·자모·호환 자모)만 받는다.
   공백·줄바꿈은 양쪽 모두 무시한다(확정본의 열 끊김, 답의 띄어쓰기). 국역·주석은 그와 상관없이 들어간다.
4. **사람의 표점·현토는 덮지 않는다.** L5 항목에는 초안 표식을 둘 칸이 없다(스키마가 닫혀 있다). 그래서 L4와 같은 규칙을
   쓴다 — 그 단위의 L5 파일이 없거나, 그 파일의 마지막 커밋이 들이기(《강독 결과 반영》)이고 작업 파일이 그 커밋과 같을 때만
   쓴다. 표점·현토 탭의 저장은 다른 메시지로 커밋하고, 커밋 안 된 수정은 작업 파일을 다르게 만든다 — 둘 다 사람의 것으로
   남고 `l5_kept`로 알린다. 쓸 때는 그 단위의 것을 통째로 갈아 끼운다(다시 들여도 두 벌이 되지 않는다).
5. 경계가 지워진 단위의 L5 파일은 들이기의 것만 지운다(해석 저장소 git 이력에 남는다).

**받지 않은 것.** 한자 구결자(口訣字)로 쓴 토 — 원문 한자와 구별할 수 없다. 표점과 현토를 한 글에 섞은 것 — 칸을 나눠 준다.
글자가 조금 다른 구획(`approx_segments`)의 표점·현토 — 자리를 맞추는 일은 사람의 판정이다. 인용 표시(L7 citation_mark)는
이 결정에 넣지 않았다. 강독 노트 내보내기(`export/reading_note.py`)는 L5를 싣지 않는다 — 그대로다.

**시험.** `tests/test_reading_ingest_l5.py`(계약 조건 D-148) — 떼어 낸 항목을 `render_punctuated_text`·`render_hyeonto_text`로
다시 그리면 답의 글이 나온다, 어긋난 글은 거절, 사람이 저장한 표점과 커밋 안 된 현토 수정은 다시 들여도 그대로,
다시 들이면 항목 수가 늘지 않는다.

## D-149: 서고 저장소의 커밋은 훅을 끄고, 그래도 막히면 《커밋됨》이라 하지 않는다 (2026-11-11)

**무엇이 났나.** `git_commit_interpretation`·`git_commit_document`와 저장소 생성 두 곳(해석 저장소 생성, HWP에서 문헌 생성)이
GitPython `repo.index.commit()`의 `git.HookExecutionError`를 《post-commit(LFS 등) 실패라 커밋은 됐다》고 보고 삼켰다.
`git_commit_interpretation`은 그때 `repo.head.commit` — **이전 커밋** — 의 hash를 담아 `committed: True`를 돌려줬다.
그러나 GitPython은 pre-commit → commit-msg → 커밋 생성 → post-commit 순서로 돌고, 앞 둘이 실패하면 커밋은 생기지 않는다.
GitPython 3.2.1(2026-10-28 설치)부터 `core.hooksPath`를 따르므로, 이 PC의 전역 doc-sync commit-msg 게이트가 서고 저장소의
`feat:` 커밋을 실제로 막을 수 있었다. 문서 저장소는 생성 때 로컬 `core.hooksPath`를 빈 폴더(`.git/no-hooks`)로 돌려 훅을 껐지만
해석 저장소에는 그 처리가 없었다. 2026-11-11 기준 서고에 커밋되지 않은 변경은 없었다(잃은 기록은 확인되지 않았다).

**결정(사용자 2026-11-11).**
1. **판정은 HEAD 전후 비교.** 훅 실패 뒤 HEAD가 옮겼으면(post-commit만 실패) 그 커밋으로 성공, 그대로면 실패.
   오류 문구에서 훅 이름을 읽지 않는다 — GitPython 내부 문구 형식에 기대지 않으려고.
2. **알림은 `committed: False` + `reason: "hook_blocked"`**(`error`·`detail` 동봉) — 예외로 올리지 않는다. 파일 저장은 커밋 전에
   끝나 있으므로 저장을 실패로 만들지 않되 거짓 《커밋됨》만 없앤다. 막힌 스테이징은 남아 다음 저장 때 다시 커밋된다.
   해석 저장소 호출처 22곳 중 16곳은 `try/except Exception`으로 결과를 버리므로 그 자리에서는 서버 로그(경고)에만 남는다.
3. **해석 저장소도 훅을 끈다** — 생성 때, 그리고 기존 저장소는 커밋할 때 로컬 `core.hooksPath`가 없으면 빈 폴더로 지정한다
   (문서 저장소 중 그 처리가 없는 옛 것도 같다). 사용자가 로컬 hooksPath를 직접 정했으면 건드리지 않는다. 대가: 서고 저장소의
   `.git/hooks`·전역 훅은 돌지 않는다 — 서고 저장소는 앱의 버전 관리용이다.

**어디.** `src/core/git_commit_guard.py`(`disable_repo_hooks`·`commit_index`·`blocked_result`), 호출은 `core/document.py`·`core/interpretation.py`.

**시험.** `tests/test_commit_hook_block_20261111.py`(계약 조건 COMMIT-HOOK-BLOCK) — 저장소 로컬 `core.hooksPath`의 실패하는
pre-commit·commit-msg 훅이면 두 커밋 함수가 `committed: False`·`hook_blocked`를 돌려주고 HEAD가 그대로, post-commit만 실패하면
커밋됨, 로컬 hooksPath 없는 저장소는 `.git/hooks`의 실패 훅을 끄고 커밋, 새 해석 저장소는 로컬 hooksPath를 가진다.

**덧붙임(같은 날, 우회 설정을 지우기 전).** 위 네 곳 밖에도 `repo.index.commit()`·`git commit`을 직접 부르는 길이 있었다 —
되돌리기(`git_graph.revert_to_commit`), 백업 복원, 스냅샷에서 작업 만들기, 해석 저장소 폴더 가져오기(git CLI, 결과를 보지 않음),
.git 오염 자동 수리, 문헌 등록·로컬 파일 추가·URL 문헌 생성. 새로 `git init`하는 길(복원·스냅샷·가져오기)과 훅을 끄지 않은 옛
저장소의 되돌리기는 git 템플릿·전역 훅에 막힐 수 있었다(이 PC는 `~/.gitconfig` includeIf 우회가 가리고 있었다). 모두
`disable_repo_hooks`·`commit_index`를 거치게 했다. 되돌리기가 막히면 `reverted: False`·`reason: "hook_blocked"`를 돌려주고
작업 폴더를 HEAD로 되돌린다 — 되돌린 파일을 남기면 다음 되돌리기가 《커밋되지 않은 변경》으로 거부되기 때문이다(시작 전에
깨끗함을 확인하므로 잃는 것이 없다). 자동 수리가 막히면 《고쳐짐》으로 알리지 않는다. 시험 `tests/test_commit_hook_paths_20261111.py`
(계약 조건 COMMIT-HOOK-PATHS)는 `src/`에 `commit_index` 밖의 직접 커밋이 없는지도 본다.

**덧붙임 2(같은 날 — 화면 알림).** 해석 저장소 저장 호출처 22곳 중 16곳(표점·현토·번역·주석·비고 저장 등)은
`try: git_commit_interpretation(...) except Exception: pass`로 결과를 버려, 막힌 커밋이 서버 경고 기록에만 남았다.
라우트마다 응답에 꼬리표를 붙이지 않고 LLM 폴백 알림(D-143)과 같은 길로 푼다 — `commit_index`가 막힌 커밋을 요청 단위
목록에 적고(`git_commit_guard.begin_request`·`end_request`), 미들웨어 `app.server._commit_blocked_header`가 응답 머리
`X-CTB-Commit-Blocked`(막힌 수)에 싣고, `toast.js`의 fetch 감시(`_watchResponseNotices`)가 경고 토스트 《저장은 됐지만 …
버전 이력에 남지 않았습니다》를 띄운다. 응답 뒤에 도는 커밋(백그라운드)은 머리가 먼저 나가 실리지 않는다 — 서버 기록에는 남는다.
시험 `tests/test_commit_blocked_notice_20261111.py`(계약 조건 COMMIT-BLOCKED-NOTICE).

---

## D-150: NDLOCR-Lite 2.0.0·古典籍-Lite 1.4.3 — 벤더링은 원본 그대로, 판을 올리면 원본과 줄 단위로 맞춘다 (2026-11-29)

**상황.** 원본이 NDLOCR-Lite 2.0.0(2026-11-24)과 古典籍-Lite 1.4.3을 냈다. 이쪽은 1.1.3·1.3.1 모델에 고정돼 있었고,
벤더링 코드는 그보다 낡은 1.1.1에 로컬 수정이 얹힌 상태였다. 올리며 원본과 대조하다 **그동안 조용히 틀려 있던 자리 둘**이 드러났다.

1. **캐스케이드가 죽어 있었다.** 탐지기(DEIM)는 행마다 《예측 글자 수 등급》을 주고 그것으로 30·50·100자 인식 모델을 고른다.
   `ndlocr_engine`이 탐지 결과에서 다섯 값(좌표·신뢰도)만 `ndl_parser`에 넘겨 등급이 버려졌고, 모든 행이 100자 모델로 갔다.
   30·50자 모델은 올려 두기만 했다. 예외도 경고도 없고, 엔진의 변환 코드를 도는 시험도 없었다.
2. **행 순서가 원본과 달랐다.** 원본은 XML 문서 순서(`findall`)로 잇는데 이쪽은 `ORDER` 속성으로 다시 정렬했다. `ORDER`는
   블록 안의 번호라, 표가 있는 쪽에서 본문 13행이 표 숫자 뒤로 밀렸다.

**결정.**

1. **벤더링 파일은 원본 그대로 둔다.** `src/ocr/ndlocr/`의 `deim.py`·`parseq.py`·`ndl_parser.py`·`tcy_wrapper.py`·
   `character_inclusion.py`·`tablecenternet.py`·`config/`는 2.0.0 원본(줄바꿈만 LF)이다. 고칠 일은 감싸는 엔진에서 한다 —
   다음 판으로 올릴 때 diff가 깨끗해야 무엇이 바뀌었는지 읽힌다. 古典籍의 `parseq.py`도 1.4.3 원본이고, 원본이
   providers를 `['CPU', 'CUDA']` 순서로 줘 GPU를 지정해도 CPU로 도는 것은 엔진 쪽 하위 클래스가 세션 생성만 덮어 바로잡는다.
2. **모델과 전처리는 한 판으로 묶는다.** 古典籍 PARSeq는 1.4.0에서 **같은 파일명으로 내용이 바뀌었고** 입력 채널도
   RGB→BGR이 됐다(D-041의 `bgr_input=False`는 1.3.1 모델에만 맞는 결정이었다 — 이 결정이 대신한다). 공유 `PARSEQ`에
   채널 인자를 두던 방식을 버리고 古典籍는 자기 판의 `parseq.py`를 쓴다. NDLOCR 2.0.0의 `parseq.py`는 전처리가 또 다르다
   (cv2 리사이즈, 회전 조건 `h>w*0.8`) — 섞으면 예외 없이 글자가 달라진다.
3. **모델 파일은 크기로 판을 가리고, 받을 때 SHA-256을 맞춘다**(`ocr/model_fetch.py`). 《파일이 있으면 통과》로는
   같은 이름의 옛 모델을 그대로 쓴다. 임시 파일에 받아 해시가 맞을 때만 제자리로 옮긴다. NDLOCR의 해시는 원본
   `model_download.py`가 공표한 값, 古典籍는 1.4.3 태그 파일을 받아 잰 값이다(원본이 공표하지 않는다).
4. **행 순서는 문서 순서다**(NDLOCR). 古典籍 엔진 둘은 모든 탐지를 행으로 넣으므로 `ORDER`와 문서 순서가 같다(실측) — 그대로 둔다.
5. **縦中横 보정은 옵션, 기본 꺼짐**(`enable_tcy`). 원본 CLI 기본값과 같다. 릴리스 노트는 《デフォルトで縦中横に対応》이라
   적었지만 코드의 기본값은 꺼짐이다. 근현대 일본어 조판의 것이라 한문 고전적에는 없다.
6. **이체자 포섭(國→国)은 인식 경로에 넣지 않는다.** 원본에서도 기본 꺼짐이다. 원문 글자를 바꾸는 변환이므로
   L2에는 인식한 글자를 그대로 두고, 쓰더라도 보기·내보내기에서만 쓴다(벤더링만 해 두었다).
7. **onnxruntime을 1.32.0으로 올린다**(파이썬 3.11 이상. 3.10은 1.24.3에 남는다). 표 구조 모델(TableCenterNet)에 든
   DeformConv 연산을 1.24는 실행하지 못한다(실측: `.venv` 1.24.2·`.venv-gpu` 1.24.4 모두 NOT_IMPLEMENTED). 인식 결과는
   1.24.2와 1.32.0에서 글자까지 같다. 잠금 파일은 이 PC의 uv 0.11.19가 다시 써서 `revision`이 5→3으로 내려갔다(CI는
   `--frozen`이라 영향이 없다).

**검증(2026-11-29).** 원본 2.0.0의 `_run_ocr_on_image_array`를 같은 모델·같은 이미지로 직접 돌린 출력과 엔진 출력을
줄 단위로 맞췄다 — 원본 표본 4장(`resource/`) 220행이 글자·순서까지 같다(CPU). GPU(`.venv-gpu`, CUDA)에서는 220행 중
2행이 다르다(숫자 한 줄의 위치, `02`→`OT`) — 부동소수 차이다. 古典籍는 새 모델로 원본 표본을 읽어 17행이 나오고
인식기가 CUDA로 돈다. 이 대조는 저장소에 시험으로 넣지 않았다(모델 150MB와 원본 소스가 필요하다) — 판을 올릴 때마다 다시 한다.

**시험.** `tests/test_ocr_ndlocr_contract.py` — 등급별 모델 배정·넘침·98자 가로 행 반 자르기·문서 순서·縦中横 옵션·
모델 판 고정·같은 이름의 옛 판 파일 거부·해시가 다른 파일 거부.

**아직 하지 않은 것.** 표 구조 추정을 L2에 담는 일(→ D-151), 縦中横 옵션을 화면에 내는 일, `.venv-gpu`의
onnxruntime-gpu 올리기, 브라우저 엔진. 원본 릴리스 노트의 읽기 순서 수정(PR #65, `is_vertical()` 괄호)은 2.0.0 태그에
들어 있지 않아 이쪽에도 없다.

---

## D-151: 표 구조는 L2의 선택 필드로 — 셀은 글을 복사하지 않고 줄을 가리킨다 (2026-11-29)

**상황.** NDLOCR-Lite 2.0.0이 표 구조 추정(TableCenterNet)을 들였다. 쪽에서 《表組》 블록을 찾아 셀의 행·열·병합·좌표를
추정하고, 이미 읽은 행을 셀에 배정한다. L2(`ocr_page.schema.json`)에는 블록마다 줄 목록만 있고 모르는 필드를 거부한다.

**결정.**

1. **L2의 OcrResult에 선택 필드 `tables`를 둔다**(사용자 결정 — 별도 파일·내보낼 때 계산·미룸과 견주어). OCR을 다시 돌리면
   블록 항목이 통째로 바뀌므로 표와 줄이 따로 낡지 않는다. 필드가 없는 옛 L2는 그대로 유효하다.
2. **셀은 글을 담지 않고 같은 OcrResult의 `lines`를 번호로 가리킨다**(`cells[].lines`, 스탠드오프). 처음 안은 셀에 글을
   복사했는데, 같은 글이 줄과 셀 두 곳에 있으면 한쪽만 고쳐져 어긋난다. 스키마가 셀의 `text`를 거부한다.
3. **셀 모형은 PAGE XML의 TableCell을 따른다** — `row`·`col`(0부터)·`rowspan`·`colspan`·`bbox`. OCR 결과의 표를 좌표와
   함께 담는 형식이 그것이다. TEI의 `<table><row><cell>`은 좌표가 없는 편집본의 표라 **내보낼 때** 이 모형에서 만든다.
   RDF는 개체 사이 관계를 적는 틀이라 쪽 위의 칸 배치에 맞지 않는다(그 일은 코어 스키마가 한다).
4. **계산되는 값은 저장하지 않는다.** 행·열 수는 셀에서 나오고(`ndlocr_table.table_shape`), 만든 엔진은 쪽의 `ocr_engine`에 있다.
5. **표 안의 글은 `lines`에 그대로 남는다.** 표 구조를 모르는 코드(교정·글자층·내보내기)는 달라지지 않는다.
6. **표 구조는 덧붙임이다 — 실패해도 글자 인식을 버리지 않는다.** 표 모델을 못 올리면(onnxruntime 1.25 미만에는 DeformConv가
   없다) 그 쪽은 표 없이 저장하고, 이유를 엔진 정보 `table_structure.reason`에 남긴다. 한 번 못 올린 환경에서 쪽마다 다시 올려 보지 않는다.
7. **표가 없는 쪽에서는 표 모델을 올리지도 받지도 않는다.** 모델(28MB)은 《表組》 블록이 처음 나온 쪽에서 받는다.
8. **표는 L3 블록 하나에 든다** — 표 넓이의 절반 넘게 겹치는 블록 중 가장 많이 겹치는 것. 어느 블록에도 절반 넘게 들지 않으면
   버린다(행 배정 D-086과 같은 태도). 그 블록에 배정되지 않은 줄을 가리키는 번호는 셀에서 뺀다.

9. **`.venv-gpu`의 onnxruntime-gpu는 1.26.0에 둔다.** 표 모델을 여는 판(1.25 이상) 가운데 CUDA 12용은 1.26.0까지다.
   실측(torch 2.6.0+cu124를 먼저 읽은 뒤 세션 생성): 1.24.4는 DeformConv NOT_IMPLEMENTED, 1.25.0·1.26.0은 모델 다섯이
   모두 CUDA, 1.27.0·1.32.0은 CUDA 13 DLL을 찾다 **경고만 내고 전부 CPU로 떨어진다**. 그래픽카드의 한계가 아니라
   torch·paddle GPU판이 CUDA 12용이어서다 — 13으로 가려면 셋을 함께 옮겨야 한다. `.venv`(CPU판)는 1.32.0 그대로다.

**되돌릴 수 없는 것.** `tables`가 든 L2는 1.4.5 이하의 앱 스키마로 검증하면 걸린다(모르는 필드). 옛 판으로 되돌릴 일이 있으면
그 쪽의 OCR을 `enable_table=False`로 다시 돌리거나 필드를 지운다 — 줄은 그대로라 잃는 것은 표 구조뿐이다.
**정정(2026-12-01, v1.5.0 노트 검토).** 1.4.5에서 L2를 스키마로 검증하는 곳은 「검증 결과」 패널(`core/validation.py`) 하나뿐이다 —
옛 판은 그 쪽을 그대로 열고 고칠 수 있고, 패널에만 형식 오류로 뜬다. 그래서 v1.5.0 노트는 《되돌릴 수 없는 변화 없음》으로 적었다.
`enable_table`은 화면·설정에 열려 있지 않다.

**검증(2026-11-29).** 원본 표본 `digidepo_3048008_0025`에서 14행×8열·셀 104개, 셀이 가리키는 줄 96개에 중복·범위 밖 번호 0,
스키마 오류 0(`.venv`, onnxruntime 1.32.0, CPU). `.venv-gpu`(1.26.0, CUDA)에서도 같은 14행×8열·셀 104개이고
탐지기·표 모델의 providers가 CUDA, PaddleOCR GPU 워커 ping 정상(`doctor.py`).

**시험.** `tests/test_ocr_ndlocr_table.py` — 셀→줄 번호 변환과 블록 기준으로 바꾸기, 다른 블록의 줄 빼기, 같은 시작 칸의 셀
고르기, 표→블록 배정, 스키마(표 있는 L2·없는 L2·글을 복사한 셀 거부), 좌표 재조정, 표 없는 쪽에서 모델을 건드리지 않기,
옛 onnxruntime에서 글은 나오고 이유가 남기, 실패를 쪽마다 되풀이하지 않기.

**아직 하지 않은 것.** 화면에서 표를 보이는 일, 표를 HTML·마크다운·TEI로 내보내는 일, 사람이 표 구조를 고치는 일.

---

## D-152: LLM SDK 셋을 큰 판으로 올린다 — Anthropic 사고는 모델에 맞는 형식으로 (2026-11-29)

**상황.** anthropic 0.79·openai 2.21·google-genai 1.63에 머물러 있었다. 셋 다 큰 판이 바뀌었다(2.14·3.60·3.6).
패키지 전체를 한 번에 올리지 않고 묶음으로 나눠 차례로 올리기로 했고(사용자 결정, 순서는 backlog B-087), 이것이 첫 묶음이다.

**결정.**

1. **anthropic 2.14.0·openai 3.60.0·google-genai 3.6.1**(파이썬 3.10은 google-genai 2.33). 이쪽 프로바이더가 쓰는 표면
   (`messages.create`·`models.list`·`chat.completions.create`·`responses.create`·`aio.models.generate_content*`·
   `types.GenerateContentConfig`·`Part.from_bytes`)은 그대로 있다. SDK들이 `httpx`가 아니라 `httpx2` 위에 선다 —
   이쪽 코드는 SDK에 HTTP 객체를 넘기지 않아 영향이 없다(이 저장소가 직접 쓰는 `httpx`는 그대로다).
2. **Anthropic 사고 설정은 모델에 맞춘다**(`AnthropicProvider._uses_thinking_budget`). 4.6 이후 모델(지금 기본
   `claude-sonnet-5` 포함)은 `thinking: {"type": "adaptive"}`만 받고 `budget_tokens`를 400으로 거부한다. 그동안
   사고를 켠 이미지 호출은 언제나 `{"type": "enabled", "budget_tokens": N}`을 보냈다 — SDK와 무관하게 있던 결함이다.
   앞 세대(Haiku 4.5 등)에만 예산 형식을 보내고, 모르는 새 모델은 adaptive로 둔다. 예산 N은 `max_tokens` 여유로 남긴다.
3. **글 호출도 text 블록만 고른다.** `content[0].text`를 읽고 있었는데 현행 모델은 사고가 기본으로 켜져 첫 블록이
   thinking일 수 있다. 이미지 호출이 쓰던 `_text_from_content`를 같이 쓴다.
4. **사고를 《끄는》 일은 건드리지 않았다.** `think=False`면 아무것도 보내지 않는데, 현행 모델은 그때도 스스로 사고할 수
   있다(기본이 adaptive). 끄는 방법이 모델마다 다르다(`disabled`가 400인 모델이 있다) — D-074 《사고 기본 끔》이
   Anthropic 현행 모델에서 글자 그대로는 성립하지 않는다는 뜻이다. 비용 영향을 재고 정하는 일로 남긴다.

**검증(2026-11-29, 실제 호출 — 사용자 승인 3회).** 앱의 라우터로: Anthropic 글(`claude-sonnet-5`, 「서울」)·이미지+사고
(adaptive, 「CTB 2026」) 합계 $0.0004, OpenAI OAuth 프록시 글(`gpt-6.1-sol`, 「서울」). Gemini는 이 PC에 키가 없어
잘못된 키로 요청이 서버까지 가서 인증 오류로 답하는 것까지만 봤다 — **실제 생성은 미검증**. OpenAI 키 경로
(`chat.completions`)와 OpenRouter 판정 경로도 키가 없어 실제 호출은 미검증이다(가짜 클라이언트 시험만 통과).
옛 형식이 400이라는 것은 Anthropic 문서에 따른 것이고 이 세션에서 실패 호출로 재현하지는 않았다.
`.venv-gpu`에도 같은 판을 넣었다.

**시험.** `tests/test_llm_vision_reasoning.py::TestAnthropicVision` — 현행 모델 다섯 이름에 adaptive, 앞 세대에 예산 형식.

---

## D-153: 이 앱은 이 PC 전용이다 — 다른 기기 요청은 전부 거부하고, LLM 키는 요청마다 받을 수 있다 (2026-11-29)

**상황.** 설정을 다시 짜면서 《민감한 정보(키)는 사용자의 브라우저에만 둔다》를 넣으려 했다. 그러려면 서버가
키를 요청마다 받아야 한다. 같은 자리에서 물음이 하나 더 드러났다 — 이 서버를 다른 기기·터널로 열면 그 요청도
같은 프로세스가 받는데, 접속 암호가 없어 주소를 아는 누구나 서고를 읽고 고치고 서버 주인의 키로 LLM을 부른다.

**거친 길(기록).** 처음에는 《원격 요청은 브라우저 키만 쓰고, 설정 경로만 403》으로 만들었다. 서고 전환·백업·복원·
서지 파서의 임의 주소 가져오기 같은 나머지가 그대로 열려 있었고, 사용자가 《서고가 서로 공유되면 안 된다》고
바로잡았다. 접속 암호를 두는 안도 물었으나 고르지 않았다.

**결정.**

1. **원격 요청은 경로를 가리지 않고 전부 403이다**(화면·정적 파일·API·없는 경로 모두, `server.py::_request_credentials`).
   이 앱은 서버를 띄운 PC에서만 쓴다. 다른 기기·다른 사람은 서버 없는 웹 판을 쓴다(자료와 키가 각자 브라우저에만 —
   아직 만들지 않았다). 《위험한 경로만 골라 막기》는 새 라우트가 생길 때마다 빠지므로 목록을 두지 않는다.
2. **로컬 판정은 셋 다 맞아야 한다**(`llm/credentials.py::is_local_request`): 소켓 상대가 루프백 · Host 머리가
   `127.0.0.1`·`localhost`·`[::1]` · 프록시·터널이 남기는 머리(`Forwarded`·`X-Forwarded-*`·`X-Real-IP`·`Via`·`CF-*`·
   `Tailscale-*` 등)가 없음. 같은 PC에서 도는 터널은 소켓 상대가 127.0.0.1이라 첫 조건만으로는 못 가린다.
   Host 검사는 DNS 재바인딩도 막는다. 틀리는 쪽은 《로컬을 원격으로》뿐이다.
3. **uvicorn은 `proxy_headers=False`로 돈다**(`app/__main__.py`). 기본값은 127.0.0.1에서 온 `X-Forwarded-For`를 믿어
   `request.client`를 고쳐 쓴다.
4. **브라우저가 보낸 키가 서버 키를 이긴다.** 요청 머리 `X-CTB-LLM-Credentials`(base64url JSON `{프로바이더: 키}`).
   쿼리로는 받지 않는다. `LlmConfig.get_api_key`가 요청 키 → 환경변수 → `.env` 순으로 본다. 서버는 받은 키를
   저장하지 않는다. 요청 밖(명령줄·시험·스크립트)은 컨텍스트가 없어 예전과 같다. 화면은 `toast.js`의 fetch 감싸기가
   같은 출처의 `/api/`에만 붙인다(키를 넣는 화면은 다음 PR).
5. **요청 키는 섞이지 않고 새지 않는다.** 가용성 캐시·모델 목록 캐시는 요청 키일 때 쓰지 않고, 결과 캐시 열쇠에
   키 출처(지문 해시)를 넣는다. 키를 보낸 요청의 응답 머리·본문(JSON·텍스트·SSE)·로그·폴백 알림·사용 기록에서
   키 값을 `…끝4글자`로 가린다.
6. **《원격이면 서버 키·구독 로그인·개인 키 파일을 쓰지 않는다》는 둘째 방어선으로 남긴다.** 1번이 있어 정상 경로로는
   닿지 않는다. 문이 뚫렸을 때 돈과 한도가 새지 않게 하는 값이다.

**남은 것.**

- **이 PC 브라우저를 통한 요청은 막지 못한다.** 악성 웹사이트가 `http://127.0.0.1:포트`로 보내는 요청은 로컬로
  보인다(이 결정 전부터 있던 문제). Origin 검사는 따로 한다.
- 컨텍스트를 복사하지 않는 스레드에서 LLM을 부르는 새 코드가 생기면 요청 키가 따라가지 않고 서버 키로 돈다.
  지금 그런 자리는 `ocr/llm_ocr_engine.py` 하나이고 `copy_context`를 쓴다.
- 작업 상태에 저장되는 오류문은 저장 시점에 가리지 않는다 — 응답·로그로 나갈 때 가린다.
- `--host 0.0.0.0`로 띄우는 것 자체는 막지 않았다(띄워도 원격 요청은 403이다).
- 실제 브라우저·터널로는 재지 않았다(TestClient와 node 하니스).

**시험.** `tests/test_request_credentials.py` — 원격 전부 403(화면·정적·서고·없는 경로), 로컬 판정 표, 터널 머리,
키가 응답·로그·사용 기록에 없음, 캐시 안 섞임, create_task·to_thread·SSE까지 키 전달, 화면 머리는 같은 출처 `/api/`에만.

---

## D-154: OpenAI 호환 공급자 셋(OpenRouter·LM Studio·호환 주소)과 사용자가 정하는 「자동」 순서 (2026-11-29)

**상황.** 설정에서 LM Studio·OpenRouter(일반 모델)·그 밖의 OpenAI 호환 서버를 쓸 수 있어야 한다. 셋은 주소와
키만 다르고 통신 규약이 같다. 한편 「자동」의 순서는 코드에 박혀 있었는데, 사용자마다 먼저 쓰고 싶은 곳이 다르다.

**결정.**

1. **클래스 하나, 설정표 셋**(`llm/providers/openai_compat_provider.py`). `OpenAiCompatProvider(OpenAiProvider)`가
   `CompatSpec`만 달리해 `openrouter`·`lmstudio`·`openai_compat`이 된다. 모델 목록은 서버가 준 대로 싣고 거르지 않는다.
   이미지 입력 여부는 OpenRouter만 목록에서 알고 나머지는 《모름》(None)이다.
2. **기본 모델을 앱이 정하지 않는다.** 모델을 고르지 않았으면 부르지 않고 《모델을 고르세요》로 실패한다
   (`OPENROUTER_MODEL`·`LMSTUDIO_MODEL`·`OPENAI_COMPAT_MODEL`). 무엇이 붙을지 모르는 서버에 추측한 이름을 보내지 않는다.
3. **새 셋은 기본으로 「자동」에 들지 않는다.** `LLM_AUTO_ORDER`(서고 `.env`, 쉼표로 나눈 id)가 없으면 순서는 예전
   여섯 그대로다. 있으면 그 순서대로 그 목록의 것만 쓴다. 모르는 id는 무시하고 한 번 경고하며, 아는 id가 하나도 없으면
   기본 순서로 돌아간다(비면 자동 호출이 전부 죽는다). claude_cli의 《넘칠 때만》 규칙은 순서를 바꿔도 그대로다.
4. **OpenRouter 키는 하나다.** 일반 모델과 판정 모델(Jev)이 같은 `OPENROUTER_API_KEY`를 쓴다. 판정 경로는 자기
   주소·자기 키 탐색 순서를 그대로 쓴다 — 이 결정으로 바뀌지 않는다.
5. **주소는 저장할 때 검사한다**(`core/env_settings.validate_base_url`): http·https만, 사용자 정보·쿼리·조각·공백 거부.
6. **단가를 모르면 0으로 적고 《단가 모름》을 남긴다.** OpenRouter는 목록의 단가를 쓰고, 나머지 둘은 알 길이 없다.
   `openai_compat`의 과금 표시는 《종량》이다 — 무료로 오해되지 않는 쪽.
7. **JSON 모드를 거부하는 서버에는 그 인자를 빼고 한 번만 다시 부른다.** OpenAI 본가 경로는 그대로다.
8. **Gemini 모델 목록을 API에서 받는다**(5초 제한·10분 기억, 실패하면 손 목록). 손으로 적은 목록이 새 모델을 따라가지
   못했다. 이미지 입력 여부는 API가 주지 않아 손 목록에 없는 `gemini-*`는 《된다》로 본다(추정).
9. **고친 결함:** `OpenAiProvider.call_with_image`가 설정한 기본 모델이 아니라 클래스 상수를 쓰고 있었다.

**남은 것.**

- 실제 서비스(OpenRouter·LM Studio·Gemini 목록)로는 부르지 않았다 — 가짜 클라이언트 시험만.
- 이미지 입력이 《모름》인 모델은 지금 화면의 이미지용 목록에서 빠진다(호출은 막지 않는다). 화면은 다음 PR.
- OpenRouter 목록의 가변 단가 표기는 확인하지 않았다 — 음수면 《단가 모름》으로 둔다.

**시험.** `tests/test_openai_compat_provider.py` — 셋의 주소·키·모델 목록, 모델 없으면 실패, JSON 재시도,
자동 순서(없음·있음·모르는 id·전부 모름), 넘침 전용 규칙 유지, 주소 검증, Gemini 목록과 손 목록 폴백.

---

## D-155: 요청 값의 경로 탈출·다른 출처 요청(CSRF)·내부망 접속(SSRF)을 한 곳에서 막는다 (2026-11-29)

**상황.** D-153으로 다른 기기의 요청은 전부 거부했지만, 감사에서 그것으로 막히지 않는 길이 셋 나왔다.

1. **경로 탈출.** 경로 인자는 `/`만 막혀 있어 `%5C`(역슬래시)·`%2E%2E`·`C:`가 통과했다. 권 id를 조립하는 f-문자열이
   그대로 받아 서고 밖 파일을 읽고 썼다(고치기 전 실측: `GET …/parts/..%5C..%5C…/pages/1/ocr`가 서고 밖 JSON을 200으로 반환).
2. **이 PC 브라우저를 통한 요청.** 악성 웹사이트가 `http://127.0.0.1:포트/api/…`로 보내는 요청은 로컬로 보인다.
   FastAPI는 Content-Type이 없는 본문을 JSON으로 풀어서, 브라우저의 무타입 요청 하나로 JSON 라우트 전부가 실행됐다
   (실측: 무타입 본문 `POST /api/interpretations` 200, 다른 출처 `POST /api/library/quick-start` 200).
3. **서버가 요청이 준 주소로 접속한다.** 서지 파서가 임의 주소를 가져와 내부망·루프백에 닿을 수 있었다.

**결정.** 라우트마다 고치지 않고 **들어오는 문 하나와 파일 이름을 만드는 자리 하나**에서 막는다.

1. **미들웨어 한 곳**(`app/request_guard.py`, `server.py::_request_credentials`가 로컬 판정 뒤에 부른다).
   - 풀린 경로에 역슬래시·제어 문자·`.`·`..` 조각·콜론이 있으면 400.
   - 쿼리와 JSON 본문에서 **이름 칸으로 쓰이는 키**(`part_id`·`doc_id`·`block_id`·`filename` 등)의 값이 폴더 한 칸이
     아니면 400.
   - `Sec-Fetch-Site`가 있으면 `same-origin`·`none`만 통과한다. `same-site`(같은 PC의 다른 포트)도 거부한다.
     예외는 `/api/` 밖 경로를 여는 이동(GET + `navigate`) 하나다 — 다른 곳의 링크로 첫 화면을 여는 것은 막지 않는다.
     그 머리가 없으면, 상태를 바꾸는 요청의 `Origin`이 이 서버 출처(루프백 이름 + 같은 포트)여야 한다.
     둘 다 없으면 통과한다(명령줄·스크립트·시험 — 이 PC의 프로그램은 어차피 서버에 닿는다).
   - `/api/` 아래 상태를 바꾸는 요청에 본문이 있는데 Content-Type이 없으면 415.
2. **경로 조립 한 곳**(`core/safe_path.py`). core의 경로 조립 함수가 이름을 한 칸으로 검사하고 `inside(root, *parts)`로
   결과가 뿌리 안인지 본다. 미들웨어는 첫 그물이고 이것이 마지막 방어선이다(명령줄·새 라우트에서 빠지지 않게).
   기존 서고가 열리도록 **탈출만** 막는다 — 생성 규칙(소문자 등)은 새로 만들 때만 적용한다.
3. **바깥 접속 한 곳**(`core/url_guard.py`). http·https만, 사용자 정보 금지, DNS 답이 전부 공인 주소여야 하고
   (IPv4-mapped·6to4·Teredo 포함) 접속은 검사한 IP로 고정하며(재바인딩 방지) 리다이렉트는 홉마다 다시 본다.
   서지 파서의 접속은 모두 이 문을 지난다. Ollama 조회 주소(`base_url` 쿼리)는 루프백만 받는다.
4. **서고·백업 경로에 UNC(`\\서버\공유`)를 받지 않는다.** 존재 확인만으로 이 PC의 로그인 정보가 그 서버로 나간다.
   연결한 드라이브 문자는 된다.
5. **상태를 바꾸는 GET은 메서드를 바꾸지 않고 표로 고정한다**(`GET_ROUTES_THAT_WRITE`). 1번 규칙이 메서드를 가리지 않아
   다른 출처의 GET도 막힌다. 표에 없는 쓰기 GET이 생기면 시험이 깨진다. WebSocket 라우트가 생겨도 깨진다
   (이 미들웨어는 WebSocket을 거르지 않는다).
6. **같이 고친 것.** 응답의 절대 경로를 상대 경로로, 사전형 주석 일괄 생성의 쪽 수 상한(기본 2,000), 업로드 크기 상한
   (기본 4,096MB), 이체자 사전 삭제의 PowerShell 명령에 경로를 끼워 넣던 것(환경 변수로 넘김), `$`로 끝나는 정규식이
   끝 줄바꿈을 통과시키던 것(`\Z`), git 원격 주소의 `-`·`ext::`·UNC, `paddle_lang` 허용 목록, 버려지던 백그라운드 커밋의 예외 기록.

**바뀌는 동작.**

- 이름에 콜론·역슬래시·`..`가 든 권·사전·개체는 열리지 않는다(한글·공백·점·괄호는 된다).
- 브라우저 밖 도구가 Content-Type 없이 본문을 보내면 415다.
- 서지 파서는 환경의 프록시 설정을 쓰지 않는다(`trust_env=False`) — 프록시를 거쳐야만 바깥에 닿는 환경에서는 실패한다.
- 서고·백업 경로로 UNC를 쓸 수 없다.

**남은 것**(backlog B-088~B-091).

- 같은 PC의 다른 계정·다른 프로그램, TCP 수준 전달(`ssh -L` 등)은 로컬과 구별하지 못한다. 접속 토큰이 있어야 막힌다.
- 해석 가져오기에서 커밋이 훅에 막혀도 200으로 답한다. 인용 마크 커밋이 겹치면 `index.lock` 충돌로 그 커밋이 빠진다(이제 기록은 남는다).
- 백업을 두 번 부르면 옛 백업(`_prev`)이 사라진다. 설정으로 Ollama 주소를 바깥으로 바꿀 수 있다(다른 PC의 Ollama를 쓰는 정상 사용과 겹친다).
- 도우미 안에서 쓰는 GET의 자동 검출, 청크 본문의 크기 상한, 참조 사전 삭제가 휴지통을 거치지 않는 것.
- 실제 브라우저로는 재지 않았다(TestClient에 머리를 넣어 잰 것).

**시험.** `tests/test_path_escape.py`(모든 `/api/` 라우트의 경로·쿼리·본문에 나쁜 값, 서고 안팎 파일 불변),
`tests/test_origin_guard.py`(판정표, 쓰기 GET 표, WebSocket 0개, 화면 fetch의 Content-Type), `tests/test_url_guard.py`.

---

## D-156: D-155에서 미룬 결함을 모두 고친다 — 되돌릴 수 없는 삭제를 없애고, 실패를 감추지 않는다 (2026-11-29)

**상황.** D-155가 B-089~B-091로 남긴 것을 사용자가 《당연히 고쳐야 한다》고 했다. 고치다가 시험 슈트의 구멍도 하나 드러났다.

**결정.**

1. **해석 가져오기는 다 쓴 뒤에 제자리에 놓는다.** 임시 자리(`.ctb-import-tmp/`)에 쓰고 이름 바꾸기로 옮긴다. 실패분은
   지우지 않고 서고 휴지통(`.trash/interpretations/`)으로 옮긴다. 커밋이 훅에 막히거나 git이 없으면 응답의 `git` 칸과
   `X-CTB-Commit-Blocked` 머리로 알린다(COMMIT-BLOCKED-NOTICE와 같은 길).
2. **같은 저장소의 커밋은 차례로 돈다**(`core/git_commit_guard.repo_lock`, 저장소 경로별 잠금). 고치기 전 12스레드 동시
   커밋에서 `config.lock` 충돌을 재현했다.
3. **백업은 세대로 남긴다.** 옛 백업은 `<이름>_prev_<UTC 시각>`으로 이름만 바꾸고 세 세대를 넘는 가장 오래된 것만 OS 휴지통으로
   보낸다. 휴지통이 없는 드라이브(네트워크·USB)에서는 지우지 않고 그대로 둔다 — 그런 곳에서 《휴지통으로 보내기》는 영구
   삭제가 될 수 있다(Windows 셸 동작, 실측 아님). 이 앱이 만들지 않은 폴더는 건드리지 않는다. 복원은 어느 세대에서든 된다.
4. **지우기는 휴지통 길 하나**(`core/recycle.py::discard`). 참조 사전과 이체자 사전 지우기가 이 길을 쓴다. 경로는 명령 글자가
   아니라 환경 변수로 넘긴다.
5. **본문 크기 상한은 읽으면서 센다**(`request_guard.BodySizeLimit`, 순수 ASGI, 가장 바깥). 길이 머리가 없는(chunked) 본문도
   상한을 넘으면 413이다.
6. **쓰기를 하는 GET은 재서 안다.** 모든 GET `/api/` 라우트를 서고 사본에서 불러 파일 트리가 바뀐 것을 모으고, 그것이
   `GET_ROUTES_THAT_WRITE` 표와 정확히 같아야 한다. 이 시험이 표에 없던 다섯을 찾았다(이체자 사전 GET 넷 — 처음 쓰는 서고에
   기본 사전을 복사, `entities/{type}/{id}` — 옛 단위 이관). 시험으로 잴 수 없는 셋은 사유와 함께 따로 적었다
   (`GET_WRITES_NOT_MEASURABLE_HERE`).
7. **LLM 주소 셋(`ollama_url`·`lmstudio_url`·`openai_compat_url`)은 링크 로컬·클라우드 메타데이터 주소를 거부한다.** 내부망은
   그대로 받는다(다른 PC의 Ollama를 쓰는 정상 사용). `ollama_url`은 그 전까지 아무 검사가 없었다(`file://`·`user:pw@` 통과).
8. **시험의 네트워크 차단이 비동기 접속을 놓치고 있었다**(이 결정 전부터). `tests/conftest.py`는 `socket.connect`만 막았는데
   Windows asyncio(Proactor)는 `IocpProactor.connect`로 따로 잇는다. 그 길도 같은 규칙으로 막는다. 이 구멍 때문에 작업 중
   새 시험이 `/api/llm/accounts`를 부르자 이 PC의 Ollama(11434)에 닿았고, Ollama가 클라우드 모델로 넘긴 요청이 402(크레딧
   없음)로 거절됐다. 유료 호출은 없었던 것으로 본다(임시 서고라 `.env`가 없고 환경 변수에도 키가 없다).
9. **같은 PC의 다른 계정·TCP 전달을 구별하는 것(B-088)은 하지 않는다**(사용자 결정 — 이 PC는 계정이 하나다). 접속 토큰
   설계안은 B-088에 남긴다.

**바뀌는 동작.** 백업 폴더 이름(`_prev` → `_prev_<시각>`, 세 세대), 휴지통이 없는 곳에서 이체자 사전을 지울 때 남기는 이름
(`.deleted` → `.deleted-<시각>`), 해석 가져오기 응답의 `git`·`trashed_as` 칸, `ollama_url` 검사.

**남은 것.** 실제 브라우저로 다른 출처 요청 재기. 길이 머리 없는 JSON 본문은 미들웨어의 이름 칸 검사를 받지 않는다(core의
경로 검사는 남는다). 이체자 사전 GET의 기본 사전 복사를 읽기에서 없애려면 D-104 구조를 바꿔야 한다.

**시험.** `tests/test_harden_followup_20261129.py`, `tests/test_origin_guard.py`(쓰기 GET 동적 검출·주소 검사),
`tests/conftest.py`(비동기 접속 차단 — 고치기 전 실패 확인).

---

## D-157: 설정 「LLM 연결」은 ①연결 고르기 → ②키·주소 → ③모델 → ④확인 한 흐름이다 (2026-11-29)

**상황.** 연결이 아홉이 되었고(D-154) 키는 브라우저에 둘 수 있게 되었다(D-153). 옛 설정 화면은 공급자마다 키 줄을 늘어놓고
판정 모델 블록을 따로 두어 《어딜 눌러야 하나》에 답하지 못했다. 사용자 요구: 시각적으로 단순하게, 직접 입력과 드롭다운을
구분, 중계와 자사 전용을 구분, Ollama는 받아 둔 모델만, 민감 정보는 이 브라우저에만.

**결정.**

1. **한 흐름 넷.** ① 연결을 고르면 ②③④가 그 연결의 것으로 바뀐다. 연결은 종류로 묶어 보인다 — 자사 전용(Anthropic·OpenAI·
   Gemini) / 중계(OpenRouter·호환 주소) / 이 PC에서 도는 것(Ollama·LM Studio) / 구독 로그인(OpenAI OAuth·Claude CLI).
   연결 정의는 `src/llm/providers.json` 한 곳(스키마 검증) — 공급자 클래스·설정 화면·웹 판(`web/data/` 사본, `scripts/sync_web_shared.py`)이 같이 읽는다.
   Ollama의 종류는 《구독 로그인》에서 《이 PC》로 옮겼다(로그인 방식 `setup_kind`는 그대로).
2. **키는 기본으로 이 브라우저에 저장한다**(localStorage `ctb.llmKeys`). 《키는 이 브라우저에만 저장됩니다》 한 줄과, 저장된 키가
   있을 때만 보이는 「이 브라우저에서 지우기」. 키 원문은 다시 그리지 않는다(끝 4글자). 서고 `.env`에 저장하는 길은 「고급」으로
   접어 남긴다. 둘 다 있으면 브라우저 키가 먼저다(D-153).
3. **모델 칸은 목록이 있으면 드롭다운, 없으면 직접 입력**이고, 드롭다운에도 「목록에 없으면 직접 입력」이 있다. Ollama는 받아 둔
   모델만 보인다. 이미지 입력 여부를 모르는 모델은 빼지 않고 《이미지 입력 여부 모름》을 단다(작업 화면 「모델」 칸 포함).
4. **기본 모델은 연결마다 ③에서 서고 `.env`에 저장한다.** 새 키 `ANTHROPIC_MODEL`·`OPENAI_MODEL`·`GEMINI_MODEL`, 이미 있던
   `CLAUDE_CLI_MODEL`·`OPENAI_OAUTH_MODEL`·`OLLAMA_TEXT_MODEL`(D-143)을 같은 자리에서 다룬다. 각 공급자의 `default_model()`이 읽는다.
   OAuth와 호환 공급자는 자기 키만 읽어 `OPENAI_MODEL`의 영향을 받지 않는다.
5. **판정 모델은 OpenRouter 칸 안에 있다.** 키 하나에 「일반 모델」과 「판정 모델」(텍스트·텍스트 폴백·이미지) 두 줄. 판정 경로의
   동작과 저장 키는 바뀌지 않았다 — 화면 자리만.
6. **「자동」 순서는 화면에서 위·아래·넣기·빼기로 고친다**(`LLM_AUTO_ORDER`, D-154). 다 빼면 앱 기본 순서로 돌아간다.
7. **긴 설명은 「자세히」로 접는다.** 보이는 것은 단계마다 한두 줄이다.
8. **호환 주소의 상태는 빠진 것을 말한다** — 「주소 필요」·「모델 필요」·연결됨(키는 선택). LM Studio의 과금 표시는 《로컬 무료》,
   단가를 모르는 모델은 《단가 모름》.

**남은 것.**

- 모델 목록(`/api/llm/models`)은 연결을 하나씩 차례로 조회한다 — 검증 환경에서 처음 50초, 캐시 뒤 3.5초. 화면은 목록 없이 먼저
  뜨고 이름을 바로 넣을 수 있게 했다. 동시 조회로 바꾸는 것은 따로(B-092).
- 실제 키로 목록 받기, 실제 Ollama 로그인·모델 받기, OAuth 시작은 화면에서 누르지 않았다(단추와 칸이 그려지는 것까지).
- 판정 드롭다운의 긴 모델 이름은 칸 폭에서 잘려 보인다.

**시험.** `tests/test_llm_connections_js.py`(묶음·드롭다운/직접 입력·Ollama 받은 모델만·브라우저 키 저장/지우기·키 미표시·자동 순서
문자열·《모름》 표시·이스케이프·기본 모델 저장·호환 주소 상태). 화면은 headless Chrome으로 단추를 눌러 확인했다(격리 서버).

---

## D-158: 웹 서버 묶음을 올린다 — 라우트를 훑는 시험은 한 곳에서 (2026-11-29)

**상황.** B-087의 둘째 묶음(순서 2→3→1→4 가운데 3). starlette 0.52.1·fastapi 0.129.0·uvicorn 0.40.0이었다.

**결정.**

1. **starlette 1.10.0·fastapi 0.165.0·uvicorn 0.55.0**으로 올린다(파이썬 3.10 갈래는 1.7.0·0.162.5·0.54.0 — 셋 다 최신 판이 3.11
   이상을 요구한다). 전이 의존은 httptools 0.7.1 → 0.9.0 하나다. OCR 스택과 공유하는 것(numpy·protobuf·pyyaml·typing-extensions·
   setuptools·pillow)은 움직이지 않았다. uvicorn 0.55.0은 나온 지 하루 된 판이다 — 문제가 보이면 0.54로 내린다.
2. **라우트를 훑는 시험은 `tests/route_list.py`만 쓴다.** fastapi 0.137부터 `app.routes`가 평평한 목록이 아니라 `include_router`로
   붙인 라우터가 경로 없는 한 칸으로 남는다. 그 탓에 올리자마자 `test_path_escape.py`의 라우트 목록이 **빈 목록**이 되어 2,005건이던
   시험이 460건으로 줄고도 초록이었고, 《WebSocket 라우트가 없다》 시험은 무엇이 있든 통과하게 됐다. 이제 `/api/` 라우트가 200개
   미만으로 잡히면 그 자체로 실패한다.
3. **D-155의 415(무타입 본문 거부)는 남긴다.** fastapi 0.132부터 `strict_content_type`이 기본이라 FastAPI가 푸는 본문은 무타입이면
   422다. 그러나 해석 가져오기처럼 `request.body()`를 직접 읽는 라우트에는 걸리지 않는다.
4. **`proxy_headers=False`도 그대로 둔다**(D-153). uvicorn 0.53부터 `forwarded_allow_ips` 기본이 루프백이지만 `proxy_headers` 기본은
   여전히 참이라, 같은 PC의 터널이 보낸 `X-Forwarded-For`를 믿게 된다.

**바뀌는 동작.** 접근 기록이 경로를 퍼센트 인코딩된 원문 그대로 적는다(uvicorn 0.55).

**확인.** 빠른 계층 4,461 통과(올리기 전후 같음). 격리한 실제 서버를 전후 판으로 띄워 같은 18항목(화면·정적·서고·PDF 올리기·받기·
SSE·원격 403·전달 머리 403·다른 출처 403·무타입 415·`%5C`·`%2E%2E` 400)의 상태 코드·머리가 같았다.

**남은 것.** 3.10 갈래는 돌려 보지 않았다. 사용자가 쓰는 `.venv-gpu`는 병합 뒤에 맞춘다. `app.routes`를 직접 훑는 새 시험을 쓰면
같은 구멍이 다시 생긴다 — `tests/route_list.py`를 쓴다.

---

## D-159: API 키 세 회사의 기본 모델을 현행 세대로 올린다 — 옛 이름은 남긴다 (2026-11-29)

**상황.** 사용자 지시: 《LLM 3사 연결 모델 예시가 너무 옛날 모델이니까 전부 최신 버전 모델명으로 올려줘》.
연결 정의(`src/llm/providers.json`, D-157)의 기본이 `claude-sonnet-5`·`gpt-5.4-mini`·`gemini-2.5-flash`였다.

**결정.**

1. **기본 모델**: Anthropic `claude-sonnet-5-5`, OpenAI `gpt-6.1-terra`, Gemini `gemini-4-hydrogen`. 근거는 2026-11-29에 읽은
   공식 문서 — platform.claude.com 모델 개요·가격(현행 넷 fable-5-2·opus-5-5·sonnet-5-5·haiku-5-5), developers.openai.com
   모델 표(gpt-6.2-astra $8/$40·gpt-6.2-sol $2/$10·gpt-6.1-terra $1/$5·gpt-6-luna $0.1/$0.5), aistudio.google.com 모델·가격
   (Gemini 4 넷 모두 Text·Image·PDF 입력, 3.8-flash는 《previous-generation》). OpenAI는 옛 기본(mini)과 같은 가격대이면서
   이미지 판독에 맞는 terra를, Gemini는 일상용인 hydrogen을 골랐다.
2. **손 목록(API를 못 부를 때의 폴백·단가 힌트)에 현행 세대를 앞에 넣고 옛 모델은 지우지 않는다.** 서고 `.env`의
   `ANTHROPIC_MODEL`·`OPENAI_MODEL`·`GEMINI_MODEL`에 옛 이름이 적혀 있을 수 있다. 단가는 공식 가격 페이지 값이다 —
   Gemini carbon·argon(12/1)·3.8-flash(2027-01-01)처럼 인상이 예고된 것은 오른 뒤 값을 적었다(예산은 높게 잡는 쪽이 덜 위험).
3. **Gemini 3 이후는 사고를 단계(`thinking_level`)로 보낸다**(`GeminiProvider._build_thinking_config`). 그전에는 사고 끔에
   `thinking_budget=0`을 보냈는데, google-genai 3.6.1의 설명은 《Gemini 3.5부터 thinking_budget은 지원하지 않고 설정하면
   사용자 오류》이고 공식 사고 문서는 `thinking_level`만 적는다. 새 기본 hydrogen에서 OCR 기본 경로(사고 끔)가 통째로 죽을
   자리였다. 끔 → `minimal`(3.8 이전 Flash 계열) 또는 `low`(Gemini 4·3.8-flash·Pro — 끌 수 없고 low가 최저), 켬 → `high`
   (표의 모든 3·4 세대가 받는다). 2.5 이하는 예전 그대로 예산.
4. **OpenAI 목록 거르개에 `gpt-6`을 더했다**(`OpenAiProvider._MODEL_KEEP`). `^(gpt-5|gpt-4.1|o[1-9])`라 API 목록을 받는 순간
   gpt-6 세대가 통째로 빠지고 새 기본이 드롭다운에 없었다. 추론 강도는 그대로 맞다 — gpt-6 세대에 minimal이 없어 끔은 `low`.
5. **Anthropic은 고칠 분기가 없었다.** 현행 넷은 adaptive이고 `_uses_thinking_budget`의 앞 세대 이름에 걸리지 않는다.

**고치지 않은 것.** 옛 판 기록(user-guide의 v1.4.3 서술, 이 파일의 앞 결정)·시험 픽스처의 옛 이름(무엇을 재는 시험인지가
모델 이름과 무관한 것). 라우터 docstring의 예시 표기도 그대로다.

**미검증.** 실제 호출은 하지 않았다(비용 승인 없음) — 가짜 객체로 인자만 쟀다. Gemini 4가 `thinking_level: high`·`low`를
실제로 받는지, `thinking_budget`을 실제로 거부하는지는 문서·SDK 설명에 따른 것이다. gpt-6 세대의 Chat Completions
`reasoning_effort` 수용도 모델 표의 단계 목록에 따른 것이다.

**시험.** `tests/test_llm_vision_reasoning.py::TestGeminiThinkingConfig`(3·4 세대 단계, 고치기 전 실패 확인)·
`TestOpenAiVisionKwargs`(gpt-6 세대 강도)·`TestAnthropicVision`(haiku-5-5 adaptive),
`tests/test_openai_compat_provider.py::test_openai_list_keeps_gpt6_generation`(고치기 전 실패 확인),
`tests/test_llm_provider_catalog.py::test_vendor_defaults_are_current_generation_and_in_hand_lists`.

## D-160: Anthropic 《사고 끔》을 모델마다 맞게 보낸다 — 필드를 빼는 것은 끄기가 아니다 (2026-11-30)

> 2026-12-22 추가: Opus 5.6·Sonnet 5.6도 사고를 끌 수 없어 `effort_low`에 넣었다(웹 판 표도 같이). 텍스트 `call`도 이미지
> 경로처럼 JSON이 잘리거나 비면 오류를 낸다. 기본 모델은 바꾸지 않았다.

**상황.** D-159 5항은 《Anthropic은 고칠 분기가 없었다》고 적었지만, 그것은 사고 **켬**만 본 판단이었다.
`_vision_create_kwargs`는 think=False/None이면 사고 설정을 아무것도 보내지 않았고, 텍스트 `call`은 아예 보내지 않았다.
공식 사고 문서(platform.claude.com/docs/en/build-with-claude/thinking 「Configuring thinking」 표, 2026-11-30 확인)상
5 세대 이후 모델은 `thinking` 필드가 없으면 adaptive 사고가 켜지고, 사고 토큰은 max_tokens와 요금에 들어간다.
새 기본 `claude-sonnet-5-5`(D-159)에서 OCR 기본 경로(사고 끔, D-074)가 실제로는 사고를 하고 있었고, max_tokens가
빠듯하면 글이 잘리거나 빈 답이 될 자리였다.

**결정.** 《사고 끔》(think가 None/False)일 때 보낼 값을 표 하나(`src/llm/anthropic_thinking_off.json`)로 두고
`AnthropicProvider.thinking_off_config(model)`이 읽는다. 비전·텍스트 두 경로가 같이 쓴다.
Sonnet 5.5 → `thinking: {"type": "between_tools"}`("disabled"는 400, 맨 앞 사고만 끈다 — effort high 이하에서만 받는데
이 앱은 Anthropic에 effort를 올려 보내지 않는다). Haiku 5.5·Opus 5·Sonnet 5·Opus 4.8/4.7/4.6·Sonnet 4.6·Opus/Sonnet/Haiku 4.5
→ `{"type": "disabled"}`. Opus 5.5·Fable 5/5.1/5.2·Mythos 5/5.1/5.2/Preview는 끌 수 없어(between_tools·disabled 모두 400)
`output_config: {"effort": "low"}`로 깊이만 낮춘다(effort 문서). 표에 없는 이름에는 아무것도 보내지 않는다 — 틀린 값은
400으로 호출이 통째로 죽는다. 이름은 날짜 접미를 떼고 **정확히** 맞춘다(`claude-sonnet-5`가 `claude-sonnet-5-5`의 머리라
접두어로 맞추면 Sonnet 5.5에 400이 간다). 표를 파일로 둔 것은 웹 판(`web/js/llm.js`)도 같은 표로 고치고 대조 시험이
같은 파일을 읽게 하려는 것이다. think=True 경로(adaptive·옛 세대 budget)는 바꾸지 않았다.

**API 판.** 서버 쪽은 SDK `anthropic` 2.14.0(uv.lock)이 `anthropic-version: 2026-10-21`을 보내고, effort 문서의 예시도 그 판이다.
`2023-06-01`(웹 판이 직접 보내는 머리)에서 `output_config`를 받는다는 명시 문장은 찾지 못했다 — 판 문서는 《기존 판에도
선택 입력을 더할 수 있다》고 하고 2026-10-21의 바뀐 점에 output_config가 없으므로 받을 것으로 **추정**한다(미검증).

**미검증.** 실제 호출은 하지 않았다(가짜 클라이언트로 인자만 쟀다).

**시험.** `tests/test_anthropic_thinking_off.py`(표의 이름마다 기대 인자, 날짜 접미, 모르는 이름, 비전·텍스트 경로 —
고치기 전 72 실패·2 통과 확인).

## D-161: 웹 판 Anthropic 호출 — 사고를 모델별로 끄고 API 판을 2026-10-21로 (2026-11-30)

**상황.** 웹 판(`web/js/llm.js`)은 Anthropic 요청에 thinking 필드를 보내지 않았다. 공식 문서(thinking 「Configuring
thinking」 표)상 현행 모델은 필드가 없으면 adaptive 사고가 켜진다(기본 effort high) — 사고 토큰이 max_tokens·요금을 먹어
판독 글이 잘릴 수 있다. 로컬 앱은 D-160이 같은 표로 고쳤다.

**결정.**

1. `anthropicThinkingOff(model)`: Sonnet 5.5 → `thinking: {type: "between_tools"}`(disabled는 400), Haiku 5.5·Opus 5·
   Sonnet 5·Opus 4.8/4.7/4.6/4.5·Sonnet 4.6/4.5·Haiku 4.5 → `{type: "disabled"}`, Opus 5.5·Fable·Mythos(끌 수 없음) →
   `output_config: {effort: "low"}`, 모르는 이름 → 아무것도 보내지 않는다. 이름은 날짜 꼬리를 떼고 세대·판이 정확히 같을 때만
   (접두어로 고르면 `claude-sonnet-5`가 sonnet-5-5를 잡는다).
2. **API 판 `anthropic-version`을 2023-06-01 → 2026-10-21로**(SDK 2.14.0과 같게). versioning 문서상 2026-10-21에서 Messages가
   바뀐 것은 assistant의 document 블록·user text의 citations·temperature/top_p/top_k가 400이 된 것뿐이고, 웹 판은 셋 다 보내지
   않으며 응답 모양은 같다. 사고 끄기 필드가 옛 판에서 받아들여지는지는 문서로 확인되지 않았다.

3. **표는 로컬 정본(`src/llm/anthropic_thinking_off.json`, D-160)과 같은 이름 목록을 옮겨 둔다.** 처음에는 세대 규칙(정규식)으로
   골라 표에 없는 `claude-mythos-1`·`claude-fable-6`에도 effort low를 보냈고 앞뒤 공백을 정리하지 않았다 — 대조 시험이
   이것을 잡아(고치기 전 실패 확인) 로컬과 같은 정확 일치로 바꿨다. 웹 판은 정적 배포라 그 JSON을 읽지 못한다.

**미검증.** 실호출은 하지 않았다(요청 모양만 시험).

**시험.** `tests/test_web_static.py::test_anthropic_request_turns_thinking_off_per_model`(고치기 전 실패 확인 — 함수 없음,
판 2023-06-01), `::test_web_anthropic_thinking_off_matches_local_table`(표의 19개 이름 × 그대로·날짜 꼬리·대문자·공백,
표에 없는 가까운 이름 15개 — 로컬 `thinking_off_config`와 같은 값).

## D-162: 웹 판 정리본 (.md) — 줄 상자로 문단·제목을 살리고, 글자는 잃지 않고, 못 한 쪽은 알린다 (2026-12-01)

**번호에 대해.** 커밋 aee380c 제목의 「(D-161)」은 오기다 — D-161은 웹 판 Anthropic 사고 끄기이고, 정리본은 이 항목이다
(커밋 제목은 고치지 않는다).

**무엇.** 웹 판 내보내기 「정리본 (.md)」(`web/js/mdclean.js`, DOM 없는 순수 함수, AI 없음)이 OCR 줄 상자(좌표·높이)만 보고
레이아웃 개행을 걷어 문단을 잇고, 머리말·쪽 번호를 걷고(지우기·[p.N] 표지·그대로), 제목을 `#`로 살린다. 세 커밋이다.
- aee380c: 가로 쪽의 문단·제목·머리말·쪽 번호, 줄 이음 띄어쓰기를 문서 안 증거(붙인 꼴·띄운 꼴 수, 없으면 1~2자 조사·어미
  꼴)로 정함, 펼침 스캔 나누기, 「AI로 다듬기」(내 키 연결, 돌아온 글자열을 규칙 결과와 견줘 다르면 사람이 고름).
- 5ae6fff: 세로쓰기(열 좌표를 90° 돌려 같은 규칙)·2단 조판·줄 상자 없는 쪽(글 길이로 판정)도 잇는다. 잇지 못한 쪽 알림을
  알림 맨 앞에 둔다.
- 11467d3: 표본 9개 쓸기(아래)에서 찾은 원인 묶음 G1~G10을 일반 규칙으로 고침. 쪽 아래 작은 글자 각주는 문서 끝 「각주」
  묶음으로 쪽 표지와 함께 옮기고, 글이 거의 빈 쪽은 앞에 알린다.

**왜.** 내보낸 .md가 줄마다 강제 줄바꿈(「  」)이라 다른 도구·LLM에 넣으면 문단이 깨졌다(사용자 파일 585줄). LLM으로 다듬으면
글자를 바꿀 위험과 비용이 있어 기본은 규칙으로, LLM은 선택으로 뒀다.

**약속 — 규칙은 글자를 잃지 않고, 못 한 쪽은 알린다.**
1. 세 모드 모두 「정리본의 글자 + 지운 머리말·쪽 번호 = 원래 글자」(다중집합, `plainOf`가 공백·`#`·[p.N]·「# 각주」 줄을 뺌).
   쓸기 시험은 모든 시험에서 세 모드를 단언한다(`tests/test_web_static.py::_md_modes`).
2. 판정하지 못한 쪽(잇지 못한 쪽, 글 길이로 판정한 쪽, 글이 거의 빈 쪽 `report.sparse`)은 조용히 두지 않고 알림 맨 앞에
   쪽 번호와 「AI로 다듬기」 권유를 띄운다(`summarizeReport`).

**쓸기 요약(2026-12-01, 표본 A~I).** 9개 모두 세 모드 글자 다중집합 그대로, 남은 강제 줄바꿈 0.
| 표본 | 결과 |
|---|---|
| A 사용자 파일(일본어, 글만) | 강제 줄바꿈 7곳 → 0, 절 제목 一·二·四, 문장 끝 뒤 「(6)」은 새 문단 |
| B 中丸 2023(세로 2단) | 절 제목을 잡음 |
| D 木下 2023(세로, 책등 제목) | 책등 제목 상자를 빼고 단 나눔 |
| E 묶음 스캔(일본어) | 같은 크기 번호 제목, ①~④ 항목이 각각 한 문단 |
| F 钱玄 校勘学(중국어 가로) | 쪽 전체 들여 쓴 인용에서 문단 67 → 34 |
| G 권오돈 1960(국한문) | 쪽 번호 [42]~[44], 빈 쪽 알림 |
| H 정구복 1996 | 머리말에 붙은 쪽 번호 6~8, 각주 12개 묶음, 쪽을 넘는 본문 이음 |
| I 송재용 1996 | 번호 제목, 각주 14개 묶음 |
C는 변화 없음. 회귀 대조 J(가로 실물 다섯, 5ae6fff와 바이트 대조)에서 각주 구역이 제목을 삼키던 것(자료집 「4.」「5.」,
현동 「Ⅲ」)과 본문 끝 줄을 각주로 보내던 것을 찾아 고쳤다 — 번호 없는 각주 머리 줄도 작은 글자여야 하고, 구분선 간격은
줄 높이보다 넓어야 한다. 제목 수·쪽 번호 값은 다섯 모두 그대로이고 김미선은 쪽 번호 1 → 16(머리말에 붙은 번호).

**넘김(규칙으로 못 함).** 엔진이 상자를 만들지 않은 쪽 번호, 엔진이 잘못 읽은 쪽 번호(「1277」), 바랜 활자, 순한글 카드로
읽어 한자가 빈 줄(빈 쪽 알림으로 대신), 표 안 칸 줄(이어 붙음), 교감주가 본문 열에 섞인 펼침 스캔(위경천전). 이것들은
「AI로 다듬기」나 판독 카드를 바꿔 다시 읽는 자리다.

**시험.** `tests/test_web_static.py`의 `test_mdclean_*`(11467d3에서 11개 — 5ae6fff 코드에서 11개 모두 실패 확인)와
`test_mdclean_*`·`test_md_*` 기존 시험. 규칙 설명의 정본은 `web-dev/README.md`의 「깔끔한 마크다운」 항목.

### 덧붙임(각주, 2026-12-01)

**무엇.** 각주 묶음의 각주를 마크다운 각주로 낸다(7cded91). 본문 참조는 `[^7]`, 정의는 `[^7]: …`로 쓴다. 정의 뒤의
번호 없는 문단은 4칸 들여 같은 각주에 붙인다. 각주 머리 꼴은 「7)」「(7)」「7.」「注7」「*7」이다. 「7.」은 뒤에 글자가
있어야 머리로 본다 — 현동에서 인용 쪽수(「10.」「1.」)만 남은 줄이 머리로 잡혀 번호 차례가 깨졌다.

**짝 규칙.**
- 본문 참조 후보: 글자·문장부호 바로 뒤에 공백 없이 붙은 「N)」(위첨자를 한 줄로 읽은 꼴), 그리고 같은 줄에 붙은
  작은 숫자 상자(본문 높이 0.7배 미만)다.
- 번호가 문서 하나로 이어지면 「앞 참조보다 큰 N, 그리고 각주 머리 목록에 있는 N」만 받는다.
- 쪽이 바뀌며 번호가 줄거나 같아지면 쪽마다 다시 시작하는 각주로 보고, 키에 쪽을 붙인다(`[^p6-7]`). 이때는 앞에서
  짝지은 각주 뒤의 첫 같은 번호만 받는다(그 사이 건너뛴 각주는 5개 이하).
- 본문에 우연히 붙은 「3)」 하나가 뒤 번호를 모두 막거나 엉뚱한 각주를 잡지 않게 하려는 것이다.

**참조로 보지 않는 자리.** 다음 자리의 「N)」은 참조로 보지 않는다.
- 앞이 숫자인 자리(「1998)」 — 해·쪽 수다).
- 앞이 「(」인 자리(「(3)」 목록).
- 숫자 범위의 끝(「(918~935)」「pp.140-142)」).
- 공백 뒤 「1) 2)」 목록.

**짝 못 지은 각주는 평문.** 마크다운은 참조 없는 정의를 그리지 않고 숨긴다. 그래서 짝 못 지은 각주는 「각주」 아래
평문 「N) …」으로 남기고, 알림에 「각주 k개 중 m개만 본문과 짝지음」을 넣는다. 짝이 하나도 없으면 전처럼 쪽 표지 +
평문 묶음을 낸다. 짝지은 각주는 본문 참조로 이어지므로 쪽 표지를 뺀다. 「표시」 모드에서만 정의 앞에 `(p.N)`을 둔다.

**글자 보존(약속 1).** `plainOf`가 `[^키]`·`[^키]:`·정의 앞 `(p.N)`을 걷는다. 원래 번호 토막(「7)」「(7)」「注7」)은
`plainOf`에서 되살리지 않는다 — 키만 보고는 원래 꼴을 알 수 없다. 대신 바꾼 토막을 `report.footnoteMarks`에 두고,
지운 머리말·쪽 번호처럼 지운 글자로 센다. 시험 도우미 `_md_modes`가 세 모드 모두 이 셈으로 단언한다.

**「AI로 다듬기」 지시문.** `web/js/llm.js`에 한 줄을 더했다: 각주 참조 `[^7]`과 `[^7]:` 정의를 그 자리·그 모양 그대로
둔다. 지우거나 옮기면 각주가 본문과 끊긴다.

**실측.** 「표시」 모드에서 참조 앞 마지막 `[p.X]`와 정의의 `(p.X)`를 대조했다. 짝지은 각주는 같은 쪽 아래에 있어야 한다.
| 표본 | 각주 | 짝 | 같은 쪽 |
|---|---|---|---|
| 정구복 1996 | 9 | 6 | 6 |
| 송재용 1996 | 10 | 10 | 10 |
| 현동 | 12 | 3 | 3 |
| 자료집 | 38 | 38 | 38 |
| 신상후 | 33 | 31 | 30(+1) |
| 김미선 | 10 | 10 | 10 |
| 위경천전 | 93 | 4 | 4(쪽별 키) |
- 신상후 13은 쪽 끝 줄의 참조가 다음 쪽 각주로 넘어간 조판이라 맞다.
- 정구복 6개와 김미선 10개는 내용으로도 맞다. 잘못 짝지은 것은 0이다.
- 짝 못 지은 각주는 대개 본문 참조를 OCR이 잃은 자리다.
- 각주 구역이 없는 표본(사용자 파일 A — 글만 있는 쪽의 「(6)」, C~G·中丸)은 바뀐 것이 없다.
- 14개 표본 모두 세 모드에서 글자가 보존된다.

**시험.** `tests/test_web_static.py`의 다음 다섯은 47148d9 코드에서 모두 실패를 확인했다.
- `test_mdclean_footnotes_become_markdown_footnotes`
- `::test_mdclean_unpaired_footnotes_stay_plain_and_are_reported`
- `::test_mdclean_footnote_numbers_restarting_per_page_get_page_keys`
- `::test_mdclean_footnote_heads_of_other_forms`
- `::test_mdclean_small_number_box_on_same_row_is_footnote_reference`

### 덧붙임(미주·「(N)」 참조, 2026-12-01)

**무엇.** 글 끝 미주를 쪽 아래 각주와 같은 규칙으로 잇는다. 대상은 「註」 아래 (1)~(N) 같은 미주이고, 본문의 붙은
「(6)」도 참조로 받는다.

**미주 구역.** 「註·注·주·각주·미주·Notes」 홀로 줄 바로 뒤의 문단들이 대상이다. 이 문단들이 줄 머리 「(N)」「N)」「注N」으로
시작해 1(또는 2)부터 차례로 이어질 때만 미주로 본다. 조건은 셋이다: 셋 이상, 올라가는 걸음이 80% 이상, 그리고 앞
미주보다 작거나 셋 넘게 건너뛴 번호는 앞 미주의 다음 문단으로 본다. 「(N)」은 본문 개요 번호(「(1)恩頼堂蔵…」)와 꼴이
같으므로, 이 차례가 미주를 가려내는 유일한 근거다. 글만 있는 쪽에서는 꽉 찬 줄에 「註」가 이어 붙었으므로, 「註」
다음 줄이 미주 번호면 「註」를 제목으로 세운다. 앞 미주가 문장 끝 없이 꽉 차게 끝나 다음 미주가 이어 붙은 자리는 줄
머리 표지에서 다시 나눈다.

**참조 「(N)」.** 조건은 다음과 같다.
- 글자·문장부호 바로 뒤에 붙은 「(N)」이어야 한다.
- N이 정의 목록에 있어야 한다.
- 미주 묶음은 앞 참조보다 큰 차례여야 하고, 미주 머리 앞 본문에서만 찾는다.

다음은 꼴이 달라 걸리지 않는다: 숫자 아닌 괄호(「(年代不詳)」), 네 자리 해, 범위(「(1513~1577)」), 공백 뒤 「(2)」.

**줄 머리 표지.** 개요 번호 「(6)」이 꽉 찬 앞 줄에 이어 붙으면 「…古註千字文(6)宮内庁…」가 되어 참조 꼴이 된다.
처음 구현은 이것을 미주 6과 짝지었다(사용자 파일, 실측에서 잡음). 그래서 이은 줄이 번호로 시작하면 그 앞에 사용
영역 표지(U+E002)를 둔다. 이 표지는 참조 정규식의 앞 글자 조건(글자·문장부호)에 걸리지 않고, 짝짓기 뒤 걷는다.
짝 못 지은 미주는 제자리(「註」 아래)에 평문으로 남는다.

**실측.**
- 사용자 파일: 미주 29개를 가려냈다(1~29, 25 되풀이, 26 빠짐). 짝은 0이다. 본문에 참조 표지가 하나도 없다 — OCR이
  위첨자 번호를 잃었다. 「註」는 제목이 되었고 미주는 한 문단씩 나뉘었다. 개요 「(1)~(7)」은 그대로다.
- 다른 표본 13개(현동·자료집·김미선·신상후·위경천전·정구복·송재용·C~G·中丸)는 세 모드 출력이 8f42ae7과 바이트까지 같다.
- 시험: `tests/test_web_static.py::test_mdclean_endnotes_under_chu_heading_link_paren_refs`,
  `::test_mdclean_paren_refs_exclude_years_ranges_and_words` — 8f42ae7 코드에서 둘 다 실패를 확인했다.

**작업 화면 칸 폭(같은 날, 정리본과 별개).** 웹 판 작업 화면 세 칸 사이의 구분선 둘로 폭을 바꾼다.
- 최소 폭은 목록 160 / 그림 300 / 글 280이다. ←→로도 바꾸고, 두 번 누르면 기본값이며, 폭은 localStorage `ctb-web.split`에 기억한다.
- 그림은 끌기가 끝난 뒤 한 번 다시 그린다. 760px 이하에서는 구분선을 숨긴다.
- 시험: `::test_work_columns_have_two_draggable_separators`, `::test_work_splitter_script_limits_keys_memory_and_redraw`.

### 덧붙임(인용 블록·보수적 제목, 2026-12-01)

**왜.** 사용자 보고 — 블록 인용이어야 할 덩어리가 제목(##)으로 들어갔다. 들여 쓴 인용의 첫 줄이 가운데쯤 홀로 선
줄로 보이면 「가운데·홀로 줄」 규칙이 제목으로 받았다. 놓친 제목은 문단으로 남지만 잘못 단 제목은 글의 뼈대를 어지럽힌다.
그래서 애매하면 문단으로 둔다.

**무엇.**
- 인용 블록 `> `: 줄 상자가 있는 쪽에서 본문 단 왼쪽보다 1.5자 이상 들여 쓴 줄이 두 줄 이상 붙어 있으면 후보다.
  - 아래를 모두 갖춰야 인용이다.
    - 앞뒤 줄 하나가 한 자 이상 더 왼쪽에 있다. L이 흔들려 문단 전체가 들어가 보인 것을 거른다.
    - 줄의 2/3 이상이 왼쪽 끝 한 자 안에 모인다. 흩어진 참고문헌·도식을 거른다.
    - 줄 절반 이상이 번호 꼴로 시작하지 않는다. 목차를 거른다.
    - 같은 높이에 다른 상자가 없다. 표의 칸을 거른다.
    - 좁거나(절반 넘는 줄이 단 끝에 못 미침) 작거나(높이 중앙값 0.92배 미만) 둘 다 아니면, 같은 쪽에 같은 들여쓰기 덩어리가 셋 미만이다. 셋 이상이면 내어쓰기 목록이다.
  - 글자가 둘 미만인 조각 줄은 넣지 않는다.
  - 0.92배는 줄마다가 아니라 덩어리 중앙값으로 잰다. 줄마다 재면 OCR 상자 높이가 흔들려 인용 한가운데가 끊겼다.
- 인용 안 줄은 제목 후보에서 빠진다. 문단 잇기 규칙은 그대로 쓰되, 「꽉 찬 줄」은 인용 오른쪽 끝, 들여쓰기는 인용 왼쪽 끝으로 잰다.
- 시구(마지막 줄을 뺀 줄의 절반 미만이 인용 끝까지 감, 또는 세 줄 이상이 모두 단 폭 60% 안)는 줄 끝 두 칸으로 줄바꿈을 지킨다.
- 인용과 본문은 서로 잇지 않는다. 코드블록은 쓰지 않는다. `plainOf`가 줄 머리 `> `를 걷는다.
  - 원문 줄 머리의 `>`는 escapeStart가 `\>`로 막아 두므로 함께 걷히지 않는다.
- 제목: 가운데 놓였을 뿐 크지 않은(1.3배 미만) 줄이 본문보다 작거나(0.92배 미만) 문장부호(。．.,、!?」』")로 끝나면 제목 후보가 아니다.

**실측(세 모드, 613846f와 대조).**
- 제목 목록은 14개 표본 모두 그대로다. 줄어든 제목이 없어 하나씩 판정할 것은 없었다.
- 사용자 파일 A·中丸·D·G·H·I·자료집·위경천전은 바이트까지 같다.
  - 中丸 표본 석 쪽에는 1.5자 넘게 들여 쓴 덩어리가 없다(들여 쓴 줄은 문단 첫 줄과 절 제목뿐).
  - 자료집의 목차·참고문헌은 위 조건에 걸러졌다.
- 인용으로 바뀐 곳:
  - 谷光 1984: 3곳(『翠雲亭』 한문 기록, 문일평 번역문, 伊藤 시 — 마지막은 OCR이 깨진 줄)
  - 金允植 논문(E): 4곳(일기 한문 인용 셋, 독립청원서 전문)
  - 王念孫 교감(F): 1곳
  - 현동: 28곳(번역 시, 줄바꿈 유지)
  - 김미선 2023: 2곳(학습자 예문)
  - 신상후 2015: 4곳(현토 예시 둘, 문답 인용, 본문 사이에 들어온 각주 글 하나)
- 세 모드 모두 글자를 그대로 지킨다. 각주 짝 수도 그대로다.
- 시험: `::test_mdclean_indented_narrow_block_is_blockquote_not_heading`, `::test_mdclean_verse_quote_keeps_line_breaks`,
  `::test_mdclean_single_inset_line_is_not_blockquote`(셋은 고치기 전에 실패),
  `::test_mdclean_inset_numbered_list_and_hanging_entries_are_not_blockquotes`,
  `::test_mdclean_inset_block_without_left_neighbour_is_not_blockquote`,
  `::test_mdclean_centered_small_or_sentence_line_is_not_heading`.
  - 뒤의 셋은 규칙(번호 목록·되풀이·왼쪽 대비·작은 가운데 줄)을 하나씩 끈 판에서 실패하는 것을 확인했다.

### 덧붙임(엔진 줄 종류로 구조 정하기 — 세로쓰기·일본어 판면, 2026-12-01)

**왜.** 사용자 파일 「right_page 합치기.pdf」(山崎誠 「本邦旧伝注千字文攷」, 세로 2단·표·할주·미주 12쪽)의 정리본이 망가졌다.
- 8쪽 표가 638자 제목이 됐다.
- 큰 제목이 본문 뒤로 갔다.
- 본문 개요 목록이 「각주」로 갔다.
- 할주(割注)가 본문에 섞였다.

좌표 규칙(제목·쪽 각주 구역·인용)은 한국어 가로 논문에 맞춰 만들었다. 판면마다 규칙을 더하는 방식은 끝이 없다. 그래서 구조를
판정할 근거가 있는 판정자에게 넘긴다(사용자 결정): **AI 이름표 > 엔진 줄 종류 > 좌표 규칙**. 순한글 엔진은 줄 종류를 주지
않으므로 한국어 가로 논문에서는 좌표 규칙이 그대로 유일한 판정자다. 출력은 d2e8855와 바이트까지 같다(회귀 스크립트가 단언).

**무엇.**
- 웹 판 `ndlocrPage`가 줄마다 엔진 줄 종류(`type`: 本文·タイトル本文·割注·頭注·キャプション, 표 상자 안 줄은 「表組」)와
  읽기 차례(`order`, NDLOCR ORDER)를 싣는다.
  - 브라우저 상태·저장소에만 있다. L2 내보내기는 필드를 골라 쓰므로 스키마는 그대로다.
  - 줄 종류가 없는 쪽(옛 작업, 다른 엔진)은 좌표 규칙으로 돈다.
- 줄 종류가 있거나 세로쓰기인 쪽에서는 좌표로 짐작하는 제목·쪽 각주 구역·인용을 모두 끄고 역할만 쓴다.
  - タイトル本文: 제목이다. 단, 글자가 없거나 문장부호로 끝나면 문단이다. 제목 길이 상한(CJK 40자·라틴 120자)은 모든 경로에 적용한다.
  - 割注: 같은 열 본문 줄 끝에 〔…〕로 붙인다. 두 갈래는 오른쪽 갈래가 먼저다. 엔진 차례가 〔戌 壬〕로 뒤집었다.
  - 表組: 인용 블록(줄바꿈 유지)으로 둔다.
  - キャプション·頭注: 따로 선 문단이다.
- 읽는 차례.
  - 단끼리 오가는 차례는 엔진 것이다. 1쪽 제목 → 아래 단 저자 → 위 단 「一」 순서다. 좌표로는 저자가 본문 뒤로 갔다.
  - 같은 단 안은 좌표(오른쪽 열부터)다. 엔진은 표가 있는 단에서 오른쪽 끝 본문을 왼쪽 본문 뒤로 보냈다(8쪽 「凡/そ以下の通り」).
  - 조각마다 엔진 차례 번호를 좌표 차례의 줄에 다시 나눠 준다.
  - 표 줄은 한 덩어리로 묶는다. 안에서는 칸 사이 빈 틈(열 굵기의 0.3배 이상)으로 위·아래 칸을 거듭 나누고, 칸마다 오른쪽 열부터 읽는다.
    엔진의 표 안 차례는 두 칸의 열을 섞었다(8쪽).
- 줄 종류가 있는 세로 쪽.
  - 단을 더 못 나눌 때까지 거듭 나눈다. 4쪽 세 칸 비교표가 두 단으로만 나뉘어 가운데 칸이 줄마다 끊겼다.
  - 굵은 상자는 떼지 않고 가운데가 놓인 단에 넣는다. 떼면 다른 좌표계의 한 줄 조각이 되어 미주 첫 줄이 끊겼다(10쪽 (7)).
  - 단 오른쪽 끝은 문서 단 폭과 자기 줄 끝 중 안쪽으로 잰다. 좁은 아래 단의 미주가 줄마다 끊겼다(10쪽 (6)~(9)).
  - 앞 단 끝줄과 같은 만큼 들어간 첫 줄은 쪽을 넘는 인용의 이어짐이다(7→8쪽).
- 번호 머리에 OCR이 「(」를 「〔」로 읽은 「〔6)」와 가타카나 「(イ)」를 더했다. 내어쓴 둘째 줄이 그 항목에 이어진다.

**실측(회귀 스크립트 `regress.mjs`, 표본 20개 세 모드 수 초).**
- right_page(144·300dpi 두 판).
  - 제목: 本邦旧伝注千字文攷·一·二·四·註. 「三」은 OCR이 「111」로 읽어 문단으로 남는다.
  - 저자는 제목 다음이다. 각주 구역 오판은 0이다. 미주 28개가 「# 註」 아래로 간다.
  - 할주 10곳이 제자리에 들어간다. 표 둘은 칸 차례대로 인용 블록이 된다.
  - 12쪽을 쪽 그림(몽타주)과 대조해 하나씩 판정했다.
- 한국어 가로 표본 7개(현동·자료집·김미선·신상후·위경천전·정구복·송재용)는 d2e8855와 세 모드 바이트까지 같다.
- 글자 보존은 20개 모두 「같음」이다. 할주 괄호 〔〕는 정리본이 더한 글자라 셈에서 뺀다.
- 남은 한계(엔진·OCR 판정 밖).
  - 4쪽 비교표는 엔진이 표로 잡지 않았다. 첫 칸 C항 끝이 둘째 칸 첫머리와 한 문단으로 붙는다.
  - 6쪽 「(ハ)」를 OCR이 「()」로 읽고 (ニ)와 한 줄로 합쳤다.
  - 8쪽 표 안의 잡음 조각(「0.000…」 등)은 OCR 글자 그대로 남는다.
- 시험(고치기 전에 모두 실패):
  - `::test_ndlocr_page_carries_line_type_and_engine_order`
  - `::test_mdclean_engine_types_title_author_heading_order`
  - `::test_mdclean_engine_title_too_long_or_sentence_is_not_heading_and_tables_quote`
  - `::test_mdclean_inline_note_branches_read_right_first_on_vertical_pages`
  - `::test_mdclean_typed_narrow_tier_endnotes_and_ocr_bracket_heads_join`
  - `::test_mdclean_vertical_typed_tier_reads_right_column_first`: 단 안 좌표 차례를 끈 판에서 실패한다.

## D-163: 글자 상자는 가능한 한 글자 단위로 — 웹 판·들이기·로컬 엔진 (2026-12-01)

**왜.** 사용자 지시: 《가능한 한 글자 단위까지 매핑하고 도저히 안 될 경우에만 줄 단위로》. 그런데 웹 판은 글자 상자를
언제나 `null`로 내보냈고, 로컬 PaddleOCR은 줄 상자를 글자 수로 고르게 나눈 짐작값을 썼으며, 웹 판 묶음을 로컬 앱이
들이는 코드는 아예 없었다(단추와 형식 문서만 있었다).

**무엇.** 한 줄의 글자 상자는 아래 순서에서 처음 되는 것으로 정한다. 같은 셈이 두 곳에 있다 — `web/js/engine/charbox.js`와
`src/ocr/char_boxes.py`. `tests/test_char_boxes.py`가 같은 그림으로 두 결과가 같은지 본다.

1. `ctc` — 인식기가 글자를 낸 시점(CTC 탐욕 풀이). 글자 사이 가운데를 자르고, 양 끝은 글자 간격 중앙값의 반만큼 연다.
2. `ink` — 줄 그림의 먹 분포(Otsu 문턱). 고르게 나눈 자리 ±0.4칸 안에서 먹이 가장 적은 곳을 자른다.
3. `even` — 그림에 먹 대비가 없으면(최대−최소 < 40) 고르게 나눈다.
4. `line_only` — 이체자 선택자·결합 부호처럼 글자 수와 상자를 맞출 수 없을 때만 줄 단위.

L2 `ocr_config.char_boxes`에 방법별 줄 수를 남긴다(엔진이 직접 낸 상자는 `engine`).

**어디서.** 웹 판 PaddleOCR은 `ctc`, NDL 엔진 둘은 `ink`. 로컬 파이프라인은 엔진이 상자를 안 냈거나 짐작값
(`char_boxes_estimated = True`)이면 쪽 그림(또는 블록 자른 그림)으로 채운다. 들이기(`core/web_import.py`)는 웹 판이 정한 상자는
그대로 두고 빈 줄만 이 PC에서 그린 쪽 그림을 웹 판 좌표계 크기로 맞춰 채운다. `image_width`가 없는 옛 결과는 좌표계를
몰라 먹 분포를 쓰지 않는다(`even`).

**한계 — 로컬 PaddleOCR은 CTC가 아니다.** PaddleX의 글자 상자(`return_word_box`)는 한글·라틴을 낱말로 묶고 상자를 다시
정렬해 글자와 1:1로 맞지 않는다. 그래서 로컬 PaddleOCR은 `ink`를 쓴다. 인식기 위치를 쓰려면 PaddleX 후처리 전의
출력 확률을 받아야 한다 — 미결.

**번역은 비고로.** 웹 판 번역은 쪽 단위인데 로컬 앱 번역(L6)은 편성 단위에 묶인다. 편성 경계는 사람이 정하는 자리라
들이기가 만들지 않고, 쪽 「비고」에 `[웹 판 번역 · 모델]` 머리를 달아 둔다.

**덧붙임 — 웹 판 「검색되는 PDF」는 쪽 그림을 원본 그대로 (2026-12-01).** 처음 판(PR #22)은 라이브러리 없이 쓰려고
PNG·돌린 사진·PDF 쪽을 JPEG(품질 0.95)로 다시 담았고, PDF 쪽은 웹 판이 그린 그림(긴 변 4,000px 한도)으로 바꿨다 —
화질을 잃는 선택을 묻지 않고 코드 주석에만 적었다(사용자 지적). 지금은 JPEG는 원본 바이트(EXIF 방향은 PDF 행렬로),
PNG는 무손실, PDF 쪽은 pdf-lib(1.17.1, `web/vendor/pdf-lib`)로 원본 PDF의 그 쪽을 옮기고 원래 내용을 q…Q로 감싼 뒤
글자 층만 덧붙인다. 글자 층의 자리는 PDF.js 뷰포트 행렬의 역행렬로 정해 CropBox·/Rotate가 있는 쪽에서도 OCR이 본 그림과
맞는다. 원본 PDF를 열 수 없을 때(암호 등)만 그린 그림을 PNG(무손실)로 담고 그 쪽 수를 알린다.
시험: `tests/test_web_static.py::test_searchable_pdf_keeps_original_image_quality`·`test_searchable_pdf_copies_original_pdf_page`.


---

## D-164: Windows GPU 스택을 CUDA 13으로 — paddle의 DLL 폴더는 워커가 넣고, 드라이버는 doctor가 본다 (2026-12-01)

**상황.** B-086(GPU 스택 CUDA 13)·B-087 ①. `.venv-gpu`는 torch 2.6.0+cu124·paddlepaddle-gpu 3.3.1(cu126)·onnxruntime-gpu 1.26.0에
묶여 있었다. onnxruntime-gpu는 1.27부터 CUDA 13용이라 1.26.0이 끝이었고, torch 상한 `<2.8`도 이 저장소가 건 것이었다.

**결정.**

1. **Windows: torch 2.14.1+cu130·torchvision 0.29.1+cu130·paddlepaddle-gpu 3.4.0(cu130)·onnxruntime-gpu 1.32.0.** `pyproject.toml`의
   torch 인덱스를 `pytorch-cu130`으로, torch·torchvision 하한을 Windows만 올렸다. **Linux는 cu126(torch <2.8) 그대로다** — 이 PC에서
   잴 수 없어서다(B-086 ③). → **D-165가 뒤집었다**: WSL로 재서 Linux도 cu130으로 옮겼다. paddle 판은 잠금 밖이라 user-guide 7-A.6-2의 재생성 명령에 있다.
2. **paddle 3.4.0의 DLL 폴더는 `ocr/cuda_dlls.py`가 넣는다.** CUDA 13 공용 패키지는 DLL을 `nvidia/cu13/bin/x86_64/`에 까는데
   paddle은 옛 자리를 보고 `cublas64_13.dll`(오류 코드 126)로 GPU 연산에 실패한다. paddle을 import하기 **전**에 그 폴더를
   `add_dll_directory`와 PATH **끝**에 넣는다 — `paddle_worker.py` 맨 앞(인식·줄 검출 워커가 모두 이 모듈로 뜬다)과
   `paddleocr_engine.py`에서 paddle을 처음 읽는 두 자리. **torch를 올린 서버 프로세스에는 넣지 않는다**(torch가 다른 판 DLL을
   잡을 여지를 만들지 않으려고). 폴더가 없으면(cu12 환경·CPU판·Linux) 아무것도 하지 않으므로 이미 만든 cu124 환경도 그대로 돈다.
3. **torch와 paddle은 여전히 한 프로세스에 못 산다**(cuDNN 9.24 vs 9.15 — WinError 127). 워커 분리(D-091)는 그대로다.
4. **드라이버 580 이상이 필요하다.** 모자라면 엔진이 예외 없이 CPU로 돈다. doctor가 `nvidia-smi`로 드라이버 판을 읽어, torch 판이
   `+cu13`인데 580 미만이면 「고칠 것」으로 알린다(`env_doctor.cuda13_driver_too_old`). 보고서 머리에 드라이버 판을 보인다.
5. **NDL古典籍 Full의 RTMDet 탐지기에 `device=ort_device()`를 준다.** 빠져 있어 GPU 환경에서도 RTMDet의 기본값 "CPU"로 돌았다
   (Lite 엔진에는 있었다). 아래 `scripts/gpu_smoke.py`가 처음 찾았다.
6. **판을 올린 뒤 엔진마다 실제 장치를 잰다 — `scripts/gpu_smoke.py`.** onnxruntime은 CUDA DLL을 못 찾으면 경고만 내고 CPU 세션을
   만들고, `get_available_providers()`에는 CUDA가 그대로 보인다. 그래서 한 장을 실제로 읽힌 뒤 **만들어진 세션의 providers**,
   늘어난 torch CUDA 메모리, 워커가 보고한 장치를 적고, 바꾸기 전후 글자 지문을 견준다(`--compare`).

**확인(2026-12-01, RTX 3070 Ti Laptop·드라이버 580.97·파이썬 3.12.13, 浩齋辰巳日錄 권2 4쪽).**

| 엔진 | cu124 → cu130 | 글자 |
|---|---|---|
| NDLOCR-Lite 2.0.0 | 탐지기·인식기 넷 CUDA → 그대로 (1.35s → 0.82s) | 같음 |
| NDL古典籍 Lite | RTMDet·PARSeq CUDA → 그대로 | 같음 |
| NDL古典籍 Full | RTMDet **CPU**·TrOCR CUDA → 둘 다 CUDA | 21줄 중 2자 다름(아래) |
| みんなで翻刻 | 인코더·탐지기 CUDA, int8 디코더 둘 CPU(상류가 일부러 CPU) → 그대로 | 같음 |
| PaddleOCR(워커) | GPU → GPU | 같음 |

古典籍 Full의 두 글자는 **이전이 아니라 5항(탐지기 CPU→CUDA) 때문이다** — 같은 코드끼리는 cu124와 cu130의 지문이 같고, cu130에서
탐지기만 CPU로 강제하면 옛 결과와 같다. 탐지 상자가 부동소수 수준에서 달라져 TrOCR이 받는 줄 그림이 바뀐 것이다(春→勝, 待→侍 —
이 쪽에서는 하나가 나빠졌고 하나는 둘 다 틀렸다. 표본 한 쪽이라 품질의 방향은 말할 수 없다). paddle 단독 GPU 연산은 도우미가
없으면 `cublas64_13.dll`(126)로 실패하고 있으면 cuBLAS·cuDNN 모두 GPU에서 됐다. doctor: 「paddle GPU 워커 ping (torch 차단,
paddle 3.4.0, GPU)」.

**잠금 파일.** `uv lock --upgrade-package torch --upgrade-package torchvision`. 파이썬 3.10 갈래의 onnxruntime이 1.24.3 → 1.23.2로
바뀌었다 — 1.24.3에는 cp310 휠이 없어(cp311부터) 옛 잠금은 3.10에서 설치할 수 없는 값이었다. 3.10 갈래는 표 구조 모델을 못 여는 것이
그대로다(D-151).

**설치.** 설치 파일은 GPU 환경을 만들지 않는다(사용자가 7-A.6-2 명령으로 만든다). paddle 설치에 `--index-url`을 쓰면 PyPI가 빠져
paddle이 요구하는 `nvidia-cudnn-cu13==9.15.1.9`를 못 찾는다 — `--index … --index-strategy unsafe-best-match`. 가이드의 옛 확인 명령은
torch와 paddle을 한 줄에서 import해 WinError 127로 죽었다 — 따로 확인하고 `doctor.bat`으로 끝내게 고쳤다.

**재지 않은 것.** Linux·Docker(cu126 그대로), 古典籍 Full 한 쪽 밖의 품질, 긴 배치의 메모리, 드라이버 580 미만 PC의 실제 증상
(문서·doctor 판정만).

**시험.** `tests/test_cuda13_migration.py` — DLL 폴더 찾기·PATH 끝에 붙이기·없으면 아무것도 안 하기, 워커가 paddle보다 먼저
부르기(AST), 드라이버 판정(옛 드라이버+cu130은 고칠 것, 새 드라이버·옛 스택·모름은 조용), Full 엔진 RTMDet의 `device=ort_device()`
(고치기 전 실패 확인).


## D-165: Linux·표점 Docker도 CUDA 13 — Linux PaddleOCR은 CPU, start_server.sh가 .venv-gpu를 고른다 (2026-12-01)

**상황.** D-164는 Linux를 cu126에 남기고 《이 PC에서 잴 수 없어서》라고 적었다. 사용자는 CUDA 13 이전 전체를 요청했고, 범위를
줄인 것을 착수 전에도 릴리스 전에도 묻지 않았다. WSL(Ubuntu, 드라이버 580.97, 파이썬 3.12.3)로 재 보니 잴 수 있었고, 재는 동안
Linux 경로에 이전과 상관없이 있던 결함 넷이 함께 나왔다.

**결정.**

1. **Linux torch도 2.14.1+cu130.** `[tool.uv.sources]`의 cu130 표지에 Linux를 넣었다. macOS만 cu126(CUDA가 없어 CPU 휠, <2.8).
2. **Linux torch의 CUDA 런타임을 `classical-gpu`에 직접 적는다** — `cuda-toolkit[…]==13.0.3`·`nvidia-cudnn-cu13==9.24.0.43`·
   `nvidia-nccl-cu13==2.30.7`·`nvidia-nvshmem-cu13==3.4.5`·`triton~=3.8.0` 등, 그 휠 METADATA 그대로. uv는 한 판의 휠 메타데이터를
   하나로 보는데 이 판의 Windows 휠에는 Linux 요구가 없어 lock에서 통째로 빠졌고, Linux에서 `import torch`가
   `libnvshmem_host.so.3` 없음으로 죽었다. torch를 올리면 이 고정도 함께 고친다 — `test_linux_torch_runtime_pins_are_in_lock_and_match_torch`가
   cu130 torch 판이 바뀌면 깨진다.
3. **Linux에서 PaddleOCR은 CPU다.** paddlepaddle-gpu의 cu130 판(3.2.2~3.4.0)은 torch 2.9~2.14의 cu130 판 어느 것과도 nccl·cuDNN·
   cuda-toolkit·cublas 정확 고정이 어긋나 한 환경에 들지 않는다(`uv pip compile --python-platform x86_64-manylinux_2_28`로 15조합 전부
   《No solution》. 예: torch 2.14.1 × paddle 3.4.0은 cuda-toolkit 13.0.3 vs 13.0.2). Windows는 휠이 DLL을 동봉해 이 충돌이 없다.
   Linux의 `.venv-gpu`는 torch + onnxruntime-gpu 1.32.0 + paddlepaddle(CPU)이고, paddle은 torch와 **같은 프로세스**에서 돈다
   (Linux에는 Windows의 DLL 충돌이 없다 — `import torch, paddle` 확인). 그래서 Linux는 `CTB_PADDLE_PYTHON`을 두지 않는다.
4. **`start_server.sh`가 `.venv-gpu`를 고른다** — `nvidia-smi -L`이 되고 `.venv-gpu/bin/python`에서 torch가 뜨면 그 파이썬을 직접
   부르고, 아니면 `uv run`(.venv). 그동안 이 단계가 없어 Linux에서 GPU 환경을 만들어도 쓰이지 않았고, `.venv`에 GPU torch를 깔면
   자동 업데이트의 `uv sync`가 지웠다(`core/extras.py`의 `BLOCKED_EXTRAS`). doctor의 《.venv에 torch가 있다》 경고는 모든 OS에서 낸다(처음엔 Windows만 냈다가 Codex 리뷰로 되돌렸다 —
   BLOCKED_EXTRAS가 OS를 가리지 않으므로 Linux의 .venv torch도 지워진다).
5. **OneDNN 우회(`FLAGS_use_mkldnn=0`·`enable_mkldnn=False`)를 OS를 가리지 않고 건다.** Windows만 걸어 두어, Linux의 paddlepaddle
   3.3.1 CPU가 실제 그림에서 `ConvertPirAttribute2RuntimeAttribute not support`로 PaddleOCR 인식에 실패하고 있었다.
6. **`install.sh`·`start_server.sh`에 git 실행 비트(100755).** 둘 다 100644여서 안내대로 `./install.sh`를 치면 `Permission denied`였다.
7. **표점 Docker 베이스를 `pytorch/pytorch:2.14.1-cuda13.0-cudnn9-runtime`으로.** 이 베이스부터 시스템 파이썬이 PEP 668로 잠겨
   `pip install`이 거부되므로 Dockerfile에 `PIP_BREAK_SYSTEM_PACKAGES=1`을 둔다(옛 pip는 무시 — 다른 베이스에도 안전).
8. **`scripts/gpu_smoke.py`** — 워커 파이썬 `.venv/Scripts/python.exe`를 Windows에서만 두고(Linux에서 없는 파이썬을 워커로 잡아
   PaddleOCR이 《사용 불가》로 나왔다), 사용 불가 이유를 엔진에서 읽는다.

**확인(2026-12-01, WSL Ubuntu·RTX 3070 Ti Laptop·드라이버 580.97, 浩齋辰巳日錄 권2 4쪽, `gpu_smoke.py`).**

| 엔진 | Linux `.venv`(classical-gpu) | Linux `.venv-gpu`(안내서 명령) |
|---|---|---|
| NDL古典籍 Full | RTMDet CPU·TrOCR CUDA | 둘 다 CUDA (1.78s) |
| NDL古典籍 Lite | CPU | RTMDet·PARSeq CUDA (1.55s) |
| NDLOCR-Lite 2.0.0 | CPU | 탐지기·인식기 넷 CUDA |
| PaddleOCR | CPU — 5항 전에는 실패 | CPU (24줄, 66s — 첫 모델 적재 포함) |
| みんなで翻刻 | 설치 안 함(extra 밖) | 설치 안 함 |

`start_server.sh`(사본, `CTB_CONFIG_DIR` 임시 폴더): 「[Env] NVIDIA GPU detected - using .venv-gpu」, 서버 프로세스
`.venv-gpu/bin/python -m app serve`. doctor: 권고 없음. 표점 Docker(CUDA 13): 컨테이너 안 torch 2.14.1+cu130·CUDA True,
v2.5 가중치로 `/punctuate` 200 — 첫 호출 100초(모델 적재), 둘째 0.02초, 결과 `學而時習之,不亦說乎?…`.

**재지 않은 것.** 실제 Linux 기계(WSL만), macOS, Linux PaddleOCR CPU의 긴 배치, みんなで翻刻 Linux GPU.

**배포.** 사용자 결정으로 판 번호를 올리지 않고 v1.5.0 태그를 이 커밋으로 옮긴다. 설치 파일(`CTB-Setup.exe`)은 바뀌지 않았다.

## D-166: 표점 Docker는 쓸 때 켠다 · 편성·표점·현토·주석 화면 손질 (2026-12-01)

사용자 지적 여섯 건(2026-12-01)을 한 번에 고쳤다. 회귀 시험은 `tests/test_ui_batch_20261201.py`, 화면 확인은 복사본 서고·격리 설정(8031)에서 headless Chrome으로 했다.

1. **표점 Docker를 서버 시작 때 띄우지 않는다.** 시작이 느려지고 GPU 메모리를 잡았다. `start_server.bat`·`.sh`는 `PUNCT_AUTO_START=1`일 때만 띄우고,
   compose는 `restart: "no"`(전에는 `unless-stopped`라 Docker가 켜질 때마다 따라 떴다). 표점 탭에서 외부 표점을 처음 부르면
   `POST /api/llm/punctuation/external/start`(`core/punct_service.py`)가 `docker compose up -d`로 켜고 화면이 /health를 90초까지 기다린다.
   이 PC 주소(127.0.0.1·localhost)가 아니면 켜지 않는다.
2. **《줄 찍어 경계 넣기》를 편성 탭에도 둔다.** 기능(D-094)은 사이드바 「내용」의 접힌 상자(2026-09-03부터 기본 접힘)에만 있어 찾지 못했다.
   같은 폼을 `mountBoundaryInsertBox`로 편성 탭 위쪽에 단다. 펼침 상태는 칸을 나눠(`compInsertOpen`) 사이드바 폼이 찍기를 가로채지 않게 했고,
   탭을 떠나면 찍기를 끈다. 넣으면 `boundaries-changed` 이벤트로 편성 목록을 다시 읽는다.
3. **쪼갠 부모 카드가 조각 글을 한 번 더 보이던 것.** 쪼개기는 원본보다 한 단 깊은 조각 경계를 더하고(D-092), 단위의 끝은 같은 깊이 이상의
   다음 경계라 부모 본문에 조각 본문이 그대로 들어 있다 — 데이터는 맞고 표시가 문제였다. 「단위 손보기」 카드는 자식이 있으면 첫 자식 앞까지만
   보이고, 자식이 모두 조각이면 《아래 조각 N개로 나뉨》을 단다(《품음》 경고는 조각에 내지 않는다).
4. **리셋 뒤 텍스트가 계속 비던 것.** 리셋은 권 전체를 deprecated로 돌리는데, 화면은 사이드바의 옛 단위 id와 ③ 후보 목록(죽은 경계를
   《지금·적용됨》으로 표시)을 그대로 붙들었다. 리셋 뒤 선택을 비우고 트리·지금 경계·③ 후보를 다시 세운다. 확인창은 《권 전체》라고 말한다.
5. **표점·현토 키보드 입력.** 표점: ←→(Shift로 범위)·Home·End로 글자 사이를 옮기고 `, . ; : ? !`·`\`(、)를 치면 전각 부호, 팔레트가 「반각」 탭이면 반각.
   `( < [ {`는 범위가 있으면 감싸기, 없으면 다음 글자 앞에 여는 부호. Backspace·Delete는 그 자리 부호 하나를 지운다. 첫 글자 앞 슬롯(-1)을 더했고,
   한 자리에 부호가 여럿이면(」。) 모두 보인다(전에는 마지막 것만 보였다). 현토: ←→로 글자를 옮기고 Enter로 입력칸, 입력칸 Enter는 넣고 다음 글자로
   (한글 조합 중 Enter는 무시), Esc는 닫기. 그리는 때마다 클릭 처리기가 쌓이던 것도 한 번만 붙게 고쳤다.
6. **주석 사전 → 번역 참조 사전 「번역에 보내기」.** 같은 단위의 사전형 주석은 AI 번역 프롬프트에 이미 들어간다(D-131). 참조 사전으로 넘기는 길은
   내려받기 → 번역 탭에서 다시 고르기뿐이라 사용자가 《기능이 없어졌다》고 여겼다. 새 저장 형식 없이 두 API(내보내기 → 참조 사전 등록)를 잇고,
   파일 이름을 `from_annotation_<해석id>`로 고정해 다시 보내면 덮어쓴다.

## D-167: 편성 탭을 《목록 하나 + 자동으로 나누기》로 (설계, 2026-12-01)

**왜.** 경계를 정하는 일이 편성 탭 ①②③·「단위 손보기」·사이드바 「내용」 트리 세 곳에 흩어져, 같은 결과를 만드는 길이 여럿이고
무엇을 고친 뒤 어디를 봐야 하는지 화면이 말하지 않았다. 사용자는 넷을 모두 불편하다고 골랐다(단추·구역이 많다 · 자동 결과 고치기가
번거롭다 · 원본 이미지와 따로 논다 · ② 규칙이 어렵다). 대상 책은 목차 있는 책과 일기류가 반반.

**설계(사용자 승인, Codex 검토 반영).**
1. 「자동으로 나누기」 단추 하나 — 누르면 목록이 《미리 보기 모드》가 된다. 이 동안 목록·이미지에서 고친 것은 미리 보기에만 들어가고
   「저장」 또는 「취소」로 끝난다. 저장할 때 서버가 미리 본 때의 지문(경계·규칙·확정본)과 지금을 비교해 다르면 409로 거절한다.
   손으로 넣은 경계는 지울 대상에서 뺀다(`replace="proposal"`).
2. 미리 보기가 아닐 때 목록에서 고친 것은 바로 저장한다. 줄 도구: 깊이 ⇤⇥·시작 줄 ▲▼·쪼개기·지우기·제목. 여러 줄은 한 번에 검사·저장·커밋.
   지울 때 그 단위를 가리키던 태그가 있으면 알린다.
3. 넣기는 셋 — 이미지에서 줄 누르기, 교정 텍스트에서 글자 누르기, 숫자로 적기(L2 좌표가 없는 쪽).
4. 「▸ 나누는 방식」 펼침 안: 찾은 규약·말로 알려 주기·목차 설정(사용·쪽·목차 우선·대응 못 한 항목 자리 지정)·규칙(쉬운 말로)·
   억제·LLM 표지 묻기·구조 통째로 묻기·애매한 후보 판정(D-137)·「처음부터 다시」.
5. 「처음부터 다시」는 **자동으로 생긴 경계만** 지운다(사용자 결정) — 손으로 넣은 것은 남는다.
6. 사이드바 「내용」은 단위 고르기·이동만 한다. 고치기 도구·「자동 트리」는 편성 탭으로 옮긴다.

**Codex 검토(2026-12-01)가 잡은 것.** 미리 보기 중 수정이 즉시 저장인지 불명확(심각) · 시작 줄 ▲▼ 누락 · D-137 판정은 「?」로 대신
못 함 · 억제·목차 미대응 항목 지정·재대조 실패 경고·LLM 두 기능 유지 · `segmentation/auto`는 바로 저장하고 규칙도 먼저 저장한다(미리 보기
모드 필요) · 일괄 수정은 단건 API 수백 번이 아니라 한 번 저장 · 이미지 찍기는 L2 좌표가 없으면 실패하므로 교정 텍스트·숫자 넣기를 남긴다.

**단계.** ① 서버(이 기록과 함께): 자동 미리 보기·지문 비교·일괄 수정·자동만 리셋 ② 새 목록 화면(옛 화면과 나란히, 사용자가 써 보고 판단)
③ 옛 구역·사이드바 고치기 도구 걷어내기. 서버의 비교와 저장은 사이에 `await`가 없어 한 작업자 안에서 끼어들 틈이 없다 — 잠금 대신 그것을
지킨다(비교 뒤에 `await`를 넣지 말 것).

**구현 기록 (2026-12-02).**
1. 서버 — `segmentation/auto`에 `preview`(아무것도 쓰지 않음, 찾은 규칙은 `suggested_rules`로만), `segmentation/apply`·
   `boundaries/batch`에 `base`(지문이 다르면 409), `POST boundaries/batch`(깊이·제목·역할·옮기기·지우기를 사본에 다 적용해 본 뒤
   한 번 저장·한 번 커밋), `composition/reset`에 `scope="auto"`. 지문은 살아 있는 경계·저장된 규칙·확정본 쪽 텍스트의 해시다 — 커밋
   해시가 아닌 것은 쪼개기·리셋의 커밋이 백그라운드로 늦게 닿기 때문이다.
2. 경계 색인 행에 `auto`를 실었다. 화면이 `kind`로 《손/자동》을 어림했더니 제안 적용이 kind 없이(`manual`) 세우고
   `metadata.source="proposal"`만 단 경계를 손 경계로 셌다(실서고 복사본: 7개 중 5개가 자동인데 《손 7》). 판정은 서버의
   `_is_proposal_boundary` 하나로 한다.
3. 화면 — `composition-list.js`. 미리 보기 동안 줄 도구를 잠갔다(Codex의 심각 지적: 미리 보기 중 수정이 어디로 가는가).
   미리 보기 중 다른 길로 경계가 바뀌면(`boundaries-changed`) 《그사이 바뀜》을 띄우고 저장을 막는다 — 서버도 409로 막는다.
4. 걷어낸 것: 「단위 손보기」 구역(카드 목록·개별 삭제·권 전체 리셋 — D-166의 카드 중복 고침도 함께 사라졌다), 사이드바 「내용」의
   ▲▼⇤⇥× 도구와 「＋ 경계 넣기」, 「자동 트리」 단추. 쪼개기는 줄 도구 ✂가 같은 창(`_selectUnit`)을 연다. 「지금 경계」는
   감추기만 했다 — ③의 《지금 경계 + 새 후보》 합치기가 그 데이터를 쓴다. ①②③은 「나누는 방식」 펼침 안으로 옮겼고 동작은 그대로다
   (D-137 판정·억제·목차 미대응 항목·LLM 두 기능 유지).
5. 시험: `tests/test_composition_redesign_d167.py`(서버 12), `tests/test_composition_list_js.py`(화면이 만든 저장 요청을 진짜
   apply에 보내 숫자가 화면과 같은지), `tests/test_ui_batch_20261201.py::test_reset_is_auto_only_and_reloads`. 사이드바
   `_shiftBoundary`(B-025)·카드 중복(D-166)·옛 리셋 시험은 그 코드와 함께 지웠다.

### 덧붙임(2026-12-02) — 「LLM에게 맡기기」 칸
사용자 요청: LLM에게 규칙을 찾게 하는 길과 규칙을 알려 주고 나누게 하는 길은 목록 가까이에 한 칸 남겨 둔다. 4항에서 두 기능을
유지했지만 접힌 「나누는 방식」 ①과 「더 묻기」 창 안이라 찾을 수 없었다. 목록 바로 아래 접힌 칸 「LLM에게 맡기기」에 글 칸 하나와
단추 둘(「규칙 찾게 하기」 = 표제 어휘·시작 표지 묻기, 「알려 주고 나누게 하기」 = 구조를 통째로 묻기 → 후보 보기)을 두었다.
**새 저장 길은 없다** — 기존 함수를 부르고 결과는 ②·③에 서며 저장은 ③ 「적용」이다. 칸을 열면 보낼 크기(행·글자·호출 수)를
먼저 보인다(dry_run). 시험: `tests/test_composition_llm_slot_js.py`.

### 덧붙임(2026-12-02) — 주석 사전 「번역에 보내기」가 0개를 보내던 것
두 겹이었다. ① `export_dictionary`의 권 기본값이 `"main"`이고 라우트가 권을 넘기지 않아, 권 이름이 `vol1`인 문헌은 주석 파일
(`vol1_page_…`)을 한 장도 읽지 않았다 — 기본을 《모든 권》으로 바꿨다. ② 「AI 태깅 → 확정 → 일괄 사전 생성」을 거치면
`merge_annotations`가 확정(accepted) 주석에 사전을 **이력에만** 넣고 `dictionary`는 null로 두었다(실서고 2쪽: 주석 118건 모두 dictionary=null,
사전은 `generation_history[].dictionary_snapshot`에만). 확정은 표제·설명을 본 것이지 사전을 본 것이 아니므로, **비어 있는**
사전 칸은 채우고 표제·설명·유형·상태와 이미 있는 사전은 그대로 둔다. 시험: `tests/test_annotation_dict_io.py`
(`test_export_reads_parts_other_than_main`·`test_merge_fills_empty_dictionary_of_accepted_annotation`).

## D-168: 편성 ③ 「후보 고르기」를 「경계 목록」에 합친다 (2026-12-02)

**무엇을**: 편성 탭의 목록을 하나로 만들었다. 「경계 목록」에 두 상태를 둔다 — **평소**(저장된 경계, 줄 도구는 바로 저장)와
**고르는 중**(「자동으로 나누기」·「후보 보기」·「LLM에게 맡기기」·판정 모델의 결과가 옛 ③의 줄 모양 그대로 목록 자리에
펼쳐지고, 위 막대의 「저장」·「취소」 하나). 옛 ③ 구역과 「적용」 단추는 없앴고, ①②와 「처음부터 다시」는 「규칙·목차」
펼침에 남겼다(목차 설정 때문에).

**왜**: D-167 뒤에도 목록이 둘이었다(저장된 경계 목록, 「나누는 방식」 안의 ③ 후보 목록). 둘이 서로를 참조하지 않아 사람을
헷갈리게 했다(사용자 2026-12-02). 조건은 《③의 기능은 하나도 없어지면 안 된다》였다.

**어떻게 — 옮기지 않고 자리만 바꿨다**: ③의 상태(`proposeState`)·줄 그리기(`_renderProposals`)·저장 계획(`_planApply`)을
그대로 쓰고 DOM만 목록 구역으로 옮겼다(`#comp-review`). `composition-list.js`의 미리 보기 기계(dropOn·newOff·
`_clSavePreview`)는 걷어냈다. 기능 11가지(저장 경계+후보 체크, 근거·확신도·깊이·날짜·장소, 문턱 아래 보기, 애매한 후보
도구 넷과 2차 아니오 숨기기, 상위 N, 규칙↔모델 엇갈림, 목차 못 찾음+찾아 넣기, 전체 체크·여러 줄 도구·억제, 《바뀐 것》,
규칙이 바뀌면 저장 막기, 저장 = 규칙 + 경계)는 같은 함수가 그대로 맡는다.

**Codex 설계 검토(2026-12-02)가 짚어 함께 고친 것**
1. **체크의 뜻이 두 목록에서 반대였다.** 미리 보기의 《없어짐》 체크는 「지운다」, ③은 체크를 빼야 지웠다. **체크 = 저장 뒤에
   남을 경계** 하나로 통일하고, 「자동으로 나누기」의 뜻은 처음 체크로 옮겼다(서버가 고른 자리와 손 경계는 체크, 이번에
   고르지 않은 자동 경계는 체크 빠짐). 체크 상태는 `proposeState` 한 곳에만 있다.
2. **`segmentation/apply`가 세울 구간 0개를 거절했다.** 그래서 지우기만 남으면 `boundaries/batch`로 빠지고 규칙이 같이
   저장되지 않았다. `replace="listed"`이고 지목한 것(drop)·깊이(levels)·규칙 중 하나가 있으면 받는다 — 다른 replace 값은
   구간이 없으면 《제안 경계 전부 지우기》가 되므로 그대로 거절한다.
3. **깊이를 바꾼 저장 경계가 둘이 됐다.** 새 깊이의 구간만 보내 옛 깊이 경계가 남았다. `apply`에 `levels`({경계 id: 깊이})를
   더해 **제자리에서** 고친다 — 지우고 새로 세우면 id가 바뀌어 그 단위에 단 표점·번역·주석(`block_id`)이 길을 잃는다.
4. **같은 자리에 깊이가 다른 저장 경계 둘**은 한 줄로 겹쳐 하나가 화면에서 사라졌다. 둘째부터 제 줄을 갖는다(`_propKey`의 dup).
5. **③ 길에는 지문(base) 확인이 없었다.** `segmentation/propose`가 base를 돌려주고 저장이 그것을 보낸다. dry_run(확인창의
   숫자)도 같은 확인을 한다. 화면의 《규칙이 바뀌면 저장 막기》(`_formDigest`)는 base와 별개로 유지한다 — base는 저장된
   규칙만 보므로 폼에서 고치고 저장하지 않은 규칙은 못 잡는다.
6. **두 서버 길이 같은 입력에서 다른 후보를 내던 자리**: 목차 쪽은 잡혔는데 항목이 0개일 때 propose는 그 쪽을 본문에 남기고
   auto는 뺐다. propose도 뺀다. 저장된 규칙이 없을 때 auto는 전문에서 규칙을 찾아 쓰고 propose는 받은 규칙을 쓰는 것은
   그대로다(화면의 「후보 보기」는 ②의 규칙을 보낸다) — 시험이 그 차이를 고정한다.
7. 목록 저장은 `rules_error`(경계는 저장됐는데 규칙 저장 실패)를 알리지 않았다. 저장이 하나가 되어 알린다.

**달라진 동작(되돌릴 수 있는 화면 결정)**
- 탭을 열어도 후보를 스스로 펼치지 않는다. 평소에는 저장된 경계가 보이고, 고르는 중은 단추를 눌러야 된다.
- 저장하면 고르는 중이 닫히고 저장된 목록으로 돌아간다(예전 ③은 다시 세어 그대로 있었다).
- 「(앞부분)」 구간은 「후보 보기」로 **처음** 나눌 때만 세운다. 저장된 경계가 있거나 「자동으로 나누기」이면 세우지 않는다 —
  안 그러면 자동으로 나눈 책에서 「후보 보기」만 눌러도 《새로 1개》가 떠서 《안 건드리면 아무 일도 없다》가 거짓이 된다.
- 「후보 보기」에서 바뀐 경계가 없어도 저장할 수 있다(②의 규칙만 저장).
- 「취소」는 체크·깊이를 버리고, LLM·판정 모델의 답과 찾아 넣은 목차 자리는 남긴다(비용을 들인 답).

**서버 응답**: `segmentation/auto` preview가 `segmentation/propose`와 같은 모양(후보의 모든 칸·lines·pages·toc·stats·rules)을
준다 — 예전에는 날짜·장소·억제를 버려 목록이 ③의 표지를 그릴 수 없었다. 저장 형식(경계 파일·규칙)은 바뀌지 않았다.

**시험**: `tests/test_composition_merge_d168.py`(서버 11 — 두 길 일치, base, 지우기만·규칙만, dry_run 409, 깊이 제자리),
`tests/test_composition_list_js.py`(화면이 만든 저장 요청을 진짜 apply에 보내 막대 숫자와 같은지·409 뒤 상태·같은 자리 두 줄·
목록이 스스로를 감추는지), `tests/test_composition_apply_plan_js.py`(깊이만 바꾼 줄이 《새로 세움》이 아닌지).
headless Chrome(실서고 복사본 蒙求): 자동 → 취소 → 후보 보기 → 체크 빼기·깊이 바꾸기·규칙 고쳐 잠김 → 저장 → 낡은 후보 409.
**headless로 눌러 보지 못한 것**: 애매한 후보 도구·상위 N·엇갈림 줄(판정 모델 답이 있어야 선다)과 목차 못 찾음(그 책에 목차가
없다) — 코드는 옮기지 않았고 node 시험이 계획 계산을 본다.

### 덧붙임(2026-12-02) — ①을 「LLM에게 맡기기」 칸으로 옮기고 번호를 없앴다
사용자 지적: 「LLM에게 맡기기」와 ① 「이 책은 어떻게 나뉘나」가 겹친다. 실제로 칸의 두 단추는 ①의 「더 묻기…」 창 선택지를
대신 누르는 지름길이었고 글 칸도 둘이었다(칸의 글을 ①에 베껴 넣었다). 사용자 결정대로 **①을 통째로 그 칸에 옮겼다** —
제목은 「LLM에게 맡기기」, 펼치면 찾은 규약 한 줄·글 칸·「말로 넣기」·「더 묻기…」·모델이 나온다. 지름길 단추 둘(「규칙 찾게
하기」·「알려 주고 나누게 하기」)과 보낼 크기 미리 재기(`_openLlmSlot`·`_runLlmSlot`)는 없앴다 — 같은 일은 「더 묻기…」 창이
하고 크기도 그 창이 보인다. ①② 초록 번호와 「이 책은 어떻게 나뉘나」·「규칙 고르기」 제목, 단계 접기도 없앴다(칸 자체가 접힌다).
「규칙·목차」에는 옛 ②와 「처음부터 다시」가 남는다. **한 가지 덧붙인 것**: 전문을 세지 못하면(확정본 없음 등) 칸이 스스로
열린다 — 그 알림이 접힌 칸 안에 들어가 아무도 못 보게 되기 때문이다. 시험: `tests/test_composition_llm_slot_js.py`.

## D-169: 같은 문헌 다른 기사의 일반 풀이를 번역에 자동으로 싣는다 (2026-12-02)

**문제**: 번역은 그 기사에 단 주석 사전만 실었다(D-131). 1번 기사에서 확정한 말이 2번 기사에 또 나와도 그 풀이는 실리지
않았고, 쓰려면 「번역에 보내기」→ 참조 사전 켜기 → 체크 → 「선택 항목 적용」을 기사마다 되풀이해야 했다. 사용자 정리
(2026-12-02): 문헌의 사전을 몽땅 가져오면 필요 없는 것이 많고, 나왔다 안 나왔다 하는 말을 기사마다 찾아 고르기도 번거롭다.
같은 것을 가리키는 말(맥락에 따라 뜻이 달라지지 않는 것 + 뉘앙스는 달라도 같은 말로 같은 개념을 가리키는 것)은 이어져야 한다.

**결정 — 새 연결을 저장하지 않고 이미 있는 칸으로 고른다.** 사전 항목에는 `scope`(general / this_text_unit, D-019 덧붙임)와
뜻 두 칸(사전 뜻 · 문맥 뜻)이 이미 있다. 번역 입력을 만들 때 같은 해석 저장소의 다른 단위에서 아래를 **모두** 채우는 풀이를 싣는다.
1. `scope == "general"` — this_text_unit과 범위를 모르는 것(null)은 넘기지 않는다.
2. 주석 상태가 reviewed·accepted — scope는 LLM이 채운 값이라 사람이 본 것만.
3. 표제어가 번역할 글에 나온다 — 《몽땅》과 《찾아 고르기》를 함께 없앤다.
4. 범주가 Grammar가 아니다 — 한 글자 허사는 어느 글에나 나와 매번 실린다.
5. 사전 뜻이 있다 — **사전 뜻만** 싣는다. 문맥 뜻은 그 단위의 것이라 다른 단위에서는 틀린 말이 된다(뉘앙스는 단위마다 따로).

사용자 결정 둘(2026-12-02): 같은 표제어의 일반 풀이가 단위마다 다르면 **가장 최근에 확정한 것 하나**(`reviewed_at`) — 여럿을
실으면 모델이 섞어 쓴다. 등급은 그 단위의 《확정 용어 풀이 — 우선 따를 것》보다 한 단계 낮은 **《같은 문헌의 다른 기사에서
확정한 일반 풀이 — 이 문맥과 맞으면 따를 것》**. 그 단위가 스스로 확정한 표제어는 넘겨받지 않는다. 상한 40개(글에 먼저 나오는 말부터).

**구현**: `core/translation_terms.py`(`collect_translation_terms` — 고르는 규칙의 정본), `reading._translation_input`이 그것을
프롬프트로 조립, 번역 지침(`_state.py`)에 새 머리말의 뜻 한 문장. 주석 파일을 번역 요청마다 모두 읽는다 — 색인을 두면 주석을
고칠 때마다 맞춰야 하는 저장물이 하나 더 생기고, 어긋나면 낡은 풀이가 조용히 실린다(쪽 수백 장이면 문장마다 읽는 비용이
보일 수 있다 — 그때 mtime 캐시를 둔다).

**화면**: 번역 탭에 《AI 번역에 자동으로 실립니다 — 이 기사의 주석 사전 n개 · 다른 기사에서 확정한 일반 풀이 m개》 한 줄
(마우스를 올리면 표제어). 번역 라우트에 `dry_run`을 주어 같은 규칙으로 센다 — 새 라우트를 만들지 않았고 모델을 부르지 않는다.
이 줄이 없으면 《적용을 안 눌러 안 실렸나》 하고 참조 사전을 다시 누르고 번역을 다시 돌린다(사용자 지적). 참조 사전 칸과
「번역에 보내기」에는 《다른 문헌의 사전용 — 같은 문헌은 누르지 않아도 된다》를 적었다.

**하지 않은 것**: 주석 탭에서 《이 말은 다른 기사 N곳에도 있다》를 보이는 것, 참조 사전(다른 문헌)의 자동 적용. 참조 사전의 「적용」이 브라우저 메모리에만
남고 기사를 옮겨도 앞 기사의 선택이 실리는 것도 그대로다.

**시험**: `tests/test_translation_terms_d169.py`(조건 넷·사전 뜻만·최근 확정·제 확정 우선·등급 순서·dry_run이 모델을 부르지
않음·화면 한 줄).

### 덧붙임(2026-12-02) — 사전을 만들 때 다른 기사의 확정 풀이를 그대로 쓴다
사용자 고민: 같은 말의 사전을 기사마다 만들어 놓고 나중에 같은 말끼리 이어 통일할지, 다른 기사로 가서 직접 가져오게 할지.
앞쪽은 일을 만들어 놓고 치우는 순서이고(LLM이 기사마다 조금씩 다르게 쓴 풀이를 사람이 맞춘다), 뒤쪽은 연속으로 나오지 않는
말일수록 찾아다녀야 한다. **만들 때 앱이 먼저 찾는다**로 정했다(사용자 2026-12-02).

`core.translation_terms.reuse_shared_terms`가 LLM이 방금 만든 항목을 저장 전에 본다 — 번역과 **같은 규칙**(general · 확정 ·
Grammar 아님 · 사전 뜻 있음, 표제어마다 가장 최근 확정)으로 다른 단위의 풀이를 찾아, 있으면 사전 뜻·독음·범주를 그것으로 바꾸고
범위를 general로 둔다. **문맥 뜻과 해설은 LLM이 이 기사에 맞게 쓴 것을 남긴다** — 사용자가 말한 두 경우(뜻이 안 바뀌는 말 /
뉘앙스만 다른 같은 개념)가 《사전 뜻 공유 + 문맥 뜻은 기사마다》로 담긴다. 상태는 건드리지 않아 가져온 것도 검토 전이다.
단계별 생성(1·2·3단계)은 `_merge_generated_into_page`에서, 일괄 생성은 쪽 저장 직전에 부른다.

- **표지는 메모(`notes`)에 적는다.** 스키마(`additionalProperties: false`)에 칸을 더하면 옛 판이 새 파일을 검증하지 못한다 —
  서고를 옛 판에서 못 여는 변화는 되돌릴 수 없다. 메모는 사람이 지울 수 있다.
- **LLM 비용은 줄지 않는다.** 모델은 여전히 사전 뜻을 쓰고 앱이 바꿔 끼운다. 얻는 것은 비용이 아니라 《같은 말이 같은 풀이》다.
  프롬프트에 《이 말은 쓰지 말라》를 넣는 길은 모델이 따르지 않을 때 결과가 갈려 택하지 않았다.
- 확정한 주석은 원래 LLM이 덮지 않으므로(빈 사전 칸만 채운다) 이 길도 사람이 확정한 사전을 바꾸지 않는다.

시험: `tests/test_translation_terms_d169.py::test_dictionary_generation_reuses_confirmed_general_meaning`·
`::test_generation_routes_apply_reuse_before_saving`. **실제 모델로 사전을 만들어 본 것은 아니다** — 저장 길에 가짜 항목을 넣어 쟀다.

**문서 대조 검토에서 고친 것(2026-12-02)**: ① 손으로 단 주석은 `reviewed_at` 없이 accepted로 저장되어 《가장 최근 확정》
비교에서 언제나 졌다 — `core.annotation`이 사람이 본 주석을 더하거나(시각이 없을 때) 내용·사전·상태를 고칠 때 시각을 찍는다.
② 풀이를 가져오며 범주가 바뀌면 주석 유형도 범주에서 다시 정한다. ③ 확정했고 사전이 이미 있는 주석은 병합이 LLM 항목을
버리므로 재사용 수에 세지 않는다. ④ 《가져온 것도 검토 전》은 새로 생긴 주석에만 맞다 — 이미 확정한 주석의 빈 사전 칸에
들어간 풀이는 확정 상태 그대로다(이미 사람이 확정한 사전 뜻의 사본이라 그대로 두었다). 번역 탭 알림 줄의 실제 문구는
《이 기사의 주석 사전 n개 · 검토 전 k개(참고) · 다른 기사에서 확정한 일반 풀이 m개》다(위 본문의 인용은 줄인 것).
시험: `tests/test_translation_terms_d169.py::test_manual_confirmed_annotation_gets_review_stamp`·
`::test_reuse_follows_category_and_skips_kept_dictionary`.

**Codex 릴리스 리뷰에서 고친 것(2026-12-02, Critical 0 · Important 2 · Minor 1)**: ① 검토(reviewed)만 한 주석의 사전도
다른 단위의 풀이로 바꾸지 않는다 — 처음에는 accepted만 건너뛰어, LLM이 그 주석의 id를 돌려주면 사람이 본 사전 뜻이 바뀌었다.
② 《가장 최근에 고친 것》의 시각이 사전 가져오기 「덮어쓰기」와 화면 저장(annotator를 human으로 함께 보낸다)에서 찍히지
않았다 — 둘 다 찍는다(LLM 단계 생성만 사람의 확정 시각을 그대로 둔다). ③ 일괄 생성 시험이 호출 글자 수만 세던 것을
라우트를 실제로 돌려 저장된 사전 뜻을 보는 시험으로 바꿨다(`tests/test_annotation_router_merge.py::test_batch_reuses_confirmed_general_meaning`).
남긴 것으로 적었던 《병합이 reviewed 주석의 사전을 LLM 결과로 바꾼다》는 같은 날 고쳤다(아래).

**사람이 손댄 주석은 사전 생성이 덮지 않는다(2026-12-02, 사용자 지적)**: `merge_annotations`는 accepted만 지켜, 검토(reviewed)만
했거나 초안의 사전을 손으로 고치고 확정을 누르지 않은 주석은 사전 생성을 다시 돌리면 오류 없이 LLM의 것으로 바뀌었다.
`annotation_dict_llm.human_touched` — 상태가 reviewed·accepted이거나, annotator가 human이거나, LLM 초안의 `draft_id`가 떼어진 것
(사람이 고치면 `update_annotation`이 뗀다) — 이면 표제·설명·사전·유형을 그대로 두고, 사전 칸이 비어 있을 때만 채운다.
다른 기사 풀이 재사용도 같은 판정을 쓴다. 대가: 손댄 주석의 사전을 LLM에게 다시 쓰게 하려면 사전 칸을 비워야 한다.
옛 판이 `draft_id` 없이 저장한 LLM 주석도 《손댄 것》으로 읽혀 지켜진다 — 잃는 쪽보다 안 바뀌는 쪽을 골랐다.
시험: `tests/test_annotation_dict_llm.py::test_merge_keeps_human_touched_dictionary`.
