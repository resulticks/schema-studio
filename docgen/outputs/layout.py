"""Layered ER layout: referenced (parent) tables above the tables that reference them.

1. Break FK cycles (DFS back edges), then layer = longest path to a root table.
2. Split each connected component into pages that fit the slide.
3. Within a page, fill rows in layer order and reorder rows by neighbour barycentre
   (down, up, down sweeps) so connectors are short and cross less.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from ..models import DatabaseSchema


@dataclass
class Graph:
    nodes: list[int]                      # table ids in a stable order
    parents: dict[int, set[int]]          # child -> referenced tables
    adj: dict[int, set[int]]              # undirected
    layer: dict[int, int]


def build_graph(schema: DatabaseSchema) -> Graph:
    nodes = [id(t) for _, t in schema.all_tables()]
    parents: dict[int, set[int]] = {n: set() for n in nodes}
    for ns, t in schema.all_tables():
        for fk in t.foreign_keys:
            hit = schema.find_table(fk.referred_table, fk.referred_schema or ns.name, ns.source)
            if hit and hit[1] is not t:
                parents[id(t)].add(id(hit[1]))
    adj = {n: set(parents[n]) for n in nodes}
    for c, ps in parents.items():
        for p in ps:
            adj[p].add(c)
    for ns, t in schema.all_tables():          # associations keep tables together but don't set layers
        for rel in t.relationships:
            hit = schema.find_table(rel.target_table, rel.target_schema or ns.name, ns.source)
            if hit and hit[1] is not t:
                adj[id(t)].add(id(hit[1]))
                adj[id(hit[1])].add(id(t))

    # remove cycle-closing edges (iterative DFS)
    dag = {n: set(ps) for n, ps in parents.items()}
    state: dict[int, int] = {}
    for root in nodes:
        if root in state:
            continue
        stack = [(root, iter(sorted(dag[root])))]
        state[root] = 1
        while stack:
            node, it = stack[-1]
            nxt = next(it, None)
            if nxt is None:
                state[node] = 2
                stack.pop()
            elif state.get(nxt) == 1:
                dag[node].discard(nxt)          # back edge
            elif nxt not in state:
                state[nxt] = 1
                stack.append((nxt, iter(sorted(dag[nxt]))))

    layer: dict[int, int] = {}

    def depth(n: int) -> int:
        if n in layer:
            return layer[n]
        todo = [n]
        while todo:
            cur = todo[-1]
            pending = [p for p in dag[cur] if p not in layer]
            if pending:
                todo.extend(pending)
                continue
            layer[cur] = 1 + max((layer[p] for p in dag[cur]), default=-1)
            todo.pop()
        return layer[n]

    for n in nodes:
        depth(n)
    return Graph(nodes, parents, adj, layer)


def components(g: Graph, names: dict[int, str]) -> list[list[int]]:
    """Connected components, each in BFS order from its most-connected node; singletons last."""
    seen: set[int] = set()
    comps = []
    for start in sorted(g.nodes, key=lambda n: (-len(g.adj[n]), names[n])):
        if start in seen:
            continue
        order, q = [], deque([start])
        seen.add(start)
        while q:
            cur = q.popleft()
            order.append(cur)
            for nb in sorted(g.adj[cur] - seen, key=lambda n: (-len(g.adj[n]), names[n])):
                seen.add(nb)
                q.append(nb)
        comps.append(order)
    multi = sorted((c for c in comps if len(c) > 1), key=len, reverse=True)
    singles = sorted((c[0] for c in comps if len(c) == 1), key=lambda n: names[n])
    return multi + ([singles] if singles else [])      # standalone tables share one block


def arrange(g: Graph, tids: list[int], cols: int, break_on_layer: bool) -> list[list[int]]:
    """Rows of table ids for one block (a component or part of one)."""
    if not tids:
        return []
    order = {t: i for i, t in enumerate(tids)}
    rank = {lv: i for i, lv in enumerate(sorted({g.layer[t] for t in tids}))}
    ordered = sorted(tids, key=lambda t: (rank[g.layer[t]], order[t]))
    rows: list[list[int]] = []
    for t in ordered:
        new_layer = break_on_layer and rows and g.layer[rows[-1][-1]] != g.layer[t]
        if not rows or len(rows[-1]) >= cols or new_layer:
            rows.append([])
        rows[-1].append(t)
    if len(rows) == 1:
        return rows

    def pos_map() -> dict[int, float]:
        out = {}
        for row in rows:
            off = (cols - len(row)) / 2
            for i, t in enumerate(row):
                out[t] = off + i
        return out

    def sweep(indices):
        for r in indices:
            pos = pos_map()
            def bary(t, r=r):
                # neighbours in other rows pull strongly, same-row neighbours pull a little
                pulls = [(pos[n], 1.0 if n not in rows[r] else 0.5) for n in g.adj[t] if n in pos]
                if not pulls:
                    return pos[t]
                return sum(p * w for p, w in pulls) / sum(w for _, w in pulls)
            rows[r].sort(key=bary)

    n = len(rows)
    sweep(range(1, n))
    sweep(range(n - 2, -1, -1))
    sweep(range(1, n))
    return rows


def paginate(g: Graph, comps: list[list[int]], heights: dict[int, float], cols: int,
             avail_h: float, gap_y: float, block_gap: float, break_on_layer: bool) -> list[list[list[int]]]:
    """Pages -> rows -> table ids. Related tables stay on the same page where possible."""
    def block_height(rows: list[list[int]]) -> float:
        return sum(max(heights[t] for t in r) for r in rows) + gap_y * max(len(rows) - 1, 0)

    pages: list[list[list[int]]] = []
    page_rows: list[list[int]] = []
    page_h = 0.0

    def flush():
        nonlocal page_rows, page_h
        if page_rows:
            pages.append(page_rows)
        page_rows, page_h = [], 0.0

    def commit(chunk: list[int]):
        nonlocal page_h
        rows = arrange(g, chunk, cols, break_on_layer)
        if page_rows:
            page_rows.append([])                 # empty row = gap between blocks
            page_h += block_gap
        page_rows.extend(rows)
        page_h += block_height(rows)

    for comp in comps:
        whole = block_height(arrange(g, comp, cols, break_on_layer))
        if page_rows and page_h + block_gap + whole > avail_h and whole <= avail_h:
            flush()                              # keep a component together on a fresh page
        chunk: list[int] = []
        for t in comp:
            cand = chunk + [t]
            extra = block_gap if page_rows else 0.0
            if page_h + extra + block_height(arrange(g, cand, cols, break_on_layer)) <= avail_h:
                chunk = cand
                continue
            if chunk:
                commit(chunk)
            flush()
            chunk = [t]
        if chunk:
            commit(chunk)
    flush()
    return pages


def column_pages(g: Graph, comps: list[list[int]], heights: dict[int, float], max_cols: int,
                 avail_h: float, gap_y: float) -> list[list[list[int]]]:
    """Left-to-right layering for detail slides: pages -> columns (top to bottom) -> table ids.

    Each column holds one layer (wrapping to extra columns when a layer is too tall), so FK
    lines run horizontally from a table to the master tables in the columns on its left.
    """
    def stack_h(col: list[int]) -> float:
        return sum(heights[t] for t in col) + gap_y * max(len(col) - 1, 0)

    def component_columns(comp: list[int]) -> list[list[int]]:
        order = {t: i for i, t in enumerate(comp)}
        rank = {lv: i for i, lv in enumerate(sorted({g.layer[t] for t in comp}))}
        by_layer: dict[int, list[int]] = {}
        for t in sorted(comp, key=lambda t: (rank[g.layer[t]], order[t])):
            by_layer.setdefault(rank[g.layer[t]], []).append(t)
        cols: list[list[int]] = []
        for _, members in sorted(by_layer.items()):
            cols.append([])
            for t in members:
                if cols[-1] and stack_h(cols[-1] + [t]) > avail_h:
                    cols.append([])
                cols[-1].append(t)
        # barycentre ordering of each column by neighbours' vertical positions
        def pos() -> dict[int, float]:
            out = {}
            for col in cols:
                for i, t in enumerate(col):
                    out[t] = i - (len(col) - 1) / 2
            return out

        def sweep(indices):
            for c in indices:
                p = pos()
                def bary(t, c=c):
                    nb = [p[n] for n in g.adj[t] if n in p and n not in cols[c]]
                    return sum(nb) / len(nb) if nb else p[t]
                cols[c].sort(key=bary)

        n = len(cols)
        sweep(range(1, n))
        sweep(range(n - 2, -1, -1))
        sweep(range(1, n))
        return cols

    children: dict[int, set[int]] = {n: set() for n in g.nodes}
    for c, ps in g.parents.items():
        for p in ps:
            children[p].add(c)

    def family_order(comp: list[int]) -> list[int]:
        """Depth-first from master tables, so each parent is followed by its own children."""
        members, seen, out = set(comp), set(), []
        bfs_rank = {t: i for i, t in enumerate(comp)}
        roots = sorted((t for t in comp if g.layer[t] == min(g.layer[x] for x in comp)), key=bfs_rank.get)
        for root in roots + comp:
            stack = [root]
            while stack:
                t = stack.pop()
                if t in seen:
                    continue
                seen.add(t)
                out.append(t)
                kids = sorted((k for k in children[t] if k in members and k not in seen),
                              key=lambda k: (-len(children[k]), bfs_rank[k]), reverse=True)
                stack.extend(kids)
        return out

    def split(comp: list[int]) -> list[list[list[int]]]:
        """A component too big for one slide becomes several slides of related families."""
        if len(component_columns(comp)) <= max_cols:
            return [component_columns(comp)]
        out, subset = [], []
        for t in family_order(comp):
            if subset and len(component_columns(subset + [t])) > max_cols:
                out.append(component_columns(subset))
                subset = []
            subset.append(t)
        if subset:
            out.append(component_columns(subset))
        return out

    pages: list[list[list[int]]] = []
    current: list[list[int]] = []
    for comp in comps:
        for cols in split(comp):
            if current and len(current) + len(cols) > max_cols:
                pages.append(current)
                current = []
            if len(cols) > max_cols:           # a single layer wider than a slide
                for i in range(0, len(cols), max_cols):
                    pages.append(cols[i:i + max_cols])
                continue
            current.extend(cols)
    if current:
        pages.append(current)
    return pages
