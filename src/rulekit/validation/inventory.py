"""Compare named members, preserving reviewed expectations independently of generation."""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path


DIRECTORY = Path(__file__).resolve().parents[3] / "tests" / "inventories"


@lru_cache
def approved(name):
    return json.loads((DIRECTORY / (name + ".json")).read_text())


def witness_seed(rule_id):
    known = approved("gsm8k-seeds")
    if rule_id in known:
        return known[rule_id]
    # New witnesses depend on the ID alone, independent of hash randomisation.
    return int.from_bytes(sha256(rule_id.encode()).digest()[:4], "big")


def changes(expected, actual, registry=None):
    """Distinguish renames of inflected identities from vocabulary loss."""
    removed = set(expected) - set(actual)
    added = set(actual) - set(expected)
    canonical = {}
    if registry is not None:
        for word in removed:
            lemma = registry.verb_lemmas.get(word, registry.plural_to_singular.get(word))
            if lemma in actual:
                canonical[word] = lemma
        removed -= canonical.keys()
    details = []
    for source, target in sorted(canonical.items()):
        details.append(f"Canonicalised {source} → {target}")
    for entry in sorted(removed):
        details.append(f"Removed {entry}")
    for entry in sorted(added):
        details.append(f"Added {entry}")
    return details


def check(name, actual, registry=None):
    expected = approved(name)
    if isinstance(actual, dict):
        differences = []
        for key in sorted(set(actual) | set(expected)):
            differences.extend(f"{key} · {line}" for line in changes(
                expected.get(key, []), actual.get(key, [])
            ))
    else:
        differences = changes(expected, actual, registry)
    if differences:
        raise AssertionError(f"{name} inventory changed · {len(differences)} differences\n"
                             + "\n".join(differences))


def compatibility(registry, attributes, nouns):
    return {w: sorted(n for n in nouns if registry.attribute_applies_to(w, n)) for w in attributes}


def categories(registry):
    return {key: sorted(words) for key, words in registry.category_members.items() if words}
