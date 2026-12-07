"""Deterministic helpers for the con-submission workflow.

The agent that drafts pages reads untrusted issue text, so nothing it writes is trusted.
`validate` is the gate between its output and a pushed branch: pages may only differ
from the site's own pages in content, never in what runs or loads in a browser.
"""

import argparse
import pathlib
import re
import sys
from html.parser import HTMLParser

PAGE_NAME = re.compile(r"[a-z0-9][a-z0-9-]*\.html")
INDEX_PAGE = "conham.radio.html"
FORBIDDEN_TAGS = frozenset(
    {"iframe", "frame", "frameset", "object", "embed", "applet", "form", "base",
     "svg", "math", "style", "template", "img", "video", "audio"}
)
URL_ATTRIBUTES = frozenset({"href", "src", "action", "formaction", "poster", "background"})
SCRIPT_SCHEMES = ("javascript:", "data:", "vbscript:")
SECRET_PATTERNS = (
    re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{30,}"),
    re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}"),
)
NO_RESPONSE = "_No response_"


def form_field(body: str, label: str) -> str:
    """Return the value under `### <label>` in a GitHub Issue Form body, or "" if unanswered."""
    match = re.search(
        rf"^### {re.escape(label)}[ \t]*\n(.*?)(?=^### |\Z)", body, re.MULTILINE | re.DOTALL
    )
    if match is None:
        return ""
    value = match.group(1).strip()
    return "" if value == NO_RESPONSE else value


def logo_override(request: str) -> str:
    """Return the value of the first `logo: <text>` line in a maintainer's request, or ""."""
    match = re.search(r"^[ \t]*logo:[ \t]*(.+?)[ \t]*$", request, re.MULTILINE | re.IGNORECASE)
    return match.group(1) if match else ""


def issue_for_branch(branch: str) -> str:
    """Return the issue number a `submission/issue-<N>` branch was drafted from, or ""."""
    match = re.fullmatch(r"submission/issue-([0-9]+)", branch)
    return match.group(1) if match else ""


def find_secrets(text: str) -> list[str]:
    """Return a redacted description of each credential-shaped string found in text."""
    return [
        f"credential-shaped text {found.group(0)[:6]}..."
        for pattern in SECRET_PATTERNS
        for found in pattern.finditer(text)
    ]


class _PageScanner(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.scripts: list[tuple[tuple[tuple[str, str], ...], str]] = []
        self.problems: list[str] = []
        self._script_attrs: tuple[tuple[str, str], ...] | None = None
        self._script_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        if tag in FORBIDDEN_TAGS:
            self.problems.append(f"<{tag}> is not allowed")
        if tag == "script":
            self._script_attrs = tuple(sorted(values.items()))
            self._script_text = []
        if tag == "link" and (values.get("rel"), values.get("href")) != ("stylesheet", "style.css"):
            self.problems.append("<link> other than the site stylesheet is not allowed")
        if tag == "meta" and "http-equiv" in values:
            self.problems.append("<meta http-equiv> is not allowed")
        for name, value in values.items():
            self._check_attribute(tag, name, value)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_data(self, data: str) -> None:
        if self._script_attrs is not None:
            self._script_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._script_attrs is not None:
            self.scripts.append((self._script_attrs, "".join(self._script_text).strip()))
            self._script_attrs = None

    def _check_attribute(self, tag: str, name: str, value: str) -> None:
        if name.startswith("on"):
            self.problems.append(f"event handler {name}= on <{tag}> is not allowed")
        # Browsers ignore whitespace and control characters inside a URL scheme.
        compact = re.sub(r"[\x00-\x20]", "", value).lower()
        if name in URL_ATTRIBUTES and compact.startswith(SCRIPT_SCHEMES):
            self.problems.append(f"{name}= on <{tag}> uses a script-capable URL scheme")
        if name == "style" and any(css in compact for css in ("url(", "expression(", "@import")):
            self.problems.append(f"style= on <{tag}> loads or evaluates something")


def _scan(html: str) -> _PageScanner:
    scanner = _PageScanner()
    scanner.feed(html)
    scanner.close()
    return scanner


def validate_page(name: str, html: str, canonical_html: str) -> list[str]:
    """Return every reason the page named `name` may not be published; empty means it may.

    Its scripts must match canonical_html's exactly, so a page can't add behaviour.
    """
    problems = [] if PAGE_NAME.fullmatch(name) or name == INDEX_PAGE else [f"{name!r} is not a valid page name"]
    page = _scan(html)
    problems += page.problems
    if page.scripts != _scan(canonical_html).scripts:
        problems.append("scripts differ from the ones every page shares")
    return problems + find_secrets(html)


def _validate(args: argparse.Namespace) -> int:
    canonical = args.index.read_text()
    problems = [
        f"{page.name}: {problem}"
        for page in args.pages
        for problem in validate_page(page.name, page.read_text(), canonical)
    ] + [f"{text.name}: {secret}" for text in args.text for secret in find_secrets(text.read_text())]
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


def _field(args: argparse.Namespace) -> int:
    print(form_field(args.body.read_text(), args.label))
    return 0


def _logo_override(args: argparse.Namespace) -> int:
    print(logo_override(args.request.read_text()))
    return 0


def _issue_for_branch(args: argparse.Namespace) -> int:
    print(issue_for_branch(args.branch))
    return 0


def main(argv: list[str]) -> int:
    """Run one subcommand (see --help); returns the process exit status."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)

    field = commands.add_parser("field", help="print one answer from an Issue Form body")
    field.add_argument("body", type=pathlib.Path)
    field.add_argument("label")
    field.set_defaults(run=_field)

    logo = commands.add_parser("logo-override", help="print the logo: line of a maintainer request")
    logo.add_argument("request", type=pathlib.Path)
    logo.set_defaults(run=_logo_override)

    branch = commands.add_parser("issue-for-branch", help="print the issue a draft branch belongs to")
    branch.add_argument("branch")
    branch.set_defaults(run=_issue_for_branch)

    validate = commands.add_parser("validate", help="check drafted pages before they are pushed")
    validate.add_argument("--index", type=pathlib.Path, required=True,
                          help="the trusted conham.radio.html whose scripts every page shares")
    validate.add_argument("--text", type=pathlib.Path, action="append", default=[],
                          help="a non-page file to scan for credentials only")
    validate.add_argument("pages", type=pathlib.Path, nargs="*")
    validate.set_defaults(run=_validate)

    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
