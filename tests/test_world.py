"""The 3D map's walker, run from the built file the page uses: walls stop you, low roofs can be jumped on, and the steps don't depend on the frame rate."""
import json
import pathlib
import shutil
import subprocess
import unittest

WEB = pathlib.Path(__file__).resolve().parent.parent / "web"
CODE = """
const { Walker, EYE } = await import(process.argv[1]);
const boxes = [{ x: 0, z: -2, h: 3 }, { x: 3, z: -2, h: 0.3 }], near = (x, z) => boxes.filter((b) => Math.abs(b.x - x) < 1.2 && Math.abs(b.z - z) < 1.2);
const still = { ahead: 0, aside: 0, run: false, jump: false, yaw: 0 }, on = { ...still, ahead: 1 };
const walk = (x, wish, ms, hz, jumpAt = -1) => { const w = new Walker(near, 0.36); w.put(x, 0); let top = 0; for (let t = 0; t <= ms; t += 1000 / hz) { w.advance(1000 + t, { ...wish, jump: jumpAt >= 0 && t >= jumpAt && t < jumpAt + 40 }); top = Math.max(top, w.y); } return { x: w.x, y: w.y, z: w.z, top, ground: w.onGround }; };
console.log(JSON.stringify({ eye: EYE, wall: walk(0, on, 3000, 60), run: walk(0, { ...on, run: true }, 3000, 20), free: walk(-3, on, 1000, 60), slow: walk(-3, on, 1000, 24), low: walk(3, on, 3000, 60), jump: walk(3, on, 700, 60, 500), slant: walk(0, { ...on, yaw: 0.5 }, 3000, 60), rest: walk(-3, still, 1000, 60) }));
"""


@unittest.skipUnless(shutil.which("node"), "needs Node")
class TheWalker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        got = subprocess.run(["node", "--input-type=module", "-e", CODE, (WEB / "world.js").as_uri()], capture_output=True, text=True, timeout=60)
        if got.returncode:
            raise AssertionError(got.stderr[-2000:])
        cls.got = json.loads(got.stdout)

    def test_a_wall_stops_you_even_running_on_a_slow_computer(self):
        for how in ("wall", "run"):
            self.assertAlmostEqual(self.got[how]["z"], -2 + 0.36 + 0.13, delta=0.06)
            self.assertEqual(self.got[how]["y"], 0)

    def test_you_slide_along_a_wall(self):
        self.assertGreater(self.got["slant"]["x"], 0.45)

    def test_the_frame_rate_does_not_change_how_far_you_get(self):
        self.assertLess(self.got["free"]["z"], -1.4)
        self.assertAlmostEqual(self.got["free"]["z"], self.got["slow"]["z"], delta=0.1)

    def test_a_low_roof_needs_a_jump(self):
        self.assertGreater(self.got["low"]["z"], -1.6)
        self.assertGreater(self.got["jump"]["top"], 0.3)

    def test_standing_still_is_still(self):
        self.assertEqual((self.got["rest"]["x"], self.got["rest"]["z"], self.got["rest"]["ground"]), (-3, 0, True))


class TheBuiltFile(unittest.TestCase):
    def test_it_carries_the_licence_it_has_to(self):
        self.assertIn("three.js authors", (WEB / "world.js").read_text(encoding="utf-8")[:1500])

    def test_it_calls_nobody(self):
        text = (WEB / "world.js").read_text(encoding="utf-8")
        for word in ("eval(", "new Function(", "sendBeacon", "WebSocket"):
            self.assertNotIn(word, text)
