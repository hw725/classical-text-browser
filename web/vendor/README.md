# web/vendor — 같은 사이트에서 내보내는 바깥 라이브러리

CDN을 부르지 않는다(CSP `script-src 'self'`). 판을 폴더 이름에 고정하고, 필요한 파일만 옮겨 둔다.

| 폴더 | 판 | 받은 곳 | 라이선스 | 옮긴 파일 |
|---|---|---|---|---|
| `onnxruntime-web/1.31.1/` | 1.31.1 (npm 2026-10-26 발행) | npm `onnxruntime-web@1.31.1`의 `dist/` | MIT © Microsoft (`LICENSE` — 패키지에 LICENSE가 없어 로컬 앱 `src/app/static/vendor/onnxruntime-web/LICENSE`의 같은 MIT 원문을 옮겼다) | `ort.webgpu.min.mjs`, `ort-wasm-simd-threaded.asyncify.mjs`, `ort-wasm-simd-threaded.asyncify.wasm` |
| `pdfjs/3.11.174/` | 3.11.174 | 로컬 앱 `src/app/static/vendor/pdfjs/`의 사본(원본 npm `pdfjs-dist@3.11.174`) | Apache-2.0 © Mozilla (`LICENSE`) | `pdf.min.js`, `pdf.worker.min.js` |
| `pdf-lib/1.17.1/` | 1.17.1 (npm 2021-11-07 빌드) | npm `pdf-lib@1.17.1`의 `dist/` (꾸러미 SHA-256 a7cc1eaf…4a1c) | MIT © Andrew Dillon (`LICENSE`) | `pdf-lib.esm.min.js` — 검색되는 PDF에서 원본 PDF 쪽을 그대로 옮긴다(D-163). 의존 라이브러리(pako 등)가 묶여 있고 eval을 쓰지 않는다 |

## 왜 onnxruntime-web은 webgpu 묶음 하나만 싣는가

`ort.webgpu.min.mjs`는 WebGPU와 wasm(CPU) 실행기를 **둘 다** 담는다 — 그래픽 카드가 없거나 WebGPU를 못 쓰는
브라우저도 같은 파일로 CPU에서 돈다. 따로 `ort.wasm.min.mjs`(+14.8MB wasm)를 더 실으면 같은 일을 하는
파일이 둘이 된다. 대가는 wasm 파일이 28.7MB(asyncify판)로 큰 것이다 — 첫 방문 한 번만 받는다.

## SHA-256 (옮긴 때 2026-11-29)

```
329cd956772397a1aedd668e911195d39afefb182f6fc14aafa4f08ac8d8f379  onnxruntime-web/1.31.1/ort.webgpu.min.mjs
59cf781530e1a16df2a291d78798e3ec1152467edaec402d6f9599d85047c302  onnxruntime-web/1.31.1/ort-wasm-simd-threaded.asyncify.mjs
ca319e9539cd0f1e291cf56074760121eaf39650f5dbf84b6e52c07f4b2944ec  onnxruntime-web/1.31.1/ort-wasm-simd-threaded.asyncify.wasm
d99b077f829c5b53ca8e835b319eacc5e2792f2bf0842843fa8e8a52585ed406  pdfjs/3.11.174/pdf.min.js
bd6aa02a18e40c8ed5f768e5037940c0322467799e0b421f8030c9645bc4779f  pdfjs/3.11.174/pdf.worker.min.js
72c052d97b4d5d9fa6cdbdcb7ad709f03d4ddb1122390cb3afeba4d88651d969  pdf-lib/1.17.1/pdf-lib.esm.min.js
```

판을 올릴 때는 새 폴더(`<판>/`)를 만들고 `js/ocr-worker.js`·`js/pdf-pages.js`의 경로와
`tests/test_web_static.py::test_vendor_versions_and_licenses`를 함께 고친다.
