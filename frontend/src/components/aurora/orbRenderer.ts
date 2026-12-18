/**
 * Renderer three.js do núcleo AURORA (porte do protótipo 001 · Esfera holográfica).
 *
 * Este módulo é carregado SOMENTE via `import()` dinâmico pelo AuroraOrb, de modo
 * que o three.js vira um chunk separado e não pesa o bundle inicial.
 *
 * Uma instância = um WebGLRenderer + um canvas, anexado ao `host` informado. O
 * ciclo de vida (resize, pausa por visibilidade/viewport, reduced-motion) é
 * controlado de fora pelo componente React; aqui só há start/stop/render/dispose.
 */
import {
  AddEquation,
  BufferAttribute,
  BufferGeometry,
  CanvasTexture,
  CustomBlending,
  Group,
  IcosahedronGeometry,
  Line,
  LineBasicMaterial,
  LineDashedMaterial,
  LineSegments,
  Mesh,
  OneFactor,
  PerspectiveCamera,
  Points,
  Scene,
  ShaderMaterial,
  SphereGeometry,
  Sprite,
  SpriteMaterial,
  SRGBColorSpace,
  SrcAlphaFactor,
  Vector3,
  WebGLRenderer,
  WireframeGeometry,
  type Material,
  type Object3D,
} from "three";
import { mergeVertices } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import {
  CORE_FRAGMENT,
  CORE_VERTEX,
  POINTS_FRAGMENT,
  POINTS_VERTEX,
  WIRE_FRAGMENT,
  WIRE_VERTEX,
} from "./shaders";
import {
  ORB_BANDS,
  ORB_PARAMS,
  ORB_RINGS,
  ORB_VIEW,
  OrbSignal,
  cloneParams,
  easeParams,
  staticOrbLevel,
  type AuroraOrbState,
  type RGB,
} from "./orbModel";

export type OrbInput = {
  state: AuroraOrbState;
  /** Nível 0..1 do áudio real. Ausente → sinal simulado por estado. */
  level?: number;
  bands?: ArrayLike<number> | null;
};

export type OrbRendererOptions = {
  host: HTMLElement;
  getInput: () => OrbInput;
  /** Aceita GPU de software (override manual 'webgl'); padrão: falha se houver ressalva de desempenho. */
  allowSoftware?: boolean;
  onContextLost?: () => void;
  onContextRestored?: () => void;
};

export type OrbRenderer = {
  readonly canvas: HTMLCanvasElement;
  resize(width: number, height: number): void;
  start(): void;
  stop(): void;
  /** Desenha um frame estático com os parâmetros-alvo do estado (reduced-motion). */
  renderStatic(): void;
  dispose(): void;
};

const FOV = ORB_VIEW.fov;
const FIT_RADIUS = ORB_VIEW.fitRadius;
const REF_ORB_RADIUS_PX = ORB_VIEW.refOrbRadiusPx;
const REF_POINT_PX = ORB_VIEW.refPointPx;
const MAX_DPR = ORB_VIEW.maxDpr;
const N_TICKS = ORB_VIEW.ticks;

/**
 * Aditivo com alpha coerente com cor premultiplicada. O canvas é premultiplicado
 * (`premultipliedAlpha: true`) e o compositor de GPU do Chrome descarta pixels com
 * cor e alpha 0 — por isso o alpha do framebuffer precisa ACUMULAR junto com a cor
 * (src.a e dst.a somam). Cada fragmento escreve cor*a e alpha a, com cor ≤ 1, então
 * cor ≤ alpha vale em qualquer soma e o fundo continua transparente fora do brilho
 * (nenhum fragmento escreve alpha onde não há luz; o núcleo usa alpha = max(cor)).
 */
export const ADD = {
  blending: CustomBlending,
  blendEquation: AddEquation,
  blendSrc: SrcAlphaFactor,
  blendDst: OneFactor,
  blendSrcAlpha: OneFactor,
  blendDstAlpha: OneFactor,
  transparent: true,
  depthWrite: false,
} as const;

function glowTexture() {
  const c = document.createElement("canvas");
  c.width = c.height = 256;
  const g = c.getContext("2d");
  if (g) {
    const gr = g.createRadialGradient(128, 128, 0, 128, 128, 128);
    gr.addColorStop(0, "rgba(255,255,255,1)");
    gr.addColorStop(0.18, "rgba(255,255,255,0.55)");
    gr.addColorStop(0.45, "rgba(255,255,255,0.12)");
    gr.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = gr;
    g.fillRect(0, 0, 256, 256);
  }
  const t = new CanvasTexture(c);
  t.colorSpace = SRGBColorSpace;
  return t;
}

function circle(r: number, n = 256) {
  const pts: Vector3[] = [];
  for (let i = 0; i <= n; i += 1) {
    const t = (i / n) * Math.PI * 2;
    pts.push(new Vector3(Math.cos(t) * r, 0, Math.sin(t) * r));
  }
  return new BufferGeometry().setFromPoints(pts);
}

type ColorMaterial = Material & {
  color: { setRGB(r: number, g: number, b: number, cs?: string): unknown };
};
const setCol = (m: ColorMaterial, c: RGB | number[], k = 1) =>
  m.color.setRGB(c[0] * k, c[1] * k, c[2] * k, SRGBColorSpace);

export function createOrbRenderer(opts: OrbRendererOptions): OrbRenderer {
  const { host, getInput } = opts;

  const renderer = new WebGLRenderer({
    antialias: true,
    alpha: true,
    premultipliedAlpha: true,
    powerPreference: "low-power",
    // Sem GPU real (SwiftShader/llvmpipe) o contexto falha em vez de rodar em software.
    failIfMajorPerformanceCaveat: !opts.allowSoftware,
  });
  renderer.setClearColor(0x000000, 0);
  const canvas = renderer.domElement;
  canvas.style.display = "block";
  canvas.style.width = "100%";
  canvas.style.height = "100%";
  canvas.setAttribute("aria-hidden", "true");
  canvas.dataset.auroraOrbCanvas = "";
  host.appendChild(canvas);

  const scene = new Scene();
  const camera = new PerspectiveCamera(FOV, 1, 0.1, 100);

  // ---------- Uniforms ----------
  const U = {
    uT: { value: 0 },
    uLevel: { value: 0 },
    uAmp: { value: 0 },
    uFreq: { value: 1 },
    uMorph: { value: 0 },
    uSwirl: { value: 0 },
    uRipple: { value: 0 },
    uPulse: { value: 0 },
    uBreath: { value: 0 },
    uBands: { value: new Array<number>(16).fill(0) },
    uA: { value: new Vector3() },
    uB: { value: new Vector3() },
    uC: { value: new Vector3() },
    uPR: { value: 1 },
    uSize: { value: 2.6 },
    uMinPoint: { value: 1 },
    uGain: { value: 1 },
  };
  const wireGain = { value: 1 };

  const orb = new Group();
  scene.add(orb);

  // Pontos: icosfera detail 30 → ~9,6 mil vértices únicos após mergeVertices.
  const pgBase = new IcosahedronGeometry(1, 30);
  pgBase.deleteAttribute("normal");
  pgBase.deleteAttribute("uv");
  const pg = mergeVertices(pgBase);
  pgBase.dispose();
  const points = new Points(
    pg,
    new ShaderMaterial({
      uniforms: U,
      ...ADD,
      vertexShader: POINTS_VERTEX,
      fragmentShader: POINTS_FRAGMENT,
    })
  );
  orb.add(points);

  // Malha wireframe (subdivisão menor, mesma deformação).
  const wgBase = new IcosahedronGeometry(1, 12);
  wgBase.deleteAttribute("normal");
  wgBase.deleteAttribute("uv");
  const wgMerged = mergeVertices(wgBase);
  wgBase.dispose();
  const wire = new LineSegments(
    new WireframeGeometry(wgMerged),
    new ShaderMaterial({
      uniforms: { ...U, uGain: wireGain },
      ...ADD,
      vertexShader: WIRE_VERTEX,
      fragmentShader: WIRE_FRAGMENT,
    })
  );
  wgMerged.dispose();
  orb.add(wire);

  // Núcleo: esfera fresnel + sprites aditivos.
  const coreU = { uA: U.uA, uC: U.uC, uInt: { value: 1 } };
  const core = new Mesh(
    new SphereGeometry(0.42, 48, 48),
    new ShaderMaterial({
      uniforms: coreU,
      ...ADD,
      vertexShader: CORE_VERTEX,
      fragmentShader: CORE_FRAGMENT,
    })
  );
  scene.add(core);

  const glow = glowTexture();
  const mkSprite = (opacity: number) =>
    new Sprite(new SpriteMaterial({ map: glow, ...ADD, opacity }));
  const coreGlow = mkSprite(0.9);
  scene.add(coreGlow);
  const halo = mkSprite(0.22);
  scene.add(halo);

  // Anéis orbitais inclinados (um tracejado) com satélites.
  type Ring = {
    spin: Group;
    mat: LineBasicMaterial | LineDashedMaterial;
    speed: number;
    sat: Sprite | null;
    dashed: boolean;
  };
  const rings: Ring[] = [];
  const addRing = (
    r: number,
    tiltX: number,
    tiltZ: number,
    dashed: boolean,
    speed: number,
    withSat: boolean
  ) => {
    const grp = new Group();
    grp.rotation.set(tiltX, 0, tiltZ);
    const mat = dashed
      ? new LineDashedMaterial({ dashSize: 0.05, gapSize: 0.06, ...ADD })
      : new LineBasicMaterial({ ...ADD });
    const line = new Line(circle(r), mat);
    if (dashed) line.computeLineDistances();
    const spin = new Group();
    spin.add(line);
    grp.add(spin);
    let sat: Sprite | null = null;
    if (withSat) {
      sat = mkSprite(1);
      sat.scale.setScalar(0.16);
      sat.position.set(r, 0, 0);
      spin.add(sat);
    }
    scene.add(grp);
    rings.push({ spin, mat, speed, sat, dashed });
  };
  for (const spec of ORB_RINGS)
    addRing(spec.radius, spec.tiltX, spec.tiltZ, spec.dashed, spec.speed, spec.satellite);

  // Ticks HUD no plano da tela — equalizador radial.
  const tickPos = new Float32Array(N_TICKS * 6);
  const tickGeo = new BufferGeometry();
  tickGeo.setAttribute("position", new BufferAttribute(tickPos, 3));
  const tickMat = new LineBasicMaterial({ ...ADD });
  scene.add(new LineSegments(tickGeo, tickMat));

  // ---------- Estado de animação ----------
  const signal = new OrbSignal();
  const cur = cloneParams(ORB_PARAMS[getInput().state]);
  let simT = 0;
  let raf = 0;
  let running = false;
  let disposed = false;
  let last = 0;
  let width = 0;
  let height = 0;

  const resize = (w: number, h: number) => {
    if (disposed || w <= 0 || h <= 0) return;
    width = w;
    height = h;
    const pr = Math.min(MAX_DPR, window.devicePixelRatio || 1);
    renderer.setPixelRatio(pr);
    renderer.setSize(w, h, false);
    const aspect = w / h;
    camera.aspect = aspect;
    const visH = aspect >= 1 ? FIT_RADIUS * 2 : (FIT_RADIUS * 2) / aspect;
    const dist = visH / 2 / Math.tan((FOV * Math.PI) / 360);
    camera.position.set(0, 0, dist);
    camera.updateProjectionMatrix();
    U.uPR.value = pr;

    // Mantém a densidade visual do protótipo: o ponto escala com o raio do orbe
    // na tela; abaixo de 1 px o ponto é travado e o alpha compensa a cobertura.
    const orbPx = h / visH;
    const desired = REF_POINT_PX * (orbPx / REF_ORB_RADIUS_PX);
    const minPx = 1 / pr + 0.35;
    U.uSize.value = (desired * dist) / 6;
    U.uMinPoint.value = minPx;
    const actual = Math.max(desired, minPx);
    U.uGain.value = Math.min(1, (desired / actual) ** 2 * 1.15);
    // Linhas têm 1 px de device: cobertura relativa cai com o raio em px de device.
    wireGain.value = Math.min(1, Math.max(0.35, (orbPx * pr) / REF_ORB_RADIUS_PX));
  };

  const draw = (now: number, dt: number, staticFrame: boolean) => {
    const input = getInput();
    const target = ORB_PARAMS[input.state];
    const tt = now / 1000;
    let level: number;
    if (staticFrame) {
      Object.assign(cur, cloneParams(target));
      level = staticOrbLevel(input.state);
      signal.level = level;
      for (let i = 0; i < ORB_BANDS; i += 1)
        signal.bands[i] = level * (0.6 + 0.4 * Math.sin(1.7 * i));
    } else {
      level = signal.tick(tt, input.state, input.level === undefined ? undefined : input);
      easeParams(cur, target, dt);
    }
    simT += dt * (1 + level * 0.7);
    const T = staticFrame ? 2.4 : simT;
    const bands = signal.bands;

    U.uT.value = T;
    U.uLevel.value = level;
    U.uAmp.value = cur.amp;
    U.uFreq.value = cur.freq;
    U.uMorph.value = cur.morph;
    U.uSwirl.value = cur.swirl;
    U.uRipple.value = cur.ripple;
    U.uPulse.value = cur.pulse;
    U.uBreath.value = cur.breath;
    for (let i = 0; i < 16; i += 1) U.uBands.value[i] = (bands[i * 2] + bands[i * 2 + 1]) * 0.5;
    U.uA.value.set(cur.a[0], cur.a[1], cur.a[2]);
    U.uB.value.set(cur.b[0], cur.b[1], cur.b[2]);
    U.uC.value.set(cur.c[0], cur.c[1], cur.c[2]);

    if (staticFrame) orb.rotation.y = 0.6;
    else orb.rotation.y += dt * cur.spin * (1 + level);
    orb.rotation.x = 0.32 + Math.sin(tt * 0.21) * 0.08 + cur.swirl * Math.sin(tt * 0.9) * 0.25;
    orb.rotation.z = cur.swirl * Math.sin(tt * 0.6) * 0.15;

    coreU.uInt.value = cur.core * (0.6 + level * 1.2);
    core.scale.setScalar(1 + level * 0.25 + Math.sin(tt * 1.4) * 0.02);
    setCol(coreGlow.material, cur.a);
    coreGlow.scale.setScalar((1.5 + level * 1.4) * cur.core);
    coreGlow.material.opacity = 0.55 + level * 0.45;
    setCol(halo.material, cur.b);
    halo.scale.setScalar(4.4 + level * 0.8);
    halo.material.opacity = 0.16 + level * 0.25;

    for (const r of rings) {
      if (staticFrame) r.spin.rotation.y = r.speed * 4;
      else r.spin.rotation.y += dt * r.speed * (0.5 + cur.ring * 1.2 + level);
      setCol(r.mat, r.dashed ? cur.c : cur.a);
      r.mat.opacity = cur.ring * (r.dashed ? 0.4 : 0.5);
      if (r.sat) {
        setCol(r.sat.material, cur.a);
        r.sat.material.opacity = 0.5 + cur.ring * 0.5;
      }
    }

    const r0 = ORB_VIEW.tickRadius;
    const rot = tt * 0.04 + cur.swirl * tt * 0.2;
    for (let i = 0; i < N_TICKS; i += 1) {
      const a = (i / N_TICKS) * Math.PI * 2 + rot;
      const band = bands[Math.min(31, Math.floor(Math.abs((i / N_TICKS) * 2 - 1) * 31))];
      const len =
        (i % 10 === 0 ? 0.05 : 0.02) + band * 0.3 * (0.3 + cur.pulse * 0.7 + cur.ripple * 0.5);
      const c = Math.cos(a);
      const s = Math.sin(a);
      const o = i * 6;
      tickPos[o] = c * r0;
      tickPos[o + 1] = s * r0;
      tickPos[o + 2] = 0;
      tickPos[o + 3] = c * (r0 + len);
      tickPos[o + 4] = s * (r0 + len);
      tickPos[o + 5] = 0;
    }
    tickGeo.attributes.position.needsUpdate = true;
    setCol(tickMat, cur.a);
    tickMat.opacity = cur.ring * (0.35 + level * 0.5);

    renderer.render(scene, camera);
  };

  const frame = (now: number) => {
    if (!running || disposed) return;
    const dt = Math.min(0.05, Math.max(0, (now - last) / 1000));
    last = now;
    if (width > 0 && height > 0) draw(now, dt, false);
    raf = requestAnimationFrame(frame);
  };

  const start = () => {
    if (running || disposed) return;
    running = true;
    last = performance.now();
    raf = requestAnimationFrame(frame);
  };

  const stop = () => {
    running = false;
    if (raf) cancelAnimationFrame(raf);
    raf = 0;
  };

  const renderStatic = () => {
    if (disposed || width <= 0 || height <= 0) return;
    draw(performance.now(), 0, true);
  };

  const onLost = (event: Event) => {
    event.preventDefault();
    stop();
    opts.onContextLost?.();
  };
  const onRestored = () => opts.onContextRestored?.();
  canvas.addEventListener("webglcontextlost", onLost);
  canvas.addEventListener("webglcontextrestored", onRestored);

  const dispose = () => {
    if (disposed) return;
    stop();
    disposed = true;
    canvas.removeEventListener("webglcontextlost", onLost);
    canvas.removeEventListener("webglcontextrestored", onRestored);
    const materials = new Set<Material>();
    scene.traverse((obj: Object3D) => {
      const o = obj as Object3D & {
        geometry?: BufferGeometry;
        material?: Material | Material[];
      };
      o.geometry?.dispose();
      if (Array.isArray(o.material)) o.material.forEach((m) => materials.add(m));
      else if (o.material) materials.add(o.material);
    });
    materials.forEach((m) => m.dispose());
    glow.dispose();
    scene.clear();
    renderer.renderLists.dispose();
    renderer.dispose();
    renderer.forceContextLoss();
    canvas.remove();
  };

  return { canvas, resize, start, stop, renderStatic, dispose };
}
