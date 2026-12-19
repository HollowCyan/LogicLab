"""布尔函数最简化（Quine–McCluskey）与组合电路综合。

本模块不依赖 Qt/内核，可独立用于任意真值表：

    functions = minimize(["A", "B"], ["Sum", "Carry"], rows)
    gates, wires = build_circuit(functions, ["A", "B"])

数据约定
--------
* ``ProductTerm`` 描述一个“与项”。``mask`` 标出参与该与项的变量，
  ``bits`` 给出这些变量取值必须为 1 的位置。覆盖最小项 ``m`` 当且仅当
  ``(m & mask) == (bits & mask)``。``mask == 0`` 代表全集项（常量 1），
  空 ``terms`` 列表代表常量 0。
* 最小项位序：输入 ``input_names[i]`` 对应最小项整数的第 ``i`` 位（LSB）。
* 真值表行为 ``(inputs, outputs)``；无关项可写作 ``"X"/"x"/"-"`` 或 ``None``。
* 最多 8 个输入使用 Quine–McCluskey 精确化简；更多输入回退为“每个最小项
  一个与项”的规范 SOP，并在 :class:`LogicFunction` 的 ``warnings`` 里说明。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .core_protocols import GateType

#: 超过该输入数时不做精确化简，回退规范 SOP。
QM_MAX_INPUTS = 8
#: 精确覆盖搜索的节点上限，超出后退化为确定性贪心（仍是最小覆盖的合法解）。
_COVER_NODE_BUDGET = 60000


@dataclass
class ProductTerm:
    """一个与项：``mask`` 标出变量，``bits`` 给出正字面量的取值。"""

    bits: int
    mask: int

    def covers(self, minterm: int) -> bool:
        return (minterm & self.mask) == (self.bits & self.mask)

    @property
    def literal_count(self) -> int:
        return bin(self.mask).count("1")


@dataclass
class LogicFunction:
    """一个输出函数的最简形式。

    ``kind`` 取值：``"sop"``、``"xor"``、``"xnor"``、``"const0"``、``"const1"``。
    ``warnings`` 非空表示该函数走了回退路径（例如 >8 输入的规范 SOP）。
    """

    name: str
    terms: list[ProductTerm]
    expression: str
    kind: str = "sop"
    warnings: list[str] = field(default_factory=list)


class _BudgetExceeded(Exception):
    pass


def _normalize_cell(value):
    """把 0/1/X 归一化为 0/1/None；非法值抛 ValueError。"""
    if value is None:
        return None
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int):
        if value in (0, 1):
            return int(value)
        raise ValueError(f"非法真值表取值：{value!r}（只允许 0/1/X，无关项请用 X 或 None）")
    if isinstance(value, str):
        text = value.strip().upper()
        if text in ("0", "FALSE", "L"):
            return 0
        if text in ("1", "TRUE", "H"):
            return 1
        if text in ("X", "-", "?", "DC", "DONTCARE", "DON'T CARE"):
            return None
        raise ValueError(f"非法真值表取值：{value!r}（只允许 0/1/X）")
    raise ValueError(f"非法真值表取值：{value!r}（只允许 0/1/X）")


def _normalize_rows(input_names, output_names, rows):
    """校验并归一化真值表，返回 {minterm: [0/1/None, ...]}。"""
    n = len(input_names)
    m = len(output_names)
    if n == 0:
        raise ValueError("输入名列表不能为空")
    if not rows:
        raise ValueError("真值表为空")
    expected = 1 << n
    table: dict[int, list[int | None]] = {}
    for row_index, row in enumerate(rows):
        try:
            ins, outs = row
        except (TypeError, ValueError) as exc:
            raise ValueError(f"第 {row_index + 1} 行格式错误，应为 (输入列表, 输出列表)") from exc
        ins = list(ins)
        outs = list(outs)
        if len(ins) != n:
            raise ValueError(
                f"第 {row_index + 1} 行输入个数为 {len(ins)}，应为 {n}"
            )
        if len(outs) != m:
            raise ValueError(
                f"第 {row_index + 1} 行输出个数为 {len(outs)}，应为 {m}"
            )
        values = [_normalize_cell(v) for v in ins]
        if any(v is None for v in values):
            raise ValueError(
                f"第 {row_index + 1} 行输入列不能是无关项 X；无关项只能出现在输出列"
            )
        minterm = 0
        for i, v in enumerate(values):
            minterm |= int(v) << i
        if minterm in table:
            raise ValueError(f"输入组合重复：第 {row_index + 1} 行与前面的某一行相同")
        table[minterm] = [_normalize_cell(v) for v in outs]
    if len(table) != expected:
        raise ValueError(
            f"真值表不完整：{n} 个输入需要 {expected} 行，实际只有 {len(table)} 行"
        )
    return table


def _prime_implicants(ones, dont_cares, n):
    """由 on-set ∪ don't-care-set 生成素蕴含项，返回按确定性键排序的列表。"""
    full_mask = (1 << n) - 1
    current = {(m & full_mask, full_mask) for m in (set(ones) | set(dont_cares))}
    primes: set[tuple[int, int]] = set()
    while current:
        used: set[tuple[int, int]] = set()
        combined: set[tuple[int, int]] = set()
        ordered = sorted(current, key=lambda t: (t[1], t[0]))
        for i, (bits_a, mask_a) in enumerate(ordered):
            for bits_b, mask_b in ordered[i + 1:]:
                if mask_a != mask_b:
                    continue
                diff = bits_a ^ bits_b
                if diff == 0 or diff & (diff - 1) or not (diff & mask_a):
                    continue
                new_mask = mask_a & ~diff
                new_bits = bits_a & new_mask
                combined.add((new_bits, new_mask))
                used.add((bits_a, mask_a))
                used.add((bits_b, mask_b))
        primes |= current - used
        current = combined
    # 只保留能覆盖至少一个 on 最小项的素蕴含项。
    useful = [
        (bits, mask)
        for bits, mask in primes
        if mask == 0 or any((m & mask) == (bits & mask) for m in ones)
    ]
    useful.sort(key=lambda t: (bin(t[1]).count("1"), t[1], t[0]))
    return [ProductTerm(bits, mask) for bits, mask in useful]


def _greedy_cover(primes, on_set, selected):
    chosen = set(selected)
    uncovered = set(on_set)
    while uncovered:
        remaining = [i for i in range(len(primes)) if i not in chosen]
        if not remaining:
            raise ValueError("无法覆盖所有最小项（内部错误）")
        best = min(
            remaining,
            key=lambda i: (
                -sum(1 for m in uncovered if primes[i].covers(m)),
                primes[i].literal_count,
                primes[i].mask,
                primes[i].bits,
            ),
        )
        chosen.add(best)
        uncovered = {m for m in uncovered if not primes[best].covers(m)}
    return chosen


def _minimal_cover(primes, on_set):
    """确定性求最小覆盖；精确搜索超预算时退化为贪心。"""
    if not on_set:
        return []
    cover = {m: [i for i, p in enumerate(primes) if p.covers(m)] for m in sorted(on_set)}
    missing = [m for m, idxs in cover.items() if not idxs]
    if missing:
        raise ValueError(f"无法覆盖最小项 {sorted(missing)}（内部错误）")

    essential: set[int] = set()
    for m in sorted(cover):
        if len(cover[m]) == 1:
            essential.add(cover[m][0])
    covered = {m for m in on_set if any(primes[i].covers(m) for i in essential)}
    uncovered = set(on_set) - covered
    if not uncovered:
        return _sorted_terms(primes, essential)

    candidates = [i for i in range(len(primes)) if i not in essential]
    candidate_cover = {
        i: frozenset(m for m in uncovered if primes[i].covers(m)) for i in candidates
    }
    best: dict[str, object] = {"chosen": None, "key": None}
    nodes = [0]

    def key_of(chosen):
        return (
            len(chosen),
            sum(primes[i].literal_count for i in chosen),
            tuple(sorted(chosen)),
        )

    def search(chosen, still):
        nodes[0] += 1
        if nodes[0] > _COVER_NODE_BUDGET:
            raise _BudgetExceeded
        if not still:
            key = key_of(chosen)
            if best["key"] is None or key < best["key"]:  # type: ignore[operator]
                best["key"] = key
                best["chosen"] = set(chosen)
            return
        if best["chosen"] is not None and len(chosen) >= len(best["chosen"]):  # type: ignore[arg-type]
            return
        options = None
        for m in still:
            opts = sorted(
                (
                    i
                    for i in candidates
                    if i not in chosen and m in candidate_cover[i]
                ),
                key=lambda i: (primes[i].literal_count, primes[i].mask, primes[i].bits),
            )
            if not opts:
                return
            if options is None or len(opts) < len(options):
                options = opts
                if len(options) == 1:
                    break
        for i in options or []:
            search(chosen | {i}, still - candidate_cover[i])

    try:
        search(set(essential), uncovered)
    except _BudgetExceeded:
        best["chosen"] = None
    if best["chosen"] is None:
        chosen = _greedy_cover(primes, uncovered, essential)
    else:
        chosen = best["chosen"]
    return _sorted_terms(primes, chosen)  # type: ignore[arg-type]


def _sorted_terms(primes, indices):
    return sorted(
        (primes[i] for i in indices),
        key=lambda t: (t.literal_count, t.mask, t.bits),
    )


def _detect_xor(terms, n):
    """识别恰好 2 个变量的 XOR/XNOR 最简式，返回 kind 或 None。"""
    if len(terms) != 2:
        return None
    first, second = terms
    if first.mask != second.mask:
        return None
    mask = first.mask
    if mask == 0 or mask >= (1 << n) or bin(mask).count("1") != 2:
        return None
    b1 = first.bits & mask
    b2 = second.bits & mask
    if (b1 ^ b2) != mask:
        return None
    if {b1, b2} == {0, mask}:
        return "xnor"
    return "xor"


def _term_expression(term: ProductTerm, input_names) -> str:
    literals = []
    for i, name in enumerate(input_names):
        if not ((term.mask >> i) & 1):
            continue
        literals.append(name if ((term.bits >> i) & 1) else f"~{name}")
    if not literals:
        return "1"
    return " & ".join(literals)


def _sop_expression(terms, input_names) -> str:
    if not terms:
        return "0"
    if len(terms) == 1 and terms[0].mask == 0:
        return "1"
    return " | ".join(_term_expression(t, input_names) for t in terms)


def _solve_minterms(on_set, dont_cares, n, input_names):
    """对单个输出求 (terms, kind, warnings, expression)。"""
    if not on_set:
        return [], "const0", [], "0"
    if n == 0:
        return [ProductTerm(0, 0)], "const1", [], "1"

    if n > QM_MAX_INPUTS:
        full_mask = (1 << n) - 1
        terms = [ProductTerm(m & full_mask, full_mask) for m in sorted(on_set)]
        warning = (
            f"输入数 {n} > {QM_MAX_INPUTS}，已回退为规范 SOP（每行一个最小项），"
            "电路规模可能较大"
        )
        return terms, "sop", [warning], _sop_expression(terms, input_names)

    primes = _prime_implicants(on_set, dont_cares, n)
    terms = _minimal_cover(primes, on_set)
    if len(terms) == 1 and terms[0].mask == 0:
        return terms, "const1", [], "1"
    kind = _detect_xor(terms, n) or "sop"
    if kind == "xor" or kind == "xnor":
        mask = terms[0].mask
        indices = [i for i in range(n) if (mask >> i) & 1]
        a, b = input_names[indices[0]], input_names[indices[1]]
        expression = f"{a} ^ {b}" if kind == "xor" else f"~({a} ^ {b})"
    else:
        expression = _sop_expression(terms, input_names)
    return terms, kind, [], expression


def minimize(input_names, output_names, rows) -> list[LogicFunction]:
    """把真值表化简为每个输出的最简 SOP / XOR / 常量。

    参数
    ----
    input_names: 输入名列表（唯一、非空）。
    output_names: 输出名列表；``rows`` 每行的输出个数必须与之一致。
    rows: ``[(inputs, outputs), ...]``，输出可含无关项 ``"X"/None``。

    返回与 ``output_names`` 等长的 :class:`LogicFunction` 列表；确定性输出。
    """
    input_names = [str(name).strip() for name in input_names]
    output_names = [str(name).strip() for name in output_names]
    if not input_names or any(not name for name in input_names):
        raise ValueError("输入名不能为空")
    if len(set(input_names)) != len(input_names):
        raise ValueError("输入名必须唯一")
    if len(set(output_names)) != len(output_names):
        raise ValueError("输出名必须唯一")
    if any(not name for name in output_names):
        raise ValueError("输出名不能为空")

    table = _normalize_rows(input_names, output_names, rows)
    n = len(input_names)
    functions: list[LogicFunction] = []
    for j, name in enumerate(output_names):
        on_set = {m for m, outs in table.items() if outs[j] == 1}
        dont_cares = {m for m, outs in table.items() if outs[j] is None}
        terms, kind, warnings, expression = _solve_minterms(
            on_set, dont_cares, n, input_names
        )
        functions.append(
            LogicFunction(
                name=name,
                terms=terms,
                expression=expression,
                kind=kind,
                warnings=list(warnings),
            )
        )
    return functions


# --------------------------------------------------------------------------- #
# 电路生成
# --------------------------------------------------------------------------- #
def _new_gate(gates, gate_type, x, y, label="", **extra):
    gate = {"type": int(gate_type), "x": float(x), "y": float(y), "label": label}
    gate.update(extra)
    gates.append(gate)
    return len(gates) - 1


def _new_wire(wires, src, dst, src_pin=0, dst_pin=0):
    wires.append(
        {
            "src": int(src),
            "src_pin": int(src_pin),
            "dst": int(dst),
            "dst_pin": int(dst_pin),
        }
    )


def build_circuit(functions, input_names, output_names=None):
    """把化简结果转换为画布可直接加载的 ``(gates, wires)`` 数据。

    ``gates`` 每项至少含 ``type``/``x``/``y``/``label``；输入门还含 ``value``。
    ``wires`` 用门下标：``{src, src_pin, dst, dst_pin}``。只使用 GateType 0..19。
    """
    input_names = [str(name).strip() for name in input_names]
    if not input_names or any(not name for name in input_names):
        raise ValueError("输入名不能为空")
    if len(set(input_names)) != len(input_names):
        raise ValueError("输入名必须唯一")
    functions = list(functions)
    if output_names is None:
        output_names = [fn.name for fn in functions]
    else:
        output_names = [str(name).strip() for name in output_names]
        if len(output_names) != len(functions):
            raise ValueError(
                f"输出名个数 {len(output_names)} 与函数个数 {len(functions)} 不一致"
            )

    gates: list[dict] = []
    wires: list[dict] = []
    input_index: dict[str, int] = {}
    for i, name in enumerate(input_names):
        input_index[name] = _new_gate(
            gates,
            GateType.G_IN,
            40,
            40 + i * 80,
            label=name,
            value="0",
        )

    not_index: dict[str, int] = {}

    def source_for(name: str, positive: bool) -> int:
        if positive:
            return input_index[name]
        if name not in not_index:
            not_index[name] = _new_gate(
                gates,
                GateType.G_NOT,
                180,
                40 + input_names.index(name) * 80,
                label="NOT",
            )
            _new_wire(wires, input_index[name], not_index[name])
        return not_index[name]

    for j, fn in enumerate(functions):
        out_y = 40 + j * 100
        out_label = output_names[j] if output_names else fn.name
        out_gate = _new_gate(gates, GateType.G_OUT, 760, out_y, label=out_label)

        if fn.kind == "const0" or not fn.terms:
            const_gate = _new_gate(gates, GateType.G_C0, 340, out_y, label="0")
            _new_wire(wires, const_gate, out_gate)
            continue
        if fn.kind == "const1" or (
            len(fn.terms) == 1 and fn.terms[0].mask == 0
        ):
            const_gate = _new_gate(gates, GateType.G_C1, 340, out_y, label="1")
            _new_wire(wires, const_gate, out_gate)
            continue
        if fn.kind in ("xor", "xnor"):
            term = fn.terms[0]
            indices = [i for i in range(len(input_names)) if (term.mask >> i) & 1]
            if len(indices) != 2:
                raise ValueError(f"函数 {fn.name} 的 XOR 识别结果损坏")
            gate = _new_gate(
                gates,
                GateType.G_XOR if fn.kind == "xor" else GateType.G_XNOR,
                340,
                out_y,
                label="XOR" if fn.kind == "xor" else "XNOR",
                n_inputs=2,
            )
            _new_wire(wires, source_for(input_names[indices[0]], True), gate, dst_pin=0)
            _new_wire(wires, source_for(input_names[indices[1]], True), gate, dst_pin=1)
            _new_wire(wires, gate, out_gate)
            continue

        term_sources: list[int] = []
        for t_index, term in enumerate(fn.terms):
            variables = [
                i for i in range(len(input_names)) if (term.mask >> i) & 1
            ]
            if not variables:
                term_sources.append(source_for(input_names[0], True))
                continue
            sources = [
                source_for(input_names[i], bool((term.bits >> i) & 1))
                for i in variables
            ]
            if len(sources) == 1:
                term_sources.append(sources[0])
                continue
            and_gate = _new_gate(
                gates,
                GateType.G_AND,
                340,
                out_y + t_index * 70,
                label="AND",
                n_inputs=len(sources),
            )
            for pin, source in enumerate(sources):
                _new_wire(wires, source, and_gate, dst_pin=pin)
            term_sources.append(and_gate)

        if len(term_sources) == 1:
            final_source = term_sources[0]
        else:
            final_source = term_sources[0]
            for k, other in enumerate(term_sources[1:]):
                or_gate = _new_gate(
                    gates,
                    GateType.G_OR,
                    520 + k * 30,
                    out_y,
                    label="OR",
                    n_inputs=2,
                )
                _new_wire(wires, final_source, or_gate, dst_pin=0)
                _new_wire(wires, other, or_gate, dst_pin=1)
                final_source = or_gate
        _new_wire(wires, final_source, out_gate)

    for gate in gates:
        if not (0 <= gate["type"] <= 19):
            raise ValueError(f"build_circuit 生成了不支持的元件类型：{gate['type']}")
    return gates, wires


__all__ = [
    "LogicFunction",
    "ProductTerm",
    "QM_MAX_INPUTS",
    "build_circuit",
    "minimize",
]
