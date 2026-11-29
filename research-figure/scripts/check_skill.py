#!/usr/bin/env python3
"""Offline Agent Skills metadata preflight (NOT the official skills-ref validator).

Use `skills-ref validate <skill-dir>` in addition when the official checker is
available. This script checks the visible open specification and package links.
"""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from html import unescape
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote

ALLOWED = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
FIELD_RE = re.compile(r"([A-Za-z0-9_-]+):(?:[ \t]+(.+)|[ \t]*)")
# Reject ambiguous plain scalars from the YAML 1.1/1.2 resolvers; quote them for strings.
NON_STRING_SCALAR_RE = re.compile(
    r"(?:true|false|y|n|yes|no|on|off|null|~"
    r"|[-+]?(?:\.inf|\.nan|0b[01_]+|0o[0-7_]+|0x[0-9a-f_]+"
    r"|(?:[0-9][0-9_]*(?:\.[0-9_]*)?|\.[0-9_]+)(?:e[-+]?[0-9]+)?"
    r"|[0-9][0-9_]*(?::[0-5]?[0-9])+(?:\.[0-9_]*)?)"
    r"|[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}(?:[Tt \t][0-9].*)?)",
    re.IGNORECASE,
)
LINK_DEST = r"(?:<(?P<angle>[^<>\n]*)>|(?P<bare>(?:\\[^\n]|[^\s()<>\\]|\((?:\\[^\n]|[^()\n\\])*\))+))"
LABEL_ATOM = r"(?:\\[^\n]|[^\[\]\\\n]|\n(?![ \t]*(?:\n|$)))"
INLINE_LINK_RE = re.compile(
    rf"(?<!\\)\[(?:{LABEL_ATOM}|\[{LABEL_ATOM}*\])*\]\([ \t\n]*" + LINK_DEST
    + r"""(?:[ \t\n]+(?:"[^"\n]*"|'[^'\n]*'|\([^\n)]*\)))?[ \t\n]*\)"""
)
LINK_DEFINITION_RE = re.compile(r"(?m)^ {0,3}\[[^\]\n]+\]:[ \t]*(?:\n[ \t]*)?" + LINK_DEST + r"(?=[ \t\n]|$)")


def _fallback_header(before: str) -> dict:
    # Only single-line strings, a simple folded description, and a metadata submapping.
    error = "Cannot parse restricted frontmatter without PyYAML; install PyYAML or use skills-ref"

    def scalar(value: str) -> str | None:
        if not value:
            return None
        if re.fullmatch(r'"[^"\\]*"', value):
            return value[1:-1]
        if re.fullmatch(r"'(?:[^']|'')*'", value):
            return value[1:-1].replace("''", "'")
        if NON_STRING_SCALAR_RE.fullmatch(value):
            raise ValueError(error)
        if re.search(r"""^(?:["'!&*|>{}\[\]@`%#]|[-?:](?:[ \t]|$))|:(?:[ \t]|$)|[ \t]#""", value):
            raise ValueError(error)
        return value

    result = {}
    lines = before.split("\n")
    pos = 0
    while pos < len(lines):
        line = lines[pos]
        pos += 1
        if not line.strip(" \t") or line.lstrip(" \t").startswith("#"):
            continue
        field = FIELD_RE.fullmatch(line)
        if field is None or field[1] in result:
            raise ValueError(error)
        key, value = field[1], (field[2] or "").rstrip(" \t")
        folded = key == "description" and value == ">-"
        if not folded and (key != "metadata" or value):
            result[key] = scalar(value)
            continue

        start = pos
        while pos < len(lines) and lines[pos].startswith((" ", "\t")) and lines[pos].strip(" \t"):
            pos += 1
        block = lines[start:pos]
        if not block:
            result[key] = "" if folded else None
            continue
        indent = len(block[0]) - len(block[0].lstrip(" "))
        if not indent or any(not row.startswith(" " * indent) or row[indent] in " \t" for row in block):
            raise ValueError(error)
        if folded:
            result[key] = " ".join(row[indent:] for row in block)
            continue
        metadata = {}
        for row in block:
            field = FIELD_RE.fullmatch(row[indent:])
            if field is None or field[1] in metadata:
                raise ValueError(error)
            metadata[field[1]] = scalar((field[2] or "").rstrip(" \t"))
        result[key] = metadata
    return result


def _header(raw: str) -> dict:
    raw = raw.replace("\r\n", "\n")
    if not raw.startswith("---\n"):
        raise ValueError("SKILL.md must start with YAML frontmatter (---)")
    before, marker, rest = raw[4:].partition("\n---\n")
    if not marker or not rest.strip():
        raise ValueError("SKILL.md must have a closing frontmatter separator and instructions")
    try:
        import yaml  # type: ignore
    except ImportError:
        return _fallback_header(before)
    try:
        meta = yaml.safe_load(before)
    except yaml.YAMLError as e:
        raise ValueError(f"Malformed YAML frontmatter: {e}") from e
    if not isinstance(meta, dict):
        raise ValueError("Frontmatter must be a YAML mapping")
    return meta


def _markdown_lines(text: str):
    """Keep line boundaries but ignore fenced and indented code examples."""
    fence = ""
    can_start_indented = True
    for line in text.splitlines():
        match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence:
            if match and match[1].startswith(fence) and not match[2].strip():
                fence = ""
                can_start_indented = True
            yield ""
        elif not line.strip(" \t"):
            can_start_indented = True
            yield ""
        elif can_start_indented and line.expandtabs(4).startswith("    "):
            # An indented block cannot interrupt a paragraph.
            yield ""
        elif match and (match[1][0] == "~" or "`" not in match[2]):
            fence = match[1]
            yield ""
        else:
            can_start_indented = False
            yield line


def _heading_slugs(text: str) -> set[str]:
    """Generate GitHub-style IDs for ATX and Setext Markdown headings."""
    slugs: set[str] = set()
    previous = ""
    for line in _markdown_lines(text):
        atx = re.fullmatch(r" {0,3}#{1,6}[ \t]+(.+)", line)
        if atx:
            heading = re.sub(r"[ \t]+#+[ \t]*$", "", atx[1])
        elif previous and re.fullmatch(r" {0,3}(?:=+|-+)[ \t]*", line):
            heading = previous
        else:
            previous = line.strip() if not line.startswith(("    ", "\t")) else ""
            continue
        previous = ""
        heading = INLINE_LINK_RE.sub(lambda m: m[0].split("](", 1)[0][1:], heading)
        heading = re.sub(r"</?[A-Za-z][^>]*>", "", heading)
        heading = re.sub(r"(?<!\w)(_+)(?=\S)(.+?)(?<=\S)\1(?!\w)", r"\2", heading)
        heading = unescape(heading).strip().lower()
        base = "".join(c for c in heading if c in "-_ " or c.isalnum()
                       or unicodedata.category(c).startswith("M")).replace(" ", "-")
        slug, suffix = base, 1
        while slug in slugs:
            slug = f"{base}-{suffix}"
            suffix += 1
        slugs.add(slug)
    return slugs


def _local_link_errors(root: Path, body: str) -> list[str]:
    root = root.resolve()
    markdown = "\n".join(_markdown_lines(body))
    markdown = re.sub(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", "", markdown)
    destinations = {m["angle"] if m["angle"] is not None else m["bare"]
                    for pattern in (INLINE_LINK_RE, LINK_DEFINITION_RE) for m in pattern.finditer(markdown)}
    errors = []
    headings: dict[Path, set[str]] = {}
    own_slugs: set[str] | None = None
    for raw in sorted(destinations):
        href = unescape(re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", raw))
        if not href or href.lower().startswith(("http://", "https://", "mailto:")):
            continue
        path, _, fragment = href.partition("#")
        if not path and fragment:
            if own_slugs is None:
                own_slugs = _heading_slugs(body)
            if unquote(fragment) not in own_slugs:
                errors.append(f"Broken local Markdown anchor in SKILL.md: {raw}")
            continue
        rel = unquote(path.split("?", 1)[0]).replace("\\", "/")
        if not rel:
            continue
        try:
            if rel.startswith("/") or PureWindowsPath(rel).drive:
                errors.append(f"Local link points outside Skill root in SKILL.md: {raw}")
                continue
            target = (root / rel).resolve()
            if not target.is_relative_to(root):
                errors.append(f"Local link points outside Skill root in SKILL.md: {raw}")
            elif not target.is_file():
                errors.append(f"Broken local relative link in SKILL.md: {raw}")
            elif fragment and Path(rel).suffix.lower() == ".md":
                if target not in headings:
                    headings[target] = _heading_slugs(target.read_text(encoding="utf-8"))
                if unquote(fragment) not in headings[target]:
                    errors.append(f"Broken local Markdown anchor in SKILL.md: {raw}")
        except (OSError, RuntimeError, ValueError):
            errors.append(f"Cannot validate local link in SKILL.md: {raw}")
    return errors


def check(root: Path) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    p = root / "SKILL.md"
    if not p.is_file():
        return {"valid": False, "errors": ["SKILL.md missing"], "warnings": []}
    contents = p.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore  # noqa: F401
    except ImportError:
        warnings.append("PyYAML unavailable: limited frontmatter fallback; use official skills-ref to validate full YAML")
    try:
        meta = _header(contents)
    except ValueError as exc:
        return {"valid": False, "errors": [str(exc)], "warnings": []}
    unknown = set(meta) - ALLOWED
    if unknown:
        errors.append(f"Unsupported frontmatter fields: {sorted(unknown)}")
    name = meta.get("name")
    if not isinstance(name, str) or len(name) > 64 or not NAME_RE.fullmatch(name):
        errors.append("name must be lowercase kebab-case (max 64 chars)")
    elif name != root.name:
        errors.append(f"name {name!r} must match directory {root.name!r}")
    desc = meta.get("description")
    if not isinstance(desc, str) or not 1 <= len(desc) <= 1024:
        errors.append("description must be 1..1024 characters")
    else:
        required_signals = ["scientific", "figure", "method", "plot", "editable"]
        if not all(s in desc.lower() for s in required_signals):
            warnings.append("Description may miss key scientific-figure selection cues")
        if "do not use" not in desc.lower():
            warnings.append("Description lacks negative selection boundary")
    compat = meta.get("compatibility")
    if compat is not None and (not isinstance(compat, str) or not 1 <= len(compat) <= 500):
        errors.append("compatibility must be a string 1..500 characters")
    if meta.get("license") is not None and (not isinstance(meta["license"], str) or not meta["license"].strip()):
        errors.append("license must be a nonempty string when present")
    if meta.get("allowed-tools") is not None and not isinstance(meta["allowed-tools"], str):
        errors.append("allowed-tools must be a space-separated string when present")
    if isinstance(desc, str) and len(desc) > 700:
        warnings.append("Discovery description is lengthy; consider narrowing triggers to reduce collisions")
    mm = meta.get("metadata")
    if mm is not None and (not isinstance(mm, dict) or not all(isinstance(k, str) and isinstance(v, str) for k,v in mm.items())):
        errors.append("metadata must be a string-to-string YAML mapping")
    if len(contents.splitlines()) > 500:
        warnings.append("SKILL.md exceeds recommended 500 lines")
    body = contents.split("\n---\n", 1)[1]
    errors.extend(_local_link_errors(root, body))
    # Optional Codex UI metadata is not a portable skill-discovery override.
    agent = root / "agents" / "openai.yaml"
    if agent.is_file():
        ext = None
        try:
            import yaml
            ext = yaml.safe_load(agent.read_text(encoding="utf-8"))
        except ImportError:
            # Restricted fallback for CI installations without PyYAML.
            # Still run the same interface checks; previously the except/else
            # control flow accidentally bypassed them.
            raw = agent.read_text(encoding="utf-8")
            pairs = dict(re.findall(r'(?m)^[ ]{2}(display_name|short_description|default_prompt):\s*"([^"\n]*)"', raw))
            ext = {"interface": pairs}
            match = re.search(r'(?m)^  allow_implicit_invocation: (true|false)$', raw)
            if match:
                ext["policy"] = {"allow_implicit_invocation": match.group(1) == "true"}
        except Exception as exc:
            errors.append(f"agents/openai.yaml could not be parsed: {exc}")
        if ext is not None:
            if not isinstance(ext, dict):
                errors.append("agents/openai.yaml must be a YAML mapping")
            else:
                face = ext.get("interface")
                if not isinstance(face, dict):
                    errors.append("agents/openai.yaml interface must be a mapping")
                else:
                    short = face.get("short_description")
                    if not isinstance(short, str) or not 25 <= len(short) <= 64:
                        errors.append("agents/openai.yaml short_description should be 25..64 characters")
                    if not isinstance(face.get("display_name"), str) or not face["display_name"].strip():
                        errors.append("agents/openai.yaml missing display_name")
                    prompt = face.get("default_prompt")
                    if not isinstance(prompt, str) or "$research-figure" not in prompt:
                        errors.append("agents/openai.yaml default_prompt must explicitly name $research-figure")
                policy = ext.get("policy", {})
                if not isinstance(policy, dict):
                    errors.append("agents/openai.yaml policy must be a mapping")
                elif "allow_implicit_invocation" in policy and type(policy["allow_implicit_invocation"]) is not bool:
                    errors.append("agents/openai.yaml allow_implicit_invocation must be boolean")
    else:
        warnings.append("Optional Codex agents/openai.yaml not provided")
    return {"valid": not errors, "errors": errors, "warnings": warnings,
            "official_validator": "not executed; run skills-ref validate explicitly if available"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Local Agent Skills metadata and reference checker")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    args = parser.parse_args()
    result = check(Path(args.root).expanduser().resolve())
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["valid"] else 2

if __name__ == "__main__":
    raise SystemExit(main())
