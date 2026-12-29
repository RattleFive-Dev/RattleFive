// Every surface comes from here: matte clay with a little unevenness in how it takes the light, in the site's own dark greens.
import * as THREE from "three";
import type { MaterialSpec } from "./recipe";
import { applyClayRim } from "./clay";

const PALETTE: Record<string, { color: number; rough: number; metal?: number; glow?: number }> = {
  wall: { color: 0xffffff, rough: 0.9 }, plinth: { color: 0x1d2622, rough: 0.95 }, door: { color: 0x050807, rough: 0.6 }, post: { color: 0x26322d, rough: 0.55, metal: 0.5 },
  lamp: { color: 0xc9ffe0, rough: 0.4, glow: 0x8df5ba }, scale: { color: 0xffffff, rough: 0.8 }, ground: { color: 0x0a0f0d, rough: 0.97 },
};

function hash(text: string): number { let h = 2166136261; for (let i = 0; i < text.length; i++) { h ^= text.charCodeAt(i); h = Math.imul(h, 16777619); } return h >>> 0; }
export function random(seed: number): () => number { let a = seed >>> 0; return () => { a = (a + 0x6d2b79f5) >>> 0; let t = a; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }

/** The same color always gets the same roughness, a little off the next one, so that surfaces don't all shine alike. */
export function clayRoughness(base: number, seed: string): number { return Math.max(0.5, Math.min(0.98, base + (random(hash("clay:" + seed))() * 2 - 1) * 0.06)); }

let normals: THREE.CanvasTexture | null = null;
/** One small map of soft dents, shared by everything made of clay. */
export function clayNormals(): THREE.CanvasTexture | null {
  if (normals || typeof document === "undefined") return normals;
  const S = 128, c = document.createElement("canvas"); c.width = c.height = S;
  const ctx = c.getContext("2d")!, img = ctx.createImageData(S, S), rand = random(hash("clay-height")), dents = Array.from({ length: 26 }, () => ({ x: rand() * S, y: rand() * S, r: 8 + rand() * 14, d: rand() - 0.5 }));
  const wrap = (v: number) => v > S / 2 ? v - S : v < -S / 2 ? v + S : v, height = (x: number, y: number) => { let h = 0; for (const p of dents) { const r = Math.hypot(wrap(x - p.x), wrap(y - p.y)); if (r < p.r) h += p.d * 0.5 * (1 + Math.cos(r / p.r * Math.PI)); } return h; };
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const nx = (height((x + S - 1) % S, y) - height((x + 1) % S, y)) * 1.6, ny = (height(x, (y + S - 1) % S) - height(x, (y + 1) % S)) * 1.6, k = 1 / Math.hypot(nx, ny, 1), o = (y * S + x) * 4;
    img.data[o] = (nx * k * 0.5 + 0.5) * 255; img.data[o + 1] = (ny * k * 0.5 + 0.5) * 255; img.data[o + 2] = (k * 0.5 + 0.5) * 255; img.data[o + 3] = 255;
  }
  ctx.putImageData(img, 0, 0); normals = new THREE.CanvasTexture(c); normals.wrapS = normals.wrapT = THREE.RepeatWrapping; normals.repeat.set(3, 3); return normals;
}

const kept = new Map<string, THREE.MeshStandardMaterial>();
export function resolveMaterial(spec: MaterialSpec): THREE.MeshStandardMaterial {
  const key = spec.base + ":" + (spec.tint ?? ""), had = kept.get(key); if (had) return had;
  const p = PALETTE[spec.base] ?? PALETTE.wall, color = new THREE.Color(p.color); if (spec.tint != null) color.multiply(new THREE.Color(spec.tint));
  const m = new THREE.MeshStandardMaterial({ color, roughness: clayRoughness(p.rough, color.getHexString()), metalness: p.metal ?? 0, normalMap: clayNormals(), normalScale: new THREE.Vector2(0.15, 0.15), emissive: new THREE.Color(p.glow ?? 0), emissiveIntensity: p.glow ? 1.6 : 0 });
  applyClayRim(m); kept.set(key, m); return m;
}
