"""M02: deterministic literal token rules, no network/semantic search/ingestion."""

import unicodedata

NORMALIZER_VERSION = "unicode_nfkc_casefold_v1"
TOKENIZER_VERSION = "unicode_word_tokens_v1"


def canonical_term(value: str) -> str:
    folded = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(unicodedata.normalize("NFKC", folded).split())


def tokens(value: str) -> list[str]:
    result, current = [], []
    for character in canonical_term(value):
        category = unicodedata.category(character)
        if category[0] in {"L", "N", "M"} or category == "Pc":
            current.append(character)
        elif current:
            result.append("".join(current))
            current = []
    if current:
        result.append("".join(current))
    return result


def matches(value: str, tokenized_terms: list[list[str]], mode: str, *, confirmed: bool = False) -> bool:
    """Pure matcher for tests/future ingestion. A manual rule never assigns automatically."""
    if mode == "confirmed_assignment":
        return confirmed
    if mode != "literal_tokens":
        raise ValueError("Mode pencocokan tidak didukung.")
    content = tokens(value)
    return any(
        term and any(content[i : i + len(term)] == term for i in range(len(content) - len(term) + 1))
        for term in tokenized_terms
    )
