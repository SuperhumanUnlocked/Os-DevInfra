"""AST suspicions about Python test functions: never-fail, duplicate, example series.

Each suspicion is a pointer for a reader, never a verdict: the heuristics see
one module's syntax, not fixtures, runtime values or what a helper asserts in
another file. The thresholds live here as constants so the fact sheet and the
code cannot drift apart.
"""

from __future__ import annotations

import ast
import copy
from collections import defaultdict
from dataclasses import dataclass, field

# Below three, two similar tests are an ordinary pair; from three on the
# module repeats one call shape often enough that a table would carry it.
SERIES_MIN_FUNCTIONS = 3
# Two modules checking one class with `==` is common and says little; the
# literals (inputs and expected values) are what make two checks the same.
DUPLICATE_MIN_LITERAL_OVERLAP = 0.8
PARTNERS_SHOWN = 5

NO_ASSERTION = "NO_ASSERTION"
TAUTOLOGY = "TAUTOLOGY"
CONSTANT = "CONSTANT"
CATCH_ALL = "CATCH_ALL"
IDENTICAL_BODY = "IDENTICAL_BODY"
SAME_TARGET_SAME_CHECK = "SAME_TARGET_SAME_CHECK"

# Call names that check something: pytest and unittest verbs, and the naming
# habit of assertion helpers (`_assert_ok`, `expect_refusal`, `verify_tree`).
_CHECK_WORDS = ("assert", "expect", "verify", "check", "require", "ensure")
_FAIL_CALLS = {"fail", "raises", "warns", "deprecated_call", "approx"}
_CATCH_ALL_TYPES = {"Exception", "BaseException"}
_TRUTHY_FACTORIES = {"Path", "PurePath", "PurePosixPath", "PureWindowsPath"}


@dataclass
class TestFunction:
    module: str
    name: str
    line: int
    targets: frozenset[str]
    checked: frozenset[str]
    kinds: tuple[str, ...]
    assertions: int
    never_fail: list[str]
    body_dump: str
    skeleton: str
    literals: tuple
    parametrized: bool

    @property
    def node_id(self) -> str:
        return f"{self.module}::{self.name}"


@dataclass
class ModuleScan:
    functions: list[TestFunction] = field(default_factory=list)
    unknown: str | None = None


def _call_name(func: ast.AST) -> str:
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _dotted(node: ast.AST) -> str | None:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _package_of(path: str, level: int) -> str:
    parts = path.split("/")[:-1]
    if level > 1:
        parts = parts[: len(parts) - (level - 1)]
    return ".".join(parts)


def _aliases(tree: ast.Module, path: str) -> dict[str, str]:
    """Local name -> dotted name it was imported as, for every import in the module."""
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    out[alias.asname] = alias.name
                else:
                    out[alias.name.split(".")[0]] = alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                package = _package_of(path, node.level)
                module = f"{package}.{module}" if module else package
            for alias in node.names:
                if alias.name != "*":
                    out[alias.asname or alias.name] = f"{module}.{alias.name}" if module else alias.name
    return out


def _target(dotted: str, aliases: dict[str, str], production: set[str], tests: set[str]) -> str | None:
    """`core.parse` -> `pkg/core.py::parse` when `core` names a production module."""
    head, _, rest = dotted.partition(".")
    if head not in aliases:
        return None
    parts = (aliases[head] + ("." + rest if rest else "")).split(".")
    for cut in range(len(parts) - 1, 0, -1):
        base = "/".join(parts[:cut])
        # `package.tests.helper()` is a call into test code, not into the package.
        inner = "/".join(parts[:cut + 1])
        if inner + ".py" in tests or inner + "/__init__.py" in tests:
            return None
        for candidate in (base + ".py", base + "/__init__.py"):
            if candidate in production:
                return f"{candidate}::{parts[cut]}"
    return None


def _module_constants(tree: ast.Module) -> tuple[set[str], set[str]]:
    """Module-level names bound once to a literal, and to an object that is always true (a path)."""
    constants, truthy, seen = set(), set(), defaultdict(int)
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if isinstance(target, ast.Name):
                    seen[target.id] += 1
                    if _is_literal(node.value):
                        constants.add(target.id)
                    elif _is_path_object(node.value):
                        truthy.add(target.id)
    once = {name for name, count in seen.items() if count == 1}
    return constants & once, truthy & once


def _is_literal(node: ast.AST | None) -> bool:
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(_is_literal(e) for e in node.elts)
    if isinstance(node, ast.JoinedStr):
        return all(isinstance(v, ast.Constant) for v in node.values)
    return False


def _is_path_object(node: ast.AST | None) -> bool:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return True
    return isinstance(node, ast.Call) and _call_name(node.func) in _TRUTHY_FACTORIES


def _assert_kind(test: ast.AST) -> str:
    if isinstance(test, ast.Compare):
        return "assert " + " ".join(type(op).__name__ for op in test.ops)
    if isinstance(test, ast.Call):
        return "assert call " + _call_name(test.func)
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        return "assert not"
    return "assert truthy"


def _assert_reason(test: ast.AST, constants: set[str], truthy: set[str]) -> str | None:
    """TAUTOLOGY / CONSTANT when the assertion cannot fail whatever production does."""
    def fixed(node: ast.AST) -> bool:
        return _is_literal(node) or (isinstance(node, ast.Name) and node.id in constants)

    if isinstance(test, ast.Constant):
        return TAUTOLOGY if test.value else None
    if isinstance(test, ast.Name) and test.id in truthy:
        return TAUTOLOGY
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or) and any(
            isinstance(v, ast.Constant) and v.value for v in test.values):
        return TAUTOLOGY
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        left, right = test.left, test.comparators[0]
        # `f(x) == f(x)` checks determinism; only call-free sides are the same value twice.
        if (isinstance(test.ops[0], (ast.Eq, ast.Is, ast.LtE, ast.GtE)) and ast.dump(left) == ast.dump(right)
                and not any(isinstance(n, ast.Call) for n in ast.walk(left))):
            return TAUTOLOGY
        if fixed(left) and fixed(right):
            return CONSTANT
    if (isinstance(test, ast.Call) and _call_name(test.func) == "isinstance" and len(test.args) == 2
            and isinstance(test.args[1], ast.Name) and test.args[1].id == "object"):
        return TAUTOLOGY
    if fixed(test):
        return CONSTANT
    return None


def _is_check_call(call: ast.Call) -> str | None:
    name = _call_name(call.func)
    if name in _FAIL_CALLS:
        return name
    if name.startswith("assert") and isinstance(call.func, ast.Attribute):
        return name
    lowered = name.lower().lstrip("_")
    if any(lowered.startswith(word) or f"_{word}" in lowered for word in _CHECK_WORDS):
        return "helper"
    return None


def _swallows(handler: ast.ExceptHandler) -> bool:
    """A bare / Exception / BaseException handler that neither re-raises nor fails."""
    kind = handler.type
    names = []
    if kind is None:
        names = ["BaseException"]
    elif isinstance(kind, ast.Tuple):
        names = [_call_name(e) for e in kind.elts]
    else:
        names = [_call_name(kind)]
    if not any(n in _CATCH_ALL_TYPES for n in names):
        return False
    for node in ast.walk(ast.Module(body=handler.body, type_ignores=[])):
        if isinstance(node, ast.Raise):
            return False
        if isinstance(node, ast.Call) and _is_check_call(node):
            return False
        if isinstance(node, ast.Assert):
            return False
    return True


class _Masked(ast.NodeTransformer):
    """Every literal becomes one placeholder, so bodies differing only in values compare equal."""

    def visit_Constant(self, node: ast.Constant):
        return ast.Constant(value=None)


def _strip_doc(body: list[ast.stmt]) -> list[ast.stmt]:
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        return body[1:]
    return body


def _parametrized(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any("parametrize" in ast.dump(d) for d in func.decorator_list)


def _test_functions(tree: ast.Module):
    def walk(body, prefix):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
                yield prefix + node.name, node
            elif isinstance(node, ast.ClassDef):
                yield from walk(node.body, f"{prefix}{node.name}::")
    yield from walk(tree.body, "")


def _helper_name(func: ast.AST) -> str | None:
    """`helper(...)`, `self.helper(...)` or `cls.helper(...)` -> helper."""
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id in ("self", "cls"):
        return func.attr
    return None


def _names(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def scan(module: str, raw: bytes, production: set[str], tests: set[str] = frozenset()) -> ModuleScan:
    try:
        tree = ast.parse(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:
        return ModuleScan(unknown="not UTF-8")
    except SyntaxError as error:
        return ModuleScan(unknown=f"not parseable: {error.msg}")
    aliases = _aliases(tree, module)
    constants, truthy = _module_constants(tree)
    # Module functions and class methods alike: tests reach both as `name()` or `self.name()`.
    helpers: dict[str, ast.AST] = {}
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith("test"):
            helpers.setdefault(n.name, n)
    helper_targets: dict[str, frozenset[str]] = {}
    helper_checking: dict[str, bool] = {}

    def calls_in(node: ast.AST, visiting: frozenset[str] = frozenset()) -> set[str]:
        """Production callables the node calls, through module-local helpers too."""
        found = set()
        for item in ast.walk(node):
            if not isinstance(item, ast.Call):
                continue
            dotted = _dotted(item.func)
            target = _target(dotted, aliases, production, tests) if dotted else None
            helper = _helper_name(item.func)
            if target:
                found.add(target)
            elif helper in helpers and helper not in visiting:
                if helper not in helper_targets:
                    helper_targets[helper] = frozenset(calls_in(helpers[helper], visiting | {helper}))
                found |= helper_targets[helper]
        return found

    def checks(name: str, visiting: frozenset[str] = frozenset()) -> bool:
        if name not in helpers or name in visiting:
            return False
        if name not in helper_checking:
            helper_checking[name] = any(
                isinstance(item, (ast.Assert, ast.Raise))
                or (isinstance(item, ast.Call) and (_is_check_call(item) is not None or (
                    _helper_name(item.func) is not None and checks(_helper_name(item.func), visiting | {name}))))
                for item in ast.walk(helpers[name]))
        return helper_checking[name]

    out = ModuleScan()
    for name, func in _test_functions(tree):
        body = _strip_doc(func.body)
        whole = ast.Module(body=body, type_ignores=[])
        # What each local name carries from production, so `result = f(); assert result` reaches f.
        carried: dict[str, set[str]] = defaultdict(set)
        for _ in range(2):
            for item in ast.walk(whole):
                pairs = []
                if isinstance(item, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and item.value is not None:
                    for target in (item.targets if isinstance(item, ast.Assign) else [item.target]):
                        pairs.append((target, item.value))
                elif isinstance(item, (ast.With, ast.AsyncWith)):
                    pairs.extend((w.optional_vars, w.context_expr) for w in item.items if w.optional_vars)
                elif isinstance(item, (ast.For, ast.AsyncFor)):
                    pairs.append((item.target, item.iter))
                for target, value in pairs:
                    reached = calls_in(value) | {t for n in _names(value) for t in carried.get(n, ())}
                    for bound in _names(target):
                        carried[bound] |= reached

        def checked(node: ast.AST) -> set[str]:
            return calls_in(node) | {t for n in _names(node) for t in carried.get(n, ())}

        kinds, reasons, asserted = [], [], set()
        swallowed = False
        for item in ast.walk(whole):
            if isinstance(item, ast.Assert):
                kinds.append(_assert_kind(item.test))
                reasons.append(_assert_reason(item.test, constants, truthy))
                asserted |= checked(item.test)
            elif isinstance(item, ast.Raise):
                kinds.append("raise")
                reasons.append(None)
            elif isinstance(item, (ast.With, ast.AsyncWith)) and any(
                    isinstance(w.context_expr, ast.Call) and _call_name(w.context_expr.func) in ("raises", "warns")
                    for w in item.items):
                asserted |= calls_in(ast.Module(body=item.body, type_ignores=[]))
            elif isinstance(item, ast.Call):
                check = _is_check_call(item)
                helper = _helper_name(item.func)
                if check is None and helper is not None and checks(helper):
                    check = "helper"
                if check:
                    kinds.append(check)
                    reasons.append(None)
                    asserted |= checked(item)
            elif isinstance(item, ast.Try) and any(_swallows(h) for h in item.handlers):
                inner = ast.Module(body=item.body, type_ignores=[])
                if any(isinstance(n, (ast.Assert, ast.Call)) for n in ast.walk(inner)):
                    swallowed = True
        never_fail = []
        if not kinds:
            never_fail.append(NO_ASSERTION)
        elif all(r is not None for r in reasons):
            never_fail.append(TAUTOLOGY if TAUTOLOGY in reasons else CONSTANT)
        if swallowed:
            never_fail.append(CATCH_ALL)
        literals = tuple(repr(n.value) for n in ast.walk(whole) if isinstance(n, ast.Constant))
        out.functions.append(TestFunction(
            module=module, name=name, line=func.lineno,
            targets=frozenset(calls_in(whole)), checked=frozenset(asserted),
            kinds=tuple(kinds), assertions=len(kinds), never_fail=never_fail,
            body_dump="\n".join(ast.dump(stmt) for stmt in body),
            skeleton="\n".join(ast.dump(_Masked().visit(copy.deepcopy(stmt))) for stmt in body),
            literals=literals, parametrized=_parametrized(func),
        ))
    return out


@dataclass
class Suspicions:
    duplicates: dict[str, list[dict]]
    series: dict[str, list[dict]]


def _overlap(a: tuple, b: tuple) -> float:
    left, right = set(a), set(b)
    return len(left & right) / len(left | right) if left | right else 1.0


def cross_module(scans: dict[str, ModuleScan]) -> Suspicions:
    """Duplicate and example-series suspicions over every scanned function."""
    functions = [f for s in scans.values() for f in s.functions]
    duplicates: dict[str, list[dict]] = defaultdict(list)

    by_body: dict[str, list[TestFunction]] = defaultdict(list)
    for f in functions:
        if f.body_dump:
            by_body[f.body_dump].append(f)
    marked = set()
    for group in by_body.values():
        if len(group) > 1:
            for f in group:
                partners = [g.node_id for g in group if g is not f]
                marked.add(f.node_id)
                duplicates[f.module].append({"function": f.name, "line": f.line, "kind": IDENTICAL_BODY,
                                             "partners": partners[:PARTNERS_SHOWN], "partner_count": len(partners)})

    by_check: dict[tuple, list[TestFunction]] = defaultdict(list)
    for f in functions:
        if f.checked and f.kinds and not f.never_fail:
            by_check[(f.checked, frozenset(f.kinds))].append(f)
    for (targets, kinds), group in by_check.items():
        if len({f.module for f in group}) < 2:
            continue
        for f in group:
            if f.node_id in marked:
                continue
            partners = [g.node_id for g in group
                        if g.module != f.module and _overlap(f.literals, g.literals) >= DUPLICATE_MIN_LITERAL_OVERLAP]
            if partners:
                duplicates[f.module].append({"function": f.name, "line": f.line, "kind": SAME_TARGET_SAME_CHECK,
                                             "targets": sorted(targets), "checks": sorted(kinds),
                                             "partners": partners[:PARTNERS_SHOWN], "partner_count": len(partners)})

    series: dict[str, list[dict]] = defaultdict(list)
    for module, s in scans.items():
        by_shape: dict[tuple, list[TestFunction]] = defaultdict(list)
        for f in s.functions:
            if f.checked and f.kinds and not f.parametrized:
                by_shape[(f.checked, f.skeleton)].append(f)
        for (targets, _), group in sorted(by_shape.items(), key=lambda kv: (-len(kv[1]), kv[1][0].line)):
            if len(group) >= SERIES_MIN_FUNCTIONS and len({f.literals for f in group}) > 1:
                series[module].append({"targets": sorted(targets), "checks": list(group[0].kinds),
                                       "functions": len(group), "names": [f.name for f in group]})
    return Suspicions(dict(duplicates), dict(series))
