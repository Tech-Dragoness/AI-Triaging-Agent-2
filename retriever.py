"""
retriever.py  –  Keyword-based retrieval over the support corpus.

Uses TF-IDF (via sklearn) to find the most relevant documents for a query.
Falls back to simple token overlap if sklearn is unavailable.
No network calls required.
"""

import re
import math
from collections import Counter
from corpus import Document


def _tokenize(text: str) -> list[str]:
    """Lowercase, strip punctuation, split on whitespace."""
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return [t for t in text.split() if len(t) > 2]


def _build_idf(docs: list[Document]) -> dict[str, float]:
    """Compute inverse document frequency for all terms."""
    N = len(docs)
    df: Counter = Counter()
    for doc in docs:
        tokens = set(_tokenize(doc.title + " " + doc.text))
        df.update(tokens)
    return {term: math.log((N + 1) / (count + 1)) + 1 for term, count in df.items()}


class Retriever:
    def __init__(self, docs: list[Document]):
        self.docs = docs
        self._idf = _build_idf(docs)
        # Pre-compute TF-IDF vectors (term → weighted count) per document
        self._doc_vectors: list[dict[str, float]] = []
        for doc in docs:
            tokens = _tokenize(doc.title * 3 + " " + doc.text)  # weight title
            tf = Counter(tokens)
            total = max(len(tokens), 1)
            vec = {t: (count / total) * self._idf.get(t, 1.0) for t, count in tf.items()}
            self._doc_vectors.append(vec)

    def _score(self, query_vec: dict[str, float], doc_vec: dict[str, float]) -> float:
        """Cosine similarity between two TF-IDF vectors."""
        dot = sum(query_vec.get(t, 0) * w for t, w in doc_vec.items())
        norm_q = math.sqrt(sum(v ** 2 for v in query_vec.values())) or 1
        norm_d = math.sqrt(sum(v ** 2 for v in doc_vec.values())) or 1
        return dot / (norm_q * norm_d)

    def retrieve(
        self,
        query: str,
        company_hint: str | None = None,
        top_k: int = 5,
    ) -> list[tuple[Document, float]]:
        """
        Return the top_k most relevant documents for the query.
        If company_hint is provided, boost documents from that company.
        """
        tokens = _tokenize(query)
        tf = Counter(tokens)
        total = max(len(tokens), 1)
        query_vec = {t: (count / total) * self._idf.get(t, 1.0) for t, count in tf.items()}

        scored: list[tuple[float, int]] = []
        for idx, doc_vec in enumerate(self._doc_vectors):
            score = self._score(query_vec, doc_vec)

            # Company boost: if company matches hint, multiply score
            if company_hint and self.docs[idx].company.lower() == company_hint.lower():
                score *= 2.5

            scored.append((score, idx))

        scored.sort(reverse=True)
        results = []
        for score, idx in scored[:top_k]:
            results.append((self.docs[idx], round(score, 4)))
        return results


if __name__ == "__main__":
    from corpus import load_corpus
    docs = load_corpus("../data")
    ret = Retriever(docs)

    tests = [
        ("I can't log into my HackerRank account", "HackerRank"),
        ("how do I cancel my Claude Pro subscription", "Claude"),
        ("visa card fraud suspicious transaction", "Visa"),
    ]
    for q, company in tests:
        print(f"\nQuery: {q!r} (company={company})")
        for doc, score in ret.retrieve(q, company_hint=company, top_k=3):
            print(f"  [{score:.3f}] [{doc.company}] {doc.product_area} | {doc.title}")