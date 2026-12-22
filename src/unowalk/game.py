"""unowalk 的纯规则层：一局（一关）的规则，不依赖 pygame，可以直接在终端里跑和测试。

- 地图由 maps.generate_map 生成：矩形棋盘上挖掉一些格子，玩家从起点出发。
- 一个回合内可以连续打手牌走路：打出一张牌 = 走一步。每张牌得 SCORE_PER_CARD 分，
  并且一回合里第 k 张牌额外多得 (k - 1) // COMBO_TIER_STEPS 分（combo 加成）。
  能不能走看牌的类型：
  - 数字牌：走向相邻格里颜色相同或数字相同的；
  - 轮空：带颜色没数字，只能走向同色格。紧挨着的是镂空时，可以越过整片镂空落到对面
    第一个可走格（同样要同色）；方向上没有镂空时就和普通牌一样走一格；
  - 加二：带颜色没数字，只能走向同色格；
  - 万色 / 加四：没有颜色，任意相邻格都能走；
  - 反转：带颜色，只有脚下格子的颜色和它相同时才能打出；打出后跳回上一步的位置，
    回合一开始打出则原地不动。
  除反转往回跳之外，任何牌都不能走回本回合走过的格子（走过的格子会变暗，
  参考白夜极光的连线）；跳回去的那一格也不会复原，仍然是走过的状态。
- 功能牌的效果（打出之后立刻生效）：
  - 加二 / 加四：立刻从牌堆摸 2 / 4 张（牌堆不够就有多少摸多少），当回合可以接着用。
- 结束回合时依次：
  1. 随机弃牌到手牌只剩 KEEP_ON_TURN_END 张，防止囤牌攒一波；
  2. 摸牌：固定 BASE_DRAW 张 + combo 加成（本回合每连满 COMBO_TIER_STEPS 步
     多摸 COMBO_BONUS_PER_TIER 张，最多多摸 COMBO_MAX_BONUS 张）；
  3. 本回合走过的所有格子原地刷新成新的随机颜色和数字。
- 牌堆是 UNO 标准牌堆，共 108 张：每种颜色一张 0、1–9 各两张、轮空 / 反转 / 加二
  各两张，万色和加四各 4 张；可以用 kinds 只保留其中几种功能牌（数字牌总是有）。
  牌堆摸完后把弃牌堆洗牌变成新的牌堆，所以不会因为没牌而停。
- 一局共 turn_limit 个回合（默认 TURN_LIMIT），回合用完这一局就结束（finished）。
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from .maps import GameMap, generate_map

TURN_LIMIT = 15                                 # 单局模式的回合数
DEFAULT_MAP_SIZE = (9, 9)
DEFAULT_HOLE_DENSITY = 0.1
COLOR_COUNT = 4
NUMBER_COUNT = 10
START_HAND = 8
BASE_DRAW = 3
COMBO_TIER_STEPS = 3
COMBO_BONUS_PER_TIER = 2
COMBO_MAX_BONUS = 6
KEEP_ON_TURN_END = 2
SCORE_PER_CARD = 1

NUMBER, DRAW2, DRAW4, WILD, SKIP, REVERSE = "number", "draw2", "draw4", "wild", "skip", "reverse"
DRAW_COUNT = {DRAW2: 2, DRAW4: 4}
ALL_KINDS = frozenset({SKIP, REVERSE, DRAW2, WILD, DRAW4})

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
    reshuffled: bool           # 本次摸牌中是否发生过“弃牌堆洗成新牌堆”

    @property
    def total(self) -> int:
        """本回合应摸的张数（固定 + combo）。"""
        return BASE_DRAW + self.bonus


def build_deck(kinds: frozenset[str] = ALL_KINDS) -> list[Card]:
    """UNO 标准牌堆，共 108 张（未洗）。kinds 限定包含哪些功能牌，数字牌总是有。"""
    cards = [
        Card(color, number)
        for color in range(COLOR_COUNT)
        for number in range(NUMBER_COUNT)
        for _ in range(1 if number == 0 else 2)
    ]
    for color in range(COLOR_COUNT):
        for kind in (SKIP, REVERSE, DRAW2):
            if kind in kinds:
                cards += [Card(color, None, kind)] * 2
    for kind in (WILD, DRAW4):
        if kind in kinds:
            cards += [Card(None, None, kind)] * 4
    return cards


class Game:
    def __init__(self, seed: int | None = None, game_map: GameMap | None = None,
                 turn_limit: int = TURN_LIMIT, kinds: frozenset[str] = ALL_KINDS) -> None:
        self.rng = random.Random(seed)
        rng = self.rng
        self.map = game_map if game_map is not None else generate_map(rng, *DEFAULT_MAP_SIZE, DEFAULT_HOLE_DENSITY)
        self.turn_limit = turn_limit
        self.kinds = frozenset(kinds)
        self.board: list[list[Tile | None]] = [
            [self._random_tile() if self.map.is_open(x, y) else None for x in range(self.map.width)]
            for y in range(self.map.height)
        ]
        self.deck = build_deck(self.kinds)
        rng.shuffle(self.deck)
        self.discard: list[Card] = []
        self.hand: list[Card] = []
        self.pos = self.map.start
        self.path: list[tuple[int, int]] = [self.pos]      # 本回合依次待过的位置
        self.walked: set[tuple[int, int]] = {self.pos}     # 本回合走过的格子，不能再进去
        self.score = 0
        self.turn = 1
        self.steps = 0
        self.finished = False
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

    def _draw_cards(self, count: int) -> tuple[int, bool]:
        """从牌堆摸 count 张加到手牌末尾；牌堆空了就把弃牌堆洗成新牌堆。
        返回 (实际摸到的张数, 是否发生过重洗)。"""
        drawn = 0
        reshuffled = False
        for _ in range(count):
            if not self.deck:
                if not self.discard:
                    break
                self.deck, self.discard = self.discard, []
                self.rng.shuffle(self.deck)
                reshuffled = True
            self.hand.append(self.deck.pop())
            drawn += 1
        return drawn, reshuffled

    def in_bounds(self, x: int, y: int) -> bool:
        """(x, y) 是否在地图的可走区域内（被挖掉的格子不算）。"""
        return self.map.is_open(x, y)

    @property
    def prev_pos(self) -> tuple[int, int]:
        """上一步的位置；本回合还没动过就是当前位置。"""
        return self.path[-2] if len(self.path) >= 2 else self.pos

    def is_passed(self, x: int, y: int) -> bool:
        """走过并离开过的格子（画面上变暗），包括反转跳回去之后站着的那一格。"""
        return (x, y) in self.path[:-1]

    def target(self, direction: str) -> tuple[int, int] | None:
        """沿 direction 的相邻一格（STAY 是原地），出界或被挖掉返回 None。"""
        if direction == STAY:
            return self.pos
        dx, dy = DIRS[direction]
        x, y = self.pos[0] + dx, self.pos[1] + dy
        return (x, y) if self.in_bounds(x, y) else None

    def landing(self, card: Card, direction: str) -> tuple[int, int] | None:
        """打出 card 朝 direction 走之后会落在哪一格（不管走没走过、颜色对不对）。
        轮空牌紧挨着镂空时可以越过整片镂空，落到对面第一个可走格；其他牌只走一格。"""
        if direction == STAY:
            return self.pos
        dx, dy = DIRS[direction]
        x, y = self.pos[0] + dx, self.pos[1] + dy
        while 0 <= x < self.map.width and 0 <= y < self.map.height:
            if self.map.is_open(x, y):
                return (x, y)
            if card.kind != SKIP:
                return None
            x, y = x + dx, y + dy
        return None

    def tile_at(self, x: int, y: int) -> Tile:
        return self.board[y][x]

    def reverse_dirs(self) -> list[str]:
        """反转牌打出的“方向”：上一步的位置在哪个方向就朝哪里（跳过镂空也一样），原地则是 STAY。"""
        prev = self.prev_pos
        step = (0 if prev[0] == self.pos[0] else (1 if prev[0] > self.pos[0] else -1),
                0 if prev[1] == self.pos[1] else (1 if prev[1] > self.pos[1] else -1))
        if step == (0, 0):
            return [STAY]
        return [name for name, d in DIRS.items() if d == step]

    def can_play(self, card: Card, direction: str) -> bool:
        """这张牌能不能朝 direction 打出：落点必须是没走过的格子，并且牌和落点的格子对得上。"""
        if direction != STAY and direction not in DIRS:
            return False
        if card.kind == REVERSE:
            # 脚下格子的颜色要和反转牌相同，然后跳回上一步（或原地）
            return (self.tile_at(*self.pos).color == card.color
                    and direction in self.reverse_dirs())
        if direction == STAY:
            return False
        landing = self.landing(card, direction)
        if landing is None or landing in self.walked:
            return False
        tile = self.tile_at(*landing)
        if card.wild:
            return True
        return card.color == tile.color or card.number == tile.number

    def legal_dirs(self, card: Card) -> list[str]:
        return [d for d in (*DIRS, STAY) if self.can_play(card, d)]

    def has_any_move(self) -> bool:
        return any(self.legal_dirs(card) for card in self.hand)

    def move(self, hand_index: int, direction: str) -> bool:
        """打出 hand[hand_index] 朝 direction 走一步，并计分、结算这张牌的效果；
        不合法则什么都不做并返回 False。"""
        if self.finished or not 0 <= hand_index < len(self.hand):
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
            self.pos = self.landing(card, direction)
        self.path.append(self.pos)
        self.walked.add(self.pos)
        # 第 k 张牌（k = steps + 1）：基础分 + combo 加成
        self.score += SCORE_PER_CARD + self.steps // COMBO_TIER_STEPS
        self.steps += 1
        self._draw_cards(card.draw_count)
        return True

    @staticmethod
    def combo_bonus(steps: int) -> int:
        return min(steps // COMBO_TIER_STEPS * COMBO_BONUS_PER_TIER, COMBO_MAX_BONUS)

    def end_turn(self) -> TurnResult:
        """结算本回合：随机弃牌 → 按 combo 摸牌 → 刷新走过的格子，然后进入下一回合。
        一局已经结束（回合用完）时再调用没有任何效果。"""
        if self.finished:
            return self.last_turn
        steps = self.steps
        # 随机留下几张，其余进弃牌堆（保留手牌原有顺序）
        hand = self.hand
        keep = set(self.rng.sample(range(len(hand)), min(KEEP_ON_TURN_END, len(hand))))
        self.hand = [card for i, card in enumerate(hand) if i in keep]
        self.discard.extend(card for i, card in enumerate(hand) if i not in keep)
        discarded = len(hand) - len(self.hand)
        bonus = self.combo_bonus(steps)
        drawn, reshuffled = self._draw_cards(BASE_DRAW + bonus)
        # 走过的格子原地换成新的随机格子；没动过就不刷新
        if steps:
            for x, y in self.walked:
                self.board[y][x] = self._random_tile()
        self.path = [self.pos]
        self.walked = {self.pos}
        self.steps = 0
        self.turn += 1
        if self.turn > self.turn_limit:
            self.finished = True
        result = TurnResult(steps=steps, bonus=bonus, drawn=drawn, discarded=discarded,
                            reshuffled=reshuffled)
        self.last_turn = result
        return result
