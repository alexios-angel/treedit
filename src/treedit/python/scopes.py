"""Which name is which in a Python text, by the scope rules of the language."""

import ast
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import NamedTuple

Binding = ast.AST  # what binds a name: an ast.Name, an alias, a def, an argument


@dataclass(eq=False)
class Scope:
    """A module, a class, a function or a comprehension: a place that can hold names."""

    kind: str
    above: "Scope | None" = None
    made: dict[str, list[Binding]] = field(default_factory=dict)  # what binds each name here
    sent: dict[str, str] = field(default_factory=dict)  # names that are `global` or `nonlocal`

    def holder(self, name: str) -> "Scope | None":
        """Return the scope that a name used here belongs to; None when no scope has it."""
        scope: Scope | None = self
        while scope is not None:
            if scope.sent.get(name) == "global":
                while scope.above is not None:
                    scope = scope.above
                return scope if name in scope.made else None
            seen = scope is self or scope.kind != "class"
            if seen and name in scope.made and name not in scope.sent:
                return scope
            scope = scope.above
        return None


class Use(NamedTuple):
    """A place where a name is written, and the scope it is looked up from."""

    node: ast.AST
    name: str
    scope: Scope


class Names(ast.NodeVisitor):
    """Every binding and every use of a name in a module."""

    def __init__(self, tree: ast.Module) -> None:
        """Walk the tree once."""
        self.module = self.here = Scope("module")
        self.uses: list[Use] = []
        self.made_by: dict[Binding, tuple[Scope, str]] = {}
        self.visit(tree)

    # ---- questions ----
    def of(self, name: str, scope: Scope | None = None) -> list[ast.AST]:
        """Return the nodes that use a name of a scope, which is the module when it is left out."""
        wanted = scope or self.module
        return [u.node for u in self.uses if u.name == name and u.scope.holder(name) is wanted]

    def bindings(self, use: Use) -> list[Binding]:
        """Return what binds the name that is used at a place."""
        scope = use.scope.holder(use.name)
        return scope.made[use.name] if scope else []

    # ---- the walk ----
    def _make(self, name: str, node: Binding, scope: Scope | None = None) -> None:
        scope = scope or self.here
        if scope.sent.get(name) == "global":
            scope = self.module
        scope.made.setdefault(name, []).append(node)
        self.made_by[node] = (scope, name)

    def _within(self, kind: str, *parts: object) -> None:
        held, self.here = self.here, Scope(kind, self.here)
        self._all(*parts)
        self.here = held

    def _all(self, *parts: object) -> None:
        for part in parts:
            if isinstance(part, ast.AST):
                self.visit(part)
            elif callable(part):
                part()
            elif isinstance(part, Iterable):
                self._all(*part)

    def _from(self, name: str) -> Scope:
        """A class body reads a name it has not bound yet from outside: `codec = codec`."""
        here = self.here
        return here.above if here.kind == "class" and here.above and name not in here.made else here

    def visit_Name(self, node: ast.Name) -> None:  # noqa: D102 -- ast calls these by their names
        if not isinstance(node.ctx, ast.Load):
            self._make(node.id, node)
        self.uses.append(Use(node, node.id, self._from(node.id)))

    def visit_Assign(self, node: ast.Assign) -> None:  # noqa: D102 -- the value is read first
        self._all(node.value, node.targets)

    def visit_Global(self, node: ast.Global) -> None:  # noqa: D102 -- called by ast
        self.here.sent.update(dict.fromkeys(node.names, "global"))

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:  # noqa: D102 -- called by ast
        self.here.sent.update(dict.fromkeys(node.names, "nonlocal"))

    def visit_alias(self, node: ast.alias) -> None:  # noqa: D102 -- called by ast
        self._make(node.asname or node.name.partition(".")[0], node)

    def _named(self, node: ast.ExceptHandler | ast.MatchAs | ast.MatchStar) -> None:
        if node.name:
            self._make(node.name, node)
        self.generic_visit(node)

    visit_ExceptHandler = visit_MatchAs = visit_MatchStar = _named

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:  # noqa: D102 -- called by ast
        if node.rest:
            self._make(node.rest, node)
        self.generic_visit(node)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:  # noqa: D102 -- called by ast
        scope = self.here
        while scope.kind == "comprehension" and scope.above:
            scope = scope.above
        self._make(node.target.id, node.target, scope)
        self.uses.append(Use(node.target, node.target.id, self.here))
        self.visit(node.value)

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda) -> None:
        a = node.args
        every = [*a.posonlyargs, *a.args, *a.kwonlyargs, *filter(None, (a.vararg, a.kwarg))]
        notes = [arg.annotation for arg in every] + [getattr(node, "returns", None)]
        self._all(getattr(node, "decorator_list", ()), a.defaults, [d for d in a.kw_defaults if d])

        def inner() -> None:
            self._annotations(notes)

            def body() -> None:
                for arg in every:
                    self._make(arg.arg, arg)
                    self.uses.append(Use(arg, arg.arg, self.here))
                self._all(node.body)

            self._within("function", body)

        self._typed(getattr(node, "type_params", ()), inner)

    def _typed(self, types: Sequence[ast.AST], inner: Callable[[], None]) -> None:
        """Walk what can see type parameters: they have a scope of their own around it."""
        if types:
            self._within("function", types, inner)
        else:
            inner()

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:  # noqa: D102 -- called by ast
        self._make(node.name, node)
        self._function(node)

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_Lambda = _function

    def visit_ClassDef(self, node: ast.ClassDef) -> None:  # noqa: D102 -- called by ast
        self._make(node.name, node)
        self._all(node.decorator_list)

        def inner() -> None:
            self._all(node.bases, node.keywords)
            self._within("class", node.body)

        self._typed(getattr(node, "type_params", ()), inner)

    def _type(self, node: ast.AST) -> None:
        self._make(getattr(node, "name", ""), node)
        self.generic_visit(node)

    visit_TypeVar = visit_ParamSpec = visit_TypeVarTuple = _type

    def visit_TypeAlias(self, node: ast.AST) -> None:  # noqa: D102 -- not in Python 3.11
        self._all(getattr(node, "name", None))
        self._within("function", getattr(node, "type_params", ()), getattr(node, "value", None))

    def _comprehension(
        self, node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp
    ) -> None:
        first, *rest = node.generators
        self.visit(first.iter)
        what = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
        self._within("comprehension", first.target, first.ifs, rest, what)

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = _comprehension

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:  # noqa: D102 -- called by ast
        self._annotations([node.annotation])
        self._all(node.value, node.target)

    def _annotations(self, notes: Iterable[ast.expr | None]) -> None:
        """Walk annotations; a name in a quoted one counts as used where the text is."""
        for note in filter(None, notes):
            self.visit(note)
            for one in ast.walk(note):
                if isinstance(one, ast.Constant) and isinstance(one.value, str):
                    try:
                        words = ast.parse(one.value.strip(), mode="eval")
                    except SyntaxError:
                        continue
                    found = [n.id for n in ast.walk(words) if isinstance(n, ast.Name)]
                    self.uses += [Use(one, name, self.here) for name in found]
