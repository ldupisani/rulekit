"""Compile finite, non-recursive productions. Only lexical atoms use regular expressions."""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from itertools import product
import re

from .notation_roles import compile_role, participant_forms


TOKEN = re.compile(
    r"""'(?:[^'\n]*)'|"[^"\n]*"|\d{4}-\d{2}-\d{2}|\d+:\d+|\d+(?:\.\d+)?|[^\W\d_]+\w*|[^\s]"""
)
ATOMS = {
    "num",
    "unsigned",
    "quoted",
    "date",
    "pair",
    "symbol",
    "integer",
    "ordinal",
    "span",
    "series",
    "set",
    "indexed",
    "partialIndex",
    "formula",
    "scalar",
    "species",
    "relation",
    "name",
    "label",
}


@dataclass(frozen=True)
class Production:
    key: str
    sequence: tuple[str, ...]
    dependent: bool
    rule_id: str
    operators: tuple[str, ...] = ()
    priority: int = 0
    pattern: str = ""
    origins: tuple[tuple[str, ...], ...] = ()
    surface: tuple[str, ...] = ()
    omissions: tuple[tuple[int, str], ...] = ()

    def components(self, grammar):
        """Expose the actual alternatives, including terms nested in fragments."""
        for i, token in enumerate(self.sequence):
            forms = []
            category = None
            categories = ()
            term_source = None
            grammatical = grammar.roles.get(token)
            if grammatical:
                kind = "category" if grammatical.kind == "present" else "grammar"
                roles = {grammatical.kind}
                categories = grammatical.categories
                category = categories[0] if len(categories) == 1 else None
                forms = [
                    {
                        "surface": word,
                        "value": word,
                        "source": "category" if kind == "category" else grammatical.kind,
                        "case_sensitive": False,
                    }
                    for word in grammatical.words
                ]
            elif ":" in token:
                role = token.split(":", 1)[1]
                if role.startswith("@"):
                    kind = "category"
                    category = role[1:]
                elif role in grammar.terms:
                    kind = "term"
                    categories = grammar.term_categories.get(role, ())
                    category = categories[0] if len(categories) == 1 else None
                    term_source = grammar.term_source(role)
                    for words, value in grammar.terms[role].items():
                        exact = grammar.symbols.get((role, words))
                        for spelling in sorted(exact or [words]):
                            forms.append(
                                {
                                    "surface": " ".join(spelling),
                                    "value": value,
                                    "source": "symbol" if exact else term_source,
                                    "case_sensitive": bool(exact),
                                }
                            )
                else:
                    kind = "operand"
            elif token.startswith("~") and "." in token:
                table, value = token[1:].split(".", 1)
                kind = "number"
                term_source = grammar.term_source(table)
                for surface in grammar.surfaces[token]:
                    forms.append(
                        {
                            "surface": surface,
                            "value": value,
                            "source": term_source,
                            "case_sensitive": False,
                        }
                    )
            elif token.startswith(("@", "~")):
                kind = "category"
                category = token[1:]
                for surface in grammar.surfaces.get(token, ()):
                    forms.append(
                        {
                            "surface": surface,
                            "value": surface,
                            "source": "category",
                            "case_sensitive": False,
                        }
                    )
            elif "=" in token and token != "=":
                kind = "assignment"
            elif any(c.isalpha() for c in token):
                roles = {grammar.skeleton.get(w) for w in token.split("|")}
                kind = "grammar"
            else:
                kind = "symbol"
            yield {
                "token": token,
                "kind": kind,
                "fragments": list(self.origins[i]),
                "grammar": sorted(roles) if grammatical or kind == "grammar" else [],
                "category": category,
                "categories": list(categories or ([category] if category else [])),
                "term_source": term_source,
                "forms": forms,
            }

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
        # Exact gates denote a finite surface language. Renaming their
        # category alone does not invalidate an unchanged reviewed surface.
        shape = " ".join(self.surface or self.sequence)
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
    skeleton: dict
    term_categories: dict
    gate_examples: dict
    units: dict
    unit_symbols: dict
    models: dict
    formal_terms: frozenset
    coordinations: frozenset[tuple[str, ...]]
    operation_terms: dict[str, tuple[str, ...]]
    number_terms: dict[str, str]
    letter_terms: frozenset[str]
    structural_terms: frozenset[str]
    surfaces: dict[str, tuple[str, ...]]
    ordinal_endings: dict[str, str]
    roles: dict
    participants: dict
    definite: str
    possessive: str

    def ordinal(self, digits):
        for length in (2, 1):
            if digits[-length:] in self.ordinal_endings:
                return digits + self.ordinal_endings[digits[-length:]]
        return digits + self.ordinal_endings["default"]

    def term_source(self, role):
        if role in self.number_terms:
            return self.number_terms[role]
        if role in self.term_categories:
            return "category"
        if role in self.letter_terms:
            return "letter"
        if role in self.structural_terms:
            return "grammar"
        return "physical"

    def category_roles(self, p):
        for role in self.operation_terms.get(p.key, ()):
            for cat in self.term_categories.get(role, ()):
                yield "consumer", cat
        for token in p.sequence:
            slot, _, kind = token.partition(":")
            if token in self.roles:
                for category in self.roles[token].categories:
                    yield self.roles[token].kind, category
            elif token.startswith(("@", "~")) and "." not in token:
                yield "gate", token[1:]
            elif kind.startswith("@"):
                yield slot, kind[1:]
            elif kind in self.term_categories:
                for category in self.term_categories[kind]:
                    yield slot, category

    def productions(self):
        for index in (self.declarations, self.requests):
            yield from dict.fromkeys(p for group in index.values() for p in group)

    def audit(self, rule_id=None):
        planned = {
            part.production
            for plans in self.generation.values()
            for plan in plans
            for part in (*plan.steps, *plan.locals, plan.question)
        }
        for p in self.productions():
            if rule_id is None or p.rule_id == rule_id:
                yield {
                    "rule": p.rule_id,
                    "pattern": p.pattern,
                    "dependent": p.dependent,
                    "planned": p in planned,
                    "antecedent": self.antecedents.get(p.key),
                    "operation_terms": list(self.operation_terms.get(p.key, ())),
                    "omissions": [{"before": i, "role": role} for i, role in p.omissions],
                    "components": list(p.components(self)),
                }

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


def _structural_marker(role, word, lexicon, members):
    if role == "copula":
        return any(word in members.get(k, ()) for k in ("copula", "copular_infinitive"))
    senses = {
        "article": {"article"},
        "interrogative": {"interrogative", "conjunction", "wh_which"},
        "pronoun": {"pronoun", "article", "existential", "complementizer"},
        "auxiliary": {"modal", "auxiliary"},
        "connector": {"conjunction", "preposition", "particle", "rate"},
        "particle": {"particle"},
        "negator": {"negator"},
        "quantifier": {"quantifier"},
    }
    return word in lexicon and senses[role].intersection(lexicon[word].senses)


def compile_notation(
    documents,
    rules,
    asks,
    categories,
    members=None,
    *,
    physics=(),
    chemistry=(),
    affine=None,
    lexicon=None,
    plurals=None,
    numbers=None,
    multipliers=None,
    grammatical_roles=None,
):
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
    omissions = {}
    symbols = {}
    skeleton, term_categories, gate_examples, surfaces = {}, {}, {}, {}
    letter_terms, structural_terms, unit_symbols = set(), set(), {}
    preferred, ordinal_endings, operation_terms, number_terms = {}, {}, {}, {}
    for doc in documents:
        for role, words in doc.skeleton.items():
            for word in words:
                if (
                    not word.isalpha()
                    or skeleton.setdefault(word, role) != role
                    or not _structural_marker(role, word, lexicon or {}, members or {})
                ):
                    raise ValueError(f"invalid grammatical marker {word}")
        letter_terms.update(doc.letter_terms)
        structural_terms.update(doc.structural_terms)
        for group, entries in doc.terms.items():
            table = terms.setdefault(group, {})
            for role, forms in entries.items():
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
            (omissions, doc.article_omissions),
            (number_terms, doc.number_terms),
            (operation_terms, doc.operation_terms),
            (unit_symbols, doc.unit_symbols),
            (ordinal_endings, doc.ordinal_endings),
            (term_categories, doc.term_categories),
            (preferred, doc.preferred_gates),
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

    from .physical import scientific_terms

    units, models = scientific_terms(physics, chemistry, affine, terms, symbols)
    # Unit symbols and phase markers have their own typed, case-sensitive
    # definitions. Their spellings cannot be extended through a terms table.
    formal_terms = set(terms) - {key for doc in documents for key in doc.terms}

    term_categories = {
        key: (cats,) if isinstance(cats, str) else tuple(cats)
        for key, cats in term_categories.items()
    }
    classified = [*number_terms, *term_categories, *letter_terms, *structural_terms, *formal_terms]
    if len(classified) != len(set(classified)) or set(classified) != set(terms):
        raise ValueError(
            f"unclassified or multiply owned notation terms {set(classified) ^ set(terms)}"
        )
    if not unit_symbols.keys() <= term_categories.keys():
        raise ValueError("unit symbols require a lexical term category")
    plurals = plurals or {}
    for name, table in terms.items():
        if name in formal_terms:
            continue
        cats = term_categories.get(name, ())
        if any(not (members or {}).get(cat) for cat in cats):
            raise ValueError(f"unknown notation term category for {name}")
        for words, value in table.items():
            surface = " ".join(words)
            exact = symbols.get((name, words))
            if exact:
                unit = units.get(unit_symbols.get(name, {}).get(value))
                if not unit or not exact <= {tuple(TOKEN.findall(sym)) for sym in unit.symbols}:
                    raise ValueError(f"unclassified unit symbol {name} {surface}")
            elif name in number_terms:
                values = numbers if number_terms[name] == "cardinal" else multipliers
                if not value.isdecimal() or (values or {}).get(surface) != int(value):
                    raise ValueError(f"invalid number term {surface} for {value}")
            elif name in letter_terms:
                if len(surface) != 1 or not surface.isalpha():
                    raise ValueError(f"expected one letter in {name}")
            elif name in structural_terms:
                if surface not in skeleton:
                    raise ValueError(f"unclassified grammatical term {surface}")
            elif any(ch.isalpha() for ch in surface) and not any(
                surface in members[cat] or plurals.get(surface) in members[cat] for cat in cats
            ):
                raise ValueError(f"notation term {name} needs lexical membership for {surface!r}")
    if ordinal_endings and (
        "default" not in ordinal_endings
        or any(
            (digit != "default" and not re.fullmatch(r"[0-9]{1,2}", digit))
            or not re.fullmatch(r"[^\W\d_]{1,3}", suffix)
            for digit, suffix in ordinal_endings.items()
        )
    ):
        raise ValueError("invalid ordinal endings")
    participants = participant_forms(documents, members or {}, lexicon or {})
    roles = {}
    used_fragments = set()
    used_omissions = set()

    def expand(pattern, path=()):
        choices = []
        for item in pattern.split():
            if item.startswith("$") and len(item) > 1:
                key = item[1:]
                if key in path or key not in fragments:
                    raise ValueError(f"cyclic or missing notation fragment {key}")
                used_fragments.add(key)
                choices.append([v for p in fragments[key] for v in expand(p, (*path, key))])
            else:
                if item.startswith("^") and len(item) > 1:
                    role = item.removesuffix("?")
                    if role not in roles:
                        if role.startswith("^marker."):
                            marker = (grammatical_roles or {}).get(role.partition(".")[2])
                            if (not marker or marker.kind in {"article", "binder"}
                                    or any(skeleton.get(w) != "pronoun" for w in marker.words)):
                                raise ValueError(f"unlicensed grammatical marker {role}")
                            roles[role] = marker
                        else:
                            roles[role] = compile_role(role, participants, members or {}, lexicon or {})
                    if role != item:
                        if roles[role].kind not in omissions:
                            raise ValueError(f"unlicensed article omission {item}")
                        choices.append([((role, path),), ((item, path),)])
                        continue
                elif item.startswith("~") and "." in item:
                    group, value = item[1:].split(".", 1)
                    if group not in number_terms:
                        raise ValueError(f"unknown numeric gate {item}")
                    options = tuple(" ".join(w) for w, v in terms[group].items() if v == value)
                    if not options:
                        raise ValueError(f"empty numeric gate {item}")
                    surfaces[item] = options
                elif item.startswith(("@", "~")):
                    options = (members or {}).get(item[1:])
                    if not options:
                        raise ValueError(f"unknown or empty notation gate {item}")
                    example = preferred.get(item[1:], options[0])
                    gate_examples[item] = example
                    if item.startswith("~"):
                        surfaces[item] = (example, *(w for w in options if w != example))
                elif ":" in item:
                    kind = item.split(":", 1)[1]
                    if kind == "ordinal" and not ordinal_endings:
                        raise ValueError("missing ordinal endings")
                    if kind.startswith("@") and kind[1:] not in categories:
                        raise ValueError(f"unknown operand category {kind}")
                    if kind not in terms and kind not in ATOMS and not kind.startswith("@"):
                        raise ValueError(f"undeclared operand category {kind}")
                elif item != "=" and "=" in item:
                    if (
                        not re.fullmatch(r"[a-zA-Z_]\w*=[a-zA-Z0-9_-]+", item)
                        or item == "scope=conditional"
                    ):
                        raise ValueError(f"invalid notation assignment {item}")
                elif any(
                    skeleton.get(w) in ("article", "pronoun")
                    or any((r, w) in participants for r in ("subject", "possessive"))
                    for w in item.split("|")
                ):
                    raise ValueError(f"expected grammatical role for {item}")
                elif any(c.isalpha() for c in item) and not all(
                    w in skeleton for w in item.split("|")
                ):
                    raise ValueError(f"unclassified notation language {item} in {pattern}")
                choices.append([((item, path),)])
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
                    for expanded in expand(pattern.removeprefix("+ ")):
                        missing = []
                        kept = []
                        for i, (word, path) in enumerate(expanded):
                            if word.startswith("^") and word.endswith("?"):
                                role = roles[word[:-1]].kind
                                if (
                                    i + 1 >= len(expanded)
                                    or expanded[i + 1][0] not in omissions[role]
                                ):
                                    raise ValueError(f"unlicensed article omission in {pattern}")
                                used_omissions.add((role, expanded[i + 1][0]))
                                missing.append((len(kept), role))
                            else:
                                kept.append((word, path))
                        seq, origins = zip(*kept)
                        surface = tuple(
                            "|".join(roles[t].words)
                            if t in roles
                            else "|".join(surfaces[t])
                            if t in surfaces
                            else t
                            for t in seq
                        )
                        for part in seq:
                            if part.startswith(("^reference.", "^backref.")) and (
                                not requests
                                or not dependent
                                or part.partition(".")[2] not in sources[key]
                            ):
                                raise ValueError(f"{key}: unlicensed definite reference {part}")
                        person = [t for t in seq if t in roles and roles[t].personal]
                        if len(person) > 1 or any(t.startswith(("actor:", "actor=")) for t in seq):
                            raise ValueError(f"{key}: conflicting participant roles")
                        for i, t in enumerate(seq):
                            if (
                                t in roles
                                and roles[t].kind
                                in ("indefinite", "definite", "description", "reference")
                                and (i + 1 == len(seq) or "=" in seq[i + 1] or seq[i + 1] in roles)
                            ):
                                raise ValueError(f"{key}: article without a following constituent")
                            if (
                                t in roles
                                and roles[t].kind == "present"
                                and (
                                    not i
                                    or seq[i - 1] not in roles
                                    or roles[seq[i - 1]].kind != "subject"
                                )
                            ):
                                raise ValueError(f"{key}: agreement needs an adjacent subject")
                        # A fixed output field or a slot rename cannot
                        # disambiguate an otherwise identical surface.
                        signature = tuple(
                            ":" + t.split(":", 1)[1] if ":" in t else t
                            for t in surface
                            if "=" not in t or t == "="
                        )
                        if not signature:
                            raise ValueError(f"{key}: an operand span must consume input")
                        prior = owners.setdefault(signature, key)
                        if prior != key:
                            raise ValueError(f"duplicate operand syntax for {prior} and {key}")
                        first = next(t for t in surface if "=" not in t or t == "=")
                        prefixes = (
                            ("*",)
                            if ":" in first
                            or first.startswith("@")
                            or (person and first == "|".join(roles[person[0]].words))
                            else tuple(dict.fromkeys(word.split()[0] for word in first.split("|")))
                        )
                        owner = readers[key].id if requests else suppliers[key]
                        item = Production(
                            key,
                            seq,
                            dependent,
                            owner,
                            operators,
                            priority,
                            pattern,
                            origins,
                            surface,
                            tuple(missing),
                        )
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
    if not operation_terms.keys() <= readers.keys() or any(
        not names or not set(names) <= terms.keys() for names in operation_terms.values()
    ):
        raise ValueError("unknown operation term dependency")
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
    coordinations = frozenset(tuple(row) for doc in documents for row in doc.coordinations)
    for row in coordinations:
        if (
            not 2 <= len(row) <= 6
            or not terms.get("join")
            or not any(set(row) <= group for groups in contexts.values() for group in groups)
        ):
            raise ValueError(f"invalid declaration coordination {row}")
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
        skeleton,
        term_categories,
        gate_examples,
        units,
        unit_symbols,
        models,
        frozenset(formal_terms),
        coordinations,
        {key: tuple(names) for key, names in operation_terms.items()},
        number_terms,
        frozenset(letter_terms),
        frozenset(structural_terms),
        surfaces,
        ordinal_endings,
        roles,
        participants,
        next(iter((members or {}).get("definite_article", ())), ""),
        next(iter((members or {}).get("possessive_clitic", ())), ""),
    )
    if unused := {(k, w) for k, words in omissions.items() for w in words} - used_omissions:
        raise ValueError(f"unused article omissions {unused}")
    for cat, word in preferred.items():
        if not any(k + cat in gate_examples for k in ("@", "~")) or word not in members.get(
            cat, ()
        ):
            raise ValueError(f"invalid notation generation preference for {cat}")
    if orphaned := fragments.keys() - used_fragments:
        raise ValueError(f"unreachable notation fragments {sorted(orphaned)}")
    referenced = {name for p in grammar.productions() for name in p.slots.values()}
    referenced.update(t[1:].split(".")[0] for t in surfaces if "." in t)
    referenced.update(name for names in operation_terms.values() for name in names)
    # Attachment markers are consumed before a production is selected.
    if unused := terms.keys() - formal_terms - referenced - {"condition"}:
        raise ValueError(f"unreachable notation terms {sorted(unused)}")
    if generation:
        from .notation_plans import compile_plans

        grammar.generation.update(compile_plans(grammar, generation))
    return grammar
