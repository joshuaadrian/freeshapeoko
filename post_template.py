"""Conditional G-code blocks for the post (Carbide Create Pro's custom post uses ``if`` in onOpen / onSection /
onClose; this is the same idea for FreeShapeoko's Post Settings text boxes).

Lines starting with ``#if <condition>``, ``#elif <condition>``, ``#else`` and ``#endif`` choose which
lines are posted; ``{name}`` placeholders are then replaced. Nesting is fine. Conditions are small and safe
(no Python is run):

    #if first_tool and metric
    #if tool_type == "vbit" or tool_dia < 3
    #if "carbide" in lower(tool_name)
    #if tool in (1, 2) and not last_tool
    #if contains(job, "sign")

Operators: == != < <= > >= and or not in, parentheses, numbers, "strings", (lists), and the functions
contains(a, b), startswith(a, b), endswith(a, b), lower(a), upper(a). Text comparison ignores case, numbers
given as text ("3.175") compare as numbers. A bare name is true when it is not empty / 0 / false / no.

Pure Python (no FreeCAD), so the post, the Post Settings dialog and the tests share it.

SPDX-License-Identifier: LGPL-2.1-or-later
"""
import ast
import re

DIRECTIVE = re.compile(r"^\s*#\s*(if|elif|else|endif)\b(.*)$", re.IGNORECASE)


class TemplateError(Exception):
    pass


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            return None
    return None


def _truthy(v):
    if isinstance(v, str):
        return v.strip().lower() not in ("", "0", "false", "no", "none", "0.0")
    if isinstance(v, (list, tuple)):
        return bool(v)
    return bool(v)


def _text(v):
    return str(v).lower()


def _eq(a, b):
    na, nb = _num(a), _num(b)
    if na is not None and nb is not None and not isinstance(a, bool) and not isinstance(b, bool):
        return na == nb
    return _text(a) == _text(b)


def _cmp(a, b, op):
    na, nb = _num(a), _num(b)
    if na is None or nb is None:
        na, nb = _text(a), _text(b)
    return {ast.Lt: na < nb, ast.LtE: na <= nb, ast.Gt: na > nb, ast.GtE: na >= nb}[op]


def _in(a, b):
    if isinstance(b, (list, tuple)):
        return any(_eq(a, x) for x in b)
    return _text(a) in _text(b)


FUNCS = {
    "contains": lambda a, b: _text(b) in _text(a),
    "startswith": lambda a, b: _text(a).startswith(_text(b)),
    "endswith": lambda a, b: _text(a).endswith(_text(b)),
    "lower": lambda a: _text(a),
    "upper": lambda a: str(a).upper(),
}


def _eval(node, ctx):
    if isinstance(node, ast.Expression):
        return _eval(node.body, ctx)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, str, bool)):
            return node.value
        raise TemplateError("unsupported value")
    if isinstance(node, ast.Name):
        if node.id in ("true", "True"):
            return True
        if node.id in ("false", "False"):
            return False
        if node.id not in ctx:
            raise TemplateError("unknown name '%s'" % node.id)
        return ctx[node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        return tuple(_eval(e, ctx) for e in node.elts)
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            return all(_truthy(_eval(v, ctx)) for v in node.values)
        return any(_truthy(_eval(v, ctx)) for v in node.values)
    if isinstance(node, ast.UnaryOp):
        if isinstance(node.op, ast.Not):
            return not _truthy(_eval(node.operand, ctx))
        if isinstance(node.op, ast.USub):
            n = _num(_eval(node.operand, ctx))
            if n is None:
                raise TemplateError("cannot negate text")
            return -n
        raise TemplateError("unsupported operator")
    if isinstance(node, ast.Compare):
        left = _eval(node.left, ctx)
        for op, right_node in zip(node.ops, node.comparators):
            right = _eval(right_node, ctx)
            if isinstance(op, ast.Eq):
                ok = _eq(left, right)
            elif isinstance(op, ast.NotEq):
                ok = not _eq(left, right)
            elif isinstance(op, ast.In):
                ok = _in(left, right)
            elif isinstance(op, ast.NotIn):
                ok = not _in(left, right)
            elif type(op) in (ast.Lt, ast.LtE, ast.Gt, ast.GtE):
                ok = _cmp(left, right, type(op))
            else:
                raise TemplateError("unsupported comparison")
            if not ok:
                return False
            left = right
        return True
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCS or node.keywords:
            raise TemplateError("unknown function")
        args = [_eval(a, ctx) for a in node.args]
        try:
            return FUNCS[node.func.id](*args)
        except TypeError:
            raise TemplateError("wrong number of arguments for %s()" % node.func.id)
    raise TemplateError("unsupported expression")


def parse_condition(expr):
    expr = (expr or "").strip()
    if not expr:
        raise TemplateError("missing condition")
    try:
        return ast.parse(expr, mode="eval")
    except SyntaxError:
        raise TemplateError("cannot read the condition '%s'" % expr)


def condition_names(expr):
    """Names used in a condition (for validation)."""
    tree = parse_condition(expr)
    funcs = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - funcs - {"true", "false", "True", "False"}


def evaluate(expr, ctx):
    return _truthy(_eval(parse_condition(expr), ctx))


def _blocks(lines):
    """Parse into nested structure; returns (items, errors)
    where item = str | ("if", [(cond, items)...], else_items)."""
    root = []
    stack = []          # [(branches, current_items, seen_else, line_no)]
    cur = root
    errors = []
    for n, ln in enumerate(lines, 1):
        m = DIRECTIVE.match(ln)
        if not m:
            cur.append(ln)
            continue
        word, rest = m.group(1).lower(), m.group(2).strip()
        if word == "if":
            node = {"branches": [], "else": None, "line": n}
            items = []
            node["branches"].append((rest, items, n))
            cur.append(node)
            stack.append((node, cur))
            cur = items
        elif word in ("elif", "else", "endif"):
            if not stack:
                errors.append("line %d: #%s without #if" % (n, word))
                continue
            node, parent = stack[-1]
            if word == "endif":
                stack.pop()
                cur = parent
            elif word == "elif":
                if node["else"] is not None:
                    errors.append("line %d: #elif after #else" % n)
                items = []
                node["branches"].append((rest, items, n))
                cur = items
            else:
                if node["else"] is not None:
                    errors.append("line %d: second #else" % n)
                node["else"] = []
                cur = node["else"]
    for node, _p in stack:
        errors.append("line %d: #if has no #endif" % node["line"])
    return root, errors


def _emit(items, ctx, out):
    for it in items:
        if isinstance(it, str):
            out.append(it)
            continue
        for cond, body, n in it["branches"]:
            try:
                hit = evaluate(cond, ctx)
            except TemplateError as e:
                raise TemplateError("line %d: %s" % (n, e))
            if hit:
                _emit(body, ctx, out)
                break
        else:
            if it["else"] is not None:
                _emit(it["else"], ctx, out)


def expand_placeholders(text, ctx):
    """{name} -> ctx value; unknown names and stray braces stay as written."""
    return re.sub(r"\{(\w+)\}", lambda m: str(ctx[m.group(1)]) if m.group(1) in ctx else m.group(0), str(text or ""))


def render(text, ctx):
    """Apply the #if / #elif / #else / #endif lines, then the {placeholders}. Raises TemplateError."""
    lines = str(text or "").split("\n")
    root, errors = _blocks(lines)
    if errors:
        raise TemplateError("; ".join(errors))
    out = []
    _emit(root, ctx, out)
    return expand_placeholders("\n".join(out), ctx)


def safe_render(text, ctx):
    """(rendered text, error or None). On an error the text is empty so the job can still be posted."""
    try:
        return render(text, ctx), None
    except TemplateError as e:
        return "", str(e)


def validate(text, known_names):
    """Plain-words problems in the #if lines: structure, unreadable conditions, unknown names."""
    problems = []
    root, errors = _blocks(str(text or "").split("\n"))
    problems.extend(errors)

    def walk(items):
        for it in items:
            if isinstance(it, str):
                continue
            for cond, body, n in it["branches"]:
                try:
                    for name in condition_names(cond):
                        if name not in known_names:
                            problems.append("line %d: unknown name '%s' in the condition" % (n, name))
                except TemplateError as e:
                    problems.append("line %d: %s" % (n, e))
                walk(body)
            if it["else"] is not None:
                walk(it["else"])
    walk(root)
    return problems


def has_directives(text):
    return any(DIRECTIVE.match(ln) for ln in str(text or "").split("\n"))
