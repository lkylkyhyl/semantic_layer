"""Non-executing SQL tokens. Quoted strings and identifiers remain indivisible."""
import re

_TOKEN = re.compile(r'''--[^\n]*|/\*.*?\*/|"(?:[^"]|"")*"|\x60(?:[^\x60]|\x60\x60)*\x60|
                       [Ee]'(?:\\.|[^'\\]|'')*'|'(?:[^']|'')*'|\$([a-zA-Z_]\w*|)\$.*?\$\1\$|[\w$]+|::|>=|<=|<>|!=|\S''', re.S | re.X)
_TABLE_CONSTRAINTS = {"CONSTRAINT","PRIMARY","FOREIGN","UNIQUE","CHECK"}
_COL_CONSTRAINTS = {"PRIMARY", "FOREIGN", "UNIQUE", "NOT", "NULL", "CHECK", "DEFAULT", "REFERENCES",
                "CONSTRAINT", "COLLATE", "GENERATED", "IDENTITY", "DEFERRABLE", "AUTO_INCREMENT", "AUTOINCREMENT"}


def _tokens(text):
    return [m[0] for m in _TOKEN.finditer(text) if not m[0].startswith(("--", "/*"))]


def _id(t):
    if t.startswith(('"', chr(96))):
        return t[1:-1].replace(t[0] * 2, t[0])
    return t.lower()


def _name(tokens, i):
    parts = [_id(tokens[i])]
    i += 1
    while tokens[i:i+1] == ["."]:
        parts.append(_id(tokens[i+1]))
        i += 2
    return ".".join(parts), i


def _balanced(tokens, i):
    if tokens[i] != "(":
        raise ValueError(f"expected ( at {tokens[i:i+4]}")
    depth = 1
    for j in range(i+1, len(tokens)):
        depth += (tokens[j] == "(") - (tokens[j] == ")")
        if not depth:
            return tokens[i+1:j], j+1
    raise ValueError("unclosed DDL expression")


def _split(tokens, delim=","):
    depth = start = 0
    for i, t in enumerate(tokens):
        depth += (t == "(") - (t == ")")
        if t == delim and depth == 0:
            if i > start:
                yield tokens[start:i]
            start = i+1
    if depth:
        raise ValueError("unbalanced DDL")
    if start < len(tokens):
        yield tokens[start:]


def _columns(tokens, i):
    body, j = _balanced(tokens, i)
    return tuple(_id(part[0]) for part in _split(body)), j


def _format(tokens):
    result = []
    last = ""
    for token in tokens:
        if result and token not in {",",".",")","(","::"} and last not in {".","(","::"}:
            result.append(" ")
        result.append(token)
        last = token
    return "".join(result)
