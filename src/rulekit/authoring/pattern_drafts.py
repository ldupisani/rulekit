"""Lossless template previews for the Patterns workbench."""

from __future__ import annotations

from io import StringIO

from pydantic import ValidationError
from ruamel.yaml import YAML

from ..data.schemas import AskRule, PatternRule, RulesDoc


def rule_body(rule: PatternRule | AskRule) -> dict:
    """Serialize the original tree, including optional groups and punctuation."""
    body = rule.model_dump(mode="json", by_alias=True, exclude_defaults=True, warnings=False)
    body.pop("id")
    # FactEmit collects inline fields into its payload on validation. Writing
    # both copies would let the inline entries silently override later edits.
    for emit in body.get("emits", []):
        if "fields" in emit:
            for key in list(emit["fields"]):
                if key in emit and emit[key] == emit["fields"][key]:
                    del emit["fields"][key]
            if not emit["fields"]:
                del emit["fields"]
    return body


def variant_fields(bodies: list[dict]) -> list[str]:
    """Top-level differences, including values omitted because they are defaults."""
    missing = object()
    return sorted(
        key for key in set().union(*bodies)
        if any(b.get(key, missing) != bodies[0].get(key, missing) for b in bodies[1:])
    )


def template_preview(rules: list[PatternRule | AskRule], name: str) -> dict:
    """Parameterize all differences. Verify the actual exported YAML after expansion."""
    ask = isinstance(rules[0], AskRule)
    seq_key = "question" if ask else "sentence"
    bodies = [rule_body(r) for r in rules]
    differing = variant_fields(bodies)
    params = {}
    variants = [{"id": r.id, "template": name, "arguments": {}} for r in rules]

    def parameter(key, values):
        params[key] = values[0]
        for variant, value in zip(variants, values, strict=True):
            if value != values[0]:
                variant["arguments"][key] = value
        return {"parameter": key}

    body = dict(bodies[0])
    for key in differing:
        if key == "match":
            continue
        values = [
            b[key] if key in b else r.model_dump(
                mode="json", by_alias=True, warnings=False
            )[key]
            for r, b in zip(rules, bodies, strict=True)
        ]
        body[key] = parameter(key, values)

    if "match" in differing:
        matches = [b["match"] for b in bodies]
        if all(set(m) == {seq_key} for m in matches):
            sequences = [m[seq_key] for m in matches]
            if len({len(seq) for seq in sequences}) == 1:
                # Use the authored tokens, never the normalized alignment. An
                # "exact" cell can still differ in value bounds or bindings.
                seq = [
                    col[0] if all(t == col[0] for t in col)
                    else parameter(f"slot_{i}_token", col)
                    for i, col in enumerate(zip(*sequences, strict=True), 1)
                ]
            else:
                # Factor common authored prefix and suffix tokens, splicing only
                # the differing span via a list parameter.
                min_len = min(len(s) for s in sequences)
                prefix_len = 0
                while prefix_len < min_len and all(
                    s[prefix_len] == sequences[0][prefix_len] for s in sequences[1:]
                ):
                    prefix_len += 1
                rem_min = min_len - prefix_len
                suffix_len = 0
                while suffix_len < rem_min and all(
                    s[-1 - suffix_len] == sequences[0][-1 - suffix_len] for s in sequences[1:]
                ):
                    suffix_len += 1
                if prefix_len > 0 or suffix_len > 0:
                    middles = [
                        s[prefix_len : len(s) - suffix_len if suffix_len else None]
                        for s in sequences
                    ]
                    param_name = (
                        "match_tail" if suffix_len == 0
                        else ("match_head" if prefix_len == 0 else "match_middle")
                    )
                    seq = [
                        *sequences[0][:prefix_len],
                        parameter(param_name, middles),
                        *(sequences[0][len(sequences[0]) - suffix_len :] if suffix_len else []),
                    ]
                else:
                    seq = [parameter("match_tokens", sequences)]
            body["match"] = {seq_key: seq}
        else:
            body["match"] = parameter("match", matches)

    doc = {
        "format": "rulekit/rules@1",
        "templates": {name: {"parameters": params, "rule": body}},
        ("ask_variants" if ask else "variants"): variants,
    }
    output = StringIO()
    yaml = YAML(typ="safe")
    yaml.default_flow_style = None
    yaml.sort_base_mapping_type_on_output = False
    yaml.width = 110
    yaml.dump(doc, output)
    text = output.getvalue()
    error = None
    mismatches = {}
    try:
        parsed = RulesDoc.model_validate(yaml.load(text))
    except ValidationError as exc:
        error = str(exc)
    else:
        expanded = {r.id: rule_body(r) for r in (parsed.compiled_asks if ask else parsed.compiled_rules)}
        for r, original in zip(rules, bodies, strict=True):
            changed = variant_fields([original, expanded[r.id]])
            if changed:
                mismatches[r.id] = changed
    return {
        "schema_valid": error is None,
        "validation_error": error,
        "expansion_matches": error is None and not mismatches,
        "expansion_differences": mismatches,
        "variant_fields": differing,
        "yaml": text,
    }
