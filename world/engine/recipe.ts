// A thing in the world is written down as a recipe: a tree of simple parts with a size, a place and a material. projector.ts turns it into meshes.
export type Vec = [number, number, number];
export interface MaterialSpec { base: string; tint?: number; }
export interface PartSpec {
  id: string;
  kind: "box" | "cylinder" | "sphere" | "cone" | "plane";
  params?: Record<string, number>;
  position?: Vec;
  rotation?: Vec;
  scale?: Vec | number;
  material_slot?: string;
  children?: PartSpec[];
}
export interface BuildRecipe { id: string; kind: string; scale: number; materialSlots: Record<string, MaterialSpec>; parts: PartSpec[]; }

export function emptyRecipe(kind: string, opts: Partial<BuildRecipe> = {}): BuildRecipe {
  return { id: opts.id ?? kind, kind, scale: opts.scale ?? 1, materialSlots: opts.materialSlots ?? {}, parts: opts.parts ?? [] };
}
