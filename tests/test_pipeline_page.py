"""Runs the pipeline template's real script in Node against a minimal fake DOM."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

WEB = Path(__file__).parent.parent / "web"
NODE = shutil.which("node")


@unittest.skipUnless(NODE, "Node.js not installed")
class TestPipelineBatches(unittest.TestCase):
    def render(self, pipeline, actions=""):
        """Load the page, run `actions` (JS), return the last full redraw."""
        helpers = (WEB / "static/js/safe-html.js").read_text(encoding="utf-8")
        template = (WEB / "templates/dashboard_pipeline.html").read_text(encoding="utf-8")
        script = re.search(r"<script>\n(.*?)</script>", template, re.S).group(1)
        code = f"""
            {helpers}
            const elements = {{}};
            const document = {{getElementById: id =>
                elements[id] ??= {{insertAdjacentHTML() {{}}, remove() {{}}}}}};
            const fetch = async url => ({{
                json: async () => url.endsWith('/stats') ? {{}} : {json.dumps(pipeline)},
            }});
            const settle = () => new Promise(resolve => setTimeout(resolve, 20));
            {script}
            (async () => {{
                await settle();
                {actions}
                await settle();
                console.log(JSON.stringify(elements['pipeline-content'].innerHTML));
            }})();
        """
        result = subprocess.run([NODE, "-"], input=code, capture_output=True,
                                text=True, encoding="utf-8", timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def setUp(self):
        self.opps = [{"id": i, "title": f"T{i}"} for i in range(60)]

    def test_first_batch_only_with_total_in_heading(self):
        html = self.render({"unclassified": self.opps})
        self.assertEqual(html.count("<h3"), 25)
        self.assertIn("Unclassified (60)", html)
        self.assertIn("Show 25 more (25 of 60 shown)", html)

    def test_sam_link_has_noopener(self):
        html = self.render({"go": [{"id": 1, "title": "T", "link": "https://sam.gov/opp/1"}]})
        self.assertIn('href="https://sam.gov/opp/1" target="_blank" rel="noopener"', html)

    def test_no_button_when_everything_fits(self):
        html = self.render({"go": self.opps[:25]})
        self.assertEqual(html.count("<h3"), 25)
        self.assertNotIn("Show ", html)

    def test_skip_starts_collapsed(self):
        html = self.render({"skip": self.opps[:3]})
        self.assertEqual(html.count("<h3"), 0)
        self.assertIn("Skip (3)", html)
        self.assertIn("Show 3 more (0 of 3 shown)", html)

    def test_expanded_section_survives_a_decision(self):
        html = self.render({"unclassified": self.opps, "go": self.opps[:30]},
                           "showMore('unclassified'); await decide(1, 'go');")
        self.assertEqual(html.count("<h3"), 50 + 25)  # only one section expanded
        self.assertIn("Show 10 more (50 of 60 shown)", html)
        self.assertIn("Show 5 more (25 of 30 shown)", html)


if __name__ == "__main__":
    unittest.main()
