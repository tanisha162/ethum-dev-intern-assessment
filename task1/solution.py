"""Task 1: Rebuild the Word.

Each rule "P>E" means: in the hidden word, P is immediately followed by E.
We return the hidden word, or "IMPOSSIBLE" if the rules do not describe
exactly one word.
"""

IMPOSSIBLE = "IMPOSSIBLE"


def _parse_rule(rule):
    """Return (a, b) for a valid rule like "P>E", otherwise None."""
    if not isinstance(rule, str) or len(rule) != 3:
        return None
    a, arrow, b = rule[0], rule[1], rule[2]
    if arrow != ">":
        return None
    # Only uppercase A-Z allowed (so lowercase, digits, spaces are invalid).
    if not ("A" <= a <= "Z" and "A" <= b <= "Z"):
        return None
    if a == b:  # self-rule like "A>A" is a cycle of length 1
        return None
    return a, b


def solution(rules):
    # Input must be a list/tuple of rules, and it must not be empty.
    if not isinstance(rules, (list, tuple)) or len(rules) == 0:
        return IMPOSSIBLE

    nxt = {}      # letter -> the letter that comes right after it
    prv = {}      # letter -> the letter that comes right before it
    letters = set()

    for rule in rules:
        parsed = _parse_rule(rule)
        if parsed is None:
            return IMPOSSIBLE
        a, b = parsed
        letters.add(a)
        letters.add(b)

        # A letter can have only ONE successor. Same rule twice is fine.
        if a in nxt and nxt[a] != b:
            return IMPOSSIBLE
        # A letter can have only ONE predecessor.
        if b in prv and prv[b] != a:
            return IMPOSSIBLE
        nxt[a] = b
        prv[b] = a

    # The head is the only letter that has no predecessor.
    heads = [ch for ch in letters if ch not in prv]
    if len(heads) != 1:
        # 0 heads -> pure cycle (A>B, B>A). 2+ heads -> separate words.
        return IMPOSSIBLE

    # Walk from the head, following the next-map.
    word = []
    current = heads[0]
    while current is not None:
        word.append(current)
        if len(word) > len(letters):  # safety guard against an endless loop
            return IMPOSSIBLE
        current = nxt.get(current)

    # If we did not visit every letter, some letters are in another chain/cycle.
    if len(word) != len(letters):
        return IMPOSSIBLE
    return "".join(word)
