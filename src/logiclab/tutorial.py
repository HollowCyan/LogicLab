"""Interactive tutorial and quiz system for teaching digital logic."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class TutorialStep:
    title: str
    description: str
    circuit_factory: Callable | None = None
    highlight_gates: list[int] = field(default_factory=list)
    quiz: dict[str, Any] | None = None
    hint: str = ""


@dataclass
class Tutorial:
    name: str
    description: str
    steps: list[TutorialStep] = field(default_factory=list)
    difficulty: str = "beginner"  # beginner, intermediate, advanced


TUTORIALS: dict[str, Tutorial] = {}


def register_tutorial(t: Tutorial) -> None:
    TUTORIALS[t.name] = t


def get_tutorial(name: str) -> Tutorial | None:
    return TUTORIALS.get(name)


def list_tutorials() -> list[str]:
    return list(TUTORIALS.keys())


def _example_factory(name: str) -> Callable[[], Any]:
    """延迟导入示例库，避免模块级循环依赖。"""
    def build():
        from .ui.examples import EXAMPLES
        return EXAMPLES[name]()
    return build


# ---- Built-in tutorials ----
def _basic_gates_tutorial() -> Tutorial:
    t = Tutorial(
        name="基础逻辑门",
        description="学习 AND/OR/NOT/XOR 门的基本功能",
        difficulty="beginner",
    )
    t.steps.append(TutorialStep(
        title="与门 (AND)",
        description="与门：所有输入为 1 时输出 1，否则输出 0。",
        circuit_factory=lambda: ([
            {"type": 7, "x": 60, "y": 40, "value": "1"},
            {"type": 7, "x": 60, "y": 120, "value": "1"},
            {"type": 0, "x": 220, "y": 80},
            {"type": 8, "x": 380, "y": 80},
        ], [
            {"src": 0, "src_pin": 0, "dst": 2, "dst_pin": 0},
            {"src": 1, "src_pin": 0, "dst": 2, "dst_pin": 1},
            {"src": 2, "src_pin": 0, "dst": 3, "dst_pin": 0},
        ]),
        quiz={"question": "AND(1,0) = ?", "options": ["0", "1"], "answer": "0"},
        hint="与门需要所有输入都为 1 才输出 1",
    ))
    t.steps.append(TutorialStep(
        title="或门 (OR)",
        description="或门：任一输入为 1 时输出 1。",
        quiz={"question": "OR(0,0) = ?", "options": ["0", "1"], "answer": "0"},
    ))
    t.steps.append(TutorialStep(
        title="非门 (NOT)",
        description="非门：输出与输入相反。",
        quiz={"question": "NOT(1) = ?", "options": ["0", "1"], "answer": "1"},
    ))
    t.steps.append(TutorialStep(
        title="异或门 (XOR)",
        description="异或门：输入不同时输出 1。",
        quiz={"question": "XOR(1,1) = ?", "options": ["0", "1"], "answer": "0"},
    ))
    return t


def _combinational_tutorial() -> Tutorial:
    t = Tutorial(
        name="组合电路",
        description="半加器、全加器、2 选 1 等组合电路设计",
        difficulty="intermediate",
    )
    t.steps.append(TutorialStep(
        title="半加器",
        description="半加器由 XOR(和) 和 AND(进位) 组成。",
        circuit_factory=_example_factory("半加器"),
        quiz={"question": "半加器 A=1,B=1 时 C=?", "options": ["0", "1"], "answer": "1"},
        hint="两个 1 相加产生进位",
    ))
    t.steps.append(TutorialStep(
        title="全加器",
        description="全加器 = 两个半加器 + 一个或门(进位)。",
        circuit_factory=_example_factory("全加器"),
        quiz={"question": "全加器 A=1,B=1,Cin=1 时 S=?", "options": ["0", "1"], "answer": "1"},
        hint="三个 1 相加：和 1、进位 1",
    ))
    t.steps.append(TutorialStep(
        title="2 选 1 选择器",
        description="选择器依据 S 从 A/B 中选一路输出；S=0 选 A，S=1 选 B。",
        circuit_factory=_example_factory("2 选 1"),
        quiz={"question": "MUX A=0,B=1,S=1 时 Y=?", "options": ["0", "1"], "answer": "1"},
        hint="S=1 表示选择 B",
    ))
    return t


def _sequential_tutorial() -> Tutorial:
    t = Tutorial(
        name="时序电路",
        description="DFF、分频、计数器等时序电路",
        difficulty="advanced",
    )
    t.steps.append(TutorialStep(
        title="D 触发器",
        description="DFF 在时钟上升沿采样 D 输入：每个时钟周期 Q 更新为当时的 D。",
        circuit_factory=_example_factory("DFF 采样"),
        quiz={"question": "DFF 的 Q 在时钟上升沿更新为？", "options": ["D 的值", "Q 取反"], "answer": "D 的值"},
        hint="D 触发器的名字来自 Data",
    ))
    t.steps.append(TutorialStep(
        title="T 触发器 2 分频",
        description="DFF 的输出取反后接回 D，每个时钟周期翻转一次，输出频率为时钟的一半。",
        circuit_factory=_example_factory("T 触发器 2 分频"),
        quiz={"question": "T 触发器每来一个时钟周期输出翻转几次？", "options": ["1 次", "2 次"], "answer": "1 次"},
        hint="输入时钟 2 个周期 = 输出 1 个周期",
    ))
    t.steps.append(TutorialStep(
        title="4 位计数器",
        description="四个同步 DFF 加进位组合逻辑，每个时钟周期二进制加一，溢出回零。",
        circuit_factory=_example_factory("4 位计数器"),
        quiz={"question": "4 位计数器从 15 再加一会变成？", "options": ["0", "16"], "answer": "0"},
        hint="4 位只能表示 0..15",
    ))
    return t


def _truth_table_tutorial() -> Tutorial:
    t = Tutorial(
        name="真值表到电路",
        description="从真值表出发，经化简自动生成可仿真的电路",
        difficulty="intermediate",
    )
    t.steps.append(TutorialStep(
        title="认识真值表",
        description="真值表列出输入的所有组合及对应输出。n 个输入需要 2^n 行，缺一不可。",
        quiz={"question": "3 个输入的真值表需要多少行？", "options": ["6", "8"], "answer": "8"},
        hint="2^3 = 8",
    ))
    t.steps.append(TutorialStep(
        title="用卡诺图化简",
        description="LogicLab 的 synthesis.minimize 会把真值表化简为最简与或式，输出为 1 的最小项才参与化简。",
        quiz={"question": "化简后的电路与原真值表功能？", "options": ["完全相同", "可能不同"], "answer": "完全相同"},
        hint="化简只减少门数，不改变逻辑",
    ))
    t.steps.append(TutorialStep(
        title="载入 2-4 译码器",
        description="译码器把 2 位编码展开为 4 路输出，EN 为 0 时全部输出 0。",
        circuit_factory=_example_factory("2-4 译码器"),
        quiz={"question": "2-4 译码器 EN=0 时 Y0..Y3 是？", "options": ["全 0", "全 1"], "answer": "全 0"},
        hint="使能无效时输出被关闭",
    ))
    t.steps.append(TutorialStep(
        title="七段译码",
        description="BCD 到七段数码管的译码同样由真值表得到：4 位输入对应 a..g 七路输出。",
        circuit_factory=_example_factory("七段译码"),
        quiz={"question": "数码管显示数字 8 时点亮的段数是？", "options": ["7", "6"], "answer": "7"},
        hint="8 点亮全部七段",
    ))
    return t


# Register built-ins
register_tutorial(_basic_gates_tutorial())
register_tutorial(_combinational_tutorial())
register_tutorial(_sequential_tutorial())
register_tutorial(_truth_table_tutorial())


class ProgressTracker:
    """Track user progress through tutorials."""

    def __init__(self):
        self.completed_steps: dict[str, set] = {}
        self.quiz_scores: dict[str, int] = {}

    def mark_complete(self, tutorial: str, step_idx: int) -> None:
        self.completed_steps.setdefault(tutorial, set()).add(step_idx)

    def record_quiz(self, tutorial: str, score: int) -> None:
        self.quiz_scores[tutorial] = self.quiz_scores.get(tutorial, 0) + score

    def progress(self, tutorial: str, total_steps: int) -> float:
        done = len(self.completed_steps.get(tutorial, set()))
        return done / max(1, total_steps)

    def to_dict(self) -> dict[str, Any]:
        return {
            "completed": {k: list(v) for k, v in self.completed_steps.items()},
            "scores": self.quiz_scores,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProgressTracker:
        pt = cls()
        for k, v in data.get("completed", {}).items():
            pt.completed_steps[k] = set(v)
        pt.quiz_scores = data.get("scores", {})
        return pt
