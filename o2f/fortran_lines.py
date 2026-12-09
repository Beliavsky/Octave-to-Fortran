"""Post-processing of generated Fortran: free-form line continuation."""

from __future__ import annotations

MAX_LEN = 100


def _break_points(line: str):
    """Positions (outside character literals) after which a line may be broken."""
    q = None
    pts = []
    for i, ch in enumerate(line):
        if q:
            if ch == q:
                q = None
            continue
        if ch in "\"'":
            q = ch
            continue
        if ch == "!":
            break
        if ch in ", " and i > 0:
            pts.append(i + 1)
    return pts


def _in_string(line: str, pos: int):
    q = None
    for ch in line[:pos]:
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
    return q


def wrap_line(line: str, max_len: int = MAX_LEN) -> list[str]:
    if len(line) <= max_len or line.lstrip().startswith("!"):
        return [line]
    indent = len(line) - len(line.lstrip())
    cont_indent = " " * (indent + 6)
    out = []
    cur = line
    first = True
    while len(cur) > max_len:
        lead = len(cur) - len(cur.lstrip())
        pts = [p for p in _break_points(cur) if lead + 10 < p <= max_len - 2]
        if pts:
            p = pts[-1]
            out.append(cur[:p].rstrip() + " &")
            cur = cont_indent + cur[p:].lstrip()
        else:
            p = max_len - 2
            q = _in_string(cur, p)
            if q:
                # continue inside a character literal
                out.append(cur[:p] + "&")
                cur = cont_indent + "&" + cur[p:]
            else:
                pts = [p for p in _break_points(cur) if p > lead + 10]
                if not pts:
                    break
                p = pts[0]
                out.append(cur[:p].rstrip() + " &")
                cur = cont_indent + cur[p:].lstrip()
        first = False
    out.append(cur)
    return out


def wrap_source(src: str, max_len: int = MAX_LEN) -> str:
    lines = []
    for ln in src.split("\n"):
        lines.extend(wrap_line(ln, max_len))
    return "\n".join(lines)
