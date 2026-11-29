# 웹 글꼴

바깥 글꼴 서버(Google Fonts 등)를 쓰지 않는다. CSP가 `font-src 'self'`라서 이 폴더의 파일만 읽힌다.

**서브셋하지 않았다.** 설치된 TTF의 글리프를 전부 그대로 woff2로 바꿨다(fontTools `flavor="woff2"`,
글리프 수가 원본과 같은지 확인했다). 한자를 수시로 쓰므로, 나중에 나오는 글자가 빠지면 안 된다.
경로에 판 번호가 들어 있어 `netlify.toml`이 길게 캐시한다. 판을 바꾸면 폴더를 새로 만든다.

| 쓰는 곳 | 글꼴 · 판 | 파일 | 바이트 | 글리프 | SHA-256 | 라이선스 |
|---|---|---|---|---|---|---|
| 화면 기본 | Pretendard GOV Variable 1.3.9(1.309) | `pretendard-gov/1.3.9/PretendardGOVVariable.woff2` | 5,407,948 | 23,410 | `5c8ae157d95f645ced4dd44274b6df2d14471f276de1cd7e52162f79905f2e13` | SIL OFL 1.1 |
| 고정폭(파일 이름·키 끝자리) | Sarasa Fixed K 0.18.7 Regular | `sarasa-fixed-k/0.18.7/SarasaFixedK-Regular.woff2` | 5,287,052 | 57,355 | `367edb901eb519802a8075d201a8e35d35c9ffe3e3e097ae60f901fdf01d72ed` | SIL OFL 1.1 |
| 결과 글(한자·가나·한글이 섞임) | Spoqa Han Sans Neo 1.1.0(1.100) Regular | `spoqa-han-sans-neo/1.1.0/SpoqaHanSansNeo-Regular.woff2` | 8,955,652 | 44,009 | `02e0b7c82231ad90087029c5b106c6cef9da4c375cbc6908dac244f9416763c4` | SIL OFL 1.1 |

- 원본: 이 PC의 `%LOCALAPPDATA%\Microsoft\Windows\Fonts`(`PretendardGOVVariable.ttf`, `sarasa-fixed-k-regular.ttf`,
  `SpoqaHanSansNeo-Regular.ttf`).
- 라이선스 원문 `LICENSE.txt`는 각 글꼴 저장소에서 받았다:
  `orioncactus/pretendard`, `be5invis/Sarasa-Gothic`, `spoqa/spoqa-han-sans`. 형식만 바꾼 것이라 OFL의
  《수정판》이 아니다. 그래서 예약 글꼴 이름(Pretendard·Source·Spoqa Han Sans)을 그대로 쓴다.
- 굵은 글씨는 Pretendard GOV Variable의 가변 축이 맡는다. Spoqa·Sarasa는 Regular 하나만 싣는다. 결과 칸과
  고정폭 칸에는 굵은 글씨가 없다.
- 세리프(Noto Serif KR)는 쓰는 곳이 없어 싣지 않았다.
- 브라우저는 그 글꼴을 쓰는 글이 화면에 나올 때만 받는다. 첫 화면은 Pretendard만 받는다. `font-display: swap`이라
  다 받기 전에는 기기 글꼴로 먼저 보인다.
