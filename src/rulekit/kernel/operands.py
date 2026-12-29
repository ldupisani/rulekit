"""Read closed notation spans with source offsets. No bindings survive a solve."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import re

from ..data.notation import TOKEN
from .model import Fact, Reading, Word
from . import deixis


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

    def shifted(self, offset):
        """Translate a sentence-local match into document coordinates."""
        return replace(
            self,
            start=self.start + offset,
            end=self.end + offset,
            spans=tuple((k, a + offset, b + offset) for k, a, b in self.spans),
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
    if kind in reg.notation.terms:
        for words, value in reg.notation.terms[kind].items():
            if folded[pos : pos + len(words)] == words:
                spellings = reg.notation.symbols.get((kind, words))
                if (
                    spellings
                    and tuple(m.group() for m in tokens[pos : pos + len(words)]) not in spellings
                ):
                    continue
                yield pos + len(words), value
    elif kind.startswith("@"):
        lemma = reg.plural_to_singular.get(folded[pos], folded[pos])
        if reg.word_in_category(lemma, kind[1:]):
            yield pos + 1, lemma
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
    elif kind in ("num", "integer"):
        start = pos + int(raw in ("-", "+", "−"))
        if start < len(tokens):
            digits = tokens[start].group()
            if re.fullmatch(r"[0-9]{1,32}(?:\.[0-9]{1,20})?", digits) and (
                kind == "num" or "." not in digits
            ):
                yield start + 1, ("-" if raw in ("-", "−") else "") + digits
    elif kind == "indexed" and re.fullmatch(r"[A-Z]_[0-9]{1,3}", raw):
        yield pos + 1, raw
    elif kind == "symbol" and len(raw) == 1 and raw.isascii() and raw.isalpha():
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

    def walk(seq, pos, fields, spans):
        nonlocal budget
        budget -= 1
        if budget < 0:
            raise OverflowError
        if not seq:
            if pos == len(tokens):
                yield tuple(sorted(fields.items())), spans
            return
        part, *rest = seq
        if "=" in part and len(part) > 1:
            key, val = part.split("=", 1)
            if key not in fields:
                yield from walk(rest, pos, {**fields, key: val}, spans)
        elif pos < len(tokens):
            if ":" not in part:
                if folded[pos] in part.split("|"):
                    yield from walk(rest, pos + 1, fields, spans)
            else:
                key, kind = part.split(":", 1)
                for end, val in _atoms(kind, pos, tokens, folded, source, reg):
                    if key in fields and fields[key] != val:
                        continue
                    span = (key, tokens[pos].start(), tokens[end - 1].end())
                    yield from walk(rest, end, {**fields, key: val}, (*spans, span))

    found = None
    try:
        for item in (*index.get(folded[0], ()), *index.get("*", ())):
            if item.dependent and not context:
                continue
            for fields, spans in walk(item.sequence, 0, {}, ()):
                result = Parsed(
                    item.key,
                    fields,
                    spans,
                    tokens[0].start(),
                    tokens[-1].end(),
                    item.identity(dict(fields)),
                )
                if found and found != result:
                    # A delimited constituent is more specific than an open span.
                    if len(result.spans) == len(found.spans):
                        return None
                    if len(result.spans) < len(found.spans):
                        continue
                found = result
    except OverflowError:
        return None
    return found


def operand_reading(source, parsed, index, tracing, *, question=False, assumption=False):
    text = source[parsed.start : parsed.end]
    r = Reading(text, index, tracing, assumption=assumption)
    for i, m in enumerate(TOKEN.finditer(text)):
        unit = r.new_unit((Word(m.group(), i, offset=m.start()),))
        r.units.append(unit)
        role = next((key for key, a, b in parsed.spans if a <= m.start() + parsed.start < b), None)
        r.record(
            "notation",
            unit,
            {"senses": ["notation"], "fold": m.group().casefold(), "operand": role},
            parsed.kind,
        )
    if question:
        r.calculation = parsed
    else:
        r.operand_span = parsed
    return r


def attachment(tokens, source, reg):
    """Only complete statements may cross a conditional boundary."""
    grammar = reg.notation
    markers = grammar.terms.get("condition", {})
    candidates = []
    for i, token in enumerate(tokens):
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
                if t.group() == ","
            )
    matches = []
    for premise, request, link in candidates:
        ask = parse(grammar.requests, request, source, reg, context=True)
        if not ask:
            continue
        entry = parse(grammar.declarations, premise, source, reg, context=True)
        if not entry or entry.kind not in grammar.sources[ask.kind]:
            continue
        fields = dict(entry.fields)
        if "native" in fields:
            continue
        if fields.get("link", "conditional") != link:
            continue
        if "controller" in fields:
            # Only the one licensed host role may fill a missing subject.
            role = fields["controller"]
            host = dict(ask.fields)
            if role in fields or role not in host:
                continue
            fields[role] = host[role]
            entry = replace(entry, fields=tuple(sorted(fields.items())))
        matches.append((entry, replace(ask, form=ask.form + "." + link)))
    return matches[0] if len(matches) == 1 else None


def _tokens(sentence):
    if len(sentence) > 4096:
        return []
    tokens = list(TOKEN.finditer(sentence))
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
    """A host may own one explicitly linked, complete local premise."""
    tokens = _tokens(sentence)
    pair = attachment(tokens, sentence, reg)
    if pair:
        return pair
    return None, parse(reg.notation.requests, tokens, sentence, reg, context=context)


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
