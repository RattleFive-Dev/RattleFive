import re
import unittest
from pathlib import Path

WEB = Path(__file__).parent.parent / "web"


class Front(unittest.TestCase):
    def test_the_page_keeps_to_the_live_content_policy(self):
        """The site is served with style-src 'self' and script-src 'self', so nothing inline would work."""
        page = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertNotRegex(page, r"<[^>]*\sstyle=")
        self.assertNotRegex(page, r"<[^>]*\son[a-z]+=")
        self.assertNotIn("<style", page)
        self.assertEqual([], re.findall(r"<script(?![^>]*\ssrc=)[^>]*>", page))


if __name__ == "__main__":
    unittest.main()
