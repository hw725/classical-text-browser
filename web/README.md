# 웹 판(1단계) — 서버 없이 브라우저에서 읽는 OCR

스캔한 쪽 하나를 올리면 **브라우저 안에서** NDLOCR-Lite 2.0.0 또는 NDL古典籍OCR-Lite 1.4.3으로 읽는다.
이미지와 결과는 브라우저 밖으로 나가지 않는다. 바깥 요청은 모델 받기(NDL 원본 GitHub 태그) 하나다.

## 이 PC에서 띄우기 (PowerShell)

```powershell
cd C:\Users\junto\Downloads\head-repo\hw725\classical-text-browser
uv run python web/serve_local.py --models
```

브라우저에서 `http://127.0.0.1:8791/?models=local`을 연다. `--models`와 `?models=local`은 이 PC의 로컬 앱
모델 캐시를 같은 사이트에서 받게 하는 개발용 갈래다(127.0.0.1에서만 켜진다). 빼면 GitHub에서 받는다.
포트가 쓰이고 있으면 `--port 8800`처럼 바꾼다. 끌 때는 그 창에서 Ctrl+C.

## 왜 이렇게 짰는가

- **전처리·읽기 순서는 파이썬 원본을 셈 단위까지 옮겼다**(`js/engine/`). OCR 모델은 입력 화소가 1만 달라도
  글자가 바뀔 수 있다. PIL bicubic(고정소수점 22비트, 가로·세로 순서 규칙 포함)과 OpenCV 쌍선형(11비트 계수)을
  바이트까지 맞췄고, XY-cut·행 정렬·해밀턴 경로 평활화도 파이썬 `sorted`·`networkx`의 순서를 따른다.
  검증: 표본 4쪽에서 파이썬 엔진과 줄 수·줄 상자·글자가 모두 같다(NDLOCR 66/66줄, 古典籍 57/57줄, 2026-11-29).
  알려진 차이 하나 — OpenCV 쌍선형 **세로 확대**의 맨 위·아래 행에서 ±1이 나는 경우가 작은 시험 이미지(5×3)에서만
  보였고 원인은 찾지 못했다. 행 이미지는 대개 세로로 **줄이므로** 이 갈래를 드물게 탄다 — 표본 4쪽의 인식 결과는
  모두 같았지만, 그 화소를 바이트로 대조하지는 않았다.
- **모델 실행은 Worker에서**(`js/ocr-worker.js`) — 화면이 멈추지 않는다. `engine/pipeline.js`는 onnxruntime을 몰라
  node에서 가짜 실행기로 시험할 수 있다.
- **모델 표는 `js/models.js` 한 곳.** 해시·크기는 로컬 앱 표와 같아야 하고 `tests/test_web_static.py`가 맞춰 본다.
- **응답 머리·배포 설정의 정본은 저장소 루트 `netlify.toml`**(`web/_headers`는 두지 않는다 — 두 곳에 두면
  어느 쪽이 이기는지 Netlify 규칙에 기대게 된다). `serve_local.py`도 그 파일을 읽어 같은 경로 규칙으로
  같은 머리를 붙인다. COOP·COEP가 있어야 wasm 다중 스레드가 켜진다. 캐시는 판 번호가 붙은 `vendor/<이름>/<판>/`만
  길게(immutable), 나머지는 `no-cache`(고친 것이 바로 보이게).
- **계산 나누기(기본 `auto`)**: WebGPU가 있으면 탐지기만 그래픽 카드, 행 인식기는 CPU 다중 스레드.
  인식기는 행마다 작은 계산을 여러 번 하는데 WebGPU는 부를 때마다 드는 비용이 커서 전부 WebGPU로 돌리면
  오히려 느렸다(이 PC 실측: 쪽당 10~31초 → 나눠 쓰면 1.3~5.4초). WebGPU가 없으면 CPU로만 돌고 화면에 까닭을 알린다.
- **古典籍 모델은 그래프 최적화를 켠다**(원본 엔진은 끈다). 끄면 wasm에서 모델 여는 데 47초·쪽당 15~30초였고,
  켜도 표본 결과가 글자·상자까지 같았다. 판을 올리면 다시 대조한다.
- `data/llm-providers.json`은 다른 작업(설정 화면)이 만드는 공유 파일이다 — 1단계는 읽지도 쓰지도 않는다.

## 주소 뒤에 붙이는 검증용 값

`?ep=wasm`(WebGPU를 쓰지 않음), `?ep=webgpu`(모두 WebGPU), `?threads=1`(CPU 스레드 수).

## 배포 전 점검

`uv run python -m pytest tests/test_web_static.py -q` — 머리·캐시 규칙, 깨진 링크, 바깥 주소(CSP `connect-src`),
모델 표·글자표가 로컬 앱과 같은지, 전처리(node)를 본다. 배포는 Netlify가 `netlify.toml`의 `publish = "web"`을
그대로 올린다(빌드 명령 없음).
