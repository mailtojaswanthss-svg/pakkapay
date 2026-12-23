// Every picture is worked out from the time alone, so any frame can be drawn on its own.
// One idea runs through it: an invoice is a block in two parts, blue goods and amber GST,
// which is also the logo. The same 200 blocks rearrange themselves from scene to scene.
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

const W = 1920, H = 1080, COUNT = 200;
const BLUR = 4, SHUTTER = 0.5 / 60; // pictures blended into each frame, and over how long
const C = {
  navy: "#0b2540", blue: "#305eff", sky: "#5b8cff", amber: "#f0a92b", red: "#c4314b", green: "#12a566",
  purple: "#6d43c6", white: "#ffffff", mist: "#e8eefb", grey: "#8493a8", slate: "#3a4a60",
};

const plan = await (await fetch("/out/plan.json")).json();
const scene = Object.fromEntries(plan.scenes.map((s) => [s.name, s]));
const order = plan.scenes.map((s) => s.name);
const at = (name, cue) => {
  const s = scene[name];
  if (cue === undefined) return s.start;
  if (!(cue in s.cues)) throw new Error(`no cue ${name}.${cue}`);
  return s.start + s.cues[cue];
};
const endOf = (name) => scene[name].start + scene[name].length;

// ---------- moving between values
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const mix = (a, b, u) => a + (b - a) * u;
const part = (t, from, length) => clamp((t - from) / length);
const inOut = (u) => (u < 0.5 ? 4 * u ** 3 : 1 - (-2 * u + 2) ** 3 / 2);
const out = (u) => 1 - (1 - u) ** 4;
const back = (u) => (u <= 0 ? 0 : u >= 1 ? 1 : 1 + 2.4 * (u - 1) ** 3 + 1.4 * (u - 1) ** 2);
const go = (t, from, length = 0.5, ease = out) => ease(part(t, from, length));
const chance = (n) => { const x = Math.sin(n * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };
const tone = (hex) => new THREE.Color(hex);
const tones = Object.fromEntries(Object.entries(C).map(([k, v]) => [k, tone(v)]));

// ---------- the 3D world
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setSize(W, H, false);
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFShadowMap;
const world = new THREE.Scene();
const room = new THREE.PMREMGenerator(renderer);
world.environment = room.fromScene(new RoomEnvironment(), 0.04).texture;
world.environmentIntensity = 0.55;
const camera = new THREE.PerspectiveCamera(30, W / H, 0.1, 200);
const sun = new THREE.DirectionalLight("#ffffff", 1.75);
sun.position.set(-7, 11, 16);
sun.castShadow = true;
sun.shadow.mapSize.set(4096, 4096);
sun.shadow.radius = 5;
sun.shadow.bias = -0.0006;
sun.shadow.normalBias = 0.03;
Object.assign(sun.shadow.camera, { left: -20, right: 20, top: 13, bottom: -13, near: 1, far: 60 });
world.add(sun, new THREE.HemisphereLight("#ffffff", "#c8d4ff", 0.75));

// the wall behind everything: a flat colour, and the next colour opening over it as a circle
const wall = new THREE.Mesh(
  new THREE.PlaneGeometry(2, 2),
  new THREE.ShaderMaterial({
    depthTest: false, depthWrite: false,
    uniforms: { a: { value: tone(C.navy) }, b: { value: tone(C.navy) }, r: { value: 0 }, c: { value: new THREE.Vector2() } },
    vertexShader: "varying vec2 p; void main(){ p = position.xy; gl_Position = vec4(position.xy, 1., 1.); }",
    fragmentShader: `uniform vec3 a, b; uniform float r; uniform vec2 c; varying vec2 p;
      void main(){ vec2 q = vec2((p.x - c.x) * 1.7778, p.y - c.y); float d = length(q);
      vec3 col = mix(b, a, smoothstep(r - .002, r + .002, d));
      col *= 1. - .07 * dot(p, p) * .5; gl_FragColor = vec4(col, 1.);
      #include <colorspace_fragment>
      }`,
  }),
);
wall.frustumCulled = false;
wall.renderOrder = -10;
const shade = new THREE.Mesh(new THREE.PlaneGeometry(120, 70), new THREE.ShadowMaterial({ color: "#04101f", opacity: 0.24 }));
shade.position.z = -1.6;
shade.receiveShadow = true;
world.add(wall, shade);

const stuff = (color, extra = {}) => new THREE.MeshPhysicalMaterial({ color, roughness: 0.38, clearcoat: 0.5, clearcoatRoughness: 0.25, ...extra });
const BODY = { w: 1.3, x: -0.35 }, TIP = { w: 0.5, x: 0.75 }, HIGH = 0.8, DEEP = 0.34;
const bodyShape = new RoundedBoxGeometry(BODY.w, HIGH, DEEP, 4, 0.12);
const tipShape = new RoundedBoxGeometry(TIP.w, HIGH, DEEP, 4, 0.12);
const solid = (shape, material) => { const m = new THREE.Mesh(shape, material); m.castShadow = m.receiveShadow = true; return m; };

const bodies = new THREE.InstancedMesh(bodyShape, stuff("#ffffff"), COUNT);
const tips = new THREE.InstancedMesh(tipShape, stuff("#ffffff"), COUNT);
for (const m of [bodies, tips]) { m.castShadow = m.receiveShadow = true; m.frustumCulled = false; world.add(m); }

// one big block, used for close-ups and the logo
function bigBlock() {
  const g = new THREE.Group();
  g.body = solid(bodyShape, stuff(C.blue));
  g.tip = solid(tipShape, stuff(C.amber));
  g.body.position.x = BODY.x;
  g.tip.position.x = TIP.x;
  g.add(g.body, g.tip);
  world.add(g);
  return g;
}
const hero = bigBlock();

// ---------- pictures of the real app, cut to the part that matters (in the app's own pixels)
async function picture(file, x, y, w, h, corner = 14) {
  const image = new Image();
  image.src = `/shots/${file}.png`;
  await image.decode();
  const c = Object.assign(document.createElement("canvas"), { width: w * 2, height: h * 2 });
  const g = c.getContext("2d");
  g.beginPath(); g.roundRect(0, 0, w * 2, h * 2, corner * 2); g.clip();
  g.drawImage(image, x * 2, y * 2, w * 2, h * 2, 0, 0, w * 2, h * 2);
  const texture = new THREE.CanvasTexture(c);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 16;
  const mesh = new THREE.Mesh(
    new THREE.PlaneGeometry(1, h / w),
    new THREE.MeshBasicMaterial({ map: texture, alphaTest: 0.5, alphaToCoverage: true, side: THREE.DoubleSide }),
  );
  mesh.castShadow = true;
  mesh.visible = false;
  world.add(mesh);
  return Object.assign(mesh, { shape: h / w, px: w, py: h });
}
const pics = {};
await Promise.all(Object.entries({
  app: ["overview", 0, 0, 1440, 810, 18],
  held: ["overview", 244, 90, 640, 247, 16],
  stopped: ["overview", 244, 564, 574, 300, 12],
  asked: ["asked", 679, 949, 702, 319, 12],
  refused: ["refused", 679, 845, 702, 339, 12],
  first: ["big_0", 651, 92, 761, 440, 14],
  second: ["big_1", 651, 92, 761, 440, 14],
  both: ["big_3", 651, 92, 761, 440, 14],
  later: ["later", 244, 90, 1168, 226, 16],
}).map(async ([k, v]) => { pics[k] = await picture(...v); }));

// show part of a picture from its top, so its rows can appear one at a time
function reveal(mesh, share) {
  const p = mesh.geometry.attributes.position, uv = mesh.geometry.attributes.uv, h = mesh.shape;
  p.setY(2, h / 2 - h * share); p.setY(3, h / 2 - h * share);
  uv.setY(2, 1 - share); uv.setY(3, 1 - share);
  p.needsUpdate = uv.needsUpdate = true;
}

// ---------- words
await Promise.all(["500 40px Anek", "800 40px Anek"].map((f) => document.fonts.load(f, "PakkaPay ₹18,000")));
const words = document.getElementById("type");
const lines = [];
/** A line of type. Each word rises out of its own baseline while the letters widen to full width. */
function type(text, o) {
  const el = document.createElement("div");
  el.className = "line" + (o.small ? " small" : "");
  const spans = text.split(" ").map((w) => {
    const box = Object.assign(document.createElement("span"), { className: "word" });
    const inner = Object.assign(document.createElement("span"), { textContent: w });
    box.append(inner);
    return [box, inner];
  });
  spans.forEach(([box], n) => el.append(...(n ? [" ", box] : [box])));
  Object.assign(el.style, { color: o.color ?? C.white, fontSize: `${o.size}px`, top: `${o.y}px`, ...(o.column ? { left: `${o.x}px`, width: "640px", textAlign: "center" } : o.center ? { left: 0, width: "100%", textAlign: "center" } : o.right !== undefined ? { right: `${o.right}px` } : { left: `${o.x}px` }) });
  words.append(el);
  const line = { el, spans: spans.map((s) => s[1]), wide: 112, step: 0.045, ...o };
  lines.push(line);
  return line;
}
function drawType(t) {
  for (const l of lines) {
    const on = t >= l.from && t < l.to;
    l.el.style.display = on ? "" : "none";
    if (!on) continue;
    const leaving = l.cut ? 0 : go(t, l.to - 0.26, 0.26, (u) => u * u);
    l.spans.forEach((s, n) => {
      const u = go(t, l.from + n * l.step, 0.75);
      s.style.transform = `translateY(${(1 - u) * 105 - leaving * 105}%)`;
      if (!l.small) s.style.fontStretch = `${mix(75, l.wide, u)}%`;
    });
    if (l.live) l.spans[l.at ?? 0].textContent = l.live(t);
  }
}
const rupees = (n, digits = 2) => "₹" + n.toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });

// ---------- arrangements of the 200 blocks: number -> place, turn, size, colours
const form = (x, y, z, o = {}) => ({ x, y, z, rx: 0, ry: 0, rz: 0, s: 1, tip: 1, open: 0, body: "blue", end: "amber", ...o });
const grid = (n, cols, dx, dy, x = 0, y = 0) => {
  const rows = Math.ceil(COUNT / cols);
  return [x + ((n % cols) - (cols - 1) / 2) * dx, y - (Math.floor(n / cols) - (rows - 1) / 2) * dy];
};
const shuffled = [...Array(COUNT).keys()].sort((a, b) => chance(a + 7) - chance(b + 7));
const place = []; shuffled.forEach((n, k) => { place[n] = k; });
const isHeld = (n) => place[n] < 30, isStopped = (n) => place[n] >= 30 && place[n] < 54;
const SLIP = 87, UNSURE = 134; // where the two wrong ones sit in the score scene
const gone = (n) => form((chance(n) - 0.5) * 44, -17 - chance(n + 3) * 6, -1, { s: 0.6, rz: chance(n) * 6 });

const forms = {
  burst: (n, t) => {
    const a = n * 2.39996 + t * 0.55, r = 3.6 + 9.5 * Math.sqrt(chance(n)) + 9 * (1 - go(t, 0, 0.9));
    return form(Math.cos(a) * r * 1.25, Math.sin(a) * r * 0.75, -0.9 + chance(n + 9) * 3.4, {
      s: 0.42 + chance(n + 5) * 0.4, rx: t * 0.7 + n, ry: t * 0.9 + n * 2, rz: a, body: chance(n + 2) < 0.5 ? "blue" : "sky" });
  },
  stream: (n, t) => {
    // lanes above and below the words, never behind them
    const lane = n % 6, u = ((n / 6 | 0) / 34 + chance(lane) * 0.03 + t * 0.16) % 1;
    return form(mix(-17, 17, u), [4.75, 3.65, -1.75, -2.8, -3.85, -4.9][lane], -1.1, { s: 0.42, body: "blue" });
  },
  away: gone,
  ring: (n, t) => {
    const a = (n / COUNT) * Math.PI * 2 * 5 + t * 0.25, r = 11 + (n % 5) * 1.7;
    return form(Math.cos(a) * r, Math.sin(a) * r * 0.62, -1.1, { s: 0.5, rz: a, body: "white", end: "white", tip: 1 });
  },
  field: (n, t) => {
    const [x, y0] = grid(n, 20, 0.98, 0.74), y = y0 + Math.sign(y0) * 1.55;
    return form(x, y, -1 + Math.sin(x * 0.7 + y * 0.5 - t * 5) * 0.28 * (1 - go(t, at("wall", "all") + 0.4, 1)), { s: 0.44, body: "white" });
  },
  side: (n, t) => {
    const [x, y] = grid(n, 10, 0.86, 0.485, 5.05, 0);
    const lift = isHeld(n) ? back(part(t, at("wall", "holding") + chance(n) * 0.35, 0.4)) : 0;
    const drop = isStopped(n) ? Math.max(0, t - at("wall", "stopped") - 0.05 - chance(n) * 0.45) : 0;
    const f = form(x, y, -1.1 + lift * 0.7, { s: 0.38 * (1 + lift * 0.32), body: "white", end: isHeld(n) ? "amber" : "white" });
    f.end2 = isHeld(n) ? lift : 0;
    if (isStopped(n)) {
      f.redden = go(t, at("wall", "stopped") - 0.12, 0.15);
      f.z += Math.min(drop * 5, 1.4); f.y -= 11 * drop * drop; f.rz = drop * 5 * (chance(n) - 0.5); f.rx = drop * 4;
    }
    return f;
  },
  settle: (n, t) => {
    const [x, y] = grid(n, 20, 0.93, 0.52, 0, -2.45);
    if (n === 109) return form(0, 1.3 + Math.sin(t * 6) * 0.06, 2.2, { s: 1.5, ry: Math.sin(t * 5) * 0.5, body: "purple", end: "amber" });
    return form(x, y, -1.2, { s: 0.42, body: "blue" });
  },
  hundred: (n, t) => {
    if (n >= 100) return gone(n);
    const [x, y] = [((n % 20) - 9.5) * 0.9, 1.0 - (Math.floor(n / 20) - 2) * 1.0 - 2.6];
    const hit = go(t, at("crash", "crashed") + chance(n) * 1.5, 0.12), fix = back(part(t, at("crash", "zero") - 0.15 + (n % 20) * 0.022, 0.4));
    const shake = hit * (1 - clamp(fix)) * 0.12;
    return form(x + Math.sin(t * 71 + n) * shake, y + Math.cos(t * 63 + n * 3) * shake, -1, {
      s: 0.41, rz: hit * (1 - fix) * (chance(n + 1) - 0.5) * 1.3, rx: fix * Math.PI * 2, body: hit < 0.5 ? "white" : fix > 0.5 ? "white" : "navy", end: fix > 0.5 ? "green" : hit > 0.5 ? "navy" : "amber" });
  },
  waiting: (n, t) => {
    if (n >= 30) return gone(n);
    const clear = n % 2 === 0, u = clear ? go(t, at("later", "clear") + (n / 30) * 0.35, 0.55, inOut) : 0, k = n >> 1;
    const [x, y] = [((n % 10) - 4.5) * 1.55, -1.0 - Math.floor(n / 10) * 1.1];
    const [x2, y2] = clear ? [4.6 + ((k % 5) - 2) * 1.35, -0.45 - Math.floor(k / 5) * 0.98] : [x, y];
    const stay = go(t, at("later", "clear") + 0.1, 0.6, inOut);
    const [x3, y3] = clear ? [x2, y2] : [-4.6 + ((k % 5) - 2) * 1.35, -0.45 - Math.floor(k / 5) * 0.98];
    const w = clear ? u : stay;
    return form(mix(x, x3, w), mix(y, y3, w) , -0.9 + Math.sin(w * Math.PI) * 1.6, { s: 0.6, tip: 1, body: "grey", end: clear && u > 0.5 ? "green" : "amber", ry: u * Math.PI * 2 });
  },
  score: (n, t) => {
    const [x, y] = grid(n, 20, 0.9, 0.5, 0, -1.95);
    const u = go(t, at("score", "unseen") + 0.3 + (n / COUNT) * 1.7, 0.25), slip = n === SLIP, unsure = n === UNSURE;
    const up = slip ? back(part(t, at("score", "slipped") - 0.1, 0.5)) : 0;
    return form(mix(x, 0, up), mix(y, -1.75, up), -1.2 + Math.sin(u * Math.PI) * 0.7 + up * 3.4, {
      s: 0.4 * (1 + up * 3.1), ry: u * Math.PI * 2, rz: up * -0.06, body: u < 0.5 ? "slate" : slip ? (up > 0.1 ? "red" : "slate") : unsure ? "purple" : "blue", end: u < 0.5 ? "slate" : slip ? (up > 0.1 ? "amber" : "slate") : unsure ? "purple" : "amber" });
  },
  pairs: (n, t) => {
    // your books on the left, the portal's list on the right; one bill is missing there
    if (n >= 20) return gone(n);
    const row = n % 10, right = n >= 10, seen = go(t, at("match", "compares") + row * 0.36, 0.5), miss = row === 6;
    const x = right ? 4.6 : -4.6, here = right ? back(part(t, at("match", "list") + row * 0.07, 0.6)) : 1;
    return form(x - (right ? 1 : -1) * seen * (miss ? 0 : 1.7), 1.75 - row * 0.63, -0.9 + Math.sin(seen * Math.PI) * 0.9, {
      s: right && miss ? 0.0001 : 0.56 * here + 0.0001, body: "blue", end: seen < 0.5 ? "amber" : miss ? "red" : "green" });
  },
  three: (n, t) => {
    if (n >= 3) return gone(n);
    const u = back(part(t, at("match", ["full", "hold", "stop"][n]) - 0.1, 0.7));
    return form((n - 1) * 6, mix(-9, -0.7, u) + Math.sin(t * 1.3 + n) * 0.06, 0, { s: 2.1, ry: mix(1.6, -0.12, u), body: n === 2 ? "red" : "blue", end: ["green", "amber", "red"][n] });
  },
  ticks: (n, t) => {
    if (n >= 3) return gone(n);
    const ok = go(t, at("limits", ["real", "supplier", "amounts"][n]) + 0.35, 0.6);
    return form(-5.9, 2.0 - n * 2.15, 0, { s: 0.95, ry: ok * Math.PI * 2, body: ok > 0.5 ? "green" : "slate", end: ok > 0.5 ? "green" : "slate" });
  },
  gather: (n, t) => {
    const u = go(t, at("close", "logo") - 0.5 + chance(n) * 0.25, 0.5, inOut), a = n * 2.39996, r = 4 + 9 * Math.sqrt(chance(n));
    return form(Math.cos(a) * r * 1.5 * (1 - u), mix(Math.sin(a) * r * 0.8, 1.2, u), mix(-0.5 + chance(n) * 2, 0, u), { s: 0.5 * (1 - u) + 0.001, rz: a + t, ry: t + n, body: "sky" });
  },
};

// [when, arrangement, how long the move takes, how far apart the blocks set off]
const moves = [
  [0, "burst", 0.01, 0],
  [at("hook", "app") - 0.1, "stream", 0.75, 0.3],
  [at("why") - 0.15, "ring", 0.5, 0.15],
  [at("match") - 0.1, "away", 0.5, 0.15],
  [at("match", "month") - 0.2, "pairs", 0.6, 0.2],
  [at("match", "three") - 0.2, "three", 0.4, 0.1],
  [at("split") - 0.05, "away", 0.5, 0.15],
  [at("wall") - 0.2, "field", 0.7, 0.35],
  [at("wall", "holding") - 0.5, "side", 0.55, 0.2],
  [at("ai") - 0.2, "settle", 0.6, 0.3],
  [at("ai", "ai") - 0.15, "away", 0.55, 0.25],
  [at("limits", "code") - 0.2, "ticks", 0.5, 0.1],
  [at("approve") - 0.15, "away", 0.5, 0.1],
  [at("crash") - 0.2, "hundred", 0.55, 0.2],
  [at("later") - 0.15, "waiting", 0.6, 0.2],
  [at("score") - 0.2, "score", 0.65, 0.3],
  [at("learn") - 0.1, "away", 0.5, 0.2],
  [at("next", "made") - 0.3, "ring", 0.7, 0.3],
  [at("close") - 0.1, "gather", 0.5, 0.15],
];

const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), turn = new THREE.Euler(), v = new THREE.Vector3(), size = new THREE.Vector3(), shift = new THREE.Vector3();
const colorA = new THREE.Color(), colorB = new THREE.Color();
function drawBlocks(t) {
  let k = 0;
  while (k + 1 < moves.length && moves[k + 1][0] <= t) k++;
  const [from, name, quick, near] = moves[k], length = quick * 1.7, spread = near * 1.6, before = forms[moves[Math.max(0, k - 1)][1]], now = forms[name];
  for (let n = 0; n < COUNT; n++) {
    const u = inOut(part(t, from + chance(n + 13) * spread, length));
    const b = now(n, t), a = u < 1 ? before(n, t) : b, f = (key) => mix(a[key], b[key], u);
    v.set(f("x"), f("y"), f("z") + Math.sin(u * Math.PI) * (a === b ? 0 : 1.2));
    q.setFromEuler(turn.set(f("rx"), f("ry"), f("rz")));
    const s = Math.max(f("s"), 0.0001);
    for (const [mesh, piece, key] of [[bodies, BODY, "body"], [tips, TIP, "end"]]) {
      shift.set(piece.x * s, 0, 0).applyQuaternion(q).add(v);
      mesh.setMatrixAt(n, m4.compose(shift, q, size.setScalar(s)));
      colorA.copy(tones[a[key]]).lerp(colorB.copy(tones[b[key]]), u);
      if (b.end2 !== undefined && key === "end") colorA.copy(tones.white).lerp(tones[b.end], b.end2);
      if (b.redden) colorA.lerp(tones.red, b.redden);
      mesh.setColorAt(n, colorA);
    }
  }
  for (const m of [bodies, tips]) m.instanceMatrix.needsUpdate = m.instanceColor.needsUpdate = true;
}

// ---------- background colour: [when, colour, where the circle opens from]
const walls = [
  [0, C.navy, [0, 0]],
  [at("why"), C.amber, [0, 0]],
  [at("why", "gone") - 0.06, C.red, [0.2, -0.1]],
  [at("match"), C.mist, [0, 0]],
  [at("match", "three") - 0.1, C.navy, [0, -0.3]],
  [at("split"), C.mist, [0, 0]],
  [at("wall"), C.blue, [0.6, -0.4]],
  [at("ai"), C.navy, [0, -0.6]],
  [at("limits"), "#12324f", [0, 0]],
  [at("approve"), C.purple, [0, 0]],
  [at("key"), C.navy, [0, -0.2]],
  [at("bank"), C.mist, [-0.7, 0]],
  [at("bank", "quiet") - 0.15, "#1b2736", [0, 0], 0.4],
  [at("bank", "next") - 0.25, C.mist, [-0.6, 0], 0.4],
  [at("crash"), C.red, [0, 0]],
  [at("crash", "zero") - 0.08, C.green, [0, -0.3]],
  [at("later"), C.mist, [-0.5, 0.5]],
  [at("score"), C.navy, [0, 0]],
  [at("score", "slipped") - 0.05, "#3b1226", [0, -0.4]],
  [at("learn"), C.navy, [0, 0]],
  [at("learn", "fixed") - 0.1, "#0c4a3a", [0.4, -0.2]],
  [at("next"), C.mist, [-0.5, 0]],
  [at("next", "made") - 0.1, C.blue, [0, 0]],
  [at("close"), C.navy, [-0.5, 0]],
  [at("close", "suggests") - 0.05, C.blue, [-0.5, 0]],
  [at("close", "checks") - 0.05, C.green, [0, 0]],
  [at("close", "decide") - 0.05, C.purple, [0.4, 0]],
  [at("close", "logo") - 0.05, C.navy, [0, 0.1]],
];
function drawWall(t) {
  let k = 0;
  while (k + 1 < walls.length && walls[k + 1][0] <= t) k++;
  const u = wall.material.uniforms;
  u.a.value.set(walls[Math.max(0, k - 1)][1]);
  u.b.value.set(walls[k][1]);
  u.c.value.set(...walls[k][2]);
  u.r.value = k ? go(t, walls[k][0], walls[k][3] ?? 0.8, inOut) * 3.4 : 4;
}

// ---------- scene by scene
const on = (t, name, early = 0, late = 0) => t >= at(name) - early && t < endOf(name) + late;
const show = (mesh, x, y, z, w, turnY = 0, turnX = 0, turnZ = 0) => {
  mesh.visible = true;
  mesh.position.set(x, y, z);
  mesh.rotation.set(turnX, turnY, turnZ);
  mesh.scale.setScalar(w);
};
const look = { x: 0, y: 0, z: 20, tx: 0, ty: 0, roll: 0, shake: 0 };
const bump = (t, when, strength = 0.12) => (t < when ? 0 : strength * Math.exp(-(t - when) * 9));

// hook
type("PakkaPay", { from: at("hook", "name") - 0.12, to: at("hook", "app") + 0.02, y: 640, size: 250, center: true, wide: 122 });
type("I built it to check", { from: at("hook", "app") + 0.15, to: at("why") - 0.02, x: 100, y: 300, size: 80 });
type("every supplier bill", { from: at("hook", "check") + 0.2, to: at("why") - 0.02, x: 100, y: 394, size: 80, color: C.amber });
type("before the money leaves.", { from: at("hook", "leaves"), to: at("why") - 0.02, x: 100, y: 488, size: 80 });
function hook(t) {
  const a = at("hook", "app"), snap = back(part(t, 0.12, 0.6)), leave = go(t, a - 0.12, 0.5, inOut);
  hero.visible = leave < 1;
  hero.position.set(0, mix(1.35, 9, leave), 3 * snap - 1);
  hero.rotation.set(mix(-1.8, -0.12, snap), mix(4.2, -0.24, snap) + t * 0.1, mix(1, 0, snap));
  hero.scale.setScalar(2.9);
  hero.body.position.x = BODY.x - (1 - snap) * 3;
  hero.tip.position.x = TIP.x + (1 - snap) * 3;
  const u = go(t, a - 0.05, 0.85);
  if (t > a - 0.05) show(pics.app, mix(10, 5.35, u), mix(-10, -0.3, u), 2.2, 11.2, mix(-1.3, -0.36, u) + (t - a) * 0.03, mix(0.7, 0.05, u), mix(-0.2, 0.02, u));
  look.z = mix(22, 19.2, go(t, 0, 5, (x) => x));
  look.shake = bump(t, 0.55, 0.16);
}

// why it matters
const cubes = new THREE.InstancedMesh(new RoundedBoxGeometry(1, 1, 1, 2, 0.12), stuff(C.amber), 5 * 8 * 3);
cubes.castShadow = true; cubes.frustumCulled = false; world.add(cubes);
type("You pay ₹18,000 of GST.", { from: at("why") + 0.12, to: at("why", "back") - 0.05, y: 110, size: 150, center: true, color: C.navy });
type("You get it back,", { from: at("why", "back"), to: at("why", "dont") - 0.05, y: 80, size: 150, center: true, color: C.navy });
type("if they report the bill.", { from: at("why", "report") - 0.35, to: at("why", "dont") - 0.05, y: 225, size: 110, center: true, color: C.navy });
type("If they don't:", { from: at("why", "dont"), to: at("why", "gone") - 0.05, y: 110, size: 150, center: true, color: C.navy });
type("It's gone.", { from: at("why", "gone") - 0.02, to: at("match"), y: 90, size: 240, center: true, wide: 125, cut: true });
const face = (text, color, w, h, px, sub) => {
  const c = Object.assign(document.createElement("canvas"), { width: w * 400, height: h * 400 }), g = c.getContext("2d");
  g.fillStyle = color; g.textAlign = "center"; g.textBaseline = "middle";
  g.font = `750 ${px}px Anek`; g.fillText(text, c.width / 2, c.height * (sub ? 0.6 : 0.54));
  if (sub) { g.font = `600 ${px * 0.5}px Anek`; g.fillText(sub, c.width / 2, c.height * 0.27); }
  const map = new THREE.CanvasTexture(c); map.colorSpace = THREE.SRGBColorSpace; map.anisotropy = 16;
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map, transparent: true }));
  mesh.position.z = DEEP / 2 + 0.004;
  return mesh;
};
const goodsFace = face("₹1,00,000", "#ffffff", 1.2, 0.7, 88, "Goods"), gstFace = face("₹18,000", C.navy, 0.5, 0.7, 44, "GST");
hero.body.add(goodsFace); hero.tip.add(gstFace);
function why(t) {
  const s = at("why"), g = at("why", "gone"), u = back(part(t, s - 0.05, 0.6));
  const hop = go(t, at("why", "back") - 0.05, 0.55, inOut), stay = go(t, at("why", "dont") - 0.1, 0.4, inOut);
  hero.visible = true;
  hero.scale.setScalar(5.6);
  hero.position.set(0, -1.35, mix(14, 0.8, u));
  hero.rotation.set(0.06, mix(1.6, -0.12, u) + Math.sin((t - s) * 1.2) * 0.05, 0);
  const away = hop * (1 - stay);
  hero.body.position.x = BODY.x + away * 0.14;
  hero.tip.position.set(TIP.x - hop * 0 + away * 0.16, Math.sin(hop * Math.PI) * 0.35 + away * 0.05, away * 0.5);
  hero.tip.rotation.z = t > at("why", "dont") && t < g ? Math.sin(t * 24) * 0.02 : 0;
  hero.tip.visible = t < g;
  look.shake = t > at("why", "dont") && t < g ? 0.04 : bump(t, g, 0.4) + bump(t, s + 0.3, 0.12);
  look.z = mix(20, 18.5, part(t, s, 6));
  cubes.visible = t >= g;
  if (cubes.visible) {
    const d = t - g, S = 5.6;
    hero.updateMatrixWorld();
    for (let n = 0; n < cubes.count; n++) {
      const i = n % 5, j = Math.floor(n / 5) % 8, k = Math.floor(n / 40);
      v.set(TIP.x + (i - 2) * 0.1, (j - 3.5) * 0.1, (k - 1) * 0.1).applyMatrix4(hero.matrixWorld);
      const vx = (i - 2) * 1.6 + (chance(n) - 0.25) * 9, vy = (j - 3) * 0.9 + chance(n + 1) * 7, vz = 2 + chance(n + 2) * 9;
      v.x += vx * d; v.y += vy * d - 11 * d * d; v.z += vz * d;
      q.setFromEuler(turn.set(d * 9 * (chance(n) - 0.5), d * 9 * (chance(n + 5) - 0.5), 0));
      cubes.setMatrixAt(n, m4.compose(v, q, size.setScalar(0.1 * S * 0.97)));
    }
    cubes.instanceMatrix.needsUpdate = true;
  }
}

// split the payment
const glass = new THREE.Mesh(new RoundedBoxGeometry(1, 1, 1, 4, 0.08), new THREE.MeshPhysicalMaterial({ color: "#8fb0ff", transparent: true, opacity: 0.3, roughness: 0.05, clearcoat: 1, depthWrite: false }));
world.add(glass);
type("Goods: paid now", { from: at("split", "pays") + 0.05, to: endOf("split"), x: 130, y: 120, size: 120, color: C.blue });
type("GST: held", { from: at("split", "holds"), to: endOf("split"), right: 130, y: 120, size: 120, color: "#b26f00" });
type("until the supplier reports it", { from: at("split", "risk") - 0.5, to: endOf("split"), right: 134, y: 245, size: 44, color: C.navy, small: true });
function split(t) {
  const s = at("split"), p = at("split", "pays"), h = at("split", "holds"), fly = part(t, p + 0.1, 0.65);
  hero.visible = true;
  hero.scale.setScalar(4.6);
  hero.position.set(mix(0, 0, 1), -1.2, 0.8);
  hero.rotation.set(0.05, -0.1, 0);
  const open = back(part(t, s + 0.05, 0.4));
  hero.body.position.set(BODY.x - open * 0.12 - Math.sin(clamp(fly * 3) * Math.PI / 2) * 0.12 * (fly > 0 ? 1 : 0), 0, 0);
  const land = inOut(fly);
  hero.body.position.x = mix(hero.body.position.x, -1.08, land);
  hero.body.rotation.y = Math.sin(land * Math.PI) * 0.5;
  hitStamp(t, "paid", p + 0.95, -3.4, -3.0, 2.6, -0.1);
  hero.tip.visible = true;
  const slide = go(t, h - 0.35, 0.5, inOut);
  hero.tip.position.set(TIP.x + open * 0.12 + slide * 0.12, mix(0, -0.02, slide), 0);
  glass.visible = t > h - 0.1;
  const drop = back(part(t, h - 0.1, 0.45));
  hero.tip.getWorldPosition(v);
  glass.position.set(v.x, mix(12, v.y, drop), v.z);
  glass.rotation.copy(hero.rotation);
  glass.scale.set(4.6 * 0.72, 4.6 * 1.02, 4.6 * 0.6);
  look.shake = bump(t, h + 0.15, 0.2);
  look.z = 19;
}

// the demo company
type("200 invoices", { from: at("wall", "all") - 0.25, to: at("wall", "holding") - 0.3, y: 420, size: 260, center: true, wide: 125 });
type("30 on hold", { from: at("wall", "holding") + 0.3, to: at("wall", "stopped") - 0.05, x: 110, y: 660, size: 140, color: "#ffd27d" });
type("24 stopped", { from: at("wall", "stopped"), to: endOf("wall"), x: 110, y: 110, size: 130 });
type("Demo company, made-up data", { from: at("wall", "holding"), to: endOf("wall"), x: 112, y: 990, size: 32, small: true });
function company(t) {
  const h = at("wall", "holding"), s = at("wall", "stopped"), u = go(t, h - 0.35, 0.7), w = go(t, s - 0.15, 0.6);
  if (t > h - 0.35 && w < 1) show(pics.held, mix(-20, -3.6, u) - w * 16, 1.75, 1.6, 7.9, mix(0.9, 0.16, u) + (t - h) * 0.02, 0, 0);
  if (t > s - 0.15) show(pics.stopped, mix(-18, -3.65, w), -0.75, 1.8, 7.9, mix(0.9, 0.16, w) + (t - s) * 0.015, 0, 0);
  look.z = t < h - 0.4 ? mix(21, 18, go(t, at("wall"), 2.6, inOut)) : 19;
  look.shake = bump(t, s, 0.14);
}

// AI suggests, code checks
type("Rules settle 195 of 200", { from: at("ai") + 0.12, to: at("ai", "unclear") - 0.05, y: 120, size: 130, center: true });
type("This one is unclear", { from: at("ai", "unclear"), to: at("ai", "ai") - 0.03, y: 120, size: 130, center: true });
type("AI suggests", { from: at("ai", "ai"), to: at("ai", "failed") - 0.1, x: 110, y: 90, size: 130, color: "#8fb0ff" });
type("Code checks", { from: at("ai", "code"), to: at("ai", "failed") - 0.1, right: 110, y: 90, size: 130, color: "#6fe3ad" });
type("1 check failed", { from: at("ai", "failed"), to: endOf("ai"), x: 110, y: 100, size: 104, color: "#ff9aac" });
type("a person decides", { from: at("ai", "person") - 0.4, to: endOf("ai"), right: 110, y: 100, size: 104, color: "#c9b2ff" });
const stamps = {};
function stamp(key, text, color, w = 3.4) {
  const g = new THREE.Group(), plate = solid(new RoundedBoxGeometry(w, 1.05, 0.22, 4, 0.1), stuff(color));
  const words = face(text, "#ffffff", w, 1, 250);
  words.position.z = 0.115; g.add(plate, words); g.visible = false; world.add(g);
  stamps[key] = g;
}
stamp("paid", "Paid", C.green, 2.5); stamp("key", "Key 0042", C.purple, 4); stamp("ten", "10 of 10", C.green); stamp("one", "Refused", C.red); stamp("asha", "Asha", C.navy, 2.5); stamp("vikram", "Vikram", C.navy, 3);
const hitStamp = (t, key, when, x, y, z, tilt = -0.12) => {
  const g = stamps[key], u = part(t, when - 0.12, 0.2);
  g.visible = u > 0;
  g.position.set(x, y, mix(z + 7, z, u * u));
  g.rotation.set(0, 0, tilt);
  g.scale.setScalar(mix(1.6, 1, u));
};
function ai(t) {
  const a = at("ai", "ai"), c = at("ai", "code"), p = at("ai", "passed"), f = at("ai", "failed");
  look.z = 19;
  if (t < a - 0.1) return;
  const u = go(t, a - 0.1, 0.6), over = go(t, f - 0.2, 0.55);
  const TOP = 0.335, rows = [0.42, 0.535, 0.63, 0.72, 0.82];
  const shown = t < c ? TOP : [TOP, ...rows][Math.min(5, 1 + Math.floor((t - c) / ((p - c) / 5)))];
  const step = t < c ? 0 : ((t - c) / ((p - c) / 5)) % 1;
  reveal(pics.asked, t > p + 0.15 ? mix(0.82, 1, go(t, p + 0.15, 0.2)) : shown + (t < p ? step * 0.01 : 0));
  if (over < 1) show(pics.asked, -over * 22, mix(-11, -0.95, u), 1.4, 14.2, mix(0.5, -0.05, u) + (t - a) * 0.012, mix(-0.6, 0, u));
  hitStamp(t, "ten", p + 0.35, 5 - over * 22, -3.6, 2.3);
  if (t > f - 0.2) {
    show(pics.refused, mix(22, 0, over), -0.95, 1.5, 14.2, mix(-0.6, 0.05, over) - (t - f) * 0.01);
    hitStamp(t, "one", f + 0.3, 5, -3.7, 2.4);
  }
  look.shake = bump(t, p + 0.42, 0.16) + bump(t, f + 0.38, 0.22);
}

// approvals
type("Nothing is paid without a person.", { from: at("approve") + 0.12, to: at("approve", "big") - 0.05, y: 80, size: 118, center: true });
type("Big payments need two.", { from: at("approve", "big"), to: endOf("approve"), y: 80, size: 118, center: true });
const cursor = document.getElementById("cursor");
function approve(t) {
  const s = at("approve"), yes = at("approve", "approval"), two = at("approve", "two");
  const u = go(t, s - 0.05, 0.55), pic = t < yes ? pics.first : t < two ? pics.second : pics.both;
  show(pic, 0, mix(-12, -1.15, u) , 1.2, 12.4 * (1 - 0.018 * (bump(t, yes, 1) + bump(t, two, 1))), Math.sin((t - s) * 0.9) * 0.05, mix(-0.7, 0, u));
  hitStamp(t, "asha", yes + 0.12, 4.2, 0.1, 1.9, 0.08);
  hitStamp(t, "vikram", two + 0.05, 4.4, -1.5, 2.1, -0.06);
  look.z = 19;
  look.shake = bump(t, yes + 0.2, 0.12) + bump(t, two + 0.13, 0.2);
}
function drawCursor(t) {
  const s = at("approve"), yes = at("approve", "approval"), seen = t > s + 0.35 && t < at("approve", "two") + 0.05;
  cursor.style.display = seen ? "" : "none";
  if (!seen) return;
  const pic = pics.first;
  // the Approve button's place in the picture
  v.set((775 - 651) / pic.px - 0.5, pic.shape / 2 - (486 - 92) / pic.px, 0).applyMatrix4(pic.matrixWorld).project(camera);
  const x = (v.x + 1) * W / 2, y = (1 - v.y) * H / 2, u = go(t, s + 0.35, yes - s - 0.5, inOut);
  cursor.style.transform = `translate(${mix(1500, x, u) - 12}px, ${mix(1060, y, u) - 6}px) scale(${1 - bump(t, yes - 0.05, 0.35)})`;
}

// the bank goes quiet
const bank = new THREE.Group();
{
  const dark = stuff(C.navy), base = solid(new RoundedBoxGeometry(3.2, 0.4, 1, 3, 0.08), dark), top = solid(new RoundedBoxGeometry(3.2, 0.4, 1, 3, 0.08), dark);
  base.position.y = -1.3; top.position.y = 0.95;
  const roof = new THREE.Shape([[-1.8, 0], [1.8, 0], [0, 1]].map((p) => new THREE.Vector2(...p)));
  const peak = solid(new THREE.ExtrudeGeometry(roof, { depth: 0.9, bevelEnabled: true, bevelSize: 0.06, bevelThickness: 0.05 }), dark);
  peak.position.set(0, 1.2, -0.45);
  bank.add(base, top, peak);
  for (let n = 0; n < 4; n++) { const c = solid(new THREE.CylinderGeometry(0.2, 0.2, 1.9, 24), stuff(C.white)); c.position.set((n - 1.5) * 0.8, -0.18, 0); bank.add(c); }
}
world.add(bank);
const tile = new THREE.Group();
{
  const plate = solid(new RoundedBoxGeometry(3, 3, 0.7, 5, 0.32), stuff(C.navy)), a = solid(bodyShape, stuff(C.sky)), b = solid(tipShape, stuff(C.amber));
  a.position.set(BODY.x, 0, 0.42); b.position.set(TIP.x, 0, 0.42);
  tile.add(plate, a, b);
}
world.add(tile);
const dots = new THREE.InstancedMesh(new THREE.SphereGeometry(0.09, 12, 8), new THREE.MeshBasicMaterial(), 60);
dots.frustumCulled = false; world.add(dots);
const ping = new THREE.Mesh(new THREE.TorusGeometry(1, 0.06, 12, 60), new THREE.MeshBasicMaterial({ color: C.blue }));
world.add(ping);
const pay = bigBlock();
type("The bank goes quiet.", { from: at("bank", "quiet") - 0.05, to: at("bank", "next") - 0.02, y: 110, size: 150, center: true });
type("Next run: look it up first", { from: at("bank", "next"), to: at("bank", "went") - 0.05, y: 110, size: 130, center: true, color: C.navy });
type("If it went through:", { from: at("bank", "went") - 0.02, to: endOf("bank"), x: 110, y: 90, size: 100, color: C.navy });
type("never sent again.", { from: at("bank", "never") - 0.05, to: endOf("bank"), x: 110, y: 195, size: 100, color: "#0b7a4b" });
type("If it didn't:", { from: at("bank", "didnt") - 0.05, to: endOf("bank"), right: 110, y: 90, size: 100, color: C.navy });
type("sent then.", { from: at("bank", "goes") - 0.05, to: endOf("bank"), right: 110, y: 195, size: 100, color: C.blue });
function bankScene(t) {
  const s = at("bank"), quiet = at("bank", "quiet"), next = at("bank", "next"), looks = at("bank", "looks"), goes = at("bank", "goes");
  const u = back(part(t, s - 0.02, 0.5));
  tile.visible = bank.visible = dots.visible = pay.visible = true;
  tile.position.set(mix(-16, -6.6, u), -1.4, 0.4); tile.rotation.set(0.05, 0.25, 0);
  bank.position.set(mix(16, 6.6, u), -1.35, 0.3); bank.rotation.set(0.05, -0.25, 0);
  const silent = t >= quiet && t < looks;
  for (let n = 0; n < 60; n++) {
    const x = mix(-4.7, 4.6, n / 59), y = -1.4 + (silent ? Math.sin(n * 2.1) * 0.02 : 0), missing = silent && Math.abs(n - 32) < 9;
    dots.setMatrixAt(n, m4.compose(v.set(x, y, 0), q.identity(), size.setScalar(missing ? 0.0001 : 1)));
    const flow = (n / 60 - t * 1.6) % 1, hot = ((flow + 2) % 1) < 0.25;
    dots.setColorAt(n, silent ? tones.slate : hot ? tones.blue : tones.grey);
  }
  dots.instanceMatrix.needsUpdate = dots.instanceColor.needsUpdate = true;
  const x = t < quiet ? mix(-4.4, 0.35, out(part(t, s + 0.25, quiet - s - 0.2))) : 0.35;
  const send = go(t, goes, 0.55, inOut), fall = go(t, next, 0.35, inOut);
  pay.scale.setScalar(1.15);
  pay.position.set(t < goes - 0.1 ? x : mix(-4.4, 5.2, send), -1.4 + (silent ? Math.sin(t * 9) * 0.05 : 0), 0.5);
  pay.rotation.set(0, silent ? Math.sin(t * 7) * 0.25 : 0, 0);
  if (t >= next && t < goes - 0.1) pay.scale.setScalar(1.15 * (1 - fall) + 0.0001);
  if (send >= 1) pay.visible = false;
  const went = at("bank", "went"), didnt = at("bank", "didnt"), arrived = t >= went - 0.1 && t < didnt - 0.05;
  if (arrived) {
    pay.position.x = 3.1;
    pay.scale.setScalar(1.5 * back(part(t, went - 0.1, 0.35)) * (1 - go(t, didnt - 0.3, 0.25)) + 0.0001);
  }
  pay.body.material.color.set(arrived ? C.green : silent && t < next ? C.grey : C.blue);
  const trip = part(t, looks - 0.05, 1.3), there = trip < 0.5 ? trip * 2 : 2 - trip * 2;
  ping.visible = trip > 0 && trip < 1;
  ping.position.set(mix(-4.6, 4.6, inOut(there)), -1.4, 0.9);
  ping.scale.setScalar(0.5 + 0.12 * Math.sin(t * 20)); ping.rotation.y = 0.5;
  ping.material.color.set(trip < 0.5 ? C.blue : C.green);
  bank.position.y += bump(t, looks + 0.6, 0.25);
  look.z = 20;
  look.shake = bump(t, quiet, 0.3);
}

// crash test
type("Crashed on purpose", { from: at("crash", "crashed") - 0.1, to: at("crash", "zero") - 0.1, y: 110, size: 150, center: true, wide: 120 });
type("100 test runs, 131 failures injected, simulated bank", { from: at("crash", "hundred") - 0.1, to: endOf("crash"), y: 975, size: 40, center: true, small: true, step: 0.02 });
type("0 paid twice", { from: at("crash", "zero") - 0.05, to: endOf("crash"), y: 70, size: 250, center: true, wide: 125 });
function crash(t) {
  const c = at("crash", "crashed"), z = at("crash", "zero");
  look.z = 19;
  look.shake = t > c && t < z - 0.1 ? 0.07 : bump(t, z, 0.22);
}

// a month later
type("One month later", { from: at("later") + 0.1, to: at("later", "clear") - 0.05, y: 100, size: 170, center: true, color: C.navy, wide: 120 });
type("Held GST, checked again", { from: at("later", "again"), to: at("later", "clear") - 0.05, y: 290, size: 84, center: true, color: C.navy });
type("15 still held", { from: at("later", "clear") + 0.35, to: endOf("later"), x: 190, y: 905, size: 80, color: C.navy });
type("15 clear", { from: at("later", "clear") + 0.1, to: at("later", "ready") - 0.05, right: 250, y: 905, size: 80, color: "#07603a" });
type("₹1,34,321 ready", { from: at("later", "ready"), to: endOf("later"), right: 110, y: 895, size: 100, color: "#07603a" });
function month(t) {
  const c = at("later", "clear"), r = at("later", "ready"), u = go(t, c - 0.1, 0.6), near = go(t, r - 0.1, 0.6, inOut);
  if (t > c - 0.1) show(pics.later, 0, mix(12, 2.75, u), 1.6 + near * 1.1, 13.4, Math.sin((t - c) * 0.8) * 0.04, mix(0.6, 0.02, u));
  pics.later.castShadow = false;
  look.z = 20;
  look.shake = bump(t, r + 0.1, 0.12);
}

// the final test
type("0 of 200 right", { from: at("score", "unseen") - 0.1, to: at("score", "slipped") - 0.08, y: 100, size: 210, center: true, wide: 122,
  live: (t) => Math.round(198 * go(t, at("score", "unseen") + 0.3, at("score", "right") - at("score", "unseen"), (x) => x)) });
type("Invoices it had never seen", { from: at("score", "unseen"), to: at("score", "slipped") - 0.08, y: 325, size: 52, center: true, small: true, color: "#b9c9ea" });
type("One slipped through", { from: at("score", "slipped"), to: endOf("score"), y: 90, size: 170, center: true, wide: 118 });
type("₹8,834 of GST, paid too early", { from: at("score", "early"), to: endOf("score"), y: 285, size: 84, center: true, color: "#ffc7d1" });
function final(t) {
  look.z = 19;
  look.shake = bump(t, at("score", "slipped") + 0.2, 0.22) + bump(t, at("score", "right"), 0.1);
}

// close
for (const [cue, next, text] of [["suggests", "checks", "AI suggests."], ["checks", "decide", "Code checks."], ["decide", "logo", "You decide."]])
  type(text, { from: at("close", cue) - 0.06, to: at("close", next) - 0.06, y: 415, size: 262, center: true, wide: 122, cut: true, step: 0.08 });
type("PakkaPay", { from: at("close", "logo") + 0.2, to: endOf("close") + 1, y: 545, size: 210, center: true, wide: 122 });
type("Make it pakka, before you pay.", { from: at("close", "pakka") - 0.5, to: endOf("close") + 1, y: 760, size: 74, center: true, color: "#ffd27d", wide: 104 });
type("Student project on made-up data. Not tax advice. Not linked to Razorpay.", { from: at("close", "pakka") + 0.7, to: endOf("close") + 1, y: 920, size: 34, center: true, small: true, step: 0.015, color: "#c3d2ec" });
type("Voice made with AI by ElevenLabs (elevenlabs.io)", { from: at("close", "pakka") + 0.9, to: endOf("close") + 1, y: 968, size: 34, center: true, small: true, step: 0.015, color: "#c3d2ec" });
function close(t) {
  const l = at("close", "logo"), u = back(part(t, l - 0.15, 0.55));
  hero.visible = t > l - 0.15;
  hero.scale.setScalar(2.9 * clamp(u, 0.001, 2));
  hero.position.set(0, 1.75, 1);
  hero.rotation.set(-0.08, mix(3.4, -0.2, u) + Math.sin((t - l) * 0.9) * 0.12, 0);
  hero.body.position.set(BODY.x, 0, 0); hero.tip.position.set(TIP.x, 0, 0); hero.tip.visible = true;
  look.z = mix(20, 19, part(t, l, 5));
  look.shake = bump(t, l + 0.15, 0.2) + ["suggests", "checks", "decide"].reduce((s, c) => s + bump(t, at("close", c), 0.14), 0);
}

// how a bill is checked
const ink = { color: C.navy };
type("Checked by hand today", { from: at("match", "hand"), to: at("match", "month") - 0.1, y: 430, size: 142, center: true, ...ink });
type("Your books", { from: at("match", "month"), to: at("match", "three") - 0.15, x: 165, y: 130, size: 84, column: true, ...ink });
type("The GST portal's list", { from: at("match", "list") - 0.4, to: at("match", "three") - 0.15, x: 1114, y: 137, size: 66, column: true, color: C.blue });
type("not reported", { from: at("match", "compares") + 2.5, to: at("match", "three") - 0.15, x: 1090, y: 716, size: 56, color: C.red });
type("One of three answers", { from: at("match", "three"), to: endOf("match"), y: 110, size: 140, center: true });
for (const [n, cue, text, color] of [[0, "full", "Pay in full", "#6fe3ad"], [1, "hold", "Hold the GST", "#ffd27d"], [2, "stop", "Stop and ask", "#ff9aac"]])
  type(text, { from: at("match", cue), to: endOf("match"), x: n * 640, y: 790, size: 84, color, column: true });
function match(t) { look.z = 19; }

// what the AI may not do, and what the checks are
type("The AI can only read.", { from: at("limits") + 0.5, to: at("limits", "code") - 0.1, y: 100, size: 150, center: true, color: "#d9c9ff" });
type("Can't approve", { from: at("limits", "approve") - 0.1, to: at("limits", "code") - 0.1, x: 150, y: 880, size: 104 });
type("Can't pay", { from: at("limits", "pay") - 0.1, to: at("limits", "code") - 0.1, right: 150, y: 880, size: 104 });
type("The checks are ordinary code", { from: at("limits", "code"), to: endOf("limits"), y: 90, size: 116, center: true, color: "#6fe3ad" });
for (const [n, cue, text] of [[0, "real", "The bill is real"], [1, "supplier", "The supplier is right"], [2, "amounts", "The amounts add up"]])
  type(text, { from: at("limits", cue) - 0.1, to: endOf("limits"), x: 590, y: 270 + n * 222, size: 120 });
function limits(t) {
  const s = at("limits"), leave = go(t, at("limits", "code") - 0.35, 0.7, inOut), u = back(part(t, s, 0.8));
  look.z = 19;
  if (leave >= 1) return;
  hero.visible = glass.visible = true;
  hero.body.material.color.set(C.purple);
  hero.scale.setScalar(3.6 * (1 - leave) + 0.001);
  hero.position.set(0, mix(-9, -0.5, u), 0.6);
  hero.rotation.set(0.05, Math.sin((t - s) * 0.9) * 0.2, 0);
  glass.position.copy(hero.position); glass.rotation.copy(hero.rotation);
  glass.scale.set(9.2, 4.4, 2.6).multiplyScalar(1 - leave + 0.001);
}

// one payment, one key
type("Never pay twice", { from: at("key", "worst"), to: at("key", "own") - 0.35, y: 110, size: 170, center: true });
type("Every payment has its own key", { from: at("key", "own") - 0.1, to: at("key", "once") - 0.3, y: 110, size: 120, center: true });
type("One key pays once", { from: at("key", "once") - 0.05, to: endOf("key"), y: 110, size: 170, center: true, color: "#6fe3ad" });
function key(t) {
  const s = at("key"), own = at("key", "own"), once = at("key", "once"), u = back(part(t, s + 0.1, 0.8));
  const aside = go(t, once - 0.4, 0.8, inOut), come = go(t, once - 0.1, 0.7, inOut), away = go(t, once + 0.75, 0.9);
  look.z = 19;
  hero.visible = true;
  hero.scale.setScalar(3.4);
  hero.position.set(mix(0, 3.6, aside), mix(-10, -0.9, u), 0.5);
  hero.rotation.set(0.05, -0.12 + Math.sin((t - s) * 0.8) * 0.1, 0);
  hitStamp(t, "key", own + 0.3, mix(0.2, 3.8, aside), -3.0, 2.2, -0.05);
  if (t > once - 0.1) {
    // the same payment, sent again with the same key, is turned back
    pay.visible = true;
    pay.body.material.color.set(away > 0.05 ? C.grey : C.blue);
    pay.scale.setScalar(2.6);
    pay.position.set(mix(-14, -4.0, come) - away * 1.1, -0.9, 0.5);
    pay.rotation.set(0.05, -0.12, away * 0.1);
    hitStamp(t, "one", once + 0.75, -5.1, -3.0, 2.2, 0.06);
  }
  look.shake = bump(t, own + 0.3, 0.2) + bump(t, once + 0.75, 0.3);
}

// what went wrong, and the fix
type("What went wrong", { from: at("learn", "wrong"), to: at("learn", "same") - 0.3, y: 110, size: 160, center: true });
type("Same price", { from: at("learn", "same") - 0.1, to: at("learn", "rules") - 0.1, x: 200, y: 110, size: 130 });
type("Different bill", { from: at("learn", "different") - 0.1, to: at("learn", "rules") - 0.1, right: 180, y: 110, size: 130, color: "#ff9aac" });
type("The rules alone: 198, none slipped", { from: at("learn", "rules"), to: at("learn", "fixed") - 0.35, y: 120, size: 108, center: true });
type("Fixed: the date must match too", { from: at("learn", "fixed"), to: at("learn", "nothing") - 0.2, y: 120, size: 116, center: true, color: "#9ff0cb" });
type("Second test: ₹0 too early", { from: at("learn", "nothing"), to: endOf("learn"), y: 80, size: 130, center: true, color: "#9ff0cb" });
type("The first score is the honest one: I had seen this mistake by the second.", { from: at("learn", "first"), to: endOf("learn"), y: 985, size: 44, center: true, small: true, step: 0.02 });
for (const [side, name, day] of [["x", "PSP00202", "1 June"], ["right", "PSP00212", "4 June"]]) {
  type(name, { from: at("learn", "same") - 0.2, to: endOf("learn"), [side]: 330, y: 770, size: 78 });
  type(day, { from: at("learn", "different") - 0.2, to: endOf("learn"), [side]: 420, y: 860, size: 62, color: "#ffd27d" });
}
const price = [face("₹49,077", "#ffffff", 1.2, 0.7, 88, "Goods"), face("₹8,834", C.navy, 0.5, 0.7, 48, "GST"), face("₹49,077", "#ffffff", 1.2, 0.7, 88, "Goods"), face("₹8,834", C.navy, 0.5, 0.7, 48, "GST")];
hero.body.add(price[0]); hero.tip.add(price[1]); pay.body.add(price[2]); pay.tip.add(price[3]);
function learn(t) {
  const s = at("learn"), again = at("learn", "again");
  look.z = 19;
  [hero, pay].forEach((block, n) => {
    const u = back(part(t, s + 0.15 + n * 0.25, 0.8));
    block.visible = true;
    block.scale.setScalar(3.2);
    block.position.set(n ? 4.6 : -4.6, mix(-10, -0.2, u), 0.5);
    block.rotation.set(0.04, (n ? -0.14 : 0.14) + Math.sin((t - s) * 0.7 + n) * 0.06, 0);
  });
  pay.body.material.color.set(t >= at("learn", "different") - 0.1 ? (t >= again + 0.4 ? C.grey : C.red) : C.blue);
  hitStamp(t, "one", again + 0.4, 4.9, 1.35, 2.3, 0.07);
  look.shake = bump(t, again + 0.4, 0.2);
}

// what it is for, what it is not yet, and what comes next
type("Proof", { from: at("next", "proof") - 0.1, to: at("next", "made") - 0.2, x: 110, y: 240, size: 190, ...ink, wide: 122 });
type("beside every payment", { from: at("next", "proof") + 0.5, to: at("next", "made") - 0.2, x: 114, y: 445, size: 52, ...ink });
for (const [n, cue, text, color] of [[0, "paid", "Paid", "#0b7a4b"], [1, "held", "Held", "#a36200"], [2, "stopped", "Stopped", C.red]])
  type(text, { from: at("next", cue) - 0.1, to: at("next", "made") - 0.2, x: 114, y: 560 + n * 110, size: 96, color });
type("Made-up data today", { from: at("next", "made"), to: at("next", "step") - 0.15, y: 340, size: 140, center: true });
type("RazorpayX: not live yet", { from: at("next", "live") - 0.5, to: at("next", "step") - 0.15, y: 540, size: 140, center: true, color: "#cfe0ff" });
type("Next: one real business", { from: at("next", "step"), to: endOf("next"), y: 430, size: 160, center: true, wide: 118 });
function next(t) {
  const s = at("next"), u = go(t, s + 0.2, 1), leave = go(t, at("next", "made") - 0.5, 0.8, inOut);
  look.z = 19;
  if (leave < 1) { reveal(pics.asked, 1); show(pics.asked, mix(20, 3.3, u) + leave * 20, -0.2, 1.2, 10.4, -0.2 + (t - s) * 0.012, 0.02); }
}

const acts = { match, limits, key, learn, next, hook, why, split, wall: company, ai, approve, bank: bankScene, crash, later: month, score: final, close };
const props = [hero, pay, cubes, glass, bank, tile, dots, ping, ...Object.values(pics), ...Object.values(stamps)];

function set(t) {
  for (const p of props) p.visible = false;
  hero.body.rotation.set(0, 0, 0); hero.tip.rotation.set(0, 0, 0);
  hero.body.position.set(BODY.x, 0, 0); hero.tip.position.set(TIP.x, 0, 0); hero.tip.visible = true;
  Object.assign(look, { x: 0, y: 0, z: 20, tx: 0, ty: 0, roll: 0, shake: 0 });
  const name = order.findLast((n) => t >= at(n)) ?? order[0];
  goodsFace.visible = gstFace.visible = name === "why" || name === "split";
  for (const p of price) p.visible = name === "learn";
  hero.body.material.color.set(C.blue); pay.body.material.color.set(C.blue);
  pay.body.rotation.set(0, 0, 0);
  acts[name](t);
  drawWall(t);
  drawBlocks(t);
  const s = look.shake * 0.22; // a calm film: only a hint of each knock
  camera.position.set(look.x + Math.sin(t * 0.7) * 0.35 + Math.sin(t * 83) * s, look.y + Math.cos(t * 0.6) * 0.2 + Math.cos(t * 97) * s, look.z);
  camera.lookAt(look.tx, look.ty, 0);
  camera.rotateZ(Math.sin(t * 91) * s * 0.03);
}

const screen = Object.assign(document.createElement("canvas"), { width: W, height: H });
document.body.prepend(screen);
const paint = screen.getContext("2d", { alpha: false });
window.seek = (t) => {
  for (let n = 0; n < BLUR; n++) {
    set(Math.max(0, t - SHUTTER * (n / BLUR)));
    renderer.render(world, camera);
    paint.globalAlpha = 1 / (n + 1);
    paint.drawImage(renderer.domElement, 0, 0);
  }
  drawType(t);
  drawCursor(t);
};
window.plan = plan;
window.seek(0);
document.body.dataset.ready = "1";
