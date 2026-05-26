"""Minimal YAML frontmatter parser / serializer.

Stdlib-only. Handles the shallow `key: value` forms observed in Claude and
Cursor plugin artifacts:

- scalars: strings (quoted or bare), ints, floats, bools (true/false/yes/no), null
- inline lists:  ``key: [a, "b c", 1]``
- inline maps:   ``key: {sub: 1, other: "x"}``
- block lists:
    key:
      - a
      - b
- block maps (one level deep):
    key:
      sub: value
      other: thing

If a real PyYAML is available, it is preferred for full fidelity. The
fallback is intentionally conservative — it raises on anything it does not
understand so callers can decide whether to bail or warn.
"""

from __future__ import annotations

import io
import re
from typing import Any, Dict, List, Tuple

try:
    import yaml as _yaml  # type: ignore
    _HAS_PYYAML = True
except Exception:  # pragma: no cover - optional dependency
    _HAS_PYYAML = False


FENCE = "---"


def split(text: str) -> Tuple[Dict[str, Any], str]:
    """Split a markdown document into (frontmatter dict, body string).

    Returns ({}, text) when no frontmatter fence is present.
    """
    if not text.startswith(FENCE):
        return {}, text
    # Find closing fence on its own line.
    lines = text.splitlines(keepends=False)
    if not lines or lines[0].strip() != FENCE:
        return {}, text
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == FENCE:
            end = i
            break
    if end is None:
        return {}, text
    fm_text = "\n".join(lines[1:end])
    body_lines = lines[end + 1:]
    # Preserve trailing newline behavior of source.
    body = "\n".join(body_lines)
    if text.endswith("\n") and not body.endswith("\n"):
        body += "\n"
    return _parse(fm_text), body


def join(frontmatter: Dict[str, Any], body: str) -> str:
    """Re-assemble a markdown document with frontmatter on top."""
    if not frontmatter:
        return body
    rendered = _dump(frontmatter)
    if not body.startswith("\n"):
        sep = "\n"
    else:
        sep = ""
    return f"{FENCE}\n{rendered}{FENCE}{sep}{body}"


# --------------------------- parsing ---------------------------

def _parse(text: str) -> Dict[str, Any]:
    if _HAS_PYYAML:
        try:
            data = _yaml.safe_load(text) or {}
            if not isinstance(data, dict):
                raise ValueError("frontmatter root must be a mapping")
            return data
        except Exception as e:
            raise ValueError(f"yaml parse error: {e}") from e
    return _parse_fallback(text)


def _parse_fallback(text: str) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    raw_lines = text.splitlines()
    # Strip trailing empty lines but keep comments handling per line.
    i = 0
    n = len(raw_lines)
    while i < n:
        line = raw_lines[i]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if line[:1] in (" ", "\t"):
            raise ValueError(f"unexpected indentation at line {i + 1}: {line!r}")
        if ":" not in line:
            raise ValueError(f"missing ':' in frontmatter line {i + 1}: {line!r}")
        key, _, rest = line.partition(":")
        key = key.strip()
        rest = rest.strip()
        # Strip trailing inline comment (only if not inside quotes/brackets).
        rest = _strip_trailing_comment(rest)
        if rest == "":
            # Possible block list/map below.
            block, consumed = _consume_block(raw_lines, i + 1)
            if block is None:
                result[key] = ""
                i += 1
            else:
                result[key] = block
                i = consumed
            continue
        result[key] = _parse_scalar_or_inline(rest)
        i += 1
    return result


_COMMENT_RE = re.compile(r"\s+#")


def _strip_trailing_comment(s: str) -> str:
    # Naively respect quotes and brackets so we do not nuke `#` inside strings.
    depth_bracket = 0
    depth_brace = 0
    in_squote = False
    in_dquote = False
    for i, ch in enumerate(s):
        if in_squote:
            if ch == "'":
                in_squote = False
            continue
        if in_dquote:
            if ch == "\\":
                continue
            if ch == '"':
                in_dquote = False
            continue
        if ch == "'":
            in_squote = True
            continue
        if ch == '"':
            in_dquote = True
            continue
        if ch == "[":
            depth_bracket += 1
        elif ch == "]":
            depth_bracket = max(0, depth_bracket - 1)
        elif ch == "{":
            depth_brace += 1
        elif ch == "}":
            depth_brace = max(0, depth_brace - 1)
        elif ch == "#" and depth_bracket == 0 and depth_brace == 0:
            # Only treat as comment if preceded by whitespace or at column 0
            # (already handled by caller for column 0 case).
            if i == 0 or s[i - 1] in " \t":
                return s[:i].rstrip()
    return s


def _consume_block(lines: List[str], start: int) -> Tuple[Any, int]:
    """Consume an indented block starting at `start`. Return (value, next_index).

    If the next non-empty line is not indented, returns (None, start) — caller
    treats the parent value as empty string.
    """
    j = start
    n = len(lines)
    # skip blank / comment lines
    while j < n and (not lines[j].strip() or lines[j].lstrip().startswith("#")):
        j += 1
    if j >= n:
        return None, j
    if not lines[j].startswith((" ", "\t")):
        return None, start

    indent = len(lines[j]) - len(lines[j].lstrip(" \t"))
    # Determine block kind: list (starts with `-`) or map.
    first = lines[j].strip()
    if first.startswith("- "):
        out_list: List[Any] = []
        while j < n:
            line = lines[j]
            if not line.strip():
                j += 1
                continue
            current_indent = len(line) - len(line.lstrip(" \t"))
            if current_indent < indent:
                break
            if current_indent > indent:
                raise ValueError(f"unexpected nested indent in block list at line {j + 1}")
            content = line.strip()
            if not content.startswith("-"):
                break
            value = content[1:].strip()
            value = _strip_trailing_comment(value)
            out_list.append(_parse_scalar_or_inline(value))
            j += 1
        return out_list, j
    # block map
    out_map: Dict[str, Any] = {}
    while j < n:
        line = lines[j]
        if not line.strip():
            j += 1
            continue
        current_indent = len(line) - len(line.lstrip(" \t"))
        if current_indent < indent:
            break
        if current_indent > indent:
            raise ValueError(f"unsupported deep nesting in block map at line {j + 1}")
        content = line.strip()
        if ":" not in content:
            raise ValueError(f"missing ':' in block map line {j + 1}")
        k, _, v = content.partition(":")
        k = k.strip()
        v = _strip_trailing_comment(v.strip())
        if v == "":
            # Nested block — only one level supported for fallback.
            nested, j2 = _consume_block(lines, j + 1)
            out_map[k] = nested if nested is not None else ""
            j = j2
            continue
        out_map[k] = _parse_scalar_or_inline(v)
        j += 1
    return out_map, j


def _parse_scalar_or_inline(s: str) -> Any:
    s = s.strip()
    if not s:
        return ""
    # Inline list
    if s.startswith("["):
        if not s.endswith("]"):
            raise ValueError(f"unterminated inline list: {s!r}")
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar_or_inline(item) for item in _split_top_level(inner)]
    if s.startswith("{"):
        if not s.endswith("}"):
            raise ValueError(f"unterminated inline map: {s!r}")
        inner = s[1:-1].strip()
        if not inner:
            return {}
        out: Dict[str, Any] = {}
        for piece in _split_top_level(inner):
            if ":" not in piece:
                raise ValueError(f"missing ':' in inline map entry {piece!r}")
            k, _, v = piece.partition(":")
            out[k.strip()] = _parse_scalar_or_inline(v.strip())
        return out
    # Quoted string
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return _unquote(s)
    low = s.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if low in ("null", "~", ""):
        return None
    # Number?
    try:
        if "." in s or "e" in low:
            return float(s)
        return int(s)
    except ValueError:
        pass
    return s  # bare string


def _split_top_level(s: str) -> List[str]:
    """Split a comma-separated string while respecting nested brackets/quotes."""
    out: List[str] = []
    buf: List[str] = []
    depth_b = 0
    depth_m = 0
    in_sq = False
    in_dq = False
    for ch in s:
        if in_sq:
            buf.append(ch)
            if ch == "'":
                in_sq = False
            continue
        if in_dq:
            buf.append(ch)
            if ch == '"' and (len(buf) < 2 or buf[-2] != "\\"):
                in_dq = False
            continue
        if ch == "'":
            in_sq = True
            buf.append(ch)
            continue
        if ch == '"':
            in_dq = True
            buf.append(ch)
            continue
        if ch == "[":
            depth_b += 1
        elif ch == "]":
            depth_b -= 1
        elif ch == "{":
            depth_m += 1
        elif ch == "}":
            depth_m -= 1
        if ch == "," and depth_b == 0 and depth_m == 0:
            out.append("".join(buf).strip())
            buf = []
            continue
        buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        out.append(tail)
    return out


def _unquote(s: str) -> str:
    if s.startswith('"'):
        body = s[1:-1]
        return bytes(body, "utf-8").decode("unicode_escape")
    return s[1:-1]


# --------------------------- serializing ---------------------------

def _dump(data: Dict[str, Any]) -> str:
    if _HAS_PYYAML:
        return _yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    return _dump_fallback(data)


def _dump_fallback(data: Dict[str, Any]) -> str:
    buf = io.StringIO()
    for k, v in data.items():
        buf.write(f"{k}: {_dump_value(v)}\n")
    return buf.getvalue()


def _dump_value(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        return "[" + ", ".join(_dump_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {_dump_value(val)}" for k, val in v.items()) + "}"
    s = str(v)
    if _needs_quoting(s):
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return s


def _needs_quoting(s: str) -> bool:
    if s == "":
        return True
    if s.lower() in ("true", "false", "yes", "no", "null", "~"):
        return True
    if s[0] in "[]{}'\"!&*%@`,>|#-?:":
        return True
    if any(c in s for c in ":#\n"):
        return True
    # numbers
    try:
        float(s)
        return True
    except ValueError:
        return False
