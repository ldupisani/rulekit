"""Expand local and imported data-only rule templates into ordinary validated rules.

Parameters replace complete YAML values. A list parameter in a list is
spliced, allowing optional grammatical components without string evaluation.
Source nodes and file ownership are retained separately for the Designer;
inference sees only the expanded PatternRule or AskRule.
"""

from __future__ import annotations

from copy import deepcopy
import re
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from .schemas import RuleTemplate, TemplateVariant

_TEMPLATE_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]*$")


def validate_template_name(name: str) -> None:
    if "/" in name or not _TEMPLATE_NAME_RE.match(name):
        raise ValueError(
            f"invalid template name {name!r} (must match [a-zA-Z0-9][a-zA-Z0-9_-]* and cannot contain '/')"
        )


def _reject_nested_references(node: Any) -> None:
    if isinstance(node, dict):
        if "parameter" in node:
            raise ValueError("template arguments must be literal YAML values, not parameter references")
        for value in node.values():
            _reject_nested_references(value)
    elif isinstance(node, list):
        for value in node:
            _reject_nested_references(value)


def _optional_ref(node: Any) -> bool:
    return (isinstance(node, dict) and node.get("omit_if_null") is True
            and set(node) == {"parameter", "omit_if_null"})


def expand_rule_template_with_owners(
    template: RuleTemplate,
    variant: TemplateVariant,
) -> tuple[dict[str, Any], dict[tuple[str | int, ...], Any], dict[tuple[str | int, ...], Literal["template", "variant"]]]:
    """Expand ``template`` with ``variant`` and record both origin nodes and file owners."""
    unknown = set(variant.arguments) - set(template.parameters)
    if unknown:
        raise ValueError(f"rule {variant.id!r}: unknown template parameters {sorted(unknown)}")
    arguments = {**template.parameters, **variant.arguments}
    for key, choices in template.parameter_choices.items():
        if not any(_exact_eq(arguments[key], value) for value in choices):
            raise ValueError(f"rule {variant.id!r}: {key!r} is outside its declared parameter choices")
    origins: dict[tuple[str | int, ...], Any] = {}
    owners: dict[tuple[str | int, ...], Literal["template", "variant"]] = {}
    used: set[str] = set()

    def resolve_param(node: Any, current_owner: Literal["template", "variant"]) -> tuple[Any, Literal["template", "variant"], bool]:
        if not isinstance(node, dict) or "parameter" not in node:
            return node, current_owner, False
        if set(node) != {"parameter"} or not isinstance(node["parameter"], str):
            raise ValueError("a parameter reference must contain only one string `parameter`")
        parts = node["parameter"].split(".")
        if not all(parts):
            raise ValueError("parameter paths cannot have empty components")
        root_param = parts[0]
        used.add(root_param)
        value: Any = arguments
        for part in parts:
            if not isinstance(value, dict) or part not in value:
                raise ValueError(f"rule {variant.id!r}: unknown parameter path {node['parameter']!r}")
            value = value[part]
        owner: Literal["template", "variant"] = "variant" if root_param in variant.arguments else "template"
        return value, owner, True

    for value in arguments.values():
        _reject_nested_references(value)

    def expand(node: Any, path: tuple[str | int, ...] = (), owner: Literal["template", "variant"] = "template") -> Any:
        node, owner, _ = resolve_param(node, owner)
        origins[path] = node
        owners[path] = owner
        if isinstance(node, dict):
            result = {}
            for key, value in node.items():
                child_owner = owner
                if _optional_ref(value):
                    # Only a mapping entry can be omitted. A plain null
                    # parameter (e.g. an inferred measure) remains explicit.
                    value, child_owner, _ = resolve_param({"parameter": value["parameter"]}, owner)
                    if value is None:
                        continue
                result[key] = expand(value, (*path, key), child_owner)
            return result
        if isinstance(node, list):
            result = []
            for child in node:
                replacement, child_owner, was_param = resolve_param(child, owner)
                # Only a parameter can splice a sequence. Ordinary nested
                # lists retain their meaning (e.g. multi-sentence patterns).
                splice = was_param and isinstance(replacement, list)
                children = replacement if splice else [replacement]
                for value in children:
                    result.append(expand(value, (*path, len(result)), child_owner))
            return result
        # Round-trip YAML scalars carry source metadata too. Preserve those
        # in origins, but give schema validation ordinary built-in values.
        if isinstance(node, bool):
            return bool(node)
        if isinstance(node, int):
            return int(node)
        if isinstance(node, float):
            return float(node)
        if isinstance(node, str):
            return str(node)
        return deepcopy(node)

    expanded = expand(template.rule)
    unused = set(template.parameters) - used
    if unused:
        raise ValueError(f"template has unused parameters {sorted(unused)}")
    if "id" in expanded:
        raise ValueError("a template cannot own a rule id; its variants own stable ids")
    expanded["id"] = variant.id
    description = getattr(variant, "description", None)
    if description is not None:
        expanded["description"] = description
    return expanded, origins, owners


def expand_rule_template(
    template: RuleTemplate, variant: TemplateVariant,
) -> tuple[dict[str, Any], dict[tuple[str | int, ...], Any]]:
    expanded, origins, _ = expand_rule_template_with_owners(template, variant)
    return expanded, origins


def validate_template_definition(name: str, template: RuleTemplate) -> None:
    """Require each library entry to produce a typed rule with its defaults."""
    from .schemas import AskRule, PatternRule, TemplateVariant

    validate_template_name(name)
    if template.kind not in ("premise", "ask"):
        raise ValueError(f"template {name!r} requires explicit kind ('premise' or 'ask')")
    variant = TemplateVariant(id=f"_template_check/{name}", template=name)
    model = PatternRule if template.kind == "premise" else AskRule
    try:
        expanded, _ = expand_rule_template(template, variant)
        model.model_validate(expanded)
    except ValueError as exc:
        raise ValueError(f"{template.kind} template {name!r} has invalid defaults: {exc}") from exc


def _exact_eq(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_exact_eq(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_exact_eq(x, y) for x, y in zip(a, b, strict=True))
    return a == b


def _is_param_ref(node: Any) -> str | None:
    if (isinstance(node, dict) and isinstance(node.get("parameter"), str)
            and (len(node) == 1 or _optional_ref(node))):
        return node["parameter"]
    return None


def _bind_path(bindings: dict[str, Any], path: str, value: Any) -> dict[str, Any] | None:
    """Record a parameter binding (including dotted paths) without mutating ``bindings``."""
    parts = path.split(".")
    root = parts[0]
    if len(parts) == 1:
        if root in bindings:
            return bindings if _exact_eq(bindings[root], value) else None
        out = dict(bindings)
        out[root] = deepcopy(value)
        return out
    cur_root = deepcopy(bindings.get(root, {}))
    if not isinstance(cur_root, dict):
        return None
    cursor = cur_root
    for part in parts[1:-1]:
        nxt = cursor.get(part)
        if nxt is None:
            nxt = {}
            cursor[part] = nxt
        elif not isinstance(nxt, dict):
            return None
        cursor = nxt
    leaf = parts[-1]
    if leaf in cursor:
        if not _exact_eq(cursor[leaf], value):
            return None
    else:
        cursor[leaf] = deepcopy(value)
    out = dict(bindings)
    out[root] = cur_root
    return out


def _merge_dotted_defaults(default: Any, partial: Any) -> Any:
    if isinstance(default, dict) and isinstance(partial, dict):
        merged = deepcopy(default)
        for k, v in partial.items():
            merged[k] = _merge_dotted_defaults(merged[k], v) if k in merged else deepcopy(v)
        return merged
    return deepcopy(partial)


def _resolve_dotted_default(param_defaults: dict[str, Any], path: str) -> Any:
    cur: Any = param_defaults
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _contains_param_ref(node: Any) -> bool:
    if _is_param_ref(node) is not None:
        return True
    if isinstance(node, dict):
        return any(_contains_param_ref(v) for v in node.values())
    if isinstance(node, list):
        return any(_contains_param_ref(v) for v in node)
    return False


def _match_node(t_node: Any, r_node: Any, bindings: dict[str, Any], param_defaults: dict[str, Any]) -> dict[str, Any] | None:
    pname = _is_param_ref(t_node)
    if pname is not None:
        return _bind_path(bindings, pname, r_node)
    if isinstance(t_node, dict):
        if not isinstance(r_node, dict):
            return None
        if set(r_node) - set(t_node):
            return None
        cur = bindings
        for k, tv in t_node.items():
            if k not in r_node:
                p = _is_param_ref(tv)
                default_val = _resolve_dotted_default(param_defaults, p) if p is not None else None
                if p is not None and (_optional_ref(tv) or default_val in (None, "", [], {})):
                    cur = _bind_path(cur, p, None if _optional_ref(tv) else default_val)
                    if cur is None:
                        return None
                    continue
                return None
            cur = _match_node(tv, r_node[k], cur, param_defaults)
            if cur is None:
                return None
        return cur
    if isinstance(t_node, list):
        if not isinstance(r_node, list):
            return None
        return _match_list(t_node, r_node, 0, 0, bindings, param_defaults)
    return bindings if _exact_eq(t_node, r_node) else None


def _match_list(
    t_list: list[Any],
    r_list: list[Any],
    ti: int,
    ri: int,
    bindings: dict[str, Any],
    param_defaults: dict[str, Any],
) -> dict[str, Any] | None:
    if ti == len(t_list):
        return bindings if ri == len(r_list) else None
    item = t_list[ti]
    pname = _is_param_ref(item)
    if pname is not None:
        is_splice = isinstance(_resolve_dotted_default(param_defaults, pname), list)
        if is_splice:
            # Spliced list parameter can match 0..remaining elements; try shortest first for determinism
            max_end = len(r_list) - sum(
                0
                if (
                    (sub_p := _is_param_ref(x)) is not None
                    and isinstance(_resolve_dotted_default(param_defaults, sub_p), list)
                )
                else 1
                for x in t_list[ti + 1 :]
            )
            for end in range(ri, max(ri, max_end) + 1):
                nxt = _bind_path(bindings, pname, r_list[ri:end])
                if nxt is None:
                    continue
                res = _match_list(t_list, r_list, ti + 1, end, nxt, param_defaults)
                if res is not None:
                    return res
            return None
        if ri >= len(r_list):
            return None
        nxt = _bind_path(bindings, pname, r_list[ri])
        if nxt is None:
            return None
        return _match_list(t_list, r_list, ti + 1, ri + 1, nxt, param_defaults)
    if ri >= len(r_list):
        return None
    nxt = _match_node(item, r_list[ri], bindings, param_defaults)
    if nxt is None:
        return None
    return _match_list(t_list, r_list, ti + 1, ri + 1, nxt, param_defaults)


def match_rule_against_template(
    rule: Any,
    template: RuleTemplate,
) -> dict[str, Any] | None:
    """Deterministically test whether standalone ``rule`` can be instantiated from ``template``.

    Returns minimal ``arguments`` overrides if and only if expanding ``template`` with
    those arguments round-trips to an identical ``PatternRule`` / ``AskRule`` (excluding
    ``id`` and premise ``description``). Guarantees zero false positives.
    """
    from .schemas import AskGenerationDef, AskRule, AskVariant, MatchToken, PatternRule, RuleVariant

    is_ask = isinstance(rule, AskRule)
    if template.kind == "premise" and is_ask:
        return None
    if template.kind == "ask" and not is_ask:
        return None

    # Normalize the candidate rule body cleanly without id/description
    cand_body = rule.model_dump(mode="json", by_alias=True, exclude_defaults=True, warnings=False)
    cand_body.pop("id", None)
    cand_desc = cand_body.pop("description", None)
    # Strip FactEmit duplicate inline/fields keys matching pattern_drafts.rule_body
    for emit in cand_body.get("emits", []):
        if "fields" in emit:
            for key in list(emit["fields"]):
                if key in emit and emit[key] == emit["fields"][key]:
                    del emit["fields"][key]
            if not emit["fields"]:
                del emit["fields"]

    t_rule = deepcopy(template.rule)
    # Premise variants can override description outside arguments; ignore template description if literal
    t_desc_param = _is_param_ref(t_rule.get("description"))
    if not is_ask and "description" in t_rule and t_desc_param is None:
        t_rule.pop("description", None)
    elif not is_ask and t_desc_param is not None and cand_desc is not None:
        cand_body["description"] = cand_desc

    # Ask variants can supply generation outside arguments when template.rule omits generation
    cand_gen_raw = cand_body.pop("generation", None) if (is_ask and "generation" not in t_rule) else None

    # Normalize concrete (parameter-free) match tokens in t_rule so role-expanded defaults
    # (e.g. role: expletive_pronoun -> lit: it) align with compiled MatchToken dumps.
    def _normalize_concrete_match(node: Any) -> Any:
        if isinstance(node, list):
            return [_normalize_concrete_match(x) for x in node]
        if isinstance(node, dict):
            if _is_param_ref(node) is not None:
                return node
            if not _contains_param_ref(node):
                try:
                    return MatchToken.model_validate(node).model_dump(
                        mode="json", by_alias=True, exclude_defaults=True, warnings=False
                    )
                except Exception:  # noqa: BLE001
                    return node
            if "opt" in node and isinstance(node["opt"], list):
                return {**node, "opt": _normalize_concrete_match(node["opt"])}
        return node

    if isinstance(t_rule.get("match"), dict):
        t_rule["match"] = {
            mk: _normalize_concrete_match(mv) if isinstance(mv, list) else mv
            for mk, mv in t_rule["match"].items()
        }

    # Also support default-valued fields explicitly present in template.rule (e.g., phase: read, where: [])
    full_dump = rule.model_dump(mode="json", by_alias=True, warnings=False)
    for k in t_rule:
        if k not in cand_body and k in full_dump:
            cand_body[k] = full_dump[k]

    raw_bindings = _match_node(t_rule, cand_body, {}, template.parameters)
    if raw_bindings is None:
        return None

    # Determine which parameters are referenced via dotted subpaths (partial dict merge)
    # vs whole-value replacement (must NOT inherit unrelated keys from default_val).
    dotted_roots: set[str] = set()

    def _collect_dotted_roots(node: Any) -> None:
        p = _is_param_ref(node)
        if p is not None:
            if "." in p:
                dotted_roots.add(p.split(".")[0])
            return
        if isinstance(node, dict):
            for v in node.values():
                _collect_dotted_roots(v)
        elif isinstance(node, list):
            for v in node:
                _collect_dotted_roots(v)

    _collect_dotted_roots(t_rule)

    # Merge dotted sub-bindings with defaults and keep only minimal overrides
    minimal_args: dict[str, Any] = {}
    for pname, default_val in template.parameters.items():
        if pname not in raw_bindings:
            continue
        merged = (
            _merge_dotted_defaults(default_val, raw_bindings[pname])
            if pname in dotted_roots
            else deepcopy(raw_bindings[pname])
        )
        if not _exact_eq(merged, default_val):
            minimal_args[pname] = merged

    # Round-trip proof: expand and compare full validated model dumps!
    try:
        if is_ask:
            variant_gen = AskGenerationDef.model_validate(cand_gen_raw) if cand_gen_raw else None
            variant: TemplateVariant = AskVariant(
                id=rule.id,
                template="_match",
                arguments=minimal_args,
                generation=variant_gen,
            )
            expanded, _ = expand_rule_template(template, variant)
            if variant_gen is not None:
                expanded = {
                    **expanded,
                    "generation": {
                        **expanded.get("generation", {}),
                        **variant_gen.model_dump(exclude_unset=True),
                    },
                }
            rebuilt = AskRule.model_validate(expanded)
            orig_dump = rule.model_dump(warnings=False)
            new_dump = rebuilt.model_dump(warnings=False)
        else:
            variant = RuleVariant(
                id=rule.id,
                template="_match",
                arguments=minimal_args,
                description=None if t_desc_param is not None else getattr(rule, "description", None),
            )
            expanded, _ = expand_rule_template(template, variant)
            rebuilt = PatternRule.model_validate(expanded)
            orig_dump = rule.model_dump(warnings=False)
            new_dump = rebuilt.model_dump(warnings=False)
            orig_dump.pop("description", None)
            new_dump.pop("description", None)
    except Exception:  # noqa: BLE001
        return None

    if not _exact_eq(orig_dump, new_dump):
        return None
    return minimal_args
