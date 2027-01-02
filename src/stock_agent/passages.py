"""Finds the passages of a long filing that match a search."""

import math
import re
import textwrap
import warnings

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

BLOCKS = ["p", "div", "tr", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "table"]
LINE_END = "\u2029"  # Unlike a newline, this does not occur in the source by accident.
STOP_WORDS = set(
    "a an and are as at be by company do does for from has have how in is it its of on or "
    "that the their this to was were what which who why will with annual fiscal year".split()
)


def html_to_text(html: str) -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(html, "lxml")
    # ix:header holds machine-readable data that a browser does not show.
    for tag in soup(["script", "style", "ix:header"]):
        tag.decompose()
    for tag in soup(BLOCKS):
        # Keep each table row on one line, so that its figures stay beside its label.
        inside = tag.find_parent(["td", "th", "table"])
        tag.append(" " if inside and inside.name != "table" else LINE_END)
    for tag in soup(["td", "th"]):
        tag.append(" ")
    lines = (re.sub(r"\s+", " ", line).strip() for line in soup.get_text().split(LINE_END))
    return "\n".join(line for line in lines if line)


def split(text: str, size: int = 1200) -> list[str]:
    """Group lines into chunks of about `size` characters, breaking up very long lines."""
    chunks, current = [], ""
    for line in text.split("\n"):
        for piece in textwrap.wrap(line, size):
            if current and len(current) + len(piece) > size:
                chunks.append(current)
                current = ""
            current += ("\n" if current else "") + piece
    return chunks + ([current] if current else [])


def _words(text: str) -> list[str]:
    # Dropping a final "s" lets "risk" match "risks".
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words if w not in STOP_WORDS]


def search(text: str, query: str, limit: int = 3) -> list[str]:
    """The best-matching chunks by BM25, in the order they appear in the filing."""
    chunks = split(text)
    counts = [_words(chunk) for chunk in chunks]
    if not chunks:
        return []
    average = sum(map(len, counts)) / len(counts) or 1
    scores = [0.0] * len(chunks)
    for word in set(_words(query)):
        containing = sum(word in words for words in counts)
        if not containing:
            continue
        weight = math.log(1 + (len(chunks) - containing + 0.5) / (containing + 0.5))
        for i, words in enumerate(counts):
            n = words.count(word)
            scores[i] += weight * n * 2.2 / (n + 1.2 * (0.25 + 0.75 * len(words) / average))
    best = sorted(range(len(chunks)), key=lambda i: -scores[i])[:limit]
    return [chunks[i] for i in sorted(best) if scores[i] > 0]
