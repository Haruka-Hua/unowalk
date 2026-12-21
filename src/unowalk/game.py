"""unowalk 的纯规则层：不依赖 pygame，可以直接在终端里跑和测试。

玩法（最简版）：
- 棋盘 9×9，每格有颜色（4 色）和数字（0–9），玩家从中心出发。
- 一个回合内可以连续打手牌走路：打出一张牌 = 走一步，每步得 POINTS_PER_STEP 分，
  也计入 combo 步数。能不能走看牌的类型：
  - 数字牌：走向相邻格里颜色相同或数字相同的；
  - 轮空 / 加二：带颜色没数字，只能走向同色格；
  - 万色 / 加四：没有颜色，任意相邻格都能走；
  - 反转：带颜色，只有脚下格子的颜色和它相同时才能打出；打出后跳回上一步的位置，
    回合一开始打出则原地不动。
  除反转往回跳之外，任何牌都不能走回本回合走过的格子（走过的格子会变暗，
  参考白夜极光的连线）；跳回去的那一格也不会复原，仍然是走过的状态。
- 功能牌的效果（打出之后立刻生效）：
  - 加二 / 加四：立刻从牌堆摸 2 / 4 张（牌堆不够就有多少摸多少），当回合可以接着用；
  - 轮空：走过的那个格子被锁定颜色，下一次刷新只换数字、不换颜色。
- 结束回合时依次：
  1. 随机弃牌到手牌只剩 KEEP_ON_TURN_END 张，防止囤牌攒一波；
  2. 摸牌：固定 BASE_DRAW 张 + combo 加成（本回合每连满 COMBO_TIER_STEPS 步
     多摸 COMBO_BONUS_PER_TIER 张，最多多摸 COMBO_MAX_BONUS 张）；
  3. 本回合走过的所有格子原地刷新成新的随机颜色和数字（被轮空锁定的只换数字）。
- 牌堆是 UNO 标准牌堆，共 108 张：每种颜色一张 0、1–9 各两张、轮空 / 反转 / 加二
  各两张，万色和加四各 4 张；摸完后不重洗。
  回合由玩家自己结束；回合结算摸完牌后仍然无牌可走即游戏结束。
"""

from __future__ import annotations

import random
from dataclasses import dataclass

BOARD_SIZE = 9
COLOR_COUNT = 4
NUMBER_COUNT = 10
START_HAND = 8
BASE_DRAW = 3
COMBO_TIER_STEPS = 3
COMBO_BONUS_PER_TIER = 2
COMBO_MAX_BONUS = 6
KEEP_ON_TURN_END = 2
POINTS_PER_STEP = 1

NUMBER, DRAW2, DRAW4, WILD, SKIP, REVERSE = "number", "draw2", "draw4", "wild", "skip", "reverse"
DRAW_COUNT = {DRAW2: 2, DRAW4: 4}

UP, DOWN, LEFT, RIGHT = "up", "down", "left", "right"
DIRS: dict[str, tuple[int, int]] = {UP: (0, -1), DOWN: (0, 1), LEFT: (-1, 0), RIGHT: (1, 0)}
STAY = "stay"                                 # 反转牌在回合一开始打出时的“方向”


@dataclass(frozen=True)
class Card:
    color: int | None          # 万色 / 加四没有颜色
    number: int | None         # 功能牌没有数字
    kind: str = NUMBER

    @property
    def wild(self) -> bool:
        return self.kind in (WILD, DRAW4)

    @property
    def draw_count(self) -> int:
        return DRAW_COUNT.get(self.kind, 0)


@dataclass(frozen=True)
class Tile:
    color: int
    number: int


@dataclass(frozen=True)
class TurnResult:
    steps: int
    bonus: int
    drawn: int
    discarded: int

    @property
    def total(self) -> int:
        """本回合应摸的张数（固定 + combo）；牌堆不够时实际只摸到 drawn 张。"""
        return BASE_DRAW + self.bonus


def build_deck() -> list[Card]:
    """UNO 标准牌堆，共 108 张（未洗）。"""
    cards = [
        Card(color, number)
        for color in range(COLOR_COUNT)
        for number in range(NUMBER_COUNT)
        for _ in range(1 if number == 0 else 2)
    ]
    for color in range(COLOR_COUNT):
        cards += [Card(color, None, SKIP)] * 2
        cards += [Card(color, None, REVERSE)] * 2
        cards += [Card(color, None, DRAW2)] * 2
    cards += [Card(None, None, WILD)] * 4
    cards += [Card(None, None, DRAW4)] * 4
    return cards


class Game:
    def __init__(self, seed: int | None = None) -> None:
        self.rng = random.Random(seed)
        rng = self.rng
        self.board = [
            [self._random_tile() for _ in range(BOARD_SIZE)]
            for _ in range(BOARD_SIZE)
        ]
        self.deck = build_deck()
        rng.shuffle(self.deck)
        self.discard: list[Card] = []
        self.hand: list[Card] = []
        self.pos = (BOARD_SIZE // 2, BOARD_SIZE // 2)
        self.path: list[tuple[int, int]] = [self.pos]      # 本回合依次待过的位置
        self.walked: set[tuple[int, int]] = {self.pos}     # 本回合走过的格子，不能再进去
        self.locked: set[tuple[int, int]] = set()          # 被轮空锁定了颜色的格子
        self.score = 0
        self.turn = 1
        self.steps = 0
        self.over = False
        self.last_turn: TurnResult | None = None
        # 起手必须至少有一张能走，否则放回牌堆重洗重发
        while True:
            self.hand = []
            self._draw_cards(START_HAND)
            if self.has_any_move():
                break
            self.deck.extend(self.hand)
            rng.shuffle(self.deck)

    def _random_tile(self) -> Tile:
        return Tile(self.rng.randrange(COLOR_COUNT), self.rng.randrange(NUMBER_COUNT))

    def _draw_cards(self, count: int) -> int:
        """从牌堆摸 count 张加到手牌末尾（不够就有多少摸多少），返回实际摸到的张数。"""
        drawn = 0
        for _ in range(count):
            if not self.deck:
                break
            self.hand.append(self.deck.pop())
            drawn += 1
        return drawn

    @staticmethod
    def in_bounds(x: int, y: int) -> bool:
        return 0 <= x < BOARD_SIZE and 0 <= y < BOARD_SIZE

    @property
    def prev_pos(self) -> tuple[int, int]:
        """上一步的位置；本回合还没动过就是当前位置。"""
        return self.path[-2] if len(self.path) >= 2 else self.pos

    def is_passed(self, x: int, y: int) -> bool:
        """走过并离开过的格子（画面上变暗），包括反转跳回去之后站着的那一格。"""
        return (x, y) in self.path[:-1]

    def target(self, direction: str) -> tuple[int, int] | None:
        """沿 direction 走一格后的坐标（STAY 是原地），出界返回 None。"""
        if direction == STAY:
            return self.pos
        dx, dy = DIRS[direction]
        x, y = self.pos[0] + dx, self.pos[1] + dy
        return (x, y) if self.in_bounds(x, y) else None

    def tile_at(self, x: int, y: int) -> Tile:
        return self.board[y][x]

    def reverse_dirs(self) -> list[str]:
        """反转牌打出的“方向”：跳回上一步就是朝那个方向，原地则是 STAY。"""
        prev = self.prev_pos
        if prev == self.pos:
            return [STAY]
        delta = (prev[0] - self.pos[0], prev[1] - self.pos[1])
        return [name for name, d in DIRS.items() if d == delta]

    def can_play(self, card: Card, direction: str) -> bool:
        """这张牌能不能朝 direction 打出。"""
        if direction != STAY and direction not in DIRS:
            return False
        if card.kind == REVERSE:
            # 脚下格子的颜色要和反转牌相同，然后跳回上一步（或原地）
            return (self.tile_at(*self.pos).color == card.color
                    and direction in self.reverse_dirs())
        if direction == STAY:
            return False
        target = self.target(direction)
        if target is None or target in self.walked:
            return False
        tile = self.tile_at(*target)
        if card.wild:
            return True
        return card.color == tile.color or card.number == tile.number

    def legal_dirs(self, card: Card) -> list[str]:
        return [d for d in (*DIRS, STAY) if self.can_play(card, d)]

    def has_any_move(self) -> bool:
        return any(self.legal_dirs(card) for card in self.hand)

    def move(self, hand_index: int, direction: str) -> bool:
        """打出 hand[hand_index] 朝 direction 走一步，并结算这张牌的效果；
        不合法则什么都不做并返回 False。"""
        if self.over or not 0 <= hand_index < len(self.hand):
            return False
        if direction != STAY and direction not in DIRS:
            return False
        card = self.hand[hand_index]
        if not self.can_play(card, direction):
            return False
        del self.hand[hand_index]
        self.discard.append(card)
        if card.kind == REVERSE:
            self.pos = self.prev_pos           # 跳回上一步；回合一开始就是原地
        else:
            self.pos = self.target(direction)
        self.path.append(self.pos)
        self.walked.add(self.pos)
        self.score += POINTS_PER_STEP
        self.steps += 1
        self._draw_cards(card.draw_count)
        if card.kind == SKIP:
            self.locked.add(self.pos)
        return True

    @staticmethod
    def combo_bonus(steps: int) -> int:
        return min(steps // COMBO_TIER_STEPS * COMBO_BONUS_PER_TIER, COMBO_MAX_BONUS)

    def end_turn(self) -> TurnResult:
        """结算本回合：随机弃牌 → 按 combo 摸牌 → 刷新走过的格子，然后进入下一回合。"""
        steps = self.steps
        # 随机留下几张，其余进弃牌堆（保留手牌原有顺序）
        hand = self.hand
        keep = set(self.rng.sample(range(len(hand)), min(KEEP_ON_TURN_END, len(hand))))
        self.hand = [card for i, card in enumerate(hand) if i in keep]
        self.discard.extend(card for i, card in enumerate(hand) if i not in keep)
        discarded = len(hand) - len(self.hand)
        bonus = self.combo_bonus(steps)
        drawn = self._draw_cards(BASE_DRAW + bonus)
        # 走过的格子原地换成新的随机格子；没动过就不刷新；被轮空锁定的只换数字
        if steps:
            for x, y in self.walked:
                color = self.board[y][x].color if (x, y) in self.locked else self.rng.randrange(COLOR_COUNT)
                self.board[y][x] = Tile(color, self.rng.randrange(NUMBER_COUNT))
        self.locked.clear()
        self.path = [self.pos]
        self.walked = {self.pos}
        self.steps = 0
        self.turn += 1
        result = TurnResult(steps=steps, bonus=bonus, drawn=drawn, discarded=discarded)
        self.last_turn = result
        if not self.has_any_move():
            self.over = True
        return result
