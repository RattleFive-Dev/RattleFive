// Rattlesnakes in the streets. Each crawls along the middle of a street, turns where streets cross, and stops to rattle when you come close.
import * as THREE from "three";
import { emptyRecipe } from "./engine/recipe";
import { projectRecipe } from "./engine/projector";
import { random } from "./engine/materials";

export interface Streets { x: (i: number) => number; z: (j: number) => number; cell: (x: number, z: number) => [number, number]; on: (x: number, z: number) => boolean; }
const PARTS = 20, GAP = 0.05;
interface Snake { i: number; j: number; dir: number; t: number; trail: [number, number][]; far: number; rest: number; speed: number; }
const TURNS = [[0, 1], [1, 0], [0, -1], [-1, 0]];

export class Snakes {
  readonly mesh: THREE.InstancedMesh; private all: Snake[] = []; private rand = random(5); private m = new THREE.Matrix4(); private q = new THREE.Quaternion(); private up = new THREE.Vector3(0, 1, 0); private v = new THREE.Vector3(); private s = new THREE.Vector3();
  constructor(count: number) {
    const made = projectRecipe(emptyRecipe("creature.snake-part", { materialSlots: { skin: { base: "scale" } }, parts: [{ id: "part", kind: "box", material_slot: "skin" }] })), part = made.partMeshes.get("part")!;
    this.mesh = new THREE.InstancedMesh(part.geometry, part.material, count * PARTS); this.mesh.frustumCulled = false; this.mesh.castShadow = true; this.mesh.visible = false;
    const c = new THREE.Color(); for (let n = 0; n < count; n++) for (let k = 0; k < PARTS; k++) this.mesh.setColorAt(n * PARTS + k, c.set(k > PARTS - 4 ? 0xf1f5f2 : k % 4 === 2 ? 0x1d5c3b : 0x74e3a0));
    for (let n = 0; n < count; n++) this.all.push({ i: 0, j: 0, dir: 0, t: 0, trail: [], far: Infinity, rest: 0, speed: 0.35 + this.rand() * 0.3 });
  }
  private place(s: Snake, at: Streets, x: number, z: number) {
    const [i, j] = at.cell(x, z); s.trail = []; s.rest = 0;
    for (let n = 0; n < 12; n++) { s.i = i + [0, 0, 0, 0, 1, -1, 2, -2][Math.floor(this.rand() * 8)]; s.j = j + Math.floor(this.rand() * 2) - 1; if (at.on(at.x(s.i), at.z(s.j))) break; }
    s.dir = this.rand() < 0.7 ? this.rand() < 0.5 ? 0 : 2 : Math.floor(this.rand() * 4); s.t = this.rand(); if (s.dir === 2) s.j += 1;
  }
  step(dt: number, now: number, at: Streets, x: number, z: number, still: boolean) {
    let n = 0;
    for (const s of this.all) {
      if (!s.trail.length || s.far > 19) this.place(s, at, x, z);
      const [di, dj] = TURNS[s.dir], ax = at.x(s.i), az = at.z(s.j), bx = at.x(s.i + di), bz = at.z(s.j + dj), long = Math.hypot(bx - ax, bz - az), hx = ax + (bx - ax) * s.t, hz = az + (bz - az) * s.t;
      s.far = Math.hypot(hx - x, hz - z); const close = s.far < 1.1; s.rest = close ? 1 : Math.max(0, s.rest - dt);
      if (!s.rest && !still) { s.t += s.speed * dt / long; if (s.t >= 1) { s.i += di; s.j += dj; s.t = 0; const back = (s.dir + 2) % 4, ways = [0, 1, 2, 3].filter((d) => d !== back && at.on(at.x(s.i + TURNS[d][0]), at.z(s.j + TURNS[d][1]))); s.dir = ways.length ? ways[Math.floor(this.rand() * ways.length)] : back; } }
      const last = s.trail[0]; if (!last || Math.hypot(hx - last[0], hz - last[1]) > 0.01) { s.trail.unshift([hx, hz]); if (s.trail.length > 140) s.trail.length = 140; }
      if (s.trail.length < 2) for (let k = 1; k < 130; k++) s.trail.push([hx - di * k * 0.01, hz - dj * k * 0.01]);
      let k = 0, gone = 0; const at0 = s.trail; let px = at0[0][0], pz = at0[0][1];
      for (let p = 0; p < PARTS; p++) {
        while (k < at0.length - 1 && gone < p * GAP) { k++; gone += Math.hypot(at0[k][0] - at0[k - 1][0], at0[k][1] - at0[k - 1][1]); }
        const [qx, qz] = at0[k], next = at0[Math.max(0, k - 3)], ang = Math.atan2(next[0] - qx, next[1] - qz) || (di ? Math.PI / 2 * di : dj > 0 ? 0 : Math.PI), long_ = p * GAP + (s.i * 3.6 + s.j * 11.6 + s.t * long) * (di + dj), wave = Math.sin(long_ * 9) * 0.06 * Math.min(1, p / 3 + 0.4), tail = p > PARTS - 4, shake = tail && s.rest && !still ? Math.sin(now * 0.09 + p) * 0.02 : 0;
        px = qx + Math.cos(ang) * (wave + shake); pz = qz - Math.sin(ang) * (wave + shake); const w = p === 0 ? 0.085 : tail ? 0.035 : 0.065 - 0.0012 * p, up = p === 0 && s.rest ? 0.1 : tail && s.rest ? 0.05 + (p - PARTS + 4) * 0.02 : 0;
        this.q.setFromAxisAngle(this.up, ang); this.mesh.setMatrixAt(n++, this.m.compose(this.v.set(px, w * 0.4 + up, pz), this.q, this.s.set(w, w * 0.75, p === 0 ? 0.1 : 0.056)));
      }
    }
    this.mesh.instanceMatrix.needsUpdate = true;
  }
}
