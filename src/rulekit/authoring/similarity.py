"""Deterministic rule-similarity, alignment, motif, symmetry, and template-drafting tools.

Strictly read-only against the live Registry and on-disk packs. Zero hardcoded
word lists: every category distance, antonym/polarity pair, dimension family,
and closed-class vs. content sense distinction is derived purely from compiled
Registry structures.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from threading import Lock
from typing import Any, Literal

from ..data.project import Project
from ..data.registry import Registry
from ..data.schemas import AskRule, MatchToken, PatternRule
from ..generation.analysis_diagnostics import diagnose_near_misses
from ..generation.sample import GenerationError
from ..kernel.engine import solve
from ..kernel.patterns import is_batch_fact
from ..kernel.temporal import PAST, PRESENT, factual_perspective, logic_perspective
from .evidence_usage import batch_routes, declared_asks, evidence_profile, fact_reachability_index
from .pattern_drafts import rule_body, template_preview, variant_fields
from .pattern_probes import answer_change, coverage_checks, evidence_changes, generate_specimen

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

    @cached_property
    def evidence(self):
        return evidence_profile(self.rule)

    @cached_property
    def contract(self) -> dict:
        return {key: value for key, value in rule_body(self.rule).items()
                if key not in {"description", "match"}}


def _migration_rank(a: _RuleEntry, b: _RuleEntry) -> int:
    """Rank already similar candidates without changing their token scores."""
    left, right = a.evidence, b.evidence
    if not left.declarations or not right.declarations:
        return 5
    if left == right:
        same_grammar = a.rule.match == b.rule.match and a.rule.where == b.rule.where
        return 1 if same_grammar else 2
    return 3 if left.inputs & right.inputs else 4


def _migration_fields(rank: int) -> dict:
    return {"migration_rank": rank, "evidence_relation": {
        1: "identical", 2: "identical", 3: "related", 4: "incompatible", 5: "unknown",
    }[rank]}


def _split_contract_differences(fields: list[str]) -> tuple[list[str], list[str]]:
    """Separate runtime rule-contract differences from generation-only metadata."""
    runtime = [f for f in fields if f != "generation" and not f.startswith("generation_")]
    generation = [f for f in fields if f == "generation" or f.startswith("generation_")]
    return runtime, generation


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
        self._template_entries_cache: dict[bool, list[dict[str, Any]]] = {}
        self._build()

    def make_ephemeral_entry(
        self,
        rule: PatternRule | AskRule,
        *,
        kind: RuleKind | None = None,
        source_path: str | None = "<draft>",
        source_line: int | None = None,
        template_key: tuple[Path, str] | None = None,
    ) -> _RuleEntry | None:
        """Normalize a standalone or unsaved rule/ask into a ``_RuleEntry`` without mutating the index."""
        resolved_kind: RuleKind = kind or ("ask" if isinstance(rule, AskRule) else "premise")
        seq = _primary_sequence(rule)
        if seq is None:
            return None
        flat = _flatten_with_paths(seq)
        norm = tuple(
            _normalize_token(tok, path, is_opt, self.reg)
            for tok, path, is_opt in flat
            if not _is_punct_literal(tok)
        )
        if not norm:
            return None
        req = tuple(t for t in norm if not t.is_optional)
        coarse_req = tuple(t.coarse for t in req)
        sem_target, sem_label = _semantic_info(rule)
        return _RuleEntry(
            id=rule.id,
            kind=resolved_kind,
            rule=rule,
            tokens=norm,
            required_tokens=req,
            coarse_req=coarse_req,
            semantic_target=sem_target,
            semantic_label=sem_label,
            source_path=source_path,
            source_line=source_line,
            template_key=template_key,
            description=(getattr(rule, "description", None) or "").strip(),
        )

    def _build(self) -> None:
        sidx = self.project.source_index
        root = self.project.root.parent.parent if self.project.root.parent.name == "projects" else self.project.root

        def add_rule(rule: PatternRule | AskRule, kind: RuleKind) -> None:
            ref = sidx.asks.get(rule.id) if kind == "ask" else sidx.rules.get(rule.id)
            tmpl_ref = sidx.rule_templates.get(rule.id)
            tmpl = (tmpl_ref.path.resolve(), tmpl_ref.label) if tmpl_ref else None
            entry = self.make_ephemeral_entry(
                rule,
                kind=kind,
                source_path=_relative_or_str(ref.path, root) if ref else None,
                source_line=ref.line if ref else None,
                template_key=tmpl,
            )
            if entry is None:
                return
            self.entries[rule.id] = entry
            if kind == "premise":
                self.premises.append(entry)
            else:
                self.asks.append(entry)
            self._by_semantic[kind][entry.semantic_target].append(rule.id)
            coarse_req = entry.coarse_req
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

        for rule in self.reg.rules:
            add_rule(rule, "premise")
        for ask in self.reg.asks:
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
            **_migration_fields(_migration_rank(a, b)),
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

    def find_similar_for_entry(
        self,
        entry: _RuleEntry,
        *,
        min_similarity: float = 0.65,
        limit: int = 10,
        include_cells: bool = True,
        exclude_ids: set[str] | None = None,
        standalone_only: bool = False,
    ) -> tuple[list[dict[str, Any]], float]:
        """Full-recall similarity search for an ephemeral/draft rule against this cached index.

        Returns ``(neighbors, closest_similarity)`` where ``closest_similarity`` records
        the best alignment score seen even if below ``min_similarity``.
        """
        pool = self.asks if entry.kind == "ask" else self.premises
        excluded = exclude_ids or set()
        ca = Counter(entry.coarse_req)
        la = len(entry.required_tokens)

        scored: list[tuple[float, _RuleEntry, dict[str, Any], SimilarityBucket]] = []
        closest_sim = 0.0
        for other in pool:
            if other.id == entry.id or other.id in excluded:
                continue
            if standalone_only and other.template_key is not None:
                continue
            lb = len(other.required_tokens)
            max_req = max(1, la, lb)
            shared_coarse = sum((ca & Counter(other.coarse_req)).values())
            # Generous pre-filter preserves recall even when 3-grams do not overlap
            if shared_coarse / max_req < 0.30 and other.semantic_target != entry.semantic_target:
                continue
            aln = self.align_entries(entry, other, include_cells=False)
            sim = aln["similarity"]
            if sim > closest_sim:
                closest_sim = sim
            same_sem = aln["same_semantic"]
            unequal = la != lb
            c_max = max(aln["containment_a_in_b"], aln["containment_b_in_a"])
            if sim >= min_similarity:
                bucket: SimilarityBucket = "merge_template" if same_sem else "cross_domain_twin"
            elif unequal and c_max >= 0.88 and sim >= max(0.55, min_similarity - 0.12):
                bucket = "subsumption"
            else:
                continue
            scored.append((sim, other, aln, bucket))

        scored.sort(key=lambda item: (item[2]["migration_rank"], -item[0], not item[2]["same_semantic"], item[1].id))
        neighbors: list[dict[str, Any]] = []
        for _sim, other, aln, bucket in scored[: max(1, limit)]:
            full_aln = self.align_entries(entry, other, include_cells=True) if include_cells else aln
            contract_diffs = variant_fields([entry.contract, other.contract])
            runtime_diffs, gen_diffs = _split_contract_differences(contract_diffs)
            row: dict[str, Any] = {
                "id": other.id,
                "kind": other.kind,
                "bucket": bucket,
                "similarity": full_aln["similarity"],
                "exact_similarity": full_aln["exact_similarity"],
                "containment_a_in_b": full_aln["containment_a_in_b"],
                "containment_b_in_a": full_aln["containment_b_in_a"],
                "same_semantic": full_aln["same_semantic"],
                **_migration_fields(full_aln["migration_rank"]),
                "semantic": other.semantic_label,
                "contract_differences": contract_diffs,
                "runtime_contract_differences": runtime_diffs,
                "generation_differences": gen_diffs,
                "template_name": other.template_key[1] if other.template_key else None,
                "template_file": str(other.template_key[0]) if other.template_key else None,
                "file": other.source_path,
                "line": other.source_line,
                "source": _source_json(self.project, other.id, other.kind),
                "description": other.description,
                "lca_bridges": full_aln["lca_bridges"],
                "lit_upgrades": full_aln["lit_upgrades"],
                "abstraction_hint": full_aln["abstraction_hint"],
            }
            if include_cells:
                row["cells"] = full_aln.get("cells", [])
            neighbors.append(row)
        return neighbors, round(closest_sim, 4)

    def template_default_entries(self, *, include_local: bool = True) -> list[dict[str, Any]]:
        """Cached default-expanded ``_RuleEntry`` records for shared (and optionally local) templates."""
        cached = self._template_entries_cache.get(include_local)
        if cached is not None:
            return cached

        from ..data.rule_templates import expand_rule_template
        from ..data.schemas import TemplateVariant
        from ..lint.templates import _normalized_template_sig

        sidx = self.project.source_index
        root = self.project.root.parent.parent if self.project.root.parent.name == "projects" else self.project.root
        records: list[dict[str, Any]] = []

        def add_tmpl(scope: Literal["shared", "local"], owner_pack, tpath: Path, tname: str, tmpl) -> None:
            resolved = tpath.resolve()
            dummy = TemplateVariant(id=f"_tmpl_default/{owner_pack.name}/{tname}", template=tname)
            try:
                expanded, _ = expand_rule_template(tmpl, dummy)
                is_ask = (
                    tmpl.kind == "ask"
                    or (tmpl.kind is None and ("resolves" in expanded or "interpretations" in expanded))
                )
                model = AskRule if is_ask else PatternRule
                rule_obj = model.model_validate(expanded)
            except Exception:  # noqa: BLE001
                return
            kind: RuleKind = "ask" if is_ask else "premise"
            src_ref = sidx.template_defs.get((str(resolved), tname))
            entry = self.make_ephemeral_entry(
                rule_obj,
                kind=kind,
                source_path=_relative_or_str(resolved, root),
                source_line=src_ref.line if src_ref else 1,
                template_key=(resolved, tname),
            )
            if entry is None:
                return
            records.append({
                "scope": scope,
                "pack": owner_pack.name,
                "owner_pack": owner_pack,
                "path": resolved,
                "rel_path": resolved.relative_to(owner_pack.root.resolve()).as_posix(),
                "display_file": _relative_or_str(resolved, root),
                "name": tname,
                "kind": kind,
                "description": (tmpl.description or "").strip(),
                "parameter_names": sorted(tmpl.parameters),
                "signature": _normalized_template_sig(tmpl),
                "source": src_ref.to_json() if src_ref else {
                    "path": str(resolved), "line": 1, "column": 1, "kind": "template", "label": tname,
                },
                "entry": entry,
                "template": tmpl,
            })

        for pack in self.project.packs:
            for tpath in sorted(pack.templates):
                for tname, tmpl in sorted(pack.templates[tpath].templates.items()):
                    add_tmpl("shared", pack, tpath, tname, tmpl)
            if include_local:
                for doc_idx, doc in enumerate(pack.rules):
                    doc_path = pack.rule_doc_paths[doc_idx] if doc_idx < len(pack.rule_doc_paths) else pack.root
                    for tname, tmpl in sorted(doc.templates.items()):
                        add_tmpl("local", pack, doc_path, tname, tmpl)

        self._template_entries_cache[include_local] = records
        return records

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
        hint = f"Declared siblings of YAML template '{a.template_key[1]}'."
        for bridge in lca_bridges:
            hint += (f" Compare the two category gates '{bridge['cat_a']}' and "
                     f"'{bridge['cat_b']}' before changing their shared template.")
        return hint
    ant_bridges = [br for br in lca_bridges if br.get("is_antonym_pair")]
    if ant_bridges:
        br = ant_bridges[0]
        lca = br.get("lca_category") or "shared parent"
        return (
            f"Antonym category pair '{br['cat_a']}' ↔ '{br['cat_b']}' "
            f"(LCA '{lca}', {br['lca_hops']} hops) — check how each polarity changes the reading."
        )
    if lit_upgrades:
        u = lit_upgrades[0]
        return (
            f"Literal '{u['literal']}' aligns to category '{u['category']}' — "
            "check which additional forms the category would admit."
        )
    if len(lca_bridges) in (1, 2) and similarity >= 0.78:
        br = lca_bridges[0]
        lca = br.get("lca_category") or "shared sense"
        if same_sem:
            return (
                f"Differs in {len(lca_bridges)} slot(s): '{br['cat_a']}' ↔ '{br['cat_b']}' "
                f"(LCA '{lca}', {br['lca_hops']} hops) — compare the two category gates before sharing."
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
        return "Similar grammar and output type. Compare guards, bindings and generation before sharing."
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
        contract_diffs = variant_fields([entry.contract, other.contract])
        runtime_diffs, gen_diffs = _split_contract_differences(contract_diffs)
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
            **_migration_fields(aln["migration_rank"]),
            "contract_differences": contract_diffs,
            "runtime_contract_differences": runtime_diffs,
            "generation_differences": gen_diffs,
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
    neighbors.sort(key=lambda r: (bucket_order[r["bucket"]], r["migration_rank"], -r["similarity"], r["id"]))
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
    contract_diffs = variant_fields([ea.contract, eb.contract])
    runtime_diffs, gen_diffs = _split_contract_differences(contract_diffs)
    aln["contract_differences"] = contract_diffs
    aln["runtime_contract_differences"] = runtime_diffs
    aln["generation_differences"] = gen_diffs
    aln["evidence_only_a"] = sorted(ea.evidence.declarations - eb.evidence.declarations)
    aln["evidence_only_b"] = sorted(eb.evidence.declarations - ea.evidence.declarations)
    aln["shared_inputs"] = sorted(ea.evidence.inputs & eb.evidence.inputs)
    for bridge in aln["lca_bridges"]:
        if parent := bridge.get("lca_category"):
            extra = idx._members(parent) - idx._members(bridge["cat_a"]) - idx._members(bridge["cat_b"])
            bridge["additional_member_count"] = len(extra)
            bridge["additional_member_examples"] = sorted(extra)[:5]
    hint_parts = [aln["abstraction_hint"]] if aln.get("abstraction_hint") else []
    if runtime_diffs:
        hint_parts.append(
            "Compare differing runtime fields before sharing: " + ", ".join(runtime_diffs) + "."
        )
    if gen_diffs:
        hint_parts.append(
            "Generation metadata differs: " + ", ".join(gen_diffs) + "."
        )
    if any(b.get("additional_member_count") for b in aln["lca_bridges"]):
        hint_parts.append("The parent includes additional forms. Retain the individual gates.")
    aln["abstraction_hint"] = " ".join(hint_parts)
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

    # Preserve structural scores, but avoid assigning siblings to an unrelated
    # group just because the latter has an identical surface skeleton.
    filtered.sort(key=lambda p: p["migration_rank"])
    # Greedy tight clustering: seed from strongest pairs so giant transitive chains don't swallow unrelated rules
    adj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in filtered:
        adj[p["rule_a"]].append(p)
        adj[p["rule_b"]].append(p)

    assigned: set[str] = set()
    clusters: list[dict[str, Any]] = []
    clustered_pairs = 0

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
        rep = idx.entries[ra]
        if q:
            haystack = " ".join([
                *(e.id for e in member_entries),
                *files,
                *sems,
                " ".join(rep.coarse_req),
            ]).casefold()
            if q not in haystack:
                continue

        clustered_pairs += len(internal_edges)
        cl_diffs = variant_fields([e.contract for e in member_entries])
        cl_runtime_diffs, cl_gen_diffs = _split_contract_differences(cl_diffs)
        clusters.append({
            "cluster_id": f"{kind}-cl-{len(clusters) + 1}",
            **_migration_fields(max(_migration_rank(a, b) for i, a in enumerate(member_entries)
                                    for b in member_entries[i + 1:])),
            "kind": kind,
            "bucket": dominant_bucket,
            "size": len(member_entries),
            "avg_similarity": round(avg_sim, 4),
            "cross_file": len(files) > 1,
            "files": files,
            "semantics": sems,
            "contract_differences": cl_diffs,
            "runtime_contract_differences": cl_runtime_diffs,
            "generation_differences": cl_gen_diffs,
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

    clusters.sort(key=lambda c: (c["migration_rank"], -c["size"], -c["avg_similarity"], c["members"][0]["id"]))
    total = len(clusters)
    page = clusters[offset : offset + limit]
    return {
        "kind": kind,
        "total_clusters": total,
        "total_pairs_matched": len(filtered),
        "pairs_in_clusters": clustered_pairs,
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


def _tense_signals(entry: _RuleEntry, idx: _SimilarityIndex) -> dict[str, list[str]]:
    """Identify structural cues, including category-bound auxiliaries and copulas."""
    signals = {PAST: [], PRESENT: []}
    for token in entry.tokens:
        t = token.token
        if t.simple_tense:
            for tense in signals:
                if t.simple_tense in (tense, "either"):
                    signals[tense].append(f"simple_tense={t.simple_tense}")
            continue
        if t.bare_form or t.present_participle or t.past_participle:
            continue
        if t.lit is not None:
            forms = t.lit_options
        elif t.cat and (token.root_sense in {"verb", "auxiliary", "modal"} or t.finite_form):
            forms = idx._members(t.cat)
        else:
            continue
        found = set()
        for form in forms:
            tense = factual_perspective(form, idx.reg)
            if tense is None and (t.finite_form or t.singular_finite):
                tense = logic_perspective(form, idx.reg, singular=t.singular_finite)
            if tense in signals and tense not in found:
                signals[tense].append(t.cat or form)
                found.add(tense)
                if len(found) == 2:
                    break
    # An isolated participle is only a surface cue. A finite auxiliary
    # takes precedence (for example, a present perfect construction).
    if not any(signals.values()) and any(nt.token.past_participle for nt in entry.tokens):
        signals[PAST].append("past_participle (form only)")
    return signals


def _bidirectional_gates(idx: _SimilarityIndex, pairs: list[tuple[str, str]]) -> dict[str, tuple[str, str]]:
    """Recognize a single gate that explicitly admits members of both poles.

    Require the narrowest same-sense pair covering the entire gate. A broad
    category that happens to include two opposites cannot certify symmetry.
    """
    reg = idx.reg
    matches = defaultdict(list)
    for pos, neg in pairs:
        if not (reg.category_polarity.get(pos, 0) > 0 > reg.category_polarity.get(neg, 0)):
            continue
        positive, negative = idx._members(pos), idx._members(neg)
        both = positive | negative
        pos_only, neg_only = positive - negative, negative - positive
        for cat, members in reg.category_members.items():
            if len(members) < 2 or pos_only.isdisjoint(members) or neg_only.isdisjoint(members):
                continue
            if (reg.root_sense(pos) == reg.root_sense(cat) == reg.root_sense(neg)
                    and idx._members(cat) <= both):
                matches[cat].append((pos, neg))
    # A comparison can also belong to a broader scale. Keep a pair only
    # if both its sides refine every alternative in the same direction.
    gates = {}
    for cat, pairs_for_gate in matches.items():
        narrowest = [
            (pos, neg) for pos, neg in pairs_for_gate
            if all(idx._members(pos) <= idx._members(p) and idx._members(neg) <= idx._members(n)
                   for p, n in pairs_for_gate)
        ]
        if len(narrowest) == 1:
            gates[cat] = narrowest[0]
    return gates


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
                        f"No {c} cue in this group of {len(covered_dims)} dimensions. "
                        "Test an analogous question before extending a category."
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

        mixed = _bidirectional_gates(idx, antonym_pairs)
        pair_by_cat: dict[str, tuple[tuple[str, str], tuple[str, ...]]] = {}
        for pos_c, neg_c in antonym_pairs:
            pair_by_cat[pos_c] = ((pos_c, neg_c), ("positive",))
            pair_by_cat[neg_c] = ((pos_c, neg_c), ("negative",))

        row_cells: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
        row_meta: dict[str, tuple[str, str]] = {}
        for entry in (*idx.premises, *idx.asks):
            matched_pair: tuple[str, str] | None = None
            poles: tuple[str, ...] = ()
            abstract_tokens: list[str] = []
            for nt in entry.required_tokens:
                if nt.kind == "cat" and nt.token.cat:
                    found = None
                    for anc in idx._ancestors(nt.token.cat):
                        if anc in pair_by_cat:
                            found = pair_by_cat[anc]
                            break
                    if found is None and nt.token.cat in mixed:
                        found = mixed[nt.token.cat], ("positive", "negative")
                    if found is not None and matched_pair is None:
                        matched_pair, poles = found
                        abstract_tokens.append(f"<{matched_pair[0]}/{matched_pair[1]}>")
                        continue
                abstract_tokens.append(nt.coarse)
            if matched_pair is None:
                continue
            row_key = f"[{entry.kind}] " + " ".join(abstract_tokens)
            row_meta[row_key] = matched_pair
            record = {
                "id": entry.id,
                "kind": entry.kind,
                "semantic": entry.semantic_label,
                "file": entry.source_path,
                "source": _source_json(project, entry.id, entry.kind),
            }
            for pole in poles:
                row_cells[row_key][pole].append(record)

        columns = ["positive", "negative"]
        rows = []
        for row_key, pole_map in row_cells.items():
            pos_c, neg_c = row_meta[row_key]
            if q and q not in row_key.casefold() and not any(
                q in item["id"].casefold() or q in item["semantic"].casefold()
                for items in pole_map.values() for item in items
            ):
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
                        f"No '{pos_c}' gate in this group. Check for a shared parent or an alternate form."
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
                        f"No '{neg_c}' gate in this group. Check for a shared parent or an alternate form."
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
            signals = _tense_signals(e, idx)
            for tense, cues in signals.items():
                if cues:
                    axis_map[f"{tense}_tense"].append({**item, "signals": cues})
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
                    f"{len(axis_map[c])} ask(s) have a structural cue for {c}."
                    if axis_map[c] else
                    f"No structural cue for {c} was found. Verify with a question before adding a rule."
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
    offset: int = 0,
) -> dict[str, Any]:
    """Rank rare emitters and distinguish declared uses from possible consumer reach."""
    if offset < 0 or limit < 1:
        raise ValueError("Expected a nonnegative offset and positive limit.")
    idx = _get_index(project)
    q = query.strip().casefold()

    be_counts: Counter[str] = Counter()
    for e in idx.premises:
        for fact_name, fact_kind in e.semantic_target:
            if is_batch_fact(fact_name) and fact_kind:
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
        bes = [fk for fn, fk in e.semantic_target if is_batch_fact(fn) and fk]
        if not bes:
            continue
        kind = min(bes, key=be_counts.__getitem__)
        min_reuse = be_counts[kind]
        if min_reuse > 2:
            continue
        matches = best_by_rule.get(e.id, [])
        if not matches:
            continue
        matches.sort(
            key=lambda item: (
                item[1]["migration_rank"],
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
            "batch_evidence_kind": kind,
            "kind_rule_count": min_reuse,
            "file": e.source_path,
            "line": e.source_line,
            "source": _source_json(project, e.id, "premise"),
            "matches_canonical": matches_canonical,
            "top_match": {
                "id": top_entry.id,
                **_migration_fields(top_pair["migration_rank"]),
                "semantic": top_entry.semantic_label,
                "similarity": top_pair["similarity"],
                "cross_file": top_pair["cross_file"],
                "file": top_entry.source_path,
                "source": _source_json(project, top_entry.id, "premise"),
                "abstraction_hint": top_pair["abstraction_hint"],
            },
            "other_match_count": len(matches) - 1,
        })

    targets.sort(key=lambda t: (t["top_match"]["migration_rank"], -int(t["matches_canonical"]),
                                t["kind_rule_count"], -t["top_match"]["similarity"], t["rule_id"]))
    page = targets[offset:offset + limit]
    reachable = fact_reachability_index(project.registry)
    routes = batch_routes(project.registry)
    declared, error = declared_asks(project)
    for item in page:
        item["declared_asks"] = declared.get(item["rule_id"], [])
        item["evidence_routes"] = routes.get(item["batch_evidence_kind"], [])
        item["potential_asks"] = reachable.get(f"batch:{item['batch_evidence_kind']}", [])
    return {
        "single_rule_batch_kinds": sum(1 for v in be_counts.values() if v == 1),
        "total_batch_kinds": len(be_counts),
        "total_targets": len(targets),
        "offset": offset,
        "limit": limit,
        "next_offset": offset + limit if offset + limit < len(targets) else None,
        "coverage_error": error,
        "targets": page,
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

    premise = entry.kind == "premise"
    reduced_reg = reg.without_rule(rule_id) if premise else reg.without_ask(rule_id)
    checks, total_checks, coverage_error = coverage_checks(project, entry, reduced_reg)
    for seed in range(bounded):
        try:
            text, sentence_index, options, clean = generate_specimen(project, entry, seed)
        except GenerationError as exc:
            specimens.append({"seed": seed, "error": str(exc), "status": "inconclusive"})
            continue

        result = solve(text, reg, retain_ask=True, **options)
        control = solve(text, reduced_reg, retain_ask=True, **options)
        if not premise and result.question:
            sentence_index = result.question.sentence_index
        matched_rules = sorted({
            hit.match.rule.id
            for hit in result.document.rule_results.get(sentence_index, ())
            if hit.match.rule.id != rule_id
        })
        fact_sources = sorted({
            f.provenance.source
            for f in result.store.facts
            if f.provenance.sentence == sentence_index and f.provenance.source != rule_id
        })
        for r in matched_rules:
            co_firing[r] += 1
        for src in fact_sources:
            if src == "fold":
                co_firing["fold"] += 1

        changes = evidence_changes(result.store.facts, control.store.facts)
        reason = None
        if premise:
            if not clean:
                reason = "The target reading was incomplete."
            elif not any(f.provenance.sentence == sentence_index for f in result.store.facts):
                reason = "No evidence was emitted for the target sentence."
        else:
            chosen = result.matched_ask(reg)
            if not chosen or chosen[0].id != rule_id:
                reason = "The original reader chose a different ask or none."
            elif not result.answer.committed:
                reason = "The original question produced no answer to compare."
            changes.extend(answer_change(result, control, reg, reduced_reg))
        status = "inconclusive" if reason else ("changed" if changes else "preserved")
        redundant = status == "preserved"
        redundant_count += int(redundant)

        # 1-slot / guard near-misses via existing near-miss diagnostics
        try:
            nm_list = diagnose_near_misses(project, text, sentence_index=sentence_index, limit=8)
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
            "status": status,
            "changes": changes,
            "reason": reason,
            "before": result.value,
            "after": control.value,
            "redundant_without_rule": redundant,
        })

    successful = [s for s in specimens if "text" in s]
    statuses = {s["status"] for s in specimens + checks}
    if coverage_error:
        statuses.add("inconclusive")
    status = ("changed" if "changed" in statuses else
              "inconclusive" if "inconclusive" in statuses else "preserved")
    return {
        "status": status,
        "answer_checks": checks,
        "total_answer_checks": total_checks,
        "coverage_error": coverage_error,
        "samples_compared": sum(s["status"] != "inconclusive" for s in specimens),
        "rule_id": rule_id,
        "kind": entry.kind,
        "samples_requested": bounded,
        "samples_generated": len(successful),
        "redundant_samples": redundant_count,
        "redundancy_warning": status == "preserved",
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


def draft_template_abstraction(project: Project, rule_ids: list[str]) -> dict[str, Any]:
    """Preview variant-preserving YAML and check its expanded rules against the originals."""
    if not 2 <= len(rule_ids) <= 8 or len(set(rule_ids)) != len(rule_ids):
        raise ValueError("Provide between 2 and 8 distinct rule IDs to draft a template abstraction.")
    idx = _get_index(project)
    entries = []
    for rid in rule_ids:
        if rid not in idx.entries:
            raise KeyError(f"Unknown rule or ask: {rid}")
        entries.append(idx.entries[rid])
    if len({e.kind for e in entries}) != 1:
        raise ValueError("All selected rules must have the same kind (all premises or all asks).")

    name = rule_ids[0].split("/", 1)[-1] + "-template"
    preview = template_preview([e.rule for e in entries], name, project=project)
    notes = []
    strategy = "yaml_template"
    if not preview["expansion_matches"]:
        notes.append("Do not apply this preview. Expanded rule definitions could not be verified.")
    if len(entries) == 2:
        alignment = align_rules(project, *rule_ids)
        if not alignment["same_semantic"]:
            notes.append("The outputs differ. Keep each variant’s evidence and consumer bindings.")
        # A common ancestor alone is weak evidence. Even a one-cell bridge
        # may admit thousands of additional words, or change a slot binding.
        bridges = alignment["lca_bridges"]
        if len(bridges) == 1 and bridges[0].get("lca_category"):
            bridge = bridges[0]
            if count := bridge["additional_member_count"]:
                notes.append(f"Keep the narrower categories. {bridge['lca_category']} has {count} additional members.")
            elif not alignment["runtime_contract_differences"] and preview["expansion_matches"]:
                left, right = (rule_body(e.rule)["match"] for e in entries)
                if _only_category_differs(left, right, bridge):
                    strategy = "single_rule_unification"
                    notes.append(f"Consider {bridge['lca_category']} after checking category and polarity behavior.")
                    if alignment["generation_differences"]:
                        notes.append(
                            "Generation metadata differs ("
                            + ", ".join(alignment["generation_differences"])
                            + ") — review generation config if unifying."
                        )
    notes.append("Expanded definitions are compared before installation. Check generation and downstream answers separately.")
    return {
        "kind": entries[0].kind, "template_name": name, "rule_ids": rule_ids,
        "strategy": strategy, "notes": notes, **preview,
    }


def _only_category_differs(left: dict, right: dict, bridge: dict) -> bool:
    """Check the full match, including constraints omitted by normalized alignment."""
    if left.keys() != right.keys() or len(left) != 1:
        return False
    a, b = next(iter(left.values())), next(iter(right.values()))
    if len(a) != len(b):
        return False
    differing = [(x, y) for x, y in zip(a, b) if x != y]
    return (len(differing) == 1 and differing[0][0].get("cat") == bridge["cat_a"]
            and {**differing[0][0], "cat": bridge["cat_b"]} == differing[0][1])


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
