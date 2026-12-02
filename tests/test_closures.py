"""process_album's callbacks run after it returned. One it can return before defining a helper
used by a callback raised NameError there, and the album got no Discogs tags at all (every album
moved to the release its disc ID is on: it loads with no files, and returned early)."""

import ast
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / '__init__.py'


def _own_returns(func: ast.FunctionDef) -> list[int]:
    """Lines of FUNC's own `return`s (not its nested functions')."""
    out, todo = [], list(func.body)
    while todo:
        n = todo.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(n, ast.Return):
            out.append(n.lineno)
        todo.extend(ast.iter_child_nodes(n))
    return sorted(out)


def _late_names(func: ast.FunctionDef) -> list[str]:
    """Names a nested function defined before one of process_album's own `return`s reads, but
    which are bound only after that return (unbound when it returns there)."""
    bound = {}
    for n in ast.walk(func):
        if isinstance(n, ast.FunctionDef) and n is not func:
            bound.setdefault(n.name, n.lineno)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            bound.setdefault(n.id, n.lineno)
    nested = [n for n in ast.walk(func) if isinstance(n, ast.FunctionDef) and n is not func]
    out = set()
    for ret in _own_returns(func):
        late = {k for k, line in bound.items() if line > ret}
        for fn in (n for n in nested if n.lineno < ret):
            reads = {x.id for x in ast.walk(fn) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load)}
            own = ({x.id for x in ast.walk(fn) if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Store)}
                   | {a.arg for a in ast.walk(fn) if isinstance(a, ast.arg)}
                   | {f.name for f in ast.walk(fn) if isinstance(f, ast.FunctionDef)})
            out |= {f'{fn.name} reads {name} (bound after the return at line {ret})'
                    for name in (reads - own) & late}
    return sorted(out)


def _calls_before_def(func: ast.FunctionDef) -> list[str]:
    """Calls FUNC makes itself (not inside its nested functions) to one of its nested functions
    defined further down: unbound when the call runs (process_album called _album_only for a moved
    album before defining it, 0.17.14)."""
    defs = {n.name: n.lineno for n in func.body if isinstance(n, ast.FunctionDef)}
    out, todo = [], list(func.body)
    while todo:
        n = todo.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and defs.get(n.func.id, 0) > n.lineno:
            out.append(f'{n.func.id} called at line {n.lineno}, defined at {defs[n.func.id]}')
        todo.extend(ast.iter_child_nodes(n))
    return sorted(out)


class Closures(unittest.TestCase):
    def test_no_nested_function_is_called_before_its_definition(self):
        found = []
        for path in sorted(SRC.parent.glob('*.py')):
            for func in ast.walk(ast.parse(path.read_text())):
                if isinstance(func, ast.FunctionDef):
                    found += [f'{path.name} {func.name}: {x}' for x in _calls_before_def(func)]
        self.assertEqual(found, [])

    def test_no_callback_reads_a_name_bound_after_an_early_return(self):
        found = []
        for path in sorted(SRC.parent.glob('*.py')):
            for func in ast.walk(ast.parse(path.read_text())):
                if isinstance(func, ast.FunctionDef):
                    found += [f'{path.name} {func.name}: {x}' for x in _late_names(func)]
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()
