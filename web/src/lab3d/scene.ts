/** The 3D lab. Plain three.js: React gives it data with setItems() and hears back through callbacks.
 *  Every value shown comes from the server; nothing here is simulated. */
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

export type State = "ok" | "warning" | "critical" | "blocked" | "offline";
export type Item = {
  id: string; kind: "pc" | "server" | "device"; zone: string; name: string; sub: string; state: State; online: boolean;
  cpu?: number; mem?: number; disk?: number; temp?: number | null; rate: number; score?: number | null;
  /** What a thing without an agent looks like: computer, phone, printer, router, camera, nas, tv. */
  model?: string;
  /** Who is there right now; the figure on the chair is only drawn for a real person. */
  person?: string;
};
export type Layer = "traffic" | "heat" | "score" | "labels";
type Zone = { key: string; x: number; z: number; w: number; d: number };
type Node = { item: Item; group: THREE.Group; ring: THREE.Mesh<THREE.RingGeometry, THREE.MeshBasicMaterial>; hit: THREE.Mesh; screen?: { ctx: CanvasRenderingContext2D; tex: THREE.CanvasTexture }; person?: THREE.Group; fan?: THREE.Mesh; at: THREE.Vector3; label: THREE.Sprite; link?: { curve: THREE.QuadraticBezierCurve3; line: THREE.Line; dot: THREE.Mesh; t: number }; heat?: THREE.Mesh; aura?: THREE.Mesh };

export const COLORS: Record<State, string> = { ok: "#10b981", warning: "#f59e0b", critical: "#f43f5e", blocked: "#d946ef", offline: "#64748b" };
const FONT = '"Noto Sans Khmer Variable", system-ui, sans-serif';
const STEP = { x: 2.9, z: 2.9 };

function canvasTexture(w: number, h: number, draw: (c: CanvasRenderingContext2D) => void) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const ctx = c.getContext("2d")!;
  draw(ctx);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return { ctx, tex };
}

const tiled = (t: THREE.Texture, x: number, y: number) => {
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(x, y);
  return t;
};

const wood = () => canvasTexture(256, 256, (c) => {
  for (let y = 0; y < 256; y += 3) {
    const v = 92 + Math.sin(y * 0.4) * 16 + Math.random() * 12;
    c.fillStyle = `rgb(${v + 38},${v + 4},${v - 26})`;
    c.fillRect(0, y, 256, 3);
  }
}).tex;

const carpet = (base: string) => canvasTexture(256, 256, (c) => {
  c.fillStyle = base;
  c.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 1800; i++) {
    c.fillStyle = Math.random() > 0.5 ? "rgba(255,255,255,.05)" : "rgba(0,0,0,.08)";
    c.fillRect(Math.random() * 256, Math.random() * 256, 2, 2);
  }
  c.strokeStyle = "rgba(0,0,0,.35)";
  c.lineWidth = 2;
  for (const [x, y] of [[0, 0], [128, 0], [0, 128], [128, 128]]) c.strokeRect(x, y, 128, 128);
}).tex;

const raised = () => canvasTexture(256, 256, (c) => {
  c.fillStyle = "#24324a";
  c.fillRect(0, 0, 256, 256);
  c.fillStyle = "#0b111b";
  for (let i = 0; i <= 256; i += 64) {
    c.fillRect(i - 2, 0, 4, 256);
    c.fillRect(0, i - 2, 256, 4);
  }
  for (let x = 74; x < 184; x += 10) for (let y = 74; y < 184; y += 10) c.fillRect(x, y, 4, 4);
}).tex;

function drawScreen(c: CanvasRenderingContext2D, i: Item) {
  const tint = COLORS[i.state];
  c.fillStyle = i.online ? "#0f172a" : "#05070b";
  c.fillRect(0, 0, 256, 144);
  if (!i.online) return;
  c.fillStyle = tint;
  c.fillRect(0, 0, 256, 24);
  c.fillStyle = "#fff";
  c.font = `700 15px ${FONT}`;
  c.fillText(i.name.slice(0, 26), 8, 17);
  [["CPU", i.cpu], ["RAM", i.mem], ["Disk", i.disk]].forEach(([name, v], n) => {
    const y = 48 + n * 32, value = Math.round((v as number) ?? 0);
    c.fillStyle = "#cbd5e1";
    c.font = `600 15px ${FONT}`;
    c.fillText(name as string, 10, y + 5);
    c.fillStyle = "#1e293b";
    c.fillRect(56, y - 8, 140, 15);
    c.fillStyle = value > 90 ? COLORS.critical : value > 75 ? COLORS.warning : "#22d3ee";
    c.fillRect(56, y - 8, 1.4 * value, 15);
    c.fillStyle = "#f8fafc";
    c.fillText(`${value}%`, 204, y + 5);
  });
}

function drawRack(c: CanvasRenderingContext2D, i: Item) {
  c.fillStyle = "#0c121b";
  c.fillRect(0, 0, 128, 256);
  for (let u = 0; u < 16; u++) {
    const y = 8 + u * 15;
    c.fillStyle = u % 4 ? "#141d2b" : "#27354b";
    c.fillRect(6, y, 116, 12);
    c.fillStyle = "#05080d";
    for (let b = 0; b < 5; b++) c.fillRect(10 + b * 18, y + 2, 14, 8);
    c.fillStyle = COLORS[i.state];
    c.fillRect(108, y + 4, 8, 4);
  }
}

function sprite(title: string, sub: string, color: string, width: number, strong = false) {
  const { tex } = canvasTexture(512, 120, (c) => {
    c.fillStyle = "rgba(7,11,18,.86)";
    c.strokeStyle = color;
    c.lineWidth = 5;
    c.beginPath();
    c.roundRect(6, 6, 500, 108, 18);
    c.fill();
    c.stroke();
    c.textAlign = "center";
    c.fillStyle = "#f8fafc";
    let size = 38;
    if (strong) size = 32;
    do c.font = `700 ${size}px ${FONT}`; while (c.measureText(title).width > 470 && (size -= 2) > 18);
    c.fillText(title, 256, strong ? 46 : sub ? 56 : 74);
    c.fillStyle = strong ? "#6ee7b7" : "#cbd5e1";
    c.font = strong ? `700 36px ${FONT}` : `500 24px ${FONT}`;
    c.fillText(sub, 256, strong ? 94 : 96, 470);
  });
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false }));
  s.scale.set(width, (width * 120) / 512, 1);
  s.renderOrder = 5;
  return s;
}

/** Departments become rooms, packed in rows; a room is as big as the number of machines in it needs. */
export function layout(items: Item[], order: string[]): { zones: Zone[]; seats: Map<string, [number, number]>; width: number; depth: number } {
  const by = new Map<string, Item[]>();
  for (const i of items) by.set(i.zone, [...(by.get(i.zone) ?? []), i]);
  const rooms = order.filter((k) => by.has(k)).map((key) => {
    const list = by.get(key)!;
    const cols = Math.max(2, Math.ceil(Math.sqrt(list.length * 1.4)));
    return { key, list, cols, w: cols * STEP.x + 1.2, d: Math.ceil(list.length / cols) * STEP.z + 1.8 };
  });
  const area = rooms.reduce((a, r) => a + (r.w + 1.4) * (r.d + 1.4), 0);
  const limit = Math.max(Math.sqrt(area) * 1.5, ...rooms.map((r) => r.w));
  const zones: Zone[] = [], seats = new Map<string, [number, number]>();
  let x = 0, z = 0, row = 0, width = 0;
  for (const r of rooms) {
    if (x && x + r.w > limit) {
      z += row + 1.4;
      x = row = 0;
    }
    zones.push({ key: r.key, x: x + r.w / 2, z: z + r.d / 2, w: r.w, d: r.d });
    r.list.forEach((i, n) => seats.set(i.id, [x + 0.6 + STEP.x * ((n % r.cols) + 0.5), z + 1.2 + STEP.z * (Math.floor(n / r.cols) + 0.5)]));
    x += r.w + 1.4;
    width = Math.max(width, x - 1.4);
    row = Math.max(row, r.d);
  }
  const depth = z + row;
  for (const s of zones) (s.x -= width / 2), (s.z -= depth / 2);
  for (const [k, [a, b]] of seats) seats.set(k, [a - width / 2, b - depth / 2]);
  return { zones, seats, width, depth };
}

export class LabScene {
  onPick: (id: string, add: boolean) => void = () => {};
  onHover: (id: string | null, x: number, y: number) => void = () => {};
  orbit = false;
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera = new THREE.PerspectiveCamera(42, 1, 0.1, 600);
  private controls: OrbitControls;
  private world = new THREE.Group();
  private nodes = new Map<string, Node>();
  private zones: Zone[] = [];
  private zoneSigns = new Map<string, THREE.Sprite>();
  private signature = "";
  private size = { width: 20, depth: 16 };
  private layers: Record<Layer, boolean> = { traffic: true, heat: false, score: false, labels: true };
  private selected = new Set<string>();
  private fly: { pos: THREE.Vector3; to: THREE.Vector3 } | null = null;
  private frame = 0;
  private clock = new THREE.Timer();
  private watcher: ResizeObserver;
  private calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  private mat: Record<"wood" | "steel" | "dark" | "glass" | "fabric" | "skin" | "hair" | "pants" | "leaf" | "phone" | "fan", THREE.Material>;
  private slab = new THREE.MeshStandardMaterial({ roughness: 0.8 });
  private ground: Record<"carpet" | "raised" | "hall", THREE.Texture>;

  /** Throws when the browser has no WebGL. */
  constructor(private box: HTMLElement) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 2));
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.autoUpdate = false; // nothing that casts a shadow moves
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    const el = this.renderer.domElement;
    el.style.cssText = "display:block;width:100%;height:100%;touch-action:none";
    box.appendChild(el);
    this.controls = new OrbitControls(this.camera, el);
    Object.assign(this.controls, { enableDamping: true, dampingFactor: 0.07, maxPolarAngle: Math.PI / 2 - 0.06, minDistance: 4, maxDistance: 220 });
    this.controls.addEventListener("start", () => { this.fly = null; this.orbit = false; });
    this.mat = {
      wood: new THREE.MeshStandardMaterial({ map: wood(), roughness: 0.55 }), steel: new THREE.MeshStandardMaterial({ color: 0x8593a8, metalness: 0.6, roughness: 0.35 }),
      dark: new THREE.MeshStandardMaterial({ color: 0x1b2433, metalness: 0.45, roughness: 0.45 }), glass: new THREE.MeshStandardMaterial({ color: 0x7dd3fc, transparent: true, opacity: 0.14, roughness: 0.1, depthWrite: false }),
      fabric: new THREE.MeshStandardMaterial({ color: 0x3b6ea8, roughness: 0.9 }), skin: new THREE.MeshStandardMaterial({ color: 0xc99a72, roughness: 0.7 }), hair: new THREE.MeshStandardMaterial({ color: 0x1c1917, roughness: 0.8 }),
      pants: new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.9 }), leaf: new THREE.MeshStandardMaterial({ color: 0x1f9d4d, roughness: 0.8 }), phone: new THREE.MeshStandardMaterial({ color: 0x475569, metalness: 0.7, roughness: 0.3 }),
      fan: new THREE.MeshBasicMaterial({ color: 0x22d3ee }),
    };
    this.ground = { carpet: carpet("#33465f"), raised: raised(), hall: carpet("#4a4f63") };
    this.scene.add(new THREE.HemisphereLight(0xe6f0ff, 0x334155, 2.1), this.world);
    const sun = new THREE.DirectionalLight(0xffffff, 2.2);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 2048);
    sun.shadow.bias = -0.0006;
    sun.name = "sun";
    this.scene.add(sun, sun.target);
    el.addEventListener("pointermove", this.move);
    el.addEventListener("pointerleave", this.leave);
    el.addEventListener("pointerdown", this.down);
    el.addEventListener("pointerup", this.up);
    this.watcher = new ResizeObserver(() => this.resize());
    this.watcher.observe(box);
    this.resize();
    this.tick();
  }

  setTheme(dark: boolean) {
    const c = new THREE.Color(dark ? 0x0a0f18 : 0xdbe7f5);
    this.scene.background = c;
    this.slab.color.set(dark ? 0x2c384a : 0x8493a8);
    this.renderer.toneMappingExposure = dark ? 0.9 : 1.45;
  }

  setLayer(l: Layer, on: boolean) {
    this.layers[l] = on;
    this.applyLayers();
  }

  setSelected(ids: string[]) {
    this.selected = new Set(ids);
  }

  /** Moves nothing when only readings changed, so the view stays still while numbers update. */
  setItems(items: Item[], order: string[], zoneName: (key: string) => string) {
    const signature = JSON.stringify([order, order.map(zoneName), items.map((i) => [i.id, i.kind, i.model, i.zone, i.name])]);
    if (signature !== this.signature) {
      const first = !this.signature;
      this.signature = signature;
      this.build(items, order);
      if (first) this.home(true);
    }
    for (const i of items) this.refresh(this.nodes.get(i.id)!, i);
    for (const z of this.zones) {
      const here = items.filter((i) => i.zone === z.key), text = `${here.filter((i) => i.online).length} / ${here.length} Online`;
      const old = this.zoneSigns.get(z.key);
      if (old?.name === text) continue;
      if (old) {
        old.material.map?.dispose();
        old.material.dispose();
        this.world.remove(old);
      }
      const sign = sprite(zoneName(z.key), text, "#22d3ee", 4.6);
      sign.position.set(z.x, z.key === "server" ? 3.7 : 2.4, z.z - z.d / 2);
      sign.name = text;
      this.world.add(sign);
      this.zoneSigns.set(z.key, sign);
    }
    this.applyLayers();
  }

  home(now = false) {
    const r = Math.max(this.size.width / Math.min(1.7, this.camera.aspect), this.size.depth) * 1.05 + 6;
    this.go(new THREE.Vector3(r * 0.45, r * 0.85, r * 0.95), new THREE.Vector3(0, 0, 0), now);
  }

  goZone(key: string) {
    const z = this.zones.find((q) => q.key === key);
    if (!z) return;
    const r = Math.max(z.w, z.d) * 0.8 + 4;
    this.go(new THREE.Vector3(z.x + r * 0.35, r * 0.8, z.z + r), new THREE.Vector3(z.x, 0.6, z.z));
  }

  goItem(id: string) {
    const n = this.nodes.get(id);
    if (n) this.go(n.at.clone().add(new THREE.Vector3(1.8, 3.2, 5)), n.at.clone().setY(0.9));
  }

  dispose() {
    cancelAnimationFrame(this.frame);
    this.watcher.disconnect();
    this.controls.dispose();
    this.clear();
    for (const m of Object.values(this.mat)) {
      (m as THREE.MeshStandardMaterial).map?.dispose();
      m.dispose();
    }
    this.slab.dispose();
    for (const t of Object.values(this.ground)) t.dispose();
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }

  // ---------- building ----------
  private clear() {
    const shared = new Set<THREE.Material>([...Object.values(this.mat), this.slab]);
    this.world.traverse((o) => {
      const m = o as THREE.Mesh;
      m.geometry?.dispose();
      for (const x of m.material ? [m.material].flat() : []) if (!shared.has(x)) {
        (x as THREE.MeshBasicMaterial).map?.dispose();
        x.dispose();
      }
    });
    this.world.clear();
    this.nodes.clear();
    this.zoneSigns.clear();
  }

  private part(parent: THREE.Object3D, g: THREE.BufferGeometry, m: THREE.Material, x: number, y: number, z: number, shadow = false) {
    const mesh = new THREE.Mesh(g, m);
    mesh.position.set(x, y, z);
    mesh.castShadow = shadow;
    mesh.receiveShadow = shadow;
    parent.add(mesh);
    return mesh;
  }

  private build(items: Item[], order: string[]) {
    this.clear();
    const { zones, seats, width, depth } = layout(items, order);
    this.zones = zones;
    this.size = { width: Math.max(width, 10), depth: Math.max(depth, 8) };
    const box = (w: number, h: number, d: number) => new THREE.BoxGeometry(w, h, d);
    const slab = this.part(this.world, box(this.size.width + 5, 0.3, this.size.depth + 5), this.slab, 0, -0.15, 0);
    slab.receiveShadow = true;
    for (const z of zones) {
      const kind = z.key === "server" ? "raised" : z.key.startsWith("net:") ? "hall" : "carpet";
      const map = tiled(this.ground[kind].clone(), z.w / 3, z.d / 3);
      const pad = this.part(this.world, box(z.w, 0.04, z.d), new THREE.MeshStandardMaterial({ map, roughness: 0.9 }), z.x, 0.02, z.z);
      pad.receiveShadow = true;
      // Glass at the back and the left, open towards the viewer.
      const h = z.key === "server" ? 2.6 : 1.3;
      this.part(this.world, box(z.w, h, 0.06), this.mat.glass, z.x, h / 2, z.z - z.d / 2);
      this.part(this.world, box(0.06, h, z.d), this.mat.glass, z.x - z.w / 2, h / 2, z.z);
      this.part(this.world, box(z.w, 0.06, 0.1), this.mat.steel, z.x, h, z.z - z.d / 2);
      this.part(this.world, box(0.1, 0.06, z.d), this.mat.steel, z.x - z.w / 2, h, z.z);
      this.plant(z.x + z.w / 2 - 0.35, z.z - z.d / 2 + 0.4);
    }
    const hub = zones.find((z) => z.key === "server") ?? zones[0];
    const core = hub ? new THREE.Vector3(hub.x, 3, hub.z - hub.d / 2) : new THREE.Vector3(0, 3, 0);
    for (const i of items) {
      const [x, z] = seats.get(i.id)!;
      this.nodes.set(i.id, this.asset(i, new THREE.Vector3(x, 0, z), core));
    }
    const sun = this.scene.getObjectByName("sun") as THREE.DirectionalLight;
    const r = Math.max(this.size.width, this.size.depth) * 0.75 + 4;
    sun.position.set(r * 0.5, r * 1.3, r * 0.6);
    Object.assign(sun.shadow.camera, { left: -r, right: r, top: r, bottom: -r, far: r * 4 });
    sun.shadow.camera.updateProjectionMatrix();
    this.renderer.shadowMap.needsUpdate = true;
  }

  private plant(x: number, z: number) {
    this.part(this.world, new THREE.CylinderGeometry(0.2, 0.15, 0.35, 10), this.mat.steel, x, 0.2, z, true);
    for (let k = 0; k < 4; k++) this.part(this.world, new THREE.DodecahedronGeometry(0.2), this.mat.leaf, x + Math.cos(k * 1.6) * 0.12, 0.5 + (k % 3) * 0.13, z + Math.sin(k * 1.6) * 0.12, true);
  }

  private person() {
    const g = new THREE.Group();
    for (const x of [-0.11, 0.11]) this.part(g, new THREE.BoxGeometry(0.14, 0.13, 0.42), this.mat.pants, x, 0.5, -0.16);
    this.part(g, new THREE.CapsuleGeometry(0.17, 0.3, 4, 12), this.mat.fabric, 0, 0.84, 0.03, true);
    this.part(g, new THREE.SphereGeometry(0.14, 16, 14), this.mat.skin, 0, 1.28, 0, true);
    this.part(g, new THREE.SphereGeometry(0.15, 14, 10, 0, Math.PI * 2, 0, Math.PI * 0.55), this.mat.hair, 0, 1.31, 0.02);
    for (const x of [-0.21, 0.21]) this.part(g, new THREE.CapsuleGeometry(0.045, 0.32, 3, 8), this.mat.fabric, x, 0.86, -0.17).rotation.x = Math.PI / 2.5;
    return g;
  }

  private asset(i: Item, at: THREE.Vector3, core: THREE.Vector3): Node {
    const g = new THREE.Group();
    g.position.copy(at);
    const box = (w: number, h: number, d: number) => new THREE.BoxGeometry(w, h, d);
    const flat = (inner: number, outer: number, y: number, opacity: number) => {
      const m = new THREE.Mesh(new THREE.RingGeometry(inner, outer, 40), new THREE.MeshBasicMaterial({ side: THREE.DoubleSide, transparent: true, opacity }));
      m.rotation.x = -Math.PI / 2;
      m.position.y = y;
      g.add(m);
      return m;
    };
    const n: Partial<Node> = { item: i, group: g, at, ring: flat(1.12, 1.26, 0.06, 0.9) };
    let height = 1.7;
    if (i.kind === "server") {
      height = 2.7;
      this.part(g, box(1.1, 2.3, 1), this.mat.dark, 0, 1.17, 0, true);
      n.screen = canvasTexture(128, 256, () => {});
      this.part(g, new THREE.PlaneGeometry(0.98, 2.1), new THREE.MeshBasicMaterial({ map: n.screen.tex }), 0, 1.17, 0.51);
    } else if (i.kind === "pc") {
      this.part(g, box(1.85, 0.07, 0.9), this.mat.wood, 0, 0.74, 0, true);
      for (const x of [-0.82, 0.82]) this.part(g, box(0.07, 0.72, 0.7), this.mat.dark, x, 0.36, 0, true);
      n.screen = canvasTexture(256, 144, () => {});
      // Tilted to the open side of the room, where the camera is.
      this.part(g, box(0.98, 0.58, 0.04), this.mat.dark, -0.15, 1.2, -0.2, true);
      this.part(g, new THREE.PlaneGeometry(0.93, 0.53), new THREE.MeshBasicMaterial({ map: n.screen.tex }), -0.15, 1.2, -0.177);
      this.part(g, box(0.07, 0.2, 0.06), this.mat.steel, -0.15, 0.86, -0.22);
      this.part(g, box(0.5, 0.02, 0.17), this.mat.dark, -0.15, 0.79, 0.15);
      this.part(g, box(0.26, 0.52, 0.5), this.mat.dark, 0.7, 1.04, -0.12, true);
      n.fan = this.part(g, new THREE.TorusGeometry(0.075, 0.014, 6, 18), this.mat.fan, 0.7, 1.08, 0.14);
      n.person = this.person();
      n.person.position.set(-0.75, 0, 0.72);
      n.person.rotation.y = 0.25;
      this.part(n.person, new THREE.CylinderGeometry(0.24, 0.24, 0.07, 16), this.mat.dark, 0, 0.42, 0.04);
      this.part(n.person, new THREE.CylinderGeometry(0.035, 0.18, 0.38, 8), this.mat.steel, 0, 0.2, 0.04);
      g.add(n.person);
    } else {
      height = 1.35;
      this.part(g, new THREE.CylinderGeometry(0.34, 0.4, 0.62, 20), this.mat.steel, 0, 0.31, 0, true);
      n.screen = canvasTexture(64, 112, () => {});
      this.thing(g, i.model, new THREE.MeshBasicMaterial({ map: n.screen.tex }));
    }
    n.label = this.sign(i);
    n.label.position.y = height + 0.35;
    g.add(n.label);
    n.hit = this.part(g, box(2.3, height + 0.3, 2.2), new THREE.MeshBasicMaterial({ visible: false }), 0, height / 2, 0.1);
    n.hit.userData.id = i.id;
    if (i.kind === "pc") {
      n.heat = this.part(g, new THREE.CylinderGeometry(0.5, 0.5, 1, 20), new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.45, depthWrite: false }), 0, 0.5, 0);
      n.aura = flat(0.9, 1.08, 0.07, 0.9);
    }
    const from = at.clone().setY(height - 0.3);
    const curve = new THREE.QuadraticBezierCurve3(from, from.clone().lerp(core, 0.5).setY(4.2), core);
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(curve.getPoints(24)), new THREE.LineBasicMaterial({ transparent: true, opacity: 0.35 }));
    const dot = new THREE.Mesh(new THREE.SphereGeometry(0.09, 10, 8), new THREE.MeshBasicMaterial());
    this.world.add(line, dot);
    n.link = { curve, line, dot, t: Math.random() };
    this.world.add(g);
    return n as Node;
  }

  /** Stands on a small pedestal, 0.62 high. `lit` shows the state: the screen, or a lamp where there is none. */
  private thing(g: THREE.Group, model: string | undefined, lit: THREE.Material) {
    const box = (w: number, h: number, d: number) => new THREE.BoxGeometry(w, h, d), plane = (w: number, h: number) => new THREE.PlaneGeometry(w, h);
    const { dark, steel, phone } = this.mat;
    if (model === "computer") {
      this.part(g, box(0.8, 0.04, 0.5), steel, 0, 0.65, 0.08, true);
      this.part(g, box(0.8, 0.5, 0.03), dark, 0, 0.92, -0.2, true).rotation.x = -0.2;
      this.part(g, plane(0.73, 0.43), lit, 0, 0.923, -0.182).rotation.x = -0.2;
    } else if (model === "printer") {
      this.part(g, box(0.78, 0.36, 0.56), steel, 0, 0.8, 0, true);
      this.part(g, box(0.56, 0.26, 0.03), new THREE.MeshStandardMaterial({ color: 0xf1f5f9 }), 0, 1.1, -0.2).rotation.x = -0.3;
      this.part(g, box(0.5, 0.02, 0.26), new THREE.MeshStandardMaterial({ color: 0xf1f5f9 }), 0, 0.74, 0.38);
      this.part(g, plane(0.24, 0.09), lit, 0.22, 0.91, 0.283);
    } else if (model === "router") {
      this.part(g, box(0.86, 0.13, 0.5), dark, 0, 0.69, 0, true);
      for (const x of [-0.34, 0, 0.34]) this.part(g, new THREE.CylinderGeometry(0.022, 0.022, 0.5, 8), dark, x, 0.98, -0.2, true);
      this.part(g, plane(0.6, 0.045), lit, 0, 0.69, 0.252);
    } else if (model === "camera") {
      this.part(g, new THREE.CylinderGeometry(0.035, 0.035, 0.36, 8), steel, 0, 0.8, 0, true);
      this.part(g, box(0.26, 0.24, 0.52), new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.5 }), 0, 1.08, 0.02, true);
      this.part(g, new THREE.CylinderGeometry(0.1, 0.1, 0.06, 18), dark, 0, 1.08, 0.3).rotation.x = Math.PI / 2;
      this.part(g, new THREE.CircleGeometry(0.055, 18), lit, 0, 1.08, 0.332);
    } else if (model === "nas") {
      this.part(g, box(0.56, 0.6, 0.5), dark, 0, 0.92, 0, true);
      for (const x of [-0.18, -0.06, 0.06]) this.part(g, box(0.1, 0.46, 0.02), steel, x, 0.94, 0.255);
      this.part(g, plane(0.06, 0.46), lit, 0.2, 0.94, 0.256);
    } else if (model === "tv") {
      this.part(g, box(1.24, 0.72, 0.05), dark, 0, 1.06, 0, true);
      this.part(g, plane(1.16, 0.64), lit, 0, 1.06, 0.027);
      this.part(g, box(0.4, 0.06, 0.24), dark, 0, 0.66, 0);
    } else if (model === "phone") {
      this.part(g, box(0.34, 0.6, 0.05), phone, 0, 0.94, 0, true).rotation.x = -0.25;
      this.part(g, plane(0.29, 0.53), lit, 0, 0.947, 0.028).rotation.x = -0.25;
    } else { // not known: a plain cube with a lamp
      this.part(g, box(0.42, 0.42, 0.42), phone, 0, 0.83, 0, true);
      this.part(g, plane(0.2, 0.2), lit, 0, 0.83, 0.212);
    }
  }

  private sign(i: Item) {
    return sprite(i.name, i.person ? `👤 ${i.person}` : i.sub, COLORS[i.state], 2.5, !!i.person);
  }

  private refresh(n: Node, i: Item) {
    const before = n.item, tint = new THREE.Color(COLORS[i.state]);
    n.item = i;
    n.ring.material.color.copy(tint);
    if (n.screen) {
      if (i.kind === "server") drawRack(n.screen.ctx, i);
      else if (i.kind === "pc") drawScreen(n.screen.ctx, i);
      else {
        n.screen.ctx.fillStyle = i.online ? COLORS[i.state] : "#05070b";
        n.screen.ctx.fillRect(0, 0, 64, 112);
      }
      n.screen.tex.needsUpdate = true;
    }
    if (before.state !== i.state || before.sub !== i.sub || before.person !== i.person) {
      const fresh = this.sign(i);
      fresh.position.copy(n.label.position);
      n.label.material.map?.dispose();
      n.label.material.dispose();
      n.group.remove(n.label);
      n.group.add((n.label = fresh));
    }
    if (n.person && n.person.visible !== !!i.person) {
      n.person.visible = !!i.person;
      this.renderer.shadowMap.needsUpdate = true;
    }
    if (n.heat) {
      const v = i.temp ?? i.cpu ?? 0, h = Math.max(0.15, v / 35);
      n.heat.scale.y = h;
      n.heat.position.y = h / 2;
      (n.heat.material as THREE.MeshBasicMaterial).color.set(v > 80 ? COLORS.critical : v > 60 ? COLORS.warning : COLORS.ok);
    }
    if (n.aura) (n.aura.material as THREE.MeshBasicMaterial).color.set(i.score == null ? COLORS.offline : i.score >= 75 ? "#257de0" : i.score >= 50 ? "#22d3ee" : "#f47230");
    if (n.link) for (const o of [n.link.line, n.link.dot]) (o.material as THREE.LineBasicMaterial).color.copy(tint);
  }

  private applyLayers() {
    for (const n of this.nodes.values()) {
      n.label.visible = this.layers.labels;
      if (n.heat) n.heat.visible = this.layers.heat && n.item.online;
      if (n.aura) n.aura.visible = this.layers.score && n.item.score != null;
      if (n.link) {
        n.link.line.visible = this.layers.traffic && n.item.online && n.item.state !== "blocked";
        n.link.dot.visible = n.link.line.visible && n.item.rate > 0;
      }
    }
  }

  // ---------- camera and pointer ----------
  private go(pos: THREE.Vector3, to: THREE.Vector3, now = false) {
    this.orbit = false;
    if (now || this.calm) {
      this.camera.position.copy(pos);
      this.controls.target.copy(to);
      this.fly = null;
    } else this.fly = { pos, to };
  }

  private resize() {
    const w = this.box.clientWidth, h = Math.max(1, this.box.clientHeight);
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  private pick(e: PointerEvent): string | null {
    const r = this.renderer.domElement.getBoundingClientRect();
    const ray = new THREE.Raycaster();
    ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, 1 - ((e.clientY - r.top) / r.height) * 2), this.camera);
    return ray.intersectObjects([...this.nodes.values()].map((n) => n.hit), false)[0]?.object.userData.id ?? null;
  }

  private pressed: { x: number; y: number } | null = null;
  private move = (e: PointerEvent) => {
    if (e.buttons) return this.onHover(null, 0, 0);
    const id = this.pick(e), r = this.box.getBoundingClientRect();
    this.renderer.domElement.style.cursor = id ? "pointer" : "grab";
    this.onHover(id, e.clientX - r.left, e.clientY - r.top);
  };
  private leave = () => this.onHover(null, 0, 0);
  private down = (e: PointerEvent) => { this.pressed = { x: e.clientX, y: e.clientY }; };
  private up = (e: PointerEvent) => {
    // A drag turns the camera; only a click without movement picks.
    if (!this.pressed || Math.hypot(e.clientX - this.pressed.x, e.clientY - this.pressed.y) > 5) return;
    const id = this.pick(e);
    if (id) this.onPick(id, e.shiftKey || e.ctrlKey || e.metaKey);
  };

  private tick = () => {
    this.frame = requestAnimationFrame(this.tick);
    this.clock.update();
    const dt = Math.min(0.1, this.clock.getDelta()), now = this.clock.getElapsed();
    if (this.fly) {
      const k = 1 - Math.exp(-4.5 * dt);
      this.camera.position.lerp(this.fly.pos, k);
      this.controls.target.lerp(this.fly.to, k);
      if (this.camera.position.distanceTo(this.fly.pos) < 0.05) this.fly = null;
    } else if (this.orbit) {
      const p = this.camera.position.clone().sub(this.controls.target).applyAxisAngle(new THREE.Vector3(0, 1, 0), dt * 0.15);
      this.camera.position.copy(this.controls.target).add(p);
    }
    for (const [id, n] of this.nodes) {
      const alarm = n.item.state === "critical" && !this.calm;
      const s = this.selected.has(id) ? 1.16 : alarm ? 1 + Math.sin(now * 5) * 0.07 : 1;
      n.ring.scale.set(s, s, 1);
      if (this.selected.has(id)) n.ring.material.color.set("#ffffff");
      else n.ring.material.color.set(COLORS[n.item.state]);
      if (n.link?.dot.visible) {
        // Faster dots mean more traffic, on a log scale: 10 kB/s crawls, 10 MB/s runs.
        if (!this.calm) n.link.t = (n.link.t + dt * (0.08 + 0.09 * Math.log10(1 + n.item.rate / 1000))) % 1;
        n.link.dot.position.copy(n.link.curve.getPoint(n.link.t));
      }
    }
    this.controls.update();
    this.renderer.render(this.scene, this.camera);
  };
}
