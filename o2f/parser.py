"""Recursive-descent parser for the Octave subset.

Operator precedence, lowest to highest (as documented for Octave)::

    ||  &&  |  &  comparison  :  + -  * / \\ .* ./ .\\  unary + - !  ^ .^  postfix ' .'
"""

from __future__ import annotations

from . import ast as A
from .lexer import OctaveSyntaxError, Token, tokenize

END_WORDS = {"end", "endif", "endwhile", "endfor", "endparfor", "endfunction", "endswitch",
             "end_try_catch", "end_unwind_protect"}

COMPARISON = {"==", "~=", "!=", "<", "<=", ">", ">="}


_ANON_IDS = 0


class Parser:
    def __init__(self, tokens: list[Token]):
        self.toks = tokens
        self.pos = 0
        self.index_depth = 0      # >0 while parsing index arguments ('end' allowed)
        self.end_ok = 0           # >0 inside index arguments, also within [...] there
        self.matrix_depth = 0
        self.anon_counter = 0

    # ------------------------------------------------------------ helpers
    @property
    def tok(self) -> Token:
        return self.toks[self.pos]

    def peek(self, k: int = 1) -> Token:
        return self.toks[min(self.pos + k, len(self.toks) - 1)]

    def advance(self) -> Token:
        t = self.toks[self.pos]
        self.pos += 1
        return t

    def is_op(self, *vals: str) -> bool:
        return self.tok.kind == "OP" and self.tok.value in vals

    def is_kw(self, *vals: str) -> bool:
        return self.tok.kind == "KW" and self.tok.value in vals

    def expect_op(self, val: str) -> Token:
        if not self.is_op(val):
            self.error(f"expected '{val}' but found {self.tok.value!r}")
        return self.advance()

    def error(self, msg: str):
        raise OctaveSyntaxError(msg, self.tok.line)

    def skip_newlines(self):
        while self.tok.kind == "NEWLINE" or self.is_op(";", ","):
            self.advance()

    # ------------------------------------------------------------ program
    def parse_program(self) -> A.Program:
        body: list = []
        functions: dict = {}
        self.skip_newlines()
        while self.tok.kind != "EOF":
            if self.is_kw("end", "endfunction") and functions:
                # the end of a function whose nested functions came before it
                self.advance()
                self.skip_newlines()
                continue
            if self.is_kw("function"):
                f = self.parse_function()
                functions[f.name] = f
            else:
                start = self.pos
                body.extend(self.parse_statement_list(stop_at_function=True))
                if self.pos == start:
                    self.error(f"unexpected {self.tok.value!r}")
            self.skip_newlines()
        return A.Program(body=body, functions=functions)

    def parse_function(self) -> A.Function:
        line = self.advance().line            # 'function'
        outputs: list[str] = []
        # forms: function name | function r = name(...) | function [a,b] = name(...)
        if self.is_op("["):
            self.advance()
            while not self.is_op("]"):
                if self.tok.kind == "ID":
                    outputs.append(self.advance().value)
                elif self.is_op(","):
                    self.advance()
                else:
                    self.error("bad output list in function definition")
            self.advance()
            self.expect_op("=")
            name = self.expect_id()
        else:
            name = self.expect_id()
            if self.is_op("="):
                self.advance()
                outputs = [name]
                name = self.expect_id()
        # dotted names (e.g. class methods) are not supported; allow name only
        params: list[str] = []
        if self.is_op("("):
            self.advance()
            while not self.is_op(")"):
                if self.tok.kind == "ID":
                    params.append(self.advance().value)
                elif self.is_op("~"):
                    self.advance()
                    params.append("~")
                elif self.is_op(","):
                    self.advance()
                else:
                    self.error("bad parameter list in function definition")
            self.advance()
        body = self.parse_statement_list(stop_at_function=True)
        if self.is_kw("end", "endfunction"):
            self.advance()
        return A.Function(name=name, params=params, outputs=outputs, body=body, line=line)

    def expect_id(self) -> str:
        if self.tok.kind != "ID":
            self.error(f"expected identifier, found {self.tok.value!r}")
        return self.advance().value

    # ------------------------------------------------------------ statements
    def parse_statement_list(self, stop_at_function: bool = False, terminators=()) -> list:
        stmts: list = []
        while True:
            self.skip_newlines()
            t = self.tok
            if t.kind == "EOF":
                break
            if t.kind == "KW" and (t.value in END_WORDS or t.value in terminators):
                break
            if t.kind == "KW" and t.value == "function":
                if stop_at_function:
                    break
                self.error("nested function definitions are not supported")
            st = self.parse_statement()
            if st is not None:
                stmts.append(st)
        return stmts

    def end_block(self):
        if not self.is_kw(*END_WORDS):
            self.error(f"expected 'end', found {self.tok.value!r}")
        self.advance()

    def stmt_terminator(self) -> bool:
        """Consume a statement terminator; return True when output is printed."""
        if self.is_op(";"):
            self.advance()
            if self.tok.kind == "NEWLINE":
                self.advance()
            return False
        if self.is_op(","):
            self.advance()
            return True
        if self.tok.kind == "NEWLINE":
            self.advance()
            return True
        if self.tok.kind == "EOF":
            return True
        if self.tok.kind == "KW" and self.tok.value in END_WORDS | {"else", "elseif", "case", "otherwise", "catch", "until"}:
            return True
        self.error(f"unexpected {self.tok.value!r}")
        return True

    def parse_statement(self):
        t = self.tok
        line = t.line
        if t.kind in ("ID", "CMD") and t.value.split("\0")[0] == "classdef":
            self.error("classdef (object-oriented code) is not supported")
        if t.kind == "CMD":
            self.advance()
            printed = self.stmt_terminator()
            return A.Command(words=t.value.split("\0"), line=line, printed=bool(printed))
        if t.kind == "KW":
            kw = t.value
            if kw == "if":
                return self.parse_if()
            if kw in ("for", "parfor"):
                return self.parse_for()
            if kw == "while":
                self.advance()
                cond = self.parse_expr()
                body = self.parse_statement_list()
                self.end_block()
                return A.While(cond=cond, body=body, line=line)
            if kw == "do":
                self.advance()
                body = self.parse_statement_list(terminators=("until",))
                if not self.is_kw("until"):
                    self.error("expected 'until'")
                self.advance()
                cond = self.parse_expr()
                return A.DoUntil(body=body, cond=cond, line=line)
            if kw == "switch":
                return self.parse_switch()
            if kw == "break":
                self.advance()
                self.stmt_terminator()
                return A.Break(line=line)
            if kw == "continue":
                self.advance()
                self.stmt_terminator()
                return A.Continue(line=line)
            if kw == "return":
                self.advance()
                self.stmt_terminator()
                return A.Return(line=line)
            if kw in ("global", "persistent"):
                self.advance()
                names = []
                inits = {}
                while self.tok.kind == "ID":
                    nm = self.advance().value
                    names.append(nm)
                    if self.is_op("="):
                        self.advance()
                        inits[nm] = self.parse_power()
                    if self.is_op(","):
                        break
                self.stmt_terminator()
                return A.Global(kind=kw, names=names, line=line, inits=inits)
            if kw in ("try", "unwind_protect"):
                return self.parse_try()
            self.error(f"unexpected keyword {kw!r}")
        # expression or assignment
        if self.is_op("[") and self.looks_like_multi_assign():
            return self.parse_multi_assign()
        expr = self.parse_expr()
        if self.is_op("=", "+=", "-=", "*=", "/=", "^="):
            op = self.advance().value
            self.check_lvalue(expr)
            rhs = self.parse_expr()
            printed = self.stmt_terminator()
            return A.Assign(targets=[expr], expr=rhs, printed=printed, op=op, line=line)
        if self.is_op("++", "--"):
            op = self.advance().value
            self.check_lvalue(expr)
            printed = self.stmt_terminator()
            return A.Assign(targets=[expr], expr=A.Num("1"), printed=printed,
                            op="+=" if op == "++" else "-=", line=line)
        printed = self.stmt_terminator()
        return A.ExprStmt(expr=expr, printed=printed, line=line)

    def check_lvalue(self, e):
        if isinstance(e, A.Id):
            return
        if isinstance(e, (A.Index, A.CellIndex, A.Field)):
            self.check_lvalue(e.base)
            return
        self.error("invalid assignment target")

    def looks_like_multi_assign(self) -> bool:
        depth = 0
        k = self.pos
        while k < len(self.toks):
            t = self.toks[k]
            if t.kind == "OP" and t.value in "([{":
                depth += 1
            elif t.kind == "OP" and t.value in ")]}":
                depth -= 1
                if depth == 0:
                    nt = self.toks[k + 1]
                    return nt.kind == "OP" and nt.value == "="
            elif t.kind in ("NEWLINE", "EOF"):
                return False
            k += 1
        return False

    def parse_multi_assign(self):
        line = self.tok.line
        self.advance()   # '['
        targets = []
        while not self.is_op("]"):
            if self.is_op(","):
                self.advance()
                continue
            if self.is_op("~", "!") and self.peek().kind == "OP" and self.peek().value in (",", "]"):
                self.advance()
                targets.append(A.Tilde(line=line))
                continue
            e = self.parse_postfix_expr()
            self.check_lvalue(e)
            targets.append(e)
        self.advance()   # ']'
        self.expect_op("=")
        rhs = self.parse_expr()
        printed = self.stmt_terminator()
        return A.Assign(targets=targets, expr=rhs, printed=printed, line=line)

    def parse_if(self):
        line = self.advance().line
        clauses = []
        cond = self.parse_expr()
        body = self.parse_statement_list(terminators=("else", "elseif"))
        clauses.append((cond, body))
        else_body = None
        while True:
            if self.is_kw("elseif"):
                self.advance()
                self.skip_newlines()
                cond = self.parse_expr()
                body = self.parse_statement_list(terminators=("else", "elseif"))
                clauses.append((cond, body))
            elif self.is_kw("else"):
                self.advance()
                # 'else if' on one line is a nested if inside else
                else_body = self.parse_statement_list(terminators=("else", "elseif"))
            else:
                break
        self.end_block()
        return A.If(clauses=clauses, else_body=else_body, line=line)

    def parse_for(self):
        line = self.advance().line
        paren = False
        if self.is_op("("):
            # for (i = 1:n)
            paren = True
            self.advance()
        var = self.expect_id()
        self.expect_op("=")
        expr = self.parse_expr()
        if paren:
            self.expect_op(")")
        body = self.parse_statement_list()
        self.end_block()
        return A.For(var=var, expr=expr, body=body, line=line)

    def parse_switch(self):
        line = self.advance().line
        expr = self.parse_expr()
        self.skip_newlines()
        cases = []
        otherwise = None
        while True:
            self.skip_newlines()
            if self.is_kw("case"):
                self.advance()
                val = self.parse_expr()
                body = self.parse_statement_list(terminators=("case", "otherwise"))
                cases.append((val, body))
            elif self.is_kw("otherwise"):
                self.advance()
                otherwise = self.parse_statement_list(terminators=("case", "otherwise"))
            else:
                break
        self.end_block()
        return A.Switch(expr=expr, cases=cases, otherwise=otherwise, line=line)

    def parse_try(self):
        line = self.tok.line
        kw = self.advance().value
        if self.is_op(","):
            self.advance()
        body = self.parse_statement_list(terminators=("catch", "unwind_protect_cleanup"))
        ident = None
        catch_body: list = []
        if self.is_kw("catch", "unwind_protect_cleanup"):
            ck = self.advance()
            if ck.value == "catch" and self.tok.kind == "ID" and self.peek().kind == "NEWLINE":
                ident = self.advance().value
            catch_body = self.parse_statement_list()
        self.end_block()
        if kw == "unwind_protect":
            return A.TryCatch(body=body + catch_body, ident=None, catch_body=[], line=line)
        return A.TryCatch(body=body, ident=ident, catch_body=catch_body, line=line)

    # ------------------------------------------------------------ expressions
    def parse_expr(self):
        return self.parse_oror()

    def _binary(self, sub, ops):
        left = sub()
        while self.tok.kind == "OP" and self.tok.value in ops:
            t = self.advance()
            right = sub()
            left = A.BinOp(op=t.value, left=left, right=right, line=t.line)
        return left

    def parse_oror(self):
        return self._binary(self.parse_andand, ("||",))

    def parse_andand(self):
        return self._binary(self.parse_or, ("&&",))

    def parse_or(self):
        return self._binary(self.parse_and, ("|",))

    def parse_and(self):
        return self._binary(self.parse_cmp, ("&",))

    def parse_cmp(self):
        left = self.parse_range()
        while self.tok.kind == "OP" and self.tok.value in COMPARISON:
            t = self.advance()
            right = self.parse_range()
            op = "~=" if t.value == "!=" else t.value
            left = A.BinOp(op=op, left=left, right=right, line=t.line)
        return left

    def parse_range(self):
        if self.is_op(":") and self.index_depth and self.colon_alone():
            self.advance()
            return A.Colon(line=self.tok.line)
        first = self.parse_additive()
        if not self.is_op(":"):
            return first
        if self.matrix_depth == 0 and self.index_depth == 0 and False:
            return first
        line = self.advance().line
        second = self.parse_additive()
        if self.is_op(":"):
            self.advance()
            third = self.parse_additive()
            return A.Range(start=first, step=second, stop=third, line=line)
        return A.Range(start=first, step=None, stop=second, line=line)

    def colon_alone(self) -> bool:
        nt = self.peek()
        return nt.kind == "OP" and nt.value in (",", ")", "}")

    def parse_additive(self):
        return self._binary(self.parse_mult, ("+", "-"))

    def parse_mult(self):
        return self._binary(self.parse_unary, ("*", "/", ".*", "./", "\\", ".\\"))

    def parse_unary(self):
        if self.is_op("-", "+", "!", "~"):
            t = self.advance()
            operand = self.parse_unary()
            op = "!" if t.value in ("!", "~") else t.value
            if op == "+":
                return operand
            if op == "-" and isinstance(operand, A.Num):
                return A.UnOp(op="-", operand=operand, line=t.line)
            return A.UnOp(op=op, operand=operand, line=t.line)
        return self.parse_power()

    def parse_power(self):
        left = self.parse_postfix_expr()
        while self.is_op("^", ".^"):
            t = self.advance()
            # the exponent may carry a unary sign: 2^-1
            if self.is_op("-", "+", "!", "~"):
                u = self.advance()
                operand = self.parse_postfix_expr()
                op = "!" if u.value in ("!", "~") else u.value
                right = operand if op == "+" else A.UnOp(op=op, operand=operand, line=u.line)
            else:
                right = self.parse_postfix_expr()
            left = A.BinOp(op=t.value, left=left, right=right, line=t.line)
        return left

    def parse_postfix_expr(self):
        e = self.parse_primary()
        while True:
            t = self.tok
            if t.kind != "OP":
                break
            if t.value == "(" and not (self.matrix_depth and t.space_before):
                self.advance()
                args = self.parse_args(")")
                e = A.Index(base=e, args=args, line=t.line)
            elif t.value == "{" and not (self.matrix_depth and t.space_before):
                self.advance()
                args = self.parse_args("}")
                e = A.CellIndex(base=e, args=args, line=t.line)
            elif t.value == "." and self.peek().kind == "ID" and not t.space_before:
                self.advance()
                name = self.advance().value
                e = A.Field(base=e, name=name, line=t.line)
            elif t.value == "." and self.peek().kind == "OP" and self.peek().value == "(" \
                    and not t.space_before:
                self.error("dynamic field names such as s.(name) are not supported")
            elif t.value in ("'", ".'"):
                self.advance()
                # "'" is the conjugate transpose, ".'" the plain transpose
                e = A.Postfix(op=t.value, operand=e, line=t.line)
            else:
                break
        return e

    def parse_args(self, close: str) -> list:
        args = []
        self.index_depth += 1
        self.end_ok += 1
        saved_matrix = self.matrix_depth
        self.matrix_depth = 0
        try:
            while not self.is_op(close):
                if self.is_op(","):
                    self.advance()
                    continue
                if self.is_op(":") and self.colon_alone():
                    self.advance()
                    args.append(A.Colon(line=self.tok.line))
                    continue
                if self.tok.kind == "ID" and self.peek().kind == "OP" and self.peek().value == "=" \
                        and close == ")":
                    # name=value (Octave 7 keyword syntax): the same as 'name', value
                    t = self.advance()
                    self.advance()
                    args.append(A.Str(value=t.value, line=t.line))
                    args.append(self.parse_expr())
                    continue
                args.append(self.parse_expr())
                if not self.is_op(",", close):
                    self.error(f"expected ',' or '{close}' in argument list, found {self.tok.value!r}")
            self.advance()
        finally:
            self.index_depth -= 1
            self.end_ok -= 1
            self.matrix_depth = saved_matrix
        return args

    def parse_primary(self):
        t = self.tok
        if t.kind == "NUM":
            self.advance()
            return A.Num(text=t.value, line=t.line)
        if t.kind == "STR":
            self.advance()
            return A.Str(value=t.value, line=t.line)
        if t.kind == "ID":
            self.advance()
            return A.Id(name=t.value, line=t.line)
        if t.kind == "KW" and t.value == "end" and (self.index_depth or self.end_ok):
            self.advance()
            return A.End(line=t.line)
        if t.kind == "OP":
            if t.value == "(":
                self.advance()
                saved_i, saved_m = self.index_depth, self.matrix_depth
                self.matrix_depth = 0
                e = self.parse_expr()
                self.index_depth, self.matrix_depth = saved_i, saved_m
                self.expect_op(")")
                return e
            if t.value in ("[", "{"):
                return self.parse_matrix()
            if t.value == "@":
                self.advance()
                if self.is_op("("):
                    self.advance()
                    params = []
                    while not self.is_op(")"):
                        if self.tok.kind == "ID":
                            params.append(self.advance().value)
                        elif self.is_op(","):
                            self.advance()
                        elif self.is_op("~"):
                            self.advance()
                            params.append("~")
                        else:
                            self.error("bad anonymous function parameter list")
                    self.advance()
                    saved_i, saved_m, saved_e = self.index_depth, self.matrix_depth, self.end_ok
                    self.index_depth = self.matrix_depth = self.end_ok = 0
                    body = self.parse_expr()
                    self.index_depth, self.matrix_depth, self.end_ok = saved_i, saved_m, saved_e
                    # ids are unique across all parsed files (function files are parsed apart)
                    global _ANON_IDS
                    _ANON_IDS += 1
                    return A.AnonFunc(params=params, body=body, line=t.line, uid=_ANON_IDS)
                name = self.expect_id()
                return A.FuncHandle(name=name, line=t.line)
            if t.value == ":" and self.index_depth:
                self.advance()
                return A.Colon(line=t.line)
        self.error(f"unexpected {t.value!r} in expression")

    def parse_matrix(self):
        open_tok = self.advance()
        close = "]" if open_tok.value == "[" else "}"
        rows: list = [[]]
        self.matrix_depth += 1
        saved_index = self.index_depth
        self.index_depth = 0
        try:
            while True:
                if self.is_op(close):
                    self.advance()
                    break
                if self.tok.kind == "NEWLINE":
                    self.advance()
                    if rows[-1]:
                        rows.append([])
                    continue
                if self.is_op(";"):
                    self.advance()
                    if rows[-1]:
                        rows.append([])
                    continue
                if self.is_op(","):
                    self.advance()
                    continue
                if self.tok.kind == "EOF":
                    self.error("unterminated matrix")
                if self.is_op("~", "!") and self.peek().kind == "OP" and self.peek().value in (",", "]"):
                    self.advance()
                    rows[-1].append(A.Tilde(line=open_tok.line))
                    continue
                rows[-1].append(self.parse_expr())
        finally:
            self.matrix_depth -= 1
            self.index_depth = saved_index
        if rows and not rows[-1]:
            rows.pop()
        if close == "]":
            return A.Matrix(rows=rows, line=open_tok.line)
        return A.Cell(rows=rows, line=open_tok.line)


def parse(src: str) -> A.Program:
    return Parser(tokenize(src)).parse_program()
