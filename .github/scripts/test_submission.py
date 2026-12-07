import pathlib
import unittest

import submission

REPO = pathlib.Path(__file__).resolve().parents[2]
INDEX = (REPO / "conham.radio.html").read_text()

FORM_BODY = """### Conference name

JawnCon

### Edition

_No response_

### Logo text

JAWNCON

### Channels

HRV | Hotspot | 445.950 | - | CC1 | DMR | TG 9 | -
Fox Hunt | Fox 1 | 146.420 | - | - | FM | - | -
"""


def page_with(body_html: str) -> str:
    """The index page with its body content swapped for body_html, scripts untouched."""
    start = INDEX.index('<div class="crt">')
    end = INDEX.index("</div>\n    <script>") + len("</div>")
    return INDEX[:start] + body_html + INDEX[end:]


class FormFieldTest(unittest.TestCase):
    def test_returns_single_line_value(self):
        self.assertEqual(submission.form_field(FORM_BODY, "Conference name"), "JawnCon")

    def test_no_response_is_empty(self):
        self.assertEqual(submission.form_field(FORM_BODY, "Edition"), "")

    def test_missing_heading_is_empty(self):
        self.assertEqual(submission.form_field(FORM_BODY, "Dates"), "")

    def test_multiline_value_kept_whole(self):
        self.assertEqual(
            submission.form_field(FORM_BODY, "Channels").splitlines()[1],
            "Fox Hunt | Fox 1 | 146.420 | - | - | FM | - | -",
        )


class LogoOverrideTest(unittest.TestCase):
    def test_reads_logo_line(self):
        request = " - use the short name\nlogo: TEST\nthanks"
        self.assertEqual(submission.logo_override(request), "TEST")

    def test_case_and_spacing_ignored(self):
        self.assertEqual(submission.logo_override("  Logo:   JAWN CON  "), "JAWN CON")

    def test_first_logo_line_wins(self):
        self.assertEqual(submission.logo_override("logo: ONE\nlogo: TWO"), "ONE")

    def test_absent_is_empty(self):
        self.assertEqual(submission.logo_override("use the logo text TEST"), "")


class PrIssueTest(unittest.TestCase):
    def test_submission_branch_gives_issue(self):
        self.assertEqual(submission.issue_for_branch("submission/issue-14"), "14")

    def test_other_branches_give_nothing(self):
        for branch in ["main", "submission/issue-", "submission/issue-14x", "x/submission/issue-14"]:
            with self.subTest(branch=branch):
                self.assertEqual(submission.issue_for_branch(branch), "")


class ValidatePageTest(unittest.TestCase):
    def problems(self, html: str, name: str = "newcon.html") -> list[str]:
        return submission.validate_page(name, html, INDEX)

    def test_every_existing_page_passes(self):
        for page in sorted(REPO.glob("*.html")):
            with self.subTest(page=page.name):
                self.assertEqual(self.problems(page.read_text(), page.name), [])

    def test_bad_filename(self):
        for name in ["../x.html", "New Con.html", "sub/x.html", "x.htm", ".html"]:
            with self.subTest(name=name):
                self.assertTrue(self.problems(INDEX, name))

    def test_extra_script(self):
        html = INDEX.replace("</body>", "<script>alert(1)</script></body>")
        self.assertTrue(self.problems(html))

    def test_altered_script(self):
        html = INDEX.replace('"Enter"', '"Escape"')
        self.assertTrue(self.problems(html))

    def test_event_handler_attribute(self):
        self.assertTrue(self.problems(page_with('<p onclick="x()">hi</p>')))

    def test_script_urls(self):
        for url in ["javascript:alert(1)", " JavaScript:x", "data:text/html,x", "vbscript:x"]:
            with self.subTest(url=url):
                self.assertTrue(self.problems(page_with(f'<a href="{url}">x</a>')))

    def test_forbidden_tags(self):
        for tag in ["iframe", "object", "embed", "form", "base", "svg", "style", "math", "img"]:
            with self.subTest(tag=tag):
                self.assertTrue(self.problems(page_with(f"<{tag}></{tag}>")))

    def test_refresh_meta(self):
        meta = '<meta http-equiv="refresh" content="0;url=https://evil.example">'
        self.assertTrue(self.problems(page_with(meta)))

    def test_foreign_stylesheet(self):
        link = '<link rel="stylesheet" href="https://evil.example/x.css">'
        self.assertTrue(self.problems(page_with(link)))

    def test_css_url_in_style_attribute(self):
        self.assertTrue(self.problems(page_with('<p style="background:url(https://x)">x</p>')))

    def test_secret_in_page(self):
        self.assertTrue(self.problems(page_with("<p>sk-ant-oat01-abcdefghijklmnop</p>")))

    def test_ordinary_content_passes(self):
        html = page_with(
            '<div class="crt"><p style="margin:0">'
            '<a href="https://jawncon.org">JawnCon</a></p></div>'
        )
        self.assertEqual(self.problems(html), [])


class FindSecretsTest(unittest.TestCase):
    def test_finds_known_token_shapes(self):
        for text in [
            "sk-ant-api03-abcdefghijklmnopqrstu",
            "ghs_" + "a" * 36,
            "ghp_" + "b" * 36,
            "github_pat_" + "c" * 40,
            "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJ4In0.sig",
        ]:
            with self.subTest(text=text[:12]):
                self.assertTrue(submission.find_secrets(text))

    def test_ignores_existing_og_image_url(self):
        self.assertEqual(submission.find_secrets(INDEX), [])


if __name__ == "__main__":
    unittest.main()
