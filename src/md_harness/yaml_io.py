"""Zero-dependency YAML emitter & loader (delegates to PyYAML when installed).

Supports the full subset of YAML used across md_harness suite definitions,
rubric specifications, and exported eval bundles:
- mappings (block and inline `{}`)
- sequences (block `- item`, list-of-dicts, inline `[]`)
- literal block scalars (`|` and `|-`) and folded block scalars (`>` and `>-`)
- double-quoted JSON-compatible strings, single-quoted strings, plain scalars
- booleans, null, ints, floats, and `#` comments
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

try:
    import yaml as _pyyaml  # type: ignore
except ImportError:  # pragma: no cover - exercised when PyYAML is absent
    _pyyaml = None

BOOLISH = {"on", "off", "yes", "no", "y", "n", "true", "false", "null", "~"}


def dump_yaml(obj: Any, indent: int = 0) -> str:
    """Emit deterministic, readable YAML using stdlib only."""
    pad = "  " * indent
    if isinstance(obj, dict):
        if not obj:
            return "{}"
        lines: list[str] = []
        for k, v in obj.items():
            ks = str(k)
            key_txt = (
                ks
                if re.fullmatch(r"[A-Za-z_][\w.-]*", ks) and ks.lower() not in BOOLISH
                else json.dumps(ks, ensure_ascii=False)
            )
            if not isinstance(v, (dict, list)) or not v:
                lines.append(f"{pad}{key_txt}: {dump_yaml(v, indent)}")
            else:
                lines.append(f"{pad}{key_txt}:\n{dump_yaml(v, indent + 1)}")
        return "\n".join(lines)
    if isinstance(obj, list):
        if not obj:
            return "[]"
        lines = []
        for v in obj:
            if not isinstance(v, (dict, list)) or not v:
                lines.append(f"{pad}- {dump_yaml(v, indent)}")
            else:
                lines.append(f"{pad}-\n{dump_yaml(v, indent + 1)}")
        return "\n".join(lines)
    if obj is None:
        return "null"
    if isinstance(obj, bool):
        return "true" if obj else "false"
    if isinstance(obj, (int, float)):
        return str(obj)
    text = str(obj)
    if "\n" in text:
        ind_c, body = ("|", text[:-1]) if text.endswith("\n") and not text.endswith("\n\n") else ("|-", text)
        if body.startswith(" ") or text.endswith("\n\n"):
            return json.dumps(text, ensure_ascii=False)
        body_lines = "\n".join(("  " * (indent + 1) + ln) if ln else "" for ln in body.split("\n"))
        return f"{ind_c}\n{body_lines}"
    return json.dumps(text, ensure_ascii=False)


def _unquoted(text: str) -> Iterator[tuple[int, str]]:
    """Yield syntax outside quoted scalars, leaving apostrophes in plain words alone."""
    quote = ""
    scalar_start = True
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if (quote == '"' and ch == "\\") or (quote == "'" and text.startswith("''", i)):
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif scalar_start and ch in ("'", '"'):
            quote = ch
            scalar_start = False
        else:
            yield i, ch
            if not ch.isspace():
                scalar_start = ch in ":,[{" or (scalar_start and ch == "-")
        i += 1


def _strip_comment(line: str) -> str:
    for i, ch in _unquoted(line):
        if ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i].rstrip()
    return line.rstrip()


def _parse_scalar(raw: str) -> Any:
    s = raw.strip()
    if not s or s in ("null", "Null", "NULL", "~"):
        return None
    if s in ("true", "True", "TRUE"):
        return True
    if s in ("false", "False", "FALSE"):
        return False
    if s == "{}":
        return {}
    if s == "[]":
        return []
    if s.startswith('"') and s.endswith('"'):
        return json.loads(s)
    if s.startswith("'") and s.endswith("'") and len(s) >= 2:
        return s[1:-1].replace("''", "'")
    if (s.startswith("[") and s.endswith("]")) or (s.startswith("{") and s.endswith("}")):
        try:
            return json.loads(s)
        except json.JSONDecodeError:
            if s.startswith("[") and s.endswith("]"):
                inner = s[1:-1].strip()
                if not inner:
                    return []
                return [_parse_scalar(part) for part in _split_flow(inner)]
            if s.startswith("{") and s.endswith("}"):
                inner = s[1:-1].strip()
                if not inner:
                    return {}
                out: dict[str, Any] = {}
                for part in _split_flow(inner):
                    k, v = _split_kv(part)
                    out[str(_parse_scalar(k))] = _parse_scalar(v)
                return out
    if re.fullmatch(r"-?(?:0|[1-9]\d*)", s):
        return int(s)
    if re.fullmatch(r"-?(?:0|[1-9]\d*)\.\d+(?:[eE][+-]?\d+)?", s):
        return float(s)
    return s


def _split_flow(text: str) -> list[str]:
    parts: list[str] = []
    start = depth = 0
    for i, ch in _unquoted(text):
        if ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(text[start:i].strip())
            start = i + 1
    if start < len(text):
        parts.append(text[start:].strip())
    return parts


def _split_kv(text: str) -> tuple[str, str]:
    for i, ch in _unquoted(text):
        if ch == ":" and (i + 1 == len(text) or text[i + 1].isspace()):
            return text[:i].strip(), text[i + 1:].strip()
    raise ValueError(f"Expected key: value in YAML line: {text!r}")


def _is_kv(text: str) -> bool:
    if text.startswith(("{", "[")):
        return False
    try:
        _split_kv(text)
        return True
    except ValueError:
        return False


class _Parser:
    def __init__(self, text: str):
        self.raw_lines: list[str] = []
        started = ended = False
        for line in text.splitlines():
            marker = _strip_comment(line) if line.startswith(("---", "...")) else None
            if marker == "---":
                if started or ended:
                    raise ValueError("Expected a single YAML document")
                started = True
            elif marker == "...":
                ended = True
            elif ended:
                if line.strip() and not line.lstrip().startswith("#"):
                    raise ValueError("Unexpected content after YAML document end")
            else:
                if line.strip() and not line.lstrip().startswith("#"):
                    started = True
                self.raw_lines.append(line)
        self.n = len(self.raw_lines)
        self.pos = 0

    def _skip_blank_and_comments(self) -> None:
        while self.pos < self.n:
            stripped = _strip_comment(self.raw_lines[self.pos])
            if stripped.strip():
                break
            self.pos += 1

    def _indent(self, idx: int) -> int:
        ln = self.raw_lines[idx]
        return len(ln) - len(ln.lstrip(" "))

    def _parse_block_scalar(self, style: str, parent_indent: int) -> str:
        lines: list[str] = []
        block_indent: int | None = None
        while self.pos < self.n:
            raw = self.raw_lines[self.pos]
            if not raw.strip():
                lines.append("")
                self.pos += 1
                continue
            ind = len(raw) - len(raw.lstrip(" "))
            if block_indent is None:
                if ind <= parent_indent:
                    break
                block_indent = ind
            if ind < block_indent:
                break
            lines.append(raw[block_indent:])
            self.pos += 1
        # Strip trailing empty lines for |- / >- and keep single trailing newline for | / >
        trailing_empties = 0
        while lines and lines[-1] == "":
            lines.pop()
            trailing_empties += 1
        if style.startswith(">"):
            out_parts: list[str] = []
            for ln in lines:
                if ln == "":
                    out_parts.append("\n")
                elif out_parts and not out_parts[-1].endswith("\n"):
                    out_parts.append(" " + ln)
                else:
                    out_parts.append(ln)
            result = "".join(out_parts)
        else:
            result = "\n".join(lines)
        if style.endswith("-"):
            return result
        if style.endswith("+"):
            return result + ("\n" * (trailing_empties + 1))
        return result + "\n"

    def parse_node(self, min_indent: int) -> Any:
        self._skip_blank_and_comments()
        if self.pos >= self.n:
            return None
        ind = self._indent(self.pos)
        if ind < min_indent:
            return None
        content = _strip_comment(self.raw_lines[self.pos]).lstrip(" ")
        if content == "-" or content.startswith("- "):
            return self._parse_seq(ind)
        if _is_kv(content):
            return self._parse_map(ind)
        self.pos += 1
        return _parse_scalar(content)

    def _parse_seq(self, seq_indent: int) -> list[Any]:
        items: list[Any] = []
        while self.pos < self.n:
            self._skip_blank_and_comments()
            if self.pos >= self.n:
                break
            ind = self._indent(self.pos)
            if ind < seq_indent:
                break
            if ind > seq_indent:
                raise ValueError(f"Unexpected indentation at line {self.pos + 1}: {self.raw_lines[self.pos]!r}")
            content = _strip_comment(self.raw_lines[self.pos]).lstrip(" ")
            if not (content == "-" or content.startswith("- ")):
                break
            rest = content[1:].strip()
            self.pos += 1
            if not rest:
                items.append(self.parse_node(seq_indent + 1))
            elif rest in ("|", "|-", "|+", ">", ">-", ">+"):
                items.append(self._parse_block_scalar(rest, seq_indent))
            elif _is_kv(rest):
                # Inline first key of a dict item inside a list: `- key: val`
                item_indent = seq_indent + 2
                k_raw, v_raw = _split_kv(rest)
                key = str(_parse_scalar(k_raw))
                entry: dict[str, Any] = {}
                if not v_raw:
                    self._skip_blank_and_comments()
                    same_level_list = (self.pos < self.n and self._indent(self.pos) == item_indent
                                       and re.match(r"^-(?:\s|$)", self.raw_lines[self.pos].lstrip()))
                    entry[key] = self.parse_node(item_indent if same_level_list else item_indent + 1)
                elif v_raw in ("|", "|-", "|+", ">", ">-", ">+"):
                    entry[key] = self._parse_block_scalar(v_raw, item_indent)
                else:
                    entry[key] = _parse_scalar(v_raw)
                # Read remaining keys of this dict at item_indent
                self._skip_blank_and_comments()
                if self.pos < self.n and self._indent(self.pos) >= item_indent:
                    extra = self._parse_map(self._indent(self.pos))
                    entry.update(extra)
                items.append(entry)
            else:
                items.append(_parse_scalar(rest))
        return items

    def _parse_map(self, map_indent: int) -> dict[str, Any]:
        out: dict[str, Any] = {}
        while self.pos < self.n:
            self._skip_blank_and_comments()
            if self.pos >= self.n:
                break
            ind = self._indent(self.pos)
            if ind < map_indent:
                break
            if ind > map_indent:
                raise ValueError(f"Unexpected indentation at line {self.pos + 1}: {self.raw_lines[self.pos]!r}")
            content = _strip_comment(self.raw_lines[self.pos]).lstrip(" ")
            if content == "-" or content.startswith("- "):
                break
            k_raw, v_raw = _split_kv(content)
            key = str(_parse_scalar(k_raw))
            self.pos += 1
            if not v_raw:
                self._skip_blank_and_comments()
                if self.pos < self.n and self._indent(self.pos) > map_indent:
                    out[key] = self.parse_node(map_indent + 1)
                elif self.pos < self.n and self._indent(self.pos) == map_indent:
                    nxt = _strip_comment(self.raw_lines[self.pos]).lstrip(" ")
                    if nxt == "-" or nxt.startswith("- "):
                        out[key] = self._parse_seq(map_indent)
                    else:
                        out[key] = None
                else:
                    out[key] = None
            elif v_raw in ("|", "|-", "|+", ">", ">-", ">+"):
                out[key] = self._parse_block_scalar(v_raw, map_indent)
            else:
                out[key] = _parse_scalar(v_raw)
        return out


def load_yaml(text: str) -> Any:
    """Parse YAML text (uses PyYAML safe_load when available, pure-Python parser otherwise)."""
    if _pyyaml is not None:
        return _pyyaml.safe_load(text)
    stripped = text.strip()
    if not stripped:
        return None
    if stripped[0] in "{[":
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            pass
    return _Parser(text).parse_node(0)


def load_yaml_file(path: str | Path) -> Any:
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".json":
        return json.loads(text)
    return load_yaml(text)


def dump_yaml_file(path: str | Path, obj: Any, header_comment: str | None = None) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    body = dump_yaml(obj) + "\n"
    if header_comment:
        prefix = "\n".join(f"# {ln}" if ln else "#" for ln in header_comment.splitlines()) + "\n"
        body = prefix + body
    p.write_text(body, encoding="utf-8")
