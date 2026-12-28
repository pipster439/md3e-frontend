#!/usr/bin/env python3
"""Download and assemble self-hosted MD3E variable fonts into assets/fonts/.

Fetches Google Sans Flex, Roboto Flex, and Material Symbols Outlined (all
SIL Open Font License 1.1 / Apache 2.0) as compact WOFF2 files and generates
assets/fonts/md3e-fonts.css for zero-network / offline usage.

By default, Material Symbols Outlined is subsetted via the Google Fonts CSS2
``icon_names`` parameter using icons discovered in ``assets/starter/`` plus
the dynamic icon manifest ``assets/fonts/icon-manifest.txt`` while preserving
all four variable axes (FILL, GRAD, opsz, wght). Pass ``--full-icons`` to
fetch the complete offline icon catalog instead.

Usage:
    python scripts/fetch_fonts.py
    python scripts/fetch_fonts.py --full-icons
    python scripts/fetch_fonts.py --icon-manifest path/to/icons.txt --scan path/to/pages
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
from typing import Iterable, Sequence
import urllib.parse
import urllib.request

ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent
FONTS_DIR = ROOT_DIR / "assets" / "fonts"
DEFAULT_STARTER_DIR = ROOT_DIR / "assets" / "starter"
DEFAULT_ICON_MANIFEST = FONTS_DIR / "icon-manifest.txt"

CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

ALLOWED_CSS_HOSTS: frozenset[str] = frozenset({"fonts.googleapis.com"})
ALLOWED_FONT_HOSTS: frozenset[str] = frozenset({"fonts.gstatic.com"})
ALLOWED_ALL_HOSTS: frozenset[str] = ALLOWED_CSS_HOSTS | ALLOWED_FONT_HOSTS

MAX_CSS_BYTES = 1 * 1024 * 1024  # 1 MiB
MAX_FONT_BYTES = 10 * 1024 * 1024  # 10 MiB

ALLOWED_FONT_FACE_DESCRIPTORS: frozenset[str] = frozenset(
    {
        "font-family",
        "font-style",
        "font-weight",
        "font-stretch",
        "font-display",
        "src",
        "unicode-range",
    }
)

MATERIAL_SYMBOLS_BASE_CSS_URL = (
    "https://fonts.googleapis.com/css2?"
    "family=Material+Symbols+Outlined:FILL,GRAD,opsz,wght@0..1,-50..200,20..48,100..700"
    "&display=swap"
)

ICON_NAME_RE = re.compile(r"^[a-z0-9_]+$")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
HTML_ICON_RE = re.compile(
    r"""<[^>]*\bclass\s*=\s*["'][^"']*\bmaterial-symbols-outlined\b[^"']*["'][^>]*>([^<]+)</""",
    re.DOTALL,
)

BASE_FONT_SPECS = [
    {
        "family": "Google Sans Flex",
        "css_url": (
            "https://fonts.googleapis.com/css2?"
            "family=Google+Sans+Flex:GRAD,ROND,opsz,wdth,wght@-50..200,0..100,6..144,25..151,100..1000&display=swap"
        ),
        "subsets": {
            "latin-ext": "google-sans-flex-latin-ext.woff2",
            "latin": "google-sans-flex-latin.woff2",
        },
    },
    {
        "family": "Roboto Flex",
        "css_url": (
            "https://fonts.googleapis.com/css2?"
            "family=Roboto+Flex:GRAD,opsz,wdth,wght@-200..150,8..144,25..151,100..1000&display=swap"
        ),
        "subsets": {
            "latin-ext": "roboto-flex-latin-ext.woff2",
            "latin": "roboto-flex-latin.woff2",
        },
    },
]

# Retained for backwards compatibility with callers inspecting FONT_SPECS.
FONT_SPECS = [
    *BASE_FONT_SPECS,
    {
        "family": "Material Symbols Outlined",
        "css_url": MATERIAL_SYMBOLS_BASE_CSS_URL,
        "subsets": {
            "fallback": "material-symbols-outlined.woff2",
        },
    },
]


def _validate_url(url: str, allowed_hosts: set[str] | frozenset[str]) -> str:
    """Validate that *url* is an HTTPS URL targeting an allowlisted host without credentials."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError(f"Invalid empty URL: {url!r}")
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Disallowed URL scheme {parsed.scheme!r} in {url!r}; only 'https' is permitted")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(f"URL must not contain embedded credentials: {url!r}")
    if not parsed.hostname:
        raise ValueError(f"URL is missing a hostname: {url!r}")
    normalized_host = parsed.hostname.lower().rstrip(".")
    normalized_allowed = {h.lower().rstrip(".") for h in allowed_hosts}
    if normalized_host not in normalized_allowed:
        raise ValueError(
            f"Disallowed host {parsed.hostname!r} in {url!r}; allowed hosts: {sorted(normalized_allowed)}"
        )
    return url


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Redirect handler that re-validates every redirect target against the HTTPS host allowlist."""

    def __init__(self, allowed_hosts: frozenset[str]) -> None:
        super().__init__()
        self._allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        _validate_url(resolved, self._allowed_hosts)
        return super().redirect_request(req, fp, code, msg, headers, resolved)


def _build_opener(allowed_hosts: set[str] | frozenset[str]) -> urllib.request.OpenerDirector:
    """Build a restricted OpenerDirector supporting only HTTPS and validated redirects."""
    opener = urllib.request.OpenerDirector()
    opener.add_handler(urllib.request.HTTPSHandler())
    opener.add_handler(_SafeRedirectHandler(frozenset(allowed_hosts)))
    opener.add_handler(urllib.request.HTTPErrorProcessor())
    opener.add_handler(urllib.request.HTTPDefaultErrorHandler())
    return opener


def _fetch_bytes(
    url: str,
    *,
    allowed_hosts: set[str] | frozenset[str] = ALLOWED_ALL_HOSTS,
    max_bytes: int = MAX_FONT_BYTES,
) -> bytes:
    """Fetch bytes from an allowlisted HTTPS URL with a strict response size bound."""
    _validate_url(url, allowed_hosts)
    if max_bytes <= 0:
        raise ValueError(f"max_bytes must be positive, got {max_bytes}")
    req = urllib.request.Request(url, headers={"User-Agent": CHROME_UA})
    opener = _build_opener(allowed_hosts)
    with opener.open(req, timeout=30) as resp:
        data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"Response from {url!r} exceeded maximum allowed size of {max_bytes} bytes")
    return data


def _sanitize_font_face_body(body: str, local_filename: str) -> str:
    """Allowlist @font-face descriptors and rewrite src to the local WOFF2 asset."""
    sanitized_lines: list[str] = []
    for raw_decl in body.split(";"):
        decl = raw_decl.strip()
        if not decl or ":" not in decl:
            continue
        prop, val = decl.split(":", 1)
        prop_name = prop.strip().lower()
        val_clean = val.strip()
        if prop_name not in ALLOWED_FONT_FACE_DESCRIPTORS:
            continue
        if any(tok in val_clean for tok in ("{", "}", "/*", "*/", "\n", "\r")):
            continue
        if prop_name == "src":
            sanitized_lines.append(f"  src: url('./{local_filename}') format('woff2');")
        else:
            sanitized_lines.append(f"  {prop_name}: {val_clean};")
    return "\n".join(sanitized_lines)


def extract_icons_from_text(text: str) -> set[str]:
    """Extract valid Material Symbols Outlined ligature names from HTML/JS markup."""
    stripped = HTML_COMMENT_RE.sub("", text)
    icons: set[str] = set()
    for match in HTML_ICON_RE.finditer(stripped):
        name = match.group(1).strip()
        if ICON_NAME_RE.fullmatch(name):
            icons.add(name)
    return icons


def load_icon_manifest(manifest_path: pathlib.Path) -> set[str]:
    """Load icon names from a newline/comma-delimited text file or JSON array."""
    raw = manifest_path.read_text(encoding="utf-8")
    if manifest_path.suffix.lower() == ".json":
        parsed = json.loads(raw)
        if not isinstance(parsed, list):
            raise ValueError(f"JSON icon manifest must be a list of strings: {manifest_path}")
        candidates = [str(item).strip() for item in parsed]
    else:
        candidates = []
        for line in raw.splitlines():
            content = line.split("#", 1)[0].strip()
            if not content:
                continue
            candidates.extend(part.strip() for part in content.split(",") if part.strip())

    icons: set[str] = set()
    for name in candidates:
        if not ICON_NAME_RE.fullmatch(name):
            raise ValueError(f"Invalid Material Symbols icon name {name!r} in {manifest_path}")
        icons.add(name)
    return icons


def collect_icon_names(
    scan_paths: Sequence[pathlib.Path],
    manifest_path: pathlib.Path | None = None,
) -> list[str]:
    """Collect deduplicated, alphabetically sorted icon names from files and manifest."""
    icons: set[str] = set()
    for path in scan_paths:
        if path.is_file():
            icons.update(extract_icons_from_text(path.read_text(encoding="utf-8")))
        elif path.is_dir():
            for file_path in sorted(path.rglob("*")):
                if file_path.is_file() and file_path.suffix.lower() in {".html", ".htm", ".js", ".mjs", ".jsx", ".tsx"}:
                    icons.update(extract_icons_from_text(file_path.read_text(encoding="utf-8")))
        else:
            raise FileNotFoundError(f"Scan path does not exist: {path}")

    if manifest_path is not None and manifest_path.is_file():
        icons.update(load_icon_manifest(manifest_path))

    return sorted(icons)


def build_material_symbols_css_url(
    icon_names: Iterable[str] | None = None,
    *,
    full_icons: bool = False,
) -> str:
    """Build the Google Fonts CSS2 URL for Material Symbols Outlined with all 4 variable axes."""
    if full_icons or icon_names is None:
        return MATERIAL_SYMBOLS_BASE_CSS_URL
    cleaned = sorted({name.strip() for name in icon_names if name and name.strip()})
    if not cleaned:
        return MATERIAL_SYMBOLS_BASE_CSS_URL
    for name in cleaned:
        if not ICON_NAME_RE.fullmatch(name):
            raise ValueError(f"Invalid Material Symbols icon name: {name!r}")
    return f"{MATERIAL_SYMBOLS_BASE_CSS_URL}&icon_names={','.join(cleaned)}"


def _extract_font_face_blocks(css_text: str) -> tuple[dict[str, str], list[str]]:
    """Parse both commented (/* subset */ @font-face) and uncommented @font-face blocks."""
    commented = re.findall(r"/\*\s*([^*]+?)\s*\*/\s*@font-face\s*\{([^}]+)\}", css_text)
    by_subset = {subset.strip(): body for subset, body in commented}
    all_blocks = re.findall(r"@font-face\s*\{([^}]+)\}", css_text)
    return by_subset, all_blocks


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download self-hosted MD3E variable fonts and subset Material Symbols Outlined."
    )
    parser.add_argument(
        "--full-icons",
        action="store_true",
        help="Download the complete Material Symbols Outlined font instead of subsetting.",
    )
    parser.add_argument(
        "--icon-manifest",
        type=pathlib.Path,
        default=DEFAULT_ICON_MANIFEST,
        help="Path to a text or JSON manifest of additional/dynamic Material Symbols icon names.",
    )
    parser.add_argument(
        "--scan",
        type=pathlib.Path,
        action="append",
        dest="scan_paths",
        help="HTML/JS file or directory to scan for Material Symbols icons (repeatable; defaults to assets/starter).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    FONTS_DIR.mkdir(parents=True, exist_ok=True)

    scan_paths = args.scan_paths if args.scan_paths else [DEFAULT_STARTER_DIR]
    if args.full_icons:
        material_css_url = build_material_symbols_css_url(full_icons=True)
        subset_label = "full catalog"
    else:
        icon_names = collect_icon_names(scan_paths, manifest_path=args.icon_manifest)
        material_css_url = build_material_symbols_css_url(icon_names, full_icons=False)
        subset_label = f"subset ({len(icon_names)} icons)"

    specs = [
        *BASE_FONT_SPECS,
        {
            "family": "Material Symbols Outlined",
            "css_url": material_css_url,
            "subsets": {
                "fallback": "material-symbols-outlined.woff2",
            },
        },
    ]

    css_parts = [
        "/* ============================================================================\n"
        " * MD3E Self-Hosted Variable Fonts & Material Symbols Outlined\n"
        " * Offline-first local @font-face stylesheet (regenerated via scripts/fetch_fonts.py)\n"
        " * Licenses: SIL Open Font License 1.1 (see assets/fonts/OFL-1.1-LICENSE.txt)\n"
        " * ========================================================================== */\n\n"
    ]

    for spec in specs:
        css_text = _fetch_bytes(
            spec["css_url"],
            allowed_hosts=ALLOWED_CSS_HOSTS,
            max_bytes=MAX_CSS_BYTES,
        ).decode("utf-8")
        by_subset, all_blocks = _extract_font_face_blocks(css_text)

        for subset_key, out_name in spec["subsets"].items():
            if subset_key in by_subset:
                body = by_subset[subset_key]
            elif subset_key == "fallback" and len(all_blocks) == 1:
                body = all_blocks[0]
            else:
                raise RuntimeError(f"Subset {subset_key!r} not found in Google Fonts CSS for {spec['family']}")
            url_m = re.search(r"url\(([^)]+)\)", body)
            if not url_m:
                raise RuntimeError(f"Missing WOFF2 URL for {spec['family']} [{subset_key}]")
            woff2_url = url_m.group(1).strip().strip("'\"")
            data = _fetch_bytes(
                woff2_url,
                allowed_hosts=ALLOWED_FONT_HOSTS,
                max_bytes=MAX_FONT_BYTES,
            )
            out_path = FONTS_DIR / out_name
            out_path.write_bytes(data)
            extra = f" [{subset_label}]" if spec["family"] == "Material Symbols Outlined" else ""
            print(f"Downloaded {out_name} ({len(data):,} bytes){extra}")

            sanitized_body = _sanitize_font_face_body(body, out_name)
            css_parts.append(f"/* {spec['family']} ({subset_key}) */\n@font-face {{\n{sanitized_body}\n}}\n\n")

    css_parts.append(
        ".material-symbols-outlined {\n"
        "  font-family: 'Material Symbols Outlined';\n"
        "  font-weight: normal;\n"
        "  font-style: normal;\n"
        "  font-size: var(--md-sys-icon-size, 24px);\n"
        "  line-height: 1;\n"
        "  letter-spacing: normal;\n"
        "  text-transform: none;\n"
        "  display: inline-flex;\n"
        "  align-items: center;\n"
        "  justify-content: center;\n"
        "  white-space: nowrap;\n"
        "  word-wrap: normal;\n"
        "  direction: ltr;\n"
        "  -webkit-font-feature-settings: 'liga';\n"
        "  font-feature-settings: 'liga';\n"
        "  -webkit-font-smoothing: antialiased;\n"
        "}\n"
    )

    css_out = FONTS_DIR / "md3e-fonts.css"
    css_out.write_text("".join(css_parts), encoding="utf-8", newline="\n")
    print(f"Wrote {css_out.relative_to(ROOT_DIR)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
