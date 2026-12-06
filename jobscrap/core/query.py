"""Boolean & Smart Query Parser (Recursive-Descent AST) with Synonym Expansion and FTS5 Compilation."""

from dataclasses import dataclass, field
import re
from typing import List, Optional, Tuple, Union

_SYNONYMS = {
    "k8s": ("kubernetes", "k8s"),
    "kubernetes": ("kubernetes", "k8s"),
    "ml": ("machine learning", "ml"),
    "machine learning": ("machine learning", "ml"),
    "ai": ("artificial intelligence", "ai"),
    "js": ("javascript", "js"),
    "javascript": ("javascript", "js"),
    "ts": ("typescript", "ts"),
    "typescript": ("typescript", "ts"),
    "py": ("python", "py"),
    "golang": ("golang", "go"),
    "swe": ("software engineer", "swe"),
    "sre": ("site reliability", "sre"),
    "qa": ("quality assurance", "sdet", "qa"),
    "sdet": ("sdet", "qa", "test automation"),
    "devops": ("devops", "sre", "platform engineer"),
    "enginer": ("engineer",),
}

_ROLE_FILLERS = frozenset({"specialist", "executive", "associate", "representative"})


def expand_synonyms(term: str) -> List[str]:
    """Expand a single term with known tech synonyms while preserving the original."""
    t = term.strip().lower()
    if not t:
        return []
    syns = list(_SYNONYMS.get(t, ()))
    if t not in syns:
        syns.insert(0, t)
    return syns


def keyword_stems(phrase: str) -> List[str]:
    """Extract normalized lowercase stems for multi-word or slightly misspelled role queries."""
    tokens = re.findall(r"[a-z0-9]+", phrase.lower())
    if len(tokens) > 2:
        core = [t for t in tokens if t not in _ROLE_FILLERS]
        if core:
            tokens = core
    return [tok[:5] if len(tok) >= 6 else tok for tok in tokens]


def term_matches_text(term: str, text_l: str) -> bool:
    """Match a term or any of its synonyms against lowercased text with word boundaries."""
    for variant in expand_synonyms(term):
        if re.search(rf"(?<!\w){re.escape(variant)}(?!\w)", text_l):
            return True
        stems = keyword_stems(variant)
        if stems and all(re.search(rf"\b{re.escape(stem)}", text_l) for stem in stems):
            return True
    return False


def _tokenize_boolean(raw: str) -> List[Tuple[str, str]]:
    """Tokenize query into ('PHRASE'|'OP'|'LPAREN'|'RPAREN'|'NEG'|'WORD', value)."""
    tokens: List[Tuple[str, str]] = []
    i = 0
    n = len(raw)
    stop_chars = '(),/|;&"'
    while i < n:
        ch = raw[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "(":
            tokens.append(("LPAREN", "("))
            i += 1
        elif ch == ")":
            tokens.append(("RPAREN", ")"))
            i += 1
        elif ch in (",", "/", "|", ";"):
            tokens.append(("OP", "OR"))
            i += 1
        elif ch == "&":
            tokens.append(("OP", "AND"))
            i += 1
        elif ch == '"':
            end = raw.find('"', i + 1)
            phrase = raw[i + 1 : end if end != -1 else n].strip()
            i = n if end == -1 else end + 1
            if phrase:
                tokens.append(("PHRASE", phrase))
        elif ch == "-" and i + 1 < n and not raw[i + 1].isspace():
            if raw[i + 1] == '"':
                end = raw.find('"', i + 2)
                phrase = raw[i + 2 : end if end != -1 else n].strip()
                i = n if end == -1 else end + 1
                if phrase:
                    tokens.append(("NEG", phrase))
            else:
                j = i + 1
                while j < n and not raw[j].isspace() and raw[j] not in stop_chars:
                    j += 1
                word = raw[i + 1 : j].strip()
                if word:
                    tokens.append(("NEG", word))
                i = j
        else:
            j = i
            while j < n and not raw[j].isspace() and raw[j] not in stop_chars:
                j += 1
            word = raw[i:j].strip()
            if word in ("AND", "OR", "NOT"):
                tokens.append(("OP", word))
            elif word:
                tokens.append(("WORD", word))
            i = j
    return tokens


@dataclass
class TermNode:
    term: str
    exact: bool = False


@dataclass
class NotNode:
    child: "ASTNode"


@dataclass
class AndNode:
    children: List["ASTNode"] = field(default_factory=list)


@dataclass
class OrNode:
    children: List["ASTNode"] = field(default_factory=list)


ASTNode = Union[TermNode, NotNode, AndNode, OrNode]


def _eval_ast(node: ASTNode, text_l: str, excl_target: str) -> bool:
    if isinstance(node, TermNode):
        if node.exact:
            return bool(re.search(rf"(?<!\w){re.escape(node.term.lower())}(?!\w)", text_l))
        return term_matches_text(node.term, text_l)
    if isinstance(node, NotNode):
        if isinstance(node.child, TermNode):
            return not term_matches_text(node.child.term, excl_target)
        return not _eval_ast(node.child, excl_target, excl_target)
    if isinstance(node, AndNode):
        return all(_eval_ast(c, text_l, excl_target) for c in node.children)
    if isinstance(node, OrNode):
        return any(_eval_ast(c, text_l, excl_target) for c in node.children)
    return True


def _collect_negatives(node: Optional[ASTNode], out: List[str]) -> None:
    if node is None:
        return
    if isinstance(node, NotNode):
        if isinstance(node.child, TermNode):
            out.append(node.child.term.lower())
        elif isinstance(node.child, (OrNode, AndNode)):
            for c in node.child.children:
                if isinstance(c, TermNode):
                    out.append(c.term.lower())
    elif isinstance(node, (AndNode, OrNode)):
        for c in node.children:
            _collect_negatives(c, out)


def _ast_to_fts5(node: Optional[ASTNode]) -> Optional[str]:
    if node is None:
        return None
    if isinstance(node, NotNode):
        return None
    if isinstance(node, TermNode):
        if node.exact:
            clean = " ".join(re.findall(r"[a-zA-Z0-9]+", node.term))
            return f'"{clean}"' if clean else None
        or_parts: List[str] = []
        for variant in expand_synonyms(node.term):
            stems = keyword_stems(variant)
            if not stems:
                continue
            if len(stems) == 1:
                or_parts.append(f'"{stems[0]}"*')
            else:
                or_parts.append("(" + " ".join(f'"{s}"*' for s in stems) + ")")
        if not or_parts:
            return None
        deduped = list(dict.fromkeys(or_parts))
        return deduped[0] if len(deduped) == 1 else "(" + " OR ".join(deduped) + ")"
    if isinstance(node, AndNode):
        parts = [p for p in (_ast_to_fts5(c) for c in node.children) if p]
        if not parts:
            return None
        return parts[0] if len(parts) == 1 else " AND ".join(f"({p})" for p in parts)
    if isinstance(node, OrNode):
        parts = [p for p in (_ast_to_fts5(c) for c in node.children) if p]
        if not parts:
            return None
        return parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")"
    return None


@dataclass
class ParsedQuery:
    """Structured Boolean query AST supporting in-memory match and FTS5 compilation."""

    raw: str = ""
    ast: Optional[ASTNode] = None
    exclude_terms: List[str] = field(default_factory=list)

    def is_empty(self) -> bool:
        return self.ast is None and not self.exclude_terms

    def matches(self, text_l: str, title_l: Optional[str] = None) -> bool:
        excl_target = title_l if title_l is not None else text_l
        for ex in self.exclude_terms:
            if re.search(rf"(?<!\w){re.escape(ex.lower())}(?!\w)", excl_target):
                return False
        if self.ast is None:
            return True
        return _eval_ast(self.ast, text_l, excl_target)

    def to_fts5(self) -> Optional[str]:
        return _ast_to_fts5(self.ast)


class _Parser:
    def __init__(self, tokens: List[Tuple[str, str]]):
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> Optional[Tuple[str, str]]:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def consume(self) -> Tuple[str, str]:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse_or(self) -> Optional[ASTNode]:
        left = self.parse_and()
        children = [left] if left is not None else []
        while (tok := self.peek()) and tok == ("OP", "OR"):
            self.consume()
            right = self.parse_and()
            if right is not None:
                children.append(right)
        if not children:
            return None
        return children[0] if len(children) == 1 else OrNode(children)

    def parse_and(self) -> Optional[ASTNode]:
        children: List[ASTNode] = []
        while (tok := self.peek()) is not None:
            if tok == ("RPAREN", ")") or tok == ("OP", "OR"):
                break
            if tok == ("OP", "AND"):
                self.consume()
                continue
            node = self.parse_not()
            if node is not None:
                children.append(node)
        if not children:
            return None
        return children[0] if len(children) == 1 else AndNode(children)

    def parse_not(self) -> Optional[ASTNode]:
        tok = self.peek()
        if tok == ("OP", "NOT"):
            self.consume()
            child = self.parse_not()
            return NotNode(child) if child is not None else None
        if tok and tok[0] == "NEG":
            self.consume()
            return NotNode(TermNode(tok[1]))
        return self.parse_atom()

    def parse_atom(self) -> Optional[ASTNode]:
        tok = self.peek()
        if tok is None:
            return None
        if tok == ("LPAREN", "("):
            self.consume()
            inner = self.parse_or()
            if self.peek() == ("RPAREN", ")"):
                self.consume()
            return inner
        if tok[0] == "PHRASE":
            self.consume()
            return TermNode(tok[1], exact=True)
        if tok[0] == "WORD":
            words = [self.consume()[1]]
            while (nxt := self.peek()) and nxt[0] == "WORD":
                words.append(self.consume()[1])
            return TermNode(" ".join(words))
        self.consume()
        return None


def parse_query(raw: Optional[str]) -> ParsedQuery:
    """
    Parse boolean & smart job search queries:
      - 'backend (python OR go) -intern'
      - 'python OR (go AND rust)'
      - 'NOT (intern OR junior)'
    """
    if not raw or not raw.strip():
        return ParsedQuery(raw="")
    cleaned = raw.strip()
    tokens = _tokenize_boolean(cleaned)
    if not tokens:
        return ParsedQuery(raw=cleaned)
    ast = _Parser(tokens).parse_or()
    excludes: List[str] = []
    _collect_negatives(ast, excludes)
    return ParsedQuery(raw=cleaned, ast=ast, exclude_terms=list(dict.fromkeys(excludes)))
