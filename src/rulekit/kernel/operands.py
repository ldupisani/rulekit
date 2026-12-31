"""Read closed notation spans with source offsets. No bindings survive a solve."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import re

from ..data.notation import TOKEN
from .model import Fact, Reading, Word
from . import deixis, formal


@dataclass(frozen=True)
class Declaration(Fact):
    kind: str
    start: int
    end: int
    fields: tuple[tuple[str, str], ...]
    spans: tuple[tuple[str, int, int], ...]

    def key(self):
        return ("declaration", self.kind, self.provenance.sentence)


@dataclass(frozen=True)
class Parsed:
    kind: str
    fields: tuple
    spans: tuple
    start: int
    end: int
    form: str = field(compare=False)
    components: tuple = field(default=(), compare=False)

    omissions: tuple = field(default=(), compare=False)

    def shifted(self, offset):
        """Translate a sentence-local match into document coordinates."""
        return replace(
            self,
            start=self.start + offset,
            end=self.end + offset,
            spans=tuple((k, a + offset, b + offset) for k, a, b in self.spans),
            components=tuple((k, a + offset, b + offset) for k, a, b in self.components),
        )


def numeric_list(raw, reg):
    """Only a complete list can claim a series operand, never a following clause."""
    for (word,) in reg.notation.terms["join"]:
        raw = re.sub(rf",?\s+{re.escape(word)}\s+(?=[+-]?[0-9.]+$)", ",", raw, flags=re.I)
    parts = [s.strip() for s in raw.split(",")]
    if all(re.fullmatch(r"[+-]?\d{1,20}(?:\.\d{1,12})?", v) for v in parts):
        return tuple(parts)
    return ()


def _atoms(kind, pos, tokens, folded, source, reg):
    raw = tokens[pos].group()

    def lexical(words):
        return folded[pos : pos + len(words)] == words and not any(
            getattr(t, "math", False) for t in tokens[pos : pos + len(words)]
        )

    if kind in reg.notation.roles:
        role = reg.notation.roles[kind]
        if role.personal:
            from .notation_participants import personal_forms

            yield from personal_forms(tokens, pos, role, reg)
        elif folded[pos] in role.words:
            yield pos + 1, folded[pos]
    elif kind in reg.notation.terms:
        for words, value in reg.notation.terms[kind].items():
            spellings = reg.notation.symbols.get((kind, words))
            if spellings or folded[pos : pos + len(words)] == words:
                # An ordinary lexical term cannot
                # become a math symbol just by enclosing it in markup.
                if not spellings and not lexical(words):
                    continue
                if (
                    spellings
                    and tuple(m.group() for m in tokens[pos : pos + len(words)]) not in spellings
                ):
                    continue
                yield pos + len(words), value
    elif kind == "scalar":
        # Stop before a unit or the following clause. Never treat a partial
        # number as an independent operand when an expression is malformed.
        if not raw[0].isdecimal() and raw not in ("-", "+", "(", "÷"):
            return
        words = []
        for i in range(pos, min(pos + 32, len(tokens))):
            word = tokens[i].group()
            if not (
                word in ("-", "+", "*", "/", "^", "(", ")", "÷", "{", "}")
                or re.fullmatch(r"\d{1,24}(?:\.\d{1,20})?", word)
            ):
                break
            words.append(word)
        try:
            value, _ = formal.expression(words).monomial(())
            if max(value.numerator.bit_length(), value.denominator.bit_length()) > 256:
                return
        except (ValueError, ArithmeticError):
            return
        yield pos + len(words), str(value)
    elif kind == "species":
        for name, formula in reg.chemical_formulas.items():
            parts = tuple(name.split())
            if lexical(parts):
                yield pos + len(parts), name
            if raw == formula and list(reg.chemical_formulas.values()).count(formula) == 1:
                yield pos + 1, name
    elif kind == "relation":
        # A following unit request belongs to the host. Try complete equation
        # prefixes and require the host to consume the rest of the sentence.
        words = []
        for i in range(pos, min(pos + 64, len(tokens))):
            words.append(tokens[i].group())
            if "=" not in words or words[-1] == "=":
                continue
            for key, model in reg.notation.models.items():
                try:
                    if model.recognizes(words):
                        yield i + 1, key
                except (ValueError, ArithmeticError):
                    continue
    elif kind.startswith("~"):
        for phrase in reg.notation.surfaces[kind]:
            parts = tuple(phrase.split())
            if lexical(parts):
                yield pos + len(parts), phrase
    elif kind.startswith("@"):
        lemma = reg.plural_to_singular.get(folded[pos], folded[pos])
        if reg.word_in_category(lemma, kind[1:]):
            yield pos + 1, lemma
        if kind in reg.notation.gate_examples:
            for phrase in reg.category_members.get(kind[1:], ()):
                if " " in phrase:
                    parts = tuple(phrase.split())
                    if lexical(parts):
                        yield pos + len(parts), phrase
    elif kind == "set" and raw in ("{", "∅"):
        depth = 0
        for i in range(pos, len(tokens)):
            depth += int(folded[i] == "{") - int(folded[i] == "}")
            if depth == 0:
                yield i + 1, source[tokens[pos].start() : tokens[i].end()]
                break
    elif kind == "series":
        candidate = source[tokens[pos].start() : tokens[-1].end()]
        if numeric_list(candidate, reg):
            yield len(tokens), candidate
    elif kind == "span":
        for end in range(pos + 1, len(tokens) + 1):
            yield end, source[tokens[pos].start() : tokens[end - 1].end()]
    elif kind == "ordinal":
        if (
            pos + 1 < len(tokens)
            and raw.isdecimal()
            and len(raw) <= 32
            and not getattr(tokens[pos], "math", False)
            and lexical((raw, reg.notation.ordinal(raw)[len(raw) :]))
            and not getattr(tokens[pos + 1], "math", False)
        ):
            yield pos + 2, raw
    elif kind in ("num", "integer", "unsigned"):
        if kind == "unsigned" and raw in ("-", "+", "−"):
            return
        start = pos + int(raw in ("-", "+", "−"))
        if start < len(tokens):
            digits = tokens[start].group()
            if re.fullmatch(r"[0-9]{1,32}(?:\.[0-9]{1,20})?", digits) and (
                kind != "integer" or "." not in digits
            ):
                yield start + 1, ("-" if raw in ("-", "−") else "") + digits
    elif kind == "partialIndex" and re.fullmatch(r"[A-Za-z]_[A-Za-z]{1,3}",raw):
        yield pos+1,raw
    elif kind == "indexed" and re.fullmatch(r"[A-Z]_[0-9]{1,3}", raw):
        yield pos + 1, raw
    elif kind == "symbol" and len(raw) == 1 and raw.isascii() and raw.isalpha():
        yield pos + 1, raw
    elif (
        kind == "label"
        and re.fullmatch("[A-Z]{1,8}", raw)
        and not getattr(tokens[pos], "math", False)
    ):
        yield pos + 1, raw
    elif kind == "name" and raw.isalpha():
        yield pos + 1, raw
    elif kind == "quoted" and len(raw) > 1 and raw[0] == raw[-1] and raw[0] in ('"', "'"):
        yield pos + 1, raw[1:-1]
    elif kind == "pair" and re.fullmatch(r"[0-9]+:[0-9]+", raw):
        yield pos + 1, raw
    elif kind == "date" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        yield pos + 1, raw
    elif kind == "formula" and re.fullmatch(r"(?:[A-Z][a-z]?\d{0,3})+", raw):
        yield pos + 1, raw


def parse(index, tokens, source, reg, *, context=False):
    if not tokens or len(tokens) > 96:
        return None
    folded = tuple(m.group().casefold() for m in tokens)
    budget = 16000
    atoms = {}

    def matches(kind, pos):
        # Reused fragment prefixes should parse a measurement only once.
        if (kind, pos) not in atoms:
            atoms[kind, pos] = tuple(_atoms(kind, pos, tokens, folded, source, reg))
        return atoms[kind, pos]

    def walk(seq, pos, fields, spans, components):
        nonlocal budget
        budget -= 1
        if budget < 0:
            raise OverflowError
        if not seq:
            if pos == len(tokens):
                yield tuple(sorted(fields.items())), spans, components
            return
        part, *rest = seq
        if "=" in part and len(part) > 1:
            key, val = part.split("=", 1)
            if key not in fields:
                yield from walk(rest, pos, {**fields, key: val}, spans, components)
        elif pos < len(tokens):
            # Typeset text cannot donate a grammatical marker or an English
            # predicate. Only formal symbols and operands cross this boundary.
            if getattr(tokens[pos], "math", False) and (
                "@" in part or (":" not in part and any(c.isalpha() for c in part))
            ):
                return
            if ":" in part:
                key, kind = part.split(":", 1)
                options = matches(kind, pos)
            elif part in reg.notation.roles:
                role = reg.notation.roles[part]
                key = "actor" if role.personal else None
                options = matches(part, pos)
                if role.kind == "present":
                    from .notation_participants import singular_verb

                    if folded[pos] != role.words[singular_verb(fields["actor"], reg)]:
                        return
            elif part.startswith(("@", "~")):
                key, options = None, matches(part, pos)
            else:
                key = None
                options = [(pos + 1, None)] if folded[pos] in part.split("|") else ()
            for end, val in options:
                if key in fields and fields[key] != val:
                    continue
                a, b = tokens[pos].start(), tokens[end - 1].end()
                yield from walk(
                    rest,
                    end,
                    {**fields, key: val} if key else fields,
                    (*spans, (key, a, b)) if key else spans,
                    (*components, (part, a, b)),
                )

    candidates = []
    try:
        for item in (*index.get(folded[0], ()), *index.get("*", ())):
            if item.dependent and not context:
                continue
            for fields, spans, components in walk(item.sequence, 0, {}, (), ()):
                result = Parsed(
                    item.key,
                    fields,
                    spans,
                    tokens[0].start(),
                    tokens[-1].end(),
                    item.identity(dict(fields)),
                    components,
                    item.omissions,
                )
                candidates.append(result)
    except OverflowError:
        return None
    if not candidates:
        return None
    if isinstance(context, frozenset) and len({c.kind for c in candidates}) > 1:
        # Overlapping requests need exactly one compatible source family.
        # A slot count must never choose the physical model or the subject.
        candidates = [
            c
            for c in candidates
            if any(context <= group for group in reg.notation.contexts[c.kind])
        ]
        if len({c.kind for c in candidates}) != 1:
            return None
    # Only prefer a delimited constituent to an open span within one family.
    best = max(len(c.spans) for c in candidates)
    unique = {c for c in candidates if len(c.spans) == best}
    return unique.pop() if len(unique) == 1 else None


def operand_reading(source, parsed, index, tracing, reg, *, question=False, assumption=False):
    text = source[parsed.start : parsed.end]
    r = Reading(text, index, tracing, assumption=assumption)
    for i, m in enumerate(TOKEN.finditer(text)):
        unit = r.new_unit((Word(m.group(), i, offset=m.start()),))
        r.units.append(unit)
        role = next((key for key, a, b in parsed.spans if a <= m.start() + parsed.start < b), None)
        part = next((t for t, a, b in parsed.components if a <= m.start() + parsed.start < b), None)
        grammatical = reg.notation.roles.get(part)
        extra = {}
        for index, omitted in parsed.omissions:
            if parsed.components[index][1] == m.start() + parsed.start:
                extra["omitted_article"] = omitted
        if grammatical:
            extra["grammatical_role"] = grammatical.kind
            if grammatical.kind in ("indefinite", "definite", "reference", "description"):
                extra["definiteness"] = (
                    "definite" if m.group().casefold() == reg.notation.definite else "indefinite"
                )
        r.record(
            "notation",
            unit,
            {
                "senses": ["notation"],
                "fold": m.group().casefold(),
                "operand": role,
                "notation_component": part,
                **extra,
            },
            parsed.kind,
        )
    if question:
        r.calculation = parsed
    else:
        r.operand_span = parsed
    return r


def _clauses(tokens, source, reg):
    """A complete declaration owns internal punctuation. Ellipsis is licensed
    only in an explicitly declared, fully consumed coordination.
    """
    g = reg.notation
    single = parse(g.declarations, tokens, source, reg, context=True)
    if single:
        if "controller" in dict(single.fields) or parse(g.declarations, tokens, source, reg):
            yield (single,)
        return
    cuts = [i for i, t in enumerate(tokens) if t.group() == "," and not getattr(t, "math", False)]
    if not cuts or not any(len(seq) == len(cuts) + 1 for seq in g.coordinations):
        return
    start = cuts[-1] + 1
    if (
        start >= len(tokens)
        or getattr(tokens[start], "math", False)
        or (tokens[start].group().casefold(),) not in g.terms["join"]
    ):
        return
    parts = [tokens[a + 1 : b] for a, b in zip([-1, *cuts], cuts)]
    parts.append(tokens[start + 1 :])
    entries = []
    for part in parts:
        entry = parse(g.declarations, part, source, reg, context=bool(entries))
        if not entry or "controller" in dict(entry.fields):
            return
        entries.append(entry)
    if tuple(e.kind for e in entries) in g.coordinations:
        yield tuple(entries)


def attachment(tokens, source, reg):
    """Only complete statements may cross a conditional boundary."""
    grammar = reg.notation
    markers = grammar.terms.get("condition", {})
    candidates = []
    for i, token in enumerate(tokens):
        if getattr(token, "math", False):
            continue
        link = markers.get((token.group().casefold(),))
        if not link:
            continue
        if i:
            split = i - 1 if tokens[i - 1].group() == "," else i
            candidates.append((tokens[i + 1 :], tokens[:split], link))
        else:
            candidates.extend(
                (tokens[1:j], tokens[j + 1 :], link)
                for j, t in enumerate(tokens)
                if t.group() == "," and not getattr(t, "math", False)
            )
    matches = []
    for premise, request, link in candidates:
        for entries in _clauses(premise, source, reg):
            kinds = frozenset(e.kind for e in entries)
            ask = parse(grammar.requests, request, source, reg, context=kinds)
            if not ask or not any(kinds <= group for group in grammar.contexts[ask.kind]):
                continue
            owned = []
            for entry in entries:
                fields = dict(entry.fields)
                if "native" in fields or fields.get("link", "conditional") != link:
                    break
                if "controller" in fields:
                    role = fields["controller"]
                    host = dict(ask.fields)
                    if role in fields or role not in host:
                        break
                    fields[role] = host[role]
                    # A controlled subject carries its identifying label.
                    # An independently stated figure never borrows one.
                    if role == "owner" and "figure" in host:
                        if fields.get("figure", host["figure"]) != host["figure"]:
                            break
                        fields["figure"] = host["figure"]
                    entry = replace(entry, fields=tuple(sorted(fields.items())))
                owned.append(entry)
            else:
                matches.append((tuple(owned), replace(ask, form=ask.form + "." + link)))
    return matches[0] if len(matches) == 1 else None


def _tokens(sentence):
    if len(sentence) > 4096:
        return []
    try:
        tokens = formal.tokens(sentence)
    except ValueError:
        return []
    if tokens and tokens[-1].group() in (".", "?"):
        tokens.pop()
    if len(tokens) > 256 or any(t.group() in (".", "?") for t in tokens):
        return []
    return tokens


def statement(sentence, reg):
    """Recognise a premise in isolation. Native measurements retain their reader."""
    if not reg.notation or sentence.endswith("?"):
        return None
    return parse(reg.notation.declarations, _tokens(sentence), sentence, reg)


def request(sentence, reg, *, context):
    """A host may own explicitly linked local declarations."""
    tokens = _tokens(sentence)
    pair = attachment(tokens, sentence, reg)
    if pair:
        return pair
    return (), parse(reg.notation.requests, tokens, sentence, reg, context=context)


def bind_antecedents(grammar, rows, journal=None):
    """Resolve a unique earlier supplier within the already owned evidence."""
    prior = []
    for row in rows:
        if not isinstance(row, Declaration):
            continue
        required = grammar.antecedents.get(row.kind)
        if required:
            referents = [
                deixis.Referent(
                    deixis.DISCOURSE,
                    (required, fact.provenance.sentence),
                    dict(fact.fields),
                    sentence=fact.provenance.sentence,
                )
                for fact in prior
                if fact.kind == required and fact.provenance.sentence < row.provenance.sentence
            ]
            winner = deixis.resolve(
                referents,
                deixis.Origo(row.provenance.sentence),
                dimension=deixis.DISCOURSE,
                journal=journal,
                source=row.provenance.source,
            )
            if winner is None:
                raise ValueError(f"no unique preceding {required}")
            supplied = dict(row.fields)
            if "owner" in supplied and supplied["owner"] != winner.payload.get("owner"):
                raise ValueError("the dependent measurement has a different subject")
            if "generic" in supplied and "owner" in winner.payload:
                raise ValueError("a generic description does not identify the subject")
        prior.append(row)
