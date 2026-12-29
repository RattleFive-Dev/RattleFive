// Someone on foot: speed, gravity and boxes to bump into, in even steps from the engine's clock. Every building is an upright box, so that's all
// the shapes there are. You can jump onto a low roof, and walk off it.
import { EngineClock } from "./engine/clock";

export interface Box { x: number; z: number; h: number; }
export interface Wish { ahead: number; aside: number; run: boolean; jump: boolean; yaw: number; }
export const EYE = 0.42, BODY = 0.13, SPEED = 1.9, RUN = 3, GRAVITY = 6.5, JUMP = 2.35, STEP_UP = 0.07;

export class Walker {
  x = 0; y = 0; z = 0; vx = 0; vy = 0; vz = 0; onGround = true; stride = 0;
  private was = { x: 0, y: 0, z: 0 }; private clock = new EngineClock({ schedulerMode: "fixed-time-tiers" }); private wanted = false;
  /** `near` lists the boxes whose middle is within a couple of units of a spot. `half` is half of a box's width. */
  constructor(private near: (x: number, z: number) => Box[], private half: number) {}

  put(x: number, z: number) { this.x = x; this.z = z; this.y = this.floor(x, z, Infinity); this.vx = this.vy = this.vz = 0; this.onGround = true; this.was = { x, y: this.y, z }; this.clock.reset(); }
  private over(b: Box, x: number, z: number, room = BODY) { return Math.abs(x - b.x) < this.half + room && Math.abs(z - b.z) < this.half + room; }
  /** The highest thing under your feet that is no higher than `most`. */
  floor(x: number, z: number, most: number) { let f = 0; for (const b of this.near(x, z)) if (this.over(b, x, z) && b.h <= most && b.h > f) f = b.h; return f; }
  private blocked(x: number, z: number) { return this.near(x, z).some((b) => this.over(b, x, z) && b.h > this.y + STEP_UP); }

  /** Moves on to `now` (ms). Returns the engine's frame, with `tier10` for things that are only worked out ten times a second. */
  advance(now: number, wish: Wish) {
    const f = this.clock.advance(now); this.wanted ||= wish.jump;
    for (let i = 0; i < f.fixedSteps; i++) { this.was = { x: this.x, y: this.y, z: this.z }; this.step(f.fixedDeltaSeconds, wish); }
    const t = f.interpolationAlpha, mix = (a: number, b: number) => a + (b - a) * t;
    return { ...f, x: mix(this.was.x, this.x), y: mix(this.was.y, this.y), z: mix(this.was.z, this.z), moving: Math.hypot(this.vx, this.vz) > 0.02 || !this.onGround };
  }
  private step(dt: number, w: Wish) {
    const n = Math.max(1, Math.hypot(w.ahead, w.aside)), s = Math.sin(w.yaw), c = Math.cos(w.yaw), v = SPEED * (w.run ? RUN : 1), tx = (s * w.ahead + c * w.aside) / n * v, tz = (-c * w.ahead + s * w.aside) / n * v, k = 1 - Math.exp(-dt * (this.onGround ? 14 : 4));
    this.vx += (tx - this.vx) * k; this.vz += (tz - this.vz) * k; if (Math.hypot(this.vx, this.vz) < 0.01) this.vx = this.vz = 0;
    if (this.wanted && this.onGround) { this.vy = JUMP; this.onGround = false; } this.wanted = false;
    const far = Math.max(Math.abs(this.vx), Math.abs(this.vz)) * dt, parts = Math.max(1, Math.ceil(far / 0.05));
    for (let i = 0; i < parts; i++) {
      const dx = this.vx * dt / parts, dz = this.vz * dt / parts;
      if (this.blocked(this.x + dx, this.z)) this.vx = 0; else this.x += dx;
      if (this.blocked(this.x, this.z + dz)) this.vz = 0; else this.z += dz;
    }
    const under = this.floor(this.x, this.z, this.y + STEP_UP);
    if (this.onGround && this.y - under > 0.001 && this.y - under <= STEP_UP) this.y = under;
    this.vy -= GRAVITY * dt; this.y += this.vy * dt;
    if (this.y <= under) { this.y = under; this.vy = 0; this.onGround = true; } else if (this.y - under > 0.001) this.onGround = false;
    if (this.onGround) this.stride += Math.hypot(this.vx, this.vz) * dt;
  }
}
