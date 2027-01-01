"""textfix.py - turn raw ASR output into clean prose or code.

    clean(raw, code=False)      raw text -> final text

Run `python textfix.py` for an interactive tester (no microphone needed).
"""
import re

try:
    from text_to_num import alpha2digit  # installed with NeMo; optional
except Exception:
    alpha2digit = None

# ------------------------------------------------------------------ settings
EOU_IN_PROSE = "."   # what <EOU> (end of utterance) becomes in prose mode
EOU_IN_CODE = ""     # ...and in code mode ("" drops it)
MAIL_DOMAINS = ["gmail", "googlemail", "outlook", "hotmail", "yahoo", "icloud",
                "proton", "protonmail", "live", "msn", "aol", "zoho"]  # add yours
PERIOD_BLOCK = {"a", "the", "this", "that", "each", "every", "grace", "trial",
                "probation", "transition", "time", "same", "long", "short", "brief"}
KEYWORDS = {"if", "elif", "for", "while", "switch", "return", "and", "or", "not", "in",
            "with", "except", "catch", "assert", "await", "yield", "else"}  # keep "if (x)"

TLDS = set("com org net io dev ai co uk edu gov app me info us in de fr jp au ca xyz tech cloud".split())
EXTS = set("py js ts tsx jsx json md txt csv html css yaml yml toml exe sh bat ps1 java cpp c h "
           "go rs rb php sql xml ini cfg log pdf docx xlsx pptx png jpg jpeg gif svg zip tar gz ipynb lock".split())
SUFFIX = TLDS | EXTS

# spacing flags: (no space before, no space after)
LEFT, OPEN, TIGHT, SPACED = (True, False), (False, True), (True, True), (False, False)
EOS = {".", "?", "!", "\n", "\n\n"}


class Tok:
    __slots__ = ("text", "kind", "nb", "na", "eos", "fn", "single", "joiner")

    def __init__(self, text, kind="word", flags=SPACED, eos=False, fn=None, single=False, joiner=False):
        self.text, self.kind = text, kind          # kind: word | id | sym | case | end
        self.nb, self.na = flags
        self.eos, self.fn, self.single, self.joiner = eos, fn, single, joiner


# ------------------------------------------------------------ spoken symbols
SYMS = {}  # phrase tuple -> (text, flags, code_only)


def add(phrases, text, flags=SPACED, code=False):
    for p in phrases.split("|"):
        SYMS[tuple(p.split())] = (text, flags, code)


# punctuation and everyday symbols (always on)
add("comma", ",", LEFT)
add("full stop", ".", LEFT)
add("question mark", "?", LEFT)
add("exclamation mark|exclamation point", "!", LEFT)
add("semicolon|semi colon", ";", LEFT)
add("ellipsis|dot dot dot", "...", LEFT)
add("hyphen", "-", TIGHT)
add("em dash", "\u2014", TIGHT)
add("en dash", "\u2013", TIGHT)
add("apostrophe", "'", TIGHT)
add("new line|newline|line break", "\n", TIGHT)
add("new paragraph", "\n\n", TIGHT)
add("ampersand", "&")
add("percent sign", "%", LEFT)
add("dollar sign", "$", OPEN)
add("euro sign", "\u20ac", OPEN)
add("rupee sign", "\u20b9", OPEN)
add("yen sign", "\u00a5", OPEN)
add("sterling sign", "\u00a3", OPEN)
add("degree sign", "\u00b0", LEFT)
add("copyright sign|copyright symbol", "\u00a9")
add("trademark sign", "\u2122")
add("registered sign", "\u00ae")
add("check mark|tick mark", "\u2713")
add("bullet point", "\u2022")
add("at sign|at symbol", "@", TIGHT)
add("hashtag|hash tag|pound sign|number sign|hash sign", "#", OPEN)
add("slash|forward slash", "/", TIGHT)
add("backslash|back slash", "\\", TIGHT)
add("underscore", "_", TIGHT)
add("double underscore", "__", TIGHT)
add("colon slash slash", "://", TIGHT)
add("double colon", "::", TIGHT)
add("tilde", "~", OPEN)
add("caret", "^")
add("asterisk", "*", OPEN)
add("double asterisk", "**", OPEN)
add("vertical bar", "|")
add("equal sign", "=")
add("plus sign", "+")
add("triple backtick|triple back tick", "```")

# brackets and quotes (always on)
add("open paren|open parenthesis|open parentheses|left paren|left parenthesis", "(", OPEN)
add("close paren|close parenthesis|close parentheses|right paren|right parenthesis", ")", LEFT)
add("open bracket|left bracket|open square bracket|left square bracket", "[", OPEN)
add("close bracket|right bracket|close square bracket|right square bracket", "]", LEFT)
add("open brace|left brace|open curly|left curly|open curly brace|left curly brace|"
    "open curly bracket|left curly bracket", "{", OPEN)
add("close brace|right brace|close curly|right curly|close curly brace|right curly brace|"
    "close curly bracket|right curly bracket", "}", LEFT)
add("open angle|open angle bracket|left angle bracket", "<", OPEN)
add("close angle|close angle bracket|right angle bracket", ">", LEFT)
add("open quote|begin quote|open double quote|left quote", '"', OPEN)
add("close quote|end quote|close double quote|right quote|unquote", '"', LEFT)
add("open single quote|begin single quote", "'", OPEN)
add("close single quote|end single quote", "'", LEFT)

# programming (code mode only: these words are too common in normal speech)
add("equals", "=", code=True)
add("double equals|equals equals|is equal to", "==", code=True)
add("triple equals|strict equals", "===", code=True)
add("not equals|not equal to|is not equal to|bang equals", "!=", code=True)
add("strict not equals|not double equals", "!==", code=True)
add("less than", "<", code=True)
add("greater than", ">", code=True)
add("less than or equal to|less than or equal|less than equal to", "<=", code=True)
add("greater than or equal to|greater than or equal|greater than equal to", ">=", code=True)
add("plus", "+", code=True)
add("minus", "-", code=True)
add("times|multiplied by", "*", code=True)
add("divided by|divide by", "/", code=True)
add("modulo|modulus|mod", "%", code=True)
add("to the power of|raised to", "**", code=True)
add("plus equals", "+=", code=True)
add("minus equals", "-=", code=True)
add("times equals", "*=", code=True)
add("divide equals|divided equals", "/=", code=True)
add("modulo equals", "%=", code=True)
add("plus plus", "++", LEFT, code=True)
add("minus minus", "--", LEFT, code=True)
add("double ampersand|logical and", "&&", code=True)
add("double pipe|logical or", "||", code=True)
add("bitwise and", "&", code=True)
add("bitwise or|pipe", "|", code=True)
add("bitwise xor", "^", code=True)
add("shift left", "<<", code=True)
add("shift right", ">>", code=True)
add("arrow|thin arrow|right arrow", "->", code=True)
add("fat arrow|big arrow", "=>", code=True)
add("left arrow", "<-", code=True)
add("colon equals|walrus", ":=", code=True)
add("double question mark|null coalescing", "??", code=True)
add("optional chaining", "?.", TIGHT, code=True)
add("bang|not sign", "!", OPEN, code=True)
add("star", "*", OPEN, code=True)
add("double star", "**", OPEN, code=True)
add("dash", "-", OPEN, code=True)
add("double dash", "--", OPEN, code=True)
add("hash", "#", code=True)
add("dot dot", "..", code=True)
add("dot slash", "./", OPEN, code=True)
add("dot dot slash", "../", OPEN, code=True)
add("spread|triple dot", "...", OPEN, code=True)
add("space", " ", TIGHT, code=True)       # forces a space: "cat space dot env" -> "cat .env"
add("no space", "", TIGHT, code=True)     # glues neighbours: "foo no space bar" -> "foobar"
add("tab", "\t", TIGHT, code=True)

# emoji (need the word "emoji")
add("smiley emoji|smile emoji", "\U0001F60A")
add("laughing emoji", "\U0001F602")
add("thumbs up emoji", "\U0001F44D")
add("heart emoji", "\u2764\ufe0f")
add("fire emoji", "\U0001F525")
add("party emoji", "\U0001F389")
add("thinking emoji", "\U0001F914")
add("clapping emoji|clap emoji", "\U0001F44F")
add("folded hands emoji|pray emoji|thank you emoji", "\U0001F64F")

# quotes that open on first use and close on second: (char, code_only)
TOGGLES = {("double", "quote"): ('"', False), ("single", "quote"): ("'", False),
           ("back", "tick"): ("`", False), ("backtick",): ("`", False),
           ("quote",): ('"', True)}

# urls: these words become symbols inside a url or email, in any mode
URL_JOIN = {("dot",): ".", ("slash",): "/", ("forward", "slash"): "/", ("dash",): "-",
            ("hyphen",): "-", ("underscore",): "_", ("colon",): ":", ("question", "mark"): "?",
            ("equals",): "=", ("ampersand",): "&", ("hash",): "#"}
URL_FIRST = {k[0] for k in URL_JOIN}

# ------------------------------------------------------------ case commands
CASES = {}  # phrase tuple -> (function, takes_one_word, code_only)


def _cap(w):
    return w[:1].upper() + w[1:]


def case(phrases, fn, single=False, code=False):
    for p in phrases.split("|"):
        CASES[tuple(p.split())] = (fn, single, code)


case("camel case", lambda w: w[0].lower() + "".join(_cap(x.lower()) for x in w[1:]))
case("pascal case", lambda w: "".join(_cap(x.lower()) for x in w))
case("snake case", lambda w: "_".join(x.lower() for x in w))
case("screaming snake case|constant case|upper snake case", lambda w: "_".join(w).upper())
case("kebab case|dash case", lambda w: "-".join(x.lower() for x in w))
case("title case", lambda w: " ".join(_cap(x) for x in w))
case("all caps|all capitals", lambda w: " ".join(w).upper())
case("no caps|all lowercase", lambda w: " ".join(w).lower())
case("upper case", lambda w: " ".join(w).upper(), code=True)
case("lower case", lambda w: " ".join(w).lower(), code=True)
case("cap", lambda w: _cap(w[0]), single=True)
case("dunder", lambda w: "__%s__" % w[0].lower(), single=True)
END = {("end", "case"), ("stop", "case")}   # "camel case foo bar end case baz"

# ------------------------------------------------- prose-only vocabulary fixes
VOCAB = {tuple(k.split()): v for k, v in {
    "github": "GitHub", "gitlab": "GitLab", "javascript": "JavaScript", "typescript": "TypeScript",
    "python": "Python", "json": "JSON", "yaml": "YAML", "api": "API", "apis": "APIs", "url": "URL",
    "urls": "URLs", "html": "HTML", "css": "CSS", "sql": "SQL", "ssh": "SSH", "cli": "CLI", "gui": "GUI",
    "ui": "UI", "ux": "UX", "ai": "AI", "llm": "LLM", "llms": "LLMs", "gpu": "GPU", "cpu": "CPU",
    "pdf": "PDF", "csv": "CSV", "aws": "AWS", "gcp": "GCP", "sdk": "SDK", "ide": "IDE", "usb": "USB",
    "docker": "Docker", "kubernetes": "Kubernetes", "linux": "Linux", "macos": "macOS", "ios": "iOS",
    "android": "Android", "iphone": "iPhone", "openai": "OpenAI", "chat gpt": "ChatGPT",
    "chatgpt": "ChatGPT", "copilot": "Copilot", "vs code": "VS Code", "nvidia": "NVIDIA",
    "linkedin": "LinkedIn", "youtube": "YouTube", "wi fi": "Wi-Fi", "wifi": "Wi-Fi",
    "pytorch": "PyTorch", "numpy": "NumPy", "nemo": "NeMo", "node js": "Node.js",
}.items()}

MAXLEN = max(len(k) for t in (SYMS, CASES, VOCAB, TOGGLES, URL_JOIN, END) for k in t)

# ----------------------------------------------------------------- helpers
_CC = "uk|in|au|jp|nz|za|de|fr|ca"
EMAIL = re.compile(
    r"\b([\w+-]+(?:\s+(?:dot|underscore|dash|hyphen)\s+[\w+-]+)*)\s+at\s+(%s)\s+dot\s+(%s)(?:\s+dot\s+(%s))?\b"
    % ("|".join(MAIL_DOMAINS), "|".join(sorted(TLDS, key=len, reverse=True)), _CC), re.I)


def _email(m):
    local = re.sub(r"\s+dot\s+", ".", m.group(1), flags=re.I)
    local = re.sub(r"\s+underscore\s+", "_", local, flags=re.I)
    local = re.sub(r"\s+(?:dash|hyphen)\s+", "-", local, flags=re.I)
    return ("%s@%s" % (local, ".".join(g for g in m.group(2, 3, 4) if g))).lower()


def _is_num(s):
    return bool(re.fullmatch(r"\d+(?:[.,]\d+)*", s or ""))


def _suffix_chain(keys, i):
    """True if the 'dot' at keys[i] starts a chain of dots that ends in a tld or file extension."""
    while i + 1 < len(keys) and keys[i] == "dot":
        if keys[i + 1] in SUFFIX:
            return True
        i += 2
    return False


def _numbers(t, code):
    if alpha2digit is None:
        return t
    try:  # prose keeps single digits as words (library default); code converts everything
        return alpha2digit(t, "en", threshold=0) if code else alpha2digit(t, "en")
    except Exception:
        return t


# --------------------------------------------------------------- pipeline
def tokenize(words, code):
    keys = [re.sub(r'^["(]+|[.,;:!?")]+$', "", w.lower()) for w in words]
    n = len(words)
    toks, quotes = [], set()
    state = {"url": False}

    def prev_text():
        return toks[-1].text.lower() if toks else ""

    def hostish(i, L):
        nxt = keys[i + L] if i + L < n else ""
        p = toks[-1] if toks else None
        return (state["url"] or nxt in ("dot", "slash")
                or (p is not None and p.kind == "sym" and p.nb and p.na
                    and p.text in (".", "/", "@", "://", "_", "-")))

    def match(i, k):
        L = len(k)
        nxt = keys[i + L] if i + L < n else ""
        if state["url"] and k in URL_JOIN:
            return Tok(URL_JOIN[k], "sym", TIGHT, joiner=True)
        if k == ("<eou>",):
            txt = EOU_IN_CODE if code else EOU_IN_PROSE
            if not txt or not toks or toks[-1].eos or re.search(r"[.?!]$", toks[-1].text):
                return Tok("", "end")  # nothing to add: the model already ended the sentence
            return Tok(txt, "sym", LEFT, eos=txt in EOS)
        if k == ("dot",):
            if code or (_is_num(prev_text()) and _is_num(nxt)) or _suffix_chain(keys, i):
                return Tok(".", "sym", TIGHT)
            return None
        if k == ("colon",):
            host = prev_text() == "localhost" or re.fullmatch(r"\d+(\.\d+){3}", prev_text())
            return Tok(":", "sym", TIGHT if _is_num(nxt) and (_is_num(prev_text()) or host) else LEFT)
        if k == ("period",):
            if prev_text() in PERIOD_BLOCK or nxt == "of":
                return None
            return Tok(".", "sym", LEFT, eos=True)
        if k in TOGGLES:
            ch, code_only = TOGGLES[k]
            if code_only and not code:
                return None
            if ch in quotes:
                quotes.discard(ch)
                return Tok(ch, "sym", LEFT)
            quotes.add(ch)
            return Tok(ch, "sym", OPEN)
        if k in END:
            return Tok("", "end")
        if k in CASES:
            fn, single, code_only = CASES[k]
            if code_only and not code:
                return None
            return Tok("", "case", fn=fn, single=single)
        if k in SYMS:
            text, flags, code_only = SYMS[k]
            if code_only and not code:
                return None
            return Tok(text, "sym", flags, eos=text in EOS)
        if not code and k in VOCAB and not hostish(i, L):
            last = words[i + L - 1]
            return Tok(VOCAB[k] + last[len(last.rstrip(",.;:!?")):], "id")
        return None

    i = 0
    while i < n:
        tok, L = None, 1
        for L in range(min(MAXLEN, n - i), 0, -1):
            tok = match(i, tuple(keys[i:i + L]))
            if tok:
                break
        if tok is None:
            tok, L = Tok(words[i]), 1
        i += L
        toks.append(tok)
        if tok.joiner:
            pass                                          # still inside a url
        elif tok.kind == "sym" and tok.text in ("://", "@"):
            state["url"] = True
        elif tok.kind == "sym" and tok.text == "." and tok.nb and tok.na:
            state["url"] = not code                       # "github dot com ..." starts a url
        elif tok.kind in ("word", "id"):
            if state["url"]:
                state["url"] = i < n and keys[i] in URL_FIRST
            elif tok.text.lower() == "www" and i < n and keys[i] == "dot":
                state["url"] = True
        else:
            state["url"] = False
    return toks


def apply_cases(toks):
    out, i = [], 0
    while i < len(toks):
        t = toks[i]
        if t.kind == "case":
            j, words = i + 1, []
            while j < len(toks) and toks[j].kind == "word":
                words.append(toks[j].text)
                j += 1
                if t.single:
                    break
            if words:
                out.append(Tok(t.fn(words), "id"))
            i = j
            continue
        if t.kind != "end":
            out.append(t)
        i += 1
    return out


def _fix_word(w, cap):
    m = re.fullmatch(r"([A-Za-z][A-Za-z']*)([,.;:!?)]*)", w)
    if not m:
        return w
    core, tail = m.groups()
    if core.lower() in ("i", "i'm", "i'll", "i've", "i'd"):
        core = "I" + core[1:]
    if cap and core[0].islower():
        core = core[0].upper() + core[1:]
    return core + tail


def render(toks, code):
    out, prev, cap = [], None, not code
    for idx, t in enumerate(toks):
        text = t.text
        nxt = toks[idx + 1] if idx + 1 < len(toks) else None
        compound = nxt is not None and nxt.nb and nxt.na  # main.py, john@x.com: leave alone
        if t.kind == "word" and not code and not compound:
            text = _fix_word(text, cap)
        if prev is not None:
            glue = prev.na or t.nb
            if code and not glue and t.kind == "sym" and t.text in ("(", "["):
                glue = ((prev.kind in ("word", "id") and prev.text.lower() not in KEYWORDS)
                        or prev.text in (")", "]"))
            if not glue:
                out.append(" ")
        out.append(text)
        if t.eos or (t.kind == "word" and re.fullmatch(r"[A-Za-z']+[.?!]", t.text)):
            cap = not code
        elif t.kind in ("word", "id"):
            cap = False
        prev = t
    return "".join(out).strip()


def clean(raw, code=False):
    t = raw.replace("\u2019", "'")
    t = re.sub(r"\s*<EOU>\s*", " <EOU> ", t, flags=re.I)
    if code:  # models that punctuate (tdt_ctc, Nemotron): drop their punctuation and capitals
        t = re.sub(r"(?<=\w)[.,;:!?]+(?=\s|$)", "", t).lower()
    t = re.split(r"\bscratch that\b", t, flags=re.I)[-1]
    t = re.sub(r"\b(?:um+|uh+|uhm+|erm+)\b[,.]?\s*", "", t, flags=re.I)
    t = re.sub(r"\bspell((?:\s+[a-z0-9]\b){2,})", lambda m: "".join(m.group(1).split()), t, flags=re.I)
    t = re.sub(r"\bh t t p s\b", "https", t, flags=re.I)
    t = re.sub(r"\bh t t p\b", "http", t, flags=re.I)
    t = re.sub(r"\bw w w\b", "www", t, flags=re.I)
    t = _numbers(t, code)
    t = re.sub(r"(\d)\s+percent\b", r"\1%", t, flags=re.I)
    t = re.sub(r"(\d[\d,]*(?:\.\d+)?)\s+(?:dollars?|bucks)\b", r"$\1", t, flags=re.I)
    t = re.sub(r"(\d[\d,]*(?:\.\d+)?)\s+rupees?\b", "\u20b9\\1", t, flags=re.I)
    t = re.sub(r"(\d[\d,]*(?:\.\d+)?)\s+euros?\b", "\u20ac\\1", t, flags=re.I)
    t = re.sub(r"(\d)\s+([ap])\s+m\b", lambda m: "%s %sM" % (m.group(1), m.group(2).upper()), t, flags=re.I)
    t = re.sub(r"(\d)\s+degrees?\s+(celsius|fahrenheit)\b",
               lambda m: "%s\u00b0%s" % (m.group(1), m.group(2)[0].upper()), t, flags=re.I)
    t = EMAIL.sub(_email, t)
    return render(apply_cases(tokenize(t.split(), code)), code)


if __name__ == "__main__":
    print("Type what the ASR would output (lowercase, no punctuation). Ctrl+C to quit.")
    while True:
        try:
            line = input("\nraw   > ")
        except (EOFError, KeyboardInterrupt):
            break
        print("prose :", repr(clean(line)))
        print("code  :", repr(clean(line, code=True)))