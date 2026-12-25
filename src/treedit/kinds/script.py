"""JavaScript and TypeScript, with JSX: functions, classes and their members, types, variables."""

from collections.abc import Iterable, Sequence
from typing import ClassVar

from tree_sitter import Node

from treedit.kind import Kind
from treedit.kinds import script_names
from treedit.moving import YOURS, Moved, plainly
from treedit.names import Place
from treedit.text import Part, Refused
from treedit.tree import DocAbove, ImportLines

MADE = {  # what a variable that holds one of these is called
    "arrow_function": "function",
    "function_expression": "function",
    "generator_function": "function",
    "class": "class",
}


class JavaScript(ImportLines, DocAbove):
    """A JavaScript file."""

    name = "javascript"
    endings = (".js", ".jsx", ".mjs", ".cjs")
    grammar = "tree_sitter_javascript"
    extra = "web"
    family = "javascript"
    unique = ("let", "const", "class", "enum")
    imports = ("import_statement",)
    around = ("export_statement", "ambient_declaration", "expression_statement")
    strings = ("string", "template_string")
    comments = ("comment", "html_comment")
    nodes: ClassVar = {
        "function_declaration": "function",
        "generator_function_declaration": "function",
        "function_signature": "function",
        "class_declaration": "class",
        "abstract_class_declaration": "class",
        "method_definition": "method",
        "abstract_method_signature": "method",
        "method_signature": "method",
        "field_definition": "field",
        "public_field_definition": "field",
        "property_signature": "field",
        "interface_declaration": "interface",
        "enum_declaration": "enum",
        "type_alias_declaration": "type",
        "internal_module": "namespace",
    }

    def part_of(self, node: Node, path: tuple[str, ...]) -> Part | None:
        """Return what a node is; a local variable of a function is no part."""
        if node.type == "variable_declarator":
            return self._variable(node, path)
        above = node.parent.type if node.parent else ""
        if above == "object_type" and node.type in ("method_signature", "property_signature"):
            return None  # in a type written in place, such as ({ size }: { size: number })
        part = super().part_of(node, path)
        return self._signed(part, node) if part else None

    def _variable(self, node: Node, path: tuple[str, ...]) -> Part | None:
        name, value, line = node.child_by_field_name("name"), self._value(node), node.parent
        if not name or name.type != "identifier" or not line:
            return None
        whole = self.whole(line)
        made = MADE.get(value.type, "") if value else ""
        if not made and whole.parent and whole.parent.type != "program":
            return None
        alone = sum(child.type == node.type for child in line.named_children) == 1
        what, said = made or self.source(line)[:5].split()[0], (*path, self.source(name))
        start, end = self.edges(whole if alone else node)
        if value is None:
            return Part(said, what, start, end)
        if body := value.child_by_field_name("body") if made else None:
            if body.type in ("statement_block", "class_body"):
                edges = self.edges(body)
                part = Part(said, what, start, end, inside=(edges[0] + 1, edges[1] - 1))
                return self._signed(part, value)
            return self._signed(Part(said, what, start, end, self.edges(body)), value)
        return Part(said, what, start, end, self.edges(value), about=self.short(value))

    @staticmethod
    def _value(node: Node) -> Node | None:
        return node.child_by_field_name("value")

    def _signed(self, part: Part, node: Node) -> Part:
        fields = ("parameters", "parameter", "return_type")
        found = [self.short(one) for field in fields if (one := node.child_by_field_name(field))]
        if not found:
            return part
        return Part(
            part.path, part.what, part.start, part.end, part.value, part.inside, "".join(found)
        )

    def name_of(self, node: Node) -> str:
        """Return the name; the grammar calls it `property` in a JavaScript field."""
        named = node.child_by_field_name("property")
        return self.source(named).strip("\"'") if named else super().name_of(node)

    def word_of(self, node: Node) -> str:
        """Tell the words between JSX tags too."""
        return "text" if node.type == "jsx_text" else super().word_of(node)

    def places(self, name: str, others: Sequence[Kind]) -> Iterable[Place]:
        """Give the places by the scope rules, and through `import` and `export`."""
        able = [doc for doc in others if isinstance(doc, JavaScript)]
        return script_names.places(self, name, able)

    def moved(self, part: Part, there: Kind, into: Part, others: Sequence[Kind]) -> Moved:
        """Move the text alone; refused where the other file has the name, such as by an import."""
        del others
        if there is not self and not into.path and isinstance(there, JavaScript):
            made = script_names.Scopes(there).made.get(there.root.id, {}).get(part.name)
            if made:
                file = there.path.name if there.path else "the text"
                line = made[0].start_point[0] + 1
                raise Refused(f"{file} has a {part.name} already (line {line})")
        return Moved(plainly(self, part, there, into), (YOURS,))


class TypeScript(JavaScript):
    """A TypeScript file."""

    name = "typescript"
    endings = (".ts", ".mts", ".cts")
    grammar = "tree_sitter_typescript:language_typescript"


class Tsx(JavaScript):
    """A TypeScript file with JSX in it."""

    name = "tsx"
    endings = (".tsx",)
    grammar = "tree_sitter_typescript:language_tsx"
