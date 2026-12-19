"""Type protocols and abstractions for LogicLab."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Protocol, runtime_checkable


class GateType(IntEnum):
    G_AND = 0; G_OR = 1; G_NOT = 2; G_NAND = 3
    G_NOR = 4; G_XOR = 5; G_XNOR = 6
    G_IN = 7; G_OUT = 8; G_C0 = 9; G_C1 = 10
    G_DFF = 11; G_CLOCK = 12
    G_BUF = 13; G_PROBE = 14
    G_TRI = 15; G_MUX = 16; G_SR = 17; G_JK = 18; G_SEG7 = 19
    G_RAM4 = 20; G_COUNTER = 21; G_SHIFTER = 22; G_ALU = 23
    G_REGFILE = 24; G_DECODER = 25; G_ENCODER = 26


SIG_0, SIG_1, SIG_X, SIG_Z = 0, 1, 2, 3
SIG_TEXT: dict[int, str] = {0: "0", 1: "1", 2: "X", 3: "Z"}


@runtime_checkable
class Simulatable(Protocol):
    """Protocol for objects that can be simulated."""
    def evaluate(self) -> None: ...
    def tick(self, count: int = 1) -> None: ...
    def reset(self) -> None: ...


@runtime_checkable
class Serializable(Protocol):
    """Protocol for objects that can be serialized to/from dict."""
    def to_dict(self) -> dict[str, Any]: ...
    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Serializable: ...


@dataclass
class GateSpec:
    """Declarative gate specification for the plugin system."""
    gate_type: GateType
    label: str
    n_inputs: int = 0
    variadic: bool = False
    category: str = "logic"
    icon: str = ""
    tooltip: str = ""
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class WireSpec:
    src_gate: int
    src_pin: int
    dst_gate: int
    dst_pin: int


@dataclass
class CircuitSpec:
    """Full circuit description for import/export."""
    version: int = 3
    gates: list[GateSpec] = field(default_factory=list)
    wires: list[WireSpec] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
