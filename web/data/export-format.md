# 웹 판 → 로컬 앱 묶음(zip) 형식 — `ctb-web-export` 1판

웹 판(고전서지 글자 읽기)의 「내보내기 ▾ → 로컬 앱으로 이어 작업 (zip)」이 만드는 파일이다.
로컬 앱(고전서지 통합 브라우저)에서 같은 쪽을 이어 교정·번역·주석하려고 쓴다. 만드는 코드는 `web/js/local-export.js`,
시험은 `tests/test_web_static.py::test_local_export_l2_l3_validate_against_local_schemas`이다.

## 왜 이 꼴인가

- 쪽마다의 OCR 결과(`ocr/`)와 레이아웃(`layout/`)은 로컬 앱 원본 저장소의 **L2 `ocr_page`·L3 `layout_page` 스키마를 그대로** 따른다
  (`schemas/source_repo/ocr_page.schema.json`·`layout_page.schema.json`). 들이는 쪽이 새 형식을 배우지 않고 같은 검증기로 확인할 수 있다.
  시험이 두 스키마로 검증한다.
- 웹에만 있는 것 — 사람이 고친 글, 번역, 엔진 판, 사진 방향 — 은 스키마를 넓히지 않고 `manifest.json`과 `text/`·`translation/`에 둔다.
- 교정을 로컬 앱의 `corrections`(글자 교정 기록)로 바꾸는 일은 **들이는 쪽 몫**이다. 웹 판은 인식기 원문(L2 `lines[].text`)과 고친 글(`text/`,
  manifest의 `corrected_text` — `corrections.schema.json`의 같은 이름 필드에 대응)을 둘 다 넘기므로 차이를 그대로 계산할 수 있다.
- 글은 인식기·사람이 낸 그대로다. 어떤 유니코드 정규화(NFC 등)도 하지 않는다 — 이체자 선택자(IVS)가 사라지지 않게.
- 휴대폰 사진은 원본 바이트도 함께 넣는다(`images/orig/`). 사진 원본은 연구 자료라, 다시 인코딩한 것만 남기면 되돌릴 수 없다.

## 차림

```
manifest.json
pdf/vol1_책.pdf                 PDF를 읽었으면 원본 그대로(권마다 한 번)
images/vol2_p0001.jpg           이미지를 읽었으면 쪽마다(바로 선 그림은 원본 바이트, 돌린 사진은 바로 세운 JPEG 품질 0.95)
images/orig/vol2_p0001.jpg      돌린 사진의 원본 바이트(EXIF 방향 표지가 붙은 그대로)
ocr/vol1_p0003.json             L2 ocr_page
layout/vol1_p0003.json          L3 layout_page
text/vol1_p0003.txt             사람이 고친 글(UTF-8, 줄마다 \n) — 교정한 쪽만
translation/vol1_p0003.txt      번역(있는 쪽만)
```

파일 이름의 줄기는 `<part_id>_p<쪽 번호 네 자리>`다.

## 권(part)과 쪽 번호

| 읽은 것 | 권 | `page_number` |
|---|---|---|
| PDF 하나 | PDF마다 권 하나(`vol1`, `vol2` … 처음 나온 차례) | PDF의 원래 쪽 번호(3쪽만 읽었으면 3) |
| 이미지 여러 장 | 모두 함께 권 하나 | 넣은 차례(1부터) |

## manifest.json

```json
{
  "format": "ctb-web-export",
  "format_version": 1,
  "created": "2026-11-29T00:00:00Z",
  "app": "ctb-web",
  "parts": [
    { "part_id": "vol1", "kind": "pdf", "name": "책.pdf", "source": "pdf/vol1_책.pdf", "page_count": 9,
      "sha256": "3f2a…(64자)" },
    { "part_id": "vol2", "kind": "images", "name": null, "source": null, "page_count": 2, "sha256": null }
  ],
  "pages": [
    {
      "order": 1, "part_id": "vol1", "page_number": 3, "name": "책.pdf",
      "image": null, "image_sha256": null, "image_original": null, "image_original_sha256": null,
      "image_width": 1200, "image_height": 1600, "rotation": 0, "exif_orientation": null,
      "ocr": "ocr/vol1_p0003.json", "layout": "layout/vol1_p0003.json",
      "corrected_text": "text/vol1_p0003.txt", "proofed": true, "edited_lines": 1, "line_count_mismatch": false,
      "translation": "translation/vol1_p0003.txt", "translation_meta": "Claude (Anthropic) · … · 3.1초",
      "translation_stale": false,
      "engine": { "id": "koten", "name": "NDL古典籍OCR-Lite 1.4.3", "version": "1.4.3" },
      "missing_image": false
    }
  ]
}
```

| 필드 | 뜻 |
|---|---|
| `parts[].source` | 원본 PDF가 zip 안에 있으면 그 경로, 없으면 `null`(새로 고친 뒤 파일을 다시 안 올림) |
| `parts[].sha256`·`pages[].image_sha256`·`image_original_sha256` | 그 파일 바이트의 SHA-256(16진 소문자). 들이는 쪽이 zip 손상을 가린다. 파일이 없으면 `null` |
| `pages[].image` | 이미지 권의 쪽 그림 경로. PDF 권은 `null`(그림은 `parts[].source`의 그 쪽) |
| `pages[].image_original` | 돌린 사진의 원본 바이트 경로(`images/orig/`). 바로 선 그림·PDF는 `null` |
| `pages[].corrected_text` | 사람이 고친 글. 교정하지 않은 쪽(글이 인식 그대로이고 「교정 끝」도 안 누름)은 `null` — 인식 글은 L2에 있다 |
| `image_width`·`image_height` | **줄 상자(bbox)의 좌표계**인 그림 크기(px). PDF 쪽은 웹 판이 그린 크기(뷰포트×2.0, 긴 변 4,000px 한도)라 로컬 앱이 그린 크기와 다를 수 있다 — 들일 때 이 값으로 배율을 맞춘다(로컬 앱 D-087과 같은 방식). 옛 결과는 `null` |
| `exif_orientation` | 휴대폰 사진의 원래 EXIF 방향(2~8). 그림은 이미 바로 세워 다시 저장했고 상자도 그 좌표계다. 바로 선 그림·PDF는 `null` |
| `proofed` | 「이 쪽 교정 끝」을 눌렀는가 |
| `edited_lines` | 인식기 원문과 다른 줄 수. 줄 수가 달라졌으면 `null` |
| `line_count_mismatch` | 고친 글의 줄 수가 인식기 줄 수와 다르다(줄을 더하거나 지움) — 이때 `text/`의 i번째 줄과 L2의 i번째 상자는 짝이 아니다 |
| `translation_stale` | 번역한 뒤 원문을 고쳤다(번역이 낡았을 수 있다) |
| `engine` | 엔진 판독이면 `{id, name, version}`, LLM 판독이면 `{id: "llm", provider, model}`. 옛 결과는 `null` |
| `missing_image` | 이 창에 원본 파일이 없어 그림을 넣지 못했다(글·상자는 있다) |

## ocr/*.json (L2) — 웹 판이 채우는 값

- `ocr_engine`·`ocr_config.engine`: `<엔진>@<판>` — `ndlocr-lite-web@2.0.0` · `ndlkotenocr-lite-web@1.4.3` ·
  `paddleocr-korean-web@PP-OCRv5`, LLM은 `llm:<회사 id>/<모델>`(예 `llm:openai/gpt-…`). 판을 모르는 옛 결과는 `@` 없이.
  로컬 앱의 엔진 이름과 섞이지 않게 `-web`을 붙였다(모델은 같아도 실행기가 다르다).
- `ocr_config`에는 스키마가 이름을 적은 키(`engine`·`language`·`direction`·`char_boxes`)만 쓴다.
- `ocr_config.char_boxes`: 글자 상자를 어떻게 정했는지 방법별 줄 수 — `ctc`(인식기가 글자를 낸 위치)·`ink`(줄 그림의 먹 분포)·`even`(먹이 없어 고르게 나눔)·`line_only`(글자 상자 없음, 줄 상자만). D-163.
- `ocr_config.direction`: 줄 상자가 반 넘게 세로로 길면 `vertical_rtl`, 아니면 `horizontal_ltr`.
- `ocr_results`: 블록 하나(`layout_block_id: "pNN_b01"`). `lines[].text`는 **인식기가 읽은 그대로**(교정 전)다.
- `lines[].characters`: 글자별 확신도나 글자 상자가 있을 때. 글자 상자는 **가능한 한 글자 단위로** 정한다(D-163) —
  PaddleOCR은 인식기 위치(CTC), NDL 엔진은 줄 그림의 먹 분포, 먹이 안 보이면 고르게 나눔. 이체자 선택자·결합 부호처럼
  글자 수와 상자를 맞출 수 없는 줄만 `characters`의 `bbox: null`(또는 `characters: null`)로 줄 단위에 남는다. 글자는 코드포인트 단위.
  스키마의 `char`는 한 코드포인트라, 이체자 선택자(U+E0100~·U+FE00~)나 결합 문자가 붙어 두 코드포인트가 되는 글자가 있는 줄은
  `characters: null`이다(글은 `text`에 그대로).
- LLM 판독은 줄 상자가 없어 `bbox: null`이다.

```json
{
  "part_id": "vol1", "page_number": 3, "image_width": 1200, "image_height": 1600, "rotation": 0,
  "ocr_engine": "ndlkotenocr-lite-web@1.4.3",
  "ocr_config": { "engine": "ndlkotenocr-lite-web@1.4.3", "language": "classical_japanese_chinese", "direction": "vertical_rtl",
                  "char_boxes": { "ctc": 0, "ink": 1, "even": 0, "line_only": 0 } },
  "ocr_results": [{
    "layout_block_id": "p03_b01",
    "lines": [
      { "text": "天地玄", "bbox": [900, 100, 960, 400],
        "characters": [{ "char": "天", "bbox": [900, 100, 960, 198], "confidence": 0.99 },
                       { "char": "地", "bbox": [900, 198, 960, 301], "confidence": 0.5 },
                       { "char": "玄", "bbox": [900, 301, 960, 400], "confidence": 1 }] }
    ]
  }]
}
```

## layout/*.json (L3)

웹 판은 레이아웃을 따로 나누지 않는다. 본문 블록 하나 — `bbox`는 줄 상자의 합집합(상자가 없으면 쪽 전체),
`block_type: "main_text"`, `analysis_method: "auto_detect"`. 줄 상자도 그림 크기도 없는 쪽(옛 LLM 결과)은 L3를 만들지 않고 `layout: null`이다.

## 판 올리기

필드를 더하기만 하면 `format_version`을 그대로 두고, 뜻을 바꾸거나 빼면 올린다. 들이는 쪽은 모르는 `format_version`이면 거부한다.

## 로컬 앱에서 들이기

로컬 앱 「새 문헌 → 로컬 파일」에 이 zip **하나만** 올리면(끌어다 놓아도 된다) `POST /api/documents/import-web-bundle`이 새 문헌으로 연다.

| 묶음 | 로컬 앱 |
|---|---|
| `source/*.pdf`·`images/*` | 권마다 L1 PDF(그림 권은 한 PDF로 묶고, 빠진 그림은 빈 쪽) |
| `ocr/*.json` | L2 — 좌표계는 `image_width` 그대로. 글자 상자가 빈 줄은 이 PC에서 그린 쪽 그림의 먹 분포로 채운다 |
| `layout/*.json` | L3 |
| `text/*.txt` | L4 확정본 |
| `translation/*.txt` | 해석 저장소 쪽 「비고」 — 번역(L6)은 편성 단위에 묶이고 경계는 사람이 정하므로 들이기가 만들지 않는다 |

모르는 `format`·`format_version`, 폴더를 벗어나는 이름, SHA-256 불일치, PDF가 아닌 PDF는 거부하고 문헌을 만들지 않는다. 원본 PDF가 묶음에 없는 권은 건너뛰고 경고로 알린다.
