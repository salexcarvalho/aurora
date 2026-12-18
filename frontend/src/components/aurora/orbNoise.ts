/**
 * Simplex noise 3D em JS puro (Stefan Gustavson, domínio público) para o renderer
 * Canvas 2D. Mesmo papel e mesma faixa (~[-1, 1]) do `snoise` do GLSL em shaders.ts.
 * Sem alocação por chamada: roda milhares de vezes por frame.
 */

const F3 = 1 / 3;
const G3 = 1 / 6;

const GRAD3 = new Int8Array([
  1, 1, 0, -1, 1, 0, 1, -1, 0, -1, -1, 0, 1, 0, 1, -1, 0, 1, 1, 0, -1, -1, 0, -1, 0, 1, 1, 0, -1, 1,
  0, 1, -1, 0, -1, -1,
]);

/** Tabela de permutação determinística (LCG semeado) — mesmo ruído em toda sessão. */
const PERM = new Uint8Array(512);
const PERM12 = new Uint8Array(512);
(() => {
  const p = new Uint8Array(256);
  for (let i = 0; i < 256; i += 1) p[i] = i;
  let seed = 0x2f6e2b1;
  for (let i = 255; i > 0; i -= 1) {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    const j = seed % (i + 1);
    const tmp = p[i];
    p[i] = p[j];
    p[j] = tmp;
  }
  for (let i = 0; i < 512; i += 1) {
    PERM[i] = p[i & 255];
    PERM12[i] = PERM[i] % 12;
  }
})();

function corner(gi: number, x: number, y: number, z: number) {
  const t = 0.6 - x * x - y * y - z * z;
  if (t < 0) return 0;
  const g = gi * 3;
  const t2 = t * t;
  return t2 * t2 * (GRAD3[g] * x + GRAD3[g + 1] * y + GRAD3[g + 2] * z);
}

export function snoise3(xin: number, yin: number, zin: number): number {
  const s = (xin + yin + zin) * F3;
  const i = Math.floor(xin + s);
  const j = Math.floor(yin + s);
  const k = Math.floor(zin + s);
  const t = (i + j + k) * G3;
  const x0 = xin - (i - t);
  const y0 = yin - (j - t);
  const z0 = zin - (k - t);

  let i1 = 0;
  let j1 = 0;
  let k1 = 0;
  let i2 = 0;
  let j2 = 0;
  let k2 = 0;
  if (x0 >= y0) {
    if (y0 >= z0) {
      i1 = 1;
      i2 = 1;
      j2 = 1;
    } else if (x0 >= z0) {
      i1 = 1;
      i2 = 1;
      k2 = 1;
    } else {
      k1 = 1;
      i2 = 1;
      k2 = 1;
    }
  } else if (y0 < z0) {
    k1 = 1;
    j2 = 1;
    k2 = 1;
  } else if (x0 < z0) {
    j1 = 1;
    j2 = 1;
    k2 = 1;
  } else {
    j1 = 1;
    i2 = 1;
    j2 = 1;
  }

  const ii = i & 255;
  const jj = j & 255;
  const kk = k & 255;
  const g0 = PERM12[ii + PERM[jj + PERM[kk]]];
  const g1 = PERM12[ii + i1 + PERM[jj + j1 + PERM[kk + k1]]];
  const g2 = PERM12[ii + i2 + PERM[jj + j2 + PERM[kk + k2]]];
  const g3 = PERM12[ii + 1 + PERM[jj + 1 + PERM[kk + 1]]];

  const n0 = corner(g0, x0, y0, z0);
  const n1 = corner(g1, x0 - i1 + G3, y0 - j1 + G3, z0 - k1 + G3);
  const n2 = corner(g2, x0 - i2 + 2 * G3, y0 - j2 + 2 * G3, z0 - k2 + 2 * G3);
  const n3 = corner(g3, x0 - 1 + 3 * G3, y0 - 1 + 3 * G3, z0 - 1 + 3 * G3);
  return 32 * (n0 + n1 + n2 + n3);
}
