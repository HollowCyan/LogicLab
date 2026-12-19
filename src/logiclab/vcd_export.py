"""VCD waveform export and timing analysis utilities."""
from __future__ import annotations

from typing import Any

SIG_TEXT = {0: "0", 1: "1", 2: "X", 3: "Z"}


def export_vcd(path: str, tracks: dict[str, list[int]], timescale: str = "1ns") -> None:
    """Export waveform tracks to a VCD file compatible with GTKWave."""
    with open(path, "w", encoding="utf-8") as f:
        f.write("$date\n  LogicLab export\n$end\n")
        f.write("$version\n  LogicLab 4.0\n$end\n")
        f.write(f"$timescale {timescale} $end\n")
        f.write("$scope module logiclab $end\n")

        # Variable declarations
        var_ids = {}
        for i, name in enumerate(tracks.keys()):
            vid = chr(ord("A") + (i % 26)) + (str(i // 26) if i >= 26 else "")
            var_ids[name] = vid
            f.write(f"$var wire 1 {vid} {name} $end\n")
        f.write("$upscope $end\n")
        f.write("$enddefinitions $end\n")

        # Initial values
        f.write("#0\n")
        for name, vals in tracks.items():
            if vals:
                v = vals[0]
                ch = "0" if v == 0 else ("1" if v == 1 else ("x" if v == 2 else "z"))
                f.write(f"{ch}{var_ids[name]}\n")

        # Value changes
        max_len = max((len(v) for v in tracks.values()), default=0)
        prev = {name: (vals[0] if vals else 2) for name, vals in tracks.items()}
        for t in range(1, max_len):
            changed = False
            for name, vals in tracks.items():
                if t < len(vals) and vals[t] != prev[name]:
                    changed = True
                    break
            if not changed:
                continue
            f.write(f"#{t}\n")
            for name, vals in tracks.items():
                if t < len(vals) and vals[t] != prev[name]:
                    v = vals[t]
                    ch = "0" if v == 0 else ("1" if v == 1 else ("x" if v == 2 else "z"))
                    f.write(f"{ch}{var_ids[name]}\n")
                    prev[name] = v


def compute_critical_path(gates: list[Any], wires: list[Any]) -> tuple[int, list[str]]:
    """Compute critical path length (in gate count) and the gate names along it."""
    # Build adjacency
    gate_ids = {id(g): i for i, g in enumerate(gates)}
    adj: dict[int, list[int]] = {i: [] for i in range(len(gates))}
    in_deg = [0] * len(gates)

    for w in wires:
        src = gate_ids.get(id(w.src_pin.gate))
        dst = gate_ids.get(id(w.dst_pin.gate))
        if src is not None and dst is not None:
            adj[src].append(dst)
            in_deg[dst] += 1

    # Longest path via DP on DAG (topological order)
    from collections import deque
    q = deque(i for i in range(len(gates)) if in_deg[i] == 0)
    topo = []
    in_deg2 = list(in_deg)
    while q:
        u = q.popleft()
        topo.append(u)
        for v in adj[u]:
            in_deg2[v] -= 1
            if in_deg2[v] == 0:
                q.append(v)

    # DP longest path
    dist = [0] * len(gates)
    parent = [-1] * len(gates)
    for u in topo:
        for v in adj[u]:
            if dist[u] + 1 > dist[v]:
                dist[v] = dist[u] + 1
                parent[v] = u

    if not dist:
        return 0, []
    end = max(range(len(gates)), key=lambda i: dist[i])
    path = []
    cur = end
    while cur != -1:
        g = gates[cur]
        path.append(getattr(g, "label_override", None) or f"Gate{cur}")
        cur = parent[cur]
    path.reverse()
    return dist[end] + 1, path


def timing_report(gates: list[Any], wires: list[Any]) -> str:
    """Generate a human-readable timing analysis report."""
    length, path = compute_critical_path(gates, wires)
    lines = ["=== Timing Analysis ===", f"Critical path length: {length} gates",
             "Critical path:"]
    for g in path:
        lines.append(f"  -> {g}")
    lines.append(f"Total gates: {len(gates)}")
    lines.append(f"Total wires: {len(wires)}")
    return "\n".join(lines)
