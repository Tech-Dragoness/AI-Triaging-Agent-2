"""
corpus.py  –  Load and index the support corpus from data/
Builds an in-memory list of documents with their text, source company,
and product area (derived from folder path).
"""

import os
import re
from pathlib import Path
from typing import NamedTuple


class Document(NamedTuple):
    path: str
    company: str       # hackerrank | claude | visa
    product_area: str  # derived from sub-folder path
    title: str
    text: str


def _derive_product_area(rel_path: str, company: str) -> str:
    """Turn a relative path into a human-readable product area label."""
    parts = Path(rel_path).parts  # e.g. ('claude', 'claude', 'account-management', 'file.md')
    # drop the company root and the filename
    mid = parts[1:-1]
    if mid:
        # join with ' > ' and clean up slugs
        return " > ".join(p.replace("-", " ").replace("_", " ").title() for p in mid)
    return company.title()


def _extract_title(text: str, filename: str) -> str:
    """Pull title from frontmatter or first H1, fall back to filename."""
    m = re.search(r'^title:\s*["\']?(.+?)["\']?\s*$', text, re.MULTILINE)
    if m:
        return m.group(1).strip()
    m = re.search(r'^#\s+(.+)$', text, re.MULTILINE)
    if m:
        return m.group(1).strip()
    return Path(filename).stem.replace("-", " ").replace("_", " ").title()


def load_corpus(data_dir: str) -> list[Document]:
    """Walk data_dir and return a list of Document objects."""
    data_path = Path(data_dir)
    docs: list[Document] = []

    for md_file in sorted(data_path.rglob("*.md")):
        try:
            text = md_file.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue

        rel = md_file.relative_to(data_path)
        company_folder = rel.parts[0].lower()  # hackerrank / claude / visa

        # Map folder name to canonical company name
        company_map = {"hackerrank": "HackerRank", "claude": "Claude", "visa": "Visa"}
        company = company_map.get(company_folder, company_folder.title())

        product_area = _derive_product_area(str(rel), company)
        title = _extract_title(text, md_file.name)

        docs.append(Document(
            path=str(md_file),
            company=company,
            product_area=product_area,
            title=title,
            text=text,
        ))

    return docs


if __name__ == "__main__":
    docs = load_corpus("../data")
    print(f"Loaded {len(docs)} documents")
    # Show a sample from each company
    seen = set()
    for d in docs:
        if d.company not in seen:
            print(f"\n[{d.company}] {d.product_area}")
            print(f"  Title: {d.title}")
            print(f"  Chars: {len(d.text)}")
            seen.add(d.company)