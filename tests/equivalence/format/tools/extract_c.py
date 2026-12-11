#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""
Copy top-level C definitions (functions, tables, variables) out of a source
file, unchanged, so that the original driver code can be compiled against
the NFC simulator with a small shim instead of being re-typed by hand.

usage: extract_c.py FILE NAME [NAME...]  > out.c
       extract_c.py --defines FILE REGEX     > out.h

Each NAME is looked up as a top-level definition: a function body
"NAME(...) {...}" or an initialised object "NAME[] = {...};" /
"NAME = ...;". The text is emitted verbatim, preceded by a #line directive
that points back to the original file, so compiler messages and the
evidence in the README refer to the real source lines. Missing names are an
error.

With --defines, every #define (with its continuation lines) whose macro
name matches REGEX (Python re.fullmatch) is copied, wrapped in #ifndef so
that a macro defined twice in the same file keeps its first definition.
"""
import re
import sys


def blank_comments(src):
    """Same-length copy of src with comments, strings and char literals
    replaced by spaces (newlines kept), for brace and token scanning."""
    out = list(src)
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if src.startswith('/*', i):
            j = src.find('*/', i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if out[k] != '\n':
                    out[k] = ' '
            i = j
        elif src.startswith('//', i):
            j = src.find('\n', i)
            j = n if j < 0 else j
            for k in range(i, j):
                out[k] = ' '
            i = j
        elif c in '"\'':
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == '\\' else 1
            for k in range(i + 1, min(j, n)):
                if out[k] != '\n':
                    out[k] = ' '
            i = j + 1
        else:
            i += 1
    return ''.join(out)


def depth_map(clean):
    """Brace depth before each character; preprocessor lines are ignored."""
    depth = [0] * (len(clean) + 1)
    d = 0
    line_start = True
    in_pp = False
    for i, c in enumerate(clean):
        depth[i] = d
        if line_start:
            in_pp = clean[i:].lstrip(' \t').startswith('#')
        line_start = c == '\n'
        if in_pp:
            if c == '\n' and (i == 0 or clean[i - 1] != '\\'):
                in_pp = False
            continue
        if c == '{':
            d += 1
        elif c == '}':
            d -= 1
    depth[len(clean)] = d
    return depth


def match_paren(clean, i, open_c, close_c):
    d = 0
    for j in range(i, len(clean)):
        if clean[j] == open_c:
            d += 1
        elif clean[j] == close_c:
            d -= 1
            if d == 0:
                return j
    raise ValueError('unbalanced')


def statement_start(clean, src, i):
    """Start of the top-level declaration that contains position i: just
    after the previous ';' or '}' at depth 0, a preprocessor line, or a
    comment."""
    j = i
    while j > 0:
        c = clean[j - 1]
        if c in ';}':
            break
        if c == '\n':
            # a preprocessor line ends the previous statement
            ls = clean.rfind('\n', 0, j - 1) + 1
            if clean[ls:j - 1].lstrip().startswith('#'):
                break
            # a line that is blank in clean but not in src was a comment
            if clean[ls:j - 1].strip() == '' and src[ls:j - 1].strip() != '':
                break
        j -= 1
    while j < i and clean[j] in ' \t\n':
        j += 1
    return j


def find_definition(src, clean, depth, name):
    for m in re.finditer(r'\b%s\b' % re.escape(name), clean):
        i = m.start()
        if depth[i] != 0:
            continue
        k = m.end()
        while k < len(clean) and clean[k] in ' \t\n':
            k += 1
        if k < len(clean) and clean[k] == '(':
            # function definition: (...) followed by '{'
            e = match_paren(clean, k, '(', ')') + 1
            while e < len(clean) and clean[e] in ' \t\n':
                e += 1
            if e >= len(clean) or clean[e] != '{':
                continue
            end = match_paren(clean, e, '{', '}') + 1
            start = statement_start(clean, src, i)
            return start, end
        # object definition: NAME[...] = ... ; or NAME = ... ;
        e = k
        if e < len(clean) and clean[e] == '[':
            e = match_paren(clean, e, '[', ']') + 1
            while e < len(clean) and clean[e] in ' \t\n':
                e += 1
        if e < len(clean) and clean[e] == '=':
            j = e
            d = 0
            while j < len(clean):
                if clean[j] == '{':
                    d += 1
                elif clean[j] == '}':
                    d -= 1
                elif clean[j] == ';' and d == 0:
                    break
                j += 1
            start = statement_start(clean, src, i)
            return start, j + 1
    return None


def defines(path, regex):
    lines = open(path, encoding='utf-8', errors='replace').read().split('\n')
    out = []
    i = 0
    rx = re.compile(regex)
    while i < len(lines):
        m = re.match(r'\s*#\s*define\s+([A-Za-z_]\w*)', lines[i])
        j = i
        while lines[j].rstrip().endswith('\\') and j + 1 < len(lines):
            j += 1
        if m and rx.fullmatch(m.group(1)):
            body = '\n'.join(lines[i:j + 1])
            out.append('#line %d "%s"\n#ifndef %s\n%s\n#endif' %
                       (i + 1, path, m.group(1), body))
        i = j + 1
    if not out:
        sys.exit('extract_c.py: %s: no #define matches %s' % (path, regex))
    sys.stdout.write('\n'.join(out) + '\n')


def main():
    if len(sys.argv) == 4 and sys.argv[1] == '--defines':
        return defines(sys.argv[2], sys.argv[3])
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    path = sys.argv[1]
    src = open(path, encoding='utf-8', errors='replace').read()
    clean = blank_comments(src)
    depth = depth_map(clean)
    out = []
    for name in sys.argv[2:]:
        r = find_definition(src, clean, depth, name)
        if not r:
            sys.exit('extract_c.py: %s: no top-level definition of %s' % (path, name))
        start, end = r
        line = src.count('\n', 0, start) + 1
        out.append('#line %d "%s"\n%s\n' % (line, path, src[start:end]))
    sys.stdout.write('\n'.join(out))


if __name__ == '__main__':
    main()
