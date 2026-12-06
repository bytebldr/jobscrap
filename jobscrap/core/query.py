"""Boolean & Smart Query Parser with Synonym Expansion and SQLite FTS5 Compilation."""

from dataclasses import dataclass, field
import re
from typing import List, Optional, Tuple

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
    """Match a term or any of its synonyms against lowercased text."""
    for variant in expand_synonyms(term):
        if variant in text_l:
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
            if end == -1:
                phrase = raw[i + 1 :].strip()
                i = n
            else:
                phrase = raw[i + 1 : end].strip()
                i = end + 1
            if phrase:
                tokens.append(("PHRASE", phrase))
        elif ch == "-" and i + 1 < n and not raw[i + 1].isspace():
            if raw[i + 1] == '"':
                end = raw.find('"', i + 2)
                if end == -1:
                    phrase = raw[i + 2 :].strip()
                    i = n
                else:
                    phrase = raw[i + 2 : end].strip()
                    i = end + 1
                if phrase:
                    tokens.append(("NEG", phrase))
            else:
                j = i + 1
                while j < n and not raw[j].isspace() and raw[j] not in "(),/|;":
                    j += 1
                word = raw[i + 1 : j].strip()
                if word:
                    tokens.append(("NEG", word))
                i = j
        else:
            j = i
            while j < n and not raw[j].isspace() and raw[j] not in '(),/|;"':
                j += 1
            word = raw[i:j].strip()
            upper = word.upper()
            if upper in ("AND", "OR", "NOT"):
                tokens.append(("OP", upper))
            elif word:
                tokens.append(("WORD", word))
            i = j
    return tokens


@dataclass
class ParsedQuery:
    """Structured Boolean query representation supporting in-memory match and FTS5 compilation."""

    raw: str = ""
    include_groups: List[List[str]] = field(default_factory=list)
    exclude_terms: List[str] = field(default_factory=list)

    def is_empty(self) -> bool:
        return not self.include_groups and not self.exclude_terms

    def matches(self, text_l: str, title_l: Optional[str] = None) -> bool:
        """Evaluate CNF include_groups and exclude_terms against lowercased text."""
        excl_target = title_l if title_l is not None else text_l
        for ex in self.exclude_terms:
            if ex.lower() in excl_target:
                return False
        for group in self.include_groups:
            if not any(term_matches_text(term, text_l) for term in group):
                return False
        return True

    def to_fts5(self) -> Optional[str]:
        """Compile include_groups into a safe SQLite FTS5 MATCH expression."""
        if not self.include_groups:
            return None
        group_exprs: List[str] = []
        for group in self.include_groups:
            or_parts: List[str] = []
            for term in group:
                for variant in expand_synonyms(term):
                    stems = keyword_stems(variant)
                    if not stems:
                        continue
                    if len(stems) == 1:
                        or_parts.append(f'"{stems[0]}"*')
                    else:
                        toks = " ".join(f'"{s}"*' for s in stems)
                        or_parts.append(f"({toks})")
            if or_parts:
                deduped = list(dict.fromkeys(or_parts))
                group_exprs.append("(" + " OR ".join(deduped) + ")")
        if not group_exprs:
            return None
        return " AND ".join(group_exprs)


def parse_query(raw: Optional[str]) -> ParsedQuery:
    """
    Parse boolean & smart job search queries:
      - 'backend (python OR go) -intern'
      - '"tech support" / "it support"'
      - 'react, typescript NOT senior'
    """
    if not raw or not raw.strip():
        return ParsedQuery(raw="")

    # Strip UI parentheticals like '(Voice / Non-Voice / Chat)' only when not boolean OR inside
    cleaned = raw.strip()
    tokens = _tokenize_boolean(cleaned)
    if not tokens:
        return ParsedQuery(raw=cleaned)

    include_groups: List[List[str]] = []
    exclude_terms: List[str] = []

    # Parse into OR-groups joined by implicit/explicit AND, respecting (...) as single OR/phrase groups
    current_group: List[str] = []
    pending_or = False
    pending_not = False
    in_parens = False
    paren_buf: List[str] = []

    def _flush_group():
        nonlocal current_group
        if current_group:
            include_groups.append(current_group)
            current_group = []

    for kind, val in tokens:
        if kind == "NEG":
            exclude_terms.append(val.lower())
            continue
        if kind == "OP":
            if val == "NOT":
                pending_not = True
            elif val == "OR":
                pending_or = True
            elif val == "AND":
                if not in_parens:
                    _flush_group()
                pending_or = False
            continue
        if kind == "LPAREN":
            if not in_parens:
                _flush_group()
                in_parens = True
                paren_buf = []
            continue
        if kind == "RPAREN":
            if in_parens:
                if paren_buf:
                    include_groups.append(paren_buf)
                paren_buf = []
                in_parens = False
                pending_or = False
            continue

        # WORD or PHRASE
        if pending_not:
            exclude_terms.append(val.lower())
            pending_not = False
            continue

        if in_parens:
            if pending_or or not paren_buf:
                paren_buf.append(val)
            else:
                paren_buf[-1] = f"{paren_buf[-1]} {val}"
            pending_or = False
        else:
            if pending_or and current_group:
                current_group.append(val)
                pending_or = False
            elif pending_or and include_groups:
                include_groups[-1].append(val)
                pending_or = False
            else:
                # Adjacent words without OR form a multi-word phrase unless user wrote explicit AND
                if current_group:
                    current_group[-1] = f"{current_group[-1]} {val}"
                else:
                    current_group.append(val)

    if paren_buf:
        include_groups.append(paren_buf)
    _flush_group()

    return ParsedQuery(raw=cleaned, include_groups=include_groups, exclude_terms=exclude_terms)
