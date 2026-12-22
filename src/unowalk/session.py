"""对局流程（纯逻辑，不依赖 pygame）：模式选择 → 选地图 → 打一局 → 结算。

- 单局模式：从 CANDIDATES 张候选地图里选 1 张，按标准配置（完整牌堆、15 回合）打一局，
  结算后回到模式选择。
- 爬塔模式：共 5 层，由易到难——回合数从 6 个增加到 16 个、地图从 9×9 长到 13×13、
  挖空从 10% 增加到 30%、牌堆逐层加入功能牌（加二 → 轮空 → 反转 → 万色 / 加四）、
  过关分数逐层提高。每层从 CANDIDATES 张候选地图里选 1 张，一局结束时的得分达到该层
  目标分就上到下一层，否则扣一条命并在本层重新选图；共 LIVES 条命，命用完这一轮爬塔结束，
  打完最高层即通关。各层得分累计为总分。
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from .game import ALL_KINDS, DRAW2, REVERSE, SKIP, Game
from .maps import GameMap, generate_map

MODE_SELECT, CHOOSE_MAP, PLAYING, RUN_ENDED, TOWER_OVER, TOWER_WON = (
    "mode_select", "choose_map", "playing", "run_ended", "tower_over", "tower_won")
SINGLE, TOWER = "single", "tower"

LIVES = 3
CANDIDATES = 3


@dataclass(frozen=True)
class FloorConfig:
    """一层（或单局模式）的配置。"""
    turns: int                          # 这一局的回合数
    map_size: tuple[int, int]
    hole_density: float                 # 地图挖空的比例
    kinds: frozenset[str]               # 牌堆里包含的功能牌（数字牌总是有）
    target: int | None                  # 过关分数；单局模式为 None


# 爬塔 5 层的梯度。目标分按每种配置各模拟几百局得出：取“能走就一直走、随机选步”这种打法的
# 得分分布，第 1–2 层约在 p10、第 3–4 层约在 p15–p25、第 5 层约在 p20——前面几乎必过，越往上越难。
FLOORS: tuple[FloorConfig, ...] = (
    FloorConfig(6, (9, 9), 0.10, frozenset(), 40),
    FloorConfig(8, (9, 9), 0.15, frozenset({DRAW2}), 70),
    FloorConfig(10, (11, 11), 0.20, frozenset({DRAW2, SKIP}), 90),
    FloorConfig(13, (11, 11), 0.25, frozenset({DRAW2, SKIP, REVERSE}), 110),
    FloorConfig(16, (13, 13), 0.30, ALL_KINDS, 220),
)
SINGLE_CONFIG = FloorConfig(15, (9, 9), 0.10, ALL_KINDS, None)


@dataclass(frozen=True)
class Level:
    map: GameMap
    target: int | None = None     # 爬塔模式的过关分数；单局模式为 None


@dataclass(frozen=True)
class RunResult:
    mode: str
    floor: int
    score: int
    target: int | None
    passed: bool | None           # 爬塔模式：是否达标；单局模式为 None


class Session:
    def __init__(self, seed: int | None = None) -> None:
        self.rng = random.Random(seed)
        self.state = MODE_SELECT
        self.mode: str | None = None
        self.floor = 0
        self.lives = LIVES
        self.total = 0
        self.config: FloorConfig | None = None
        self.levels: list[Level] = []
        self.level: Level | None = None
        self.game: Game | None = None
        self.result: RunResult | None = None

    def choose_mode(self, mode: str) -> None:
        if self.state != MODE_SELECT or mode not in (SINGLE, TOWER):
            raise ValueError(f"cannot choose mode {mode!r} in state {self.state!r}")
        self.mode = mode
        self.floor = 1
        self.lives = LIVES
        self.total = 0
        self.result = None
        self._offer_levels()

    @property
    def floor_config(self) -> FloorConfig:
        return SINGLE_CONFIG if self.mode == SINGLE else FLOORS[self.floor - 1]

    def _offer_levels(self) -> None:
        """按当前这一层的配置生成一批候选地图，进入选地图。"""
        cfg = self.floor_config
        self.config = cfg
        self.levels = [
            Level(generate_map(self.rng, *cfg.map_size, cfg.hole_density), cfg.target)
            for _ in range(CANDIDATES)
        ]
        self.game = None
        self.state = CHOOSE_MAP

    def choose_level(self, index: int) -> None:
        if self.state != CHOOSE_MAP or not 0 <= index < len(self.levels):
            raise ValueError(f"cannot choose level {index!r} in state {self.state!r}")
        self._start(self.levels[index])

    def _start(self, level: Level) -> None:
        cfg = self.config
        self.level = level
        self.game = Game(seed=self.rng.randrange(1 << 30), game_map=level.map,
                         turn_limit=cfg.turns, kinds=cfg.kinds)
        self.state = PLAYING

    def restart_run(self) -> None:
        """同一张地图从头打这一局。"""
        if self.state == PLAYING:
            self._start(self.level)

    def settle(self) -> None:
        """一局的回合用完之后调用：算出这一局的结果，进入结算画面。"""
        game = self.game
        if self.state != PLAYING or game is None or not game.finished:
            return
        score = game.score
        if self.mode == SINGLE:
            self.result = RunResult(SINGLE, 1, score, None, None)
        else:
            passed = score >= self.level.target
            self.result = RunResult(TOWER, self.floor, score, self.level.target, passed)
            if passed:
                self.total += score
            else:
                self.lives -= 1
        self.state = RUN_ENDED

    def confirm_result(self) -> None:
        """结算画面按 R / 空格之后：决定去选下一张地图、通关还是结束。"""
        if self.state != RUN_ENDED:
            return
        if self.mode == SINGLE:
            self.to_mode_select()
        elif self.result.passed:
            if self.floor == len(FLOORS):
                self.state = TOWER_WON
            else:
                self.floor += 1
                self._offer_levels()
        elif self.lives == 0:
            self.state = TOWER_OVER
        else:
            self._offer_levels()

    def to_mode_select(self) -> None:
        self.state = MODE_SELECT
        self.mode = None
        self.config = None
        self.levels = []
        self.level = None
        self.game = None
        self.result = None
