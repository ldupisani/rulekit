"""Compile finite, non-recursive productions. Only lexical atoms use regular expressions."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from itertools import product
import re


TOKEN = re.compile(
    r"""'(?:[^'\n]*)'|"[^"\n]*"|\d{4}-\d{2}-\d{2}|\d+:\d+|\d+(?:\.\d+)?|[^\W\d_]+\w*|[^\s]"""
)
ATOMS = {
    "num",
    "quoted",
    "date",
    "pair",
    "symbol",
    "integer",
    "span",
    "series",
    "set",
    "indexed",
    "formula",
    "name",
}


@dataclass(frozen=True)
class Production:
    key: str
    sequence: tuple[str, ...]
    dependent: bool
    rule_id: str
    operators: tuple[str, ...] = ()
    priority: int = 0

    @property
    def slots(self):
        return dict(token.split(":", 1) for token in self.sequence if ":" in token)

    def operation(self, fields):
        # Only operator slots can distinguish operations. Never use a value,
        # variable name or operand spelling to manufacture an identity.
        for slot in self.operators:
            if slot in fields:
                return fields[slot]
        return self.key

    def identity(self, fields):
        # Stable under reordering and independent of the sampler or review ledger.
        shape = " ".join(self.sequence)
        digest = sha256(shape.encode()).hexdigest()[:12]
        return f"{self.operation(fields)}.{digest}"


@dataclass(frozen=True)
class Notation:
    terms: dict
    symbols: dict
    declarations: dict
    requests: dict
    readers: dict
    suppliers: dict[str, str]
    shared: frozenset[str]
    sources: dict
    contexts: dict
    antecedents: dict
    shapes: dict
    clarifications: dict
    conventions: dict
    spelling: dict
    domains: dict
    generation: dict

    def excluding(self, name):
        from dataclasses import replace

        def filtered(table):
            return {
                word: tuple(rule for rule in items if rule.rule_id != name)
                for word, items in table.items()
            }

        if any(reader.id == name for reader in self.readers.values()):
            return replace(
                self,
                requests=filtered(self.requests),
                readers={k: r for k, r in self.readers.items() if r.id != name},
            )
        if name in self.suppliers.values():
            return replace(
                self,
                declarations=filtered(self.declarations),
                suppliers={k: v for k, v in self.suppliers.items() if v != name},
            )
        return self


def compile_notation(documents, rules, asks, categories):
    if not documents:
        if any(
            t.syntax
            for rule in (*rules, *asks)
            for seq in rule.match.values()
            for t in seq
            if hasattr(t, "syntax")
        ):
            raise ValueError("typed spans require notation definitions")
        return None
    terms, fragments, sources, antecedents, shapes = {}, {}, {}, {}, {}
    clarifications = {}
    conventions = {}
    domains, generation, spelling, operations = {}, {}, {}, {}
    symbols = {}
    for doc in documents:
        for group, members in doc.terms.items():
            table = terms.setdefault(group, {})
            for role, forms in members.items():
                for form in forms.split("|"):
                    sensitive = form.startswith("!")
                    form = form.removeprefix("!")
                    words = tuple(TOKEN.findall(form.casefold()))
                    if sensitive:
                        symbols.setdefault((group, words), set()).add(tuple(TOKEN.findall(form)))
                    if not words or table.setdefault(words, role) != role:
                        raise ValueError(f"ambiguous notation term {form!r} in {group}")
        for name, options in doc.fragments.items():
            if name in fragments:
                raise ValueError(f"duplicate notation fragment {name}")
            fragments[name] = options
        for target, declarations in (
            (operations, doc.operation_fields),
            (spelling, doc.spelling),
            (domains, doc.domains),
            (generation, doc.generation),
            (conventions, doc.conventions),
            (clarifications, doc.clarifications),
            (sources, doc.sources),
            (antecedents, doc.antecedents),
            (shapes, doc.shapes),
        ):
            if target.keys() & declarations.keys():
                raise ValueError("duplicate notation scope declaration")
            target.update(declarations)

    def expand(pattern, path=()):
        choices = []
        for item in pattern.split():
            if item.startswith("$") and len(item) > 1:
                key = item[1:]
                if key in path or key not in fragments:
                    raise ValueError(f"cyclic or missing notation fragment {key}")
                choices.append([v for p in fragments[key] for v in expand(p, (*path, key))])
            else:
                if ":" in item:
                    kind = item.split(":", 1)[1]
                    if kind.startswith("@") and kind[1:] not in categories:
                        raise ValueError(f"unknown operand category {kind}")
                    if kind not in terms and kind not in ATOMS and not kind.startswith("@"):
                        raise ValueError(f"undeclared operand category {kind}")
                choices.append([(item,)])
        for seq in product(*choices):
            yield sum(seq, ())

    def build(tables, *, requests=False):
        index = {}
        owners = {}
        for table in tables:
            for key, forms in table.items():
                operators = tuple(operations.get(key, ("action",))) if requests else ()
                priority = 0
                for pattern in forms:
                    dependent = pattern.startswith("+ ")
                    for seq in expand(pattern.removeprefix("+ ")):
                        # A fixed output field or a slot rename cannot
                        # disambiguate an otherwise identical surface.
                        signature = tuple(
                            ":" + t.split(":", 1)[1] if ":" in t else t
                            for t in seq
                            if "=" not in t or t == "="
                        )
                        if not signature:
                            raise ValueError(f"{key}: an operand span must consume input")
                        prior = owners.setdefault(signature, key)
                        if prior != key:
                            raise ValueError(f"duplicate operand syntax for {prior} and {key}")
                        first = next(t for t in seq if "=" not in t or t == "=")
                        prefixes = ("*",) if ":" in first else first.split("|")
                        owner = readers[key].id if requests else suppliers[key]
                        item = Production(key, seq, dependent, owner, operators, priority)
                        priority += 1
                        for prefix in prefixes:
                            index.setdefault(prefix, []).append(item)
        return index

    def patterns(items, key):
        entries = {}
        for rule in items:
            seq = rule.match.get(key) or ()
            for token in seq:
                if not token.syntax:
                    continue
                if len(seq) != 1 or token.slot in entries:
                    raise ValueError(f"{rule.id}: syntax needs one distinct, complete span")
                if key == "sentence" and (
                    len(rule.emits) != 1
                    or rule.emits[0].fact != "declaration"
                    or rule.emits[0].fields.get("kind") != token.slot
                ):
                    raise ValueError(f"{rule.id}: expected the matching declared operand kind")
                entries[token.slot] = token.syntax
        return entries

    declarations = patterns(rules, "sentence")
    suppliers = {
        r.match["sentence"][0].slot: r.id
        for r in rules
        if r.match.get("sentence") and r.match["sentence"][0].syntax
    }
    requests = patterns(asks, "question")
    readers = {a.match["question"][0].slot: a for a in asks if a.match["question"][0].syntax}
    for key, reader in readers.items():
        if reader.resolves != {"consumer": "calculation", "operation": key}:
            raise ValueError(f"{reader.id}: expected matching operand operation")
    kinds = set(declarations)
    contexts = {}
    for name, items in sources.items():
        if not items:
            raise ValueError(f"no admissible sources for {name}")
        groups = items if isinstance(items[0], list) else [items]
        contexts[name] = tuple(frozenset(group) for group in groups)
    sources = {name: frozenset().union(*groups) for name, groups in contexts.items()}
    if not operations.keys() <= readers.keys():
        raise ValueError("Unknown operation field family")
    if not clarifications.keys() <= sources.keys():
        raise ValueError("unknown clarification operation")
    if (
        set(readers) != set(sources)
        or {k for accepted in sources.values() for k in accepted} != kinds
    ):
        raise ValueError("notation operations and sources must cover each other")
    if not (set(antecedents) | set(antecedents.values())) <= kinds:
        raise ValueError("unknown antecedent kind")
    if any(original.casefold() != display.casefold() for original, display in spelling.items()):
        raise ValueError("Notation spelling may only change letter case")
    grammar = Notation(
        terms,
        symbols,
        build([declarations]),
        build([requests], requests=True),
        readers,
        suppliers,
        frozenset(
            r.match["sentence"][0].slot
            for r in rules
            if r.overlapping and r.match.get("sentence") and r.match["sentence"][0].syntax
        ),
        sources,
        contexts,
        antecedents,
        shapes,
        clarifications,
        conventions,
        spelling,
        {key: tuple(map(str, values)) for key, values in domains.items()},
        {},
    )
    if generation:
        from .notation_plans import compile_plans

        grammar.generation.update(compile_plans(grammar, generation))
    return grammar
