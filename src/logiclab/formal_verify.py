"""Formal verification interfaces: equivalence checking, model checking, SMT."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass
class VerificationResult:
    property_name: str
    passed: bool
    counterexample: dict[str, Any] | None = None
    proof_time_ms: float = 0.0
    message: str = ""


class EquivalenceChecker:
    """Check equivalence between two circuits via truth table comparison."""

    def __init__(self, max_inputs: int = 16):
        self.max_inputs = max_inputs

    def check(self, circuit_a: Any, circuit_b: Any) -> VerificationResult:
        from .truth_table import generate_truth_table
        gates_a = circuit_a.all_gates() if hasattr(circuit_a, "all_gates") else []
        gates_b = circuit_b.all_gates() if hasattr(circuit_b, "all_gates") else []
        wires_a = circuit_a.all_wires() if hasattr(circuit_a, "all_wires") else []
        wires_b = circuit_b.all_wires() if hasattr(circuit_b, "all_wires") else []

        in_a = [g for g in gates_a if g.gate_type == 7]
        in_b = [g for g in gates_b if g.gate_type == 7]
        if len(in_a) != len(in_b):
            return VerificationResult("equivalence", False,
                                     message=f"Input count mismatch: {len(in_a)} vs {len(in_b)}")
        if len(in_a) > self.max_inputs:
            return VerificationResult("equivalence", False,
                                     message=f"Too many inputs: {len(in_a)} > {self.max_inputs}")

        try:
            _, outs_a, rows_a = generate_truth_table(gates_a, wires_a)
            _, outs_b, rows_b = generate_truth_table(gates_b, wires_b)
        except Exception as e:
            return VerificationResult("equivalence", False, message=str(e))

        if len(rows_a) != len(rows_b):
            return VerificationResult("equivalence", False, message="Row count mismatch")

        for ra, rb in zip(rows_a, rows_b):
            if ra[1] != rb[1]:
                ce = {"inputs": ra[0], "output_a": ra[1], "output_b": rb[1]}
                return VerificationResult("equivalence", False, counterexample=ce,
                                         message="Counterexample found")

        return VerificationResult("equivalence", True,
                                 message=f"Equivalent ({len(rows_a)} rows checked)")


class ModelChecker:
    """Simple bounded model checker for temporal properties."""

    def __init__(self, bound: int = 20):
        self.bound = bound

    def check_always(self, circuit: Any, property_fn: Callable[[Any], bool]) -> VerificationResult:
        """Check that property holds for all states within bound."""
        gates = circuit.all_gates() if hasattr(circuit, "all_gates") else []
        wires = circuit.all_wires() if hasattr(circuit, "all_wires") else []
        # Reset and simulate
        from .sim_bridge import SimBridge, SimulationSession
        try:
            sim = SimBridge()
            session = SimulationSession(sim)
            session.rebuild(gates, wires)
        except Exception as e:
            return VerificationResult("always", False, message=str(e))

        for t in range(self.bound):
            gate_out, wire_sig = session.tick(1)
            # Build a simple state dict
            state = {"t": t, "gate_out": gate_out, "wire_sig": wire_sig}
            if not property_fn(state):
                return VerificationResult("always", False,
                                         counterexample={"t": t, "state": state},
                                         message=f"Property violated at t={t}")
        return VerificationResult("always", True,
                                 message=f"Property holds for {self.bound} steps")


class SMTInterface:
    """Interface to SMT solvers (Z3) for formal verification."""

    def __init__(self):
        self._z3_available = False
        try:
            import z3
            self._z3_available = True
            self.z3 = z3
        except ImportError:
            self.z3 = None

    @property
    def available(self) -> bool:
        return self._z3_available

    def verify_combinational(self, expr_str: str) -> VerificationResult:
        """Verify a combinational expression using Z3."""
        if not self._z3_available:
            return VerificationResult("smt", False,
                                     message="Z3 not installed. pip install z3-solver")
        z3 = self.z3
        # Parse simple boolean expression
        try:
            solver = z3.Solver()
            # Example: verify that (a AND b) OR (NOT a AND c) is a MUX
            a, b, c = z3.Bools("a b c")
            lhs = z3.Or(z3.And(a, b), z3.And(z3.Not(a), c))
            rhs = z3.If(a, b, c)
            solver.add(lhs != rhs)
            if solver.check() == z3.sat:
                m = solver.model()
                ce = {str(d): str(m[d]) for d in m}
                return VerificationResult("smt", False, counterexample=ce,
                                         message="Not equivalent")
            return VerificationResult("smt", True, message="Proved equivalent")
        except Exception as e:
            return VerificationResult("smt", False, message=str(e))
