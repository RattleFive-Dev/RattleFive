// From a recipe to meshes. The same part is only ever made once.
import * as THREE from "three";
import type { BuildRecipe, PartSpec } from "./recipe";
import { resolveMaterial } from "./materials";

export interface Projected { object3d: THREE.Group; partMeshes: Map<string, THREE.Mesh>; recipe: BuildRecipe; }
const shapes = new Map<string, THREE.BufferGeometry>();

export function projectRecipe(recipe: BuildRecipe): Projected {
  const root = new THREE.Group(), partMeshes = new Map<string, THREE.Mesh>(); root.name = "recipe:" + recipe.id;
  for (const part of recipe.parts) root.add(project(part, recipe, partMeshes));
  root.scale.setScalar(recipe.scale); root.updateMatrixWorld(true);
  return { object3d: root, partMeshes, recipe };
}
function project(part: PartSpec, recipe: BuildRecipe, meshes: Map<string, THREE.Mesh>): THREE.Object3D {
  const group = new THREE.Group(), key = part.kind + JSON.stringify(part.params ?? {}); let shape = shapes.get(key); if (!shape) shapes.set(key, shape = build(part));
  const mesh = new THREE.Mesh(shape, resolveMaterial((part.material_slot && recipe.materialSlots[part.material_slot]) || { base: "wall" })); mesh.castShadow = mesh.receiveShadow = true; group.add(mesh); meshes.set(part.id, mesh);
  if (part.position) group.position.set(...part.position); if (part.rotation) group.rotation.set(...part.rotation);
  if (part.scale != null) typeof part.scale === "number" ? group.scale.setScalar(part.scale) : group.scale.set(...part.scale);
  for (const child of part.children ?? []) group.add(project(child, recipe, meshes));
  return group;
}
function build({ kind, params: p = {} }: PartSpec): THREE.BufferGeometry {
  if (kind === "cylinder") return new THREE.CylinderGeometry((p.radius ?? 0.5) * (1 - (p.taper ?? 0)), p.radius ?? 0.5, p.height ?? 1, p.segments ?? 10);
  if (kind === "sphere") return new THREE.SphereGeometry(p.radius ?? 0.5, 12, 8);
  if (kind === "cone") return new THREE.ConeGeometry(p.radius ?? 0.5, p.height ?? 1, 12);
  if (kind === "plane") return new THREE.PlaneGeometry(p.width ?? 1, p.depth ?? 1);
  return new THREE.BoxGeometry(p.width ?? 1, p.height ?? 1, p.depth ?? 1);
}

/** All of a recipe's parts as one shape, for drawing thousands at once. `code` gives each vertex the number of its part. */
export function merged(made: Projected, codes: Record<string, number>): THREE.BufferGeometry {
  const pos: number[] = [], nor: number[] = [], uv: number[] = [], code: number[] = [], index: number[] = [], v = new THREE.Vector3(), nm = new THREE.Matrix3();
  for (const [id, mesh] of made.partMeshes) {
    const g = mesh.geometry, a = g.attributes, at = pos.length / 3; nm.getNormalMatrix(mesh.matrixWorld);
    for (let i = 0; i < a.position.count; i++) {
      v.fromBufferAttribute(a.position as THREE.BufferAttribute, i).applyMatrix4(mesh.matrixWorld); pos.push(v.x, v.y, v.z);
      v.fromBufferAttribute(a.normal as THREE.BufferAttribute, i).applyMatrix3(nm).normalize(); nor.push(v.x, v.y, v.z); uv.push(a.uv.getX(i), a.uv.getY(i)); code.push(codes[id] ?? 0);
    }
    for (let i = 0; i < g.index!.count; i++) index.push(at + g.index!.getX(i));
  }
  const out = new THREE.BufferGeometry(); out.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); out.setAttribute("normal", new THREE.Float32BufferAttribute(nor, 3)); out.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2)); out.setAttribute("code", new THREE.Float32BufferAttribute(code, 1)); out.setIndex(index); return out;
}
