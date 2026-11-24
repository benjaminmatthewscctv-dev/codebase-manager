"""Language extractors: source text -> functions/classes, raw imports, HTTP hints.

Standard library only. Python is parsed with `ast`; every other language uses a
comment/string-blanking pass followed by a brace walker, which is approximate
but fast and good enough to map a codebase by function and connector.

Symbol record:
  n name, k kind (fn|method|class|module), l first line, e last line,
  s signature, c raw callee names, p parent name, d nesting depth
"""
import ast
import bisect
import re
import warnings

LANG_BY_EXT = {
    ".py": "python", ".pyw": "python",
    ".js": "js", ".mjs": "js", ".cjs": "js", ".jsx": "js", ".ts": "js", ".tsx": "js",
    ".c": "c", ".h": "c", ".cpp": "c", ".hpp": "c", ".cc": "c", ".cxx": "c", ".hh": "c", ".ino": "c",
    ".dart": "dart", ".kt": "kotlin", ".kts": "kotlin", ".java": "java",
    ".go": "go", ".rs": "rust",
    ".sh": "shell", ".bash": "shell", ".ps1": "powershell", ".psm1": "powershell",
}
# Calls only resolve between files of the same family.
FAMILY = {"python": "python", "js": "js", "c": "c", "dart": "dart", "kotlin": "jvm", "java": "jvm",
          "go": "go", "rust": "rust", "shell": "shell", "powershell": "powershell"}

KEYWORDS = set("""if else for while do switch case catch try finally return sizeof typeof new delete await
yield function class with when synchronized using foreach elif defined throw in of instanceof void super
this assert not and or is lambda def import from as pass raise global nonlocal except fun fn func let var
const static typeof alignof decltype noexcept require""".split())

MAX_CALLS = 80
_ID = r"[A-Za-z_$][\w$]*"
_CALL = re.compile(r"(\.\s*)?(" + _ID + r")\s*\(")

# ---------------------------------------------------------------- blanking
_TOK_C = r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\''
_TOK = {
    "c": re.compile(_TOK_C, re.S),
    "java": re.compile(_TOK_C, re.S),
    "js": re.compile(_TOK_C + r"|`(?:\\.|[^`\\])*`", re.S),
    "dart": re.compile(r'"""(?:.|\n)*?"""|\'\'\'(?:.|\n)*?\'\'\'|' + _TOK_C, re.S),
    "kotlin": re.compile(r'"""(?:.|\n)*?"""|' + _TOK_C, re.S),
    "go": re.compile(_TOK_C + r"|`[^`]*`", re.S),
    "rust": re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"', re.S),
    "powershell": re.compile(r"<#.*?#>|#[^\n]*|\"(?:`.|[^\"`])*\"|'[^']*'", re.S),
}
_NOT_NL = re.compile(r"[^\n]")


def _spaces(s):
    return " " * len(s) if "\n" not in s else _NOT_NL.sub(" ", s)


def _blank_token(tok):
    if tok[0] in "\"'`":
        if len(tok) < 2:
            return tok
        return tok[0] + _spaces(tok[1:-1]) + tok[-1]
    return _spaces(tok)


def _keep_strings(tok):
    return tok if tok[0] in "\"'`" else _spaces(tok)


def strip(text, lang):
    """-> (nocomment, blank): same length as text, newlines preserved.
    nocomment keeps string contents, blank removes them too."""
    tok = _TOK.get(lang)
    if tok is None:
        return text, text
    return tok.sub(lambda m: _keep_strings(m.group()), text), tok.sub(lambda m: _blank_token(m.group()), text)


def _cap_calls(out):
    """Plain calls first: a member call (".name") is the weaker connector."""
    return sorted(out, key=lambda c: (c.startswith("."), c))[:MAX_CALLS]


def _calls(body, own=None):
    """Callee names in a body. A call made on an object, obj.name(), is returned as ".name"."""
    out = {("." if dot else "") + name for dot, name in _CALL.findall(body) if name not in KEYWORDS}
    out.discard(own)
    out.discard("." + own if own else None)
    return _cap_calls(out)


def _sig(text, limit=200):
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _match_open(s):
    """s ends with ')': index of its matching '(' or -1."""
    depth = 0
    for i in range(len(s) - 1, -1, -1):
        ch = s[i]
        if ch == ")":
            depth += 1
        elif ch == "(":
            depth -= 1
            if depth == 0:
                return i
    return -1


# ---------------------------------------------------------------- classifiers
_JS_CLASS = re.compile(r"(?:^|[\s=(,])class\s+(" + _ID + r")")
_JS_CONT = re.compile(r"^(?:export\s+)?(?:declare\s+)?(?:interface|enum|namespace|module)\s+(" + _ID + r")")
_JS_FUNC = re.compile(r"\bfunction\b\s*\*?\s*(" + _ID + r")?\s*(?:<[^>()]*>)?\s*\(")
_JS_ASSIGN = re.compile(r"(" + _ID + r")\s*(?::[^=()]*)?[=:]\s*(?:async\s*)?$")
_JS_WRAPPED = re.compile(r"(" + _ID + r")\s*(?::[^=()]*)?=\s*(?:" + _ID + r"\.)?" + _ID + r"\(\s*(?:async\s*)?$")
_JS_METHOD = re.compile(
    r"^(?:(?:static|async|get|set|public|private|protected|readonly|override|abstract|export|default)\s+)*"
    r"\*?\s*(#?" + _ID + r")\s*(?:<[^>()]*>)?\s*\(")
_TS_RET = re.compile(r"\)\s*:\s*[^()=]+$")


def _js_assigned_name(pre):
    m = _JS_ASSIGN.search(pre) or _JS_WRAPPED.search(pre)
    return m.group(1) if m else None


def _cls_js(d):
    if d.endswith("=>"):
        body = _TS_RET.sub(")", d[:-2].rstrip())
        if body.endswith(")"):
            j = _match_open(body)
            if j < 0:
                return None, None
            pre = body[:j]
        else:
            m = re.search(_ID + r"$", body)
            if not m:
                return None, None
            pre = body[:m.start()]
        pre = re.sub(r"<[^<>]*>\s*$", "", pre.rstrip())
        name = _js_assigned_name(pre.rstrip() + " ")
        return ("fn", name) if name and name not in KEYWORDS else (None, None)
    d2 = _TS_RET.sub(")", d)
    if "function" in d2 and d2.endswith(")"):
        ms = list(_JS_FUNC.finditer(d2))
        if ms and _match_open(d2) == ms[-1].end() - 1:
            m = ms[-1]
            name = m.group(1) or _js_assigned_name(d2[:m.start()].rstrip() + " ")
            return ("fn", name) if name and name not in KEYWORDS else (None, None)
    m = _JS_CLASS.search(d)
    if m and not d.endswith(")"):
        return "class", m.group(1)
    m = _JS_CONT.match(d)
    if m:
        return "class", m.group(1)
    if d2.endswith(")"):
        m = _JS_METHOD.match(d2)
        if m and m.group(1) not in KEYWORDS and _match_open(d2) == m.end() - 1:
            return "fn", m.group(1)
    return None, None


_C_CONT = re.compile(
    r"^(?:typedef\s+)?(?:(?:static|const|extern|export|inline|template\s*<[^{}]*>)\s+)*"
    r"(struct|class|union|enum(?:\s+class)?|namespace)\b\s*([A-Za-z_]\w*)?")
_C_SKIP = {"__attribute__", "__declspec", "alignas", "decltype", "__asm__", "asm", "requires", "__attribute"}
_C_NAME = re.compile(r"((?:[A-Za-z_]\w*\s*(?:::|\.)\s*)*~?[A-Za-z_]\w*|operator\s*[^\s\w(]{1,3})$")
_C_TAIL = re.compile(
    r"^\s*(?:(?:const|noexcept|override|final|volatile|mutable|async\*?|sync\*)\b\s*)*"
    r"(?:throws\s+[\w.,\s]+|->\s*[^{};]+|:\s*.+)?$")
_C_NOTDECL = re.compile(r"\b(?:new|return|throw|await|yield|else|case)\b")


def _c_function(d):
    depth = 0
    cand = None
    for idx, ch in enumerate(d):
        if ch == "(":
            if depth == 0 and cand is None:
                pre = d[:idx].rstrip()
                m = _C_NAME.search(pre)
                if not m:
                    return None
                name = re.sub(r"\s+", "", m.group(1))
                if name in KEYWORDS:
                    return None
                if name not in _C_SKIP:
                    if ("=" in pre and "operator" not in pre) or _C_NOTDECL.search(pre):
                        return None
                    cand = [name, None]
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0 and cand is not None and cand[1] is None:
                cand[1] = idx
    if cand is None or cand[1] is None or depth != 0:
        return None
    return cand[0] if _C_TAIL.match(d[cand[1] + 1:]) else None


def _cls_c(d):
    if d.startswith("#"):
        return None, None
    if d.startswith("extern") and "(" not in d:
        return "ns", None
    m = _C_CONT.match(d)
    if m and "(" not in d:
        if "=" in d:
            return None, None
        return ("ns" if m.group(1) == "namespace" else "class"), m.group(2)
    name = _c_function(d)
    return ("fn", name) if name else (None, None)


_DJ_CONT = re.compile(r"(?:^|\s)(class|interface|enum|mixin|extension|record)\s+([A-Za-z_]\w*)")
_ANNOT = re.compile(r"^(?:@[\w.]+(?:\([^()]*\))?\s*)+")


def _cls_dj(d):
    d = _ANNOT.sub("", d)
    m = _DJ_CONT.search(d)
    if m:
        return "class", m.group(2)
    name = _c_function(d)
    return ("fn", name) if name else (None, None)


_K_FUN = re.compile(r"\bfun\s+(?:<[^>]*>\s*)?(?:[\w<>?,.\s]*?\.)?(`[^`]+`|[A-Za-z_]\w*)\s*\(")
_K_CONT = re.compile(r"(?:^|\s)(class|interface|object)\s+([A-Za-z_]\w*)")


def _cls_kt(d):
    m = _K_FUN.search(d)
    if m:
        return "fn", m.group(1).strip("`")
    m = _K_CONT.search(d)
    return ("class", m.group(2)) if m else (None, None)


_GO_FUNC = re.compile(r"^func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*\(")
_GO_TYPE = re.compile(r"^type\s+([A-Za-z_]\w*)\s+(?:struct|interface)")


def _cls_go(d):
    m = _GO_FUNC.match(d)
    if m:
        return "fn", m.group(1)
    m = _GO_TYPE.match(d)
    return ("class", m.group(1)) if m else (None, None)


_RS_FN = re.compile(r"\bfn\s+([A-Za-z_]\w*)")
_RS_CONT = re.compile(r"\b(impl|trait|mod|struct|enum)\b(?:<[^>]*>)?\s*(?:.*\bfor\s+)?([A-Za-z_]\w*)")


def _cls_rs(d):
    m = _RS_FN.search(d)
    if m:
        return "fn", m.group(1)
    m = _RS_CONT.search(d)
    return ("class", m.group(2)) if m else (None, None)


_CLASSIFY = {"js": _cls_js, "c": _cls_c, "dart": _cls_dj, "java": _cls_dj, "kotlin": _cls_kt,
             "go": _cls_go, "rust": _cls_rs}
# Languages where a function header can only be trusted outside another function.
_NO_NESTED = {"c", "dart", "java"}
_BRACE = re.compile(r"[{}();]")


def _tail_decl(blank, last, i):
    """The declaration that precedes the '{' at i -> (text, start offset)."""
    lo = max(last, i - 1500)
    lines = blank[lo:i].split("\n")
    acc, bal, pos, start = [], 0, i, i
    for ln in reversed(lines):
        pos -= len(ln)
        s = ln.strip()
        if s:
            acc.append(s)
            bal += ln.count(")") - ln.count("(")
            start = pos + (len(ln) - len(ln.lstrip()))
            if bal <= 0:
                break
        elif acc and bal <= 0:
            break
        pos -= 1
    return " ".join(reversed(acc)), start


def _brace_lang(text, lang):
    nocomment, blank = strip(text, lang)
    nl = [m.start() for m in re.finditer("\n", blank)]
    line_of = lambda p: bisect.bisect_left(nl, p) + 1
    classify = _CLASSIFY[lang]
    syms, stack, spans, last = [], [], {}, 0
    n = len(blank)
    pd = 0  # parentheses open inside the current block

    def close(b, pos):
        if b["sym"] is not None:
            syms[b["sym"]]["e"] = line_of(pos)
            spans[b["sym"]] = (b["o"], pos)

    for m in _BRACE.finditer(blank):
        i = m.start()
        ch = blank[i]
        if ch == "(":
            pd += 1
            continue
        if ch == ")":
            pd = max(0, pd - 1)
            continue
        if ch == ";":
            if pd == 0:
                last = i + 1
            continue
        if ch == "}":
            if stack:
                b = stack.pop()
                if b["kind"] == "lit":
                    continue
                close(b, i)
                pd = b["pd"]
            last = i + 1
            continue
        if pd > 0:
            # f({a, b}) / f(x, {int a}) / g({key: 1}): a pattern or literal, not a block. It must not
            # split the declaration it belongs to.
            j = i - 1
            while j >= 0 and blank[j] in " \t\r\n":
                j -= 1
            if j >= 0 and blank[j] in "(,=:[?":
                stack.append({"kind": "lit", "name": None, "sym": None, "o": i, "pd": pd})
                continue
        decl, dstart = _tail_decl(blank, last, i)
        kind, name = classify(decl) if decl else (None, None)
        in_fn = any(b["kind"] == "fn" for b in stack)
        if kind == "fn" and in_fn and lang in _NO_NESTED:
            col0 = dstart == 0 or blank[dstart - 1] == "\n"
            if lang == "c" and col0:
                # Unbalanced braces (usually #if/#else): a column-0 definition restarts nesting.
                while stack:
                    close(stack.pop(), dstart)
                in_fn, pd = False, 0
            else:
                kind = None
        sym = None
        if kind in ("fn", "class") and name:
            parent = next((b for b in reversed(stack) if b["name"]), None)
            k = "class" if kind == "class" else ("method" if parent and parent["kind"] == "class" else "fn")
            depth = sum(1 for b in stack if b["sym"] is not None)
            syms.append({"n": name, "k": k, "l": line_of(dstart), "e": line_of(i),
                         "s": _sig(nocomment[dstart:i]), "c": [], "p": parent["name"] if parent else None,
                         "d": depth})
            sym = len(syms) - 1
        stack.append({"kind": kind or "other", "name": name if kind else None, "sym": sym, "o": i, "pd": pd})
        pd = 0
        last = i + 1
    while stack:
        close(stack.pop(), n)

    for si, (o, c) in spans.items():
        if syms[si]["k"] != "class":
            syms[si]["c"] = _calls(blank[o + 1:c], syms[si]["n"])

    if lang == "kotlin":
        _kotlin_expression_funs(blank, nocomment, syms, spans, line_of)
    if lang == "dart":
        _dart_arrow_members(blank, nocomment, syms, spans, line_of)

    # Calls made outside any function: the file's own top-level behaviour.
    tops = sorted(spans[si] for si in spans if syms[si]["k"] != "class")
    parts, cur = [], 0
    for o, c in tops:
        if o >= cur:
            parts.append(blank[cur:o])
            cur = c
    parts.append(blank[cur:])
    top_calls = _calls(" ".join(parts))
    if top_calls:
        syms.append({"n": "(top level)", "k": "module", "l": 1, "e": line_of(n), "s": "", "c": top_calls,
                     "p": None, "d": 0})
    return syms, nocomment


def _enclosing_class(pos, syms, spans):
    best = None
    for si, (o, c) in spans.items():
        if syms[si]["k"] == "class" and o < pos < c and (best is None or o > best[0]):
            best = (o, syms[si]["n"])
    return best[1] if best else None


def _in_function(pos, syms, spans):
    return any(syms[si]["k"] != "class" and o < pos < c for si, (o, c) in spans.items())


def _kotlin_expression_funs(blank, nocomment, syms, spans, line_of):
    have = {(s["n"], s["l"]) for s in syms}
    lines = blank.split("\n")
    for m in _K_FUN.finditer(blank):
        name, line = m.group(1).strip("`"), line_of(m.start())
        if (name, line) in have or any(s["n"] == name and s["l"] <= line <= s["l"] + 2 for s in syms if s["k"] != "class"):
            continue
        indent = len(lines[line - 1]) - len(lines[line - 1].lstrip())
        end = line
        while end < len(lines) and lines[end].strip() and len(lines[end]) - len(lines[end].lstrip()) > indent:
            end += 1
        body = "\n".join(lines[line - 1:end])
        parent = _enclosing_class(m.start(), syms, spans)
        syms.append({"n": name, "k": "method" if parent else "fn", "l": line, "e": end,
                     "s": _sig(nocomment.split("\n")[line - 1]), "c": _calls(body[body.find(")") + 1:], name),
                     "p": parent, "d": 1 if parent else 0})


_DART_ARROW = re.compile(
    r"^[ \t]*(?:(?:static|final|const|external|factory|override)\s+)*(?:[\w<>?,.\[\] ]+?\s+)?(?:get\s+)?"
    r"([A-Za-z_]\w*)\s*(?:\([^;{}]*?\))?\s*(?:async\s*)?=>", re.M)


def _dart_arrow_members(blank, nocomment, syms, spans, line_of):
    for m in _DART_ARROW.finditer(blank):
        name = m.group(1)
        if name in KEYWORDS or _in_function(m.start(), syms, spans):
            continue
        end = blank.find(";", m.end())
        end = len(blank) if end < 0 else end
        parent = _enclosing_class(m.start(), syms, spans)
        line = line_of(m.start(1))
        syms.append({"n": name, "k": "method" if parent else "fn", "l": line, "e": line_of(end),
                     "s": _sig(nocomment[m.start():m.end()]), "c": _calls(blank[m.end():end], name),
                     "p": parent, "d": 1 if parent else 0})


# ---------------------------------------------------------------- python
def _python(text):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return _python_fallback(text)
    syms, imports = [], []

    def calls(node, own):
        out = set()
        for n in ast.walk(node):
            if isinstance(n, ast.Call):
                f = n.func
                if isinstance(f, ast.Name):
                    out.add(f.id)
                elif isinstance(f, ast.Attribute):
                    out.add("." + f.attr)
        out.discard(own)
        return _cap_calls(out)

    def sig(node):
        try:
            args = ast.unparse(node.args)
        except Exception:
            args = "..."
        return (("async def " if isinstance(node, ast.AsyncFunctionDef) else "def ") + node.name + "(" + args + ")")[:200]

    top_calls = set()

    def visit(body, parent, pkind, depth):
        for n in body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                syms.append({"n": n.name, "k": "method" if pkind == "class" else "fn", "l": n.lineno,
                             "e": getattr(n, "end_lineno", n.lineno), "s": sig(n), "c": calls(n, n.name),
                             "p": parent, "d": depth})
                visit(n.body, n.name, "fn", depth + 1)
            elif isinstance(n, ast.ClassDef):
                try:
                    bases = ", ".join(ast.unparse(b) for b in n.bases)
                except Exception:
                    bases = ""
                syms.append({"n": n.name, "k": "class", "l": n.lineno, "e": getattr(n, "end_lineno", n.lineno),
                             "s": ("class " + n.name + ("(" + bases + ")" if bases else ""))[:200], "c": [],
                             "p": parent, "d": depth})
                visit(n.body, n.name, "class", depth + 1)
            else:
                for field in ("body", "orelse", "finalbody", "handlers"):
                    sub = getattr(n, field, None)
                    if isinstance(sub, list) and sub and isinstance(sub[0], ast.AST):
                        if field == "handlers":
                            for h in sub:
                                visit(h.body, parent, pkind, depth)
                        else:
                            visit(sub, parent, pkind, depth)
                if depth == 0 and not isinstance(n, (ast.Import, ast.ImportFrom)):
                    top_calls.update(calls(n, None))

    visit(tree.body, None, None, 0)
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                imports.append({"m": a.name, "lv": 0, "names": []})
        elif isinstance(n, ast.ImportFrom):
            imports.append({"m": n.module or "", "lv": n.level or 0, "names": [a.name for a in n.names][:30]})
    if top_calls:
        syms.append({"n": "(top level)", "k": "module", "l": 1, "e": text.count("\n") + 1, "s": "",
                     "c": _cap_calls(top_calls), "p": None, "d": 0})
    return syms, imports


_PY_DEF = re.compile(r"^([ \t]*)(?:async\s+)?(def|class)\s+([A-Za-z_]\w*)", re.M)
_PY_IMPORT = re.compile(r"^[ \t]*(?:from\s+(\.*)([\w.]*)\s+import\s+([\w, ]+)|import\s+([\w.]+))", re.M)


def _python_fallback(text):
    lines = text.split("\n")
    nl = [m.start() for m in re.finditer("\n", text)]
    syms = []
    for m in _PY_DEF.finditer(text):
        line = bisect.bisect_left(nl, m.start()) + 1
        indent = len(m.group(1).expandtabs())
        end = line
        while end < len(lines):
            ln = lines[end]
            if ln.strip() and len(ln.expandtabs()) - len(ln.expandtabs().lstrip()) <= indent:
                break
            end += 1
        body = "\n".join(lines[line:end])
        syms.append({"n": m.group(3), "k": "class" if m.group(2) == "class" else "fn", "l": line, "e": end,
                     "s": lines[line - 1].strip()[:200],
                     "c": [] if m.group(2) == "class" else _calls(body, m.group(3)), "p": None,
                     "d": 0 if indent == 0 else 1})
    imports = []
    for m in _PY_IMPORT.finditer(text):
        if m.group(4):
            imports.append({"m": m.group(4), "lv": 0, "names": []})
        else:
            imports.append({"m": m.group(2), "lv": len(m.group(1)),
                            "names": [x.strip() for x in m.group(3).split(",") if x.strip()]})
    return syms, imports


# ---------------------------------------------------------------- shell / powershell
_SH_FN = re.compile(r"^[ \t]*(?:function[ \t]+([A-Za-z_][\w-]*)[ \t]*(?:\(\))?|([A-Za-z_][\w-]*)[ \t]*\(\))[ \t]*\{?", re.M)
_SH_WORD = re.compile(r"[A-Za-z_][\w-]*")


def _shell(text):
    lines = text.split("\n")
    nl = [m.start() for m in re.finditer("\n", text)]
    syms, covered = [], set()
    for m in _SH_FN.finditer(text):
        name = m.group(1) or m.group(2)
        line = bisect.bisect_left(nl, m.start()) + 1
        end = line
        while end < len(lines) and not re.match(r"^[ \t]*\}", lines[end]):
            end += 1
        end = min(end + 1, len(lines))
        body = "\n".join(l for l in lines[line:end] if not l.lstrip().startswith("#"))
        calls = set(_SH_WORD.findall(body))
        calls.discard(name)
        syms.append({"n": name, "k": "fn", "l": line, "e": end, "s": lines[line - 1].strip()[:200],
                     "c": sorted(calls), "p": None, "d": 0})
        covered.update(range(line, end + 1))
    rest = "\n".join(l for i, l in enumerate(lines, 1) if i not in covered and not l.lstrip().startswith("#"))
    top = set(_SH_WORD.findall(rest))
    if top:
        syms.append({"n": "(top level)", "k": "module", "l": 1, "e": len(lines), "s": "", "c": sorted(top),
                     "p": None, "d": 0})
    imports = re.findall(r"^[ \t]*(?:source|\.)[ \t]+[\"']?([^\s\"';]+)", text, re.M)
    return syms, imports


_PS_FN = re.compile(r"\bfunction\s+([A-Za-z_][\w-]*(?::[\w-]+)?)", re.I)
_PS_WORD = re.compile(r"[A-Za-z_][\w]*(?:-[\w]+)*")


def _powershell(text):
    nocomment, blank = strip(text, "powershell")
    nl = [m.start() for m in re.finditer("\n", blank)]
    line_of = lambda p: bisect.bisect_left(nl, p) + 1
    syms, spans = [], []
    for m in _PS_FN.finditer(blank):
        o = blank.find("{", m.end())
        if o < 0:
            continue
        depth, c = 0, len(blank)
        for b in re.finditer(r"[{}]", blank[o:]):
            depth += 1 if b.group() == "{" else -1
            if depth == 0:
                c = o + b.start()
                break
        name = m.group(1).split(":")[-1]
        calls = set(_PS_WORD.findall(blank[o + 1:c]))
        calls.discard(name)
        syms.append({"n": name, "k": "fn", "l": line_of(m.start()), "e": line_of(c),
                     "s": _sig(nocomment[m.start():o]), "c": sorted(calls), "p": None, "d": 0})
        spans.append((m.start(), c))
    parts, cur = [], 0
    for o, c in sorted(spans):
        if o >= cur:
            parts.append(blank[cur:o])
            cur = c
    parts.append(blank[cur:])
    top = set(_PS_WORD.findall(" ".join(parts)))
    if top:
        syms.append({"n": "(top level)", "k": "module", "l": 1, "e": line_of(len(blank)), "s": "",
                     "c": sorted(top), "p": None, "d": 0})
    imports = re.findall(r"^[ \t]*\.[ \t]+[\"']?([^\s\"']+\.ps1)", nocomment, re.M | re.I)
    imports += re.findall(r"Import-Module\s+[\"']?([^\s\"';]+)", nocomment, re.I)
    return syms, imports


# ---------------------------------------------------------------- imports per language
_JS_IMPORT = re.compile(
    r"""(?:\bimport\s+(?:[^'"`;]*?\s+from\s+)?|\bexport\s+[^'"`;]*?\s+from\s+|\brequire\s*\(\s*|\bimport\s*\(\s*)['"]([^'"\n]+)['"]""")
_C_INCLUDE = re.compile(r"^[ \t]*#[ \t]*include[ \t]*([<\"])([^>\"\n]+)[>\"]", re.M)
_DART_IMPORT = re.compile(r"^[ \t]*(?:import|export|part)\s+['\"]([^'\"]+)['\"]", re.M)
_JVM_IMPORT = re.compile(r"^[ \t]*import\s+(?:static\s+)?([\w.]+)", re.M)
_JVM_PKG = re.compile(r"^[ \t]*package\s+([\w.]+)", re.M)
_GO_IMPORT = re.compile(r"^[ \t]*(?:import\s+)?(?:[\w.]+\s+)?\"([\w./-]+)\"[ \t]*$", re.M)


def _imports(lang, nocomment):
    if lang == "js":
        return sorted(set(_JS_IMPORT.findall(nocomment)))
    if lang == "c":
        return sorted({("<" if a == "<" else "") + b.strip() for a, b in _C_INCLUDE.findall(nocomment)})
    if lang == "dart":
        return sorted(set(_DART_IMPORT.findall(nocomment)))
    if lang in ("kotlin", "java"):
        return sorted(set(_JVM_IMPORT.findall(nocomment)))
    if lang == "go":
        return sorted(set(_GO_IMPORT.findall(nocomment)))
    return []


# ---------------------------------------------------------------- HTTP hints
# obj.verb('/path', handler) is a route; the same shape on an HTTP client object is a request.
_VERB_CALL = re.compile(
    r"""\b([\w$]+)\.(get|post|put|delete|patch|all|use|route|websocket)\(\s*f?['"`](/[^'"`\s]*)['"`]"""
    r"""\s*(,\s*(?:async\b|\(|function\b|[A-Za-z_$][\w$.]*\s*[,)]))?""")
_CLIENT_OBJ = re.compile(r"axios|http|request|session|client|fetch|got$|^ky$|agent|dio|^api$", re.I)
_ROUTES = [
    re.compile(r"""\b\w*(?:server|app|http|web)\w*\.on\(\s*['"`](/[^'"`\s]*)['"`]""", re.I),
    re.compile(r"""@\w+(?:\.\w+)*\.(?:get|post|put|delete|patch|route|websocket)\(\s*['"](/[^'"]*)['"]"""),
    re.compile(r"""\b(?:path|pathname|url|uri|route)\s*(?:===?|\.startswith\(|\.startsWith\()\s*['"`](/[\w\-/.{}:<>]*)['"`]""", re.I),
    re.compile(r"""\.uri\s*=\s*"(/[^"]*)\""""),
]
_CLIENTS = [
    re.compile(r"""\b(?:fetch|urlopen|WebSocket|EventSource|Uri\.parse)\(\s*f?['"`]([^'"`\s]+)['"`]"""),
    re.compile(r"""['"`]((?:https?://[\w.:\-${}]+)?/api/[\w\-/.${}:<>]*)"""),
]


def norm_path(p):
    """URL or route -> comparable path ('/api/items/*')."""
    p = re.sub(r"^[a-z]+://[^/]*", "", p)
    p = re.sub(r"\$\{[^}]*\}|\{[^}]*\}|<[^>]*>|:[A-Za-z_]\w*", "*", p)
    p = p.split("?")[0].split("#")[0].rstrip("/")
    if not p.startswith("/") or not any(seg and seg != "*" for seg in p.split("/")):
        return ""
    return p


def _http(text):
    routes, clients = set(), set()
    for m in _VERB_CALL.finditer(text):
        obj, verb, path, handler = m.groups()
        path = norm_path(path)
        if not path:
            continue
        is_route = verb == "use" or (handler and not _CLIENT_OBJ.search(obj))
        (routes if is_route else clients).add(path)
    for rx in _ROUTES:
        routes.update(filter(None, (norm_path(x) for x in rx.findall(text))))
    for rx in _CLIENTS:
        clients.update(filter(None, (norm_path(x) for x in rx.findall(text))))
    return {"r": sorted(routes)[:200], "c": sorted(clients - routes)[:200]}


# ---------------------------------------------------------------- entry point
def extract(ext, text):
    """-> {"lang", "sy": symbols, "im": raw imports, "ht": http hints, "pkg": jvm package}"""
    lang = LANG_BY_EXT.get(ext)
    out = {"lang": lang, "sy": [], "im": [], "ht": {"r": [], "c": []}, "pkg": None}
    if lang is None:
        return out
    if lang == "python":
        out["sy"], out["im"] = _python(text)
        out["ht"] = _http(text)
    elif lang == "shell":
        out["sy"], out["im"] = _shell(text)
    elif lang == "powershell":
        out["sy"], out["im"] = _powershell(text)
    else:
        out["sy"], nocomment = _brace_lang(text, lang)
        out["im"] = _imports(lang, nocomment)
        out["ht"] = _http(nocomment)
        if lang in ("kotlin", "java"):
            m = _JVM_PKG.search(nocomment)
            out["pkg"] = m.group(1) if m else None
    return out
