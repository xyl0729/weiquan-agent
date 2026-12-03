// QR Code Model 2, Byte mode, versions 1–10, correction level L (ISO/IEC 18004).
export interface QrSvg {
  size: number;
  quietZone: number;
  viewBox: string;
  path: string;
}

// Data codewords per RS block, error correction codewords per block, alignment centers.
const layouts = [
  [[19], 7, []],
  [[34], 10, [6, 18]],
  [[55], 15, [6, 22]],
  [[80], 20, [6, 26]],
  [[108], 26, [6, 30]],
  [[68, 68], 18, [6, 34]],
  [[78, 78], 20, [6, 22, 38]],
  [[97, 97], 24, [6, 24, 42]],
  [[116, 116], 30, [6, 26, 46]],
  [[68, 68, 69, 69], 18, [6, 28, 50]],
] as const;

function multiplyGF(a: number, b: number): number {
  let product = 0;
  while (b) {
    if (b & 1) product ^= a;
    a <<= 1;
    if (a & 256) a ^= 0x11d;
    b >>>= 1;
  }
  return product;
}

function interleave(data: number[], blockLengths: readonly number[], eccCount: number): number[] {
  let generator = [1];
  let root = 1;
  for (let i = 0; i < eccCount; i++) {
    const next = Array<number>(generator.length + 1).fill(0);
    generator.forEach((coefficient, j) => {
      next[j] = next[j]! ^ coefficient;
      next[j + 1] = next[j + 1]! ^ multiplyGF(coefficient, root);
    });
    generator = next;
    root = multiplyGF(root, 2);
  }

  let offset = 0;
  const blocks = blockLengths.map(length => {
    const block = data.slice(offset, offset + length);
    offset += length;
    const remainder = block.concat(Array<number>(eccCount).fill(0));
    for (let i = 0; i < length; i++) {
      const factor = remainder[i]!;
      generator.forEach((coefficient, j) => {
        remainder[i + j] = remainder[i + j]! ^ multiplyGF(coefficient, factor);
      });
    }
    return { block, ecc: remainder.slice(length) };
  });

  const codewords: number[] = [];
  for (let i = 0; i < Math.max(...blockLengths); i++) {
    for (const { block } of blocks) if (i < block.length) codewords.push(block[i]!);
  }
  for (let i = 0; i < eccCount; i++) {
    for (const { ecc } of blocks) codewords.push(ecc[i]!);
  }
  return codewords;
}

function encodeData(text: string) {
  const bytes = new TextEncoder().encode(text);
  const needsEci = bytes.some(byte => byte > 127);
  const index = layouts.findIndex(([blocks], i) =>
    bytes.length * 8 + (needsEci ? 12 : 0) + 4 + (i < 9 ? 8 : 16) <= blocks.reduce<number>((a, b) => a + b, 0) * 8,
  );
  if (index < 0) throw new RangeError('QR payload exceeds version 10-L capacity');
  const [blocks, eccCount, centers] = layouts[index]!;
  const capacity = blocks.reduce<number>((a, b) => a + b, 0);
  const bits: number[] = [];
  function append(value: number, width: number) {
    for (let bit = width - 1; bit >= 0; bit--) bits.push((value >>> bit) & 1);
  }
  if (needsEci) {
    append(7, 4); // ECI mode
    append(26, 8); // UTF-8
  }
  append(4, 4); // Byte mode
  append(bytes.length, index < 9 ? 8 : 16);
  bytes.forEach(byte => append(byte, 8));
  append(0, Math.min(4, capacity * 8 - bits.length));
  append(0, (8 - bits.length % 8) % 8);
  const data: number[] = [];
  for (let i = 0; i < bits.length; i += 8) {
    data.push(bits.slice(i, i + 8).reduce((byte, bit) => (byte << 1) | bit, 0));
  }
  for (let pad = 0; data.length < capacity; pad++) data.push(pad % 2 === 0 ? 0xec : 0x11);
  return { version: index + 1, centers, codewords: interleave(data, blocks, eccCount) };
}

const masks = [
  (x: number, y: number) => (x + y) % 2 === 0,
  (_x: number, y: number) => y % 2 === 0,
  (x: number, _y: number) => x % 3 === 0,
  (x: number, y: number) => (x + y) % 3 === 0,
  (x: number, y: number) => (Math.floor(y / 2) + Math.floor(x / 3)) % 2 === 0,
  (x: number, y: number) => (x * y) % 2 + (x * y) % 3 === 0,
  (x: number, y: number) => ((x * y) % 2 + (x * y) % 3) % 2 === 0,
  (x: number, y: number) => ((x + y) % 2 + (x * y) % 3) % 2 === 0,
];

function bch(value: number, degree: number, generator: number): number {
  const shifted = value << degree;
  let remainder = shifted;
  for (let bit = 31 - Math.clz32(shifted); bit >= degree; bit--) {
    if ((remainder >>> bit) & 1) remainder ^= generator << (bit - degree);
  }
  return shifted | remainder;
}

function maskPenalty(matrix: boolean[][]): number {
  const size = matrix.length;
  let score = 0;
  let dark = 0;
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const module = matrix[y]![x];
      dark += Number(module);
      if (x > 0 && y > 0 && module === matrix[y - 1]![x] &&
          module === matrix[y]![x - 1] && module === matrix[y - 1]![x - 1]) score += 3;
    }
  }
  for (const line of [...matrix, ...matrix[0]!.map((_, x) => matrix.map(row => row[x]!))]) {
    let run = 0;
    let window = 0;
    line.forEach((module, i) => {
      run = module === line[i - 1] ? run + 1 : 1;
      if (run >= 5) score += run === 5 ? 3 : 1;
      window = ((window << 1) | Number(module)) & 0x7ff;
      if (i >= 10 && (window === 0b00001011101 || window === 0b10111010000)) score += 40;
    });
  }
  return score + Math.floor(Math.abs(dark * 20 - size * size * 10) / (size * size)) * 10;
}

export function createQrSvg(text: string): QrSvg {
  const { version, centers, codewords } = encodeData(text);
  const size = 17 + 4 * version;
  const fixed = Array.from({ length: size }, () => Array<boolean | null>(size).fill(null));
  const bit = (value: number, i: number) => ((value >>> i) & 1) === 1;
  function squares(cx: number, cy: number, radius: number, dark: (distance: number) => boolean) {
    for (let y = Math.max(0, cy - radius); y <= Math.min(size - 1, cy + radius); y++) {
      for (let x = Math.max(0, cx - radius); x <= Math.min(size - 1, cx + radius); x++) {
        fixed[y]![x] = dark(Math.max(Math.abs(cx - x), Math.abs(cy - y)));
      }
    }
  }

  for (let i = 8; i < size - 8; i++) fixed[6]![i] = fixed[i]![6] = i % 2 === 0;
  for (const [x, y] of [[3, 3], [size - 4, 3], [3, size - 4]] as const) {
    squares(x, y, 4, distance => distance !== 2 && distance !== 4);
  }
  const last = size - 7;
  for (const y of centers) {
    for (const x of centers) {
      if ((x === 6 && (y === 6 || y === last)) || (x === last && y === 6)) continue;
      squares(x, y, 2, distance => distance !== 1);
    }
  }
  if (version >= 7) {
    const info = bch(version, 12, 0x1f25);
    for (let i = 0; i < 18; i++) {
      const a = size - 11 + i % 3, b = Math.floor(i / 3);
      fixed[a]![b] = fixed[b]![a] = bit(info, i);
    }
  }
  function writeFormat(mask: number) {
    const format = bch(8 | mask, 10, 0x537) ^ 0x5412;
    for (let i = 0; i < 6; i++) fixed[i]![8] = bit(format, i);
    fixed[7]![8] = bit(format, 6);
    fixed[8]![8] = bit(format, 7);
    fixed[8]![7] = bit(format, 8);
    for (let i = 9; i < 15; i++) fixed[8]![14 - i] = bit(format, i);
    for (let i = 0; i < 8; i++) fixed[8]![size - 1 - i] = bit(format, i);
    for (let i = 8; i < 15; i++) fixed[size - 15 + i]![8] = bit(format, i);
    fixed[size - 8]![8] = true;
  }
  writeFormat(0);

  const data = Array.from({ length: size }, () => Array<boolean>(size).fill(false));
  let index = 0;
  let upward = true;
  for (let right = size - 1; right >= 1; right -= 2) {
    if (right === 6) right--;
    for (let row = 0; row < size; row++) {
      const y = upward ? size - 1 - row : row;
      for (const x of [right, right - 1]) {
        if (fixed[y]![x] !== null) continue;
        if (index < codewords.length * 8) data[y]![x] = bit(codewords[index >>> 3]!, 7 - (index & 7));
        index++;
      }
    }
    upward = !upward;
  }

  let best: boolean[][] = [];
  let bestPenalty = Infinity;
  masks.forEach((mask, i) => {
    writeFormat(i);
    const matrix = fixed.map((row, y) => row.map((module, x) => module ?? (data[y]![x] !== mask(x, y))));
    const penalty = maskPenalty(matrix);
    if (penalty < bestPenalty) {
      best = matrix;
      bestPenalty = penalty;
    }
  });

  const quietZone = 4;
  const extent = size + 2 * quietZone;
  const segments: string[] = [];
  best.forEach((row, y) => {
    for (let x = 0; x < size;) {
      if (!row[x]) {
        x++;
        continue;
      }
      const start = x;
      while (row[x]) x++;
      const width = x - start;
      segments.push(`M${start + quietZone},${y + quietZone}h${width}v1h-${width}z`);
    }
  });
  return { size, quietZone, viewBox: `0 0 ${extent} ${extent}`, path: segments.join('') };
}
