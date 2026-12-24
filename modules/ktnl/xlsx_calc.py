# -*- coding: utf-8 -*-
"""
Tính công thức của một workbook openpyxl ngay trong Python (không cần Excel).

Chỉ hỗ trợ các toán tử và hàm mà `gp_calc.xlsx` cùng các sheet do công cụ dựng dùng tới.
Công thức được phân tích thành cây hàm một lần rồi tính theo nhu cầu; không dùng eval.
Phụ thuộc dây chuyền dùng ngăn xếp riêng nên không tràn đệ quy.
"""
from __future__ import annotations

import io
import math
import os
import posixpath
import re
import zipfile
from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP, Decimal

from lxml import etree
from openpyxl.formula import Tokenizer
from openpyxl.utils import column_index_from_string, get_column_letter

MAX_RANGE = 100_000


class XlError:
    """Giá trị lỗi của Excel (#DIV/0!, #N/A...), lan truyền qua phép tính."""
    __slots__ = ("code",)

    def __init__(self, code: str):
        self.code = code

    def __str__(self):
        return self.code

    __repr__ = __str__


DIV0, VALUE, NA, NUM, REF, NAME = (XlError(c) for c in
                                   ("#DIV/0!", "#VALUE!", "#N/A", "#NUM!", "#REF!", "#NAME?"))
_ERRORS = {e.code: e for e in (DIV0, VALUE, NA, NUM, REF, NAME)}


class _Need(Exception):
    """Ô công thức chưa tính; bộ điều khiển tính trước rồi làm lại."""

    def __init__(self, keys):
        super().__init__()
        self.keys = keys


class _Fail(Exception):
    """Cắt ngang phép tính bằng một lỗi Excel."""

    def __init__(self, error: XlError):
        super().__init__()
        self.error = error


class Rng:
    """Vùng ô (sheet, hàng đầu, cột đầu, hàng cuối, cột cuối)."""
    __slots__ = ("sheet", "r1", "c1", "r2", "c2")

    def __init__(self, sheet, r1, c1, r2, c2):
        self.sheet, self.r1, self.c1, self.r2, self.c2 = sheet, r1, c1, r2, c2

    def keys(self):
        return [(self.sheet, r, c) for r in range(self.r1, self.r2 + 1)
                for c in range(self.c1, self.c2 + 1)]


# ── ép kiểu ───────────────────────────────────────────────────────────

def _finite(x: float) -> float:
    if math.isnan(x) or math.isinf(x):
        raise _Fail(NUM)
    return x


def _number(v) -> float:
    if v is None:
        return 0.0
    if isinstance(v, XlError):
        raise _Fail(v)
    if isinstance(v, str):
        s = v.strip()
        scale = 0.01 if s.endswith("%") else 1.0
        if not re.fullmatch(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?%?", s):
            raise _Fail(VALUE)
        return _finite(float(s.rstrip("%")) * scale)
    try:
        return _finite(float(v))
    except (TypeError, ValueError, OverflowError) as exc:
        raise _Fail(VALUE) from exc


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, XlError):
        raise _Fail(v)
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, str):
        return v
    out = format(float(v), ".15g")
    return out.replace("e", "E")


def _truth(v) -> bool:
    if isinstance(v, str):
        if v.upper() in ("TRUE", "FALSE"):
            return v.upper() == "TRUE"
        raise _Fail(VALUE)
    return _number(v) != 0


def _near(a: float, b: float) -> bool:
    """Bằng nhau theo sai số 2^-48 như Excel/LibreOffice."""
    return a == b or abs(a - b) < abs(a) * 3.552713678800501e-15


def _compare(a, b) -> int:
    """-1, 0, 1; số < chữ < logic, chữ không phân biệt hoa thường."""
    for x in (a, b):
        if isinstance(x, XlError):
            raise _Fail(x)

    def blank(other):
        return "" if isinstance(other, str) else False if isinstance(other, bool) else 0.0

    a = blank(b) if a is None else a
    b = blank(a) if b is None else b
    rank = [2 if isinstance(x, bool) else 1 if isinstance(x, str) else 0 for x in (a, b)]
    if rank[0] != rank[1]:
        return -1 if rank[0] < rank[1] else 1
    if rank[0] == 1:
        a, b = a.casefold(), b.casefold()
    elif rank[0] == 0 and _near(float(a), float(b)):
        return 0
    return (a > b) - (a < b)


# ── toán tử ───────────────────────────────────────────────────────────

def _add(a, b):
    a, b = _number(a), _number(b)
    return 0.0 if _near(a, -b) else _finite(a + b)


def _sub(a, b):
    a, b = _number(a), _number(b)
    return 0.0 if _near(a, b) else _finite(a - b)


def _div(a, b):
    a, b = _number(a), _number(b)
    if b == 0:
        raise _Fail(DIV0)
    return _finite(a / b)


def _pow(a, b):
    a, b = _number(a), _number(b)
    if a == 0 and b < 0:
        raise _Fail(DIV0)
    if (a == 0 and b == 0) or (a < 0 and b != int(b)):
        raise _Fail(NUM)
    try:
        return _finite(a ** b)
    except OverflowError as exc:
        raise _Fail(NUM) from exc


_BINARY = {
    "=": (1, lambda a, b: _compare(a, b) == 0),
    "<>": (1, lambda a, b: _compare(a, b) != 0),
    "<": (1, lambda a, b: _compare(a, b) < 0),
    ">": (1, lambda a, b: _compare(a, b) > 0),
    "<=": (1, lambda a, b: _compare(a, b) <= 0),
    ">=": (1, lambda a, b: _compare(a, b) >= 0),
    "&": (2, lambda a, b: _text(a) + _text(b)),
    "+": (3, _add),
    "-": (3, _sub),
    "*": (4, lambda a, b: _finite(_number(a) * _number(b))),
    "/": (4, _div),
    "^": (5, _pow),
}


# ── hàm ───────────────────────────────────────────────────────────────

def _scalar(ctx, x):
    if isinstance(x, Rng):
        if x.r1 != x.r2 or x.c1 != x.c2:
            x = ctx.intersect(x)
        return ctx.cells(x)[0][0]
    return x


def _values(ctx, args):
    """Số trong các đối số: vùng bỏ qua chữ, logic, ô trống; giá trị trực tiếp thì ép số."""
    out = []
    for arg in args:
        x = arg(ctx)
        if isinstance(x, Rng):
            for row in ctx.cells(x):
                for v in row:
                    if isinstance(v, XlError):
                        raise _Fail(v)
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        out.append(float(v))
        else:
            out.append(_number(x))
    return out


def _logicals(ctx, args):
    out = []
    for arg in args:
        x = arg(ctx)
        if isinstance(x, Rng):
            for row in ctx.cells(x):
                for v in row:
                    if isinstance(v, XlError):
                        raise _Fail(v)
                    if isinstance(v, (int, float)):
                        out.append(v != 0)
        else:
            out.append(_truth(x))
    if not out:
        raise _Fail(VALUE)
    return out


def _round(mode):
    def fn(ctx, args):
        value = _number(_scalar(ctx, args[0](ctx)))
        digits = int(_number(_scalar(ctx, args[1](ctx)))) if len(args) > 1 else 0
        if abs(digits) > 300:
            raise _Fail(NUM)
        try:
            q = Decimal(1).scaleb(-digits)
            return float(Decimal(format(value, ".15g")).quantize(q, rounding=mode))
        except ArithmeticError:           # quá nhiều chữ số: giữ nguyên
            return value
    return fn


def _math(func, valid=lambda x: True):
    def fn(ctx, args):
        x = _number(_scalar(ctx, args[0](ctx)))
        if not valid(x):
            raise _Fail(NUM)
        try:
            return _finite(func(x))
        except (ValueError, OverflowError) as exc:
            raise _Fail(NUM) from exc
    return fn


def _npv_at(rate: float, flows: list[float]) -> tuple[float, float]:
    """Giá trị hiện tại (năm đầu là 0) và đạo hàm theo suất chiết khấu."""
    value = slope = 0.0
    for i, cf in enumerate(flows):
        value += cf / (1 + rate) ** i
        slope -= i * cf / (1 + rate) ** (i + 1)
    return value, slope


def irr(flows: list[float], guess: float = 0.1) -> float:
    """
    IRR theo cách của Excel/LibreOffice: Newton từ `guess`, tối đa 20 bước.

    Dòng tiền không đổi dấu hoặc chưa hội tụ sau 20 bước thì #NUM!. Không dò thêm bằng
    cách khác để kết quả trùng với khi mở file bằng Excel/LibreOffice.
    """
    if not any(v > 0 for v in flows) or not any(v < 0 for v in flows):
        raise _Fail(NUM)
    x = guess
    try:
        for _ in range(20):
            value, slope = _npv_at(x, flows)
            step = value / slope
            x -= step
            if abs(step) <= 1e-7:
                return _finite(x)
    except (ZeroDivisionError, OverflowError):
        pass
    raise _Fail(NUM)


def _irr(ctx, args):
    guess = _number(_scalar(ctx, args[1](ctx))) if len(args) > 1 else 0.1
    return irr(_values(ctx, args[:1]), guess)


def _npv(ctx, args):
    rate = _number(_scalar(ctx, args[0](ctx)))
    if rate == -1:
        raise _Fail(DIV0)
    try:
        return _finite(sum(v / (1 + rate) ** i
                           for i, v in enumerate(_values(ctx, args[1:]), 1)))
    except (ZeroDivisionError, OverflowError) as exc:
        raise _Fail(NUM) from exc


def _if(ctx, args):
    if _truth(_scalar(ctx, args[0](ctx))):
        return args[1](ctx)
    return args[2](ctx) if len(args) > 2 else False


def _iferror(ctx, args):
    try:
        value = _scalar(ctx, args[0](ctx))
    except _Fail:
        return args[1](ctx)
    return args[1](ctx) if isinstance(value, XlError) else value


def _table(ctx, x) -> list[list]:
    return ctx.cells(x) if isinstance(x, Rng) else [[x]]


def _index(ctx, args):
    rng = args[0](ctx)
    if not isinstance(rng, Rng):
        raise _Fail(VALUE)
    row = int(_number(_scalar(ctx, args[1](ctx))))
    col = int(_number(_scalar(ctx, args[2](ctx)))) if len(args) > 2 else None
    height, width = rng.r2 - rng.r1 + 1, rng.c2 - rng.c1 + 1
    if col is None:
        row, col = (1, row) if height == 1 else (row, 1 if width == 1 else 0)
    if row < 0 or col < 0:
        raise _Fail(VALUE)
    if row > height or col > width:
        raise _Fail(REF)
    r1, r2 = (rng.r1 + row - 1,) * 2 if row else (rng.r1, rng.r2)
    c1, c2 = (rng.c1 + col - 1,) * 2 if col else (rng.c1, rng.c2)
    return Rng(rng.sheet, r1, c1, r2, c2)


def _find(key, items: list, mode: int) -> int:
    """Vị trí (từ 0) theo kiểu MATCH: 0 khớp đúng, 1 lớn nhất <= key, -1 nhỏ nhất >= key."""
    if isinstance(key, XlError):
        raise _Fail(key)
    best = None
    for i, v in enumerate(items):
        if v is None or isinstance(v, XlError):
            continue
        if isinstance(v, str) != isinstance(key, str) or isinstance(v, bool) != isinstance(key, bool):
            continue
        c = _compare(v, key)
        if mode == 0:
            if c == 0:
                return i
        elif c == 0 or c == -mode:
            best = i
        else:
            break
    if best is None:
        raise _Fail(NA)
    return best


def _match(ctx, args):
    key = _scalar(ctx, args[0](ctx))
    table = _table(ctx, args[1](ctx))
    mode = _number(_scalar(ctx, args[2](ctx))) if len(args) > 2 else 1
    items = table[0] if len(table) == 1 else [row[0] for row in table]
    return float(_find(key, items, (mode > 0) - (mode < 0)) + 1)


def _lookup(horizontal: bool):
    def fn(ctx, args):
        key = _scalar(ctx, args[0](ctx))
        table = _table(ctx, args[1](ctx))
        if horizontal:
            table = [list(col) for col in zip(*table)]
        number = int(_number(_scalar(ctx, args[2](ctx))))
        approx = _truth(_scalar(ctx, args[3](ctx))) if len(args) > 3 else True
        if number < 1:
            raise _Fail(VALUE)
        if number > len(table[0]):
            raise _Fail(REF)
        return table[_find(key, [row[0] for row in table], int(approx))][number - 1]
    return fn


def _average(ctx, args):
    values = _values(ctx, args)
    if not values:
        raise _Fail(DIV0)
    return _finite(sum(values) / len(values))


_FUNCS = {
    "IF": _if,
    "IFERROR": _iferror,
    "AND": lambda ctx, a: all(_logicals(ctx, a)),
    "OR": lambda ctx, a: any(_logicals(ctx, a)),
    "NOT": lambda ctx, a: not _truth(_scalar(ctx, a[0](ctx))),
    "SUM": lambda ctx, a: _finite(sum(_values(ctx, a))),
    "MIN": lambda ctx, a: min(_values(ctx, a), default=0.0),
    "MAX": lambda ctx, a: max(_values(ctx, a), default=0.0),
    "AVERAGE": _average,
    "INDEX": _index,
    "MATCH": _match,
    "HLOOKUP": _lookup(True),
    "VLOOKUP": _lookup(False),
    "LOG10": _math(math.log10, lambda x: x > 0),
    "LN": _math(math.log, lambda x: x > 0),
    "EXP": _math(math.exp),
    "ABS": _math(abs),
    "SQRT": _math(math.sqrt, lambda x: x >= 0),
    "SIN": _math(math.sin),
    "COS": _math(math.cos),
    "TAN": _math(math.tan),
    "ACOS": _math(math.acos, lambda x: -1 <= x <= 1),
    "PI": lambda ctx, a: math.pi,
    "ROUND": _round(ROUND_HALF_UP),
    "ROUNDUP": _round(ROUND_UP),
    "ROUNDDOWN": _round(ROUND_DOWN),
    "IRR": _irr,
    "NPV": _npv,
}


# ── phân tích công thức ───────────────────────────────────────────────

_REF = re.compile(r"(?:(?:'((?:[^']|'')+)'|([^'!:]+))!)?"
                  r"\$?([A-Za-z]{1,3})\$?(\d+)(?::\$?([A-Za-z]{1,3})\$?(\d+))?")


def _const(value):
    return lambda ctx: value


def _raiser(error):
    def node(ctx):
        raise _Fail(error)
    return node


class _Parser:
    """Phân tích leo bậc ưu tiên trên các token của openpyxl; kết quả là hàm lồng nhau."""

    def __init__(self, formula: str, sheet: str, titles: dict):
        self.tokens = [t for t in Tokenizer(formula).items if t.type != "WHITE-SPACE"]
        self.pos = 0
        self.sheet = sheet
        self.titles = titles
        self.refs: list[Rng] = []

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self):
        token = self.peek()
        if token is None:
            raise ValueError("công thức cụt")
        self.pos += 1
        return token

    def expr(self, level: int = 1):
        left = self.postfix()
        while True:
            t = self.peek()
            if t is None or t.type != "OPERATOR-INFIX" or t.value not in _BINARY:
                return left
            prec, op = _BINARY[t.value]
            if prec < level:
                return left
            self.pos += 1
            left = self.binary(op, left, self.expr(prec + 1))      # kết hợp trái

    @staticmethod
    def binary(op, a, b):
        return lambda ctx: op(_scalar(ctx, a(ctx)), _scalar(ctx, b(ctx)))

    def postfix(self):
        node = self.unary()
        while self.peek() is not None and self.peek().type == "OPERATOR-POSTFIX":
            self.pos += 1
            node = (lambda a: lambda ctx: _number(_scalar(ctx, a(ctx))) / 100)(node)
        return node

    def unary(self):
        t = self.peek()
        if t is not None and t.type == "OPERATOR-PREFIX":
            self.pos += 1
            a = self.unary()
            if t.value == "-":
                return lambda ctx: -_number(_scalar(ctx, a(ctx)))
            return a
        return self.primary()

    def primary(self):
        t = self.take()
        if t.type == "OPERAND":
            return self.operand(t)
        if t.type == "PAREN" and t.subtype == "OPEN":
            node = self.expr()
            self.take()
            return node
        if t.type == "FUNC" and t.subtype == "OPEN":
            return self.call(t.value[:-1].upper().replace("_XLFN.", ""))
        raise ValueError(f"không đọc được '{t.value}'")

    def call(self, name: str):
        args = []
        while True:
            t = self.peek()
            if t is not None and t.type == "FUNC" and t.subtype == "CLOSE":
                self.pos += 1
                break
            if t is not None and t.type == "SEP":
                args.append(_const(None))       # đối số bỏ trống
            else:
                args.append(self.expr())
            t = self.take()
            if t.type == "FUNC" and t.subtype == "CLOSE":
                break
            if t.type != "SEP":
                raise ValueError("thiếu dấu phẩy")
            if self.peek() is not None and self.peek().subtype == "CLOSE":
                args.append(_const(None))
        func = _FUNCS.get(name)
        if func is None:
            return _raiser(NAME)

        def node(ctx):
            try:
                return func(ctx, args)
            except IndexError:                  # thiếu đối số
                return VALUE
        return node

    def operand(self, t):
        if t.subtype == "NUMBER":
            return _const(float(t.value))
        if t.subtype == "TEXT":
            return _const(t.value[1:-1].replace('""', '"'))
        if t.subtype == "LOGICAL":
            return _const(t.value.upper() == "TRUE")
        if t.subtype == "ERROR":
            return _raiser(_ERRORS.get(t.value.upper(), REF))
        if "#REF" in t.value:
            return _raiser(REF)
        m = _REF.fullmatch(t.value)
        if m is None:
            return _raiser(NAME)
        name = (m.group(1) or m.group(2) or self.sheet).replace("''", "'")
        title = self.titles.get(name.casefold())
        if title is None:
            return _raiser(REF)
        c1, r1 = column_index_from_string(m.group(3).upper()), int(m.group(4))
        c2 = column_index_from_string(m.group(5).upper()) if m.group(5) else c1
        r2 = int(m.group(6)) if m.group(6) else r1
        rng = Rng(title, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2))
        if (rng.r2 - rng.r1 + 1) * (rng.c2 - rng.c1 + 1) > MAX_RANGE:
            return _raiser(REF)
        self.refs.append(rng)
        return _const(rng)


# ── bộ tính ───────────────────────────────────────────────────────────

class Calc:
    """
    Tính giá trị các ô của một workbook openpyxl nạp kèm công thức.

    Giá trị được nhớ lại; sửa ô sau khi đã tính thì phải tạo `Calc` mới.
    """

    def __init__(self, wb):
        self.sheets = {ws.title: ws for ws in wb.worksheets}
        self.titles = {name.casefold(): name for name in self.sheets}
        self.memo: dict = {}
        self.compiled: dict = {}
        self.at = (None, 0, 0)              # ô đang tính, cho giao ngầm định

    def _raw(self, key):
        cell = self.sheets[key[0]]._cells.get(key[1:])
        return None if cell is None else cell.value

    def _is_formula(self, key) -> bool:
        cell = self.sheets[key[0]]._cells.get(key[1:])
        return cell is not None and cell.data_type == "f"

    def _compile(self, key):
        found = self.compiled.get(key)
        if found is None:
            raw = self._raw(key)
            text = str(getattr(raw, "text", raw))
            parser = _Parser(text, key[0], self.titles)
            try:
                node = parser.expr()
                if parser.peek() is not None:
                    raise ValueError("thừa ký hiệu")
            except (ValueError, RecursionError, KeyError, IndexError, AttributeError):
                node = _raiser(NAME)
            except Exception:                      # noqa: BLE001 - lỗi của Tokenizer
                node = _raiser(NAME)
            found = self.compiled[key] = (node, parser.refs)
        return found

    def cells(self, rng: Rng) -> list[list]:
        """Giá trị một vùng; ô công thức chưa tính thì yêu cầu tính trước (một lượt)."""
        out, need = [], []
        ws = self.sheets[rng.sheet]
        for r in range(rng.r1, rng.r2 + 1):
            row = []
            for c in range(rng.c1, rng.c2 + 1):
                key = (rng.sheet, r, c)
                if key in self.memo:
                    row.append(self.memo[key])
                    continue
                cell = ws._cells.get((r, c))
                if cell is None:
                    row.append(None)
                elif cell.data_type == "f":
                    need.append(key)
                elif cell.data_type == "e":
                    row.append(_ERRORS.get(cell.value, REF))
                else:
                    row.append(cell.value)
            out.append(row)
        if need:
            raise _Need(need)
        return out

    def intersect(self, rng: Rng) -> Rng:
        """Giao ngầm định như Excel: vùng một cột (hàng) lấy ô cùng hàng (cột) với công thức."""
        row, col = self.at[1], self.at[2]
        if rng.c1 == rng.c2 and rng.r1 <= row <= rng.r2:
            return Rng(rng.sheet, row, rng.c1, row, rng.c1)
        if rng.r1 == rng.r2 and rng.c1 <= col <= rng.c2:
            return Rng(rng.sheet, rng.r1, col, rng.r1, col)
        raise _Fail(VALUE)

    def _run(self, key):
        node, _ = self._compile(key)
        self.at = key
        try:
            value = _scalar(self, node(self))
        except _Fail as exc:
            return exc.error
        except RecursionError:
            return VALUE
        return 0.0 if value is None else value

    def _solve(self, start):
        stack, active = [start], set()
        while stack:
            key = stack[-1]
            if key in self.memo:
                stack.pop()
                continue
            try:
                value = self._run(key)
            except _Need as need:
                active.add(key)
                if not any(k in active for k in need.keys):
                    stack.extend(reversed(need.keys))
                    continue
                value = REF                          # tham chiếu vòng
            self.memo[key] = value
            active.discard(key)
            stack.pop()

    def get(self, sheet: str, row: int, col: int):
        """Giá trị một ô: số, chữ, logic, `XlError` hoặc None nếu ô trống."""
        key = (sheet, row, col)
        if key not in self.memo:
            if not self._is_formula(key):
                return self.cells(Rng(sheet, row, col, row, col))[0][0]
            self._solve(key)
        return self.memo[key]

    def value(self, sheet: str, coord: str):
        """Như `get` với toạ độ dạng 'D7'."""
        m = re.fullmatch(r"\$?([A-Z]{1,3})\$?(\d+)", coord)
        return self.get(sheet, int(m.group(2)), column_index_from_string(m.group(1)))

    def refs(self, sheet: str, row: int, col: int) -> list[tuple]:
        """Các ô mà công thức của một ô tham chiếu trực tiếp (kể cả nhánh IF không chạy)."""
        key = (sheet, row, col)
        if not self._is_formula(key):
            return []
        return [k for rng in self._compile(key)[1] for k in rng.keys()]

    def all_formulas(self) -> dict:
        """{(sheet, ô): giá trị} của mọi ô công thức."""
        out = {}
        for title, ws in self.sheets.items():
            for (r, c), cell in sorted(ws._cells.items()):
                if cell.data_type == "f":
                    out[(title, f"{get_column_letter(c)}{r}")] = self.get(title, r, c)
        return out


# ── ghi giá trị đã tính vào file ──────────────────────────────────────

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_RID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_BAD_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _xml(data: bytes):
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False,
                             huge_tree=False)
    return etree.fromstring(data, parser)


def _sheet_parts(z: zipfile.ZipFile) -> dict:
    """{đường dẫn phần XML: tên sheet}."""
    rels = {r.get("Id"): r.get("Target")
            for r in _xml(z.read("xl/_rels/workbook.xml.rels"))}
    out = {}
    for sheet in _xml(z.read("xl/workbook.xml")).iter(f"{{{_NS}}}sheet"):
        target = rels[sheet.get(_RID)]
        part = target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target)
        out[posixpath.normpath(part)] = sheet.get("name")
    return out


def _set_cached(cell, value) -> None:
    v = cell.find(f"{{{_NS}}}v")
    if v is None:
        v = etree.SubElement(cell, f"{{{_NS}}}v")
    cell.attrib.pop("t", None)
    if isinstance(value, XlError):
        cell.set("t", "e")
        v.text = value.code
    elif isinstance(value, bool):
        cell.set("t", "b")
        v.text = "1" if value else "0"
    elif isinstance(value, str):
        cell.set("t", "str")
        v.text = _BAD_XML.sub("", value)
    else:
        v.text = repr(float(value))


def write_cached(path: str, values: dict) -> None:
    """
    Chèn giá trị đã tính vào <v> của các ô công thức, giữ nguyên mọi phần khác.

    Args:
        path: File .xlsx do openpyxl vừa lưu.
        values: {(tên sheet, toạ độ): giá trị}, như `Calc.all_formulas`.
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as dst:
        parts = _sheet_parts(src)
        for info in src.infolist():
            data = src.read(info)
            title = parts.get(info.filename)
            if title is not None:
                root = _xml(data)
                for cell in root.iter(f"{{{_NS}}}c"):
                    key = (title, cell.get("r"))
                    if key in values and cell.find(f"{{{_NS}}}f") is not None:
                        _set_cached(cell, values[key])
                data = etree.tostring(root, xml_declaration=True, encoding="UTF-8",
                                      standalone=True)
            dst.writestr(info, data)
    tmp = f"{path}.tmp"
    with open(tmp, "wb") as fh:
        fh.write(buf.getvalue())
    os.replace(tmp, path)
