import time

import pytest

from solution import solution


def test_peru():
    assert solution(["P>E", "E>R", "R>U"]) == "PERU"


def test_spain():
    assert solution(["I>N", "A>I", "P>A", "S>P"]) == "SPAIN"


def test_hungary():
    assert solution(["U>N", "G>A", "R>Y", "H>U", "N>G", "A>R"]) == "HUNGARY"


def test_cycle():
    assert solution(["A>B", "B>A"]) == "IMPOSSIBLE"


def test_cycle_after_a_chain():
    # A>B>C>B : B has two predecessors (A and C)
    assert solution(["A>B", "B>C", "C>B"]) == "IMPOSSIBLE"


def test_two_successors():
    assert solution(["A>B", "A>C"]) == "IMPOSSIBLE"


def test_two_predecessors():
    assert solution(["A>C", "B>C"]) == "IMPOSSIBLE"


def test_two_separate_words():
    assert solution(["A>B", "C>D"]) == "IMPOSSIBLE"


def test_duplicate_rules_allowed():
    assert solution(["A>B", "A>B"]) == "AB"


def test_empty_list():
    assert solution([]) == "IMPOSSIBLE"


def test_self_rule():
    assert solution(["A>A"]) == "IMPOSSIBLE"


@pytest.mark.parametrize(
    "bad",
    [["a>b"], ["AB"], ["A->B"], ["A>"], [">B"], ["A>B>C"], ["1>2"], [""], [None], [5], ["A B"]],
)
def test_malformed_or_invalid(bad):
    assert solution(bad) == "IMPOSSIBLE"


def test_not_a_list():
    assert solution(None) == "IMPOSSIBLE"
    assert solution("A>B") == "IMPOSSIBLE"


def test_one_bad_rule_spoils_everything():
    assert solution(["A>B", "oops"]) == "IMPOSSIBLE"


def test_rules_in_any_order():
    assert solution(["R>U", "P>E", "E>R"]) == "PERU"


def test_full_alphabet_and_many_duplicates():
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    rules = [alphabet[i] + ">" + alphabet[i + 1] for i in range(25)]
    rules = rules * 400  # 10,000 rules
    start = time.time()
    assert solution(rules) == alphabet
    assert time.time() - start < 1.0
