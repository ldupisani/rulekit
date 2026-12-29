"""Invented measurements, alternate mathematical surfaces and competing scopes."""

from fractions import Fraction as F
from pathlib import Path

import pytest

from rulekit.data.notation import compile_notation
from rulekit.data.project import load_project
from rulekit.data.schemas import AskRule, NotationDoc, PatternRule
from rulekit.generation.rule_explorer import ExploreIndex
from rulekit.kernel.engine import solve
from rulekit.kernel.formal import expression, tokens
from rulekit.kernel.mathtext import normalize_math
from rulekit.lint.blast_radius import blast_radius


@pytest.fixture(scope="module")
def project():
    return load_project(Path("projects/curated"))


@pytest.fixture(scope="module")
def reg(project):
    return project.registry


def _compile(pattern, **kwargs):
    rule = PatternRule(
        id="test/source",
        match={"sentence": [{"slot": "source", "span": True, "syntax": [pattern]}]},
        consumes=["source"],
        emits=[{"fact": "declaration", "kind": "source"}],
    )
    question = AskRule(
        id="ask/lookup",
        match={"question": [{"slot": "lookup", "span": True, "syntax": ["+ x:symbol"]}]},
        resolves={"consumer": "calculation", "operation": "lookup"},
    )
    doc = NotationDoc(format="rulekit/notation@1", sources={"lookup": ["source"]}, **kwargs)
    return compile_notation([doc], [rule], [question], {"color": "adjective"}, {"color": ["blue"]})


def test_language_cannot_hide_in_alternatives_fragments_or_terms():
    with pytest.raises(ValueError, match="grammatical marker"):
        _compile("mass x:num", skeleton={"article": ["mass"]})
    with pytest.raises(ValueError, match="unreachable"):
        _compile("x:num", fragments={"hidden": ["an English clause"]})
    for phrase in ("becomes n:num", "contains|holds x:num", "2b x:num", "blue x:num"):
        with pytest.raises(ValueError, match="unclassified"):
            _compile(phrase)
    with pytest.raises(ValueError, match="unclassified"):
        _compile("$outer", fragments={"outer": ["$inner"], "inner": ["weighs x:num"]})
    with pytest.raises(ValueError, match="unclassified"):
        _compile("v:colorTerm", terms={"colorTerm": {"shade": "blue or green"}})
    with pytest.raises(ValueError, match="membership"):
        _compile("v:t", terms={"t": {"shade": "green"}}, term_categories={"t": "color"})
    grammar = _compile("$label = x:num", fragments={"label": ["v:t"]},
                       terms={"t": {"shade": "blue"}}, term_categories={"t": "color"})
    component = next(grammar.audit("test/source"))["components"][0]
    assert component["category"] == "color" and component["fragments"] == ["label"]
    assert component["forms"][0]["surface"] == "blue"


def test_expanded_language_is_inspectable(project):
    audit = ExploreIndex(project).rule("calculation/gas-state")["notation"]
    assert audit
    parts = [p for row in audit for p in row["components"]]
    assert not [p for p in parts if p["kind"] == "legacy"]
    assert any(p["fragments"] == ["occupiesVolume", "gasVolume"] and
               p["token"] == "volumeUnit:unit.volume" for p in parts)
    assert "calculation/gas-state" in blast_radius(project.registry, "volume_constraint").gating_rules
    assert any(p["term_source"] == "physical" for p in parts)
    assert any(p["category"] == "ideal_model" and p["term_source"] == "category" for p in parts)
    assert not [p for p in parts if p["term_source"] == "legacy"]


def test_unclassified_language_has_no_escape_hatch():
    with pytest.raises(ValueError, match="legacy_language"):
        _compile("@color n:num", legacy_language={})
    with pytest.raises(ValueError, match="unclassified"):
        _compile("$verb n:num", fragments={"verb": ["@color", "holds"]})
    with pytest.raises(ValueError, match="unclassified"):
        _compile("@color n:num", terms={"command": {"op": "mix with"}})
    with pytest.raises(ValueError, match="symbol"):
        _compile("v:t", terms={"t": {"shade": "!blue"}}, term_categories={"t": "color"})
    with pytest.raises(ValueError, match="one letter"):
        _compile("v:t", terms={"t": {"op": "mix with"}}, letter_terms=["t"])


def test_bounded_equations_and_source_positions():
    def parse(text):
        return expression([t.group() for t in tokens(text)], "abc")

    assert parse("a + b * c").children[1].op == "*"
    assert parse("(a + b) * c").children[0].op == "+"
    assert parse(r"$a=\frac{b}{c}$").monomial("abc") == (1, {"a": 1, "b": -1, "c": 1})
    assert parse("a²").monomial("abc") == (1, {"a": 2})
    for invalid in ("a=b=c", "a=(b", "a^100000", "a" * 500, r"$a=\unknown{b}$", "a*b+c"):
        with pytest.raises(ValueError):
            parse(invalid).monomial("abc")
    quoted = r'"$2 \mathrm{kg}$"'
    assert normalize_math(quoted + r" costs $5. Add $3 \mathrm{kg}$.") == quoted + " costs $5. Add 3 kg."
    assert normalize_math(quoted + r" and $3 \mathrm{kg}$.") == quoted + " and 3 kg."
    mixed = tokens(r"Pay $5 for $3 \mathrm{kg}$.")
    assert [t.group() for t in mixed] == ["Pay", "$", "5", "for", "3", "kg", "."]
    assert [t.group() for t in mixed if t.math] == ["3", "kg"]


R = F("8.31446261815324")
CLAIM = "2 mol of methane gas occupies 5 L at 20 °C"
REQUEST = "What is the pressure of the gas using the ideal gas law?"


def test_math_syntax_cannot_introduce_language_or_change_a_number(reg):
    assert solve("$2$" + CLAIM[1:] + ". " + REQUEST, reg).value == solve(CLAIM + ". " + REQUEST, reg).value
    for bad in ("2₂", "$2_2$", "$2_{2}$", r"$2 \mathrm{\mol}$"):
        with pytest.raises(ValueError):
            tokens(bad)
        assert not solve(bad + CLAIM[1:] + ". " + REQUEST, reg).answer.committed
    phrase = REQUEST[:-1] + r" $\mathrm{if}$ " + CLAIM + "?"
    assert not solve(phrase, reg).answer.committed
    mass = r"An object has a mass of 3 $\mathrm{kg}$. What is the mass of the object?"
    assert solve(mass, reg).value == 3
    assert not solve(mass.replace("the mass", r"the $\mathrm{mass}$"), reg).answer.committed
    assert not solve(mass.replace("kg", "KG"), reg).answer.committed


@pytest.mark.parametrize("claim", [
    CLAIM,
    "2 moles of methane gas is constrained to 5 cubic decimeters at 293.15 kelvin",
    "2 mol CH₄(g) occupies 0.005 m³ at 293.15 K",
    "2000 mmol CH4(g) at 20 degrees Celsius occupies 5000 mL",
    r"$2 \mathrm{mol} \mathrm{C}\mathrm{H}_{4}(\mathrm{g})$ occupies $5 \mathrm{dm}^{3}$ at $20^{\circ}\mathrm{C}$",
    r"$2 \mathrm{\~mol} \mathrm{CH}\_4(\mathrm{\~g})$ is confined to $5 \mathrm{dm}^3$ at $20^{\circ} \mathrm{C}$",
    r"$\frac{4}{2} \mathrm{~mol} \mathrm{CH}_4(\mathrm{g})$ occupies $5 \times 10^{-3} \mathrm{m}^3$ at 293.15 K",
])
def test_equivalent_surfaces_preserve_scope_and_offsets(reg, claim):
    query = "Predict the pressure exerted by the methane from the perfect gas."
    for text in (f"Suppose that {claim}. {query}", f"If {claim}, {query}", f"{query[:-1]} if {claim}?"):
        result = solve(text, reg)
        assert result.value == pytest.approx(float(2 * R * F("293.15") / F("0.005"))), text
        assert result.answer.structured["unit"] == "Pa"
        fact, = result.facts()
        assert text[fact.start:fact.end].endswith(claim)
        assert all(0 <= a < b <= len(text) for _, a, b in fact.spans)
        assert "model" not in dict(fact.fields)
        if text.startswith("Suppose"):
            assert dict(fact.fields)["modality"] == "hypothetical"
        else:
            assert result.question_frame.owns(fact.provenance)
            assert result.question_frame.source == text
        assert not solve(claim + ". What is the pressure of the gas?", reg).answer.committed


@pytest.mark.parametrize("ask,expected", [
    ("What is its volume in cubic meters?", 0.005),
    ("What volume does the gas occupy?", 5),
    ("What is the temperature of the gas in kelvin?", 293.15),
    ("How many moles of methane are present?", 2),
    ("What substance is confined?", "methane"),
    ("What is the physical state of the sample?", "gas"),
])
def test_stated_measurements_do_not_need_a_model(reg, ask, expected):
    result = solve(CLAIM + ". " + ask, reg)
    assert result.value == expected, result.answer.reason
    assert not solve(ask, reg).answer.committed


@pytest.mark.parametrize("model", [
    "The gas is ideal.", "Use PV=nRT.", r"Use $P=\frac{nRT}{V}$.", "Use n*R*T=P*V.",
])
def test_declarations_and_model_equivalences(reg, model):
    text = "Sample A contains 2 mol of methane gas. Its temperature is 20 °C. Sample A occupies 5 L. "
    answer = solve(text + model + " What is the pressure of sample A in kPa?", reg).answer
    assert answer.value == pytest.approx(float(2 * R * F("293.15") / 5))
    assert len(answer.proof.steps[-1].evidence) == 4
    assert not solve(text + "What is the pressure of sample A?", reg).answer.committed
    assert not solve(text + model + " What is the pressure of sample B?", reg).answer.committed


@pytest.mark.parametrize("qualifier", [
    "in kPa using the ideal gas law", "using the ideal gas law in kPa",
    "in kPa assuming the gas is ideal", "using PV=nRT in kPa",
    r"in kPa using $P=\frac{nRT}{V}$",
])
def test_projection_scale_is_a_request_not_an_observation(reg, qualifier):
    result = solve(CLAIM + ". What is the pressure of the gas " + qualifier + "?", reg)
    assert result.value == pytest.approx(float(2 * R * F("293.15") / 5))
    assert result.answer.structured["unit"] == "kPa"
    assert all("output" not in dict(row.fields) for row in result.facts())


@pytest.mark.parametrize("claim,ask,expected", [
    ("2 mol of gas is at 100 kPa and 310 K", "volume", 2 * R * 310 / 100000),
    ("2 mol of gas at 100 kPa occupies 5 L", "temperature", 500 / (2 * R)),
    ("A gas at 100 kPa occupies 5 L at 310 K", "amount", 500 / (310 * R)),
    (CLAIM, "pressure", 2 * R * F("293.15") / F("0.005")),
])
def test_unique_missing_variable(reg, claim, ask, expected):
    result = solve(f"{claim}. What is the {ask} of an ideal gas?", reg)
    assert result.value == pytest.approx(float(expected))
    assert result.answer.structured["canonical_value"] == str(expected)


@pytest.mark.parametrize("text", [
    CLAIM + ". What is the pressure of the oxygen using the ideal gas law?",
    CLAIM + ". Its volume is 7 L. " + REQUEST,
    CLAIM + ". " + CLAIM + ". " + REQUEST,
    CLAIM + ". Use PV=2nRT. What is its pressure?",
    CLAIM + ". Use P=nrT/V. What is its pressure?",
    CLAIM + ". Use PV=nRT. What is its pressure in liters?",
    CLAIM + ". What is the pressure of the gas?",
    "Sample A contains 2 mol of methane gas at 290 K. Sample B occupies 5 L. " + REQUEST,
    "A sample contains 2 mol of methane gas. Sample B occupies 5 L. Its temperature is 20 °C. " + REQUEST,
    "2 mol CH4(l) occupies 5 L at 20 °C. " + REQUEST,
    "2 mol CH4(g) occupies 5 dm² at 20 °C. " + REQUEST,
    r"2 mol CH4(g) occupies $5 \mathrm{dm}^3 \oops$ at 20 °C. " + REQUEST,
    r"2 mol CH4(g) $\mathrm{occupies}$ 5 L at 20 kelvin. " + REQUEST,
    "2 mol CH4(g) occupies 5 L at -273.15 °C. " + REQUEST,
    "2 mol CH4(g) occupies 5 L at 20 C. " + REQUEST,
    "2 mol CH4(g) occupies 5 L at 20 °C. Its temperature is 22 °C. " + REQUEST,
    "2 mol of gas occupies 5 L. " + REQUEST,
    "2 mol of gas occupies 5 L at 300 K. What is the pressure of the methane using the ideal gas law?",
])
def test_no_cross_state_or_unlicensed_projection(reg, text):
    assert not solve(text, reg).answer.committed


def test_mechanical_application_is_reusable_and_explicitly_scoped(reg):
    claim = "a 4 kg object accelerates at 3 m/s² over an area of 2 square meters"
    for text in ("What is the pressure if " + claim + "?", claim + ". What is the pressure?"):
        result = solve(text, reg)
        assert result.value == 6
        assert result.answer.assumptions[0].id == "uniform-normal"
        assert len(result.facts()) == 1
    explicit = ("A 4 kg object accelerates at 3 m/s². Its net force is applied uniformly "
                "and normally to an area of 2 square meters. What is the pressure on that area?")
    assert solve(explicit, reg).value == 6
    assert not solve(explicit, reg).answer.assumptions
    for cue in ("uniformly and ", " and normally"):
        assert not solve(explicit.replace(cue, ""), reg).answer.committed


def test_unique_reader_for_a_short_physical_query(reg):
    answer = solve(CLAIM + ". The gas is ideal. What is the pressure?", reg)
    assert answer._reader == "ask/calculation-physical-state"
    assert answer.value == pytest.approx(float(2 * R * F("293.15") / F("0.005")))
    direct = solve(CLAIM + ". Predict the pressure assuming the gas is ideal.", reg)
    assert direct.value == answer.value
    model, = direct.question_frame.clauses
    assert dict(model.fields) == {"model": "ideal_gas"}
    assert direct.question_frame.source[model.start:model.end] == "ideal"
    assert not solve(CLAIM + ". What is the pressure?", reg).answer.committed


def test_verify_use_reaches_an_actual_scoped_component(project):
    from rulekit.generation.rule_explorer import ExploreUseInput

    index = ExploreIndex(project)
    for word in ("pressure", "ideal", "predict"):
        hit = index.check_use(ExploreUseInput(
            fingerprint=index.fingerprint, rule_id="ask/calculation-physical-state",
            scope="question", path=[0], word=word, route="category",
            text=CLAIM + ". Predict the pressure of the gas using the ideal gas law.",
        ))
        assert hit["status"] == "confirmed" and hit["ask_form"].startswith("pressure.")
    assert index.check_use(ExploreUseInput(
        fingerprint=index.fingerprint, rule_id="ask/calculation-physical-state",
        scope="question", path=[0], word="ideal", route="category",
        text=CLAIM + ". The gas is ideal. What is the pressure of the gas?",
    ))["status"] != "confirmed"


def test_generated_measurement_surfaces_are_independently_replayable(project):
    from rulekit.generation import generate_ask_scenario
    from rulekit.generation.calculations import ask_availability

    target = "ask/calculation-physical-state"
    row = next(r for r in ask_availability(project) if r.id == target)
    form, = [f for f in row.forms if f["scope"] == "conditional"]
    examples = [generate_ask_scenario(project, ask_id=target, ask_form=form["id"],
                                     scenario_mode="answerable", seed=i) for i in range(12)]
    assert all(solve(c.text, project.registry).answer.committed for c in examples)
    assert any("dm³" in c.text for c in examples)
    assert any("cubic" in c.text for c in examples)
    assert any(r"\mathrm{dm}" in c.text for c in examples)


def test_contact_and_density_use_prefix_to_the_power(reg):
    short = "A 3 kg mass accelerates at 4 m/s² over an area of 20 cm². What is the pressure?"
    assert solve(short, reg).value == 6000
    for spelling in ("500 cm³", "0.5 L", "0.0005 m^3"):
        answer = solve("What is the density of an object with mass 250 g and volume " + spelling + "?", reg)
        assert answer.value == 0.5
    assert not solve(short.replace("cm²", "cm³"), reg).answer.committed


def test_kinematic_subject_and_agreement(reg):
    ask = " What is the force on the object?"
    intro = "An object has a mass of 4 kg. "
    assert solve(intro + "The object accelerates at 3 m/s²." + ask, reg).value == 12
    assert not solve(intro.replace("mass", "weight") + "It accelerates at 3 m/s²." + ask, reg).answer.committed
    profile = "A person weighs 70 kg and is 1.8 meters tall. How tall is the person?"
    assert solve(profile, reg).value == 1.8
    # Height alone remains independently readable. BMI requires both measurements.
    bmi = profile.replace("How tall is", "What is the BMI of")
    assert solve(bmi, reg).value == pytest.approx(70 / 1.8**2)
    assert not solve(bmi.replace("weighs", "weighing"), reg).answer.committed
    assert reg.attribute_applies_to("net", "force")
    assert not reg.attribute_applies_to("net", "person")


def test_notation_requires_a_consumer_for_every_lexical_table():
    with pytest.raises(ValueError, match="unreachable notation terms"):
        _compile("~color n:num", terms={"t": {"shade": "blue"}}, term_categories={"t": "color"})
    with pytest.raises(ValueError, match="invalid number term"):
        _compile("~count.1", terms={"count": {"1": "blue"}}, number_terms={"count": "cardinal"})
    with pytest.raises(ValueError, match="invalid declaration coordination"):
        _compile("~color n:num", coordinations=[["source", "unknown"]])
    with pytest.raises(ValueError, match="invalid notation assignment"):
        _compile("~color n:num scope=conditional")
