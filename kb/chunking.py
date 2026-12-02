"""Part 2a — Chunking.

Two strategies so you can *measure* the difference in the benchmark:

  fixed    - sliding window of N characters (the naive baseline, provided)
  heading  - one chunk per markdown section, prefixed with a breadcrumb
             "Page title > H2 > H3" so a chunk still makes sense out of context (you write it)

Every chunk is a dict:
    {"id": "graph-nexus-features-pdf-export#3", "slug": ..., "title": ..., "section": ...,
     "breadcrumb": "PDF Export > Dependencies", "text": "PDF Export > Dependencies\n\nNone. ..."}
"""
from __future__ import annotations

import re

from .crawl import load_pages

_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*)$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def fixed_chunks(page: dict, size: int = 1200, overlap: int = 200) -> list[dict]:
    """Naive baseline: cut the page body every `size` characters with `overlap`."""
    body = page["markdown"]
    out, start, i = [], 0, 0
    while start < len(body):
        text = body[start:start + size]
        out.append(_chunk(page, i, page["title"], text))
        i += 1
        start += size - overlap
    return out


def heading_chunks(page: dict, max_chars: int = 2000) -> list[dict]:
    """One chunk per section, text prefixed with its breadcrumb.

    Rules:
      * A heading line (`## Foo`) starts a new section. Lines inside ``` code fences are
        never headings (code comments often start with '#').
      * The breadcrumb is the page title followed by the *current* H2/H3/... path, e.g.
        "Combos > Arrangements > Lens". The H1 is the page title, do not repeat it.
      * Skip sections whose body (without the breadcrumb) is empty.
      * If a section is longer than `max_chars`, split it on blank lines into pieces of at
        most ~max_chars, each piece keeping the same breadcrumb.
      * Chunk text = breadcrumb + "\\n\\n" + body. Use _chunk() to build the dict.
    """
    if max_chars < 1:
        raise ValueError("max_chars must be positive")

    chunks = []
    path = []
    paragraph = []
    paragraphs = []
    size = 0
    breadcrumb = page["title"]
    fence = ""

    def flush_chunk() -> None:
        nonlocal size
        if paragraphs:
            text = "\n\n".join([breadcrumb, *paragraphs])
            chunks.append(_chunk(page, len(chunks), breadcrumb, text))
            paragraphs.clear()
            size = 0

    def flush_paragraph() -> None:
        nonlocal size
        if not paragraph:
            return
        text = "\n".join(paragraph)
        paragraph.clear()
        if paragraphs and len(breadcrumb) + size + len(text) + 2 > max_chars:
            flush_chunk()
        paragraphs.append(text)
        size += len(text) + 2

    for line in page["markdown"].splitlines():
        marker = _FENCE.match(line)
        if fence:
            paragraph.append(line)
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
        elif marker:
            fence = marker[1]
            paragraph.append(line)
        elif heading := _HEADING.match(line):
            flush_paragraph()
            flush_chunk()
            level = len(heading[1])
            while path and path[-1][0] >= level:
                path.pop()
            title = re.sub(r"[ \t]+#+$", "", heading[2].strip())
            if level > 1 and title:
                path.append((level, title))
            breadcrumb = " > ".join([page["title"], *(title for _, title in path)])
        elif line.strip():
            paragraph.append(line)
        else:
            flush_paragraph()

    flush_paragraph()
    flush_chunk()
    return chunks


def _chunk(page: dict, i: int, breadcrumb: str, text: str) -> dict:
    return {"id": f"{page['slug']}#{i}", "slug": page["slug"], "title": page["title"],
            "section": page.get("section", ""), "breadcrumb": breadcrumb, "text": text}


def build_chunks(strategy: str = "heading", pages: list[dict] | None = None) -> list[dict]:
    pages = pages if pages is not None else load_pages()
    fn = heading_chunks if strategy == "heading" else fixed_chunks
    return [c for p in pages for c in fn(p)]


if __name__ == "__main__":
    for strategy in ("fixed", "heading"):
        chunks = build_chunks(strategy)
        sizes = sorted(len(c["text"]) for c in chunks)
        print(f"{strategy:8s} {len(chunks):5d} chunks, median {sizes[len(sizes) // 2]} chars, max {sizes[-1]}")
    sample = [c for c in build_chunks("heading") if c["slug"].endswith("pdf-export")][:3]
    for c in sample:
        print("\n---", c["id"], "|", c["breadcrumb"], "\n", c["text"][:300])
