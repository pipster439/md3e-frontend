#!/usr/bin/env python3
"""
tailwind_to_css.py — Deterministic Tailwind v4 & v3 Preset Generator for MD3E.

Reads all `--md-sys-*` system custom properties from:
  - assets/tokens/md3e-tokens.css
  - assets/tokens/md3e-motion.css
  - assets/tokens/md3e-shapes.css

Generates:
  - assets/tailwind/md3e-theme.css    (Tailwind CSS v4 @theme inline + static @theme breakpoints + @utility)
  - assets/tailwind/tailwind.config.js (Tailwind CSS v3 theme.extend preset)

Zero external dependencies (Python 3 stdlib only). Preserves all existing `md-*`
utility names while achieving 100% coverage of every `--md-sys-*` token.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOKEN_SOURCES = (
    ROOT / "assets" / "tokens" / "md3e-tokens.css",
    ROOT / "assets" / "tokens" / "md3e-motion.css",
    ROOT / "assets" / "tokens" / "md3e-shapes.css",
)
OUT_THEME_CSS = ROOT / "assets" / "tailwind" / "md3e-theme.css"
OUT_CONFIG_JS = ROOT / "assets" / "tailwind" / "tailwind.config.js"

DECL_RE = re.compile(r"(--md-sys-[a-z0-9-]+)\s*:\s*([^;]+);")

TYPESCALE_ROLES = (
    "display-large",
    "display-medium",
    "display-small",
    "headline-large",
    "headline-medium",
    "headline-small",
    "title-large",
    "title-medium",
    "title-small",
    "body-large",
    "body-medium",
    "body-small",
    "label-large",
    "label-medium",
    "label-small",
)

MOTION_SPRING_NAMES = (
    "fast-spatial",
    "default-spatial",
    "slow-spatial",
    "fast-effects",
    "default-effects",
    "slow-effects",
)

SPACING_EXACT_MAP = {
    "--md-sys-touch-target-min": "md-touch",
    "--md-sys-layout-margin-compact": "md-margin-compact",
    "--md-sys-layout-margin-medium": "md-margin-medium",
    "--md-sys-layout-margin-expanded": "md-margin-expanded",
    "--md-sys-layout-margin-large": "md-margin-large",
    "--md-sys-layout-margin-extra-large": "md-margin-extra-large",
    "--md-sys-layout-gutter-compact": "md-gutter-compact",
    "--md-sys-layout-gutter-medium": "md-gutter-medium",
    "--md-sys-layout-gutter-expanded": "md-gutter-expanded",
    "--md-sys-layout-gutter-large": "md-gutter-large",
    "--md-sys-layout-gutter-extra-large": "md-gutter-extra-large",
    "--md-sys-layout-pane-gap": "md-pane-gap",
    "--md-sys-nav-rail-width-collapsed": "md-nav-rail-collapsed",
    "--md-sys-nav-rail-width-expanded": "md-nav-rail-expanded",
    "--md-sys-density-offset": "md-density-offset",
    "--md-sys-density-step": "md-density-step",
    "--md-sys-icon-size": "md-icon",
    "--md-sys-icon-size-xs": "md-icon-xs",
    "--md-sys-icon-size-sm": "md-icon-sm",
    "--md-sys-icon-size-md": "md-icon-md",
    "--md-sys-icon-size-lg": "md-icon-lg",
    "--md-sys-icon-size-xl": "md-icon-xl",
}

RADIUS_EXACT_MAP = {
    "--md-sys-shape-corner-none": "md-none",
    "--md-sys-shape-corner-extra-small": "md-xs",
    "--md-sys-shape-corner-extra-small-top": "md-xs-top",
    "--md-sys-shape-corner-small": "md-sm",
    "--md-sys-shape-corner-medium": "md-md",
    "--md-sys-shape-corner-large": "md-lg",
    "--md-sys-shape-corner-large-top": "md-lg-top",
    "--md-sys-shape-corner-large-end": "md-lg-end",
    "--md-sys-shape-corner-large-start": "md-lg-start",
    "--md-sys-shape-corner-large-increased": "md-lg-inc",
    "--md-sys-shape-corner-extra-large": "md-xl",
    "--md-sys-shape-corner-extra-large-increased": "md-xl-inc",
    "--md-sys-shape-corner-extra-extra-large": "md-2xl",
    "--md-sys-shape-corner-full": "md-full",
}

STATE_OPACITY_MAP = {
    "--md-sys-state-hover-state-layer-opacity": "md-hover",
    "--md-sys-state-focus-state-layer-opacity": "md-focus",
    "--md-sys-state-pressed-state-layer-opacity": "md-pressed",
    "--md-sys-state-dragged-state-layer-opacity": "md-dragged",
    "--md-sys-state-disabled-container-opacity": "md-disabled-container",
    "--md-sys-state-disabled-content-opacity": "md-disabled-content",
}

# M3E window size classes: --md-sys-breakpoint-* tokens store upper bounds for
# compact..large (600px, 840px, 1200px, 1600px) and the >=1600px threshold for
# extra-large, whereas Tailwind @theme --breakpoint-* and v3 screens are
# min-width queries (0px, 600px, 840px, 1200px, 1600px).
BREAKPOINT_KEY_MAP = (
    ("--md-sys-breakpoint-compact", "md-compact", "0px"),
    ("--md-sys-breakpoint-medium", "md-medium", "600px"),
    ("--md-sys-breakpoint-expanded", "md-expanded", "840px"),
    ("--md-sys-breakpoint-large", "md-large", "1200px"),
    ("--md-sys-breakpoint-extra-large", "md-xlarge", "1600px"),
)


def parse_system_tokens() -> tuple[list[str], dict[str, str]]:
    """Return ordered unique `--md-sys-*` token names and their first-seen raw values."""
    ordered: list[str] = []
    values: dict[str, str] = {}
    for path in TOKEN_SOURCES:
        if not path.is_file():
            raise FileNotFoundError(f"Required token source not found: {path}")
        text = path.read_text(encoding="utf-8")
        for match in DECL_RE.finditer(text):
            name = match.group(1)
            val = match.group(2).strip()
            if name not in values:
                ordered.append(name)
                values[name] = val
    return ordered, values


def extract_sections(ordered: list[str], values: dict[str, str]) -> dict[str, object]:
    token_set = set(ordered)

    colors: list[tuple[str, str]] = [
        ("md-" + tok.removeprefix("--md-sys-color-"), tok)
        for tok in ordered
        if tok.startswith("--md-sys-color-")
    ]
    if "--md-sys-focus-ring-color" in token_set:
        colors.append(("md-focus-ring", "--md-sys-focus-ring-color"))

    spacing: list[tuple[str, str]] = []
    for tok in ordered:
        if tok.startswith("--md-sys-spacing-"):
            spacing.append(("md-" + tok.removeprefix("--md-sys-spacing-"), tok))
        elif tok in SPACING_EXACT_MAP:
            spacing.append((SPACING_EXACT_MAP[tok], tok))

    radii: list[tuple[str, str]] = [
        (RADIUS_EXACT_MAP[tok], tok) for tok in ordered if tok in RADIUS_EXACT_MAP
    ]

    shadows: list[tuple[str, str]] = [
        ("md-" + tok.removeprefix("--md-sys-elevation-"), tok)
        for tok in ordered
        if tok.startswith("--md-sys-elevation-")
    ]

    opacities: list[tuple[str, str]] = [
        (STATE_OPACITY_MAP[tok], tok) for tok in ordered if tok in STATE_OPACITY_MAP
    ]

    fonts: list[tuple[str, str]] = []
    for tok in ("--md-sys-typescale-brand-font", "--md-sys-typescale-plain-font"):
        if tok in token_set:
            key = "md-" + tok.removeprefix("--md-sys-typescale-").removesuffix("-font")
            fonts.append((key, tok))
    for role in TYPESCALE_ROLES:
        tok = f"--md-sys-typescale-{role}-font"
        if tok in token_set:
            fonts.append((f"md-{role}", tok))

    easings: list[tuple[str, str]] = []
    for name in MOTION_SPRING_NAMES:
        tok = f"--md-sys-motion-{name}-easing"
        if tok in token_set:
            easings.append((f"md-{name}", tok))
    for name in MOTION_SPRING_NAMES:
        tok = f"--md-sys-motion-{name}-bezier-easing"
        if tok in token_set:
            easings.append((f"md-{name}-bezier", tok))
    for tok in ordered:
        if tok.startswith("--md-sys-motion-easing-"):
            easings.append(("md-" + tok.removeprefix("--md-sys-motion-easing-"), tok))

    durations: list[tuple[str, str]] = []
    for name in MOTION_SPRING_NAMES:
        tok = f"--md-sys-motion-{name}-duration"
        if tok in token_set:
            durations.append((f"md-{name}", tok))
    for name in MOTION_SPRING_NAMES:
        tok = f"--md-sys-motion-{name}-bezier-duration"
        if tok in token_set:
            durations.append((f"md-{name}-bezier", tok))
    for tok in ordered:
        if tok.startswith("--md-sys-motion-duration-"):
            durations.append(("md-" + tok.removeprefix("--md-sys-motion-duration-"), tok))

    motion_shorthands: list[tuple[str, str]] = []
    for name in MOTION_SPRING_NAMES:
        for suffix in ("", "-bezier"):
            tok = f"--md-sys-motion-{name}{suffix}"
            if tok in token_set:
                motion_shorthands.append((f"md-{name}{suffix}", tok))

    shape_masks: list[tuple[str, str]] = [
        ("md-" + tok.removeprefix("--md-sys-shape-mask-"), tok)
        for tok in ordered
        if tok.startswith("--md-sys-shape-mask-")
    ]

    breakpoints: list[tuple[str, str, str]] = []
    for tok, key, min_width in BREAKPOINT_KEY_MAP:
        if tok in token_set:
            breakpoints.append((key, tok, min_width))

    return {
        "colors": colors,
        "spacing": spacing,
        "radii": radii,
        "shadows": shadows,
        "opacities": opacities,
        "fonts": fonts,
        "easings": easings,
        "durations": durations,
        "motion_shorthands": motion_shorthands,
        "shape_masks": shape_masks,
        "breakpoints": breakpoints,
        "token_set": token_set,
    }


def generate_theme_css(sections: dict[str, object]) -> str:
    lines: list[str] = [
        "/* ============================================================================",
        " * md3e-theme.css — Tailwind CSS v4 @theme inline for Material 3 Expressive",
        " * Generated deterministically by scripts/tailwind_to_css.py — DO NOT EDIT BY HAND.",
        " * Import assets/tokens/md3e-tokens.css, md3e-motion.css (and optional md3e-shapes.css)",
        " * before importing this file.",
        " * ========================================================================== */",
        "",
        "@theme inline {",
        "  /* --- Colour roles & focus ring ------------------------------------------- */",
    ]
    for key, tok in sections["colors"]:
        lines.append(f"  --color-{key}: var({tok});")

    lines.extend([
        "",
        "  /* --- Spacing, layout, nav rail, density, icon sizes & focus geometry ----- */",
    ])
    for key, tok in sections["spacing"]:
        lines.append(f"  --spacing-{key}: var({tok});")
    lines.append("  --spacing-md-focus-ring-width: var(--md-sys-focus-ring-width);")
    lines.append("  --spacing-md-focus-ring-gap: var(--md-sys-focus-ring-gap);")
    lines.append("  --container-md-measure: var(--md-sys-layout-measure-max);")
    for key, tok, _ in sections["breakpoints"]:
        lines.append(f"  --container-{key}: var({tok});")

    lines.extend([
        "",
        "  /* --- State layer & disabled opacities ------------------------------------ */",
    ])
    for key, tok in sections["opacities"]:
        lines.append(f"  --opacity-{key}: var({tok});")

    lines.extend([
        "",
        "  /* --- Shape corners (10-step scale + 4 asymmetric directional corners) ---- */",
    ])
    for key, tok in sections["radii"]:
        lines.append(f"  --radius-{key}: var({tok});")

    lines.extend([
        "",
        "  /* --- Elevation shadows (levels 0-5) -------------------------------------- */",
    ])
    for key, tok in sections["shadows"]:
        lines.append(f"  --shadow-{key}: var({tok});")

    lines.extend([
        "",
        "  /* --- Typography (font families + 30 baseline/emphasized styles) ---------- */",
    ])
    for key, tok in sections["fonts"]:
        lines.append(f"  --font-{key}: var({tok});")

    for role in TYPESCALE_ROLES:
        lines.append("")
        lines.append(f"  --text-md-{role}: var(--md-sys-typescale-{role}-size);")
        lines.append(f"  --text-md-{role}--line-height: var(--md-sys-typescale-{role}-line-height);")
        lines.append(f"  --text-md-{role}--letter-spacing: var(--md-sys-typescale-{role}-tracking);")
        lines.append(f"  --text-md-{role}--font-weight: var(--md-sys-typescale-{role}-weight);")
        lines.append(f"  --text-md-{role}-emphasized: var(--md-sys-typescale-{role}-size);")
        lines.append(f"  --text-md-{role}-emphasized--line-height: var(--md-sys-typescale-{role}-line-height);")
        lines.append(f"  --text-md-{role}-emphasized--letter-spacing: var(--md-sys-typescale-{role}-emphasized-tracking);")
        lines.append(f"  --text-md-{role}-emphasized--font-weight: var(--md-sys-typescale-{role}-emphasized-weight);")

    lines.extend([
        "",
        "  /* --- Motion easings (spring linear() + Web bezier + legacy M3 curves) ---- */",
    ])
    for key, tok in sections["easings"]:
        lines.append(f"  --ease-{key}: var({tok});")

    lines.extend([
        "",
        "  /* --- Variable icon axes & active motion scheme --------------------------- */",
        "  --md-icon-fill: var(--md-sys-icon-fill);",
        "  --md-icon-weight: var(--md-sys-icon-weight);",
        "  --md-icon-grade: var(--md-sys-icon-grade);",
        "  --md-icon-opsz: var(--md-sys-icon-opsz);",
        "  --md-motion-scheme: var(--md-sys-motion-scheme);",
        "}",
        "",
        "/* Static @theme block required for @media breakpoint queries in Tailwind v4 */",
        "@theme {",
    ])
    for key, _, static_val in sections["breakpoints"]:
        lines.append(f"  --breakpoint-{key}: {static_val};")
    lines.append("}")
    lines.append("")

    lines.append("/* --- Motion duration utilities (spring + bezier + legacy short/medium/long) */")
    for key, tok in sections["durations"]:
        lines.append(f"@utility duration-{key} {{")
        lines.append(f"  transition-duration: var({tok});")
        lines.append("}")
        lines.append("")

    lines.append("/* --- Motion shorthand transition utilities --------------------------------- */")
    for key, tok in sections["motion_shorthands"]:
        lines.append(f"@utility motion-{key} {{")
        lines.append(f"  transition: all var({tok});")
        lines.append("}")
        lines.append("")

    lines.append("/* --- 35 AndroidX MaterialShapes CSS mask utilities ------------------------- */")
    for key, tok in sections["shape_masks"]:
        lines.append(f"@utility mask-{key} {{")
        lines.append(f"  mask-image: var({tok});")
        lines.append(f"  -webkit-mask-image: var({tok});")
        lines.append("  mask-size: 100% 100%;")
        lines.append("  -webkit-mask-size: 100% 100%;")
        lines.append("  mask-repeat: no-repeat;")
        lines.append("  -webkit-mask-repeat: no-repeat;")
        lines.append("}")
        lines.append("")

    return "\n".join(lines)


def generate_config_js(sections: dict[str, object]) -> str:
    lines: list[str] = [
        "/**",
        " * tailwind.config.js — Tailwind CSS v3 Theme Extension for Material 3 Expressive",
        " * Generated deterministically by scripts/tailwind_to_css.py — DO NOT EDIT BY HAND.",
        " * @type {import('tailwindcss').Config}",
        " */",
        "module.exports = {",
        "  content: ['./src/**/*.{html,js,ts,jsx,tsx,vue,svelte}'],",
        "  theme: {",
        "    extend: {",
        "      colors: {",
    ]
    for key, tok in sections["colors"]:
        lines.append(f"        '{key}': 'var({tok})',")
    lines.append("      },")

    lines.append("      spacing: {")
    for key, tok in sections["spacing"]:
        lines.append(f"        '{key}': 'var({tok})',")
    lines.append("      },")

    lines.append("      maxWidth: {")
    lines.append("        'md-measure': 'var(--md-sys-layout-measure-max)',")
    for key, tok, _ in sections["breakpoints"]:
        lines.append(f"        '{key}': 'var({tok})',")
    lines.append("      },")

    lines.append("      opacity: {")
    for key, tok in sections["opacities"]:
        lines.append(f"        '{key}': 'var({tok})',")
    lines.append("      },")

    lines.append("      borderRadius: {")
    for key, tok in sections["radii"]:
        lines.append(f"        '{key}': 'var({tok})',")
    lines.append("      },")

    lines.append("      boxShadow: {")
    for key, tok in sections["shadows"]:
        lines.append(f"        '{key}': 'var({tok})',")
    lines.append("      },")

    lines.append("      outlineWidth: {")
    lines.append("        'md-focus-ring': 'var(--md-sys-focus-ring-width)',")
    lines.append("      },")

    lines.append("      outlineOffset: {")
    lines.append("        'md-focus-ring': 'var(--md-sys-focus-ring-gap)',")
    lines.append("      },")

    lines.append("      fontFamily: {")
    for key, tok in sections["fonts"]:
        lines.append(f"        '{key}': 'var({tok})',")
    lines.append("      },")

    lines.append("      fontWeight: {")
    lines.append("        'md-icon': 'var(--md-sys-icon-weight)',")
    lines.append("      },")

    lines.append("      fontSize: {")
    for role in TYPESCALE_ROLES:
        lines.extend([
            f"        'md-{role}': ['var(--md-sys-typescale-{role}-size)', {{",
            f"          lineHeight: 'var(--md-sys-typescale-{role}-line-height)',",
            f"          letterSpacing: 'var(--md-sys-typescale-{role}-tracking)',",
            f"          fontWeight: 'var(--md-sys-typescale-{role}-weight)',",
            "        }],",
            f"        'md-{role}-emphasized': ['var(--md-sys-typescale-{role}-size)', {{",
            f"          lineHeight: 'var(--md-sys-typescale-{role}-line-height)',",
            f"          letterSpacing: 'var(--md-sys-typescale-{role}-emphasized-tracking)',",
            f"          fontWeight: 'var(--md-sys-typescale-{role}-emphasized-weight)',",
            "        }],",
        ])
    lines.append("      },")

    lines.append("      transitionDuration: {")
    for key, tok in sections["durations"]:
        lines.append(f"        '{key}': 'var({tok})',")
    lines.append("      },")

    lines.append("      transitionTimingFunction: {")
    for key, tok in sections["easings"]:
        lines.append(f"        '{key}': 'var({tok})',")
    lines.append("      },")

    lines.append("      screens: {")
    for key, _, static_val in sections["breakpoints"]:
        lines.append(f"        '{key}': '{static_val}',")
    lines.append("      },")

    lines.append("      mdMotion: {")
    lines.append("        'scheme': 'var(--md-sys-motion-scheme)',")
    for key, tok in sections["motion_shorthands"]:
        lines.append(f"        '{key}': 'var({tok})',")
    lines.append("      },")

    lines.append("      mdIcon: {")
    lines.append("        'fill': 'var(--md-sys-icon-fill)',")
    lines.append("        'weight': 'var(--md-sys-icon-weight)',")
    lines.append("        'grade': 'var(--md-sys-icon-grade)',")
    lines.append("        'opsz': 'var(--md-sys-icon-opsz)',")
    lines.append("      },")

    lines.append("      mdShapeMask: {")
    for key, tok in sections["shape_masks"]:
        lines.append(f"        '{key}': 'var({tok})',")
    lines.append("      },")

    lines.extend([
        "    },",
        "  },",
        "  plugins: [],",
        "};",
        "",
    ])
    return "\n".join(lines)


def verify_coverage(ordered: list[str], theme_css: str, config_js: str) -> None:
    css_refs = set(re.findall(r"var\((--md-sys-[a-z0-9-]+)\)", theme_css))
    js_refs = set(re.findall(r"var\((--md-sys-[a-z0-9-]+)\)", config_js))
    missing_css = [t for t in ordered if t not in css_refs]
    missing_js = [t for t in ordered if t not in js_refs]
    if missing_css or missing_js:
        if missing_css:
            print(f"ERROR: Missing {len(missing_css)} tokens in md3e-theme.css: {missing_css[:10]}", file=sys.stderr)
        if missing_js:
            print(f"ERROR: Missing {len(missing_js)} tokens in tailwind.config.js: {missing_js[:10]}", file=sys.stderr)
        sys.exit(1)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Tailwind v4 and v3 presets from MD3E system CSS tokens.")
    parser.add_argument("--check", action="store_true", help="Exit non-zero if generated files differ from disk.")
    args = parser.parse_args()

    ordered, values = parse_system_tokens()
    sections = extract_sections(ordered, values)
    theme_css = generate_theme_css(sections)
    config_js = generate_config_js(sections)
    verify_coverage(ordered, theme_css, config_js)

    if args.check:
        ok = True
        for path, expected in ((OUT_THEME_CSS, theme_css), (OUT_CONFIG_JS, config_js)):
            current = path.read_text(encoding="utf-8") if path.is_file() else ""
            if current != expected:
                print(f"DRIFT: {path.relative_to(ROOT)} is out of sync with system CSS tokens.", file=sys.stderr)
                ok = False
        return 0 if ok else 1

    OUT_THEME_CSS.write_text(theme_css, encoding="utf-8")
    OUT_CONFIG_JS.write_text(config_js, encoding="utf-8")
    print(
        f"Generated {OUT_THEME_CSS.relative_to(ROOT)} ({len(theme_css):,} bytes) and "
        f"{OUT_CONFIG_JS.relative_to(ROOT)} ({len(config_js):,} bytes) covering {len(ordered)} --md-sys-* tokens."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
