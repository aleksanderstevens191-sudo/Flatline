// Flatline hero: the cover image, built in 3D and driven by the featured live run.
//
// You stand in the aisle of an AI data hall. The measured GPU power of the training job runs
// overhead as a coral trace and flows toward a glass wall: the Flatline layer (controller +
// battery + supercapacitor). On the far side the same moment continues along a transmission
// line to the horizon as what the grid actually sees. With Flatline off the coral swing goes
// straight through; with it on, it leaves the glass calm and green.
// Data: docs/assets/flatline.json, written by scripts/build_site.py from a real run.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { Line2 } from 'three/addons/lines/Line2.js';
import { LineMaterial } from 'three/addons/lines/LineMaterial.js';
import { LineGeometry } from 'three/addons/lines/LineGeometry.js';
import { Reflector } from 'three/addons/objects/Reflector.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

const $ = (id) => document.getElementById(id);
const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const stage = $('stage');
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
const narrow = () => stage.clientWidth < 760;
const LOW = narrow() || (navigator.hardwareConcurrency || 8) <= 4;

function webglOK() {
  try { const c = document.createElement('canvas'); return !!(c.getContext('webgl2') || c.getContext('webgl')); }
  catch { return false; }
}
const D = await fetch('assets/flatline.json').then((r) => r.json());
if (!webglOK()) { document.body.classList.add('no-webgl'); throw new Error('WebGL unavailable'); }

// ---------------- data ----------------
const FS = D.fs, N = D.demand.length, T_END = (N - 1) / FS;
const sample = (arr, t) => {
  const x = Math.max(0, Math.min(N - 1, t * FS)); const i = Math.floor(x), f = x - i;
  return i + 1 < N ? arr[i] * (1 - f) + arr[i + 1] * f : arr[i];
};
const REF = D.training_mean_mw;

// ---------------- renderer ----------------
const renderer = new THREE.WebGLRenderer({ antialias: !LOW, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(devicePixelRatio, LOW ? 1.5 : 2));
renderer.setSize(stage.clientWidth, stage.clientHeight);
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.05;
stage.appendChild(renderer.domElement);

const C = {
  ink: new THREE.Color(css('--ink')), alarm: new THREE.Color(css('--alarm')), ok: new THREE.Color(css('--ok')),
  rack: new THREE.Color(css('--rack')), steel: new THREE.Color(css('--steel')),
};
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x060d16);
scene.fog = new THREE.FogExp2(0x060d16, 0.0095);

const camera = new THREE.PerspectiveCamera(narrow() ? 66 : 56, stage.clientWidth / stage.clientHeight, 0.1, 900);
const CAM_END = narrow() ? new THREE.Vector3(-26, 2.4, 4.2) : new THREE.Vector3(-22, 1.75, 1.6);
const CAM_START = new THREE.Vector3(-40, 1.6, 1.2);
const TARGET = new THREE.Vector3(18, 6.2, 2.0);
camera.position.copy(reduceMotion ? CAM_END : CAM_START);
const controls = new OrbitControls(camera, renderer.domElement);
controls.target.copy(TARGET);
controls.enableDamping = true; controls.enablePan = false;
controls.minDistance = 14; controls.maxDistance = 60;
controls.minPolarAngle = 1.05; controls.maxPolarAngle = 1.62;
controls.enabled = reduceMotion;
controls.update();

scene.add(new THREE.HemisphereLight(0x7fa8d8, 0x05080d, 0.5));
const key = new THREE.DirectionalLight(0x9cc3ff, 0.55); key.position.set(-20, 30, 25); scene.add(key);

// ---------------- helpers ----------------
function canvasTex(w, h, draw, srgb = true) {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  draw(c.getContext('2d'), w, h);
  const t = new THREE.CanvasTexture(c);
  if (srgb) t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}
const rnd = (() => { let s = 7; return () => ((s = (s * 16807) % 2147483647) / 2147483647); })();

// ---------------- the hall ----------------
const HALL_X0 = -64, HALL_X1 = 0;           // hall runs along x; the glass wall is at x = 0
const ROW_Z = -4.2;                          // rack row on the left of the aisle (fronts face +z)

// floor: glossy dark tiles with a faint seam grid
const tileTex = canvasTex(256, 256, (g, w, h) => {
  g.fillStyle = '#0a121c'; g.fillRect(0, 0, w, h);
  g.strokeStyle = 'rgba(110,170,230,.35)'; g.lineWidth = 2; g.strokeRect(1, 1, w - 2, h - 2);
  g.fillStyle = 'rgba(120,180,240,.05)'; for (let i = 0; i < 40; i++) g.fillRect(rnd() * w, rnd() * h, 2, 2);
});
tileTex.wrapS = tileTex.wrapT = THREE.RepeatWrapping; tileTex.repeat.set(120, 60);
if (!LOW) {
  const mirror = new Reflector(new THREE.PlaneGeometry(260, 130), {
    textureWidth: Math.min(1024, stage.clientWidth), textureHeight: Math.min(1024, stage.clientHeight), color: 0x5a6a7c });
  mirror.rotation.x = -Math.PI / 2; mirror.position.set(40, -0.02, 0); scene.add(mirror);
}
const floor = new THREE.Mesh(new THREE.PlaneGeometry(260, 130),
  new THREE.MeshStandardMaterial({ map: tileTex, transparent: !LOW, opacity: LOW ? 1 : 0.82, roughness: 0.35, metalness: 0.5 }));
floor.rotation.x = -Math.PI / 2; floor.position.set(40, 0, 0); scene.add(floor);

// rack front: 2U servers with LED strips, two fan grilles, a label slot; emissive map glows
function rackFaces() {
  const W = 256, H = 512;
  const draw = (glow) => (g) => {
    g.fillStyle = glow ? '#000' : '#0c1520'; g.fillRect(0, 0, W, H);
    if (!glow) { g.strokeStyle = '#2b3f55'; g.lineWidth = 6; g.strokeRect(3, 3, W - 6, H - 6); }
    const fan = (cx, cy) => {
      g.strokeStyle = glow ? '#3f8fe0' : '#26405c'; g.lineWidth = 3;
      for (let r = 10; r <= 34; r += 8) { g.beginPath(); g.arc(cx, cy, r, 0, Math.PI * 2); g.stroke(); }
      if (!glow) { g.fillStyle = '#17283a'; g.beginPath(); g.arc(cx, cy, 8, 0, Math.PI * 2); g.fill(); }
    };
    fan(72, 52); fan(184, 52);
    for (let y = 104; y < H - 70; y += 26) {
      if (!glow) { g.fillStyle = '#101d2b'; g.fillRect(16, y, W - 32, 22); g.fillStyle = '#22364c'; g.fillRect(16, y, W - 32, 2); }
      for (let x = 26; x < 170; x += 9) {
        if (rnd() < 0.45) continue;
        g.fillStyle = glow ? (rnd() < 0.12 ? '#9ff7ff' : '#4fa8ff') : '#5aa9ff'; g.fillRect(x, y + 8, 5, 4);
      }
      g.fillStyle = glow ? '#7cc8ff' : '#3a6f9e'; g.fillRect(196, y + 7, 30, 3);
      if (rnd() < 0.3) { g.fillStyle = glow ? '#5ef0c0' : '#2f7d64'; g.fillRect(232, y + 7, 6, 6); }
    }
    fan(72, H - 40); fan(184, H - 40);
    if (glow) { g.fillStyle = '#2d6fb5'; g.fillRect(0, 0, 5, H); g.fillRect(W - 5, 0, 5, H); }
  };
  return { map: canvasTex(W, H, draw(false)), emissiveMap: canvasTex(W, H, draw(true)) };
}
const faces = rackFaces();
const sideTex = canvasTex(64, 256, (g, w, h) => { g.fillStyle = '#0b131d'; g.fillRect(0, 0, w, h); g.fillStyle = '#132131'; for (let y = 0; y < h; y += 8) g.fillRect(0, y, w, 1); });
const RACK = { w: 1.2, h: 3.1, d: 1.3 };
const rackGeo = new THREE.BoxGeometry(RACK.w, RACK.h, RACK.d);
const plain = new THREE.MeshStandardMaterial({ map: sideTex, color: 0x9fb3c6, roughness: 0.55, metalness: 0.6 });
const frontMat = new THREE.MeshStandardMaterial({ map: faces.map, emissiveMap: faces.emissiveMap, emissive: C.rack,
  emissiveIntensity: 0.6, roughness: 0.35, metalness: 0.5 });
// BoxGeometry material order: +x, -x, +y, -y, +z, -z
const rowA = new THREE.InstancedMesh(rackGeo, [plain, plain, plain, plain, frontMat, plain], 44);
const m4 = new THREE.Matrix4();
for (let i = 0; i < 44; i++) {
  const x = HALL_X0 + 6 + i * (RACK.w + 0.06);
  rowA.setMatrixAt(i, m4.makeTranslation(x, RACK.h / 2, ROW_Z));
}
scene.add(rowA);

// overhead: cable trays, light strips and hanging cable bundles
const trayMat = new THREE.MeshStandardMaterial({ color: 0x1a2a3b, roughness: 0.6, metalness: 0.7 });
const trayGeos = [];
for (const z of [ROW_Z]) {
  const tray = new THREE.BoxGeometry(HALL_X1 - HALL_X0 - 6, 0.08, 0.9); tray.translate((HALL_X0 + HALL_X1) / 2 + 2, 4.1, z); trayGeos.push(tray);
  for (let x = HALL_X0 + 4; x < HALL_X1; x += 3) {
    const rod = new THREE.BoxGeometry(0.04, 3.4, 0.04); rod.translate(x, 5.8, z + 0.4); trayGeos.push(rod);
  }
}
for (let x = HALL_X0 + 3; x < HALL_X1 - 1; x += 2.4) {       // roof trusses
  const beam = new THREE.BoxGeometry(0.18, 0.28, 10.6); beam.translate(x, 7.6, -1.1); trayGeos.push(beam);
}
const rail = new THREE.BoxGeometry(HALL_X1 - HALL_X0, 0.3, 0.2); rail.translate((HALL_X0 + HALL_X1) / 2, 7.4, -6.2); trayGeos.push(rail);
scene.add(new THREE.Mesh(mergeGeometries(trayGeos), trayMat));
const cableMat = new THREE.MeshStandardMaterial({ color: 0x101a26, roughness: 0.8 });
const cableGeos = [];
for (let i = 0; i < 26; i++) {
  const x = HALL_X0 + 7 + rnd() * 50, z = ROW_Z + (rnd() - 0.5) * 0.6;
  const curve = new THREE.CatmullRomCurve3([new THREE.Vector3(x, 4.1, z), new THREE.Vector3(x + 0.3, 3.3 - rnd() * 0.4, z + 0.15),
    new THREE.Vector3(x + 0.1, RACK.h + 0.05, z)]);
  cableGeos.push(new THREE.TubeGeometry(curve, 12, 0.035, 5));
}
scene.add(new THREE.Mesh(mergeGeometries(cableGeos), cableMat));
// back wall of the hall (dark, with faint vertical light seams)
const wallTex = canvasTex(512, 256, (g, w, h) => {
  g.fillStyle = '#08101a'; g.fillRect(0, 0, w, h);
  g.fillStyle = 'rgba(90,150,220,.18)'; for (let x = 0; x < w; x += 64) g.fillRect(x, 0, 2, h);
});
wallTex.wrapS = THREE.RepeatWrapping; wallTex.repeat.set(10, 1);
const wall = new THREE.Mesh(new THREE.PlaneGeometry(HALL_X1 - HALL_X0, 8), new THREE.MeshStandardMaterial({ map: wallTex, roughness: 0.9 }));
wall.position.set((HALL_X0 + HALL_X1) / 2, 4, -6.4); scene.add(wall);

// ---------------- the Flatline layer: glass wall ----------------
const glassTex = canvasTex(64, 512, (g, w, h) => {
  const grd = g.createLinearGradient(0, 0, 0, h);
  grd.addColorStop(0, 'rgba(255,255,255,.0)'); grd.addColorStop(0.5, 'rgba(255,255,255,.35)'); grd.addColorStop(1, 'rgba(255,255,255,.08)');
  g.fillStyle = grd; g.fillRect(0, 0, w, h);
  g.fillStyle = 'rgba(255,255,255,.25)'; for (let y = 0; y < h; y += 6) g.fillRect(0, y, w, 1);
}, false);
const glassMat = new THREE.MeshBasicMaterial({ color: 0x89c8ff, map: glassTex, transparent: true, opacity: 0.12,
  side: THREE.DoubleSide, depthWrite: false, blending: THREE.AdditiveBlending });
const glass = new THREE.Mesh(new THREE.PlaneGeometry(10.8, 8.6), glassMat);
glass.rotation.y = Math.PI / 2; glass.position.set(0, 4.3, -1.0); scene.add(glass);
const edgeMat = new THREE.LineBasicMaterial({ color: 0xa8dcff, transparent: true, opacity: 0.9 });
const edges = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(0.22, 8.6, 10.8)), edgeMat);
edges.position.copy(glass.position); scene.add(edges);
const glassLight = new THREE.PointLight(0x9fd8ff, 0, 40, 1.6); glassLight.position.set(2, 6, 0); scene.add(glassLight);

// storage yard just outside the glass: battery + supercap cabinets
const storeMat = new THREE.MeshStandardMaterial({ color: 0x0c1d1b, emissive: C.ok, emissiveIntensity: 0.05, roughness: 0.5, metalness: 0.5 });
const storeGeos = [];
for (let i = 0; i < 5; i++) { const b = new THREE.BoxGeometry(1.8, 2.0, 1.2); b.translate(4 + i * 2.2, 1.0, -5.0); storeGeos.push(b); }
scene.add(new THREE.Mesh(mergeGeometries(storeGeos), storeMat));

// ---------------- outside: towers to the horizon ----------------
const ORIGIN = new THREE.Vector3(4, 0, -1.5);
const DIR = new THREE.Vector3(1, 0, 0.36).normalize();
const SIDE = new THREE.Vector3(-DIR.z, 0, DIR.x);
const SPAN = 30, TOWERS = 13, H_T = 19, TS = 0.74;
const towerAt = (i) => ORIGIN.clone().addScaledVector(DIR, 30 + i * SPAN);
function towerGeometry() {
  const p = []; const L = (a, b) => p.push(...a, ...b);
  const half = (y) => 2.4 * (1 - y / H_T) + 0.55 * (y / H_T);
  const levels = [0, 3, 6, 8.8, 11.4, 13.6, 15.6, 17.2, H_T];
  for (let k = 0; k < levels.length; k++) {
    const y = levels[k], a = half(y);
    const c = [[-a, y, -a], [a, y, -a], [a, y, a], [-a, y, a]];
    for (let j = 0; j < 4; j++) L(c[j], c[(j + 1) % 4]);
    if (k + 1 < levels.length) {
      const y2 = levels[k + 1], b = half(y2);
      const d = [[-b, y2, -b], [b, y2, -b], [b, y2, b], [-b, y2, b]];
      for (let j = 0; j < 4; j++) { L(c[j], d[j]); L(c[j], d[(j + 1) % 4]); L(c[(j + 1) % 4], d[j]); }
    }
  }
  for (const [y, span] of [[15.6, 6.5], [12.2, 5.2]]) {        // two cross-arms
    L([-span, y, 0], [span, y, 0]); L([-span, y, 0], [-half(y), y + 1.4, 0]); L([span, y, 0], [half(y), y + 1.4, 0]);
    L([-span, y, 0], [-half(y), y - 0.9, 0]); L([span, y, 0], [half(y), y - 0.9, 0]);
    for (const x of [-span + 0.4, 0, span - 0.4]) L([x, y, 0], [x, y - 1.6, 0]);   // insulator strings
  }
  L([0, H_T, 0], [0, H_T + 1.5, 0]);
  const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(p, 3)); return g;
}
const towerGeo = towerGeometry();
const towerMat = new THREE.LineBasicMaterial({ color: 0x86a9c7, transparent: true, opacity: 0.85 });
const yaw = Math.atan2(DIR.x, DIR.z);
for (let i = 0; i < TOWERS; i++) {
  const t = new THREE.LineSegments(towerGeo, towerMat); t.position.copy(towerAt(i)); t.rotation.y = yaw; t.scale.setScalar(TS); scene.add(t);
}
// conductors: sagging phases per span
const ARM_Y = (15.6 - 1.6) * TS, MID_Y = (12.2 - 1.6) * TS;
const condMat = new THREE.LineBasicMaterial({ color: 0x4b6680, transparent: true, opacity: 0.7 });
function conductor(offset, y) {
  const pts = [];
  for (let i = 0; i < TOWERS - 1; i++) {
    const a = towerAt(i).addScaledVector(SIDE, offset), b = towerAt(i + 1).addScaledVector(SIDE, offset);
    for (let k = 0; k <= 16; k++) { const s = k / 16; pts.push(a.clone().lerp(b, s).setY(y - 2.2 * Math.sin(Math.PI * s))); }
  }
  return new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), condMat);
}
for (const off of [-6.1 * TS, 6.1 * TS]) scene.add(conductor(off, ARM_Y));
for (const off of [-4.8 * TS, 4.8 * TS]) scene.add(conductor(off, MID_Y));

// ground outside: grid that fades into fog, distant ridge, stars
const grid = new THREE.GridHelper(700, 175, 0x1e3954, 0x1e3954);
grid.material.transparent = true; grid.material.opacity = 0.35; grid.position.set(180, 0.01, 0); scene.add(grid);
const ridge = [];
for (let i = 0; i <= 160; i++) {
  const s = i / 160, x = -40 + s * 820, z = -330 + 80 * Math.sin(s * 3.1);
  const h = 10 + 14 * Math.abs(Math.sin(s * 9.7) * Math.cos(s * 3.3)) + 6 * Math.sin(s * 41);
  ridge.push(x, 0, z, x, h, z);
}
const ridgeGeo = new THREE.BufferGeometry(); ridgeGeo.setAttribute('position', new THREE.Float32BufferAttribute(ridge, 3));
const ridgeIdx = []; for (let i = 0; i < 160; i++) { const a = i * 2; ridgeIdx.push(a, a + 1, a + 2, a + 1, a + 3, a + 2); }
ridgeGeo.setIndex(ridgeIdx);
scene.add(new THREE.Mesh(ridgeGeo, new THREE.MeshBasicMaterial({ color: 0x0a1726, side: THREE.DoubleSide, fog: false })));
const starPos = [];
for (let i = 0; i < 1600; i++) {
  const th = rnd() * Math.PI * 2, ph = rnd() * 0.45, r = 600;
  starPos.push(r * Math.cos(th) * Math.cos(ph) + 120, 30 + r * Math.sin(ph), r * Math.sin(th) * Math.cos(ph));
}
const starGeo = new THREE.BufferGeometry(); starGeo.setAttribute('position', new THREE.Float32BufferAttribute(starPos, 3));
scene.add(new THREE.Points(starGeo, new THREE.PointsMaterial({ color: 0x9fbde0, size: 1.2, sizeAttenuation: false, fog: false, transparent: true, opacity: 0.7 })));

// ---------------- the power trace ----------------
// One timeline flows from the back of the hall, through the glass, out to the horizon:
// position s along the path shows the power at time t - s * WINDOW. Inside the hall it is
// always the GPUs' measured draw; past the glass it is what the grid sees.
const WINDOW = 150;                 // seconds of history across the whole path
const INSIDE = 0.27;                // fraction of the path inside the hall
const M = LOW ? 260 : 420;
const hallStart = new THREE.Vector3(HALL_X0 + 8, 5.4, -2.4), wallPt = new THREE.Vector3(0, 5.6, -1.2);
const LINE_Y = ARM_Y + 1.6;
function pathAt(s) {
  if (s <= INSIDE) return hallStart.clone().lerp(wallPt, s / INSIDE);
  const u = (s - INSIDE) / (1 - INSIDE);
  if (u < 0.12) { const k = u / 0.12; return wallPt.clone().lerp(towerAt(0).setY(LINE_Y), k).setY(5.6 + (LINE_Y - 5.6) * k * k); }
  const span = (u - 0.12) / 0.88 * (TOWERS - 1);
  const i = Math.min(TOWERS - 2, Math.floor(span)), f = span - i;
  return towerAt(i).setY(LINE_Y).lerp(towerAt(i + 1).setY(LINE_Y), f).setY(LINE_Y - 2.2 * Math.sin(Math.PI * f));
}
const pathPts = Array.from({ length: M }, (_, i) => pathAt(i / (M - 1)));

function makeTrace(color, width, opacity) {
  const geo = new LineGeometry(); geo.setPositions(new Float32Array(6));
  const mat = new LineMaterial({ color, linewidth: width, transparent: true, opacity, depthWrite: false,
    blending: THREE.AdditiveBlending, worldUnits: false });
  mat.resolution.set(stage.clientWidth, stage.clientHeight);
  const line = new Line2(geo, mat); line.frustumCulled = false; scene.add(line); return { geo, mat, line };
}
const inside = { core: makeTrace(C.alarm, 3.2, 1), halo: makeTrace(C.alarm, 12, 0.22) };
const outside = { core: makeTrace(C.alarm, 3.2, 1), halo: makeTrace(C.alarm, 12, 0.22) };
const nIn = Math.round(INSIDE * (M - 1));
const bufIn = new Float32Array((nIn + 1) * 3), bufOut = new Float32Array((M - nIn) * 3);
const SCALE_IN = 0.36, SCALE_OUT = 0.5;    // scene units per MW

// sparks riding the coral trace inside the hall
const SPARKS = LOW ? 60 : 160;
const sparkPos = new Float32Array(SPARKS * 3), sparkSeed = Array.from({ length: SPARKS }, () => [rnd(), rnd(), rnd()]);
const sparkGeo = new THREE.BufferGeometry(); sparkGeo.setAttribute('position', new THREE.BufferAttribute(sparkPos, 3));
const sparks = new THREE.Points(sparkGeo, new THREE.PointsMaterial({ color: 0xffb3a2, size: 2.2, sizeAttenuation: false,
  transparent: true, opacity: 0.85, blending: THREE.AdditiveBlending, depthWrite: false }));
sparks.frustumCulled = false; scene.add(sparks);

// ---------------- post ----------------
const composer = new EffectComposer(renderer);
composer.addPass(new RenderPass(scene, camera));
const bloom = new UnrealBloomPass(new THREE.Vector2(stage.clientWidth, stage.clientHeight), 0.85, 0.5, 0.32);
composer.addPass(bloom);
composer.addPass(new OutputPass());

// ---------------- state + HUD ----------------
let mode = 'raw';
let t = D.start_s;
let playing = !reduceMotion;
const SPEED = 5;
const scrub = $('scrub');
scrub.min = 0; scrub.max = T_END.toFixed(1); scrub.step = 0.5; scrub.value = t;
const outsideSeries = () => (mode === 'raw' ? D.demand : D.grid);
let glassLevel = 0;
function setMode(m) {
  mode = m;
  document.querySelectorAll('[data-mode]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.mode === m)));
  document.body.dataset.mode = m;
  const col = m === 'raw' ? C.alarm : C.ok;
  outside.core.mat.color.copy(col); outside.halo.mat.color.copy(col);
  const v = D.verdict[m];
  $('verdict').textContent = v.text; $('limit').textContent = v.limit; $('worst').textContent = v.worst;
}
document.querySelectorAll('[data-mode]').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
$('play').addEventListener('click', () => { playing = !playing; syncPlay(); });
function syncPlay() { $('play').textContent = playing ? 'Pause' : 'Play'; }
scrub.addEventListener('input', () => { t = +scrub.value; playing = false; syncPlay(); });
syncPlay(); setMode('raw');

const fmt = (v, d = 1) => v.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
function updateHUD() {
  const arr = outsideSeries();
  const tg = t - INSIDE * WINDOW;                 // the moment currently leaving the glass
  const p = sample(arr, tg);
  const ramp = Math.abs(p - sample(arr, tg - 1)) / D.nameplate_mw * 100;
  $('mw').textContent = fmt(p); $('ramp').textContent = fmt(ramp);
  $('ramp').closest('.read').classList.toggle('over', ramp > D.ramp_limit_pct);
  $('clock').textContent = clock(t); scrub.value = t.toFixed(1);
}

// ---------------- loop ----------------
const clk = new THREE.Clock();
let intro = reduceMotion ? 1 : 0, hud = 0, elapsed = 0;
const glassOn = new THREE.Color(0x9fe6ff);
function frame() {
  const dt = Math.min(clk.getDelta(), 0.1); elapsed += dt;
  if (playing) { t += dt * SPEED; if (t > T_END - 1) t = D.start_s; }
  if (intro < 1) {                                   // one opening move: walk up the aisle
    intro = Math.min(1, intro + dt / 4.2);
    const e = 1 - Math.pow(1 - intro, 3);
    camera.position.lerpVectors(CAM_START, CAM_END, e);
    if (intro >= 1) controls.enabled = true;
  }
  // racks pulse with what the GPUs draw at the back of the hall (plus the burner when Flatline runs)
  const gpu = sample(D.gpu, t) + (mode === 'flat' ? sample(D.burner, t) : 0);
  frontMat.emissiveIntensity = 0.25 + 2.3 * Math.max(0, gpu / D.gpu_max_mw);
  // glass: dim when uncontrolled, lit when Flatline is on, flaring with storage work
  const st = Math.min(1, Math.abs(sample(D.storage, t - INSIDE * WINDOW)) / D.storage_max_mw);
  glassLevel += ((mode === 'flat' ? 1 : 0) - glassLevel) * Math.min(1, dt * 3);
  glassMat.opacity = 0.05 + glassLevel * (0.16 + 0.22 * st);
  glassMat.color.copy(C.steel).lerp(glassOn, glassLevel);
  edgeMat.opacity = 0.35 + 0.6 * glassLevel;
  glassLight.intensity = glassLevel * (6 + 14 * st);
  storeMat.emissiveIntensity = 0.04 + glassLevel * (0.2 + 1.6 * st);
  // trace
  const out = outsideSeries();
  for (let i = 0; i < M; i++) {
    const s = i / (M - 1), ts = t - s * WINDOW, base = pathPts[i];
    const isIn = i <= nIn;
    const p = isIn ? sample(D.demand, ts) : sample(out, ts);
    const y = base.y + (p - REF) * (isIn ? SCALE_IN : SCALE_OUT);
    if (isIn) bufIn.set([base.x, y, base.z], i * 3);
    if (i >= nIn) bufOut.set([base.x, y, base.z], (i - nIn) * 3);
  }
  inside.core.geo.setPositions(bufIn); inside.halo.geo.setPositions(bufIn);
  outside.core.geo.setPositions(bufOut); outside.halo.geo.setPositions(bufOut);
  for (let k = 0; k < SPARKS; k++) {
    const [a, b, c] = sparkSeed[k];
    const u = (a + elapsed * (0.04 + 0.05 * b)) % 1, j = Math.floor(u * nIn) * 3;
    sparkPos.set([bufIn[j] + (c - 0.5) * 0.4, bufIn[j + 1] + Math.sin(elapsed * 9 + k) * 0.25, bufIn[j + 2] + (b - 0.5) * 0.5], k * 3);
  }
  sparkGeo.attributes.position.needsUpdate = true;
  controls.update();
  composer.render();
  if ((hud = (hud + 1) % 4) === 0) updateHUD();
  requestAnimationFrame(frame);
}
updateHUD();
document.body.classList.add('scene-ready');
frame();

addEventListener('resize', () => {
  const w = stage.clientWidth, h = stage.clientHeight;
  camera.aspect = w / h; camera.updateProjectionMatrix();
  renderer.setSize(w, h); composer.setSize(w, h);
  for (const tr of [inside.core, inside.halo, outside.core, outside.halo]) tr.mat.resolution.set(w, h);
});
