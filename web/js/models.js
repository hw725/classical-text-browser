/**
 * 모델 설정 — 웹 판이 받는 모델의 정본은 이 파일 한 곳이다.
 *
 * 해시·크기는 로컬 앱의 표와 **같은 값**이어야 한다:
 *   NDLOCR-Lite   → src/ocr/ndlocr/__init__.py 의 MODELS
 *   古典籍OCR-Lite → src/ocr/ndlkotenocr/__init__.py 의 MODELS
 * `tests/test_web_static.py`가 둘을 맞춰 본다. 판을 올릴 때는 저쪽을 먼저 고치고 여기를 따라 고친다.
 *
 * 받는 곳: NDL 원본 저장소의 **태그** 주소(raw.githubusercontent.com). 태그에 고정하는 까닭은
 * 원본이 같은 파일명으로 다른 모델을 다시 낸 적이 있어서다(古典籍 1.4.0 — AGENTS.md 의존성 표).
 * 받은 뒤 SHA-256을 맞춰 보고, 다르면 저장하지 않는다.
 *
 * 개발·검증: `serve_local.py --models`로 띄우고 주소에 `?models=local`을 붙이면, 이 PC의
 * 로컬 앱 모델 캐시(~/.cache/classical-text-browser/…)를 같은 사이트에서 받는다. 이 갈래는
 * 127.0.0.1·localhost에서만 켜진다.
 */

export const ENGINES = {
  ndlocr: {
    id: "ndlocr",
    engineName: "NDLOCR-Lite 2.0.0",
    version: "2.0.0",
    baseUrl: "https://raw.githubusercontent.com/ndl-lab/ndlocr-lite/2.0.0/src/model/",
    localDir: "ndlocr",
    charset: "data/charset-ndlocr.json",
    // 원본 엔진이 ORT_ENABLE_ALL로 세션을 연다
    graphOptimization: "all",
    files: [
      {
        key: "det",
        name: "deim-s-1024x1024-261124.onnx",
        sha256: "f9a41c8453dd687f370bee199fd6d47ecf583cc14f1d839a0b416db39b356e8c",
        size: 40280965,
        input: { width: 800, height: 800 }, // 이름은 1024지만 입력은 800×800이다
      },
      {
        key: "p30",
        name: "parseq-ndl-24x256-30-tiny-499epoch-261124.onnx",
        sha256: "063ec5b3201bce79d56c3ad73b5726cf76ec6a82f42e11a89466ae683755296c",
        size: 36738502,
        input: { width: 256, height: 24 },
      },
      {
        key: "p50",
        name: "parseq-ndl-24x384-50-tiny-278epoch-261124.onnx",
        sha256: "d3dd9e7733aeff5c9f50687c7da6e8d01915a0bf07cfbefe1d9ac58241c61471",
        size: 37808553,
        input: { width: 384, height: 24 },
      },
      {
        key: "p100",
        name: "parseq-ndl-24x768-100-tiny-153epoch-261124.onnx",
        sha256: "06462b0dbd5b0b8508545c8c3d485cf20dbf4ffa652fe145e69c9e7457080602",
        size: 42588187,
        input: { width: 768, height: 24 },
      },
      // 표 구조 모델(tablecenternet_s_800_v3.onnx, 28MB)은 1단계에서 받지 않는다.
    ],
  },
  koten: {
    id: "koten",
    engineName: "NDL古典籍OCR-Lite 1.4.3",
    version: "1.4.3",
    baseUrl: "https://raw.githubusercontent.com/ndl-lab/ndlkotenocr-lite/1.4.3/src/model/",
    localDir: "koten",
    charset: "data/charset-koten.json",
    // 원본 엔진(rtmdet.py·parseq.py 1.4.3)은 그래프 최적화를 끄고(ORT_DISABLE_ALL) 연다.
    // 웹 판은 켠다(all): onnxruntime-web wasm에서 끄면 모델 여는 데 47초·쪽당 15~30초였고, 켜면 9.9초·6~8초였다.
    // 켠 채로 표본 4쪽 57줄이 파이썬 엔진과 글자·상자까지 같았다(2026-11-29 실측). 판을 올리면 다시 대조한다.
    graphOptimization: "all",
    files: [
      {
        key: "det",
        name: "rtmdet-s-1280x1280.onnx",
        sha256: "f46267754d406431f6e035f9e20b8552af8ff1ab5ca13bcac8f4b1abbd02090c",
        size: 40188733,
        input: { width: 1024, height: 1024 }, // 이름은 1280지만 입력은 1024×1024다
      },
      {
        key: "rec",
        name: "parseq-ndl-32x384-tiny-10.onnx",
        sha256: "fd75b2c435d053fab9f9e563393ee5b6654a41434b2358b50fb63498a2c85b79",
        size: 42442247,
        input: { width: 384, height: 32 },
      },
    ],
  },
  /**
   * hangul: PaddleOCR PP-OCRv5 — 검출(다국어 공용 mobile det) + 한국어 인식(korean mobile rec).
   *   출처는 PaddlePaddle 공식 Hugging Face 조직의 ONNX 판(변환 없이 그대로), 라이선스 Apache-2.0.
   *   주소는 `main`이 아니라 **커밋 해시**에 고정한다(해시 검증이 판 바뀜을 잡는다). 크기·SHA-256은
   *   HF tree API의 LFS 값이고, 2026-11-29에 받은 파일 몸으로 다시 맞춰 보았다.
   *   글자표: 인식 모델 inference.yml의 PostProcess.character_dict(11,945자) → data/charset-paddle-korean.json.
   *   출력 갈래는 앞에 blank, 뒤에 공백 하나가 붙어 11,947이다(실제 모델 출력 차원으로 확인).
   *   검출 설정은 모델 yml(resize_long 960)이 아니라 PaddleX OCR 파이프라인 값(64·min·4000)이다 —
   *   로컬 앱이 쓰는 파이프라인이 limit_side_len을 넘겨 모델 값을 덮는다(engine/paddle.js 머리말).
   *   받는 곳: huggingface.co의 resolve 주소는 파일 몸을 *.hf.co(내용 전달망)로 넘겨준다 — CSP에 둘 다 있다.
   */
  hangul: {
    id: "hangul",
    engineName: "PaddleOCR PP-OCRv5 한국어",
    version: "PP-OCRv5",
    localDir: "paddle",
    charset: "data/charset-paddle-korean.json",
    graphOptimization: "all",
    det: { limitSideLen: 64, limitType: "min", maxSideLimit: 4000, thresh: 0.3, boxThresh: 0.6, unclipRatio: 1.5, maxCandidates: 1000 },
    rec: { height: 48, baseWidth: 320, maxWidth: 3200 },
    files: [
      {
        key: "det",
        name: "PP-OCRv5_mobile_det.onnx",
        url: "https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det_onnx/resolve/e6f4fa85f00e168c862bc462aebca69eef9b3d3d/inference.onnx",
        sha256: "a431985659dc921974177a95adcfbb90fd9e51989a5e04d70d0b75f597b6e61d",
        size: 4826518,
      },
      {
        key: "rec",
        name: "korean_PP-OCRv5_mobile_rec.onnx",
        url: "https://huggingface.co/PaddlePaddle/korean_PP-OCRv5_mobile_rec_onnx/resolve/5c6f574b8e2230adf4287b33e736d71b9fabd28e/inference.onnx",
        sha256: "92f0b7785e64fc9090106a241cf4c1eb97472824558272751b88a2a4476d3a08",
        size: 13418787,
      },
    ],
  },
};

/**
 * 받기 승인 전인 엔진 — 지금은 없다. 새 엔진은 여기에 먼저 두고(코드 뼈대·가짜 모델 시험만),
 * 사용자 승인 뒤 ENGINES로 옮기며 CSP connect-src에 받는 호스트를 더한다. 여기 있는 호스트가
 * CSP에 있으면 시험이 깨진다(승인 없이 열리지 않게).
 */
export const PENDING_ENGINES = {};

/** 개발용 로컬 모델 갈래가 켜졌는가(127.0.0.1·localhost + ?models=local). */
export function useLocalModels(loc = globalThis.location) {
  if (!loc) return false;
  const host = loc.hostname;
  if (host !== "127.0.0.1" && host !== "localhost") return false;
  return new URLSearchParams(loc.search).get("models") === "local";
}

/** 모델 파일 하나의 받는 주소. */
export function modelUrl(engine, file, loc = globalThis.location) {
  if (useLocalModels(loc)) return `_local-models/${engine.localDir}/${file.name}`;
  return file.url || engine.baseUrl + file.name;
}

/** 엔진 모델 전체 바이트 수 */
export function totalSize(engine) {
  return engine.files.reduce((s, f) => s + f.size, 0);
}

/** 사람이 읽는 크기(MiB 기준, 로컬 앱 문서의 「약 150MB」와 같은 셈) */
export function formatSize(bytes) {
  const mb = bytes / (1024 * 1024);
  return mb >= 10 ? `${Math.round(mb)}MB` : `${mb.toFixed(1)}MB`;
}
