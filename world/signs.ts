// The nearest buildings have a screen on the wall that faces the street, with what we know about the package. All of them share one picture.
import * as THREE from "three";
import type { Building } from "./main";

export interface Sign { name: string; result: string; color: string; rows: string[]; }
const ACROSS = 4, DOWN = 6, TILE = 512, FONT = '"Cascadia Code", Consolas, ui-monospace, monospace';

export class Signs {
  readonly mesh: THREE.InstancedMesh; private ctx: CanvasRenderingContext2D; private sheet: THREE.CanvasTexture; private held: (Building | null)[] = new Array(ACROSS * DOWN).fill(null); private m = new THREE.Matrix4(); private cell: THREE.InstancedBufferAttribute;
  constructor(private half: number) {
    const c = document.createElement("canvas"); c.width = ACROSS * TILE; c.height = DOWN * TILE; this.ctx = c.getContext("2d")!; this.sheet = new THREE.CanvasTexture(c); this.sheet.colorSpace = THREE.SRGBColorSpace; this.sheet.anisotropy = 8;
    const n = ACROSS * DOWN, g = new THREE.PlaneGeometry(0.6, 0.6); this.cell = new THREE.InstancedBufferAttribute(new Float32Array(n * 2), 2); g.setAttribute("cell", this.cell);
    const look = new THREE.MeshBasicMaterial({ map: this.sheet }); look.onBeforeCompile = (s) => { s.vertexShader = s.vertexShader.replace("void main() {", "attribute vec2 cell;\nvoid main() {").replace("#include <uv_vertex>", `vMapUv = (uv + cell) / vec2(${ACROSS}., ${DOWN}.);`); };
    this.mesh = new THREE.InstancedMesh(g, look, n); this.mesh.frustumCulled = false; for (let i = 0; i < n; i++) { this.cell.setXY(i, i % ACROSS, DOWN - 1 - Math.floor(i / ACROSS)); this.mesh.setMatrixAt(i, this.m.makeScale(0, 0, 0)); }
  }
  has(p: Building) { return this.held.includes(p); }
  forget() { this.held.fill(null); }
  show(nearest: Building[], tell: (p: Building) => Sign) {
    const want = nearest.slice(0, this.held.length), free = this.held.map((p, i) => p && want.includes(p) ? -1 : i).filter((i) => i >= 0); let drawn = false; for (const i of free) { this.held[i] = null; this.mesh.setMatrixAt(i, this.m.makeScale(0, 0, 0)); }
    for (const p of want) if (!this.held.includes(p)) { const i = free.shift()!; this.held[i] = p; this.paint(i, tell(p)); drawn = true; }
    this.held.forEach((p, i) => { if (!p) return; const side = Math.abs(p.lot % 2) ? 1 : -1; this.mesh.setMatrixAt(i, this.m.makeRotationY(side * Math.PI / 2).setPosition(p.x + side * (this.half + 0.004), 0.66, p.z)); });
    this.mesh.instanceMatrix.needsUpdate = true; if (drawn) this.sheet.needsUpdate = true;
  }
  private paint(i: number, s: Sign) {
    const g = this.ctx, x = i % ACROSS * TILE, y = Math.floor(i / ACROSS) * TILE, T = TILE, pad = 40; g.save(); g.translate(x, y); g.beginPath(); g.rect(0, 0, T, T); g.clip();
    g.fillStyle = "#07090a"; g.fillRect(0, 0, T, T); g.strokeStyle = s.color; g.lineWidth = 10; g.strokeRect(9, 9, T - 18, T - 18); g.textBaseline = "alphabetic"; g.textAlign = "left";
    const lines = [], size = s.name.length > 24 ? 46 : s.name.length > 11 ? 56 : 66; g.font = `600 ${size}px ${FONT}`; let rest = s.name;
    while (rest && lines.length < 3) { let n = rest.length; while (n > 1 && g.measureText(rest.slice(0, n)).width > T - pad * 2) n--; if (n < rest.length) { const cut = Math.max(...["-", "_", "/", "."].map((c) => rest.lastIndexOf(c, n - 1))) + 1; if (cut > 3) n = cut; } lines.push(lines.length === 2 && n < rest.length ? rest.slice(0, n - 1) + "…" : rest.slice(0, n)); rest = rest.slice(n); }
    g.fillStyle = "#f1f5f2"; lines.forEach((t, k) => g.fillText(t, pad, 96 + k * size * 1.12)); const fit = (t: string, most: number) => { let z = most; do g.font = `${z}px ${FONT}`; while (g.measureText(t).width > T - pad * 2 && --z > 18); };
    fit(s.result, 38); g.fillStyle = s.color; g.fillText(s.result, pad, 318); g.fillStyle = "#9aaba2"; s.rows.slice(0, 3).forEach((t, k) => { fit(t, 32); g.fillText(t, pad, 372 + k * 46); }); g.restore();
  }
}
