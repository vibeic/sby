#
# Property parsing / rewriting primitives shared by every formal app.
#
# Migrated verbatim from the single-file tools/formalapps/formalapps.py
# so every app lives in ONE home and can share package primitives.
#

import re


_PROP_HEAD = re.compile(
    r"(?P<label>[A-Za-z_][A-Za-z0-9_]*)\s*:\s*"
    r"(?P<kind>assert|assume|cover)\b",
)


class Property:
    __slots__ = ("label", "kind", "cond", "start", "end", "is_concurrent")

    def __init__(self, label, kind, cond, start, end, is_concurrent):
        self.label = label
        self.kind = kind
        self.cond = cond.strip()
        self.start = start          # char offset of the label
        self.end = end              # char offset just past the terminating ';'
        self.is_concurrent = is_concurrent

    def __repr__(self):
        return f"<Property {self.label} {self.kind}>"


def _match_paren(text, i):
    """text[i] must be '(' -- return index just past the matching ')'."""
    assert text[i] == "("
    depth = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        elif c == '"':
            # skip string literals.  NB: Verilog uses ' only for sized
            # literals (3'd4, 8'hFF) -- it is *not* a char-literal delimiter,
            # so it must not be treated as a quote here.
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\":
                    i += 1
                i += 1
        i += 1
    raise ValueError("unbalanced parentheses in property body")


def _strip_comments(text):
    """Return text with // and /* */ comments blanked (newlines preserved) so
    offsets stay stable."""
    out = []
    i, n = 0, len(text)
    while i < n:
        two = text[i:i + 2]
        if two == "//":
            while i < n and text[i] != "\n":
                out.append(" ")
                i += 1
        elif two == "/*":
            out.append("  ")
            i += 2
            while i < n and text[i:i + 2] != "*/":
                out.append("\n" if text[i] == "\n" else " ")
                i += 1
            if i < n:
                out.append("  ")
                i += 2
        elif text[i] == '"':
            q = text[i]
            out.append(text[i])
            i += 1
            while i < n and text[i] != q:
                if text[i] == "\\" and i + 1 < n:
                    out.append(text[i]); out.append(text[i + 1]); i += 2; continue
                out.append(text[i]); i += 1
            if i < n:
                out.append(text[i]); i += 1
        else:
            out.append(text[i]); i += 1
    return "".join(out)


def parse_properties(text):
    """Extract every labeled assert/assume/cover statement from Verilog text.

    Supports both immediate  ``lbl: assert(cond);``  and concurrent
    ``lbl: assert property(cond);`` forms.  Returns a list of Property, in
    source order.  Comment regions are ignored.
    """
    scan = _strip_comments(text)
    props = []
    for m in _PROP_HEAD.finditer(scan):
        label = m.group("label")
        kind = m.group("kind")
        j = m.end()
        # optional 'property' keyword (concurrent assertion)
        concurrent = False
        mk = re.match(r"\s*property\b", scan[j:])
        if mk:
            concurrent = True
            j += mk.end()
        # optional 'final' / whitespace, then the '('
        mp = re.match(r"\s*\(", scan[j:])
        if not mp:
            continue
        open_i = j + mp.end() - 1
        try:
            close_i = _match_paren(scan, open_i)
        except ValueError:
            continue
        cond = text[open_i + 1:close_i - 1]
        # terminating ';'
        semi = scan.find(";", close_i)
        if semi < 0:
            continue
        props.append(Property(label, kind, cond, m.start(), semi + 1, concurrent))
    return props


def implication_antecedent(cond):
    """If cond is an SVA implication (A |-> B or A |=> B) return the antecedent
    expression A (clocking/disable prefixes stripped), else None."""
    body = cond
    # strip a leading clocking event  @(...)
    m = re.match(r"\s*@\s*\(", body)
    if m:
        body = body[_match_paren(body, m.end() - 1):]
    # strip a leading  disable iff (...)
    m = re.match(r"\s*disable\s+iff\s*\(", body)
    if m:
        body = body[_match_paren(body, m.end() - 1):]
    # find top-level implication operator
    depth = 0
    i, n = 0, len(body)
    while i < n:
        c = body[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and body[i:i + 3] == "|->":
            return body[:i].strip()
        elif depth == 0 and body[i:i + 3] == "|=>":
            return body[:i].strip()
        i += 1
    return None


def _blank_span(text, start, end):
    """Replace text[start:end] with whitespace of identical newline structure
    so line numbers are preserved and the statement disappears."""
    chunk = text[start:end]
    repl = "".join("\n" if ch == "\n" else " " for ch in chunk)
    return text[:start] + repl + text[end:]


def combined_statement(prop, cond, kind):
    """Rebuild a property statement with a (possibly new) condition, preserving
    the concurrent/immediate flavour and the original label."""
    if prop.is_concurrent:
        return f"{prop.label}: {kind} property ({cond});"
    return f"{prop.label}: {kind} ({cond});"


def rewrite_for_target(text, props, target, transform):
    """Produce a variant of `text` in which every property except `target`
    (and every ``assume``, which is a constraint that must be kept) is turned
    into an inert, trivially-true assertion, and `target` is rewritten by
    ``transform(prop) -> new_statement_text``.

    Non-target asserts/covers are replaced (rather than blanked) because a
    labeled property may be the *body* of an ``always`` block -- deleting it
    would leave a dangling ``always @(posedge clk)`` and break the parse.
    Substituting a trivially-true ``assert(1)`` keeps the statement position
    valid and can never itself fail, so the isolated target's PASS/FAIL verdict
    is unaffected.  Offsets are preserved by processing right-to-left.
    """
    edits = []
    for p in props:
        if p is target:
            edits.append((p.start, p.end, transform(p)))
        elif p.kind == "assume":
            continue  # keep constraints
        else:
            edits.append((p.start, p.end, combined_statement(p, "1'b1",
                                                              "assert")))
    for start, end, newtext in sorted(edits, key=lambda e: -e[0]):
        # pad to preserve newline count of the original span (keeps line nums)
        orig_nl = text[start:end].count("\n")
        new_nl = newtext.count("\n")
        if new_nl < orig_nl:
            newtext = newtext + "\n" * (orig_nl - new_nl)
        text = text[:start] + newtext + text[end:]
    return text
