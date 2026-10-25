"""Epoptis token-count compatibility rule; separate AST metrics are below.

Compatibility counts alone do not establish BL-176 baseline eligibility.
"""

from __future__ import annotations

import io
import ast
import tokenize


def classify_py(text):
    """Per physical line: blank (whitespace only), comment (only comment/docstring tokens), else code."""
    lines = text.splitlines()
    kinds = ["blank" if not line.strip() else None for line in lines]
    code = set()
    doc = set()
    prev = tokenize.NEWLINE
    toks = list(tokenize.generate_tokens(io.StringIO(text).readline))
    for i, t in enumerate(toks):
        if t.type in (tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
                      tokenize.COMMENT, tokenize.ENDMARKER):
            if t.type not in (tokenize.NL, tokenize.COMMENT):
                prev = t.type
            continue
        is_doc = False
        if t.type == tokenize.STRING and prev in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT):
            j = i + 1
            while j < len(toks) and toks[j].type in (tokenize.COMMENT, tokenize.NL):
                j += 1
            is_doc = j < len(toks) and toks[j].type in (tokenize.NEWLINE, tokenize.ENDMARKER)
        target = doc if is_doc else code
        target.update(range(t.start[0], t.end[0] + 1))
        prev = t.type
    out = {"code": 0, "comment": 0, "blank": 0}
    for n, k in enumerate(kinds, 1):
        if k is None:
            k = "code" if n in code else "comment"  # comment-only lines and docstring lines
        out[k] += 1
    return out


def metrics(raw: bytes, name: str) -> tuple[dict | None, str | None]:
    """Disjoint physical lines; inline comments and AST spans are supplemental.

    Non-Python text has known physical/blank lines, but unknown code semantics.
    Assigned multiline strings remain code. Only real AST docstrings are docs.
    """
    if b'\0' in raw:
        return None, 'NUL-bearing file'
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        return None, 'not UTF-8'
    physical = text.splitlines()
    result = dict(total=len(physical), blank=sum(not line.strip() for line in physical),
                  code=None, comment_only=None, docstring_only=None,
                  inline_comment=None, ast_docstring_lines=None)
    if not name.endswith('.py'):
        return result, 'code/comment/docstring classification unsupported for this language'
    try:
        tree = ast.parse(text)
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (SyntaxError, tokenize.TokenError, ValueError, RecursionError) as error:
        return result, 'Python parse/tokenize failed: ' + type(error).__name__
    spans = []
    def position(row, column):
        return row, len(physical[row-1].encode('utf-8')[:column].decode('utf-8'))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                value = body[0].value
                spans.append((position(value.lineno, value.col_offset),
                              position(value.end_lineno, value.end_col_offset)))
    code, docs, comments = set(), set(), set()
    ignored = {tokenize.ENDMARKER, tokenize.NEWLINE, tokenize.NL, tokenize.INDENT, tokenize.DEDENT}
    for token in tokens:
        if token.type == tokenize.COMMENT:
            comments.add(token.start[0])
        elif token.type not in ignored:
            is_doc = token.type == tokenize.STRING and any(a <= token.start and token.end <= b for a,b in spans)
            (docs if is_doc else code).update(range(token.start[0], token.end[0]+1))
    result.update(code=0, comment_only=0, docstring_only=0,
                  inline_comment=len(comments & (code | docs)), ast_docstring_lines=len(docs))
    for row, line in enumerate(physical, 1):
        if not line.strip():
            continue
        kind = 'code' if row in code else 'docstring_only' if row in docs else 'comment_only'
        result[kind] += 1
    result['epoptis_compatibility'] = classify_py(text)
    assert result['total'] == sum(result[k] for k in ('code','comment_only','docstring_only','blank'))
    return result, None
