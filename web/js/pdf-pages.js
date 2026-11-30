/**
 * PDF 쪽을 이미지로 — PDF.js 3.11.174(같은 사이트의 vendor/에서 읽는다).
 *
 * 왜 처음부터 싣지 않고 필요할 때 읽는가: 이미지 한 장만 읽는 사람에게 320KB를 더 받게 할 까닭이 없다.
 * PDF.js 3.x는 ES 모듈이 아니라 전역(pdfjsLib)을 만드는 스크립트라 <script>로 붙인다(CSP 'self' 안).
 */

const BASE = "vendor/pdfjs/3.11.174/";
let loading = null;

function loadLib() {
  if (loading) return loading;
  loading = new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = BASE + "pdf.min.js";
    s.onload = () => {
      const lib = globalThis.pdfjsLib || globalThis["pdfjs-dist/build/pdf"];
      if (!lib) {
        reject(new Error("PDF 읽기 도구를 불러오지 못했습니다. 페이지를 새로 고쳐 보세요."));
        return;
      }
      lib.GlobalWorkerOptions.workerSrc = BASE + "pdf.worker.min.js";
      resolve(lib);
    };
    s.onerror = () => reject(new Error("PDF 읽기 도구를 불러오지 못했습니다. 페이지를 새로 고쳐 보세요."));
    document.head.appendChild(s);
  });
  return loading;
}

/** PDF 파일(ArrayBuffer)을 연다. 출력: PDFDocumentProxy */
export async function openPdf(arrayBuffer) {
  const lib = await loadLib();
  // isEvalSupported:false — 글꼴 처리에 eval을 쓰지 않게 한다(CSP가 막는다).
  return lib.getDocument({ data: new Uint8Array(arrayBuffer), isEvalSupported: false }).promise;
}

/**
 * 쪽 하나를 canvas에 그린다.
 * 배율: 로컬 앱처럼 기본 2.0(72dpi 기준 144dpi)으로 그리되, 긴 변이 4000px을 넘지 않게 줄인다
 * (아주 큰 지면에서 브라우저 메모리가 넘치지 않게).
 * 출력: HTMLCanvasElement
 */
export async function renderPage(pdf, pageNumber) {
  const page = await pdf.getPage(pageNumber);
  const base = page.getViewport({ scale: 1 });
  const scale = Math.min(2.0, 4000 / Math.max(base.width, base.height));
  const vp = page.getViewport({ scale });
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(vp.width);
  canvas.height = Math.round(vp.height);
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  try {
    await page.render({ canvasContext: ctx, viewport: vp }).promise;
  } finally {
    // 여러 쪽을 차례로 그릴 때 쪽마다 쌓이는 내부 자료(그림·글꼴 조각)를 바로 놓는다
    page.cleanup();
  }
  return canvas;
}
