"""Static validation for the product/AEO landing page draft in site/."""

import json
import os
import re
import unittest
from html.parser import HTMLParser

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE_DIR = os.path.join(REPO_ROOT, "site")
INDEX_PATH = os.path.join(SITE_DIR, "index.html")


class _VisibleTextParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self._skip_depth = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self._skip_depth += 1
        elif tag in {"p", "summary", "li", "h1", "h2", "h3", "figcaption"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self._skip_depth:
            self._skip_depth -= 1
        elif tag in {"p", "summary", "li", "h1", "h2", "h3", "figcaption"}:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self._skip_depth:
            self.parts.append(data)


def _norm(text):
    return re.sub(r"\s+", " ", text).strip()


class TestLandingPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(INDEX_PATH, encoding="utf-8") as fh:
            cls.html = fh.read()
        cls.blocks = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>',
            cls.html,
            flags=re.DOTALL,
        )
        cls.schema = [json.loads(block) for block in cls.blocks]
        parser = _VisibleTextParser()
        parser.feed(cls.html)
        cls.visible_text = _norm(" ".join(parser.parts))

    def test_required_metadata_and_assets_exist(self):
        self.assertIn("<title>Focus Guard", self.html)
        self.assertIn('name="description"', self.html)
        self.assertIn('property="og:title"', self.html)
        self.assertIn('property="og:image"', self.html)
        self.assertIn('name="twitter:card"', self.html)
        self.assertIn('rel="icon"', self.html)
        for asset in (
            "favicon.svg",
            "og-image.png",
            "../assets/focus-guard.svg",
            "../assets/screenshots/hero.png",
            "../assets/screenshots/nudge-card.png",
            "../assets/screenshots/summary.png",
            "../assets/screenshots/compact-hud.png",
        ):
            self.assertIn(asset, self.html)
            resolved = os.path.normpath(os.path.join(SITE_DIR, asset))
            self.assertTrue(
                os.path.isfile(resolved), f"missing landing page asset: {asset}"
            )

    def test_page_has_no_external_script_or_stylesheet_dependencies(self):
        self.assertNotRegex(self.html, r'<script[^>]+src=')
        self.assertNotRegex(self.html, r'<link[^>]+rel="stylesheet"')
        self.assertNotIn("@import", self.visible_text)

    def test_metadata_schema_fields_and_visible_sections(self):
        apps = [s for s in self.schema if s.get("@type") == "SoftwareApplication"]
        self.assertEqual(len(apps), 1)
        app = apps[0]
        self.assertEqual(app["name"], "Focus Guard")
        self.assertEqual(app["applicationCategory"], "ProductivityApplication")
        self.assertIn("Windows 10/11", app["operatingSystem"])
        self.assertIn("Linux X11", app["operatingSystem"])
        self.assertIn("offline", app["description"].lower())
        self.assertTrue(app["downloadUrl"].endswith("/releases/latest"))
        # Pricing is intentionally pending; offers are added once confirmed.
        self.assertNotIn("offers", app)
        self.assertIn("Pricing to be confirmed", self.visible_text)
        for heading in ("What it does", "Install", "Pricing"):
            self.assertIn(heading, self.visible_text)

    def test_faq_schema_matches_visible_faq_text(self):
        faqs = [s for s in self.schema if s.get("@type") == "FAQPage"]
        self.assertEqual(len(faqs), 1)
        entries = faqs[0]["mainEntity"]
        self.assertGreaterEqual(len(entries), 6)
        self.assertLessEqual(len(entries), 8)
        for entry in entries:
            self.assertEqual(entry["@type"], "Question")
            question = _norm(entry["name"])
            answer = _norm(entry["acceptedAnswer"]["text"])
            self.assertIn(question, self.visible_text)
            self.assertIn(answer, self.visible_text)

    def test_stable_direct_download_links_are_present(self):
        setup_url = (
            "https://github.com/omar-m-h18/focus-guard/releases/latest/download/"
            "FocusGuard-Setup.exe"
        )
        deb_url = (
            "https://github.com/omar-m-h18/focus-guard/releases/latest/download/"
            "focus-guard_amd64.deb"
        )
        self.assertIn(f'href="{setup_url}"', self.html)
        self.assertIn(f'href="{deb_url}"', self.html)
        self.assertIn("always downloads the newest installer", self.visible_text)
        self.assertIn("always the newest version", self.visible_text)
        self.assertIn("releases/latest", self.html)

    def test_comparison_faq_is_factual_and_non_blocking_claim_is_present(self):
        self.assertIn("not a blocker", self.visible_text)
        self.assertIn("ActivityWatch", self.html)
        self.assertIn("Cold Turkey", self.html)
        self.assertIn("Freedom", self.html)


if __name__ == "__main__":
    unittest.main()
