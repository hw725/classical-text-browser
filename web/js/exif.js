/**
 * 휴대폰 사진의 EXIF 방향. DOM을 모른다 — node 시험에서 그대로 돈다.
 *
 * 왜 필요한가: 휴대폰은 사진을 돌려 저장하지 않고 《이렇게 돌려 보라》는 표지(EXIF Orientation)만 붙인다.
 * 표지를 무시하면 옆으로 누운 쪽을 읽게 되고 줄 상자도 어긋난다. 브라우저는 대개 그림을 풀 때 표지대로 돌려 주지만
 * (createImageBitmap imageOrientation "from-image") 그러지 않는 브라우저도 있어, 크기로 확인해 모자라면 직접 돌린다(app.js).
 */

/**
 * JPEG 바이트에서 EXIF 방향(1~8)을 읽는다. 없거나 읽지 못하면 1(돌리지 않음).
 * 입력: Uint8Array(파일 앞부분 — APP1은 머리 가까이에 있다).
 */
export function jpegOrientation(bytes) {
  const b = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  if (b.length < 4 || b[0] !== 0xff || b[1] !== 0xd8) return 1;
  const dv = new DataView(b.buffer, b.byteOffset, b.byteLength);
  let i = 2;
  while (i + 4 <= b.length) {
    if (b[i] !== 0xff) return 1;
    const m = b[i + 1];
    if (m === 0xd9 || m === 0xda) return 1; // 그림 자료가 시작되면 더 볼 것이 없다
    const len = dv.getUint16(i + 2);
    if (len < 2) return 1;
    if (m === 0xe1 && i + 4 + len - 2 <= b.length) {
      const o = exifOrientation(b, i + 4, len - 2);
      if (o) return o;
    }
    i += 2 + len;
  }
  return 1;
}

/** APP1 내용(start부터 len바이트)에서 방향을 읽는다. 아니면 0. */
function exifOrientation(b, start, len) {
  // "Exif\0\0"
  if (len < 14 || b[start] !== 0x45 || b[start + 1] !== 0x78 || b[start + 2] !== 0x69 || b[start + 3] !== 0x66) return 0;
  const t = start + 6; // TIFF 머리
  const dv = new DataView(b.buffer, b.byteOffset, b.byteLength);
  const le = b[t] === 0x49 && b[t + 1] === 0x49; // "II" 작은 끝, "MM" 큰 끝
  if (!le && !(b[t] === 0x4d && b[t + 1] === 0x4d)) return 0;
  const end = start + len;
  const u16 = (p) => (p + 2 <= end ? dv.getUint16(p, le) : -1);
  const u32 = (p) => (p + 4 <= end ? dv.getUint32(p, le) : -1);
  if (u16(t + 2) !== 42) return 0;
  const ifd = t + u32(t + 4);
  const n = u16(ifd);
  if (n < 0) return 0;
  for (let k = 0; k < n; k++) {
    const e = ifd + 2 + k * 12;
    if (e + 12 > end) return 0;
    if (u16(e) === 0x0112) {
      const v = u16(e + 8); // SHORT 하나는 값 칸의 앞 2바이트
      return v >= 1 && v <= 8 ? v : 0;
    }
  }
  return 0;
}

/** 방향대로 돌린 뒤의 [가로, 세로]. 5~8은 가로·세로가 바뀐다. */
export function orientedSize(o, w, h) {
  return o >= 5 && o <= 8 ? [h, w] : [w, h];
}

/**
 * 돌리지 않은 그림(w×h)을 방향 o대로 그리기 위한 canvas 변환 행렬 [a, b, c, d, e, f](setTransform 인자).
 * 출처: EXIF 2.3 방향 정의(1 그대로, 2 좌우 뒤집기, 3 180°, 4 상하 뒤집기, 5 전치, 6 시계 90°, 7 반전치, 8 반시계 90°).
 */
export function orientMatrix(o, w, h) {
  switch (o) {
    case 2:
      return [-1, 0, 0, 1, w, 0];
    case 3:
      return [-1, 0, 0, -1, w, h];
    case 4:
      return [1, 0, 0, -1, 0, h];
    case 5:
      return [0, 1, 1, 0, 0, 0];
    case 6:
      return [0, 1, -1, 0, h, 0];
    case 7:
      return [0, -1, -1, 0, h, w];
    case 8:
      return [0, -1, 1, 0, 0, w];
    default:
      return [1, 0, 0, 1, 0, 0];
  }
}

/**
 * 브라우저가 이미 돌려 주었는가. 입력: 방향, 머리에 적힌 원래 크기(rawW·rawH), 풀린 그림 크기(w·h).
 * 출력: true(이미 돌렸다 — 손대지 않는다) | false(직접 돌려야 한다) | null(크기로는 가릴 수 없다 — 3·2·4는 크기가 같다).
 */
export function browserApplied(o, rawW, rawH, w, h) {
  if (!(o >= 5 && o <= 8) || !rawW || !rawH) return null;
  if (w === rawH && h === rawW) return true;
  if (w === rawW && h === rawH) return false;
  return null;
}
