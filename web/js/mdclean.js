// 깔끔한 마크다운 — 읽은 쪽들을 문단·제목이 있는 마크다운 한 편으로 만든다. AI를 쓰지 않는다.
//
// 판정 근거는 줄 상자(좌표·높이)뿐이다. 화면(DOM)을 건드리지 않는 순수 함수라 node로 시험한다.
//   1. 레이아웃 줄바꿈 지우기: 줄이 본문 단 오른쪽 끝까지 찼으면 다음 줄과 잇는다. 다음 줄이 들여 쓰였거나,
//      줄 간격이 벌어졌거나, 앞 줄이 짧게 끝났으면 새 문단. 이을 때 한자·가나가 맞닿으면 붙이고 그 밖은 공백.
//      (한글 조판은 낱말 가운데서도 줄을 바꾸므로 공백이 틀린 자리가 생긴다 — 글자는 그대로이고 「AI로 다듬기」가 고칠 수 있다)
//   2. 머리말·꼬리말: 쪽 맨 위·맨 아래 줄을 숫자를 지운 꼴로 견주어 여러 쪽에 되풀이되면 지운다.
//   3. 쪽 번호: 맨 위·아래 줄이 숫자(로마 숫자·「- 12 -」 꼴 포함)뿐이면 쪽 번호 — 지우기·[p.N] 표지·그대로.
//   4. 제목: 짧고 단 가운데 놓인 줄, 또는 본문 줄보다 뚜렷이 큰 짧은 줄. 수준은 번호 꼴(Ⅰ. / 1. / 가. …)이
//      처음 나온 차례로 정한다.
//   5. 각주: 쪽 아래 작은 글자 덩어리(번호 줄 「7)」을 품고 쪽 끝까지)는 본문에서 빼서 문서 끝 「각주」 묶음에 쪽 표지
//      [p.N]와 함께 둔다 — 본문은 각주를 건너 다음 쪽과 잇는다. 글자 크기가 본문과 같으면 본문으로 두고 문단만 나눈다.
//      번호 줄 다음의 내어쓴 줄(「①」「7)」 폭만큼 들어간 줄)은 그 항목의 둘째 줄이다.
//      본문에 붙은 참조(「되었다7)」, 같은 줄의 작은 숫자 상자)와 짝지은 각주는 마크다운 각주([^7] / [^7]: …)로 낸다 —
//      번호가 문서 하나로 이어지면 앞 참조보다 큰 번호만, 쪽마다 다시 시작하면 키에 쪽을 붙인다([^p6-7]). 짝 못 지은
//      각주는 「각주」 아래 평문으로 두고 알린다(참조 없는 정의는 마크다운이 그리지 않는다). 바꾼 번호 토막은
//      report.footnoteMarks에 있다 — 글자 보존 대조에서 지운 머리말처럼 센다.
//      글 끝 미주(「註」「Notes」 홀로 줄 뒤 (1)부터 차례로 이어지는 문단)도 같은 규칙으로 잇는다. 본문 참조는 붙은 「(6)」도
//      받되, 이은 줄의 머리였던 「(6)」(개요 번호)는 줄 머리 표지로 막는다. 짝 못 지은 미주는 제자리에 평문으로 둔다.
//   6. 세로쓰기 쪽은 열 좌표를 90° 돌려(오른쪽 열 = 맨 위 줄) 위 규칙을 그대로 쓴다 — 펼침은 오른쪽 쪽부터, 2단 조판은
//      위 단부터. 줄 상자가 없거나(LLM 판독) 교정으로 줄 수가 바뀐 쪽은 글 길이로 판정한다(이웃 줄보다 짧게 끝난 줄 뒤가
//      문단 끝, 들여 쓴 줄은 새 문단). 어느 쪽으로도 못 하는 쪽만 줄바꿈을 그대로 두고 알린다.
//   7. 인용: 본문 단보다 1.5자 이상 들여 쓴 두 줄 이상 덩어리(앞뒤 줄보다 왼쪽이 들어가고, 가지런하고, 목록·표가 아닌)는
//      「> 」로 낸다 — 그 줄은 제목이 되지 않는다. 시구처럼 줄 끝이 들쭉날쭉하거나 짧고 고르면 줄바꿈을 지킨다.
//      제목은 보수적으로 — 가운데 놓였을 뿐 크지 않은 줄이 작거나 마침표로 끝나면 문단이다.
// 글자는 한 자도 바꾸지 않는다 — plainOf()로 견주면 지운 머리말·쪽 번호만 빠진다(시험이 본다).

const ROMAN = /^(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]+|[IVXLC]+|[ivxlc]+)$/;
const CJK = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u;
// 전각 문장부호·기호(「。」「、」「「」」「・」「　」 따위 — 유니코드로는 Common 문자라 CJK에 안 걸린다)까지 넣은 꼴.
// 줄 이음에서 앞뒤가 모두 이 꼴이면 붙인다 — 일본어·한문 조판은 줄 끝 「。」 뒤 「「」에도 공백을 두지 않는다
const WIDE = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}　-〿・！-｠]/u;

/** 줄 길이 재기용 폭 — 전각(한자·가나·한글·전각 부호)은 1, 반각(라틴·숫자·반각 부호)은 0.5 */
const textWidth = (s) =>
  Array.from(String(s || "")).reduce((a, c) => a + (WIDE.test(c) || /[가-힣]/.test(c) ? 1 : 0.5), 0);

/** 값 목록의 분위수(작은 목록에서도 끝 값을 고르게: 아래쪽은 내림, 위쪽은 올림) */
function quantile(vals, q) {
  const s = [...vals].sort((a, b) => a - b);
  if (!s.length) return 0;
  const k = (s.length - 1) * q;
  return s[q < 0.5 ? Math.floor(k) : Math.ceil(k)];
}
const median = (vals) => quantile(vals, 0.5);

/**
 * 쪽 번호 줄이면 그 번호(글자 그대로), 아니면 null. 「- 93 -」「— 103 —」「(12)」「iv」
 * 번호는 한 덩어리여야 한다 — 「42 30」(「42 漢文古典硏究第30輯」 머리말에서 한자가 빠진 꼴)은 쪽 번호가 아니다.
 * 그런 줄은 되풀이 판정(숫자를 #로)에서 머리말로 빠진다.
 * 끝의 구분 막대(「|」「｜」)는 뗀다 — 「266 | 書名」 꼴 머리줄에서 한자가 엔진에서 빠지면 「266|」만 남는다(위경천전 교감).
 * 괄호는 짝이 맞아야 한다 — 짝 없는 닫는 괄호(「1994)」 인용 꼬리, 「14)」 각주 번호)는 쪽 번호가 아니다.
 */
export function pageNumberOf(text) {
  const s = String(text || "");
  const lead = (/^[\s\-–—―‐~·・.([〔|｜]+/.exec(s) || [""])[0];
  const tail = (/[\s\-–—―‐~·・.)\]〕|｜]+$/.exec(s) || [""])[0];
  const opens = (lead.match(/[([〔]/g) || []).length;
  const closes = (tail.match(/[)\]〕]/g) || []).length;
  if (opens !== closes) return null;
  const core = s.slice(lead.length, Math.max(lead.length, s.length - tail.length));
  if (/\s/.test(core)) return null;
  const t = core;
  if (/^\d{1,4}$/.test(t)) return t;
  if (ROMAN.test(t) && t.length <= 6) return t;
  return null;
}

/** 머리말을 견줄 열쇠 — 공백을 빼고 숫자 묶음을 #로(권·호가 쪽마다 같아도, 달라도 같은 줄로 본다) */
const headKey = (text) => String(text || "").replace(/\s+/g, "").replace(/\d+/g, "#");

/** 두 줄을 잇는다. 맞닿는 글자가 한자·가나면 붙이고, 그 밖은 공백 하나. */
export function joinText(a, b) {
  const x = String(a || "").replace(/\s+$/, "");
  const y = String(b || "").replace(/^\s+/, "");
  if (!x) return y;
  if (!y) return x;
  const last = Array.from(x).pop();
  const first = Array.from(y)[0];
  return glueCjk(last, first) ? x + y : `${x} ${y}`;
}

// 반각 괄호·숫자 — 전각 글자와 맞닿으면 붙인다(아래 glueCjk)
const HALF_OPEN = /[([0-9]/;
const HALF_CLOSE = /[)\]0-9]/;

/**
 * 줄 이음 자리에서 띄우지 않고 붙일 꼴인가. 한자·가나가 맞닿거나, 앞뒤가 모두 전각(「。」+「「」)이거나,
 * 한쪽이 전각 글자·부호이고 다른 쪽이 반각 괄호·숫자면 붙인다 — 일본어·중국어 조판은 「」」 뒤 「(」, 「。」 뒤 「1」에도
 * 공백을 두지 않는다(사용자 파일 「「胡粛注」 (年代不詳)」에 공백이 끼었다, 2026-12-01 쓸기 G7). 한글은 WIDE가 아니라 끼지 않는다.
 */
function glueCjk(last, first) {
  if (CJK.test(last) || CJK.test(first) || (WIDE.test(last) && WIDE.test(first))) return true;
  return (WIDE.test(last) && HALF_OPEN.test(first)) || (HALF_CLOSE.test(last) && WIDE.test(first));
}

// ── 줄 이음 자리의 띄어쓰기(한글끼리) ──
//
// 한글 조판은 낱말 가운데서도 줄을 바꾼다(「아 / 직」「낙 / 방하자」). 늘 띄우면 낱말이 쪼개지고 늘 붙이면 낱말이 붙는다.
// 그래서 같은 문서 안에서 증거를 찾는다. ① 낱말 증거: 붙인 꼴 AB가 한 어절로 나온 수와 「A B」로 띄어 나온 수를 견준다.
// ② 조각 증거: 이음 자리 앞뒤 두 자씩(합 3자 이상)이 어절 안에 붙어 나온 수와 어절 경계를 사이에 두고 나온 수를 견준다.
// ③ 조사·어미: 증거가 없고 다음 줄 첫 어절이 1~2자 조사·어미 꼴이면 붙인다 — 한국어에서 조사·어미는 앞말에 붙여 쓰고
//    홀로 어절이 되지 않는다(한글 맞춤법 제41항, 표준국어대사전의 조사·어미 형태). 「이」「한」「하」처럼 낱말 머리일 수도
//    있는 꼴이 섞여 있어 틀릴 수 있다 — 그래서 판정 종류를 세어 보고에 둔다. ④ 그 밖은 띄운다.
const PARTICLES = new Set([
  // 한 자 — 격조사·보조사·어미의 머리
  ..."을를이가은는의에도만와과로들다고며서게지면나요하했한된되",
  // 두 자
  "에서", "으로", "에게", "까지", "부터", "처럼", "보다", "마다", "이나", "이며", "이고", "이다", "였다", "했다",
  "한다", "된다", "하고", "하여", "하며", "하는", "하게", "해서", "에는", "에도", "와는", "과는", "으며", "들의",
  "들은", "들이", "들을", "들과", "들도", "으나", "는데", "었다", "였고", "있다", "없다",
]);
const HANGUL = /[가-힣]/;

/**
 * 문서 전체의 줄들로 이음 판정기를 만든다.
 * 입력: 줄 글 목록(문서의 모든 본문 줄). 출력: { join(a, b) → {text, kind, joined}, counts }
 *   kind: evidence(문서 안 낱말 증거) · fragment(이음 자리 앞뒤 두 자 조각 증거) · particle(조사·어미 목록) · default(띄움) · cjk(한자·가나는 붙임) · other(문장부호 등, 띄움)
 */
export function makeJoiner(rows, { defaultJoin = false } = {}) {
  const tokCount = new Map();
  const pairs = [];
  const toks = [];
  for (const row of rows) {
    const t = String(row || "").split(/\s+/).filter(Boolean);
    t.forEach((w, i) => {
      tokCount.set(w, (tokCount.get(w) || 0) + 1);
      toks.push(w);
      if (i) pairs.push([t[i - 1], w]);
    });
  }
  const counts = { evidence: 0, fragment: 0, particle: 0, default: 0, cjk: 0, other: 0 };
  const decide = (A, B) => {
    // ① 낱말 증거
    const j = tokCount.get(A + B) || 0;
    const s = pairs.reduce((n, [p, q]) => n + (p === A && q === B ? 1 : 0), 0);
    if (j !== s) return { joined: j > s, kind: "evidence" };
    // ② 조각 증거(앞뒤 두 자씩, 합 3자 이상일 때만 — 두 자 꼴은 우연히 겹치는 일이 많다)
    const left = Array.from((A.match(/[가-힣]+$/) || [""])[0]).slice(-2).join("");
    const right = Array.from((B.match(/^[가-힣]+/) || [""])[0]).slice(0, 2).join("");
    if (left.length + right.length >= 3) {
      const glued = left + right;
      const jp = toks.reduce((n, w) => n + (w.includes(glued) ? 1 : 0), 0);
      const sp = pairs.reduce((n, [p, q]) => n + (p.endsWith(left) && q.startsWith(right) ? 1 : 0), 0);
      if (jp !== sp) return { joined: jp > sp, kind: "fragment" };
    }
    // ③ 조사·어미 조각
    const core = B.replace(/[^\p{L}]+$/u, "");
    if (core.length <= 2 && PARTICLES.has(core)) return { joined: true, kind: "particle" };
    return { joined: defaultJoin, kind: "default" };
  };
  function join(a, b) {
    const x = String(a || "").replace(/\s+$/, "");
    const y = String(b || "").replace(/^\s+/, "");
    if (!x || !y) return { text: x || y, kind: "other", joined: false };
    const last = Array.from(x).pop();
    const first = Array.from(y)[0];
    let r;
    // 한자·가나가 맞닿거나, 앞뒤가 모두 전각(「。」+「「」)이면 붙인다. 한글이 끼면 아래 한글 규칙,
    // 라틴·숫자·반각 부호끼리는 띄운다 — 일본어·한문 문서에는 한글 규칙이 끼지 않는다(한글 글자가 없으므로)
    if (glueCjk(last, first)) r = { joined: true, kind: "cjk" };
    else if (!HANGUL.test(last) || !HANGUL.test(first)) r = { joined: false, kind: "other" };
    else r = decide(x.split(/\s+/).pop(), y.split(/\s+/)[0]);
    counts[r.kind]++;
    return { text: r.joined ? x + y : `${x} ${y}`, ...r };
  }
  return { join, counts };
}

// 제목 번호 꼴 — 처음 나온 차례가 곧 수준이다(Ⅰ.이 먼저 나오면 #, 그 안의 1.은 ##)
// 「第二章」「第一節」(일본어·중국어 표기)도 같은 꼴이다(쓸기 G6 b — 谷光隆 1984). 한자 숫자 다음 「、」 말고 공백·「「」로
// 이어지는 꼴(「二「日記文学」の問題性」 「一 はじめに」)도 일본어 논문의 절 번호다(中丸貴史 2023).
const NUMBERING = [
  ["chapter", /^[제第]\s*[\d一二三四五六七八九十百]+\s*[장편부章編部篇]/],
  ["section", /^[제第]\s*[\d一二三四五六七八九十百]+\s*[절節]/],
  ["roman", /^(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]+|[IVX]+)\s*[.．]/],
  ["arabic", /^\d{1,2}\s*[.．](?!\d)/],
  ["hangul", /^[가나다라마바사아자차카타파하]\s*[.．]/],
  ["paren", /^\(?\d{1,2}\)/],
  ["kanji", /^[一二三四五六七八九十]+\s*[、.．「\s　]/],
];
const numberingOf = (text) => (NUMBERING.find(([, re]) => re.test(text.trim())) || ["none"])[0];
// 제목 판정에서 세는 「글자」: 문자(L)와 글자꼴 숫자(Nl — 「Ⅲ」「ⅳ」). Ⅲ은 \p{L}이 아니라서 「Ⅲ.의」(한자가 엔진에서 빠진
// 제목)가 글자 하나로 세어져 제목이 못 됐다(쓸기 G6 c — 정구복 1996)
const letterCount = (s) => (String(s).match(/[\p{L}\p{Nl}]/gu) || []).length;
// 번호 머리(각주·목록 항목) — 내어쓰기 판정(G2)과 글만 있는 쪽의 새 문단 판정(G8)에 쓴다
// 「〔6)」: OCR이 여는 괄호 「(」를 「〔」로 읽은 번호 머리(right_page 10쪽 미주 (6))
// 「(イ)」「(ロ)」: 일본어 논문의 가타카나 목록 머리(right_page 6쪽 — 둘째 줄이 떨어졌다)
const ITEM_HEAD = /^[\s　]*(?:[(〔]?\d{1,3}\)|\([イロハニホヘトチリヌ]\)|\([一二三四五六七八九十]+\)|[①-⑳⑴-⒇]|[一二三四五六七八九十]+[、.．])/u;

const FOOTNOTE = /^\(?\d{1,3}\)/;
// 각주 묶음 안 각주 머리 꼴: 「7)」「(7)」「7.」「注7」「*7」. 「7.」 뒤가 숫자면(「7.5」) 머리가 아니다
const NOTE_HEAD = /^(?:\((\d{1,3})\)|(\d{1,3})\)|(\d{1,3})[.．](?!\d)|注\s*(\d{1,3})|[*＊](\d{1,3}))[ \t　]*/u;
function noteHeadOf(text) {
  const m = NOTE_HEAD.exec(text);
  if (!m) return null;
  // 「7.」 꼴은 뒤에 글자가 있어야 머리다 — 각주 안 인용 쪽수(「10.」「1.」)만 남은 줄이 머리로 잡혀 번호 차례가 깨졌다(현동)
  if (m[3] && !/\p{L}/u.test(text.slice(m[0].length))) return null;
  return { n: Number(m[1] || m[2] || m[3] || m[4] || m[5]), head: m[0] };
}
// 본문의 각주 참조: 글자·문장부호 바로 뒤에 공백 없이 붙은 「N)」(위첨자를 OCR이 한 줄로 읽은 꼴).
// 앞이 숫자면(「1998)」) 해·쪽 수이고, 앞이 「(」이면 「(3)」 목록이다. 숫자 범위의 끝(「(918~935)」「pp.140-142)」)도
// 아니다. 공백 뒤 「1) 2)」 목록은 앞 글자가 공백이라 걸리지 않는다
const NOTE_REF = /(?<=[\p{L}\p{M}\p{P}\p{S}])(?<![(（[])(?<!\d[~\-–～])(\d{1,3})\)/gu;
// 괄호를 두른 참조 「(6)」: 같은 조건(글자·문장부호 바로 뒤). 줄 머리·공백 뒤의 「(1)」은 개요 번호라 걸리지 않고,
// 숫자 아닌 괄호(「(年代不詳)」)·네 자리 해(「(1998)」)·범위(「(1513~1577)」)는 꼴이 달라 걸리지 않는다
const NOTE_REF_PAREN = /(?<=[\p{L}\p{M}\p{P}\p{S}])(?<![(（[])[(（](\d{1,3})[)）]/gu;
// 작은 숫자 상자(위첨자 각주 번호가 따로 읽힌 상자)를 문단에 넣을 때 두르는 표지 — 각주 짝짓기 뒤 반드시 걷는다
const SUP_OPEN = "";
const SUP_CLOSE = "";
const SUP_TOKEN = /([^]*)/g;
// 이은 줄의 머리 번호 앞에 두는 표지(「(6)」이 줄 머리였다) — 각주 짝짓기 뒤 반드시 걷는다
const LINE_HEAD = "";
// 각주 묶음 머리 글(plainOf가 이 줄을 뺀다)
const NOTES_HEAD = "각주";
// 글 끝 미주 구역의 머리(홀로 선 줄)와 미주 번호 머리. 「(N)」은 본문 개요 번호(「(1)恩頼堂蔵…」)와 꼴이 같아
// 이 머리 아래에서 1부터 차례로 이어질 때만 미주로 본다
const ENDNOTE_HEAD = /^\s*[[<〈(（]?\s*(?:註|注|주|각\s*주|미\s*주|notes?)\s*[\]>〉)）]?\s*$/i;
const ENDNOTE_ITEM = /^[\s　]*(?:[(（]\d{1,3}[)）]|\d{1,3}\)|注\s*\d{1,3})/;
// 목차 머리(「<목차>」「목 차」「차례」「Contents」)
const TOC_HEAD = /^\s*[<[〈(]?\s*(?:목\s*차|차\s*례|contents)\s*[>\]〉)]?\s*$/i;
// 실제 절 이름 — 글자 크기가 본문과 같아도 홀로 서 있으면 제목이다
const SECTION_NAME =
  /^\s*[[<〈(]?\s*(?:참\s*고\s*문\s*헌|국\s*문\s*초\s*록|초\s*록|국문\s*요약|요\s*약|abstract|references|bibliography)\s*[\]>〉)]?\s*$/i;
// 표·그림 캡션 머리(「<표 1>」「[표 1]」「<그림 2>」「표 3.」「Table 4」)
const CAPTION = /^\s*[<[〈(]?\s*(?:표|그림|도표|사진|table|fig(?:ure)?\.?)\s*\d+/i;

/** 마크다운 기호로 읽힐 문단 머리를 막는다(글자는 그대로, 앞에 \ 하나). plainOf()가 되돌린다. */
function escapeStart(text) {
  const m = text.match(/^(\d{1,9})([.)])(\s|$)/);
  if (m) return `${m[1]}\\${m[2]}${text.slice(m[1].length + 1)}`;
  if (/^(#{1,6}(\s|$)|>|[-+*](\s|$)|={3,}|-{3,}|`{3}|~{3})/.test(text)) return `\\${text}`;
  return text;
}

/**
 * 마크다운에서 글자만 남긴다 — 공백, 제목 표지(#), [p.N] 표지, escapeStart가 붙인 \ 를 뺀다.
 * 규칙 결과·AI 결과·원래 글을 견줄 때 쓴다.
 */
export function plainOf(md) {
  return String(md || "")
    // 인용 블록 표지 「> 」(정리본이 넣은 말). 원문 줄 머리의 「>」는 escapeStart가 「\>」로 막아 두어 여기 걸리지 않는다
    .replace(/^>[ \t]?/gm, "")
    .replace(/\[p\.[^\]\s]{1,12}\]/g, "")
    // 본문 뒤 각주 묶음의 머리(정리본이 넣은 말이지 원문 글자가 아니다 — [p.N] 표지와 같다)
    .replace(new RegExp(`^#{1,6}[ \\t]+${NOTES_HEAD}[ \\t]*$`, "gm"), "")
    // 마크다운 각주: 정의 앞 「(p.N)」 표지(표시 모드), 정의 [^키]:, 참조 [^키]. 원래 각주 번호 「7)」은 report.footnoteMarks에 있다
    .replace(/^\[\^[^\]\s]{1,24}\]:[ \t]*\(p\.[^)\s]{1,12}\)/gm, "")
    .replace(/\[\^[^\]\s]{1,24}\]:?/g, "")
    .replace(/^#{1,6}[ \t]+/gm, "")
    // 각주 다음 문단은 4칸 들여 있으므로 줄 머리 공백 뒤의 \ 도 되돌린다
    .replace(/^([ \t]*)(\d{1,9})\\([.)])/gm, "$1$2$3")
    .replace(/^([ \t]*)\\([#>+*\-=`~])/gm, "$1$2")
    .replace(/\s+/gu, "");
}

/**
 * 쪽 하나를 판정한다. 입력: { pageNo, imgW, imgH, lines: [{text, bbox}], text: 고친 글 | null }
 * 출력: { mode: "flow" | "text" | "keep", reason, rows: [{text, x0,y0,x1,y1,h}], texts }
 *   flow — 줄 상자로 판정. text — 상자 없이 글만으로 판정(줄 상자 없음·교정으로 줄 수가 바뀜).
 *   keep — 잇지 않고 줄바꿈을 그대로 둔다(세로쓰기인데 돌리지 못한 쪽 — 상자가 일부만 있는 따위).
 * 고친 글이 있으면 그 글을 쓴다 — 줄 수가 같을 때만 줄 상자와 짝지을 수 있다.
 * 세로쓰기 쪽은 buildCleanMarkdown이 먼저 좌표를 돌려(rotateVertical) 가로 쪽으로 만들어 넘긴다.
 */
function classifyPage(page) {
  const lines = page.lines || [];
  const texts = page.text != null ? String(page.text).split("\n") : lines.map((l) => l.text || "");
  if (page.text != null && texts.length !== lines.length) {
    return { mode: "text", reason: "교정으로 줄 수가 바뀌어 줄 상자와 짝지을 수 없음 — 글 길이로 판정", texts };
  }
  if (!lines.length || !lines.every((l) => Array.isArray(l.bbox) && l.bbox.length === 4)) {
    return { mode: "text", reason: "줄 상자 없음(LLM 판독) — 글 길이로 판정", texts };
  }
  const rows = lines.map((l, i) => {
    const [x0, y0, x1, y1] = l.bbox;
    const r = { text: texts[i], x0, y0, x1, y1, h: y1 - y0, w: x1 - x0, idx: i };
    // 엔진·AI가 준 역할(없으면 덧붙이지 않는다 — 줄 상자만 있는 쪽의 행 꼴을 그대로 둔다)
    const role = roleOfLine(lines[i]);
    if (role) Object.assign(r, { role, paraStart: !!lines[i].para_start });
    if (lines[i].ord != null) r.ord = lines[i].ord;
    return r;
  });
  if (isVerticalLines(lines)) {
    return { mode: "keep", reason: "세로쓰기 — 열 좌표를 돌리지 못함", texts };
  }
  return { mode: "flow", rows, texts };
}

/** 줄 상자 대부분이 세로로 길면(높이 중앙값 > 폭 중앙값 × 1.5) 세로쓰기 쪽이다 */
function isVerticalLines(lines) {
  const hs = lines.map((l) => l.bbox[3] - l.bbox[1]);
  const ws = lines.map((l) => l.bbox[2] - l.bbox[0]);
  return median(hs) > median(ws) * 1.5;
}

/**
 * 세로쓰기 쪽의 좌표를 90° 돌려 가로쓰기 쪽처럼 만든다 — 그러면 가로 규칙(꽉 참·들여쓰기·띠·제목·골)이 그대로 맞는다.
 * 오른쪽 열이 맨 위 줄이 되고, 열 위 끝이 줄 머리, 열 아래 끝이 줄 끝이 된다:
 *   열 [x0, y0, x1, y1] → 줄 [y0, W − x1, y1, W − x0]   (W = 그림 폭). 새 그림은 폭 H·높이 W.
 *   - 「열 위 끝이 본문 열보다 한 글자쯤 아래」 = 줄 머리가 들여 쓰임 → 새 문단(가로 규칙 그대로)
 *   - 「열이 본문 아래 끝보다 위에서 끝남」 = 짧게 끝난 줄 → 문단 끝
 *   - 2단 조판(위 단·아래 단)은 돌린 공간에서 왼쪽·오른쪽 단이 되어 가운데 골로 나뉜다(위 단 먼저)
 * 본문 열 바깥(가장 위 열 머리보다 위, 가장 아래 열 끝보다 아래)에 가로로 누운 상자(머리말·쪽 번호)는 돌리지 않고
 * 돌린 공간의 맨 위·맨 아래 줄 자리에 둔다 — 머리말·쪽 번호 띠 판정이 같은 원리로 그것을 본다.
 * 줄은 돌린 공간의 위→아래(같은 높이면 왼쪽→오른쪽)로 다시 늘어놓는다(고친 글도 줄과 함께 옮긴다).
 * 입력: 줄 상자가 모두 있고 세로쓰기인 쪽. 출력: 돌린 쪽(vertical: true).
 */
function rotateVertical(page) {
  const lines = page.lines;
  const texts = page.text != null ? String(page.text).split("\n") : null;
  const W = page.imgW || Math.max(...lines.map((l) => l.bbox[2]));
  const H = page.imgH || Math.max(...lines.map((l) => l.bbox[3]));
  const isCross = (l) => l.bbox[2] - l.bbox[0] > 1.5 * (l.bbox[3] - l.bbox[1]);
  const cols = lines.filter((l) => !isCross(l));
  const colTop = Math.min(...cols.map((l) => l.bbox[1]));
  const colBot = Math.max(...cols.map((l) => l.bbox[3]));
  const rot = cols.map((l) => [l.bbox[1], W - l.bbox[2], l.bbox[3], W - l.bbox[0]]);
  const yMin = Math.min(...rot.map((b) => b[1]));
  const yMax = Math.max(...rot.map((b) => b[3]));
  const items = lines.map((l, i) => {
    const [x0, y0, x1, y1] = l.bbox;
    const t = texts ? texts[i] : l.text;
    if (isCross(l) && (y1 <= colTop || y0 >= colBot)) {
      const hh = y1 - y0;
      const top = y1 <= colTop;
      // 본문 줄과 두 줄 높이만큼 떨어뜨려 둔다(본문 줄과 「같은 줄」로 섞이지 않게). 길이는 원래 가로 길이 그대로
      const yy = top ? yMin - 3 * hh : yMax + 2 * hh;
      return { line: { ...l, text: t, bbox: [colTop, yy, colTop + (x1 - x0), yy + hh] }, text: t };
    }
    return { line: { ...l, text: t, bbox: [y0, W - x1, y1, W - x0] }, text: t };
  });
  const sameRow = (a, b) => {
    const [, ay0, , ay1] = a.line.bbox;
    const [, by0, , by1] = b.line.bbox;
    return Math.min(ay1, by1) - Math.max(ay0, by0) > 0.5 * Math.min(ay1 - ay0, by1 - by0);
  };
  items.sort((a, b) => (sameRow(a, b) ? a.line.bbox[0] - b.line.bbox[0] : a.line.bbox[1] - b.line.bbox[1]));
  return {
    ...page,
    lines: items.map((it) => it.line),
    text: texts ? items.map((it) => it.text).join("\n") : page.text,
    imgW: H,
    imgH: W,
    vertical: true,
  };
}

/**
 * 두 쪽 펼침 스캔(한 장에 왼쪽·오른쪽 쪽)을 가운데 세로 골에서 두 쪽으로 나눈다.
 * 입력: 쪽 하나. 출력: [쪽] 그대로, 또는 [왼쪽 반, 오른쪽 반](같은 pageNo, spreadHalf "L"·"R").
 * 왜: OCR 엔진은 줄 상자를 높이 순으로 내놓아 펼친 두 쪽의 줄이 L R L R로 섞인다(위경천전 교감 8장 실측,
 *     2026-11-30). 쪽 번호·머리말도 쪽마다 하나씩이라 한 장을 한 쪽으로 보면 하나만 잡힌다.
 * 나누는 조건(근거 없이 나누지 않는다 — 골이 분명할 때만):
 *   - 가로쓰기 줄 상자가 6개 이상이고 모두 상자를 가진다
 *   - 가로 35~65% 안에 **어떤 상자도 걸치지 않는** 세로 띠가 그림 폭의 1.5% 이상 있다
 *     (한 단 판면은 본문 줄이 가운데를 가로지르므로 이 띠가 생기지 않는다)
 *   - 골 양쪽에 각각 상자가 3개 이상, 전체의 25% 이상
 *   - 고친 글이 있으면 줄 수가 줄 상자 수와 같다(아니면 줄을 어느 쪽에 줄지 모른다)
 */
function splitSpread(page, { vertical = false, ignoreThick = false, keepThick = false } = {}) {
  const lines = page.lines || [];
  if (lines.length < 6 || !lines.every((l) => Array.isArray(l.bbox) && l.bbox.length === 4)) return [page];
  const texts = page.text != null ? String(page.text).split("\n") : null;
  if (texts && texts.length !== lines.length) return [page];
  if (isVerticalLines(lines) !== vertical) return [page];
  // 굵기가 튀는 상자(줄 높이 중앙값의 1.6배 넘게 굵다)는 골 찾기에서 뺀다 — 세로쓰기 책등의 큰 제목 상자 하나가 위·아래 단
  // 사이 골을 가로질러 단을 못 나누고 두 단의 열이 섞였다(木下隆男 2023 67쪽, 쓸기 G9). 뺀 상자는 어느 단에도 넣지 않고
  // 따로 돌려준다(isolated — 본문 문단을 끊지 않는 따로 선 한 문단). 단 나누기(돌린 공간)에서만 쓴다: 가로쓰기 펼침의 큰
  // 제목은 본문 줄이므로 건드리지 않는다
  const hs0 = lines.map((l) => l.bbox[3] - l.bbox[1]);
  const medH = median(hs0);
  const thick = lines.map((l, i) => ignoreThick && hs0[i] > 1.6 * medH);
  const ws = lines.map((l) => l.bbox[2] - l.bbox[0]);
  // 세로쓰기는 열 사이 보통 간격도 세로 빈 띠다(中丸貴史 2023: 열 폭 37px·간격 22px = 그림 폭의 1.4%) —
  // 골은 열 폭의 두 배 이상이어야 한다(펼친 두 쪽 사이는 여백 둘이 맞붙어 훨씬 넓다)
  const minGap = vertical ? 2 * median(ws) : 0;
  const W = page.imgW || Math.max(...lines.map((l) => l.bbox[2]));
  const BINS = 400;
  const cover = new Array(BINS).fill(0);
  for (const [li, l] of lines.entries()) {
    if (thick[li]) continue;
    const a = Math.max(0, Math.floor((l.bbox[0] / W) * BINS));
    const b = Math.min(BINS - 1, Math.ceil((l.bbox[2] / W) * BINS) - 1);
    for (let i = a; i <= b; i++) cover[i]++;
  }
  // 35~65% 안에서 가장 넓은 빈 띠
  let best = null;
  let run = null;
  for (let i = Math.ceil(0.35 * BINS); i <= Math.floor(0.65 * BINS); i++) {
    if (cover[i] === 0) {
      run = run ? { a: run.a, b: i } : { a: i, b: i };
      if (!best || run.b - run.a > best.b - best.a) best = { ...run };
    } else run = null;
  }
  if (!best || (best.b - best.a + 1) / BINS < 0.015 || ((best.b - best.a + 1) * W) / BINS < minGap) return [page];
  const cut = (((best.a + best.b + 1) / 2) * W) / BINS;
  // keepThick: 굵은 상자도 골 찾기에서만 빼고 가운데가 놓인 단에 넣는다. 엔진이 줄 종류를 준 쪽(typed)은 큰 제목을 엔진이
  // 가리므로 따로 떼어 둘 까닭이 없다 — 떼면 그 상자만 다른 좌표계의 한 줄 조각이 되어, 조금 굵게 잡힌 미주 첫 줄이 둘째 줄과
  // 끊겼다(right_page 10쪽 (7))
  const centerSide = (l) => ((l.bbox[0] + l.bbox[2]) / 2 < cut ? "L" : "R");
  const side = lines.map((l, i) => (thick[i] && !keepThick ? "X" : centerSide(l)));
  const nL = side.filter((s) => s === "L").length;
  const nR = side.filter((s) => s === "R").length;
  if (Math.min(nL, nR) < 3 || Math.min(nL, nR) < 0.25 * (nL + nR)) return [page];
  const half = (s) => {
    const idx = side.map((v, i) => (v === s ? i : -1)).filter((i) => i >= 0);
    const ls = idx.map((i) => {
      const [x0, y0, x1, y1] = lines[i].bbox;
      // 오른쪽 반은 골 자리를 0으로 옮긴다 — 반쪽 그림 폭(imgW)과 좌표계를 맞춘다
      const dx = s === "R" ? cut : 0;
      return { ...lines[i], bbox: [x0 - dx, y0, x1 - dx, y1] };
    });
    return {
      ...page,
      lines: ls,
      text: texts ? idx.map((i) => texts[i]).join("\n") : page.text,
      imgW: s === "L" ? cut : W - cut,
      spreadHalf: s,
    };
  };
  // 세로쓰기 책은 오른쪽 쪽부터 읽는다
  const out = vertical ? [half("R"), half("L")] : [half("L"), half("R")];
  if (side.includes("X")) {
    const idx = side.map((v, i) => (v === "X" ? i : -1)).filter((i) => i >= 0);
    out.push({
      ...page,
      lines: idx.map((i) => lines[i]),
      text: texts ? idx.map((i) => texts[i]).join("\n") : page.text,
      isolated: true,
    });
  }
  return out;
}

// 띠 줄 머리·꼬리의 숫자 토막(「6 정신문화연구」의 6, 「의 [43]」의 [43], 「8정신문화연구」의 8). 소수점·쉼표·각주 괄호가
// 이어지는 숫자(「2.」「1)」「1,000」)는 토막이 아니다
const EDGE_LEAD = /^\s*([[(〔]?\d{1,4}[\])〕]?)(?![\d.．,:：)\]〕%])/;
const EDGE_TAIL = /(?<![\d.．,:：/([〔])([[(〔]?\d{1,4}[\])〕]?)\s*$/;

/**
 * 머리말과 쪽 번호가 한 상자로 읽힌 띠 줄에서 쪽 번호를 찾는다(쓸기 G5 — 정구복 1996 「6 정신문화연구 1996/19권4호」,
 * 권오돈 1960 「의 [43]」). 전에는 머리말로 지워지며 쪽 번호 값을 잃어 [p.N] 표지가 파일 쪽 번호로 나왔다.
 * 숫자 토막은 머리말 안의 연도·권호일 수도 있다 — 그래서 **앞뒤 쪽 번호와 차례가 맞을 때만** 쪽 번호로 본다:
 * 앞에 아는 번호가 있으면 그보다 크고(나뉜 반쪽·단을 셈해 쪽 차이의 두 배 안), 뒤에 아는 번호가 있으면 그보다 작다.
 * 둘 다 없으면 다음 후보 쪽에 차례가 맞는 토막이 있을 때만(쪽마다 같은 「1996」은 차례가 아니다).
 * 입력: flow 쪽들(띠·되풀이 판정을 마친 것), 쪽 번호 처리 mode. 출력: 없음 — x.pnum = { fused, token, value, inHeader }.
 * 머리말로 지운 줄이면 글은 이미 빠졌다(inHeader). 아니면 「지우기·표지」에서 토막만 떼어 내고 남은 글은 본문에 둔다.
 */
function findFusedPageNumbers(flow, mode) {
  const num = (v) => (/^\d+$/.test(v) ? Number(v) : null);
  const cands = flow.map((x) => {
    if (x.pnum || x.page.isolated || !x.band) return [];
    const out = [];
    for (const r of x.band) {
      for (const re of [EDGE_LEAD, EDGE_TAIL]) {
        const m = re.exec(r.text);
        if (!m) continue;
        const rest = r.text.slice(0, m.index) + r.text.slice(m.index + m[0].length);
        if (!/[\p{L}]/u.test(rest)) continue; // 숫자만 있는 줄은 보통 쪽 번호 규칙이 이미 봤다
        const value = pageNumberOf(m[1]);
        if (value && num(value) != null) out.push({ row: r, token: m[1], value, n: num(value), rest });
      }
    }
    return out;
  });
  const known = flow.map((x) => (x.pnum && num(x.pnum.value) != null ? num(x.pnum.value) : null));
  const fits = (n, k) => {
    let ok = true;
    let seen = false;
    for (let j = k - 1; j >= 0; j--) {
      if (known[j] == null) continue;
      ok = ok && n > known[j] && n - known[j] <= 2 * (k - j);
      seen = true;
      break;
    }
    for (let j = k + 1; j < flow.length; j++) {
      if (known[j] == null) continue;
      ok = ok && n < known[j] && known[j] - n <= 2 * (j - k);
      seen = true;
      break;
    }
    if (seen) return ok;
    // 아는 번호가 앞뒤에 없다: 다음 후보 쪽에 차례가 맞는 토막이 있어야 한다
    for (let j = k + 1; j < flow.length; j++) {
      if (!cands[j].length) continue;
      return cands[j].some((c) => c.n > n && c.n - n <= 2 * (j - k));
    }
    return false;
  };
  flow.forEach((x, k) => {
    const c = cands[k].find((cand) => fits(cand.n, k));
    if (!c) return;
    known[k] = c.n;
    const inHeader = x.drop.has(c.row);
    x.pnum = { row: c.row, value: c.value, token: c.token, fused: true, inHeader };
    if (!inHeader && mode !== "keep") c.row.text = c.rest.trim();
  });
}

/**
 * 읽은 쪽들 → 마크다운.
 * 입력: pages [{ pageNo(파일 쪽 번호), imgW, imgH, lines, text }], opts { pageNumbers: "remove"(기본) | "mark" | "keep" }
 * 출력: { markdown, report: { headers:[{page,text}], pageNumbers:[{page,text,value}], headings:[{level,text,page}],
 *         paragraphs, keptBreaks:[{page,reason}] } }
 */
// ── 줄의 구조 역할(role) — 구조는 엔진·AI가 정한다(2026-12-01 사용자 결정) ──
// 출처 우선순위: ① AI 이름표(line.role) ② 엔진 줄 종류(line.type, NDLOCR 레이아웃) ③ 좌표 규칙. 좌표 규칙(제목·쪽 각주
// 구역·인용)은 가로쓰기 쪽이고 ①②가 없을 때만 돈다 — 순한글 엔진은 줄 종류를 주지 않으므로 그 경로에선 좌표가 유일한
// 판정자다. 세로쓰기 쪽에서 좌표로 짐작한 구조는 틀린 적이 많았다(right_page 합치기: 표가 638자 제목, 개요 목록이 각주).
export const ROLES = [
  "body", "heading1", "heading2", "heading3", "footnote", "quote", "table", "header", "page_number", "caption", "inline_note",
];
// NDLOCR-Lite 줄 종류(TYPE) → role. 頭注(머리 여백 주)는 자리를 정할 근거가 없어 따로 선 문단(caption)으로 둔다
// 「表組」는 엔진 줄 종류가 아니라 웹 판 pipeline이 표 BLOCK 안의 줄에 붙이는 표지다(pipeline.js lineKinds)
const TYPE_ROLE = {
  "本文": "body", "タイトル本文": "heading", "割注": "inline_note", "頭注": "caption", "キャプション": "caption", "表組": "table",
};
const roleOfLine = (l) => (l.role && ROLES.includes(l.role) ? l.role : TYPE_ROLE[l.type] || null);
// 제목 길이 상한(모든 경로 공통): 공백 뺀 글자가 CJK·한글이 섞이면 40자, 라틴만이면 120자를 넘으면 제목이 아니다 —
// 표 한 덩어리가 638자 제목이 됐다(right_page 합치기 8쪽, 사용자 보고)
function headingTooLong(text) {
  const s = String(text).replace(/\s/g, "");
  return Array.from(s).length > (/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}]/u.test(s) ? 40 : 120);
}

/**
 * 엔진·AI가 구조를 준 쪽을 표시한다(typed — 줄 하나라도 type·role이 있으면). 고친 글이 줄 수와 같으면 줄에 넣고(쪽 글은 비운다),
 * 줄마다 엔진 읽기 차례(ord)를 단다 — 좌표로 펼침·단을 나눈 뒤에도 차례는 엔진 것을 쓴다.
 */
function markTyped(p) {
  const ls = p.lines || [];
  if (!ls.some((l) => l.type || l.role)) return p;
  const texts = p.text != null ? String(p.text).split("\n") : null;
  if (texts && texts.length !== ls.length) return p; // 줄과 짝지을 수 없으면 종류도 못 쓴다 — 글 길이 판정으로
  return {
    ...p,
    text: null,
    typed: true,
    ai: ls.some((l) => l.role && ROLES.includes(l.role)),
    // 엔진의 원래 읽기 차례(NDLOCR ORDER — line.order)가 있으면 그것, 없으면 받은 줄 차례
    lines: ls.map((l, i) => ({ ...l, text: texts ? texts[i] : l.text, ord: Number.isFinite(l.order) ? l.order : i })),
  };
}

/**
 * 좌표로 나눈 조각(펼침 반쪽·단·따로 선 굵은 상자)의 줄을 엔진 읽기 차례로 다시 늘어놓는다. 차례대로 걸으며 조각이 바뀌는
 * 자리에서 끊어 새 조각을 만든다 — 조각 안 좌표 판정(꽉 참·들여쓰기)은 그대로 쓰고, 읽는 차례만 엔진 것이 된다.
 * 왜: 좌표 재정렬은 쪽 머리의 큰 제목 열을 위 단 본문 뒤로 보냈다(right_page 1쪽 「本邦旧伝注千字文攷」 — 엔진 차례 0).
 */
/**
 * 세로쓰기 표(돌린 공간의 줄들)를 읽는 차례로 늘어놓는다: 칸 사이 빈 띠(돌린 공간의 세로 골 = 원래 그림의 가로 골)로
 * 위 칸·아래 칸을 거듭 나누고, 더 못 나누는 칸 안은 오른쪽 열부터(돌린 공간의 위→아래) 읽는다.
 * 왜: 엔진의 표 안 차례는 위·아래 칸의 열을 섞었다(right_page 8쪽 비교표 — 「塞。草生紫色…」가 「紫塞者…」 앞).
 *     엔진 차례가 맞던 3쪽 표(敦煌本·上野本·纂図付音本 세 칸)도 이 규칙으로 같은 차례가 된다.
 * 입력: 돌린 공간 줄 목록. 출력: 새 배열(줄 객체는 그대로)
 */
function tableReadingOrder(ls) {
  const byCol = (a) => a.slice().sort((p, q) => p.bbox[1] - q.bbox[1] || p.bbox[0] - q.bbox[0]);
  if (ls.length < 2) return ls.slice();
  // 돌린 공간 x(=원래 그림의 위→아래)로 줄 구간을 합쳐 가며 가장 넓은 빈 틈을 찾는다. 틈은 열 굵기(돌린 줄 높이)
  // 중앙값의 0.3배 이상이어야 칸 사이로 본다(8쪽 표 칸 사이 13px·열 굵기 38px 실측) — 한 칸 안 줄들은 위 끝이 같아 틈이 없다
  const hMid = median(ls.map((l) => l.bbox[3] - l.bbox[1]));
  const iv = ls.map((l) => [l.bbox[0], l.bbox[2]]).sort((a, b) => a[0] - b[0]);
  let end = iv[0][1];
  let best = null;
  for (const [a, b] of iv.slice(1)) {
    if (a > end && (!best || a - end > best.gap)) best = { gap: a - end, cut: (a + end) / 2 };
    end = Math.max(end, b);
  }
  if (!best || best.gap < 0.3 * hMid) return byCol(ls);
  const top = ls.filter((l) => (l.bbox[0] + l.bbox[2]) / 2 < best.cut);
  const bot = ls.filter((l) => (l.bbox[0] + l.bbox[2]) / 2 >= best.cut);
  return [...tableReadingOrder(top), ...tableReadingOrder(bot)];
}

function engineRuns(parts) {
  if (!parts.length || parts.some((pt) => (pt.lines || []).some((l) => l.ord == null))) return parts;
  // 세로쓰기 쪽: 단(조각) 안의 차례는 좌표(오른쪽 열부터 — 조각의 줄은 이미 그 차례다)로 하고, 단끼리 섞이는 자리만 엔진
  // 차례를 따른다. 조각마다 엔진 차례 번호들을 작은 것부터 좌표 차례의 줄에 다시 나눠 준다. 표 줄은 한 덩어리로 묶어
  // 맨 오른쪽 표 줄 자리에 두고 안의 차례는 엔진 것을 쓴다.
  // 왜: 엔진은 단끼리의 차례(1쪽 제목 → 아래 단 저자 「山崎誠」 → 위 단 「一」)는 맞혔지만, 표가 있는 단 안에서는 오른쪽 끝 본문
  // 「そ以下の通り。」를 표와 왼쪽 본문 뒤로 보냈다(right_page 8쪽 — 위 단 끝 「…比較してみると凡」에서 이어지는 줄)
  for (const pt of parts) {
    if (!pt.vertical) continue;
    const ls = pt.lines || [];
    const isTab = (l) => roleOfLine(l) === "table";
    const seq = [];
    let tab = null;
    for (const l of ls) {
      if (!isTab(l)) seq.push([l]);
      else if (!tab) seq.push((tab = [l]));
      else tab.push(l);
    }
    if (tab) {
      const sorted = tableReadingOrder(tab);
      tab.splice(0, tab.length, ...sorted);
    }
    const ords = ls.map((l) => l.ord).sort((a, b) => a - b);
    let k = 0;
    for (const u of seq) for (const l of u) l.ord = ords[k++];
  }
  const all = parts.flatMap((pt, k) => (pt.lines || []).map((l) => ({ l, k })));
  if (!all.length) return parts;
  all.sort((a, b) => a.l.ord - b.l.ord);
  const runs = [];
  for (const a of all) {
    const last = runs[runs.length - 1];
    if (last && last.k === a.k) last.ls.push(a.l);
    else runs.push({ k: a.k, ls: [a.l] });
  }
  return runs.map((r, i) => ({
    ...parts[r.k], lines: r.ls, text: null, isolated: false, tierCont: i > 0, runFirst: i === 0, runLast: i === runs.length - 1,
  }));
}

export function buildCleanMarkdown(pages, opts = {}) {
  const mode = opts.pageNumbers || "remove";
  const report = {
    headers: [], pageNumbers: [], headings: [], paragraphs: 0, keptBreaks: [], spreads: [], vertical: [], tiers: [],
    textOnly: [], inlineNotes: [], tables: [], roleSource: { ai: [], engine: [] },
  };
  pages = pages.map(markTyped);
  for (const p of pages) if (p.typed) report.roleSource[p.ai ? "ai" : "engine"].push(p.pageNo);
  // 두 쪽 펼침은 먼저 쪽 둘로 나눈다 — 아래 판정(띠·쪽 번호·머리말 되풀이·문단)은 모두 쪽 단위다.
  // 세로쓰기 쪽은 펼침을 먼저 나누고(오른쪽 쪽부터) 좌표를 돌린 뒤, 돌린 공간에서 단(위 단·아래 단)을 같은 골 규칙으로 나눈다
  const canRotate = (p) => {
    const ls = p.lines || [];
    if (!ls.length || !ls.every((l) => Array.isArray(l.bbox) && l.bbox.length === 4)) return false;
    if (p.text != null && String(p.text).split("\n").length !== ls.length) return false;
    return isVerticalLines(ls);
  };
  const split = pages.flatMap((p) => {
    let parts;
    if (canRotate(p)) {
      report.vertical.push(p.pageNo);
      const halves = splitSpread(p, { vertical: true });
      if (halves.length > 1) report.spreads.push(p.pageNo);
      parts = halves.flatMap((h) => {
        // 엔진 줄 종류가 있는 쪽은 단을 더 못 나눌 때까지 거듭 나눈다 — 세 단 비교표(right_page 4쪽 敦煌本·上野本·刊本)가
        // 두 단으로만 나뉘어 가운데 단 줄이 아래 단 폭에 견줘 「짧은 줄」이 되어 줄마다 끊겼다
        const splitTiers = (pg) => {
          const t = splitSpread(pg, { ignoreThick: true, keepThick: !!p.typed });
          return t.length > 1 && p.typed ? t.flatMap((q) => (q.isolated ? [q] : splitTiers(q))) : t;
        };
        const tiers = splitTiers(rotateVertical(h));
        if (tiers.length === 1) return tiers;
        if (!report.tiers.includes(p.pageNo)) report.tiers.push(p.pageNo);
        // 아래 단(과 따로 뺀 굵은 상자)은 같은 쪽의 이어짐이다 — [p.N] 표지를 다시 넣지 않는다
        return tiers.map((t, k) => (k ? { ...t, tierCont: true } : t));
      });
    } else {
      parts = splitSpread(p);
      if (parts.length > 1) report.spreads.push(p.pageNo);
    }
    return p.typed ? engineRuns(parts) : parts;
  });
  // 좌표로 구조(제목·쪽 각주 구역·인용)를 짐작해도 되는 쪽: 가로쓰기이고 엔진·AI 역할이 없을 때만
  const coordRules = (x) => !x.page.vertical && !x.page.typed;
  const info = split.map((p) => ({ page: p, ...classifyPage(p) }));
  const flow = info.filter((x) => x.mode === "flow");

  // ── 띠(맨 위·맨 아래 줄): 쪽 번호부터 가리고, 남은 것은 되풀이되면 머리말·꼬리말 ──
  // 띠는 쪽 높이의 고정 비율이 아니라 그 쪽의 맨 위 줄·맨 아래 줄이다 — 여백이 넓은 판면은 머리말이 쪽 높이 20%를 넘는
  // 자리에 있다(2026-11-30 신상후 실측). 「줄」은 가장 바깥 상자와 같은 높이에 선 상자 모두(머리말 글과 쪽 번호가 나란히
  // 따로 읽히는 판면). 둘째 줄까지 넓히면 맨 아래 쪽 번호 위의 각주(「14) …」 — 숫자를 #로 바꾸면 쪽마다 같아진다)가
  // 머리말로 빠졌다(현동 실측). 본문 줄이 띠로 잡혀도 되풀이 기준(여러 쪽에 같은 내용)을 넘지 못하면 빠지지 않는다.
  const sameRow = (a, b) => Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0) > 0.5 * Math.min(a.h, b.h);
  for (const x of flow) {
    x.drop = new Set();
    x.pnum = null;
    // 따로 뺀 굵은 상자(책등 제목 따위, splitSpread)는 띠가 아니다
    if (x.page.isolated) {
      x.top = [];
      x.bot = [];
      continue;
    }
    // 엔진 차례로 나눈 조각(engineRuns)은 쪽의 첫 조각만 위 띠, 끝 조각만 아래 띠를 가진다 — 가운데 조각의 첫·끝 줄은 본문이다
    const runTop = !x.page.typed || x.page.runFirst !== false;
    const runBot = !x.page.typed || x.page.runLast !== false;
    // 티끌 상자(글자·숫자가 없고 높이가 그 쪽 줄 높이 중앙값의 절반도 안 되는 「:」「.」)는 띠 줄 고르기에서 뺀다 — 맨 위
    // 티끌이 맨 윗줄이 되어 머리말·쪽 번호를 놓쳤다(권오돈 1960 43·44쪽, 쓸기 G4). 글은 본문에 그대로 남는다
    const hMid = median(x.rows.map((r) => r.h));
    const speck = (r) => r.h < 0.5 * hMid && !/[\p{L}\p{N}]/u.test(r.text);
    const solid = x.rows.filter((r) => !speck(r));
    if (!solid.length) {
      x.top = [];
      x.bot = [];
      continue;
    }
    const t0 = solid.reduce((a, r) => (r.y0 < a.y0 ? r : a));
    const b0 = solid.reduce((a, r) => (r.y1 > a.y1 ? r : a));
    x.top = runTop ? solid.filter((r) => sameRow(r, t0)) : [];
    x.bot = !runBot || sameRow(b0, t0) ? [] : solid.filter((r) => sameRow(r, b0));
    x.band = [...x.top, ...x.bot];
    // 같은 높이에 상자가 셋 이상 늘어선 줄은 표의 한 행이다 — 그 안의 숫자 칸은 쪽 번호가 아니다
    // (쪽 번호는 홀로 서거나 머리말 한 줄과 나란히 선다). 김미선 12쪽 표 칸 「101」(2026-11-30)
    const tableRow = (r) => x.rows.filter((o) => sameRow(o, r)).length >= 3;
    for (const r of [...x.bot, ...x.top]) {
      if (x.pnum || tableRow(r)) continue;
      const v = pageNumberOf(r.text);
      if (v) x.pnum = { row: r, value: v };
    }
    if (x.pnum) {
      x.top = x.top.filter((r) => r !== x.pnum.row);
      x.bot = x.bot.filter((r) => r !== x.pnum.row);
    }
  }
  const need = (n) => n >= 3 || (n >= 2 && n >= flow.length / 2);
  for (const side of ["top", "bot"]) {
    const count = new Map();
    // 쪽 수로 센다 — 한 쪽의 같은 줄에 숫자 칸이 여럿이면(표 행) 상자 수로 세어 「되풀이」가 되어 버린다
    for (const x of flow) {
      // 글자·숫자가 하나도 없는 줄(「.”」 — 인용 끝 줄 따위)은 우연히 같은 꼴이 되풀이되므로 머리말 후보에서 뺀다.
      // 빈 줄(한자만 있던 머리말이 엔진에서 빠진 것)은 그대로 둔다
      x[side] = x[side].filter((r) => !r.text.trim() || /[\p{L}\p{N}]/u.test(r.text));
      for (const key of new Set(x[side].map((r) => headKey(r.text)))) count.set(key, (count.get(key) || 0) + 1);
    }
    for (const x of flow) for (const r of x[side]) {
      if (need(count.get(headKey(r.text)))) {
        x.drop.add(r);
        if (r.text.trim()) report.headers.push({ page: x.page.pageNo, text: r.text });
        else report.headers.push({ page: x.page.pageNo, text: "" });
      }
    }
  }
  findFusedPageNumbers(flow, mode);
  for (const x of flow) {
    if (!x.pnum) continue;
    if (x.pnum.fused) {
      report.pageNumbers.push({ page: x.page.pageNo, text: x.pnum.token, value: x.pnum.value, inHeader: x.pnum.inHeader });
      continue;
    }
    report.pageNumbers.push({ page: x.page.pageNo, text: x.pnum.row.text, value: x.pnum.value });
    if (mode !== "keep") x.drop.add(x.pnum.row);
  }

  // ── 글만 있는 쪽(줄 상자 없음·교정으로 줄 수가 바뀜): 같은 원리 — 첫 줄·끝 줄이 띠다 ──
  // 숫자 한 덩어리면 쪽 번호, 여러 쪽에 되풀이되면(숫자를 #로) 머리말·꼬리말. 되풀이 기준은 상자 쪽과 같다.
  const textPages = info.filter((x) => x.mode === "text");
  for (const x of textPages) {
    const idx = x.texts.map((t, i) => (t.trim() ? i : -1)).filter((i) => i >= 0);
    x.tdrop = new Set();
    x.pnum = null;
    x.tTop = idx.length ? idx[0] : -1;
    x.tBot = idx.length > 1 ? idx[idx.length - 1] : -1;
    for (const i of [x.tBot, x.tTop]) {
      if (i < 0 || x.pnum) continue;
      const v = pageNumberOf(x.texts[i]);
      if (v) x.pnum = { row: { text: x.texts[i] }, i, value: v };
    }
    report.textOnly.push({ page: x.page.pageNo, reason: x.reason });
  }
  const needT = (n) => n >= 3 || (n >= 2 && n >= textPages.length / 2);
  for (const side of ["tTop", "tBot"]) {
    const cand = (x) => x[side] >= 0 && !(x.pnum && x.pnum.i === x[side]) && /[\p{L}\p{N}]/u.test(x.texts[x[side]]);
    const count = new Map();
    for (const x of textPages) {
      if (cand(x)) count.set(headKey(x.texts[x[side]]), (count.get(headKey(x.texts[x[side]])) || 0) + 1);
    }
    for (const x of textPages) {
      if (!cand(x) || !needT(count.get(headKey(x.texts[x[side]])))) continue;
      x.tdrop.add(x[side]);
      report.headers.push({ page: x.page.pageNo, text: x.texts[x[side]] });
    }
  }
  for (const x of textPages) {
    if (!x.pnum) continue;
    report.pageNumbers.push({ page: x.page.pageNo, text: x.pnum.row.text, value: x.pnum.value });
    if (mode !== "keep") x.tdrop.add(x.pnum.i);
  }
  // 줄 끝 판정: 짧게 끝난 줄 뒤는 문단 끝. 「짧다」는 이웃 줄(앞뒤 3줄, 쪽을 넘어)의 위쪽 사분위 폭의 85% 미만이다.
  // 왜 이웃인가: 문서 전체 중앙값을 기준으로 하면 좁게 짠 인용 블록(한문 인용 15~18자 — 본문은 28~30자)의 줄이 모두
  // 「짧은 줄」이 되어 줄마다 문단이 되었다(사용자 파일 「本邦旧伝注千字文攷」 실측, 2026-12-01). 위쪽 사분위는 이웃에 짧은
  // 줄이 하나 끼어도 기준이 내려가지 않게 하려는 것이고, 85%는 줄 끝 금칙(「。」「、」를 줄 머리에 두지 않으려 한 자 덜
  // 채우는 조판)과 반각 문자 섞임으로 꽉 찬 줄도 한두 자 짧아지는 것을 견디는 여유다. 폭은 전각 1·반각 0.5로 잰다.
  // 다음 줄이 공백·전각 공백으로 시작하면(들여쓰기) 새 문단, 빈 줄도 문단 끝.
  const tSeq = [];
  for (const x of textPages) {
    x.tlines = [];
    x.texts.forEach((t, i) => {
      if (x.tdrop.has(i)) return;
      const item = t.trim()
        ? { text: t, w: textWidth(t.trim()), indent: /^[ \t　]/.test(t), pnumKept: !!(x.pnum && x.pnum.i === i) }
        : { blank: true };
      x.tlines.push(item);
      tSeq.push(item);
    });
  }
  const tBody = tSeq.filter((r) => !r.blank && !r.pnumKept);
  tBody.forEach((r, k) => {
    const win = [];
    for (let j = Math.max(0, k - 3); j <= Math.min(tBody.length - 1, k + 3); j++) if (j !== k) win.push(tBody[j].w);
    r.short = win.length > 0 && r.w < 0.85 * quantile(win, 0.75);
  });
  // 문장 끝(「。」「.」「」」…) 다음 줄이 번호 머리(「(6)」「(18)」「①」)로 시작하면 새 문단이다 — 각주·항목 머리다.
  // 줄 길이만 보면 둘 다 꽉 차서 앞 문단에 붙었다(사용자 파일 4곳, 쓸기 G8)
  const SENT_END = /[。．.！？!?」』]$/;
  tSeq.forEach((r, k) => {
    if (r.blank) return;
    const nx = tSeq[k + 1];
    const itemNext = !!nx && !nx.blank && SENT_END.test(r.text.trim()) && ITEM_HEAD.test(nx.text);
    r.end = !!r.short || !nx || !!nx.blank || !!nx.indent || !!nx.pnumKept || !!r.pnumKept || itemNext;
  });
  // 글만 있는 쪽의 절 제목(쓸기 G6 d): 문단이 끝난 뒤(또는 쪽 첫머리) 홀로 선 한자·로마 숫자 줄(「一」「二」「Ⅲ」)이나
  // 「第二章 …」 줄. 사용자 파일(本邦旧伝注千字文攷)의 「一」「二」「四」가 문단으로만 남았다
  const SOLO_NUM = /^(?:[一二三四五六七八九十]{1,3}|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ]{1,4}|[제第]\s*[\d一二三四五六七八九十百]+\s*[장절章節編部篇](?:\s+\S.{0,18})?)[、.．]?$/;
  tSeq.forEach((r, k) => {
    if (r.blank || r.pnumKept || !SOLO_NUM.test(r.text.trim())) return;
    let j = k - 1;
    while (j >= 0 && tSeq[j].blank) j--;
    if (j < 0 || tSeq[j].end) {
      r.heading = true;
      r.end = true;
    }
  });
  // 미주 머리(「註」「Notes」 홀로 줄) 다음 줄이 미주 번호(「(1)」「1)」「注1」)로 시작하면 그 줄은 제목이고 앞 문단은
  // 거기서 끝난다 — 앞 줄이 꽉 차 있어 「註」가 본문 끝에 붙었다(사용자 파일 本邦旧伝注千字文攷)
  tSeq.forEach((r, k) => {
    if (r.blank || !ENDNOTE_HEAD.test(r.text)) return;
    let n = k + 1;
    while (n < tSeq.length && tSeq[n].blank) n++;
    if (n >= tSeq.length || !ENDNOTE_ITEM.test(tSeq[n].text)) return;
    r.heading = true;
    r.end = true;
    let j = k - 1;
    while (j >= 0 && tSeq[j].blank) j--;
    if (j >= 0) tSeq[j].end = true;
  });

  // ── 본문 단의 폭: 줄이 넉넉한 쪽들에서 잰다(줄이 몇 개뿐인 쪽은 단 오른쪽 끝을 알 수 없다) ──
  const widths = [];
  // 「그대로」면 쪽 번호 줄도 본문에 남는다(제목으로 잡히지 않게 아래에서 따로 다룬다)
  const bodyOf = (x) => x.rows.filter((r) => !x.drop.has(r) && r.text.trim());
  for (const x of flow) {
    x.body = bodyOf(x);
    x.notes = [];
    // ── 각주 구역(쓸기 G3): 쪽 끝까지 이어지는 작은 글자 덩어리(줄 높이 중앙값이 위쪽 본문의 0.92배 미만)로, 번호 줄(「7)」)을
    // 품는다. 머리는 번호 줄이거나, 구분선 자리(그 쪽 보통 줄 간격의 두 배 넘게 벌어진 자리 — 앞 쪽에서 넘어온 각주의 뒷부분이
    // 번호 없이 시작한다, 정구복 1996 7쪽). 본문에서 빼서 문서 끝 「각주」 묶음에 쪽 표지와 함께 둔다 — 본문 사이에 끼면 쪽을
    // 넘는 문단이 거기서 끊겼다(정구복 1996·송재용 1996). 본문이 몇 줄 안 되는 쪽은 각주가 쪽 높이 30%에서 시작하므로
    // 위치는 25% 아래만 본다. 위쪽 본문이 세 줄은 있어야 하고(제목 줄 둘만 위에 있으면 제목 글자 크기를 본문으로 잘못 잰다 —
    // 송재용 1996 396쪽), 번호 없는 머리 부분(넘어온 각주)은 여섯 줄까지다. 글자 크기가 본문과 같으면(미주 목록·참고문헌) 구역이 아니다
    const H = x.page.imgH || Math.max(...x.rows.map((r) => r.y1));
    const b = x.body;
    const gaps = b.slice(1).map((r, i) => r.y0 - b[i].y1).filter((g) => g > 0);
    const gapMed = gaps.length ? median(gaps) : 0;
    // 쪽 각주 구역은 좌표 짐작이다 — 세로쓰기 쪽·엔진/AI 역할이 있는 쪽에서는 끈다(세로 논문의 개요 목록이 「각주」로 갔다,
    // right_page 합치기). 그 쪽의 각주는 AI 이름표(footnote)로만 정해진다
    for (let i = 3; coordRules(x) && i < b.length; i++) {
      const numbered = FOOTNOTE.test(b[i].text.trim());
      // 구분선 자리는 보통 줄 간격의 두 배이면서 줄 높이보다도 넓다 — 낮은 문턱으로는 보통 줄 사이가 구분선으로 잡혀 본문 끝 줄이
      // 각주로 갔다(현동 1쪽 실측: 간격 12 대 보통 10)
      const separated = b[i].y0 - b[i - 1].y1 > Math.max(2 * gapMed, b[i].h);
      if (!(numbered || separated) || b[i].y0 <= 0.25 * H) continue;
      const above = b.slice(0, i);
      const zone = b.slice(i);
      const firstNo = zone.findIndex((r) => FOOTNOTE.test(r.text.trim()));
      if (firstNo < 0 || firstNo > 6) continue;
      // 번호 없는 머리 부분(넘어온 각주)도 그 줄들 자체가 작은 글자여야 한다 — 아니면 구분선이 아니라 제목 위 간격이다
      // (현동 3쪽 「Ⅲ.의시세계」, 자료집 9쪽 「4.기술과 문학 연구의 얽힘」이 각주로 갔다)
      if (firstNo > 0 && !(median(zone.slice(0, firstNo).map((r) => r.h)) < 0.92 * median(above.map((r) => r.h)))) continue;
      // 작은 글자: 상자 높이가 0.92배 미만이거나, 줄 간격(앞 줄 위 끝 → 이 줄 위 끝)이 0.85배 미만. 상자 높이는 엔진이 글자보다
      // 넉넉히 잡아 차이가 흐려진다(송재용 1996 397쪽: 높이 48 대 52, 줄 간격 40 대 53)
      const pitch = (rs) => median(rs.slice(1).map((r, k) => r.y0 - rs[k].y0));
      const small = median(zone.map((r) => r.h)) < 0.92 * median(above.map((r) => r.h)) ||
        (zone.length >= 3 && pitch(zone) < 0.85 * pitch(above));
      if (zone.every((r) => r.y0 >= b[i].y0 - 0.5 * b[i].h) && small) {
        x.notes = zone;
        x.body = above;
        break;
      }
    }
    if (x.body.length >= 5) widths.push(quantile(x.body.map((r) => r.x1), 0.9) - quantile(x.body.map((r) => r.x0), 0.1));
  }
  // ── 글이 거의 빈 줄(넓은 상자에 글자가 몇 없다): 국한문을 한글 카드로 읽어 한자 줄이 빈 꼴(권오돈 1960) — 규칙으로는 고칠 수
  // 없으니 알린다. 상자 폭으로 들어갈 글자 수(폭 ÷ 줄 높이)의 40%도 글자·숫자가 없는 줄이 그 쪽 줄의 25% 이상이면 그 쪽을 알린다
  report.sparse = [];
  for (const x of flow) {
    if (x.page.isolated || x.rows.length < 5) continue;
    const thin = x.rows.filter((r) => (r.text.match(/[\p{L}\p{N}]/gu) || []).length < 0.4 * (r.w / Math.max(1, r.h))).length;
    if (thin >= 0.25 * x.rows.length && !report.sparse.some((s) => s.page === x.page.pageNo)) {
      report.sparse.push({ page: x.page.pageNo, lines: thin });
    }
  }
  const docW = widths.length ? median(widths) : null;
  const allH = flow.flatMap((x) => x.body.map((r) => r.h));
  const hMed = median(allH) || 20;

  // ── 쪽마다 줄 판정: 꽉 참·가운데·큼·들여쓰기 ──
  const contGaps = [];
  for (const x of flow) {
    const b = x.body;
    if (!b.length) continue;
    const L = quantile(b.map((r) => r.x0), 0.1);
    // 엔진 차례로 다시 늘어놓은 세로 쪽(typed)은 단(위 단·아래 단)마다 폭이 달라 문서 단 폭이 맞지 않는다 — 아래 단이 위 단보다
    // 조금 좁아 꽉 찬 줄이 하나도 안 잡혀 미주가 줄마다 끊겼다(right_page 10쪽 (6)~(9)). 그 쪽은 자기 줄의 오른쪽 끝이 더
    // 안쪽이면 그것으로 잰다(더 바깥이면 문서 단 폭 — 자기 줄만 재면 2쪽 본문 문단이 줄마다 끊겼다)
    const ownR = quantile(b.map((r) => r.x1), 0.9);
    let R = !docW ? ownR : x.page.typed && x.page.vertical ? Math.min(L + docW, ownR) : L + docW;
    // 쪽 전체가 들여 쓴 덩어리(인용 연속)면 L이 오른쪽으로 밀려 L + 문서 단 폭이 판면 밖으로 나가고, 꽉 찬 줄이 하나도 없어
    // 줄마다 문단이 됐다(钱玄 校勘学 14~15쪽, 쓸기 G1). 그 쪽에서 줄 셋 이상·삼분의 일 이상이 같은 오른쪽 끝에 가지런히
    // 닿으면(양끝 맞춤) 그 끝이 단의 끝이다. 시처럼 줄 끝이 들쭉날쭉한 쪽은 그런 무리가 없어 그대로다
    if (b.length >= 5) {
      const hi = Math.max(...b.map((r) => r.x1));
      const tolR = Math.max(1.5 * hMed, 0.03 * (R - L));
      const near = b.filter((r) => r.x1 >= hi - tolR).length;
      if (hi < R - tolR && near >= Math.max(3, b.length / 3)) R = hi;
    }
    const W = Math.max(1, R - L);
    const H = x.page.imgH || Math.max(...x.rows.map((r) => r.y1));
    Object.assign(x, { L, R, W });
    for (const r of b) {
      r.full = r.x1 >= R - Math.max(1.5 * hMed, 0.03 * W);
      r.indentBy = r.x0 - L; // 단 왼쪽 끝에서 들어간 만큼 — 쪽(단)을 넘는 들인 덩어리를 알아보는 데 쓴다
      r.centered = r.w < 0.6 * W && Math.abs((r.x0 + r.x1) / 2 - (L + R) / 2) < 0.08 * W && r.x0 > L + 2 * hMed;
      r.big = r.h >= 1.3 * hMed && r.w < 0.8 * W;
      const n = Array.from(r.text.replace(/\s/g, "")).length;
      // 글자(한글·한자·가나·로마자)가 둘 이상 — 「21)」 같은 각주 번호만 있는 줄은 제목이 아니다
      const letters = letterCount(r.text);
      r.foot = FOOTNOTE.test(r.text.trim()) && r.y0 > H * 0.5;
      // 가운데 놓였을 뿐 크지 않은 줄은 더 따진다(애매하면 문단 — 잘못 단 제목이 놓친 제목보다 해롭다): 글자가 본문보다
      // 작거나(0.92배 미만 — 옮긴 한 줄 인용·캡션) 문장부호로 끝나면(「…其所。」 — 제목은 마침표로 끝나지 않는다) 제목이 아니다
      const quietCenter = r.centered && !r.big && (r.h < 0.92 * hMed || /[。．.,，、!?！？」』"”]$/u.test(r.text.trim()));
      r.cand = n >= 2 && n <= 40 && letters >= 2 && !r.foot && ((r.centered && !quietCenter) || r.big);
    }
    for (let i = 1; i < b.length; i++) if (b[i - 1].full && !b[i - 1].cand) contGaps.push(b[i].y0 - b[i - 1].y1);
  }
  const gMed = contGaps.length ? median(contGaps) : hMed * 0.5;
  const gapBreak = Math.max(1.7 * gMed, gMed + 0.4 * hMed);
  // 제목은 홀로 선 줄이다 — 위아래가 벌어져 있고(쪽 첫·끝 줄은 그쪽이 열린 것으로 본다), 가운데 놓인 줄이 잇달아
  // 있으면(옮긴 시구·인용 시) 제목이 아니다
  for (const x of flow) {
    const b = x.body;
    b.forEach((r, i) => {
      const up = b[i - 1];
      const dn = b[i + 1];
      const openUp = !up || r.y0 - up.y1 > gapBreak;
      const openDn = !dn || dn.y0 - r.y1 > gapBreak;
      const run = (up && up.cand && !openUp) || (dn && dn.cand && !openDn);
      r.heading = r.cand && openUp && openDn && !run;
      Object.assign(r, { openUp, openDn, run });
    });
  }
  // ── 제목 보강: 크기·가운데만으로 못 잡거나 잘못 잡는 자리(일반 조판 관례) ──
  for (const x of flow) {
    const b = x.body;
    if (!b.length) continue;
    const H = x.page.imgH || Math.max(...x.rows.map((r) => r.y1));
    // 목차 덩어리: 「목차」 머리와 그 뒤에 붙어 이어지는 줄들은 제목이 아니다(본문의 같은 제목과 두 번 나오지 않게)
    for (let i = 0; i < b.length; i++) {
      if (!TOC_HEAD.test(b[i].text)) continue;
      b[i].toc = true;
      for (let k = i + 1; k < b.length && b[k].y0 - b[k - 1].y1 <= gapBreak; k++) b[k].toc = true;
    }
    for (const r of b) {
      const cls = numberingOf(r.text);
      const letters = letterCount(r.text);
      // 번호 꼴 + 위아래 벌어짐 + 짧은 홀로 줄 + 본문보다 조금이라도 큰 글자 — 장·절 제목은 왼쪽 정렬·1.2배 안팎이 흔하다
      const numbered = cls !== "none" && cls !== "paren" && !r.foot && !r.full && letters >= 2 && r.w < 0.7 * x.W;
      if (!r.heading && numbered && r.openUp && r.openDn && r.h >= 1.08 * hMed) r.heading = true;
      // 글자 크기가 본문과 같은 절 제목(일본어 세로쓰기 논문 「二、独立請願書の提出」, 한국어 논문 「1. 일기의 개념」 — 쓸기 G6 a):
      // 번호 꼴 + 홀로 줄(아래가 벌어졌거나 쪽 끝) + 위 간격이 줄 높이 이상, 셋 다일 때만. 번호 없는 짧은 문단 끝 줄이나
      // 위가 붙은 번호 줄(목록 항목)은 제목이 아니다
      const i = b.indexOf(r);
      const gapUp = i > 0 ? r.y0 - b[i - 1].y1 : Infinity;
      if (!r.heading && numbered && r.openDn && gapUp >= hMed) r.heading = true;
      // 「참고문헌」「국문초록」「Abstract」 따위 실제 절 이름은 홀로 서 있으면 제목이다
      if (SECTION_NAME.test(r.text) && r.openUp && r.openDn) r.heading = true;
      // 표·그림 캡션은 가운데 놓여도 제목이 아니다
      if (CAPTION.test(r.text)) r.heading = false;
      if (r.toc) r.heading = false;
    }
    // 문서 제목: 쪽 위쪽(40%)에서 그 쪽 가장 큰 글자 줄이 본문보다 확연히 크면(1.25배), 그 줄과 맞붙은 큰 줄(1.15배)을
    // 한 덩어리로 본다 — 두세 줄로 꺾인 제목은 「가운데 줄이 잇달음(옮긴 시구)」에 걸려 제목이 못 됐다.
    // 번호 붙은 줄·절 이름은 장 제목이지 문서 제목이 아니다.
    const top = b.filter((r) => r.y0 < 0.4 * H && !r.toc && !r.foot);
    // 글자가 둘 이상 있어야 한다 — 한자 원문 줄에서 한자가 엔진에서 빠지면 큰 상자에 문장부호만 남는다(위경천전 교감)
    const isTitleLike = (r) => numberingOf(r.text) === "none" && !SECTION_NAME.test(r.text) && !CAPTION.test(r.text) &&
      letterCount(r.text) >= 2;
    const mx = top.filter(isTitleLike).reduce((a, r) => (!a || r.h > a.h ? r : a), null);
    // 단 끝까지 찬 줄은 제목이 아니다 — 문단 중간 줄이다(한자가 엔진에서 빠져 상자만 큰 본문 줄, 위경천전 교감 268쪽)
    if (mx && !mx.full && mx.h >= 1.25 * hMed && b.every((r) => r === mx || r.h <= mx.h)) {
      let s = b.indexOf(mx);
      let e = s;
      const fits = (r) => r && isTitleLike(r) && !r.toc && r.h >= 1.15 * hMed;
      while (s > 0 && fits(b[s - 1]) && b[s].y0 - b[s - 1].y1 <= gapBreak) s--;
      while (e < b.length - 1 && fits(b[e + 1]) && b[e + 1].y0 - b[e].y1 <= gapBreak) e++;
      const block = b.slice(s, e + 1);
      block.forEach((r, k) => {
        r.heading = false;
        r.titleMember = k > 0;
      });
      block[0].titleText = block.map((r) => r.text.trim()).join(" ");
      // 제목 바로 아래 짧은 줄(지은이·소속)은 제목이 아니다
      for (let k = e + 1; k < Math.min(b.length, e + 4); k++) {
        const n = Array.from(b[k].text.replace(/\s/g, "")).length;
        if (n <= 20 && numberingOf(b[k].text) === "none" && !SECTION_NAME.test(b[k].text)) b[k].heading = false;
      }
    }
  }
  // ── 인용 블록: 본문 단 왼쪽보다 1.5자 이상 들여 쓴 줄이 두 줄 이상 붙어 있으면 인용이다. 그 줄은 제목 후보에서 뺀다 —
  // 들여 쓴 인용의 첫 줄이 가운데쯤 홀로 선 줄로 보여 ##가 됐다(사용자 보고). 문서 제목 덩어리·목차·각주 번호 줄은 인용이
  // 아니다. 시구처럼 줄 끝이 들쭉날쭉하거나 줄이 짧고 고르면 줄바꿈을 지킨다(verse)
  report.quotes = [];
  for (const x of flow) {
    const b = x.body;
    if (!b.length || x.page.isolated) continue;
    const inset = (r) => r.x0 >= x.L + 1.5 * hMed;
    const narrow = (r) => r.x1 < x.R - 1.5 * hMed;
    // 같은 높이에 다른 상자가 있는 줄은 표의 칸이다(김미선 2023 6·7쪽 통계 표)
    const shared = (r) => b.some((o) => o !== r && Math.abs(o.y0 - r.y0) < 0.5 * hMed);
    // 글자가 둘 이상인 줄만 — 문장부호·각주 번호만 남은 조각 상자(「.」「920)」)는 인용이 아니다
    const quoteish = (r) => inset(r) && letterCount(r.text) >= 2 && !shared(r) &&
      r.titleText == null && !r.titleMember && !r.toc && !r.foot && !r.big;
    // 붙어 있는 후보 줄 덩어리(줄 간격이 문단 나눔 문턱 안)
    const runs = [];
    for (let i = 0; i < b.length; ) {
      let e = i;
      while (quoteish(b[i]) && e + 1 < b.length && quoteish(b[e + 1]) && b[e + 1].y0 - b[e].y1 <= gapBreak) e++;
      if (quoteish(b[i]) && e > i) runs.push({ i, e, run: b.slice(i, e + 1) });
      i = e + 1;
    }
    for (const { i, e, run } of runs) {
      const lo = Math.min(...run.map((r) => r.x0));
      // 덩어리가 좁거나(절반 넘는 줄이 단 오른쪽 끝에 못 미친다) 글자가 작다(줄 높이 중앙값이 0.92배 미만). 줄마다 보지 않고
      // 덩어리로 본다 — 글자 높이는 OCR 상자마다 0.87~0.93으로 흔들려 줄마다 따지면 인용 한가운데가 끊겼다(신상후 8쪽 문답)
      const distinct = run.filter(narrow).length > run.length / 2 || median(run.map((r) => r.h)) < 0.92 * hMed;
      // 보수적으로(애매하면 본문으로 둔다 — 잘못 다는 것보다 놓치는 쪽이 낫다). 아래가 다 맞아야 인용이다:
      // ① 앞뒤 본문 줄 가운데 하나는 덩어리보다 한 자 이상 왼쪽에 있다 — 덩어리 전체가 같은 들여쓰기면 그냥 그 자리의
      //    단이다(신상후 2015 2쪽: 왼쪽 끝 L이 흔들려 보통 문단이 1.8자 들어가 보였다)
      const nb = [b[i - 1], b[e + 1]].filter(Boolean);
      const contrast = nb.some((r) => r.x0 <= lo - hMed);
      // ② 왼쪽 끝이 가지런하다 — 줄의 3분의 2 이상이 한 자 안에 모인다. 서지 한 항목이 여러 칸으로 흩어진 줄·표처럼
      //    줄마다 시작이 다른 덩어리는 인용이 아니다(학술대회 자료집 16쪽 참고문헌, 신상후 7쪽 도식)
      const xs = run.map((r) => r.x0);
      const near = (a) => xs.filter((c) => Math.abs(c - a) <= hMed).length;
      const qL = xs.reduce((a, c) => (near(c) > near(a) ? c : a), xs[0]); // 덩어리의 왼쪽 끝(가장 많이 모인 자리)
      const aligned = near(qL) >= (2 * run.length) / 3;
      // ③ 번호 목록이 아니다 — 줄 절반 이상이 번호 꼴(「1.」「2)」)로 시작하면 목차·목록이다(자료집 1·19쪽 목차)
      const listy = run.filter((r) => numberingOf(r.text) !== "none").length >= run.length / 2;
      // ④ 글자 크기·오른쪽 끝이 본문과 같은 덩어리(왼쪽만 들인 인용 — 谷光隆 1984 3쪽 『翠雲亭』 인용)는, 같은 쪽에 같은
      //    들여쓰기 덩어리가 셋 이상이면 내어쓰기 목록(참고문헌 따위의 둘째 줄들)이지 인용이 아니다
      const peers = runs.filter((o) => Math.abs(Math.min(...o.run.map((r) => r.x0)) - lo) <= hMed).length;
      const plainOk = distinct || peers < 3;
      if (!(contrast && aligned && !listy && plainOk)) continue;
      const Rq = Math.max(...run.map((r) => r.x1));
      // 시구(줄바꿈을 지킨다), 둘 중 하나: (가) 줄 끝이 들쭉날쭉하다 — 마지막 줄을 뺀 줄 가운데 인용 오른쪽 끝까지 간 줄이
      // 절반이 안 된다(산문 인용은 인용 오른쪽 끝에서 꺾이므로 대부분 끝까지 간다). (나) 세 줄 이상이 모두 단 폭의 60%
      // 안쪽으로 짧다(고른 한시 구). 애매하면 줄을 지키는 쪽이다 — 원래 줄이 그대로 남는다
      const reach = run.slice(0, -1).filter((r) => r.x1 >= Rq - 1.5 * hMed).length;
      const verse = reach < (run.length - 1) / 2 ||
        (run.length >= 3 && Math.max(...run.map((r) => r.x1 - r.x0)) < 0.6 * x.W);
      for (const r of run) {
        r.quote = true;
        r.verse = verse;
        r.qL = qL;
        r.heading = false;
        // 인용 안에서 「꽉 찬 줄」은 인용 오른쪽 끝까지 간 줄이다
        r.full = r.x1 >= Rq - 1.5 * hMed;
      }
      if (coordRules(x)) report.quotes.push({ page: x.page.pageNo, lines: run.length, verse });
    }
  }

  // ── 역할로 구조 정하기: 세로쓰기 쪽·엔진/AI 역할이 있는 쪽은 좌표로 짐작한 제목·인용을 모두 걷고 역할만 쓴다 ──
  // 줄 잇기·문단 나눔(꽉 참·들여쓰기)은 그대로 좌표로 한다 — 그것은 구조 짐작이 아니라 줄을 글로 되돌리는 일이다
  let lastBody = null; // 할주를 붙일 자리를 못 찾았을 때 붙일 앞 본문 줄(쪽을 넘어)
  for (const x of flow) {
    if (coordRules(x)) {
      if (x.body.length) lastBody = x.body[x.body.length - 1];
      continue;
    }
    for (const r of x.body) {
      Object.assign(r, { heading: false, titleText: null, titleMember: false, quote: false, verse: false });
      if (r.role === "quote" || r.role === "table") {
        // 표는 칸을 되살릴 근거가 없어 원래 줄 그대로 인용 블록에 둔다(줄바꿈을 지킨다)
        Object.assign(r, { quote: true, verse: r.role === "table", qL: r.x0 });
      } else if (/^heading/.test(r.role || "")) {
        // 엔진 「タイトル本文」은 틀리기도 한다(right_page 7쪽 「111」, 4쪽 「C蓋此身髪…之端。」). 좌표 경로와 같은 일반 관례로
        // 거른다: 글자가 하나도 없거나 문장부호로 끝나면 제목이 아니다. AI 이름표는 사람이 고른 판정자이므로 거르지 않는다
        const engineOnly = r.role === "heading";
        const bad = engineOnly && (letterCount(r.text) < 1 || /[。．.,，、!?！？」』"”]$/u.test(r.text.trim()));
        r.heading = !bad && !headingTooLong(r.text);
        r.level = r.role === "heading" ? null : Number(r.role.slice(-1));
      }
    }
    // AI가 쪽 각주·머리말·쪽 번호로 이름 붙인 줄: 각주는 각주 묶음으로, 머리말·쪽 번호는 띠처럼 뺀다
    for (const r of x.body) {
      if (r.role === "footnote") x.notes.push(r);
      else if (r.role === "header") report.headers.push({ page: x.page.pageNo, text: r.text });
      else if (r.role === "page_number") {
        report.pageNumbers.push({ page: x.page.pageNo, text: r.text, value: pageNumberOf(r.text) || r.text.trim() });
      }
    }
    const keepPnum = (r) => mode === "keep" && r.role === "page_number";
    x.body = x.body.filter((r) => !["footnote", "header", "page_number"].includes(r.role) || keepPnum(r));
    // 할주(割注, inline_note): 본문 줄 안의 자리에 〔…〕로 넣는다. 자리는 같은 줄(돌린 공간에서 높이가 겹치는 본문 줄) 가운데
    // 할주 머리보다 앞에서 시작한 가장 가까운 줄이고, 글자 자리는 그 줄 상자 안의 비율로 잡는다 — 할주는 본문 열을 이어
    // 두 갈래 작은 열로 들어가므로 본문 줄 상자는 할주 앞에서 끝난다(=줄 끝에 붙는다). 엔진 차례는 두 갈래 사이에 본문 줄을
    // 끼워 내므로(right_page 1쪽: 할주 12·15, 본문 13·14) 차례가 아니라 좌표로 자리를 찾는다. 같은 줄을 못 찾으면 앞 본문
    // 줄(앞 문단 끝)에 붙인다
    const notes = x.body.filter((r) => r.role === "inline_note");
    const hosts = x.body.filter((r) => r.role !== "inline_note");
    const ins = new Map(); // host → [{ pos, text }]
    for (const nt of notes) {
      const band = hosts.filter((h) => Math.min(h.y1, nt.y1) - Math.max(h.y0, nt.y0) > 0.3 * Math.min(h.h, nt.h) &&
        h.x0 <= nt.x0 + 0.5 * hMed);
      let host = band.reduce((a, h) => (!a || h.x0 > a.x0 ? h : a), null);
      let pos;
      if (host) {
        const n = Array.from(host.text).length;
        pos = Math.max(0, Math.min(n, Math.round(((nt.x0 - host.x0) / Math.max(1, host.w)) * n)));
      } else {
        host = hosts.filter((h) => h.ord != null && nt.ord != null && h.ord < nt.ord).pop() || lastBody;
        pos = host ? Array.from(host.text).length : 0;
      }
      if (!host) {
        nt.role = "body"; // 붙일 본문이 없으면 그 자리에 문단으로 둔다
        continue;
      }
      if (!ins.has(host)) ins.set(host, []);
      // 두 갈래의 읽는 차례: 세로쓰기는 오른쪽 갈래가 먼저다(원래 x가 큰 쪽). 엔진 차례는 이것을 뒤집기도 한다
      // (right_page 2쪽 「壬」「戌」 → 〔戌 壬〕). 돌린 공간의 y는 원래 x를 뒤집은 값이라 y가 작은 쪽이 먼저다
      ins.get(host).push({ pos, text: nt.text.trim(), ord: x.page.vertical ? nt.y0 : nt.ord ?? 0 });
      nt.absorbed = true;
    }
    for (const [host, list] of ins) {
      // 같은 자리의 할주(두 갈래)는 엔진 차례대로 한 괄호에 묶는다
      const groups = new Map();
      for (const it of list.sort((a, b) => a.ord - b.ord)) {
        if (!groups.has(it.pos)) groups.set(it.pos, []);
        groups.get(it.pos).push(it.text);
      }
      const chars = Array.from(host.text.replace(/\s+$/, ""));
      for (const pos of [...groups.keys()].sort((a, b) => b - a)) {
        const p = Math.min(pos, chars.length);
        chars.splice(p, 0, `〔${groups.get(pos).join(" ")}〕`);
        report.inlineNotes.push({ page: x.page.pageNo, text: groups.get(pos).join(" ") });
      }
      host.text = chars.join("");
    }
    x.body = x.body.filter((r) => !r.absorbed);
    // 캡션·AI 문단 머리는 앞 문단에 잇지 않는다
    x.body.forEach((r, i) => {
      const pv = x.body[i - 1];
      r.brk = !!r.paraStart || r.role === "caption" || (!!pv && pv.role === "caption");
    });
    for (const r of x.body) if (r.role === "table") report.tables.push({ page: x.page.pageNo, text: r.text });
    if (x.body.length) lastBody = x.body[x.body.length - 1];
  }

  if (opts.debug) {
    // 진단용(시험·실측) — 줄마다 판정 재료
    report.rowFlags = flow.map((x) => ({
      page: x.page.pageNo,
      L: x.L, R: x.R, hMed, gapBreak,
      rows: (x.body || []).map((r) => {
        const { text, x0, y0, x1, y1, h, full, centered, big, cand, heading, openUp, openDn, run, foot } = r;
        const title = r.titleText != null ? "first" : r.titleMember ? "member" : null;
        return { text, x0, y0, x1, y1, h, full, centered, big, cand, heading, openUp, openDn, run, foot, title,
          quote: !!r.quote, verse: !!r.verse };
      }),
    }));
  }

  // ── 이음 판정기: 문서 전체의 본문 줄이 증거다 ──
  const joiner = makeJoiner([
    ...flow.flatMap((x) => x.body.map((r) => r.text)),
    ...info.filter((x) => x.mode === "keep").flatMap((x) => x.texts),
    ...tBody.map((r) => r.text),
  ], { defaultJoin: opts.joinDefault === "join" });
  report.joinSites = [];

  // ── 문단 만들기(쪽을 넘어 잇는다) ──
  const blocks = []; // { kind: "p" | "h" | "keep" | "mark", text, ... }
  let cur = null; // 이어 붙는 중인 문단
  let prev = null; // 그 문단의 마지막 줄
  let prevT = null; // 글만 있는 쪽에서 그 문단의 마지막 줄
  // 따로 선 덩어리(책등 제목 따위 — splitSpread가 뺀 굵은 상자): 지금 이어 붙는 문단을 끊지 않고, 그 문단이 닫힌 바로 뒤에 둔다
  const asides = [];
  const close = () => {
    if (cur) blocks.push(cur);
    blocks.push(...asides.splice(0));
    cur = null;
    prev = null;
    prevT = null;
  };
  // 이어 붙일 때의 글. [p.N] 표지는 쪽이 바뀐 자리에, 이어지는 문단 글 사이에 넣는다. 낱말을 붙인 자리면 낱말 가운데에
  // 끼우지 않고 그 낱말 뒤에 둔다 — 「본다[p.94]면」이면 「본다면」으로 찾을 수 없다
  const gluedRaw = (j, next, markPending) => {
    if (markPending && j.joined) {
      const rest = next.trim();
      const sp = rest.search(/\s/);
      const head = sp < 0 ? rest : rest.slice(0, sp);
      const tail = sp < 0 ? "" : rest.slice(sp).trim();
      return `${cur.text.replace(/\s+$/, "")}${head} ${markPending}${tail ? ` ${tail}` : ""}`;
    }
    if (markPending) return `${cur.text.replace(/\s+$/, "")} ${markPending} ${next.trim()}`;
    return j.text;
  };
  // 이은 줄이 「(6)」「6)」으로 시작했으면 그 앞에 줄 머리 표지를 둔다 — 줄 머리 번호는 개요 번호이지 각주 참조가 아니다.
  // 잇고 나면 앞 글자 바로 뒤에 붙어 참조 꼴이 됐다(사용자 파일 「…古註千字文(6)宮内庁…」가 미주 6과 짝지어졌다).
  // 표지는 \p{Co}라 참조 정규식의 앞 글자 조건에 걸리지 않고, 짝짓기 뒤 걷는다
  const glued = (j, next, markPending) => {
    const res = gluedRaw(j, next, markPending);
    const m = /^[(（]?\d{1,3}[)）]/.exec(next.trim());
    if (!m) return res;
    const at = res.indexOf(m[0], cur.text.replace(/\s+$/, "").length);
    return at < 0 ? res : `${res.slice(0, at)}${LINE_HEAD}${res.slice(at)}`;
  };
  const markOf = (x) => (x.pnum ? x.pnum.value : String(x.page.pageNo));
  for (const x of info) {
    const marker = mode === "mark" && !x.page.tierCont ? `[p.${markOf(x)}]` : null;
    if (x.mode === "keep") {
      close();
      report.keptBreaks.push({ page: x.page.pageNo, reason: x.reason });
      if (marker) blocks.push({ kind: "mark", text: marker });
      const rows = x.texts.map((t) => t.replace(/\s+$/, ""));
      let chunk = [];
      const flush = () => {
        if (chunk.length) blocks.push({ kind: "keep", text: chunk.map(escapeStart).join("  \n") });
        chunk = [];
      };
      for (const t of rows) (t.trim() ? chunk.push(t) : flush());
      flush();
      continue;
    }
    if (x.mode === "text") {
      let markPending = marker;
      for (const r of x.tlines) {
        if (r.blank) {
          close();
          continue;
        }
        // 들여쓰기 전각 공백은 일본어·한문 조판의 문단 머리라 남긴다(반각 공백만 걷는다)
        const t = r.text.replace(/^[ \t]+|\s+$/g, "");
        if (cur && cur.kind === "p" && prevT && !prevT.end && !r.indent && !r.pnumKept) {
          const j = joiner.join(cur.text, t);
          report.joinSites.push({
            page: x.page.pageNo, a: cur.text.replace(/\s+$/, "").split(/\s+/).pop(), b: t.trim().split(/\s+/)[0],
            joined: j.joined, kind: j.kind, sameRow: false,
          });
          cur.text = glued(j, t, markPending);
          markPending = null;
          prevT = r;
          continue;
        }
        close();
        if (markPending) {
          blocks.push({ kind: "mark", text: markPending });
          markPending = null;
        }
        if (r.heading) {
          // 미주 머리(「註」)는 번호 없는 절 이름이다 — 한자 숫자 절(「一」)과 같은 수준으로 두지 않는다
          const cls = ENDNOTE_HEAD.test(t) ? "none" : numberingOf(t) === "none" ? "kanji" : numberingOf(t);
          blocks.push({ kind: "h", text: t, cls, page: x.page.pageNo });
          continue;
        }
        cur = { kind: "p", text: t };
        prevT = r;
      }
      if (markPending) {
        close();
        blocks.push({ kind: "mark", text: markPending });
      }
      continue;
    }
    const b = x.body;
    if (x.page.isolated) {
      for (const r of b) asides.push({ kind: "p", text: r.text.trim() });
      continue;
    }
    let markPending = marker;
    for (let i = 0; i < b.length; i++) {
      const r = b[i];
      const isPnumKept = mode === "keep" && x.pnum && r === x.pnum.row;
      let cont = false;
      let sameRow = false;
      // 문서 제목 덩어리의 첫 줄은 앞 문단에 잇지 않는다 — 이으면 제목이 나가지 않고, 덩어리 둘째 줄부터는 아래에서
      // 「첫 줄이 모아 냈다」고 건너뛰므로 글이 통째로 사라진다
      if (cur && prev && !r.heading && !prev.heading && !isPnumKept && cur.kind === "p" && r.titleText == null) {
        if (i === 0) {
          // 쪽이 바뀐 자리: 앞 쪽 끝줄이 찼고 이 쪽 첫 줄이 들여 쓰이지 않았으면 잇는다
          // 엔진 줄 종류가 있는 쪽(typed)에서는, 앞 단 끝줄도 같은 만큼 들어가 있었으면 들인 덩어리(인용)가 쪽을 넘어
          // 이어지는 것이다 — 들여쓰기로 보면 쪽마다 인용이 끊겼다(right_page 7→8쪽 「閏余成歳」 주). 가로 한국어 쪽은 손대지 않는다
          const ind = r.x0 - x.L;
          const sameIndent = !!x.page.typed && ind > 0.6 * hMed && prev.indentBy > 0.6 * hMed &&
            Math.abs(ind - prev.indentBy) <= 0.6 * hMed;
          cont = prev.full && (!(ind > 0.6 * hMed) || sameIndent) && !r.foot;
        } else {
          sameRow = Math.abs(r.y0 - prev.y0) < 0.5 * hMed;
          // 내어쓰기(쓸기 G2): 번호 머리(「①」「7)」「二、」)로 시작한 줄 바로 다음 줄이 번호 폭(+1.5자) 안쪽만큼 들어가
          // 있으면 그 항목의 둘째 줄이다 — 들여쓰기로 보면 각주·목록 항목이 첫 줄에서 끊겼다(정구복 1996, 묶음스캔 ①~④)
          const mk = cur.first === prev ? ITEM_HEAD.exec(prev.text) : null;
          const hanging = !!mk && r.x0 > prev.x0 && r.x0 - prev.x0 <= (textWidth(mk[0].trim()) + 1.5) * hMed;
          // 인용 안에서는 인용의 왼쪽 끝이 기준이다 — 본문 단 왼쪽 L로 재면 인용 줄은 모두 들여 쓴 줄이고, 첫 줄만 덜 들인
          // 문답 인용(「답: …」 다음 줄이 더 들어간다)이 줄마다 끊겼다(신상후 8쪽)
          const left = r.quote && prev.quote ? Math.max(x.L, r.qL) : x.L;
          const indent = !hanging && r.x0 > left + 0.6 * hMed && r.x0 > prev.x0 + 0.6 * hMed;
          cont = sameRow || (prev.full && !indent && r.y0 - prev.y1 <= gapBreak && !r.foot);
          // 시구 인용: 같은 덩어리 안 줄은 길이와 상관없이 한 인용으로 두되 줄바꿈을 지킨다(아래 잇기에서 \n)
          if (r.verse && prev.verse && cur.verse) cont = r.y0 - prev.y1 <= gapBreak;
        }
        // 인용과 본문은 서로 잇지 않는다. 캡션·AI 문단 머리(brk)도 잇지 않는다
        if (!!r.quote !== !!cur.quote || r.brk) cont = false;
      }
      if (cont && cur.verse && r.verse) {
        cur.text = `${cur.text.replace(/\s+$/, "")}\n${r.text.trim()}`;
        prev = r;
        continue;
      }
      // 같은 줄에 붙은 작은 숫자 상자(높이가 본문의 0.7배 미만, 「7」「7)」)는 위첨자 각주 번호 후보다 — 띄우지 않고 붙여
      // 표지를 둘러 둔다. 아래 각주 짝짓기가 [^7]로 바꾸거나 표지만 걷는다
      if (cont && sameRow && r.h < 0.7 * hMed && /^[(（]?\d{1,3}[)）]?$/.test(r.text.trim())) {
        cur.text = `${cur.text.replace(/\s+$/, "")}${SUP_OPEN}${r.text.trim()}${SUP_CLOSE}`;
        continue; // prev는 그대로 — 꽉 참 판정은 본 줄 상자로 한다
      }
      if (cont) {
        const j = joiner.join(cur.text, r.text);
        {
          report.joinSites.push({
            page: x.page.pageNo,
            a: cur.text.replace(/\s+$/, "").split(/\s+/).pop(),
            b: r.text.trim().split(/\s+/)[0],
            joined: j.joined,
            kind: j.kind,
            sameRow, // 같은 줄의 다른 상자(줄 바꿈 자리가 아니다)
          });
        }
        cur.text = glued(j, r.text, markPending);
        markPending = null;
        prev = r;
        continue;
      }
      close();
      if (markPending) {
        blocks.push({ kind: "mark", text: markPending });
        markPending = null;
      }
      if (r.titleMember) continue; // 문서 제목 덩어리의 둘째 줄부터 — 첫 줄이 모아 냈다
      // 제목 길이 상한(모든 경로 공통 — headingTooLong): 넘으면 제목이 아니라 문단이다
      if (r.titleText && !isPnumKept && !headingTooLong(r.titleText)) {
        blocks.push({ kind: "h", text: r.titleText, cls: "title", page: x.page.pageNo });
        continue;
      }
      if (r.heading && !isPnumKept && !headingTooLong(r.text)) {
        // AI 이름표의 수준(heading1~3)은 그대로 쓴다. 엔진 「タイトル本文」은 수준이 없어 번호 꼴로 정한다
        const cls = r.level ? `lv${r.level}` : numberingOf(r.text);
        blocks.push({ kind: "h", text: r.text.trim(), cls, level: r.level || null, big: r.big, page: x.page.pageNo });
        continue;
      }
      cur = { kind: "p", text: r.text.trim(), first: r, quote: !!r.quote, verse: !!r.verse };
      prev = r;
    }
    if (markPending) {
      close();
      blocks.push({ kind: "mark", text: markPending });
    }
  }
  close();

  // ── 각주 묶음(쓸기 G3): 쪽마다 [p.N] 표지 + 그 쪽 각주들. 번호 줄(「7)」)이나 앞 줄이 짧게 끝난 자리에서 새 각주 문단,
  // 꽉 찬 줄 다음은 잇는다(내어쓴 둘째 줄 포함). 쪽 표지는 「지우기」에서도 둔다 — 어느 쪽 각주인지 잃지 않게 ──
  report.footnotes = 0;
  report.footnotesLinked = 0;
  report.footnoteMarks = [];
  // 각주 문단: { page(쪽 표지 값), text, no: {n, head} | null }
  const noteParas = [];
  for (const x of flow) {
    if (!x.notes || !x.notes.length) continue;
    const tolN = Math.max(1.5 * hMed, 0.03 * (x.W || 1));
    let note = null;
    let last = null;
    for (const r of x.notes) {
      const t = r.text.trim();
      if (note && last && !noteHeadOf(t) && last.x1 >= x.R - tolN) {
        note.text = joiner.join(note.text, t).text;
      } else {
        note = { page: markOf(x), text: t, no: noteHeadOf(t) };
        noteParas.push(note);
      }
      last = r;
    }
  }

  // ── 마크다운 각주: 머리 있는 각주를 정의 [^N]:로, 본문의 참조(붙은 「N)」「(N)」·작은 숫자 상자)를 [^N]로 ──
  // 각주는 두 묶음이다: 쪽 아래 각주 구역(위에서 모은 것)과 글 끝 미주 구역(「註」 아래 (1)~(N)). 묶음마다 따로 짝짓는다.
  // 번호 있는 각주와 그 뒤 번호 없는 문단(같은 각주의 다음 문단·다음 쪽으로 넘어간 꼬리)을 한 각주로 묶는다
  const foot = [];
  for (const p of noteParas) {
    if (p.no) foot.push({ page: p.page, n: p.no.n, head: p.no.head, text: p.text.slice(p.no.head.length), more: [] });
    else if (foot.length) foot[foot.length - 1].more.push(p.text);
    else foot.push({ page: p.page, n: null, head: "", text: p.text, more: [] });
  }

  // 미주 구역: 「註」「Notes」 따위 홀로 선 머리(제목 또는 문단) 바로 뒤 문단들이 미주 번호(「(1)」「1)」「注1」)로 시작해
  // 1(또는 2)부터 차례로 이어질 때만 미주다. 「(N)」은 본문 개요 번호와 꼴이 같아 이 차례가 유일한 구별 근거다.
  // 빠진 번호·같은 번호 되풀이(OCR)는 조금 허용한다 — 올라가는 걸음이 80% 이상
  const end = [];
  let endStart = -1; // 미주 머리 블록 자리 — 그 앞 본문에서만 참조를 찾는다
  for (let h = blocks.length - 1; h >= 0 && endStart < 0; h--) {
    const bl = blocks[h];
    if (!(bl.kind === "h" || bl.kind === "p") || !ENDNOTE_HEAD.test(bl.text)) continue;
    // 머리 뒤 문단들을 줄 머리 표지 자리(이은 줄이 「(2)」로 시작한 자리)에서 다시 나눈다 — 앞 미주가 문장 끝 없이
    // 꽉 차게 끝나면 다음 미주가 그 문단에 이어 붙었다(사용자 파일 (1)(2)(3)이 한 문단)
    let k = h + 1;
    const zone = [];
    for (; k < blocks.length; k++) {
      const b = blocks[k];
      if (b.kind === "mark") zone.push(b);
      else if (b.kind === "p" && !b.note) {
        for (const piece of b.text.split(new RegExp(`${LINE_HEAD}(?=[(（]?\\d{1,3}[)）])`))) {
          if (piece.trim()) zone.push({ ...b, text: piece.replace(/\s+$/, "") });
        }
      } else break;
    }
    const items = [];
    let ok = true;
    zone.forEach((b, z) => {
      if (!ok || b.kind === "mark") return;
      const t = b.text.replaceAll(LINE_HEAD, "");
      let hd = ENDNOTE_ITEM.test(t) ? noteHeadOf(t.trimStart()) : null;
      // 차례에서 벗어난 번호(앞 미주보다 작거나 셋 넘게 건너뜀 — 미주 안에서 줄 머리에 온 「(7)」「(3)」)는 앞 미주의 다음 문단이다
      const lastIt = items[items.length - 1];
      if (hd && lastIt && (hd.n < lastIt.n || hd.n > lastIt.n + 3)) hd = null;
      if (hd) items.push({ page: null, n: hd.n, head: hd.head, text: t.trimStart().slice(hd.head.length), more: [], z: [z] });
      else if (items.length) {
        items[items.length - 1].more.push(b.text);
        items[items.length - 1].z.push(z);
      } else ok = false;
    });
    const ups = items.slice(1).filter((it, i) => it.n > items[i].n).length;
    if (ok && items.length >= 3 && items[0].n <= 2 && ups >= 0.8 * (items.length - 1)) {
      // 나눈 문단으로 바꿔 끼우고, 미주가 가리키는 블록 자리를 새 자리로 적는다
      blocks.splice(h + 1, k - (h + 1), ...zone);
      for (const it of items) it.idx = it.z.map((z) => h + 1 + z);
      end.push(...items);
      endStart = h;
    }
  }
  report.endnotes = end.length;
  report.footnotes = foot.length + end.length;

  // 쪽마다 1부터 다시 시작하는 쪽 아래 각주(쪽이 바뀌며 번호가 줄거나 같아짐)는 키에 쪽을 붙여 겹치지 않게 한다
  const numbered = foot.filter((nt) => nt.n != null);
  const perPage = numbered.some((nt, k) => k > 0 && nt.page !== numbered[k - 1].page && nt.n <= numbered[k - 1].n);
  const usedKeys = new Set();
  const keyOf = (nt, byPage) => {
    let key = byPage ? `p${String(nt.page).replace(/[^\w-]/g, "")}-${nt.n}` : String(nt.n);
    while (usedKeys.has(key)) key += "b";
    usedKeys.add(key);
    return key;
  };
  // 짝짓기: 본문 문단을 차례로 보며 참조 후보 N을 묶음의 각주와 맞춘다. 번호가 이어지는 묶음은 「앞 참조보다 큰 N」만,
  // 쪽마다 다시 시작하면 「앞에 짝지은 각주 뒤의 첫 N 각주」(건너뛴 각주가 5개 이하)만 받는다 — 본문에 우연히 붙은
  // 「3)」이 뒤 번호를 모두 막거나 엉뚱한 각주를 잡지 않게 한다. 쪽 아래 각주를 먼저, 못 잡으면 미주를 본다
  const groups = [
    { notes: foot, byPage: perPage, lastN: 0, ptr: -1 },
    { notes: end, byPage: false, lastN: 0, ptr: -1 },
  ];
  const tryLink = (g, N, token) => {
    let j = -1;
    if (g.byPage) {
      j = g.notes.findIndex((nt, k) => k > g.ptr && nt.n === N && !nt.key);
      if (j >= 0 && g.notes.slice(g.ptr + 1, j).filter((nt) => nt.n != null).length > 5) j = -1;
    } else if (N > g.lastN) {
      j = g.notes.findIndex((nt) => nt.n === N && !nt.key);
    }
    if (j < 0) return null;
    const nt = g.notes[j];
    nt.key = keyOf(nt, g.byPage);
    g.ptr = j;
    g.lastN = N;
    report.footnoteMarks.push(token, nt.head.trim());
    return `[^${nt.key}]`;
  };
  const link = (N, token, inBody) => {
    for (const g of groups) {
      if (g === groups[1] && !inBody) continue;
      const r = tryLink(g, N, token);
      if (r) return r;
    }
    return null;
  };
  const endIdx = new Set(end.flatMap((it) => it.idx));
  if (foot.some((nt) => nt.n != null) || end.length) {
    const re = new RegExp(`${NOTE_REF.source}|${NOTE_REF_PAREN.source}|${SUP_TOKEN.source}`, "gu");
    blocks.forEach((bl, k) => {
      if (bl.kind !== "p" || bl.note || endIdx.has(k)) return;
      // 미주 참조는 미주 머리 앞 본문에서만 찾는다
      const inBody = endStart < 0 || k < endStart;
      bl.text = bl.text.replace(re, (m, d, dp, sup) => {
        if (d != null) return link(Number(d), m, inBody) || m;
        if (dp != null) return link(Number(dp), m, inBody) || m;
        return link(Number(String(sup).replace(/[^\d]/g, "")), sup, inBody) || m;
      });
    });
  }
  // 짝 못 지은 작은 숫자 상자는 표지만 걷는다(글자는 그대로)
  // 줄 머리 표지도 걷는다
  for (const bl of blocks) if (bl.kind === "p") bl.text = bl.text.replace(SUP_TOKEN, "$1").replaceAll(LINE_HEAD, "");
  report.footnotesLinked = [...foot, ...end].filter((nt) => nt.key).length;

  // 짝지은 각주는 [^키]: 정의(번호 없는 다음 문단은 4칸 들임), 못 지은 쪽 아래 각주는 「각주」 묶음에 평문으로(참조 없는
  // 정의는 마크다운이 그리지 않는다). 짝이 하나도 없으면 전처럼 쪽 표지 + 평문 묶음. 「표시」 모드는 정의 앞에 (p.N)을 둔다.
  // 짝 못 지은 미주는 제자리(「註」 아래)에 그대로, 짝지은 미주는 그 자리에서 빼서 정의로 옮긴다
  const defOf = (nt) => {
    const pageTag = mode === "mark" && nt.page != null ? `(p.${nt.page}) ` : "";
    // 번호만 있고 글이 다음 문단에 있으면(「4)」 홀로 선 줄) 그 문단을 첫 줄로 올린다 — 빈 정의 줄을 만들지 않는다
    const more = nt.more.map((t) => t.replaceAll(LINE_HEAD, ""));
    const first = nt.text.replaceAll(LINE_HEAD, "").trim() || (more.shift() || "").trim();
    return { kind: "fn", key: nt.key, text: `${pageTag}${first}`, more };
  };
  const noteBlocks = [];
  const defBlocks = [];
  let lastPage = null;
  for (const nt of foot) {
    if (nt.key) {
      defBlocks.push(defOf(nt));
      continue;
    }
    if (nt.page !== lastPage && (mode === "mark" || !report.footnotesLinked)) {
      noteBlocks.push({ kind: "mark", text: `[p.${nt.page}]` });
    }
    lastPage = nt.page;
    noteBlocks.push({ kind: "p", text: `${nt.head}${nt.text}`.trim(), note: true });
    for (const t of nt.more) noteBlocks.push({ kind: "p", text: t, note: true });
  }
  for (const nt of end) if (nt.key) defBlocks.push(defOf(nt));
  const dropIdx = new Set(end.filter((nt) => nt.key).flatMap((nt) => nt.idx));
  if (dropIdx.size) {
    const kept = blocks.filter((_, k) => !dropIdx.has(k));
    blocks.length = 0;
    blocks.push(...kept);
  }
  if (noteBlocks.length) blocks.push({ kind: "notesHead" }, ...noteBlocks);
  blocks.push(...defBlocks);

  // ── 제목 수준: 번호 꼴이 처음 나온 차례(최대 ###). 번호 없는 제목(「목차」·「맺음말」 따위)은 # ──
  const order = [];
  for (const bl of blocks) {
    if (bl.kind === "h" && !bl.level && bl.cls !== "none" && bl.cls !== "title" && !order.includes(bl.cls)) order.push(bl.cls);
  }
  // 문서 제목이 있으면 그것이 #이고 장·절은 한 단계씩 내려간다
  const shift = blocks.some((bl) => bl.kind === "h" && bl.cls === "title") ? 1 : 0;
  const out = [];
  for (const bl of blocks) {
    if (bl.kind === "h") {
      const level = bl.level ? bl.level
        : bl.cls === "title" ? 1 : bl.cls === "none" ? 1 + shift : Math.min(3, order.indexOf(bl.cls) + 1) + shift;
      report.headings.push({ level, text: bl.text, page: bl.page });
      out.push(`${"#".repeat(level)} ${bl.text}`);
    } else if (bl.kind === "fn") {
      // 각주 정의 — 다음 문단은 4칸 들여 같은 각주에 붙인다(들인 줄도 마크다운 기호로 읽히지 않게 막는다)
      const more = bl.more.map((t) => `    ${escapeStart(t.replace(/\s+$/, ""))}`);
      out.push([`[^${bl.key}]: ${bl.text.replace(/\s+$/, "")}`, ...more].join("\n\n"));
    } else if (bl.kind === "notesHead") {
      out.push(`${"#".repeat(1 + shift)} ${NOTES_HEAD}`);
    } else if (bl.kind === "p" && bl.quote) {
      report.paragraphs++;
      // 인용 블록: 줄마다 「> 」. 시구는 줄 끝 두 칸(마크다운 강제 개행)으로 줄을 지킨다. 「> 」 뒤 글도 마크다운으로
      // 읽히므로 줄 머리는 escapeStart로 막는다 — plainOf가 「> 」와 \ 를 함께 걷는다
      const ls = bl.text.split("\n").map((t) => `> ${escapeStart(t.replace(/\s+$/, ""))}`);
      out.push(ls.join("  \n"));
    } else if (bl.kind === "p") {
      if (!bl.note) report.paragraphs++;
      // 문단 끝 공백은 걷는다 — 두 칸 이상이면 마크다운 강제 개행이 됐다(한자가 빠진 줄에 남은 공백, 권오돈 1960 — 쓸기 G10)
      out.push(escapeStart(bl.text.replace(/\s+$/, "")));
    } else out.push(bl.text);
  }
  report.joins = { ...joiner.counts };
  return { markdown: `${out.join("\n\n")}\n`, report };
}

/**
 * 규칙 결과 보고를 화면 알림 한두 줄로. 입력: report, 쪽 번호 처리 mode.
 * 출력: { head(먼저 보일 알림 — 없으면 ""), body(머리말·쪽 번호·제목·문단 수), text(head + body), warn }
 * 잇지 못한 쪽·글 길이로 판정한 쪽 알림을 **맨 앞**에 둔다 — 알림 칸은 두 줄까지만 보여(.run-status line-clamp)
 * 문장 끝에 붙이면 잘려 보이지 않았다(2026-12-01 사용자 보고). 잇지 못한 쪽이 있으면 경고 꼴(warn).
 */
export function summarizeReport(rep, mode) {
  const pn = { remove: "지웠습니다", mark: "[p.N] 표지로 바꿨습니다", keep: "그대로 두었습니다" }[mode];
  const head = [];
  // 판정하지 못한 쪽은 조용히 두지 않는다(보장 ②): 쪽 번호와 「AI로 다듬기」 권유를 알림 맨 앞에 둔다
  if (rep.sparse && rep.sparse.length) {
    head.push(`글이 거의 빈 줄이 많은 쪽: ${rep.sparse.map((s) => `p.${s.page}`).join(", ")} — 한자가 섞인 글이면 한자를 읽는 판독 카드로 ` +
      "다시 읽거나 「AI로 다듬기」로 다듬어 보세요.");
  }
  if (rep.keptBreaks && rep.keptBreaks.length) {
    head.push(`줄을 잇지 못하고 줄바꿈을 그대로 둔 쪽: ${rep.keptBreaks.map((k) => `p.${k.page}(${k.reason})`).join(", ")} — ` +
      "「AI로 다듬기」로 문단을 이어 보세요.");
  }
  if (rep.textOnly && rep.textOnly.length) {
    head.push(`줄 상자 없이 글 길이로 문단을 나눈 쪽: ${rep.textOnly.map((k) => `p.${k.page}`).join(", ")} — 문단 경계를 확인해 주세요.`);
  }
  // 각주를 일부만 본문과 짝지었으면 알린다 — 짝 못 지은 각주는 「각주」 묶음에 평문으로 남는다
  if (rep.footnotesLinked && rep.footnotesLinked < rep.footnotes) {
    head.push(`각주 ${rep.footnotes}개 중 ${rep.footnotesLinked}개만 본문과 짝지음 — 나머지는 「각주」 아래 평문으로 두었습니다.`);
  }
  const body = [
    `머리말·꼬리말 ${rep.headers.length}줄을 지웠고 쪽 번호 ${rep.pageNumbers.length}개를 ${pn}.`,
    `제목 ${rep.headings.length}개, 문단 ${rep.paragraphs}개.`,
  ];
  if (rep.footnotesLinked) body.push(`각주 ${rep.footnotesLinked}개를 마크다운 각주로 이었습니다.`);
  return {
    head: head.join(" "),
    body: body.join(" "),
    text: [...head, ...body].join(" "),
    warn: !!((rep.keptBreaks && rep.keptBreaks.length) || (rep.sparse && rep.sparse.length)),
  };
}

// ── 「AI로 다듬기」에 쓰는 순수 도우미 ──

/** 마크다운을 문단 경계에서 maxChars 안쪽 조각들로 나눈다(한 문단이 더 길면 그 문단만 한 조각). */
export function splitForPolish(md, maxChars = 4000) {
  const paras = String(md || "").replace(/\n+$/, "").split("\n\n");
  const chunks = [];
  let cur = "";
  for (const p of paras) {
    const next = cur ? `${cur}\n\n${p}` : p;
    if (cur && Array.from(next).length > maxChars) {
      chunks.push(cur);
      cur = p;
    } else cur = next;
  }
  if (cur) chunks.push(cur);
  return chunks;
}

/**
 * 두 글자열이 몇 자 다른가(넣기·빼기 수, Myers 차분). cap을 넘으면 cap을 돌려준다(긴 글에서 멈추지 않게).
 * 글자는 코드포인트로 센다.
 */
export function charDiffCount(a, b, cap = 5000) {
  const A = Array.from(a);
  const B = Array.from(b);
  let s = 0;
  while (s < A.length && s < B.length && A[s] === B[s]) s++;
  let ea = A.length;
  let eb = B.length;
  while (ea > s && eb > s && A[ea - 1] === B[eb - 1]) {
    ea--;
    eb--;
  }
  const x = A.slice(s, ea);
  const y = B.slice(s, eb);
  const n = x.length;
  const m = y.length;
  if (!n || !m) return Math.min(cap, n + m);
  const max = Math.min(cap, n + m);
  const off = max + 1;
  const v = new Int32Array(2 * max + 3);
  for (let d = 0; d <= max; d++) {
    for (let k = -d; k <= d; k += 2) {
      let i = k === -d || (k !== d && v[off + k - 1] < v[off + k + 1]) ? v[off + k + 1] : v[off + k - 1] + 1;
      let j = i - k;
      while (i < n && j < m && x[i] === y[j]) {
        i++;
        j++;
      }
      v[off + k] = i;
      if (i >= n && j >= m) return d;
    }
  }
  return cap;
}

/** 규칙 결과와 AI 결과를 글자열(plainOf)로 견준다. 출력: { same, diff(다른 글자 수) } */
export function compareMarkdown(ruleMd, aiMd) {
  const a = plainOf(ruleMd);
  const b = plainOf(aiMd);
  if (a === b) return { same: true, diff: 0 };
  return { same: false, diff: charDiffCount(a, b) };
}
