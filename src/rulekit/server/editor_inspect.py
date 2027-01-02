"""Fast, read-only O(1) symbol inspection for the Designer YAML editor."""

from __future__ import annotations

from typing import Any, Literal

from ..data.project import Project
from ..data.registry import CompileError, split_member_key

InspectHint = Literal["auto", "category", "word", "rule", "template"]


def _compact_text(text: str | None, limit: int = 240) -> str:
    if not text:
        return ""
    cleaned = " ".join(line.strip() for line in text.strip().splitlines() if line.strip())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3].rstrip() + "..."


def _source_json(ref: Any) -> dict[str, str | int] | None:
    return ref.to_json() if ref is not None else None


class EditorInspector:
    """Cached per-fingerprint O(1) symbol lookup backed by Registry and SourceIndex."""

    def __init__(self, project: Project) -> None:
        self.project = project
        self.registry = project.registry
        self.fingerprint = project.registry.fingerprint
        self._category_notes: dict[str, str] = {}
        for pack in project.packs:
            for doc in pack.categories:
                for cat_name, cat_def in doc.categories.items():
                    if cat_def.notes and cat_name not in self._category_notes:
                        self._category_notes[cat_name] = cat_def.notes
        self._root_senses: frozenset[str] = frozenset(
            parent
            for parent in self.registry.category_parents.values()
            if parent not in self.registry.category_parents
        )
        self._rules_by_id = {rule.id: rule for rule in self.registry.rules}
        self._asks_by_id = {ask.id: ask for ask in self.registry.asks}
        self._shared_templates: dict[str, dict[str, Any]] = {}
        for pack in project.packs:
            root_res = pack.root.resolve()
            for tpath, tdoc in pack.templates.items():
                rel = tpath.resolve().relative_to(root_res).as_posix()
                for tname, tmpl in tdoc.templates.items():
                    src = project.source_index.template_defs.get((str(tpath.resolve()), tname))
                    info = {
                        "kind": "template",
                        "name": tname,
                        "template_kind": tmpl.kind or "premise",
                        "pack": pack.name,
                        "rel_path": rel,
                        "import_spec": rel,
                        "cross_pack_spec": f"{pack.name}:{rel}",
                        "parameters": sorted(tmpl.parameters),
                        "description": _compact_text(tmpl.description, 320),
                        "source": _source_json(src),
                        "explore": {"mode": "patterns", "query": tname},
                    }
                    self._shared_templates.setdefault(tname, info)
        self._sorted_categories = tuple(sorted(self.registry.category_parents))
        self._sorted_words = tuple(sorted(self.registry.lexicon))
        self._sorted_rules = tuple(sorted((*self._rules_by_id, *self._asks_by_id)))
        self._sorted_templates = tuple(sorted(self._shared_templates))

    def _inspect_category(self, token: str) -> dict[str, Any] | None:
        reg = self.registry
        if token not in reg.category_parents and token not in self._root_senses:
            return None
        is_root = token not in reg.category_parents
        parent = None if is_root else reg.category_parents.get(token)
        root_sense = token if is_root else reg.root_sense(token)
        direct_raw = reg.qualified_category_members.get(token, reg.category_members.get(token, ()))
        deep = reg.cat_members_deep(token) if not is_root else []
        flags: list[str] = []
        if token in reg.interchangeable_categories:
            flags.append("interchangeable")
        if token in reg.superordinate_categories:
            flags.append("superordinate")
        if token in reg.coordinated_superordinate_categories:
            flags.append("coordinated_superordinate")
        if token in reg.dimension_categories:
            flags.append("dimension")
        if token in reg.surface_only_categories:
            flags.append("surface_only")
        if token in reg.explicit_frame_categories:
            flags.append("explicit_frame_only")
        if token in reg.category_polarity:
            pol = reg.category_polarity[token]
            flags.append(f"polarity:{'+' if pol > 0 else ''}{pol}")
        source_index = self.project.source_index
        source = source_index.categories.get(token) if source_index is not None else None
        sample = list(direct_raw[:8]) if direct_raw else list(deep[:8])
        return {
            "kind": "category",
            "name": token,
            "parent": parent,
            "root_sense": root_sense,
            "is_root": is_root,
            "direct_count": len(direct_raw),
            "deep_count": len(deep),
            "flags": flags,
            "includes": list(reg.category_includes.get(token, ())),
            "disjoint_with": list(reg.category_disjoint.get(token, ())),
            "antonym": reg.category_antonyms.get(token),
            "selectional_roles": dict(reg.selectional_roles.get(token, {})),
            "selectional_role_numbers": dict(reg.selectional_role_numbers.get(token, {})),
            "notes": _compact_text(self._category_notes.get(token), 360),
            "sample_members": sample,
            "source": _source_json(source),
            "explore": {"mode": "category", "query": token},
        }

    def _inspect_word(self, raw_word: str, sub_sense: str | None) -> dict[str, Any] | None:
        reg = self.registry
        word = raw_word.casefold()
        entry = reg.lexicon.get(word)
        resolved_lemma: str | None = None
        if entry is None:
            singular = reg.plural_to_singular.get(word)
            if singular and singular in reg.lexicon:
                entry = reg.lexicon[singular]
                resolved_lemma = singular
            else:
                vlemma = reg.verb_lemmas.get(word)
                if vlemma and vlemma in reg.lexicon:
                    entry = reg.lexicon[vlemma]
                    resolved_lemma = vlemma
        if entry is None:
            return None
        lookup_word = resolved_lemma or word
        declared_subs = entry.sub_senses
        sub_sense_valid = sub_sense is None or sub_sense in declared_subs
        sub_senses_out = [
            {
                "name": name,
                "base_sense": sdef.base_sense,
                "countability": sdef.countability,
                "number": sdef.number,
                "notes": _compact_text(sdef.notes, 200),
            }
            for name, sdef in declared_subs.items()
        ]
        if sub_sense is not None and sub_sense_valid:
            scoped = list(reg.sense_word_categories.get((lookup_word, sub_sense), ()))
            shared = list(reg.unqualified_word_categories.get(lookup_word, ()))
            direct_cats = sorted(set(scoped) | set(shared))
            active_notes = declared_subs[sub_sense].notes or entry.notes
        else:
            direct_cats = sorted(set(reg.word_categories.get(word, ())) | set(reg.word_categories.get(lookup_word, ())))
            active_notes = entry.notes

        verb_info = None
        if entry.verb is not None:
            verb_info = {
                "lemma": entry.verb.lemma,
                "finite": entry.verb.finite,
                "past_participle": entry.verb.past_participle,
                "number": entry.verb.number,
            }
        source_index = self.project.source_index
        source = None
        if source_index is not None:
            source = source_index.lexicon.get(word) or source_index.lexicon.get(lookup_word)
        return {
            "kind": "word",
            "word": word,
            "lemma": lookup_word if lookup_word != word else (entry.verb.lemma if entry.verb and entry.verb.lemma else None),
            "sub_sense": sub_sense,
            "sub_sense_valid": sub_sense_valid,
            "senses": list(entry.senses),
            "sub_senses": sub_senses_out,
            "plurals": entry.plurals(),
            "number": entry.number,
            "verb": verb_info,
            "lexical_phrase": entry.lexical_phrase,
            "direct_categories": direct_cats[:10],
            "total_categories": len(direct_cats),
            "notes": _compact_text(active_notes, 320),
            "source": _source_json(source),
            "explore": {"mode": "word", "query": word},
        }

    def _inspect_rule(self, token: str) -> dict[str, Any] | None:
        source_index = self.project.source_index
        if token in self._rules_by_id:
            rule = self._rules_by_id[token]
            source = source_index.rules.get(token) if source_index is not None else None
            emits = list(dict.fromkeys(e.fact for e in rule.emits))
            return {
                "kind": "rule",
                "id": rule.id,
                "rule_kind": "safety" if rule.generation == "safety" else "pattern",
                "phase": rule.phase,
                "generation": rule.generation,
                "emits": emits,
                "description": _compact_text(rule.description, 360),
                "generatable": rule.generation not in {"reader-only", "safety"},
                "source": _source_json(source),
                "explore": {"mode": "rule", "query": rule.id},
            }
        if token in self._asks_by_id:
            ask = self._asks_by_id[token]
            source = source_index.asks.get(token) if source_index is not None else None
            consumer = ask.resolves.get("consumer") if ask.resolves else None
            return {
                "kind": "rule",
                "id": ask.id,
                "rule_kind": "ask",
                "consumer": consumer if isinstance(consumer, str) else None,
                "alternate_forms": sorted(ask.alternate_forms),
                "description": _compact_text(ask.clarification, 320),
                "generatable": True,
                "source": _source_json(source),
                "explore": {"mode": "rule", "query": ask.id},
            }
        return None

    def _inspect_template(self, token: str) -> dict[str, Any] | None:
        lookup = token.rsplit("/", 1)[-1] if "/" in token else token
        info = self._shared_templates.get(lookup)
        if info is None:
            return None
        return dict(info)

    def _suggestions(self, token: str, hint: InspectHint, limit: int = 5) -> list[dict[str, str]]:
        needle = token.casefold()
        if not needle:
            return []
        pools: list[tuple[str, tuple[str, ...]]]
        if hint == "category":
            pools = [("category", self._sorted_categories)]
        elif hint == "word":
            pools = [("word", self._sorted_words)]
        elif hint == "rule":
            pools = [("rule", self._sorted_rules)]
        elif hint == "template":
            pools = [("template", self._sorted_templates)]
        else:
            pools = [
                ("rule", self._sorted_rules),
                ("template", self._sorted_templates),
                ("category", self._sorted_categories),
                ("word", self._sorted_words),
            ]
        prefix_hits: list[dict[str, str]] = []
        sub_hits: list[dict[str, str]] = []
        for kind, names in pools:
            for name in names:
                low = name.casefold()
                if low.startswith(needle):
                    prefix_hits.append({"kind": kind, "name": name})
                elif len(needle) >= 3 and needle in low:
                    sub_hits.append({"kind": kind, "name": name})
                if len(prefix_hits) >= limit:
                    break
            if len(prefix_hits) >= limit:
                break
        combined = prefix_hits + sub_hits
        return combined[:limit]

    def inspect(self, raw_token: str, *, hint: InspectHint = "auto") -> dict[str, Any]:
        token = raw_token.strip().strip("\"'")
        if not token:
            return {"found": False, "token": "", "hint": hint, "suggestions": []}

        sub_sense: str | None = None
        word_token = token
        if "#" in token:
            try:
                word_token, sub_sense = split_member_key(token)
            except CompileError:
                return {
                    "found": False,
                    "token": token,
                    "hint": hint,
                    "error": f"Invalid sub-sense key syntax: {token!r}",
                    "suggestions": [],
                }

        matches: dict[str, dict[str, Any]] = {}
        if sub_sense is None:
            cat_match = self._inspect_category(token)
            if cat_match is not None:
                matches["category"] = cat_match
            rule_match = self._inspect_rule(token)
            if rule_match is not None:
                matches["rule"] = rule_match
            tmpl_match = self._inspect_template(token)
            if tmpl_match is not None:
                matches["template"] = tmpl_match
        word_match = self._inspect_word(word_token, sub_sense)
        if word_match is not None:
            matches["word"] = word_match

        if not matches:
            return {
                "found": False,
                "token": token,
                "hint": hint,
                "suggestions": self._suggestions(word_token, hint),
            }

        if sub_sense is not None:
            order = ("word",)
        elif hint == "template":
            order = ("template", "rule", "category", "word")
        elif hint == "category":
            order = ("category", "word", "rule", "template")
        elif hint == "word":
            order = ("word", "category", "rule", "template")
        elif hint == "rule":
            order = ("rule", "template", "category", "word")
        elif "/" in token:
            order = ("rule", "template", "category", "word")
        else:
            order = ("category", "template", "word", "rule")

        ordered = [matches[k] for k in order if k in matches]
        primary = ordered[0]
        also = [
            {
                "kind": m["kind"],
                "label": m.get("name") or m.get("word") or m.get("id"),
                "explore": m["explore"],
                "source": m.get("source"),
            }
            for m in ordered[1:]
        ]
        return {
            "found": True,
            "token": token,
            "hint": hint,
            "fingerprint": self.fingerprint[:16],
            "primary": primary,
            "also": also,
        }
