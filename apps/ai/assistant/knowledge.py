"""
Company documents the assistant can search (optional: feature `assistant.knowledge`).

Plain Python, no extra packages and no embedding model: a document is cut into chunks of a few paragraphs, the words of each
chunk are counted once when it is added, and a question is ranked against the company's chunks with BM25 (the standard
keyword ranking). It is the same on SQLite and PostgreSQL, works for Bangla and English, and is fast for the size a company
policy folder has (thousands of chunks). A semantic (embedding) ranking can replace `search` later without touching the rest.
"""
import math
import re
from collections import Counter

from django.conf import settings
from django.db import transaction

from .models import KnowledgeChunk, KnowledgeDocument

CHUNK_CHARS = 800
MAX_TEXT = 200_000
RESULTS = 5
K1, B = 1.5, 0.75
# words are what is between spaces and punctuation (so Bangla words are not cut at their vowel signs)
_SPLIT = re.compile(r"[\s.,;:!?()\[\]{}\"'“”‘’|/\\\-–—।•*#<>=+]+")


def tokenize(text: str) -> list[str]:
    return [w for w in _SPLIT.split(text.lower()) if w]


def chunk(text: str, size: int = CHUNK_CHARS) -> list[str]:
    """Paragraphs grouped up to about `size` characters; a paragraph longer than that is cut at sentence ends."""
    pieces = []
    for paragraph in re.split(r'\n\s*\n', text.strip()):
        paragraph = paragraph.strip()
        while len(paragraph) > size * 1.5:
            cut = max(paragraph.rfind('. ', 0, size), paragraph.rfind('।', 0, size), paragraph.rfind('\n', 0, size))
            cut = cut + 1 if cut > size // 3 else size
            pieces.append(paragraph[:cut].strip())
            paragraph = paragraph[cut:].strip()
        if paragraph:
            pieces.append(paragraph)
    chunks, current = [], ''
    for piece in pieces:
        if current and len(current) + len(piece) > size:
            chunks.append(current)
            current = ''
        current = f"{current}\n\n{piece}".strip()
    if current:
        chunks.append(current)
    return chunks


@transaction.atomic
def add_document(title: str, text: str, user=None) -> KnowledgeDocument:
    """Adds (or replaces, by title) a document of the current company. Raises ValueError for what cannot be accepted."""
    title, text = title.strip(), text.strip()
    if not title or not text:
        raise ValueError('A document needs a title and some text.')
    if len(text) > MAX_TEXT:
        raise ValueError(f'A document may have at most {MAX_TEXT:,} characters.')
    existing = KnowledgeDocument.objects.filter(title=title).first()
    if existing is None and KnowledgeDocument.objects.count() >= settings.ASSISTANT_KNOWLEDGE_MAX_DOCUMENTS:
        raise ValueError(f'At most {settings.ASSISTANT_KNOWLEDGE_MAX_DOCUMENTS} documents: remove one first.')
    if existing:
        existing.chunks.all().delete()
        existing.text = text
        existing.save()
        document = existing
    else:
        document = KnowledgeDocument.objects.create(title=title, text=text, created_by=user)
    for position, piece in enumerate(chunk(text)):
        words = tokenize(piece)
        KnowledgeChunk.objects.create(document=document, position=position, text=piece, terms=dict(Counter(words)),
                                      length=len(words))
    return document


def search(query: str, limit: int = RESULTS) -> list[dict]:
    """The best-matching chunks of this company's documents: [{source, text, score}], best first (BM25)."""
    terms = set(tokenize(query))
    if not terms:
        return []
    rows = list(KnowledgeChunk.objects.values_list('id', 'document__title', 'text', 'terms', 'length'))
    if not rows:
        return []
    n = len(rows)
    average = (sum(r[4] for r in rows) / n) or 1
    frequency = {t: sum(1 for r in rows if t in r[3]) for t in terms}          # chunks that contain each word
    scored = []
    for _id, title, text, counts, length in rows:
        score = 0.0
        for t in terms:
            tf = counts.get(t, 0)
            if tf:
                idf = math.log(1 + (n - frequency[t] + 0.5) / (frequency[t] + 0.5))
                score += idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / average))
        if score > 0:
            scored.append((score, title, text))
    scored.sort(key=lambda r: -r[0])
    return [{'source': title, 'text': text, 'score': round(score, 3)} for score, title, text in scored[:limit]]
