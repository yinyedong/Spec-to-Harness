"""GraphWalks-style task family: BFS-at-depth and parents over an edge-list graph.

Semantics follow the official openai/graphwalks card (user-provided copy at
`harness研究/README_1.md`):

- The model receives a directed graph rendered as a list of edges
  (`uvwx -> alke` lines, randomized order) plus an operation:
  * BFS from a start node at a given depth -> return only nodes whose shortest
    distance equals that depth (exclude the start node; do NOT include nodes
    revisited at shallower depth). This matches the card's 2/27/2026 wording
    fix ("only nodes at exactly the desired depth").
  * parents of a node -> nodes that have an edge into the given node (exclude
    the node itself).
- Answer is a node set rendered on the last line as `Final Answer: [a, b]`.
- Grading is deterministic set F1 (official code in the card).

Truth is computed with two independent BFS implementations and cross-checked in
self-tests, so the "ground truth" itself is validated rather than assumed.

Everything here is standard-library only and offline.
"""

from __future__ import annotations

import random
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .base import DETERMINISTIC, TaskInstance, TaskProfile, Verifier

# --------------------------------------------------------------------------
# Tier table: approximate token budget -> number of edges.
# Edge lines are ~26 chars now (10-hex node ids, official style), token rate
# ~0.25-0.28 token/char, plus ~1.2k chars of instruction + 4-shot examples:
#   short  (~8k tokens)   ~ 27k chars   -> ~1000 edges
#   medium (~32k tokens)  ~110k chars   -> ~4200 edges
#   long   (~128k tokens) ~445k chars   -> ~17000 edges
# Exact tiers are a CLI/experiment knob; these defaults only approximate the
# third-party <128K / >128K split used by public leaderboards.
# --------------------------------------------------------------------------
TIER_EDGES = {
    "short": 1000,
    "medium": 4200,
    "long": 17000,
}

NODE_ALPHABET = "0123456789abcdef"
NODE_LEN = 10  # official labels look like md5 hex prefixes, e.g. "cfcd208495"

INSTRUCTION = (
    "You will be given a graph as a list of directed edges. All nodes are at "
    "least degree 1. You will also get a description of an operation to "
    "perform on the graph.\n"
    "Your job is to execute the operation on the graph and return the set of "
    "nodes that the operation results in. If asked for a breadth-first search "
    "(BFS), only return the nodes that are both reachable and exactly at that "
    "depth (not nodes at intermediate depths), and do not return the starting "
    "node. If asked for the parents of a node, only return the nodes that "
    "have an edge leading to the given node, do not return the given node "
    "itself.\n"
)


# --------------------------------------------------------------------------
# Node ids and graph generation
# --------------------------------------------------------------------------

def _make_node_ids(n: int, rng: random.Random) -> List[str]:
    """Generate n unique 10-hex node ids (16^10 >> n for all our tiers)."""
    seen: Set[str] = set()
    out: List[str] = []
    while len(out) < n:
        cand = "".join(rng.choice(NODE_ALPHABET) for _ in range(NODE_LEN))
        if cand not in seen:
            seen.add(cand)
            out.append(cand)
    return out


def generate_graph(rng: random.Random, num_edges: int) -> List[Tuple[str, str]]:
    """Build a directed graph with ~num_edges edges where every node has
    degree >= 1 (card requirement). Strategy: a random Hamiltonian chain
    guarantees every node has >=1 outgoing and >=1 incoming edge and gives a
    long path (so BFS has non-trivial depths); extra random edges fill the
    budget."""
    # nodes: chain length ~ num_edges/3 minimum 8, plus extra nodes kept small
    # to keep degree >=1 easy.
    base = max(8, num_edges // 3)
    extra = num_edges - (base - 1)
    nodes = _make_node_ids(base + max(0, extra // 12), rng)
    edges: List[Tuple[str, str]] = []
    # Hamiltonian chain
    for i in range(len(nodes) - 1):
        edges.append((nodes[i], nodes[i + 1]))
    # shuffle extra nodes chosen from tail for parents richness etc.
    while len(edges) < num_edges:
        u = rng.choice(nodes)
        # keep nodes[0] a guaranteed source (no incoming extra edges) so
        # legitimate empty parents-answers exist (mirrors official data)
        v = rng.choice(nodes[1:])
        if u == v:
            continue
        edges.append((u, v))
    rng.shuffle(edges)
    return edges


def build_adjacency(edges: Sequence[Tuple[str, str]]) -> Dict[str, Set[str]]:
    adj: Dict[str, Set[str]] = {}
    for u, v in edges:
        adj.setdefault(u, set()).add(v)
    return adj


# --- BFS implementation A: queue + distance map --------------------------
def bfs_depth_nodes_A(adj: Dict[str, Set[str]], start: str,
                      depth: int) -> Set[str]:
    """Nodes whose shortest directed distance from start equals depth."""
    if depth == 0:
        return {start}
    dist = {start: 0}
    queue = [start]
    head = 0
    while head < len(queue):
        u = queue[head]
        head += 1
        if dist[u] == depth:
            continue
        for v in sorted(adj.get(u, ())):
            if v not in dist:
                dist[v] = dist[u] + 1
                queue.append(v)
    return {v for v, d in dist.items() if d == depth}


# --- BFS implementation B: level-by-level frontier ------------------------
def bfs_depth_nodes_B(adj: Dict[str, Set[str]], start: str,
                      depth: int) -> Set[str]:
    """Independent implementation: iterate the frontier level by level."""
    if depth == 0:
        return {start}
    frontier: Set[str] = {start}
    seen: Set[str] = set()
    for _ in range(depth):
        seen |= frontier
        nxt: Set[str] = set()
        for u in frontier:
            nxt.update(adj.get(u, ()))
        nxt -= seen
        frontier = nxt
    return frontier  # exactly the nodes reached at this depth, never seen before


def parents_of(edges: Sequence[Tuple[str, str]], node: str) -> Set[str]:
    return {u for u, v in edges if v == node}


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

DEMO_GRAPH: List[Tuple[str, str]] = [
    ("uvwx", "alke"),
    ("abcd", "uvwx"),
    ("abcd", "efgh"),
    ("efgh", "uvwx"),
]

# The four worked examples mirror the official openai/graphwalks prompt
# verbatim (verified against the HF parquet sample row, 2026 release):
# BFS non-empty, BFS empty [], parents non-empty, parents empty [].
DEMO_EXAMPLES: List[Dict[str, Any]] = [
    {
        "op_text": "Perform a BFS from node abcd with depth 1.",
        "answer": ["uvwx", "efgh"],
    },
    {
        "op_text": "Perform a BFS from node alke with depth 1.",
        "answer": [],
    },
    {
        "op_text": "Find the parents of node uvwx.",
        "answer": ["abcd", "efgh"],
    },
    {
        "op_text": "Find the parents of node abcd.",
        "answer": [],
    },
]

DEFAULT_NUM_SHOTS = 4  # official release uses all four examples


def render_list(nodes: Sequence[str]) -> str:
    return "[" + ", ".join(nodes) + "]"


def render_edges(edges: Sequence[Tuple[str, str]]) -> str:
    return "\n".join(f"{u} -> {v}" for u, v in edges)


def render_op(problem_type: str, target: str, depth: Optional[int]) -> str:
    if problem_type == "bfs":
        assert depth is not None
        return f"Perform a BFS from node {target} with depth {depth}."
    if problem_type == "parents":
        return f"Find the parents of node {target}."
    raise ValueError(problem_type)


def render_prompt(edges: Sequence[Tuple[str, str]], op_text: str,
                  num_shots: int = DEFAULT_NUM_SHOTS) -> str:
    """Prompt structure mirrors the official release row verbatim:
    instruction -> "Here is an example:" -> <begin example> -> demo graph
    listed once -> Example 1..k -> <end example> -> "Here is the graph to
    operate on:" -> the actual graph -> Operation. The model answers on its
    last line:  Final Answer: [node, ...] or Final Answer: []."""
    parts = [INSTRUCTION.rstrip("\n"), "", "Here is an example:",
             "<begin example>", "", render_edges(DEMO_GRAPH), ""]
    for k, ex in enumerate(DEMO_EXAMPLES[:num_shots], start=1):
        parts.append(f"Example {k}:")
        parts.append("Operation:")
        parts.append(ex["op_text"])
        parts.append("Final Answer: " + render_list(ex["answer"]))
        parts.append("")
    parts += ["<end example>", "Here is the graph to operate on:",
              "The graph has the following edges:", render_edges(edges),
              "", "Operation:", op_text]
    return "\n".join(parts)


# --------------------------------------------------------------------------
# Family entry point
# --------------------------------------------------------------------------

class GraphWalksFamily:
    """Sample graphwalks-style instances of any size, with deterministic truth."""

    verifier_type = DETERMINISTIC

    def __init__(self, rng: Optional[random.Random] = None,
                 num_shots: int = DEFAULT_NUM_SHOTS,
                 tier_edges: Optional[Dict[str, int]] = None,
                 max_bfs_depth: int = 6, max_bfs_ans: int = 120,
                 bfs_pref_hi: int = 8, bfs_pref_prob: float = 0.8,
                 empty_prob: float = 0.0):
        self._rng = rng or random.Random()
        self.num_shots = num_shots
        self.tier_edges = dict(tier_edges or TIER_EDGES)
        # Keep sampled BFS tasks answerable within a bounded output budget for
        # real-LLM runs (verbose chat models otherwise blow the completion cap
        # tracing a deep/wide frontier - a harness failure mode we measure).
        self.max_bfs_depth = max_bfs_depth
        self.max_bfs_ans = max_bfs_ans
        # Bias BFS answers toward small sets (official graphwalks answer-size
        # median is ~3; very large sets are rare and blow completion budgets).
        self.bfs_pref_hi = bfs_pref_hi
        self.bfs_pref_prob = bfs_pref_prob
        # Official graphwalks has ~12% empty-answer samples (no node exactly at
        # the depth / node without parents). empty_prob>0 mirrors that.
        self.empty_prob = empty_prob

    def sample(self, problem_type: str, tier: str = "short",
               seed: Optional[int] = None) -> TaskInstance:
        """Draw one instance. problem_type in {'bfs','parents'}."""
        rng = random.Random(seed) if seed is not None else self._rng
        num_edges = self.tier_edges[tier]
        edges = generate_graph(rng, num_edges)
        adj = build_adjacency(edges)

        if problem_type == "bfs":
            if rng.random() < self.empty_prob:
                target, depth, truth = self._pick_bfs_empty(edges, adj, rng)
            else:
                target, depth, truth = self._pick_bfs(edges, adj, rng)
        else:
            if rng.random() < self.empty_prob:
                target, truth = self._pick_parents_empty(edges, adj, rng)
            else:
                target, truth = self._pick_parents(edges, rng)

        op_text = render_op(problem_type, target,
                            depth if problem_type == "bfs" else None)
        prompt = render_prompt(edges, op_text, num_shots=self.num_shots)
        profile = TaskProfile(
            family="graphwalks",
            core_operator=("bfs-depth" if problem_type == "bfs" else "parents"),
            verifier_type=self.verifier_type,
            scale_axis="num_edges",
            scale_budget=tier,
            answer_form="node-set",
        )
        return TaskInstance(
            profile=profile,
            prompt=prompt,
            answer=sorted(truth),
            prompt_chars=len(prompt),
            meta={
                "problem_type": problem_type,
                "target": target,
                "depth": depth if problem_type == "bfs" else None,
                "num_edges": len(edges),
                "seed": seed,
            },
        )

    # --- helpers ----------------------------------------------------------

    def _pick_bfs(self, edges, adj, rng) -> Tuple[str, int, Set[str]]:
        """Choose (start, depth): prefer small answer sets (2..pref_hi) with
        probability pref_prob (keeps difficulty/budget near official), otherwise
        uniform over any allowed non-empty set (size <= max_ans).

        PERFORMANCE NOTE.  This used to call bfs_depth_nodes_A(adj, start, d) for
        every reachable (node, depth) pair -- i.e. one full O(E) BFS per node, so
        O(V*E) per start attempt and up to 60 attempts.  That is fine at the short
        tier but explodes at the long tier (17000 edges, ~6700 nodes): the offline
        G3 sampler check did not finish in 9 minutes.  Distances are already known
        from the single BFS above, and bfs_depth_nodes_A returns exactly
        {v : dist[v] == depth}, so the same sets are now read off a depth->set map
        built in ONE pass.

        Equivalence is exact, not approximate: identical BFS, identical discovery
        order, so `dist.items()` and therefore the contents AND ORDER of `pref` /
        `pool` are unchanged.  That matters because instance content must stay
        reproducible for a given seed (every earlier experiment in this project was
        generated with this function).  The RNG call sequence is deliberately
        untouched -- no rng call was added, removed or reordered.  selftest.py and
        sample_check_g3() both re-derive truth with the independent implementation
        to keep this honest.
        """
        nodes = sorted(adj)
        pref: List[Tuple[str, int, Set[str]]] = []
        pool: List[Tuple[str, int, Set[str]]] = []
        for _attempt in range(60):
            start = rng.choice(nodes)
            dist = {start: 0}
            queue = [start]
            head = 0
            while head < len(queue):
                u = queue[head]
                head += 1
                for v in sorted(adj.get(u, ())):
                    if v not in dist:
                        dist[v] = dist[u] + 1
                        queue.append(v)
            # depth -> {nodes at that distance}, in dist (BFS discovery) order
            by_depth: Dict[int, Set[str]] = {}
            for v, d in dist.items():
                by_depth.setdefault(d, set()).add(v)
            for node, depth_ in dist.items():
                if depth_ == 0 or depth_ > self.max_bfs_depth:
                    continue
                truth = by_depth.get(depth_, set())
                size = len(truth)
                if size == 0 or size > self.max_bfs_ans:
                    continue
                cand = (start, depth_, truth)
                if size <= self.bfs_pref_hi:
                    pref.append(cand)
                else:
                    pool.append(cand)
            if pref and _attempt >= 8:
                break
        if pref and (rng.random() < self.bfs_pref_prob or not pool):
            return rng.choice(pref)
        if pool:
            return rng.choice(pool)
        if pref:
            return rng.choice(pref)
        raise RuntimeError("could not pick a non-trivial BFS instance")

    def _pick_parents(self, edges, rng) -> Tuple[str, Set[str]]:
        indeg: Dict[str, int] = {}
        for u, v in edges:
            indeg[v] = indeg.get(v, 0) + 1
        cand = [v for v, c in indeg.items() if c >= 2]
        if not cand:
            raise RuntimeError("no node with >=2 parents generated")
        node = rng.choice(cand)
        return node, parents_of(edges, node)

    def _pick_bfs_empty(self, edges, adj, rng) -> Tuple[str, int, Set[str]]:
        """(start, depth) with NO node at that depth -> legitimate empty answer,
        mirroring official samples where e.g. depth exceeds the reachable set."""
        nodes = sorted(adj)
        for _attempt in range(50):
            start = rng.choice(nodes)
            dist = {start: 0}
            queue = [start]
            head = 0
            while head < len(queue):
                u = queue[head]
                head += 1
                for v in adj.get(u, ()):
                    if v not in dist:
                        dist[v] = dist[u] + 1
                        queue.append(v)
            maxd = max(dist.values())
            depth = maxd + 1 + rng.randint(0, 2)
            truth = bfs_depth_nodes_A(adj, start, depth)
            if not truth:
                return start, depth, truth
        raise RuntimeError("could not produce an empty BFS instance")

    def _pick_parents_empty(self, edges, adj, rng) -> Tuple[str, Set[str]]:
        """A source node (no incoming edges) -> empty parent set."""
        indeg: Dict[str, int] = {}
        for u, v in edges:
            indeg[v] = indeg.get(v, 0) + 1
        nodes = sorted(adj)
        rng.shuffle(nodes)
        for node in nodes:
            if indeg.get(node, 0) == 0:
                return node, set()
        raise RuntimeError("could not find a source node")


# --------------------------------------------------------------------------
# Verifier: official-card semantics (last-line parse + set F1)
# --------------------------------------------------------------------------

class GraphWalksVerifier(Verifier):
    """Grades a raw response using the official card's parse + F1 rules."""

    def __init__(self) -> None:
        self._last = None  # for diagnostics

    def score(self, prediction: str, instance: TaskInstance) -> Dict[str, Any]:
        truth_set = set(instance.answer)
        parsed, ok = _parse_final_answer(prediction)
        self._last = parsed
        if not ok:
            return {"score": 0.0,
                    "detail": {"parsed": parsed, "ok": False,
                               "truth": sorted(truth_set)}}
        sampled_set = set(parsed)
        n_golden = len(truth_set)
        n_sampled = len(sampled_set)
        n_overlap = len(sampled_set & truth_set)
        recall = n_overlap / n_golden if n_golden > 0 else 0.0
        precision = n_overlap / n_sampled if n_sampled > 0 else 0.0
        f1 = (2 * recall * precision / (recall + precision)
              if recall + precision > 0 else (1.0 if not truth_set and not sampled_set else 0.0))
        return {"score": round(f1, 6),
                "detail": {"parsed": sorted(sampled_set),
                           "truth": sorted(truth_set),
                           "recall": round(recall, 6),
                           "precision": round(precision, 6)}}


def _parse_final_answer(response: str):
    """Official-card parser semantics: take the *last* line; it must contain
    'Final Answer:' and a bracket list; return (list[str] or [], ok)."""
    lines = [ln for ln in response.splitlines() if ln.strip()]
    if not lines:
        return [], False
    line = lines[-1]
    if "Final Answer:" not in line:
        return [], False
    tail = line.split("Final Answer:", 1)[1].strip()
    if "[" not in tail or "]" not in tail:
        return [], False
    inner = tail[tail.index("["): tail.rindex("]") + 1]
    body = inner[1:-1]
    items = [x.strip().strip("'\"").strip() for x in body.split(",") if x.strip()]
    return items, True
