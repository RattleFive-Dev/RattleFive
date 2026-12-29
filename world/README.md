# The map in 3D

`web/map.js` lays out the cities, holds the camera, draws the flat map and does everything you can press. This folder is what draws 3D and Walk.
It is built into one file, `web/world.js`, which the page fetches the first time someone opens either view. If it can't run, `web/map.js` draws them itself, more plainly.

- `engine/clock.ts`: even steps out of uneven frames.
- `engine/recipe.ts`, `engine/projector.ts`: things written as trees of simple parts, and the meshes made from them.
- `engine/materials.ts`, `engine/clay.ts`: every surface, in the site's colors.
- `walker.ts`: walking, bumping into walls, jumping.
- `signs.ts`: the screens on the nearest buildings. `snakes.ts`: the snakes.
- `main.ts`: the scene.

To build it: `npm install`, then `npm run build`. `tests/test_world.py` tests the built file, so build before you test.
