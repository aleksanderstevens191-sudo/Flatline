// Flatline hero scene: a data hall whose racks pulse with measured GPU load, and a
// transmission line carrying the site's grid draw as a glowing waveform. The data is the
// featured live run (docs/assets/flatline.json), written by scripts/build_site.py.
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

const $ = (id) => document.getElementById(id);
const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const stage = $('stage');
const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;

function webglOK() {
  try {
    const c = document.createElement('canvas');
    return !!(c.getContext('webgl2') || c.getContext('webgl'));
  } catch { return false; }
}

const D = await fetch('assets/flatline.json').then((r) => r.json());
if (!webglOK()) {
  document.body.classList.add('no-webgl');
  throw new Error('WebGL unavailable');
}

// ---------- data helpers ----------
const FS = D.fs;                      // samples per second in the JSON
const N = D.demand.length;
const T_END = (N - 1) / FS;
const sample = (arr, t) => {
  const x = Math.max(0, Math.min(N - 1, t * FS));
  const i = Math.floor(x), f = x - i;
  return i + 1 < N ? arr[i] * (1 - f) + arr[i + 1] * f : arr[i];
};
const REF = D.training_mean_mw;       // level the waveform is drawn around

// ---------- renderer / scene ----------
const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.setSize(stage.clientWidth, stage.clientHeight);
renderer.toneMapping = THREE.ACESFilmicToneMapping;
stage.appendChild(renderer.domElement);

const C = {
  bg: new THREE.Color(css('--ink')),
  line: new THREE.Color(css('--rule')),
  alarm: new THREE.Color(css('--alarm')),
  ok: new THREE.Color(css('--ok')),
  rack: new THREE.Color(css('--rack')),
  steel: new THREE.Color(css('--steel')),
};

const scene = new THREE.Scene();
scene.background = C.bg;
scene.fog = new THREE.Fog(C.bg, 60, 190);

const camera = new THREE.PerspectiveCamera(42, stage.clientWidth / stage.clientHeight, 0.1, 400);
const narrow = () => stage.clientWidth < 720;
function frameCamera() {
  if (narrow()) camera.position.set(-30, 34, 52);
  else camera.position.set(-20, 24, 40);
}
frameCamera();
const controls = new OrbitControls(camera, renderer.domElement);
controls.target.set(24, -3.5, -12);
controls.enableDamping = true;
controls.enablePan = false;
controls.minDistance = 14;
controls.maxDistance = 90;
controls.maxPolarAngle = 1.38;
controls.update();

scene.add(new THREE.HemisphereLight(0x8fb4d6, 0x0a1520, 0.55));
const moon = new THREE.DirectionalLight(0xbcd3ea, 0.7);
moon.position.set(-30, 40, 20);
scene.add(moon);

const grid = new THREE.GridHelper(420, 105, C.line, C.line);
grid.material.transparent = true;
grid.material.opacity = 0.35;
scene.add(grid);

// ---------- data hall ----------
const hall = new THREE.Group();
scene.add(hall);
const shell = new THREE.LineSegments(
  new THREE.EdgesGeometry(new THREE.BoxGeometry(18, 3.6, 11)),
  new THREE.LineBasicMaterial({ color: C.steel, transparent: true, opacity: 0.55 }));
shell.position.set(0, 1.8, 0);
hall.add(shell);
const floor = new THREE.Mesh(new THREE.PlaneGeometry(18, 11),
  new THREE.MeshStandardMaterial({ color: 0x0b1824, roughness: 0.9 }));
floor.rotation.x = -Math.PI / 2;
floor.position.y = 0.02;
hall.add(floor);

const ROWS = 6, PER_ROW = 14;
const rackGeo = new THREE.BoxGeometry(0.9, 2.2, 1.1);
const rackMat = new THREE.MeshStandardMaterial({
  color: 0x0d1e2c, emissive: C.rack, emissiveIntensity: 0.3, roughness: 0.6, metalness: 0.3 });
const racks = new THREE.InstancedMesh(rackGeo, rackMat, ROWS * PER_ROW);
const m4 = new THREE.Matrix4();
let k = 0;
for (let r = 0; r < ROWS; r++) {
  for (let c = 0; c < PER_ROW; c++) {
    m4.makeTranslation(-7.8 + c * 1.2, 1.12, -4 + r * 1.6);
    racks.setMatrixAt(k++, m4);
  }
}
hall.add(racks);

// Battery + supercapacitor yard (only does anything in Flatline mode)
const storeMat = new THREE.MeshStandardMaterial({ color: 0x0d2420, emissive: C.ok, emissiveIntensity: 0 });
const storage = new THREE.Group();
for (let i = 0; i < 4; i++) {
  const b = new THREE.Mesh(new THREE.BoxGeometry(2.6, 1.5, 1.6), storeMat);
  b.position.set(-6 + i * 3.2, 0.75, -9.2);
  storage.add(b);
}
scene.add(storage);

// ---------- transmission line ----------
const START = new THREE.Vector3(10.5, 0, 0);
const END = new THREE.Vector3(150, 0, -48);
const DIR = END.clone().sub(START);
const LEN = DIR.length();
DIR.normalize();
const SIDE = new THREE.Vector3(-DIR.z, 0, DIR.x);
const CONDUCTOR_Y = 8.5;
const along = (s, y = CONDUCTOR_Y, side = 0) =>
  START.clone().addScaledVector(DIR, s * LEN).addScaledVector(SIDE, side).setY(y);

const towerMat = new THREE.LineBasicMaterial({ color: C.steel, transparent: true, opacity: 0.8 });
function tower(pos) {
  const h = 10.5, w = 1.4, arm = 3.2;
  const p = [];
  const leg = (x0, z0, x1, z1, y0, y1) => p.push(x0, y0, z0, x1, y1, z1);
  leg(-w, -w, -0.35, -0.35, 0, h); leg(w, -w, 0.35, -0.35, 0, h);
  leg(-w, w, -0.35, 0.35, 0, h); leg(w, w, 0.35, 0.35, 0, h);
  for (let y = 1.5; y < h; y += 1.8) {             // cross bracing
    const t = y / h, a = w * (1 - t) + 0.35 * t, t2 = Math.min(1, (y + 1.8) / h), b = w * (1 - t2) + 0.35 * t2;
    leg(-a, -a, b, b, y, Math.min(h, y + 1.8)); leg(a, -a, -b, b, y, Math.min(h, y + 1.8));
  }
  leg(-arm, 0, arm, 0, h - 1.6, h - 1.6);          // cross-arm
  leg(-arm, 0, 0, 0, h - 1.6, h); leg(arm, 0, 0, 0, h - 1.6, h);
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(p, 3));
  const t = new THREE.LineSegments(g, towerMat);
  t.position.copy(pos);
  t.rotation.y = Math.atan2(DIR.x, DIR.z) + Math.PI / 2;
  scene.add(t);
}
const TOWERS = 7;
for (let i = 0; i < TOWERS; i++) tower(along((i + 0.35) / TOWERS, 0));

// sagging conductors between towers, three phases
const condMat = new THREE.LineBasicMaterial({ color: C.steel, transparent: true, opacity: 0.6 });
for (const side of [-3.2, 0, 3.2]) {
  const pts = [];
  for (let i = 0; i <= 280; i++) {
    const s = i / 280;
    const span = (s * TOWERS - 0.35) % 1;
    const sag = s * TOWERS < 0.35 ? 0 : 1.2 * Math.sin(Math.PI * span);
    pts.push(along(s, CONDUCTOR_Y + 0.4 - sag, side));
  }
  scene.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), condMat));
}

// ---------- the waveform: a glowing curtain riding on the line ----------
const WIN_S = 120;            // seconds of history shown along the line
const M = 480;                // samples along the line
const wavePos = new Float32Array(M * 2 * 3);
const idx = [];
for (let i = 0; i < M - 1; i++) {
  const a = i * 2, b = a + 1, c = a + 2, d = a + 3;
  idx.push(a, b, c, b, d, c);
}
const waveGeo = new THREE.BufferGeometry();
waveGeo.setAttribute('position', new THREE.BufferAttribute(wavePos, 3));
waveGeo.setIndex(idx);
const waveMat = new THREE.MeshBasicMaterial({
  color: C.alarm, transparent: true, opacity: 0.05, side: THREE.DoubleSide,
  blending: THREE.AdditiveBlending, depthWrite: false });
scene.add(new THREE.Mesh(waveGeo, waveMat));
// the trace itself: a thin vertical ribbon centred on the value, like a phosphor line
const edgePos = new Float32Array(M * 2 * 3);
const edgeGeo = new THREE.BufferGeometry();
edgeGeo.setAttribute('position', new THREE.BufferAttribute(edgePos, 3));
edgeGeo.setIndex(idx);
const edgeMat = new THREE.MeshBasicMaterial({ color: C.alarm, side: THREE.DoubleSide, transparent: true,
  opacity: 0.95, blending: THREE.AdditiveBlending, depthWrite: false });
scene.add(new THREE.Mesh(edgeGeo, edgeMat));
const SCALE = 0.62;           // scene units per MW
const HALF = 0.16;            // half-thickness of the trace

// ---------- post ----------
const composer = new EffectComposer(renderer);
composer.addPass(new RenderPass(scene, camera));
const bloom = new UnrealBloomPass(new THREE.Vector2(stage.clientWidth, stage.clientHeight), 0.55, 0.4, 0.5);
composer.addPass(bloom);
composer.addPass(new OutputPass());

// ---------- state + HUD ----------
let mode = 'raw';             // 'raw' | 'flat'
let t = D.start_s;
let playing = !reduceMotion;
const SPEED = 5;              // data seconds per real second
const scrub = $('scrub');
scrub.min = 0; scrub.max = T_END.toFixed(1); scrub.step = 0.5; scrub.value = t;

function series() { return mode === 'raw' ? D.demand : D.grid; }
function setMode(m) {
  mode = m;
  document.querySelectorAll('[data-mode]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.mode === m)));
  document.body.dataset.mode = m;
  const col = m === 'raw' ? C.alarm : C.ok;
  waveMat.color.copy(col); edgeMat.color.copy(col);
  const v = D.verdict[m];
  $('verdict').textContent = v.text;
  $('limit').textContent = v.limit;
  $('worst').textContent = v.worst;
}
document.querySelectorAll('[data-mode]').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
$('play').addEventListener('click', () => { playing = !playing; syncPlay(); });
function syncPlay() { $('play').textContent = playing ? 'Pause' : 'Play'; }
scrub.addEventListener('input', () => { t = +scrub.value; playing = false; syncPlay(); });
syncPlay();
setMode('raw');

const fmt = (v, d = 1) => v.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
function clock(s) {
  const m = Math.floor(s / 60), r = Math.floor(s % 60);
  return `${m}:${String(r).padStart(2, '0')}`;
}
let hudTick = 0;
function updateHUD() {
  const arr = series();
  const p = sample(arr, t);
  const ramp = Math.abs(p - sample(arr, t - 1)) / D.nameplate_mw * 100;
  $('mw').textContent = fmt(p);
  $('ramp').textContent = fmt(ramp);
  $('ramp').parentElement.classList.toggle('over', ramp > D.ramp_limit_pct);
  $('clock').textContent = clock(t);
  scrub.value = t.toFixed(1);
}

// ---------- loop ----------
const clk = new THREE.Clock();
function frame() {
  const dt = Math.min(clk.getDelta(), 0.1);
  if (playing) {
    t += dt * SPEED;
    if (t > T_END - 1) t = D.start_s;
  }
  const arr = series();
  // racks: the GPUs draw the same power in both modes, plus the burner in Flatline mode
  const gpu = sample(D.gpu, t) + (mode === 'flat' ? sample(D.burner, t) : 0);
  rackMat.emissiveIntensity = 0.06 + 1.05 * Math.max(0, gpu / D.gpu_max_mw);
  const st = mode === 'flat' ? Math.abs(sample(D.storage, t)) / D.storage_max_mw : 0;
  storeMat.emissiveIntensity = 0.04 + 1.3 * Math.min(1, st);
  // waveform: newest sample at the hall, history flowing out along the line
  for (let i = 0; i < M; i++) {
    const s = i / (M - 1);
    const p = sample(arr, t - s * WIN_S);
    const base = along(s * 0.97 + 0.01, CONDUCTOR_Y + 2.2);
    const top = base.y + (p - REF) * SCALE;
    wavePos.set([base.x, base.y, base.z, base.x, top, base.z], i * 6);
    edgePos.set([base.x, top - HALF, base.z, base.x, top + HALF, base.z], i * 6);
  }
  waveGeo.attributes.position.needsUpdate = true;
  edgeGeo.attributes.position.needsUpdate = true;
  waveGeo.computeBoundingSphere();
  edgeGeo.computeBoundingSphere();
  controls.update();
  composer.render();
  if ((hudTick = (hudTick + 1) % 4) === 0) updateHUD();
  requestAnimationFrame(frame);
}
updateHUD();
document.body.classList.add('scene-ready');
frame();

addEventListener('resize', () => {
  const w = stage.clientWidth, h = stage.clientHeight;
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  renderer.setSize(w, h);
  composer.setSize(w, h);
});
