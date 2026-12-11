import pytest

from dotmod.conditions import _Parser, _tokens, has_blocks, render
from dotmod.config import DotmodError
from dotmod.facts import Facts


@pytest.fixture
def facts(cfg):
    cfg.profile_facts = {"gpu": "amd", "work": True, "home": False}
    cfg.probes = {"probe": "true"}
    return Facts(cfg, [])


def r(src: str, facts: Facts) -> str:
    return render(src, facts, "f")


def test_has_blocks():
    assert has_blocks("a\n  {{ if work }}  \nb\n{{end}}\n")
    assert not has_blocks("inline {{if work}} text\n{{KEY}}\n")


def test_tokens():
    assert _tokens('a == "x" and not (b in ["y", "z"])') == [
        ("name", "a"), ("op", "=="), ("str", "x"), ("kw", "and"), ("kw", "not"), ("op", "("),
        ("name", "b"), ("kw", "in"), ("op", "["), ("str", "y"), ("op", ","), ("str", "z"), ("op", "]"),
        ("op", ")")]
    with pytest.raises(ValueError, match="unexpected"):
        _tokens("a = 1")


@pytest.mark.parametrize("expr, tree", [
    ("a", ("name", "a")),
    ('a != "x"', ("cmp", "a", "!=", "x")),
    ('a not in ["x"]', ("in", "a", ["x"], True)),
    ("a in []", ("in", "a", [], False)),
    ("not a or b and c", ("or", ("not", ("name", "a")), ("and", ("name", "b"), ("name", "c")))),
    ("(a or b) and c", ("and", ("or", ("name", "a"), ("name", "b")), ("name", "c"))),
])
def test_parser(expr, tree):
    assert _Parser(expr).tree == tree


@pytest.mark.parametrize("expr, err", [
    ("a b", "unexpected 'b'"),
    ("a not", "expected 'in' after 'not'"),
    ("(a", "expected ), got 'end of condition'"),
    ('a in ["x" "y"]', "expected ,"),
    ("a ==", "expected str"),
])
def test_parser_errors(expr, err):
    with pytest.raises(ValueError, match=err.replace("(", r"\(").replace(")", r"\)")):
        _Parser(expr)


@pytest.mark.parametrize("cond, kept", [
    ("work", True), ("home", False), ("gpu", False),  # a non-bool fact is not truthy
    ('gpu == "amd"', True), ('gpu != "amd"', False), ('gpu in ["intel", "amd"]', True),
    ('gpu not in ["amd"]', False), ("not home", True), ("work and home", False), ("home or work", True),
    ('os == "nope" or probe', True),
])
def test_conditions_evaluate(facts, cond, kept):
    out = r(f"a\n{{{{if {cond}}}}}\nin\n{{{{end}}}}\nz\n", facts)
    assert out == ("a\nin\nz\n" if kept else "a\nz\n")


def test_elif_else_and_nesting(facts):
    src = ("{{if home}}\nH\n{{elif work}}\nW\n{{if gpu == \"amd\"}}\nAMD\n{{else}}\nOTHER\n{{end}}\n"
           "{{else}}\nE\n{{end}}\ntail\n")
    assert r(src, facts) == "W\nAMD\ntail\n"
    assert r("{{if home}}\nH\n{{else}}\nE\n{{end}}\n", facts) == "E\n"
    assert r("{{if home}}\nH\n{{end}}\n", facts) == ""


def test_crlf_lines(facts):
    assert r("{{if work}}\r\nW\r\n{{end}}\r\n", facts) == "W\r\n"


@pytest.mark.parametrize("src, err", [
    ("{{if}}\n{{end}}\n", "f:1: bad {{if}} condition None: empty condition"),
    ("{{if a ==}}\n{{end}}\n", "f:1: bad {{if}} condition"),
    ("{{if nope}}\n{{end}}\n", "f:1: unknown fact 'nope' in f"),
    ("{{else}}\n", "f:1: {{else}} without {{if}}"),
    ("{{end}}\n", "f:1: {{end}} without {{if}}"),
    ("{{if work}}\n{{else}}\n{{elif home}}\n{{end}}\n", "f:3: {{elif}} after {{else}}"),
    ("x\n{{if work}}\n", "f:2: unterminated {{if}}"),
])
def test_render_errors(facts, src, err):
    with pytest.raises(DotmodError) as exc:
        r(src, facts)
    assert str(exc.value).startswith(err)
