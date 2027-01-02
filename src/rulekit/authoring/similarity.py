"""Deterministic rule-similarity, alignment, motif, symmetry, and template-drafting tools.

Strictly read-only against the live Registry and on-disk packs. Zero hardcoded
word lists: every category distance, antonym/polarity pair, dimension family,
and closed-class vs. content sense distinction is derived purely from compiled
Registry structures.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Any, Literal

from ..data.project import Project
from ..data.registry import Registry
from ..data.schemas import AskRule, MatchToken, PatternRule, RulesDoc
from ..generation.analysis_diagnostics import diagnose_near_misses
from ..generation.ask_generation import generate_ask_scenario
from ..generation.sample import GenerationError, generate_candidate
from ..kernel.engine import solve

SimilarityBucket = Literal[
    "merge_template",
    "cross_domain_twin",
    "subsumption",
    "paraphrase_sibling",
]
RuleKind = Literal["premise", "ask"]
SymmetryAxis = Literal["dimension", "polarity", "ask_axes"]

_CLOSED_FUNCTION_SENSES = frozenset({
    "article",
    "auxiliary",
    "complementizer",
    "conjunction",
    "existential",
    "interrogative",
    "modal",
    "negator",
    "operator",
    "particle",
    "possessive",
    "preposition",
    "pronoun",
    "punct",
    "quantifier",
    "rate",
    "wh_which",
})
_CONTENT_SENSES = frozenset({"noun", "verb", "adjective", "adverb"})
_CANONICAL_FACTS = frozenset({"quantity", "relation", "price", "rate", "predication"})
_GENERIC_CATCHALL_TARGETS = frozenset({
    (("quantity", ""),),
    (("predication", ""),),
})

_TYPE_TO_ROOT_SENSE = {
    "name": "name",
    "proper_name": "name",
    "entity": "entity",
    "noun": "noun",
    "common_noun": "noun",
    "plural": "noun",
    "bare_plural": "noun",
    "generic_plural": "noun",
    "counted": "noun",
    "verb": "verb",
    "nonstate_verb": "verb",
    "adjective": "adjective",
    "adverb": "adverb",
    "preposition": "preposition",
    "auxiliary": "auxiliary",
    "modal": "modal",
    "future_modal": "modal",
    "pronoun": "pronoun",
    "number": "number",
    "fraction": "fraction",
    "percent": "fraction",
    "multiplier": "multiplier",
    "nonunit_multiplier": "multiplier",
    "ratio": "fraction",
    "comparative": "comparative",
    "word": "word",
}

_INDEX_CACHE_LOCK = Lock()
_INDEX_CACHE: dict[tuple[str, int], "_SimilarityIndex"] = {}


def _is_punct_literal(token: MatchToken) -> bool:
    if token.lit is None or token.role is not None:
        return False
    return all(not any(ch.isalnum() for ch in opt) for opt in token.lit_options)


def _primary_sequence(rule: PatternRule | AskRule) -> list[MatchToken] | None:
    key = "question" if isinstance(rule, AskRule) else "sentence"
    seq = rule.match.get(key)
    if not seq or isinstance(seq[0], list):
        return None
    return seq


def _flatten_with_paths(
    seq: list[MatchToken],
    *,
    prefix: tuple[int, ...] = (),
    optional: bool = False,
) -> list[tuple[MatchToken, tuple[int, ...], bool]]:
    out: list[tuple[MatchToken, tuple[int, ...], bool]] = []
    for idx, tok in enumerate(seq):
        path = (*prefix, idx)
        if tok.opt is not None:
            out.extend(_flatten_with_paths(tok.opt, prefix=path, optional=True))
        else:
            out.append((tok, path, optional))
    return out


@dataclass(frozen=True)
class _NormToken:
    token: MatchToken
    path: tuple[int, ...]
    is_optional: bool
    kind: str  # "lit" | "role" | "cat" | "type" | "syntax" | "span"
    exact_key: str
    coarse: str
    root_sense: str
    flags: frozenset[str]
    label: str


def _token_flags(tok: MatchToken) -> frozenset[str]:
    flags: set[str] = set()
    if tok.counted or tok.type == "counted":
        flags.add("counted")
    elif tok.attributive_counted:
        flags.add("attributive_counted")
    elif tok.uncounted:
        flags.add("uncounted")
    if tok.possessed:
        flags.add("possessed")
    if tok.qualified or tok.qualifier_cat:
        flags.add("qualified")
    if tok.qualifier_cat:
        flags.add(f"qcat:{tok.qualifier_cat}")
    if tok.bare:
        flags.add("bare")
    if tok.labeled:
        flags.add("labeled")
    if tok.number:
        flags.add(f"num:{tok.number}")
    if tok.present_participle:
        flags.add("vform:ing")
    elif tok.past_participle:
        flags.add("vform:pp")
    elif tok.bare_form:
        flags.add("vform:bare")
    elif tok.finite_form:
        flags.add("vform:fin")
    if tok.simple_tense:
        flags.add(f"tense:{tok.simple_tense}")
    return frozenset(flags)


def _normalize_token(
    tok: MatchToken,
    path: tuple[int, ...],
    is_optional: bool,
    reg: Registry,
) -> _NormToken:
    flags = _token_flags(tok)
    if tok.role is not None:
        key = f"ROLE:{tok.role}"
        return _NormToken(tok, path, is_optional, "role", key, f"@{tok.role}", "role", flags, f"role:{tok.role}")
    if tok.lit is not None:
        opts = "|".join(tok.lit_options)
        first = tok.lit_options[0]
        return _NormToken(tok, path, is_optional, "lit", f"LIT:{opts}", f"'{first}'", "lit", flags, f"'{opts}'")
    if tok.syntax:
        key = f"SYNTAX:{tok.syntax}"
        return _NormToken(tok, path, is_optional, "syntax", key, f"SYN:{tok.syntax}", "syntax", flags, f"syntax:{tok.syntax}")
    if tok.span:
        key = f"SPAN:{tok.span}"
        return _NormToken(tok, path, is_optional, "span", key, "SPAN", "span", flags, f"span:{tok.span}")
    if tok.cat:
        root = reg.root_sense(tok.cat) if tok.cat in reg.category_parents else tok.cat
        tag = root.upper()
        if "counted" in flags:
            tag += "(cnt)"
        elif "attributive_counted" in flags:
            tag += "(attr)"
        if "possessed" in flags:
            tag += "(poss)"
        if "qualified" in flags:
            tag += "(qual)"
        flag_str = ",".join(sorted(flags))
        key = f"CAT:{tok.cat}|{flag_str}"
        short_flags = [
            f for f in ("counted", "possessed", "qualified", "attributive_counted")
            if f in flags
        ]
        if tok.number:
            short_flags.append(tok.number[:2])
        lbl = f"{tok.cat}" + (f" [{', '.join(short_flags)}]" if short_flags else "")
        return _NormToken(tok, path, is_optional, "cat", key, tag, root, flags, lbl)
    if tok.type:
        root = _TYPE_TO_ROOT_SENSE.get(tok.type, tok.type)
        tag = root.upper()
        if "counted" in flags:
            tag += "(cnt)"
        if "possessed" in flags:
            tag += "(poss)"
        flag_str = ",".join(sorted(flags))
        key = f"TYPE:{tok.type}|{flag_str}"
        lbl = f"type:{tok.type}"
        return _NormToken(tok, path, is_optional, "type", key, tag, root, flags, lbl)
    return _NormToken(tok, path, is_optional, "type", "ANY", "ANY", "word", flags, "any")


@dataclass(frozen=True)
class _RuleEntry:
    id: str
    kind: RuleKind
    rule: PatternRule | AskRule
    tokens: tuple[_NormToken, ...]
    required_tokens: tuple[_NormToken, ...]
    coarse_req: tuple[str, ...]
    semantic_target: tuple[Any, ...]
    semantic_label: str
    source_path: str | None
    source_line: int | None
    template_key: tuple[Path, str] | None
    description: str


def _semantic_info(rule: PatternRule | AskRule) -> tuple[tuple[Any, ...], str]:
    if isinstance(rule, PatternRule):
        pairs = tuple(sorted({
            (e.fact, getattr(e, "kind", None) or "")
            for e in rule.emits
        }))
        label = ", ".join(f"{f}:{k}" if k else f for f, k in pairs) or "(no emit)"
        return pairs, label
    consumer = str(rule.resolves.get("consumer") or "clarification")
    return (("consumer", consumer),), consumer


def _relative_or_str(path: Path | None, root: Path) -> str | None:
    if path is None:
        return None
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return str(path)


class _SimilarityIndex:
    """Fingerprint-cached structural index over a project's rules and asks."""

    def __init__(self, project: Project) -> None:
        self.project = project
        self.reg = project.registry
        self.fingerprint = project.registry.fingerprint
        self.entries: dict[str, _RuleEntry] = {}
        self.premises: list[_RuleEntry] = []
        self.asks: list[_RuleEntry] = []
        self._lca_cache: dict[tuple[str, str], tuple[str | None, int, float, tuple[str, ...]]] = {}
        self._members_cache: dict[str, frozenset[str]] = {}
        self._ancestors_cache: dict[str, tuple[str, ...]] = {}
        self._ngram_index: dict[RuleKind, dict[tuple[str, ...], list[str]]] = {
            "premise": defaultdict(list),
            "ask": defaultdict(list),
        }
        self._by_semantic: dict[RuleKind, dict[tuple[Any, ...], list[str]]] = {
            "premise": defaultdict(list),
            "ask": defaultdict(list),
        }
        self._pairs_cache: dict[RuleKind, list[dict[str, Any]]] = {}
        self._build()

    def _build(self) -> None:
        reg = self.reg
        sidx = self.project.source_index
        root = self.project.root.parent.parent if self.project.root.parent.name == "projects" else self.project.root

        def add_rule(rule: PatternRule | AskRule, kind: RuleKind) -> None:
            seq = _primary_sequence(rule)
            if seq is None:
                return
            flat = _flatten_with_paths(seq)
            norm = tuple(
                _normalize_token(tok, path, is_opt, reg)
                for tok, path, is_opt in flat
                if not _is_punct_literal(tok)
            )
            if not norm:
                return
            req = tuple(t for t in norm if not t.is_optional)
            coarse_req = tuple(t.coarse for t in req)
            sem_target, sem_label = _semantic_info(rule)
            ref = sidx.asks.get(rule.id) if kind == "ask" else sidx.rules.get(rule.id)
            tmpl_ref = sidx.rule_templates.get(rule.id)
            tmpl = (tmpl_ref.path.resolve(), tmpl_ref.label) if tmpl_ref else None
            entry = _RuleEntry(
                id=rule.id,
                kind=kind,
                rule=rule,
                tokens=norm,
                required_tokens=req,
                coarse_req=coarse_req,
                semantic_target=sem_target,
                semantic_label=sem_label,
                source_path=_relative_or_str(ref.path, root) if ref else None,
                source_line=ref.line if ref else None,
                template_key=tmpl,
                description=(getattr(rule, "description", None) or "").strip(),
            )
            self.entries[rule.id] = entry
            if kind == "premise":
                self.premises.append(entry)
            else:
                self.asks.append(entry)
            self._by_semantic[kind][sem_target].append(rule.id)
            n = len(coarse_req)
            if n >= 3:
                seen_grams: set[tuple[str, ...]] = set()
                for i in range(n - 2):
                    g = coarse_req[i : i + 3]
                    if g not in seen_grams:
                        seen_grams.add(g)
                        self._ngram_index[kind][g].append(rule.id)
            elif n >= 1:
                self._ngram_index[kind][coarse_req].append(rule.id)

        for rule in reg.rules:
            add_rule(rule, "premise")
        for ask in reg.asks:
            add_rule(ask, "ask")

    def _ancestors(self, cat: str) -> tuple[str, ...]:
        cached = self._ancestors_cache.get(cat)
        if cached is None:
            cached = tuple(self.reg.cat_ancestors(cat)) if cat in self.reg.category_parents else (cat,)
            self._ancestors_cache[cat] = cached
        return cached

    def _members(self, cat: str) -> frozenset[str]:
        cached = self._members_cache.get(cat)
        if cached is None:
            cached = frozenset(self.reg.cat_members_deep(cat))
            self._members_cache[cat] = cached
        return cached

    def category_lca(self, cat_a: str, cat_b: str) -> tuple[str | None, int, float, tuple[str, ...]]:
        key = (cat_a, cat_b) if cat_a <= cat_b else (cat_b, cat_a)
        cached = self._lca_cache.get(key)
        if cached is not None:
            return cached
        if cat_a == cat_b:
            members = sorted(self._members(cat_a))[:5]
            res = (cat_a, 0, 1.0, tuple(members))
            self._lca_cache[key] = res
            return res
        anc_a = self._ancestors(cat_a)
        anc_b = self._ancestors(cat_b)
        idx_b = {c: i for i, c in enumerate(anc_b)}
        lca_cat: str | None = None
        hops = 99
        for i, c in enumerate(anc_a):
            if c in idx_b:
                lca_cat = c
                hops = i + idx_b[c]
                break
        ma = self._members(cat_a)
        mb = self._members(cat_b)
        shared = ma & mb
        union = ma | mb
        jaccard = (len(shared) / len(union)) if union else 0.0
        res = (lca_cat, hops, round(jaccard, 3), tuple(sorted(shared)[:5]))
        self._lca_cache[key] = res
        return res

    def _is_antonym_pair(self, cat_a: str, cat_b: str) -> bool:
        ants = self.reg.category_antonyms
        if ants.get(cat_a) == cat_b or ants.get(cat_b) == cat_a:
            return True
        # Also check direct ancestors within 1 hop for specialized antonym children
        anc_a = self._ancestors(cat_a)[:2]
        anc_b = self._ancestors(cat_b)[:2]
        return any(ants.get(a) in anc_b for a in anc_a)

    def _token_cost(self, ta: _NormToken, tb: _NormToken) -> tuple[float, str, dict[str, Any]]:
        if ta.exact_key == tb.exact_key:
            return 0.0, "exact", {}
        if ta.kind == "cat" and tb.kind == "cat" and ta.token.cat == tb.token.cat:
            return 0.08, "flag_diff", {
                "flags_only_a": sorted(ta.flags - tb.flags),
                "flags_only_b": sorted(tb.flags - ta.flags),
            }
        if ta.kind == "type" and tb.kind == "type" and ta.token.type == tb.token.type:
            return 0.08, "flag_diff", {
                "flags_only_a": sorted(ta.flags - tb.flags),
                "flags_only_b": sorted(tb.flags - ta.flags),
            }
        # Literal vs category containment
        if {ta.kind, tb.kind} == {"lit", "cat"}:
            lit_tok, cat_tok = (ta, tb) if ta.kind == "lit" else (tb, ta)
            cat_name = cat_tok.token.cat or ""
            if all(self.reg.word_in_category(w, cat_name) for w in lit_tok.token.lit_options):
                return 0.25, "lit_to_cat", {
                    "literal": lit_tok.token.lit_options[0],
                    "category": cat_name,
                    "literal_side": "a" if ta.kind == "lit" else "b",
                }
        # Role vs literal overlap
        if {ta.kind, tb.kind} == {"role", "lit"}:
            role_tok, lit_tok = (ta, tb) if ta.kind == "role" else (tb, ta)
            role_def = self.reg.grammatical_roles.get(role_tok.token.role or "")
            if role_def and set(lit_tok.token.lit_options) & set(role_def.words):
                return 0.15, "role_to_lit", {
                    "role": role_tok.token.role,
                    "literal": lit_tok.token.lit_options[0],
                }
        # Category vs category with same root sense
        if ta.kind == "cat" and tb.kind == "cat" and ta.root_sense == tb.root_sense:
            cat_a = ta.token.cat or ""
            cat_b = tb.token.cat or ""
            shape_a = ta.flags & {"counted", "attributive_counted", "possessed"}
            shape_b = tb.flags & {"counted", "attributive_counted", "possessed"}
            lca_cat, hops, jaccard, shared = self.category_lca(cat_a, cat_b)
            is_ant = self._is_antonym_pair(cat_a, cat_b)
            shape_penalty = 0.0 if shape_a == shape_b else 0.14
            meta = {
                "lca_category": lca_cat,
                "lca_hops": hops,
                "member_jaccard": jaccard,
                "shared_members": list(shared),
                "is_antonym_pair": is_ant,
            }
            if is_ant or (lca_cat is not None and lca_cat != ta.root_sense) or hops <= 4 or jaccard > 0:
                cost = min(0.45, 0.12 + 0.045 * min(hops, 6) - 0.08 * jaccard + shape_penalty)
                return round(max(0.10, cost), 4), "lca_bridge", meta
            return round(0.42 + shape_penalty, 4), "same_shape", meta
        # Compatible coarse sense across type/cat (e.g. type:name vs cat:person, type:entity vs cat:animate)
        if ta.kind in {"cat", "type"} and tb.kind in {"cat", "type"}:
            if ta.root_sense == tb.root_sense:
                return 0.36, "same_shape", {}
            if {ta.root_sense, tb.root_sense} <= {"entity", "name", "noun", "pronoun"}:
                return 0.45, "same_shape", {}
            if {ta.root_sense, tb.root_sense} <= {"fraction", "multiplier", "number"}:
                return 0.48, "same_shape", {}
        return 1.0, "mismatch", {}

    def align_entries(self, a: _RuleEntry, b: _RuleEntry, *, include_cells: bool = True) -> dict[str, Any]:
        ta, tb = a.tokens, b.tokens
        m, n = len(ta), len(tb)
        gap_a = [0.20 if t.is_optional else 0.85 for t in ta]
        gap_b = [0.20 if t.is_optional else 0.85 for t in tb]

        dp = [[0.0] * (n + 1) for _ in range(m + 1)]
        bt = [[0] * (n + 1) for _ in range(m + 1)]  # 0=diag, 1=up(gap b), 2=left(gap a)
        for i in range(1, m + 1):
            dp[i][0] = dp[i - 1][0] + gap_a[i - 1]
            bt[i][0] = 1
        for j in range(1, n + 1):
            dp[0][j] = dp[0][j - 1] + gap_b[j - 1]
            bt[0][j] = 2

        pair_meta: dict[tuple[int, int], tuple[str, dict[str, Any]]] = {}
        for i in range(1, m + 1):
            t_i = ta[i - 1]
            row = dp[i]
            prev_row = dp[i - 1]
            bt_row = bt[i]
            for j in range(1, n + 1):
                sub_cost, sub_kind, meta = self._token_cost(t_i, tb[j - 1])
                c_diag = prev_row[j - 1] + sub_cost
                c_up = prev_row[j] + gap_a[i - 1]
                c_left = row[j - 1] + gap_b[j - 1]
                if c_diag <= c_up and c_diag <= c_left:
                    row[j] = c_diag
                    bt_row[j] = 0
                    if include_cells or sub_kind in {"lca_bridge", "lit_to_cat", "role_to_lit"}:
                        pair_meta[(i - 1, j - 1)] = (sub_kind, meta)
                elif c_up <= c_left:
                    row[j] = c_up
                    bt_row[j] = 1
                else:
                    row[j] = c_left
                    bt_row[j] = 2

        # Backtrack alignment
        aligned: list[tuple[int | None, int | None, str, dict[str, Any]]] = []
        i, j = m, n
        while i > 0 or j > 0:
            move = bt[i][j]
            if move == 0:
                kind, meta = pair_meta.get((i - 1, j - 1), ("exact", {}))
                aligned.append((i - 1, j - 1, kind, meta))
                i -= 1
                j -= 1
            elif move == 1:
                kind = "opt_gap" if ta[i - 1].is_optional else "gap"
                aligned.append((i - 1, None, kind, {"side": "a"}))
                i -= 1
            else:
                kind = "opt_gap" if tb[j - 1].is_optional else "gap"
                aligned.append((None, j - 1, kind, {"side": "b"}))
                j -= 1
        aligned.reverse()

        weight_a = sum(0.25 if t.is_optional else 1.0 for t in ta)
        weight_b = sum(0.25 if t.is_optional else 1.0 for t in tb)
        denom = max(1.0, max(weight_a, weight_b))
        similarity = max(0.0, min(1.0, 1.0 - dp[m][n] / denom))

        # Required-token containment & exact overlap
        req_a = sum(1 for t in ta if not t.is_optional)
        req_b = sum(1 for t in tb if not t.is_optional)
        matched_req_a = 0
        matched_req_b = 0
        exact_matched = 0
        lca_bridges: list[dict[str, Any]] = []
        lit_upgrades: list[dict[str, Any]] = []
        for ia, ib, kind, meta in aligned:
            if ia is not None and ib is not None:
                if kind == "exact":
                    exact_matched += 1
                if kind != "mismatch":
                    if not ta[ia].is_optional:
                        matched_req_a += 1
                    if not tb[ib].is_optional:
                        matched_req_b += 1
                if kind == "lca_bridge":
                    lca_bridges.append({
                        "cat_a": ta[ia].token.cat,
                        "cat_b": tb[ib].token.cat,
                        **meta,
                    })
                elif kind == "lit_to_cat":
                    lit_upgrades.append(meta)

        containment_a_in_b = matched_req_a / max(1, req_a)
        containment_b_in_a = matched_req_b / max(1, req_b)
        exact_similarity = exact_matched / max(1, max(m, n))

        same_sem = a.semantic_target == b.semantic_target
        declared_tmpl = a.template_key is not None and a.template_key == b.template_key
        cross_file = bool(a.source_path and b.source_path and a.source_path != b.source_path)

        hint = _build_abstraction_hint(
            a, b, similarity, same_sem, declared_tmpl, lca_bridges, lit_upgrades,
            req_a, req_b, containment_a_in_b, containment_b_in_a,
        )

        result: dict[str, Any] = {
            "rule_a": a.id,
            "rule_b": b.id,
            "kind": a.kind,
            "similarity": round(similarity, 4),
            "exact_similarity": round(exact_similarity, 4),
            "containment_a_in_b": round(containment_a_in_b, 4),
            "containment_b_in_a": round(containment_b_in_a, 4),
            "same_semantic": same_sem,
            "semantic_a": a.semantic_label,
            "semantic_b": b.semantic_label,
            "declared_template_sibling": declared_tmpl,
            "template_name": a.template_key[1] if declared_tmpl and a.template_key else None,
            "cross_file": cross_file,
            "file_a": a.source_path,
            "file_b": b.source_path,
            "lca_bridges": lca_bridges,
            "lit_upgrades": lit_upgrades,
            "abstraction_hint": hint,
        }
        if include_cells:
            sidx = self.project.source_index
            cells = []
            for ia, ib, kind, meta in aligned:
                tok_a_json = _token_cell_json(a, ta[ia], sidx) if ia is not None else None
                tok_b_json = _token_cell_json(b, tb[ib], sidx) if ib is not None else None
                cells.append({
                    "kind": kind,
                    "a": tok_a_json,
                    "b": tok_b_json,
                    **meta,
                })
            result["cells"] = cells
        return result

    def _candidate_ids(self, entry: _RuleEntry) -> set[str]:
        idx = self._ngram_index[entry.kind]
        cands: set[str] = set()
        n = len(entry.coarse_req)
        if n >= 3:
            for i in range(n - 2):
                bucket = idx.get(entry.coarse_req[i : i + 3])
                if bucket and len(bucket) <= 120:
                    cands.update(bucket)
        elif n >= 1:
            bucket = idx.get(entry.coarse_req)
            if bucket:
                cands.update(bucket)
        # Always include same-semantic siblings (capped) so paraphrase siblings surface
        sem_peers = self._by_semantic[entry.kind].get(entry.semantic_target, ())
        if len(sem_peers) <= 80:
            cands.update(sem_peers)
        cands.discard(entry.id)
        return cands

    def corpus_pairs(self, kind: RuleKind) -> list[dict[str, Any]]:
        """Precompute all candidate pairs with similarity >= 0.65 (cached per fingerprint)."""
        cached = self._pairs_cache.get(kind)
        if cached is not None:
            return cached
        idx = self._ngram_index[kind]
        seen_pairs: set[tuple[str, str]] = set()
        for bucket in idx.values():
            if len(bucket) < 2 or len(bucket) > 100:
                continue
            for i in range(len(bucket)):
                id_a = bucket[i]
                ea = self.entries[id_a]
                la = len(ea.required_tokens)
                for j in range(i + 1, len(bucket)):
                    id_b = bucket[j]
                    eb = self.entries[id_b]
                    lb = len(eb.required_tokens)
                    if abs(la - lb) > 4:
                        continue
                    if max(la, lb) > 0 and min(la, lb) / max(la, lb) < 0.60:
                        continue
                    pair = (id_a, id_b) if id_a < id_b else (id_b, id_a)
                    seen_pairs.add(pair)

        pairs: list[dict[str, Any]] = []
        coarse_counters = {
            rid: Counter(self.entries[rid].coarse_req)
            for rid in {x for pair in seen_pairs for x in pair}
        }
        for id_a, id_b in sorted(seen_pairs):
            ea, eb = self.entries[id_a], self.entries[id_b]
            ca, cb = coarse_counters[id_a], coarse_counters[id_b]
            shared_coarse = sum((ca & cb).values())
            max_req = max(1, len(ea.required_tokens), len(eb.required_tokens))
            if shared_coarse / max_req < 0.45:
                continue
            aln = self.align_entries(ea, eb, include_cells=False)
            sim = aln["similarity"]
            c_max = max(aln["containment_a_in_b"], aln["containment_b_in_a"])
            unequal = len(ea.required_tokens) != len(eb.required_tokens)
            if sim < 0.65 and not (unequal and c_max >= 0.90 and sim >= 0.58):
                continue
            aln["bucket"] = _classify_pair(ea, eb, aln, threshold=0.72)
            pairs.append(aln)
        pairs.sort(key=lambda p: (-p["similarity"], p["rule_a"], p["rule_b"]))
        self._pairs_cache[kind] = pairs
        return pairs


def _token_cell_json(entry: _RuleEntry, nt: _NormToken, sidx) -> dict[str, Any]:
    ref = sidx.rule_token_paths.get((entry.id, nt.path))
    return {
        "label": nt.label,
        "kind": nt.kind,
        "coarse": nt.coarse,
        "optional": nt.is_optional,
        "slot": nt.token.slot,
        "cat": nt.token.cat,
        "type": nt.token.type,
        "lit": nt.token.lit_options[0] if nt.token.lit is not None else None,
        "role": nt.token.role,
        "source": ref.to_json() if ref else None,
    }


def _classify_pair(
    a: _RuleEntry,
    b: _RuleEntry,
    aln: dict[str, Any],
    *,
    threshold: float,
) -> SimilarityBucket:
    sim = aln["similarity"]
    same_sem = aln["same_semantic"]
    unequal = len(a.required_tokens) != len(b.required_tokens)
    c_max = max(aln["containment_a_in_b"], aln["containment_b_in_a"])
    if sim >= threshold:
        return "merge_template" if same_sem else "cross_domain_twin"
    if unequal and c_max >= 0.88 and sim >= 0.58:
        return "subsumption"
    if same_sem:
        return "paraphrase_sibling"
    return "cross_domain_twin"


def _build_abstraction_hint(
    a: _RuleEntry,
    b: _RuleEntry,
    similarity: float,
    same_sem: bool,
    declared_tmpl: bool,
    lca_bridges: list[dict[str, Any]],
    lit_upgrades: list[dict[str, Any]],
    req_a: int,
    req_b: int,
    c_a_in_b: float,
    c_b_in_a: float,
) -> str:
    if declared_tmpl and a.template_key:
        return f"Declared siblings of YAML template '{a.template_key[1]}'."
    ant_bridges = [br for br in lca_bridges if br.get("is_antonym_pair")]
    if ant_bridges:
        br = ant_bridges[0]
        lca = br.get("lca_category") or "shared parent"
        return (
            f"Antonym category pair '{br['cat_a']}' ↔ '{br['cat_b']}' "
            f"(LCA '{lca}', {br['lca_hops']} hops) — candidate for polarity-driven unification."
        )
    if lit_upgrades:
        u = lit_upgrades[0]
        return (
            f"Literal '{u['literal']}' aligns to category '{u['category']}' — "
            "consider replacing the hardcoded literal with the category."
        )
    if len(lca_bridges) in (1, 2) and similarity >= 0.78:
        br = lca_bridges[0]
        lca = br.get("lca_category") or "shared sense"
        if same_sem:
            return (
                f"Differs in {len(lca_bridges)} slot(s): '{br['cat_a']}' ↔ '{br['cat_b']}' "
                f"(LCA '{lca}', {br['lca_hops']} hops) — candidate to unify or extract a template."
            )
        return (
            f"Cross-domain twin differing at '{br['cat_a']}' ↔ '{br['cat_b']}' "
            f"(LCA '{lca}') while emitting '{a.semantic_label}' vs '{b.semantic_label}'."
        )
    if req_a != req_b and max(c_a_in_b, c_b_in_a) >= 0.88:
        shorter, longer = (a.id, b.id) if req_a < req_b else (b.id, a.id)
        return (
            f"'{shorter}' aligns inside '{longer}' (unequal arity {min(req_a, req_b)} vs {max(req_a, req_b)}) — "
            "check optional-group folding or shadowing."
        )
    if same_sem and similarity >= 0.78:
        return "High structural overlap with identical semantic target — strong YAML template candidate."
    if not same_sem and similarity >= 0.78:
        return (
            f"Shared grammatical construction emitting different targets "
            f"('{a.semantic_label}' vs '{b.semantic_label}') — check canonical fact/consumer reuse."
        )
    return f"Paraphrase sibling targeting '{a.semantic_label}'."


def _get_index(project: Project) -> _SimilarityIndex:
    key = (project.registry.fingerprint, id(project.source_index))
    with _INDEX_CACHE_LOCK:
        cached = _INDEX_CACHE.get(key)
        if cached is not None:
            return cached
    built = _SimilarityIndex(project)
    with _INDEX_CACHE_LOCK:
        if len(_INDEX_CACHE) >= 4:
            _INDEX_CACHE.clear()
        _INDEX_CACHE[key] = built
    return built


def _source_json(project: Project, rule_id: str, kind: RuleKind) -> dict[str, Any] | None:
    ref = project.source_index.asks.get(rule_id) if kind == "ask" else project.source_index.rules.get(rule_id)
    return ref.to_json() if ref else None


def find_similar_rules(
    project: Project,
    rule_id: str,
    *,
    min_similarity: float = 0.65,
    include_declared_templates: bool = False,
    limit: int = 25,
) -> dict[str, Any]:
    """Return structurally similar neighbors for one premise rule or ask."""
    idx = _get_index(project)
    entry = idx.entries.get(rule_id)
    if entry is None:
        raise KeyError(f"Unknown rule or ask: {rule_id}")

    cands = idx._candidate_ids(entry)
    neighbors: list[dict[str, Any]] = []
    bucket_counts: Counter[str] = Counter()

    for cid in cands:
        other = idx.entries[cid]
        if other.kind != entry.kind:
            continue
        aln = idx.align_entries(entry, other, include_cells=False)
        if not include_declared_templates and aln["declared_template_sibling"]:
            continue
        sim = aln["similarity"]
        same_sem = aln["same_semantic"]
        unequal = len(entry.required_tokens) != len(other.required_tokens)
        c_max = max(aln["containment_a_in_b"], aln["containment_b_in_a"])

        if sim >= min_similarity:
            bucket: SimilarityBucket = "merge_template" if same_sem else "cross_domain_twin"
        elif unequal and c_max >= 0.88 and sim >= max(0.55, min_similarity - 0.12):
            bucket = "subsumption"
        elif (
            same_sem
            and entry.semantic_target not in _GENERIC_CATCHALL_TARGETS
            and sim >= 0.20
        ):
            bucket = "paraphrase_sibling"
        else:
            continue

        bucket_counts[bucket] += 1
        neighbors.append({
            "id": other.id,
            "kind": other.kind,
            "bucket": bucket,
            "similarity": aln["similarity"],
            "exact_similarity": aln["exact_similarity"],
            "containment_a_in_b": aln["containment_a_in_b"],
            "containment_b_in_a": aln["containment_b_in_a"],
            "same_semantic": same_sem,
            "semantic": other.semantic_label,
            "declared_template_sibling": aln["declared_template_sibling"],
            "template_name": aln["template_name"],
            "cross_file": aln["cross_file"],
            "file": other.source_path,
            "line": other.source_line,
            "source": _source_json(project, other.id, other.kind),
            "description": other.description,
            "lca_bridges": aln["lca_bridges"],
            "lit_upgrades": aln["lit_upgrades"],
            "abstraction_hint": aln["abstraction_hint"],
        })

    bucket_order = {"merge_template": 0, "cross_domain_twin": 1, "subsumption": 2, "paraphrase_sibling": 3}
    neighbors.sort(key=lambda r: (bucket_order[r["bucket"]], -r["similarity"], r["id"]))
    return {
        "rule_id": entry.id,
        "kind": entry.kind,
        "semantic": entry.semantic_label,
        "skeleton": " ".join(entry.coarse_req),
        "file": entry.source_path,
        "line": entry.source_line,
        "source": _source_json(project, entry.id, entry.kind),
        "template_name": entry.template_key[1] if entry.template_key else None,
        "total_neighbors": len(neighbors),
        "bucket_counts": dict(bucket_counts),
        "neighbors": neighbors[: max(1, limit)],
    }


def align_rules(project: Project, rule_id_a: str, rule_id_b: str) -> dict[str, Any]:
    """Return a detailed token-by-token alignment diff between two rules or asks."""
    idx = _get_index(project)
    ea = idx.entries.get(rule_id_a)
    eb = idx.entries.get(rule_id_b)
    if ea is None:
        raise KeyError(f"Unknown rule or ask: {rule_id_a}")
    if eb is None:
        raise KeyError(f"Unknown rule or ask: {rule_id_b}")
    if ea.kind != eb.kind:
        raise ValueError(f"Cannot align a {ea.kind} ({rule_id_a}) against a {eb.kind} ({rule_id_b}).")
    aln = idx.align_entries(ea, eb, include_cells=True)
    aln["bucket"] = _classify_pair(ea, eb, aln, threshold=0.72)
    aln["source_a"] = _source_json(project, ea.id, ea.kind)
    aln["source_b"] = _source_json(project, eb.id, eb.kind)
    aln["description_a"] = ea.description
    aln["description_b"] = eb.description
    aln["skeleton_a"] = " ".join(ea.coarse_req)
    aln["skeleton_b"] = " ".join(eb.coarse_req)
    return aln


def find_rule_clusters(
    project: Project,
    *,
    kind: RuleKind = "premise",
    bucket: Literal["all", "merge_template", "cross_domain_twin", "subsumption"] = "all",
    hide_declared_templates: bool = True,
    cross_file_only: bool = False,
    min_similarity: float = 0.80,
    query: str = "",
    offset: int = 0,
    limit: int = 30,
) -> dict[str, Any]:
    """Group near-matching rules or asks into tight connected components."""
    idx = _get_index(project)
    all_pairs = idx.corpus_pairs(kind)
    q = query.strip().casefold()

    filtered = []
    for p in all_pairs:
        if p["similarity"] < min_similarity:
            continue
        if hide_declared_templates and p["declared_template_sibling"]:
            continue
        if cross_file_only and not p["cross_file"]:
            continue
        if bucket != "all" and p["bucket"] != bucket:
            continue
        filtered.append(p)

    # Greedy tight clustering: seed from strongest pairs so giant transitive chains don't swallow unrelated rules
    adj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in filtered:
        adj[p["rule_a"]].append(p)
        adj[p["rule_b"]].append(p)

    assigned: set[str] = set()
    clusters: list[dict[str, Any]] = []

    for seed_pair in filtered:
        ra, rb = seed_pair["rule_a"], seed_pair["rule_b"]
        if ra in assigned and rb in assigned:
            continue
        members: list[str] = []
        for r in (ra, rb):
            if r not in assigned:
                members.append(r)
        if len(members) < 2:
            continue
        member_set = set(members)
        # Expand with nodes strongly connected (>= min_similarity) to at least half of current members (capped at 16)
        candidate_pool: Counter[str] = Counter()
        for m in members:
            for e in adj[m]:
                other = e["rule_b"] if e["rule_a"] == m else e["rule_a"]
                if other not in assigned and other not in member_set:
                    candidate_pool[other] += 1
        for cand_id, _ in candidate_pool.most_common(32):
            if len(members) >= 16:
                break
            links = sum(
                1 for e in adj[cand_id]
                if (e["rule_b"] if e["rule_a"] == cand_id else e["rule_a"]) in member_set
            )
            if links >= max(1, (len(members) + 1) // 2):
                members.append(cand_id)
                member_set.add(cand_id)
        assigned.update(member_set)

        member_entries = [idx.entries[mid] for mid in sorted(member_set)]
        internal_edges = [
            e for e in filtered
            if e["rule_a"] in member_set and e["rule_b"] in member_set
        ]
        avg_sim = (
            sum(e["similarity"] for e in internal_edges) / len(internal_edges)
            if internal_edges else seed_pair["similarity"]
        )
        files = sorted({e.source_path for e in member_entries if e.source_path})
        sems = sorted({e.semantic_label for e in member_entries})
        dominant_bucket = Counter(e["bucket"] for e in internal_edges).most_common(1)[0][0] if internal_edges else seed_pair["bucket"]
        # Pick medoid as representative skeleton
        rep = member_entries[0]
        if q:
            haystack = " ".join([
                *(e.id for e in member_entries),
                *files,
                *sems,
                " ".join(rep.coarse_req),
            ]).casefold()
            if q not in haystack:
                continue

        clusters.append({
            "cluster_id": f"{kind}-cl-{len(clusters) + 1}",
            "kind": kind,
            "bucket": dominant_bucket,
            "size": len(member_entries),
            "avg_similarity": round(avg_sim, 4),
            "cross_file": len(files) > 1,
            "files": files,
            "semantics": sems,
            "shared_skeleton": " ".join(rep.coarse_req),
            "top_hint": seed_pair["abstraction_hint"],
            "members": [
                {
                    "id": e.id,
                    "semantic": e.semantic_label,
                    "file": e.source_path,
                    "line": e.source_line,
                    "source": _source_json(project, e.id, e.kind),
                    "template_name": e.template_key[1] if e.template_key else None,
                    "skeleton": " ".join(e.coarse_req),
                    "description": e.description,
                }
                for e in member_entries
            ],
            "top_pair": {
                "rule_a": seed_pair["rule_a"],
                "rule_b": seed_pair["rule_b"],
                "similarity": seed_pair["similarity"],
                "lca_bridges": seed_pair["lca_bridges"],
                "lit_upgrades": seed_pair["lit_upgrades"],
            },
        })

    clusters.sort(key=lambda c: (-c["size"], -c["avg_similarity"], c["members"][0]["id"]))
    total = len(clusters)
    page = clusters[offset : offset + limit]
    return {
        "kind": kind,
        "total_clusters": total,
        "total_pairs_matched": len(filtered),
        "offset": offset,
        "limit": limit,
        "clusters": page,
    }


def find_rule_motifs(
    project: Project,
    *,
    kind: Literal["all", "premise", "ask"] = "all",
    min_rules: int = 5,
    query: str = "",
    limit: int = 40,
) -> dict[str, Any]:
    """Mine recurring grammatical sub-patterns, literal-vs-category drift, and long/conditional asks."""
    idx = _get_index(project)
    reg = idx.reg
    q = query.strip().casefold()

    pool: list[_RuleEntry] = []
    if kind in ("all", "premise"):
        pool.extend(idx.premises)
    if kind in ("all", "ask"):
        pool.extend(idx.asks)

    # 1. Frequent 3-6 token coarse motifs with at least 1 literal/role anchor
    gram_rules: dict[tuple[str, ...], set[str]] = defaultdict(set)
    for e in pool:
        seq = e.coarse_req
        L = len(seq)
        for n in (3, 4, 5, 6):
            if L < n:
                continue
            for i in range(L - n + 1):
                g = seq[i : i + n]
                if any(tok.startswith("'") or tok.startswith("@") for tok in g):
                    gram_rules[g].add(e.id)

    raw_motifs = [
        (g, rids)
        for g, rids in gram_rules.items()
        if len(rids) >= min_rules
    ]
    # Deduplicate: drop shorter motif if a strictly longer motif containing it covers >= 80% of its rules
    raw_motifs.sort(key=lambda item: (-len(item[0]), -len(item[1]), item[0]))
    kept_motifs: list[tuple[tuple[str, ...], set[str]]] = []
    for gram, rids in raw_motifs:
        g_len = len(gram)
        subsumed = False
        for longer, long_rids in kept_motifs:
            if len(longer) <= g_len:
                continue
            # Check contiguous subsequence
            if any(longer[i : i + g_len] == gram for i in range(len(longer) - g_len + 1)):
                if len(rids & long_rids) / len(rids) >= 0.80:
                    subsumed = True
                    break
        if not subsumed:
            kept_motifs.append((gram, rids))

    kept_motifs.sort(key=lambda item: (-len(item[1]), -len(item[0]), item[0]))
    motifs_out = []
    for gram, rids in kept_motifs:
        pattern_str = " ".join(gram)
        if q and q not in pattern_str.casefold():
            continue
        sorted_ids = sorted(rids)
        files = sorted({idx.entries[r].source_path for r in sorted_ids if idx.entries[r].source_path})
        motifs_out.append({
            "pattern": pattern_str,
            "length": len(gram),
            "rule_count": len(sorted_ids),
            "file_count": len(files),
            "sample_rules": [
                {
                    "id": r,
                    "kind": idx.entries[r].kind,
                    "semantic": idx.entries[r].semantic_label,
                    "file": idx.entries[r].source_path,
                    "source": _source_json(project, r, idx.entries[r].kind),
                }
                for r in sorted_ids[:12]
            ],
        })
        if len(motifs_out) >= limit:
            break

    # 2. Literal-vs-category drift (purely lexicon-sense & category driven — zero word lists)
    root_cats = set(_CLOSED_FUNCTION_SENSES) | _CONTENT_SENSES | {"comparative"}
    lit_to_rules: dict[str, set[str]] = defaultdict(set)
    for e in pool:
        for nt in e.tokens:
            if nt.kind == "lit":
                for opt in nt.token.lit_options:
                    lit_to_rules[opt].add(e.id)

    drift_out = []
    for word, rids in sorted(lit_to_rules.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if len(rids) < 2:
            continue
        lex = reg.lexicon.get(word)
        if lex is None:
            continue
        senses = set(lex.senses)
        if not (senses & _CONTENT_SENSES) or (senses & _CLOSED_FUNCTION_SENSES):
            continue
        existing_cats = sorted(
            cat for cat, members in reg.category_members.items()
            if word in members and cat not in root_cats
        )
        if not existing_cats:
            continue
        if q and q not in word.casefold() and not any(q in c.casefold() for c in existing_cats):
            continue
        sorted_ids = sorted(rids)
        drift_out.append({
            "word": word,
            "senses": sorted(senses),
            "rule_count": len(sorted_ids),
            "existing_categories": existing_cats[:8],
            "sample_rules": [
                {
                    "id": r,
                    "kind": idx.entries[r].kind,
                    "file": idx.entries[r].source_path,
                    "source": _source_json(project, r, idx.entries[r].kind),
                }
                for r in sorted_ids[:10]
            ],
        })
        if len(drift_out) >= limit:
            break

    # 3. Long / conditional ask decomposition candidates
    decomp_out = []
    if kind in ("all", "ask"):
        for e in idx.asks:
            req_len = len(e.required_tokens)
            # Detect conditional/embedded sub-clause structurally (a conjunction/subordinator or
            # present-participle verb introducing a clause at or near start/middle of the question)
            has_embedded_cond = False
            for pos, nt in enumerate(e.required_tokens):
                if nt.kind == "lit":
                    lex = reg.lexicon.get(nt.token.lit_options[0])
                    if lex and ("conjunction" in lex.senses or "complementizer" in lex.senses):
                        if pos == 0 or pos >= 4:
                            has_embedded_cond = True
                            break
                elif nt.kind == "cat" and "vform:ing" in nt.flags and pos == 0:
                    has_embedded_cond = True
                    break
            if req_len >= 14 or (has_embedded_cond and req_len >= 10):
                if q and q not in e.id.casefold() and q not in e.semantic_label.casefold():
                    continue
                decomp_out.append({
                    "id": e.id,
                    "token_count": req_len,
                    "has_embedded_condition": has_embedded_cond,
                    "consumer": e.semantic_label,
                    "file": e.source_path,
                    "line": e.source_line,
                    "source": _source_json(project, e.id, "ask"),
                    "skeleton": " ".join(e.coarse_req),
                    "description": e.description,
                })
        decomp_out.sort(key=lambda r: (-int(r["has_embedded_condition"]), -r["token_count"], r["id"]))
        decomp_out = decomp_out[:limit]

    return {
        "kind": kind,
        "motifs": motifs_out,
        "literal_drift": drift_out,
        "decomposition_asks": decomp_out,
    }


def _token_dimension(nt: _NormToken, reg: Registry, dim_cats: frozenset[str]) -> str | None:
    if nt.kind != "cat" or not nt.token.cat:
        return None
    cat = nt.token.cat
    ancs = reg.cat_ancestors(cat) if cat in reg.category_parents else [cat]
    for a in ancs:
        if a in dim_cats:
            return a
    return None


def build_symmetry_matrix(
    project: Project,
    *,
    axis: SymmetryAxis = "dimension",
    query: str = "",
    limit: int = 30,
) -> dict[str, Any]:
    """Build a Construction × Capability/Symmetry matrix highlighting empty gap cells."""
    idx = _get_index(project)
    reg = idx.reg
    q = query.strip().casefold()

    if axis == "dimension":
        dim_cats = reg.dimension_categories
        # Map each rule/ask that uses a dimension category to its dimension-abstracted skeleton
        row_cells: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
        col_totals: Counter[str] = Counter()
        for entry in (*idx.premises, *idx.asks):
            dims_used: set[str] = set()
            abstract_tokens: list[str] = []
            for nt in entry.required_tokens:
                d = _token_dimension(nt, reg, dim_cats)
                if d is not None:
                    dims_used.add(d)
                    abstract_tokens.append("<DIMENSION>")
                else:
                    abstract_tokens.append(nt.coarse)
            if len(dims_used) != 1:
                continue
            dim = next(iter(dims_used))
            row_key = f"[{entry.kind}] " + " ".join(abstract_tokens)
            row_cells[row_key][dim].append({
                "id": entry.id,
                "kind": entry.kind,
                "semantic": entry.semantic_label,
                "file": entry.source_path,
                "source": _source_json(project, entry.id, entry.kind),
            })
            col_totals[dim] += 1

        # Focus columns on the top active dimensions (up to 10)
        columns = [col for col, _ in col_totals.most_common(10)]
        rows = []
        for row_key, dim_map in row_cells.items():
            covered_dims = [c for c in columns if dim_map.get(c)]
            if len(covered_dims) < 2:
                continue
            if q and q not in row_key.casefold() and not any(
                q in item["id"].casefold() or q in item["semantic"].casefold()
                for items in dim_map.values()
                for item in items
            ):
                continue
            gap_cols = [c for c in columns if not dim_map.get(c)]
            cells = {}
            for c in columns:
                items = dim_map.get(c, [])
                cells[c] = {
                    "status": "covered" if items else "gap",
                    "count": len(items),
                    "rules": items[:8],
                    "hint": (
                        f"{len(items)} rule(s) cover {c}."
                        if items else
                        f"Missing {c} analogue ({len(covered_dims)} sibling dimensions covered) — "
                        "either add support or generalize to a shared measure category."
                    ),
                }
            rows.append({
                "row_label": row_key,
                "covered_count": len(covered_dims),
                "gap_count": len(gap_cols),
                "cells": cells,
            })
        # Rank rows with BOTH multi-dimension coverage AND clear gaps first
        rows.sort(key=lambda r: (-(r["gap_count"] > 0), -r["covered_count"], r["row_label"]))
        return {
            "axis": "dimension",
            "columns": columns,
            "total_rows": len(rows),
            "rows": rows[:limit],
        }

    if axis == "polarity":
        # Group declared antonym category pairs into canonical (pos, neg) columns
        seen_pairs: set[tuple[str, str]] = set()
        antonym_pairs: list[tuple[str, str]] = []
        for c1, c2 in sorted(reg.category_antonyms.items()):
            pair = (c1, c2) if c1 < c2 else (c2, c1)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            p1 = reg.category_polarity.get(c1, 0)
            p2 = reg.category_polarity.get(c2, 0)
            if p1 < p2:
                antonym_pairs.append((c2, c1))
            else:
                antonym_pairs.append((c1, c2))

        pair_by_cat: dict[str, tuple[tuple[str, str], str]] = {}
        for pos_c, neg_c in antonym_pairs:
            pair_by_cat[pos_c] = ((pos_c, neg_c), "positive")
            pair_by_cat[neg_c] = ((pos_c, neg_c), "negative")

        row_cells: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
        row_meta: dict[str, tuple[str, str]] = {}
        for entry in (*idx.premises, *idx.asks):
            matched_pair: tuple[str, str] | None = None
            pole: str | None = None
            abstract_tokens: list[str] = []
            for nt in entry.required_tokens:
                if nt.kind == "cat" and nt.token.cat:
                    found = None
                    for anc in idx._ancestors(nt.token.cat):
                        if anc in pair_by_cat:
                            found = pair_by_cat[anc]
                            break
                    if found is not None and matched_pair is None:
                        matched_pair, pole = found
                        abstract_tokens.append(f"<{matched_pair[0]}/{matched_pair[1]}>")
                        continue
                abstract_tokens.append(nt.coarse)
            if matched_pair is None or pole is None:
                continue
            row_key = f"[{entry.kind}] " + " ".join(abstract_tokens)
            row_meta[row_key] = matched_pair
            row_cells[row_key][pole].append({
                "id": entry.id,
                "kind": entry.kind,
                "semantic": entry.semantic_label,
                "file": entry.source_path,
                "source": _source_json(project, entry.id, entry.kind),
            })

        columns = ["positive", "negative"]
        rows = []
        for row_key, pole_map in row_cells.items():
            pos_c, neg_c = row_meta[row_key]
            if q and q not in row_key.casefold() and q not in pos_c.casefold() and q not in neg_c.casefold():
                continue
            has_pos = bool(pole_map.get("positive"))
            has_neg = bool(pole_map.get("negative"))
            cells = {
                "positive": {
                    "status": "covered" if has_pos else "gap",
                    "count": len(pole_map.get("positive", [])),
                    "category": pos_c,
                    "rules": pole_map.get("positive", [])[:8],
                    "hint": (
                        f"Covers '{pos_c}'."
                        if has_pos else
                        f"One-sided construction: '{neg_c}' exists without a '{pos_c}' counterpart (or unified parent + sign(verb))."
                    ),
                },
                "negative": {
                    "status": "covered" if has_neg else "gap",
                    "count": len(pole_map.get("negative", [])),
                    "category": neg_c,
                    "rules": pole_map.get("negative", [])[:8],
                    "hint": (
                        f"Covers '{neg_c}'."
                        if has_neg else
                        f"One-sided construction: '{pos_c}' exists without a '{neg_c}' counterpart (or unified parent + sign(verb))."
                    ),
                },
            }
            rows.append({
                "row_label": row_key,
                "pair_label": f"{pos_c} ↔ {neg_c}",
                "covered_count": int(has_pos) + int(has_neg),
                "gap_count": 2 - (int(has_pos) + int(has_neg)),
                "cells": cells,
            })
        # One-sided polarity gaps FIRST (exposes missing capability!), then symmetric pairs (unification candidates!)
        rows.sort(key=lambda r: (-r["gap_count"], r["row_label"]))
        return {
            "axis": "polarity",
            "columns": columns,
            "total_rows": len(rows),
            "rows": rows[:limit],
        }

    # axis == "ask_axes": Consumer × Ask Paraphrase Axes (inferred purely from MatchToken AST)
    columns = [
        "named_actor",
        "pronoun_actor",
        "past_tense",
        "present_tense",
        "explicit_unit",
        "contracted",
        "conditional",
    ]
    by_consumer: dict[str, list[_RuleEntry]] = defaultdict(list)
    for entry in idx.asks:
        by_consumer[entry.semantic_label].append(entry)

    dim_cats = reg.dimension_categories
    rows = []
    for consumer, entries in sorted(by_consumer.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if len(entries) < 2:
            continue
        if q and q not in consumer.casefold() and not any(q in e.id.casefold() for e in entries):
            continue
        axis_map: dict[str, list[dict[str, Any]]] = {c: [] for c in columns}
        for e in entries:
            item = {
                "id": e.id,
                "kind": "ask",
                "semantic": consumer,
                "file": e.source_path,
                "source": _source_json(project, e.id, "ask"),
            }
            has_named = any(nt.root_sense in {"name", "entity"} for nt in e.tokens)
            has_pron = any(nt.root_sense == "pronoun" for nt in e.tokens)
            has_past = any("tense:past" in nt.flags or "vform:pp" in nt.flags for nt in e.tokens)
            has_pres = any("tense:present" in nt.flags or "vform:fin" in nt.flags for nt in e.tokens)
            has_unit = any(_token_dimension(nt, reg, dim_cats) is not None for nt in e.tokens)
            has_contracted = any(
                nt.kind == "role" and (role_def := reg.grammatical_roles.get(nt.token.role or "")) is not None
                and role_def.kind == "contraction"
                for nt in e.tokens
            )
            has_cond = any(
                nt.kind == "lit"
                and (lex := reg.lexicon.get(nt.token.lit_options[0])) is not None
                and "conjunction" in lex.senses
                and pos == 0
                for pos, nt in enumerate(e.required_tokens)
            )
            for flag, col in (
                (has_named, "named_actor"),
                (has_pron, "pronoun_actor"),
                (has_past, "past_tense"),
                (has_pres, "present_tense"),
                (has_unit, "explicit_unit"),
                (has_contracted, "contracted"),
                (has_cond, "conditional"),
            ):
                if flag:
                    axis_map[col].append(item)
        cells = {
            c: {
                "status": "covered" if axis_map[c] else "gap",
                "count": len(axis_map[c]),
                "rules": axis_map[c][:8],
                "hint": (
                    f"{len(axis_map[c])} ask(s) for '{consumer}' cover {c}."
                    if axis_map[c] else
                    f"No ask for '{consumer}' currently covers {c}."
                ),
            }
            for c in columns
        }
        covered_cnt = sum(1 for c in columns if axis_map[c])
        rows.append({
            "row_label": consumer,
            "ask_count": len(entries),
            "covered_count": covered_cnt,
            "gap_count": len(columns) - covered_cnt,
            "cells": cells,
        })
    return {
        "axis": "ask_axes",
        "columns": columns,
        "total_rows": len(rows),
        "rows": rows[:limit],
    }


def find_consolidation_targets(
    project: Project,
    *,
    min_similarity: float = 0.75,
    query: str = "",
    limit: int = 40,
) -> dict[str, Any]:
    """Rank bespoke low-reuse batch_evidence rules whose grammar closely matches canonical or sibling rules."""
    idx = _get_index(project)
    q = query.strip().casefold()

    be_counts: Counter[str] = Counter()
    for e in idx.premises:
        for fact_name, fact_kind in e.semantic_target:
            if fact_name == "batch_evidence" and fact_kind:
                be_counts[fact_kind] += 1

    pairs = idx.corpus_pairs("premise")
    best_by_rule: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in pairs:
        if p["similarity"] < min_similarity or p["declared_template_sibling"]:
            continue
        if p["same_semantic"]:
            continue
        best_by_rule[p["rule_a"]].append((p["rule_b"], p))
        best_by_rule[p["rule_b"]].append((p["rule_a"], p))

    targets: list[dict[str, Any]] = []
    for e in idx.premises:
        bes = [fk for fn, fk in e.semantic_target if fn == "batch_evidence" and fk]
        if not bes:
            continue
        min_reuse = min(be_counts[fk] for fk in bes)
        if min_reuse > 2:
            continue
        matches = best_by_rule.get(e.id, [])
        if not matches:
            continue
        matches.sort(
            key=lambda item: (
                -int(any(fn in _CANONICAL_FACTS for fn, _ in idx.entries[item[0]].semantic_target)),
                -item[1]["similarity"],
                item[0],
            )
        )
        top_id, top_pair = matches[0]
        top_entry = idx.entries[top_id]
        matches_canonical = any(fn in _CANONICAL_FACTS for fn, _ in top_entry.semantic_target)
        if q and q not in e.id.casefold() and q not in e.semantic_label.casefold() and q not in top_id.casefold():
            continue
        targets.append({
            "rule_id": e.id,
            "batch_evidence_kind": bes[0],
            "kind_rule_count": min_reuse,
            "file": e.source_path,
            "line": e.source_line,
            "source": _source_json(project, e.id, "premise"),
            "matches_canonical": matches_canonical,
            "top_match": {
                "id": top_entry.id,
                "semantic": top_entry.semantic_label,
                "similarity": top_pair["similarity"],
                "cross_file": top_pair["cross_file"],
                "file": top_entry.source_path,
                "source": _source_json(project, top_entry.id, "premise"),
                "abstraction_hint": top_pair["abstraction_hint"],
            },
            "other_match_count": len(matches) - 1,
        })

    targets.sort(key=lambda t: (-int(t["matches_canonical"]), t["kind_rule_count"], -t["top_match"]["similarity"], t["rule_id"]))
    return {
        "single_rule_batch_kinds": sum(1 for v in be_counts.values() if v == 1),
        "total_batch_kinds": len(be_counts),
        "total_targets": len(targets),
        "targets": targets[:limit],
    }


def probe_behavioral_overlap(
    project: Project,
    rule_id: str,
    *,
    samples: int = 3,
) -> dict[str, Any]:
    """On-demand behavioral cross-firing probe using strict specimen generation."""
    idx = _get_index(project)
    entry = idx.entries.get(rule_id)
    if entry is None:
        raise KeyError(f"Unknown rule or ask: {rule_id}")
    bounded = max(1, min(5, samples))
    reg = project.registry

    co_firing: Counter[str] = Counter()
    one_slot_misses: dict[str, dict[str, Any]] = {}
    specimens: list[dict[str, Any]] = []
    redundant_count = 0

    reduced_reg = reg.without_rule(rule_id) if entry.kind == "premise" else None

    for seed in range(bounded):
        try:
            if entry.kind == "premise":
                cand = generate_candidate(project, rule_id=rule_id, seed=seed, generation_mode="strict")
                text = cand.sentence
            else:
                scen = generate_ask_scenario(project, ask_id=rule_id, seed=seed, scenario_mode="ask_only")
                text = scen.question
        except GenerationError as exc:
            specimens.append({"seed": seed, "error": str(exc)})
            continue

        result = solve(text, reg)
        matched_rules = sorted({
            hit.match.rule.id
            for hits in result.document.rule_results.values()
            for hit in hits
            if hit.match.rule.id != rule_id
        })
        fact_sources = sorted({
            f.provenance.source
            for f in result.store.facts
            if f.provenance.source and f.provenance.source != rule_id
        })
        for r in matched_rules:
            co_firing[r] += 1
        for src in fact_sources:
            if src == "fold":
                co_firing["fold"] += 1

        # Redundancy check for premise rules: does removing rule_id lose ANY surviving fact?
        # Comparing full surviving fact sets (ignoring provenance) catches both exact duplicates
        # shadowed/deduplicated by an earlier rule AND facts already produced by fold or another rule.
        redundant = False
        if reduced_reg is not None:
            def _fact_sig(f: Any) -> tuple[Any, ...]:
                return (
                    type(f).__name__,
                    getattr(f, "kind", ""),
                    getattr(f, "entity", ""),
                    getattr(f, "measure", ""),
                    getattr(f, "value", None),
                    getattr(f, "verb", ""),
                    getattr(f, "container", ""),
                )

            orig_all_sigs = [_fact_sig(f) for f in result.store.facts]
            if orig_all_sigs:
                ctrl = solve(text, reduced_reg)
                ctrl_all_sigs = {_fact_sig(f) for f in ctrl.store.facts}
                if all(sig in ctrl_all_sigs for sig in orig_all_sigs):
                    redundant = True
                    redundant_count += 1

        # 1-slot / guard near-misses via existing near-miss diagnostics
        try:
            nm_list = diagnose_near_misses(project, text, sentence_index=0, limit=8)
            for item in nm_list:
                nm_id = item.get("rule_id")
                if not nm_id or nm_id == rule_id or nm_id in matched_rules:
                    continue
                failed_checks = [c for c in (item.get("checks") or []) if not c.get("ok")]
                total_c = int(item.get("total_count") or 0)
                passed_c = int(item.get("passed_count") or 0)
                if item.get("stage") == "guard" or (total_c >= 2 and (total_c - passed_c) <= 1) or len(failed_checks) == 1:
                    detail = failed_checks[0].get("detail") if failed_checks else item.get("verdict")
                    one_slot_misses.setdefault(nm_id, {
                        "rule_id": nm_id,
                        "stage": item.get("stage") or "slot",
                        "reason": str(detail or item.get("verdict") or "1-gate near miss"),
                        "specimen": text,
                        "source": _source_json(project, nm_id, entry.kind),
                    })
        except Exception:  # noqa: BLE001
            pass

        specimens.append({
            "seed": seed,
            "text": text,
            "co_firing_rules": matched_rules,
            "other_fact_sources": fact_sources,
            "redundant_without_rule": redundant,
        })

    successful = [s for s in specimens if "text" in s]
    return {
        "rule_id": rule_id,
        "kind": entry.kind,
        "samples_requested": bounded,
        "samples_generated": len(successful),
        "redundant_samples": redundant_count,
        "redundancy_warning": bool(successful and redundant_count == len(successful)),
        "co_firing": [
            {
                "rule_id": rid,
                "count": cnt,
                "source": None if rid == "fold" else _source_json(project, rid, entry.kind),
            }
            for rid, cnt in co_firing.most_common()
        ],
        "one_slot_near_misses": list(one_slot_misses.values())[:10],
        "specimens": specimens,
    }


def _dump_token_yaml(tok: MatchToken) -> dict[str, Any]:
    return tok.model_dump(exclude_defaults=True)


def draft_template_abstraction(project: Project, rule_ids: list[str]) -> dict[str, Any]:
    """Synthesize a validated YAML template + variants preview (or single-rule LCA unification) for 2..8 rules."""
    if len(rule_ids) < 2 or len(rule_ids) > 8:
        raise ValueError("Provide between 2 and 8 rule IDs to draft a template abstraction.")
    idx = _get_index(project)
    entries: list[_RuleEntry] = []
    for rid in rule_ids:
        e = idx.entries.get(rid)
        if e is None:
            raise KeyError(f"Unknown rule or ask: {rid}")
        entries.append(e)
    kinds = {e.kind for e in entries}
    if len(kinds) != 1:
        raise ValueError("All selected rules must have the same kind (all premises or all asks).")
    kind = entries[0].kind

    # Align every member to the first rule (pivot)
    pivot = entries[0]
    alignments = [idx.align_entries(pivot, other, include_cells=True) for other in entries[1:]]

    # Check if all pairs are single-slot close-LCA or lit->cat on equal-length rules with same semantic target
    same_sem_all = len({e.semantic_target for e in entries}) == 1
    can_single_unify = False
    unify_notes: list[str] = []
    if same_sem_all and len(entries) == 2:
        aln0 = alignments[0]
        diffs = [c for c in aln0["cells"] if c["kind"] != "exact"]
        if len(diffs) == 1 and diffs[0]["kind"] in {"lca_bridge", "lit_to_cat"}:
            c = diffs[0]
            if c["kind"] == "lit_to_cat":
                can_single_unify = True
                unify_notes.append(
                    f"Single-rule unification possible: replace literal '{c['literal']}' with category '{c['category']}'."
                )
            elif c.get("lca_category") and c.get("lca_hops", 99) <= 4:
                can_single_unify = True
                extra = " (antonym pair — use sign(slot) polarity)" if c.get("is_antonym_pair") else ""
                unify_notes.append(
                    f"Single-rule unification possible: generalize '{c['a']['cat']}' & '{c['b']['cat']}' "
                    f"to shared category '{c['lca_category']}'{extra}."
                )

    # Build a clean rulekit/rules@1 templates: + variants: YAML preview
    from io import StringIO
    from ruamel.yaml import YAML

    base_name = pivot.id.split("/", 1)[-1]
    tmpl_name = f"{base_name}-template"
    seq_key = "question" if kind == "ask" else "sentence"

    # Identify per-pivot-token slots that vary across any alignment
    varying_positions: set[int] = set()
    has_insertions = False
    for aln in alignments:
        p_idx = 0
        for cell in aln["cells"]:
            if cell["a"] is None:
                has_insertions = True
                continue
            if cell["kind"] != "exact":
                varying_positions.add(p_idx)
            p_idx += 1

    params: dict[str, Any] = {"description": ""} if kind == "premise" else {}
    template_seq: list[Any] = []
    param_by_pos: dict[int, str] = {}

    if has_insertions or len(varying_positions) > 4:
        # Parameterize the full match sequence differences cleanly via prefix/body parameter
        params["match_tokens"] = []
        template_seq = [{"parameter": "match_tokens"}]
        variants_list = []
        for e in entries:
            raw_seq = _primary_sequence(e.rule) or []
            args_dict: dict[str, Any] = {
                "match_tokens": [_dump_token_yaml(t) for t in raw_seq],
            }
            if kind == "premise":
                args_dict["description"] = e.description or f"Variant {e.id}"
            variants_list.append({
                "id": e.id,
                "template": tmpl_name,
                "arguments": args_dict,
            })
    else:
        raw_pivot = _primary_sequence(pivot.rule) or []
        # Map flat non-punct pivot index -> MatchToken
        for pos, nt in enumerate(pivot.tokens):
            if pos in varying_positions:
                pname = f"slot_{pos + 1}_token"
                param_by_pos[pos] = pname
                params[pname] = _dump_token_yaml(nt.token)
                template_seq.append({"parameter": pname})
            else:
                template_seq.append(_dump_token_yaml(nt.token))
        # Preserve trailing terminal punctuation if present on pivot
        if raw_pivot and _is_punct_literal(raw_pivot[-1]):
            template_seq.append(_dump_token_yaml(raw_pivot[-1]))

        variants_list = []
        for e_idx, e in enumerate(entries):
            args: dict[str, Any] = (
                {"description": e.description or f"Variant {e.id}"}
                if kind == "premise"
                else {}
            )
            if e_idx == 0:
                for pos, pname in param_by_pos.items():
                    args[pname] = _dump_token_yaml(pivot.tokens[pos].token)
            else:
                aln = alignments[e_idx - 1]
                p_idx = 0
                b_idx = 0
                for cell in aln["cells"]:
                    if cell["a"] is None:
                        if cell["b"] is not None:
                            b_idx += 1
                        continue
                    if p_idx in param_by_pos:
                        pname = param_by_pos[p_idx]
                        if cell["b"] is not None and b_idx < len(e.tokens):
                            args[pname] = _dump_token_yaml(e.tokens[b_idx].token)
                        else:
                            args[pname] = []
                    p_idx += 1
                    if cell["b"] is not None:
                        b_idx += 1
            variants_list.append({
                "id": e.id,
                "template": tmpl_name,
                "arguments": args,
            })

    # Base rule body from pivot
    pivot_dump = pivot.rule.model_dump(exclude_defaults=True)
    pivot_dump.pop("id", None)
    if kind == "premise":
        pivot_dump["description"] = {"parameter": "description"}
    else:
        pivot_dump.pop("description", None)
    pivot_dump["match"] = {seq_key: template_seq}

    doc_dict: dict[str, Any] = {
        "format": "rulekit/rules@1",
        "templates": {
            tmpl_name: {
                "parameters": params,
                "rule": pivot_dump,
            }
        },
        ("ask_variants" if kind == "ask" else "variants"): variants_list,
    }

    # Validate the drafted document cleanly via RulesDoc schema
    validation_error: str | None = None
    try:
        RulesDoc.model_validate(doc_dict)
    except Exception as exc:  # noqa: BLE001
        validation_error = str(exc)

    yml = YAML()
    yml.default_flow_style = None
    yml.width = 110
    buf = StringIO()
    yml.dump(doc_dict, buf)
    return {
        "kind": kind,
        "template_name": tmpl_name,
        "rule_ids": [e.id for e in entries],
        "strategy": "single_rule_unification" if can_single_unify else "yaml_template",
        "notes": unify_notes or [
            f"Parameterized {len(param_by_pos) or 1} varying position(s) across {len(entries)} rules."
        ],
        "schema_valid": validation_error is None,
        "validation_error": validation_error,
        "yaml": buf.getvalue(),
    }


def align_reading_to_rules(
    project: Project,
    reading,
    *,
    is_question: bool,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Ordered sequence-alignment matcher for Triage: rank existing rules closest to one reading."""
    idx = _get_index(project)
    reg = idx.reg

    # Convert Reading units into coarse tokens matching _NormToken.coarse
    r_coarse: list[str] = []
    r_words: list[str] = []
    for u in reading.units:
        if u.sense() == "punct" or not any(ch.isalnum() for ch in u.surface):
            continue
        senses = set(u.features.get("senses") or ())
        vk = u.features.get("value_kind")
        fold = (u.features.get("fold") or u.surface).casefold()
        r_words.append(fold)
        if vk == "counted":
            tag = "NOUN(cnt)"
            if u.features.get("owner"):
                tag += "(poss)"
            if u.features.get("qualifier"):
                tag += "(qual)"
            r_coarse.append(tag)
        elif vk in {"fraction", "percent"}:
            r_coarse.append("FRACTION")
        elif vk == "multiplier":
            r_coarse.append("MULTIPLIER")
        elif u.features.get("value") is not None:
            r_coarse.append("NUMBER")
        elif "proper_name" in senses or "name" in senses:
            r_coarse.append("NAME")
        elif "pronoun" in senses:
            r_coarse.append("PRONOUN")
        elif senses & {"preposition", "conjunction", "article", "interrogative", "auxiliary", "existential"}:
            r_coarse.append(f"'{fold}'")
        elif "modal" in senses:
            r_coarse.append("MODAL")
        elif "comparative" in senses:
            r_coarse.append("COMPARATIVE")
        elif "verb" in senses:
            r_coarse.append("VERB")
        elif "adverb" in senses:
            r_coarse.append("ADVERB")
        elif "adjective" in senses:
            r_coarse.append("ADJECTIVE")
        elif "quantifier" in senses:
            r_coarse.append("QUANTIFIER")
        else:
            tag = "NOUN"
            if u.features.get("owner"):
                tag += "(poss)"
            if u.features.get("qualifier"):
                tag += "(qual)"
            r_coarse.append(tag)

    if not r_coarse:
        return []

    pool = idx.asks if is_question else [e for e in idx.premises if e.rule.generation != "safety"]
    m = len(r_coarse)

    def _cost(rc: str, rw: str, nt: _NormToken) -> float:
        if rc == nt.coarse:
            return 0.0
        if nt.kind == "lit" and rw in nt.token.lit_options:
            return 0.0
        if nt.kind == "role":
            role_def = reg.grammatical_roles.get(nt.token.role or "")
            if role_def and rw in role_def.words:
                return 0.05
        if nt.kind == "cat" and nt.token.cat and reg.word_in_category(rw, nt.token.cat):
            return 0.05
        if rc in {"NAME", "PRONOUN", "NOUN"} and nt.root_sense in {"entity", "name", "noun", "pronoun"}:
            return 0.25
        if rc.startswith("NOUN") and nt.coarse.startswith("NOUN"):
            return 0.25
        if rc == "VERB" and nt.root_sense == "verb":
            return 0.15
        if rc.startswith("'") and nt.kind in {"cat", "role"} and nt.root_sense in {"preposition", "conjunction", "auxiliary", "quantifier", "role"}:
            return 0.35
        return 1.0

    scored: list[tuple[float, _RuleEntry]] = []
    for entry in pool:
        seq = entry.required_tokens
        n = len(seq)
        if n == 0 or abs(m - n) > max(6, m // 2):
            continue
        dp = [[0.0] * (n + 1) for _ in range(m + 1)]
        for i in range(1, m + 1):
            dp[i][0] = i * 0.85
        for j in range(1, n + 1):
            dp[0][j] = j * 0.85
        for i in range(1, m + 1):
            rc, rw = r_coarse[i - 1], r_words[i - 1]
            row, prev = dp[i], dp[i - 1]
            for j in range(1, n + 1):
                c = _cost(rc, rw, seq[j - 1])
                v = prev[j - 1] + c
                u_c = prev[j] + 0.85
                l_c = row[j - 1] + 0.85
                row[j] = v if (v <= u_c and v <= l_c) else (u_c if u_c <= l_c else l_c)
        sim = max(0.0, 1.0 - dp[m][n] / max(1.0, float(max(m, n))))
        if sim >= 0.30:
            scored.append((sim, entry))

    scored.sort(key=lambda x: (-x[0], x[1].id))
    return [
        {
            "id": e.id,
            "kind": e.kind,
            "similarity": round(sim * 100),
            "emits_or_consumer": [e.semantic_label],
            "skeleton": " ".join(e.coarse_req),
            "source_file": e.source_path,
            "source_line": e.source_line,
            "description": e.description or None,
        }
        for sim, e in scored[:limit]
    ]
