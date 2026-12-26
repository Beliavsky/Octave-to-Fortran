"""Tokenizer for the Octave language subset handled by o2f.

The lexer resolves the context-sensitive parts of Octave syntax:

* ``'`` is a transpose operator when it directly follows an operand, and a
  string delimiter otherwise.
* Inside ``[...]`` and ``{...}`` whitespace and newlines separate elements and
  rows, so ``[1 -2]`` has two elements while ``[1 - 2]`` has one.  The lexer
  inserts explicit COMMA and SEMI tokens there.
* Command syntax such as ``format long`` or ``hold on`` becomes a CMD token.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


class OctaveSyntaxError(Exception):
    def __init__(self, msg: str, line: int = 0):
        super().__init__(f"line {line}: {msg}" if line else msg)
        self.line = line


KEYWORDS = {
    "if", "elseif", "else", "end", "endif", "while", "endwhile", "for",
    "endfor", "parfor", "endparfor", "do", "until", "switch", "case", "otherwise", "endswitch",
    "function", "endfunction", "return", "break", "continue", "try", "catch",
    "end_try_catch", "unwind_protect", "unwind_protect_cleanup",
    "end_unwind_protect", "global", "persistent",
}

# Words that are commonly used with command syntax ("format long").
COMMAND_WORDS = {
    "format", "clc", "clear", "close", "hold", "more", "pkg", "warning",
    "figure", "graphics_toolkit", "clearvars", "disp", "echo", "diary",
    "page_screen_output", "page_output_immediately", "grid", "axis",
    "drawnow", "beep", "load", "save",
}

OPERATORS = [
    "...", ".^'", ".**", "**", "==", "~=", "!=", "<=", ">=", "&&", "||", ".*", "./", ".\\",
    ".^", ".'", "++", "--", "+=", "-=", "*=", "/=", "^=",
    "+", "-", "*", "/", "\\", "^", "<", ">", "=", "&", "|", "!", "~",
    "(", ")", "[", "]", "{", "}", ",", ";", ":", ".", "@",
]

NUMBER_RE = re.compile(r"(?:\d+\.?\d*|\.\d+)(?:[eEdD][+-]?\d+)?[ij]?")
IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


@dataclass
class Token:
    kind: str      # NUM, STR, DQSTR, ID, KW, OP, NEWLINE, CMD, EOF
    value: str
    line: int
    space_before: bool = False
    inserted: bool = False

    def __repr__(self) -> str:
        return f"Token({self.kind},{self.value!r},{self.line})"


def _process_dq_escapes(s: str) -> str:
    """Process backslash escapes of a double-quoted Octave string."""
    out = []
    i = 0
    table = {"n": "\n", "t": "\t", "\\": "\\", '"': '"', "'": "'",
             "a": "\a", "r": "\r", "0": "\0", "b": "\b", "f": "\f", "v": "\v"}
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            nxt = s[i + 1]
            if nxt in table:
                out.append(table[nxt])
                i += 2
                continue
        out.append(c)
        i += 1
    return "".join(out)


def _strip_block_comments(src: str) -> str:
    """Remove %{ ... %} and #{ ... #} block comments (keeping line count)."""
    lines = src.split("\n")
    out = []
    depth = 0
    for ln in lines:
        s = ln.strip()
        if s in ("%{", "#{"):
            depth += 1
            out.append("")
            continue
        if depth and s in ("%}", "#}"):
            depth -= 1
            out.append("")
            continue
        out.append("" if depth else ln)
    return "\n".join(out)


_OPERAND_END_KINDS = {"NUM", "STR", "DQSTR", "ID"}


def _ends_operand(tok: Token | None) -> bool:
    if tok is None:
        return False
    if tok.kind in _OPERAND_END_KINDS:
        return True
    if tok.kind == "KW" and tok.value == "end":
        return True
    return tok.kind == "OP" and tok.value in (")", "]", "}", "'", ".'")


def _command_args(src: str, k: int):
    """Arguments of command syntax from src[k:]: words separated by blanks, up to a
    newline, ';', ',' or comment outside quotes; quoted words lose their quotes."""
    n = len(src)
    e = k
    args, cur, quote, depth = [], "", None, 0
    while e < n:
        ch = src[e]
        if quote:
            if ch == quote:
                if e + 1 < n and src[e + 1] == quote:
                    cur += ch
                    e += 2
                    continue
                quote = None
            else:
                cur += ch
            e += 1
            continue
        if ch == "\n" or ch in ";,%#" and depth == 0:
            break
        if ch in "([{":
            depth += 1
        elif ch in ")]}" and depth > 0:
            depth -= 1
        if ch in "'\"" and not cur:
            quote = ch
        elif ch in " \t":
            if cur:
                args.append(cur)
            cur = ""
        else:
            cur += ch
        e += 1
    if cur:
        args.append(cur)
    return e, args


def _variable_names(src: str) -> set:
    """Names assigned or declared in the source: these never start a command."""
    names = set(re.findall(r"\b([A-Za-z]\w*)\s*(?:\([^()=]*\)|\{[^{}=]*\})?\s*=(?!=)", src))
    for m in re.finditer(r"\[([^\]\n]*)\]\s*=(?!=)", src):
        names.update(re.findall(r"[A-Za-z]\w*", m.group(1)))
    for m in re.finditer(r"^\s*function\b([^\n]*)", src, re.M):
        names.update(re.findall(r"[A-Za-z]\w*", m.group(1)))
    for m in re.finditer(r"^\s*(?:global|persistent)\b([^\n;]*)", src, re.M):
        names.update(re.findall(r"[A-Za-z]\w*", m.group(1)))
    names.update(re.findall(r"\bfor\s+\(?\s*([A-Za-z]\w*)\s*=", src))
    return names


def tokenize(src: str) -> list[Token]:
    src = _strip_block_comments(src.replace("\r\n", "\n").replace("\r", "\n"))
    toks: list[Token] = []
    brackets: list[str] = []   # stack of '(', '[', '{'
    i = 0
    n = len(src)
    line = 1
    at_stmt_start = True
    _space_flag = [False]
    anon_params_end = [None]     # the ")" ending an anonymous function's parameters
    variables = _variable_names(src)

    def prev() -> Token | None:
        return toks[-1] if toks else None

    def in_matrix() -> bool:
        return bool(brackets) and brackets[-1] in "[{"

    while i < n:
        c = src[i]
        # ---------------- whitespace
        if c in " \t":
            j = i
            while j < n and src[j] in " \t":
                j += 1
            if in_matrix():
                # decide whether whitespace separates two elements
                p = prev()
                rest = src[j:j + 3]
                if _ends_operand(p) and p is not anon_params_end[0] and j < n \
                        and src[j] not in ",;]}\n%#":
                    nxt = src[j]
                    sep = False
                    if nxt in "+-":
                        # [a -b] -> two elements; [a - b] or [a -= b] -> one
                        after = src[j + 1] if j + 1 < n else " "
                        sep = after not in " \t=" and not (nxt == after)
                    elif nxt == "'" or nxt == '"':
                        sep = True
                    elif nxt in "([{@" or nxt.isalnum() or nxt == "_":
                        sep = True
                    elif nxt == "." and j + 1 < n and src[j + 1].isdigit():
                        sep = True
                    elif nxt in "~!" and not rest.startswith(nxt + "="):
                        sep = True
                    if sep:
                        toks.append(Token("OP", ",", line, True, True))
            i = j
            _space_flag[0] = True
            continue
        # ---------------- continuation
        if src.startswith("...", i):
            j = src.find("\n", i)
            if j < 0:
                j = n
            i = j + 1
            line += 1
            _space_flag[0] = True
            continue
        # ---------------- comments
        if c in "%#":
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        # ---------------- newline
        if c == "\n":
            line += 1
            i += 1
            if in_matrix():
                p = prev()
                if p is not None and p.kind == "OP" and p.value == ",":
                    p.value = ";"           # [a, <newline> b]: the newline ends the row
                elif p is not None and not (p.kind == "OP" and p.value in (";", ",", "[", "{")):
                    toks.append(Token("OP", ";", line - 1, True, True))
                _space_flag[0] = True
                continue
            if brackets:  # newline inside parentheses: ignore
                _space_flag[0] = True
                continue
            toks.append(Token("NEWLINE", "\n", line - 1))
            at_stmt_start = True
            _space_flag[0] = False
            continue
        sb = _space_flag[0]
        _space_flag[0] = False
        p = prev()
        # ---------------- strings / transpose
        if c == "'":
            if _ends_operand(p) and not (sb and in_matrix()):
                toks.append(Token("OP", "'", line, sb))
                i += 1
                continue
            j = i + 1
            buf = []
            while True:
                if j >= n or src[j] == "\n":
                    raise OctaveSyntaxError("unterminated string", line)
                if src[j] == "'":
                    if j + 1 < n and src[j + 1] == "'":
                        buf.append("'")
                        j += 2
                        continue
                    break
                buf.append(src[j])
                j += 1
            toks.append(Token("STR", "".join(buf), line, sb))
            i = j + 1
            at_stmt_start = False
            continue
        if c == '"':
            j = i + 1
            buf = []
            while True:
                if j >= n or src[j] == "\n":
                    raise OctaveSyntaxError("unterminated string", line)
                if src[j] == "\\" and j + 1 < n:
                    buf.append(src[j:j + 2])
                    j += 2
                    continue
                if src[j] == '"':
                    if j + 1 < n and src[j + 1] == '"':
                        buf.append('"')
                        j += 2
                        continue
                    break
                buf.append(src[j])
                j += 1
            toks.append(Token("STR", _process_dq_escapes("".join(buf)), line, sb))
            i = j + 1
            at_stmt_start = False
            continue
        # ---------------- numbers
        if c.isdigit() or (c == "." and i + 1 < n and src[i + 1].isdigit()):
            m = NUMBER_RE.match(src, i)
            assert m
            text = m.group(0)
            # do not swallow the '.' of an element-wise operator: 1./x
            if text.endswith(".") and i + len(text) < n and src[i + len(text)] in "*/\\^'":
                text = text[:-1]
            # 3i, 2.5j, 1e3i: imaginary literals (kept in the token text)
            if text[-1] in "ij" and i + len(text) < n and (src[i + len(text)].isalnum()
                                                          or src[i + len(text)] == "_"):
                raise OctaveSyntaxError(f"invalid number {src[i:i + len(text) + 1]!r}", line)
            toks.append(Token("NUM", text, line, sb))
            i += len(text)
            at_stmt_start = False
            continue
        # ---------------- identifiers and keywords
        if c.isalpha() or c == "_":
            m = IDENT_RE.match(src, i)
            assert m
            word = m.group(0)
            j = i + len(word)
            if at_stmt_start and not brackets and word not in KEYWORDS \
                    and word not in COMMAND_WORDS and word not in variables:
                # command syntax for any function: 'hold on', 'shading interp'
                k = j
                while k < n and src[k] in " \t":
                    k += 1
                rest = src[k:]
                if k > j and k < n and (src[k].isalnum() or src[k] in "./_'\"" or (
                        src[k] == "-" and k + 1 < n and src[k + 1].isalpha())) \
                        and not re.match(r"=(?!=)|\(|[+\-*/^<>=~|&.]+\s|'\s*[,;\n]?\s*$", rest) \
                        and not re.match(r"[A-Za-z_]\w*\s*=(?!=)", rest):
                    e, args = _command_args(src, k)
                    toks.append(Token("CMD", "\0".join([word] + args), line, sb))
                    i = e
                    at_stmt_start = False
                    continue
            if at_stmt_start and not brackets and word in COMMAND_WORDS:
                k = j
                while k < n and src[k] in " \t":
                    k += 1
                is_cmd = False
                if k >= n or src[k] in "\n;,%#":
                    is_cmd = word not in ("disp", "warning")
                elif k > j and (src[k].isalpha() or src[k] in "-'"):
                    # 'format long' but not 'disp (x)' or 'axis = 3'
                    rest = src[k:]
                    if not re.match(r"[=(]|[+\-*/^]\s", rest):
                        is_cmd = True
                if is_cmd:
                    e, args = _command_args(src, k)
                    toks.append(Token("CMD", "\0".join([word] + args), line, sb))
                    i = e
                    at_stmt_start = False
                    continue
            if word in KEYWORDS and not (p is not None and p.kind == "OP" and p.value == "."):
                toks.append(Token("KW", word, line, sb))
            else:
                toks.append(Token("ID", word, line, sb))
            i = j
            at_stmt_start = word in ("else", "do", "try", "otherwise") or False
            continue
        # ---------------- operators
        for op in OPERATORS:
            if src.startswith(op, i):
                break
        else:
            raise OctaveSyntaxError(f"unexpected character {c!r}", line)
        if op == ".^'":
            op = ".^"
        width = 0
        if op == ".**":
            op, width = ".^", 3
        elif op == "**":
            op, width = "^", 2
        if op in ("++", "--"):
            # only treat as increment when it really is x++ / x-- at stmt end
            rest = src[i + 2:].lstrip(" \t")
            if not (_ends_operand(p) and (rest == "" or rest[0] in ";\n,%#")):
                op = op[0]
        i += width or len(op)
        closes_params = False
        if op in "([{":
            # "A": the parameter list of an anonymous function
            brackets.append("A" if op == "(" and p is not None and p.kind == "OP"
                            and p.value == "@" else op)
        elif op in ")]}":
            if brackets:
                closes_params = brackets.pop() == "A"
            # remove a trailing separator inserted before the closing bracket
            if op in "]}" and toks and toks[-1].kind == "OP" and toks[-1].value in (",", ";") \
                    and toks[-1].inserted:
                toks.pop()
        toks.append(Token("OP", op, line, sb))
        if closes_params:
            anon_params_end[0] = toks[-1]
        if op in (";", ","):
            at_stmt_start = not brackets
        else:
            at_stmt_start = False
    toks.append(Token("NEWLINE", "\n", line))
    toks.append(Token("EOF", "", line))
    return toks
