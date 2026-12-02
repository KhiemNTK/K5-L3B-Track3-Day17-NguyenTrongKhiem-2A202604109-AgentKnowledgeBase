"""Part 5 — Build a knowledge graph in three layers.

  (a) deterministic  free, exact, from crawl metadata (no LLM):
        Page -IN_SECTION-> Section        Page -NEXT-> Page        Page -LINKS_TO-> Page
        Page -MENTIONS-> Symbol           Symbol -MEMBER_OF-> Object (Chart.load -> Chart)
  (b) llm            ontology-constrained triple extraction, one call per page (strong model):
        only ENTITY_TYPES and RELATIONS below are accepted; every triple must carry an evidence
        quote that really occurs in the page (cheap anti-hallucination check)
  (c) derived        computed from (a)+(b): Entity -MENTIONED_IN-> Page, Page -RELATED-> Page
  (stretch) similar  Entity -SIMILAR_TO-> Entity of the same type that co-occur on the same pages

    python -m kb.graph_build --no-llm      # layer (a) only, instant
    python -m kb.graph_build               # all layers (~110 strong calls, cached)

Outputs: out/graph.json (node-link), out/graph.graphml (Gephi/yEd), out/triples.jsonl.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from itertools import combinations

import networkx as nx

from . import config, llm
from .crawl import load_pages

ENTITY_TYPES = ["Feature", "Method", "Option", "Event", "Library", "Mode", "Component", "Value"]
RELATIONS = {
    "REQUIRES": "X needs Y to work (dependency, prerequisite, call order)",
    "CONFIGURED_BY": "X is controlled or enabled by option/method Y",
    "DEFAULT_IS": "the default value or behaviour of X is Y",
    "ALTERNATIVE_TO": "Y can be used instead of X",
    "REPLACED_BY": "X was removed or deprecated and Y replaces it",
    "INCOMPATIBLE_WITH": "X does not work together with Y, or is ignored while Y is active",
    "IGNORES": "X does not take Y into account",
    "PART_OF": "X is a sub-feature or component of Y",
}
TRIPLE_FILE = config.OUT / "triples.jsonl"

EXTRACT_SYSTEM = f"""You extract a knowledge graph from one page of the Graph Nexus JavaScript SDK docs.
Allowed entity types: {", ".join(ENTITY_TYPES)}.
Allowed relations (use ONLY these):
{chr(10).join(f"- {r}: {d}" for r, d in RELATIONS.items())}
Reply with a JSON array and nothing else. Each item:
{{"head": "...", "head_type": "...", "relation": "...", "tail": "...", "tail_type": "...",
  "evidence": "<verbatim quote from the page, at most 25 words>"}}
Rules: at most 12 triples, most important first. Use canonical names: API calls as written in the
docs without parentheses (chart.layout, GraphNexus.mode), options by name (selfLinks), features by
their page name (map mode, 3D view, PDF export). Skip anything not stated on the page."""


# -------------------------------------------------------------------- helpers
def canon(name: str) -> str:
    """Normalise an entity name to a node id: 'Chart.layout()' -> 'chart.layout'."""
    name = re.sub(r"[`'\"]", "", name).strip()
    name = re.sub(r"\(.*?\)$", "", name).strip()
    return re.sub(r"\s+", " ", name).lower()


def evidence_ok(evidence: str, page_text: str, min_overlap: float = 0.7) -> bool:
    """True if the quote really comes from the page: exact substring (whitespace/case-insensitive)
    or at least `min_overlap` of its words appear in the page."""
    norm = lambda s: re.sub(r"\s+", " ", s.lower()).strip()
    ev, page = norm(evidence), norm(page_text)
    if len(ev) < 8:
        return False
    if ev in page:
        return True
    words = re.findall(r"[a-z0-9.]+", ev)
    page_words = set(re.findall(r"[a-z0-9.]+", page))
    return bool(words) and sum(w in page_words for w in words) / len(words) >= min_overlap


# ------------------------------------------------------------------ (a) layer
def deterministic_layer(g: nx.MultiDiGraph, pages: list[dict]) -> None:
    """Add Page, Section, Symbol and Object nodes and the five deterministic edge types.

    Node ids: "page:<slug>", "section:<name>", "sym:<Chart.load>", "obj:<Chart>".
    Node attributes: type (Page/Section/Symbol/Object), label; pages also get title and section.
    Edge attributes: relation, layer="deterministic", source=<page slug or "api">.
    Only add NEXT / LINKS_TO edges to pages that exist in `pages`.
    """
    slugs = {page["slug"] for page in pages}
    for page in pages:
        slug, title, section = page["slug"], page["title"], page["section"]
        page_id, section_id = f"page:{slug}", f"section:{section}"
        g.add_node(page_id, type="Page", label=title, title=title, section=section, layer="deterministic")
        g.add_node(section_id, type="Section", label=section, layer="deterministic")
        _add_edge(g, page_id, section_id, "IN_SECTION", "deterministic", slug)

        next_slug = page.get("next")
        if next_slug in slugs:
            _add_edge(g, page_id, f"page:{next_slug}", "NEXT", "deterministic", slug)
        for target in page.get("links", []):
            if target in slugs:
                _add_edge(g, page_id, f"page:{target}", "LINKS_TO", "deterministic", slug)

        for symbol in page.get("symbols", []):
            symbol_id = f"sym:{symbol}"
            g.add_node(symbol_id, type="Symbol", label=symbol, layer="deterministic")
            _add_edge(g, page_id, symbol_id, "MENTIONS", "deterministic", slug)
            owner, dot, _ = symbol.partition(".")
            if owner and dot:
                owner_id = f"obj:{owner}"
                g.add_node(owner_id, type="Object", label=owner, layer="deterministic")
                _add_edge(g, symbol_id, owner_id, "MEMBER_OF", "deterministic", "api")


def _add_edge(g, u: str, v: str, relation: str, layer: str, source: str, **attrs) -> None:
    g.add_edge(u, v, key=relation, relation=relation, layer=layer, source=source, **attrs)


# ------------------------------------------------------------------ (b) layer
def extract_triples(page: dict) -> list[dict]:
    """Return ontology-valid, source-checked triples from one page."""
    triples, _ = _extract_triples(page)
    return triples


def _extract_triples(page: dict) -> tuple[list[dict], Counter]:
    markdown = page["markdown"]
    prompt = f"Title: {page['title']}\nSlug: {page['slug']}\n\nPage content:\n{markdown}"
    raw = llm.chat(prompt, system=EXTRACT_SYSTEM, tier="strong", max_tokens=2000)
    data = llm.parse_json(raw)
    counts = Counter()
    triples = []
    if not isinstance(data, list):
        counts["invalid_responses"] += 1
        return triples, counts

    counts["candidates"] += len(data)
    keys = ("head", "head_type", "relation", "tail", "tail_type")
    for item in data:
        if not isinstance(item, dict) or not all(isinstance(item.get(key), str) for key in keys):
            counts["rejected_ontology"] += 1
            continue
        triple = {key: item[key].strip() for key in keys}
        if (triple["relation"] not in RELATIONS or triple["head_type"] not in ENTITY_TYPES
                or triple["tail_type"] not in ENTITY_TYPES
                or not canon(triple["head"]) or not canon(triple["tail"])):
            counts["rejected_ontology"] += 1
            continue
        evidence = item.get("evidence")
        if not isinstance(evidence, str) or not evidence_ok(evidence, markdown):
            counts["rejected_evidence"] += 1
            continue
        triple.update(source=page["slug"], evidence=evidence.strip())
        triples.append(triple)
    counts["accepted"] += len(triples)
    return triples, counts


def llm_layer(g: nx.MultiDiGraph, pages: list[dict], counts: Counter | None = None) -> list[dict]:
    print(f"  extracting triples from {len(pages)} pages with {config.WORKERS} workers ...")
    triples = []
    totals = Counter()
    # The shared response cache also keeps token usage available for a resumed build.
    for accepted, page_counts in llm.imap(_extract_triples, pages):
        triples.extend(accepted)
        totals.update(page_counts)
    if pages and totals["invalid_responses"] == len(pages):
        raise RuntimeError("Triple extraction failed to return a JSON array for every page")
    if counts is not None:
        counts.update(totals)
    TRIPLE_FILE.write_text("".join(json.dumps(t, ensure_ascii=False) + "\n" for t in triples), encoding="utf-8")

    symbols = {canon(d["label"]): n for n, d in g.nodes(data=True) if d.get("type") == "Symbol"}
    for t in triples:
        ids = []
        for name, typ in ((t["head"], t["head_type"]), (t["tail"], t["tail_type"])):
            key = canon(name)
            node = symbols.get(key) or f"ent:{key}"     # reuse the API symbol node when names match
            if node not in g:
                g.add_node(node, type=typ, label=name, layer="llm")
            ids.append(node)
        g.add_edge(ids[0], ids[1], relation=t["relation"], layer="llm", source=t["source"], evidence=t["evidence"])
    return triples


# ------------------------------------------------------------------ (c) layer
def derived_layer(g: nx.MultiDiGraph, min_shared: int = 2) -> None:
    """Add computed edges:
      * Entity -MENTIONED_IN-> Page for every llm-layer edge (both endpoints -> page:<source>),
        once per (entity, page) pair.
      * Page -RELATED-> Page (both directions) when two pages share >= min_shared Symbol/Entity
        neighbours; attribute weight = number shared.
    Use layer="derived".
    """
    mentions = defaultdict(set)
    for u, v, data in g.edges(data=True):
        if data.get("layer") == "llm":
            slug = data["source"]
            if f"page:{slug}" in g:
                mentions[slug].update((u, v))
    for slug, entities in sorted(mentions.items()):
        for entity in sorted(entities):
            _add_edge(g, entity, f"page:{slug}", "MENTIONED_IN", "derived", slug)

    shared = Counter(pair for pages in _pages_by_concept(g).values() for pair in combinations(sorted(pages), 2))
    for (a, b), weight in sorted(shared.items()):
        if weight >= min_shared:
            _add_edge(g, a, b, "RELATED", "derived", "derived", weight=weight)
            _add_edge(g, b, a, "RELATED", "derived", "derived", weight=weight)


def _pages_by_concept(g: nx.MultiDiGraph) -> dict[str, set[str]]:
    pages = defaultdict(set)
    for u, v, data in g.edges(data=True):
        if data.get("relation") == "MENTIONS":
            pages[v].add(u)
        elif data.get("relation") == "MENTIONED_IN":
            pages[u].add(v)
    return pages


# --------------------------------------------------------- stretch: similar layer
def similar_layer(g: nx.MultiDiGraph, min_jaccard: float = 0.5, min_pages: int = 3) -> int:
    """Stretch goal (not graded by tests): Entity -SIMILAR_TO-> Entity, both directions.

    Two Symbol/Entity nodes of the SAME type are similar when they appear on overlapping sets of
    pages: Jaccard(pages(a), pages(b)) >= min_jaccard, and each appears on >= min_pages pages.
    pages(x) = sources of MENTIONS edges into x  ∪  targets of MENTIONED_IN edges out of x.
    Edge attributes: relation="SIMILAR_TO", layer="similar", weight=round(jaccard, 2), source="similar".
    Returns the number of similar pairs (each pair adds two edges).
    Only runs with `python -m kb.graph_build --similar`, so the default graph stays unchanged.
    """
    groups = defaultdict(list)
    for node, pages in sorted(_pages_by_concept(g).items()):
        if len(pages) >= min_pages:
            groups[g.nodes[node]["type"]].append((node, pages))
    count = 0
    for group in groups.values():
        for (a, pages_a), (b, pages_b) in combinations(group, 2):
            overlap = len(pages_a & pages_b)
            score = overlap / (len(pages_a) + len(pages_b) - overlap)
            if score >= min_jaccard:
                _add_edge(g, a, b, "SIMILAR_TO", "similar", "similar", weight=round(score, 2))
                _add_edge(g, b, a, "SIMILAR_TO", "similar", "similar", weight=round(score, 2))
                count += 1
    return count


# ------------------------------------------------------------------- build
def build(use_llm: bool = True, limit: int | None = None,
          similar: bool = False) -> tuple[nx.MultiDiGraph, dict]:
    if limit is not None and limit < 1:
        raise ValueError("limit must be a positive page count")
    pages = load_pages()[:limit]
    g = nx.MultiDiGraph()
    counts = Counter({key: 0 for key in ("candidates", "accepted", "rejected_ontology", "rejected_evidence", "invalid_responses")})
    llm.reset_usage()
    deterministic_layer(g, pages)
    if use_llm:
        llm_layer(g, pages, counts)
    derived_layer(g)
    if similar:
        similar_layer(g)
    u = llm.reset_usage()
    save(g)
    stats = {"pages": len(pages), "nodes": g.number_of_nodes(), "edges": g.number_of_edges(),
             "node_types": dict(Counter(d.get("type") for _, d in g.nodes(data=True)).most_common()),
             "node_layers": dict(Counter(d.get("layer") for _, d in g.nodes(data=True)).most_common()),
             "relations": dict(Counter(d["relation"] for *_, d in g.edges(data=True)).most_common()),
             "edge_layers": dict(Counter(d["layer"] for *_, d in g.edges(data=True)).most_common()),
             "triple_validation": dict(counts), "calls": u.calls, "cached_calls": u.cached_calls,
             "input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
             "llm_seconds": round(u.seconds, 1), "cost_usd": round(u.cost_usd(), 4)}
    if use_llm and not limit:
        from .compile_wiki import _save_index_cost
        _save_index_cost("graph", stats)
    if limit:
        print(f"  WARNING: out/graph.json now holds only {len(pages)} pages (smoke test, cost not recorded). "
              "Run `python -m kb.graph_build` without --limit before graph_rag or the benchmark.")
    return g, stats


# node-link JSON names the edge endpoints "source"/"target" by default, which would overwrite the
# edge attribute source=<page slug> on save and drop it on load. Store the endpoints under other keys.
_ENDPOINTS = {"source": "from", "target": "to"}


def save(g: nx.MultiDiGraph) -> None:
    data = nx.node_link_data(g, edges="edges", **_ENDPOINTS)
    (config.OUT / "graph.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    flat = nx.MultiDiGraph()
    for n, d in g.nodes(data=True):
        flat.add_node(n, **{k: str(v) for k, v in d.items()})
    for u, v, d in g.edges(data=True):
        flat.add_edge(u, v, **{k: str(v_) for k, v_ in d.items()})
    nx.write_graphml(flat, config.OUT / "graph.graphml")


def load() -> nx.MultiDiGraph:
    path = config.OUT / "graph.json"
    if not path.exists():
        raise SystemExit("out/graph.json missing: run `python -m kb.graph_build` first")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["edges"] and "from" not in data["edges"][0]:
        raise SystemExit("out/graph.json uses the old format, which lost each edge's source page: rerun "
                         "`python -m kb.graph_build` (extracted triples are cached, so no new LLM calls)")
    return nx.node_link_graph(data, directed=True, multigraph=True, edges="edges", **_ENDPOINTS)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-llm", action="store_true", help="deterministic + derived layers only")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--similar", action="store_true", help="stretch: add SIMILAR_TO edges")
    args = ap.parse_args()
    _, stats = build(use_llm=not args.no_llm, limit=args.limit, similar=args.similar)
    print(json.dumps(stats, indent=2))
