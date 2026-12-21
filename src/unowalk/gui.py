"""unowalk 的 Pygame 界面层：像素终端风的字符网格，画面上只有棋盘和手牌。

不含任何文字说明：
- 格子 = 该颜色的暗色底 + 同色的 5×7 点阵数字；本回合走过并离开的格子变暗
  （反转跳回去之后站着的那一格也是暗的）；被轮空锁定的格子左上角有一个白色小方块；
- 玩家所在格用白色光标框标出；选中手牌能走到的格子在底部有一条白色光标横线
  （反转牌在回合一开始打出时，横线标在玩家自己脚下）；
- 手牌 = 带边框的小方格：数字牌是点阵数字；轮空是圆圈加斜线；反转是双向箭头；
  加二 / 加四是点阵的 +2 / +4（加四没有颜色，用白字加一条四色条表示万色）；
  万色是四色方块；选中的牌用白色光标框标出；
- 左上角只有得分数字；游戏结束时整个画面变暗。

操作：点手牌或按数字键选中（1–9 对应第 1–9 张，0 对应第 10 张），
方向键 / WASD 或点击目标格移动（原地打出的反转牌按任意方向键即可）；
空格 / 回车结束回合；R 重开；Esc 退出。
"""

from __future__ import annotations

import pygame

from .game import BOARD_SIZE, DRAW2, DRAW4, NUMBER, REVERSE, SKIP, STAY, WILD, Game

WIDTH, HEIGHT = 572, 692
MARGIN = 16
PIXEL = 7                                   # 点阵里一个点的边长（px）
ICON = 4                                    # 功能牌图标 / 标签的点边长（px）
CELL = 60                                   # 棋盘格边长
BOARD_X, BOARD_Y = MARGIN, 40
CARD_W, CARD_H = 56, 72
HAND_Y = HEIGHT - MARGIN - CARD_H

BG = (14, 16, 20)
GRID = (38, 41, 48)
WHITE = (235, 237, 242)
NEUTRAL = (128, 132, 142)                   # 没有颜色的牌（万色 / 加四）
SCORE_COLOR = (130, 134, 142)
COLORS = [(235, 85, 80), (240, 200, 70), (90, 200, 110), (90, 150, 240)]
DIM = 0.3                                   # 走过的格子的亮度

# 点阵字形，# 表示点亮。数字和加号是 5×7，轮空（圆圈加斜线）和反转（双向箭头）是 9×9
DIGITS = {
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11111", "00010", "00100", "00010", "00001", "10001", "01110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
}
PLUS = (".....", "..#..", "..#..", "#####", "..#..", "..#..", ".....")
SKIP_ICON = (
    "..#####..",
    ".#.....#.",
    "#....##.#",
    "#...##..#",
    "#..##...#",
    "#.##....#",
    "###.....#",
    ".#.....#.",
    "..#####..",
)
REVERSE_ICON = (
    "......#..",
    ".......#.",
    "#########",
    ".......#.",
    "..#...#..",
    ".#.......",
    "#########",
    ".#.......",
    "..#......",
)

KEY_DIRS = {
    pygame.K_UP: "up", pygame.K_w: "up",
    pygame.K_DOWN: "down", pygame.K_s: "down",
    pygame.K_LEFT: "left", pygame.K_a: "left",
    pygame.K_RIGHT: "right", pygame.K_d: "right",
}
DELTA_TO_DIR = {(0, -1): "up", (0, 1): "down", (-1, 0): "left", (1, 0): "right"}
# 数字键选牌：主键盘和小键盘的 1–9、0 都算
NUMBER_KEYS = {getattr(pygame, f"K_{n}"): n for n in range(10)}
NUMBER_KEYS.update({getattr(pygame, f"K_KP{n}"): n for n in range(10)})

_glyph_cache: dict[tuple[tuple[str, ...], tuple[int, ...], int], pygame.Surface] = {}


def _scale(color: tuple[int, int, int], k: float) -> tuple[int, ...]:
    return tuple(min(255, round(c * k)) for c in color)


def _glyph(bitmap: tuple[str, ...], color: tuple[int, ...], pixel: int) -> pygame.Surface:
    """把一个点阵字形画到透明 Surface 上并缓存。"""
    key = (bitmap, color, pixel)
    if key not in _glyph_cache:
        surface = pygame.Surface((len(bitmap[0]) * pixel, len(bitmap) * pixel), pygame.SRCALPHA)
        for dy, row in enumerate(bitmap):
            for dx, bit in enumerate(row):
                if bit in "#1":
                    pygame.draw.rect(surface, color, (dx * pixel, dy * pixel, pixel, pixel))
        _glyph_cache[key] = surface
    return _glyph_cache[key]


class App:
    """持有窗口和一局 Game，负责绘制与事件分发。"""

    screen: pygame.Surface
    game: Game
    selected: int | None

    def __init__(self, game: Game | None = None) -> None:
        pygame.init()
        self.screen = pygame.display.set_mode((WIDTH, HEIGHT))
        pygame.display.set_caption("unowalk")
        self.hand_rects: list[pygame.Rect] = []   # draw() 里更新，供点击命中
        if game is None:
            self.new_game()
        else:
            self.game, self.selected = game, None

    def new_game(self) -> None:
        self.game = Game()
        self.selected = None

    # ---------- 绘制 ----------

    def draw(self) -> None:
        screen = self.screen
        screen.fill(BG)
        self._draw_score()
        self._draw_board()
        self._draw_hand()
        if self.game.over:
            overlay = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
            overlay.fill((8, 9, 12, 175))
            screen.blit(overlay, (0, 0))
            self._draw_score()
        pygame.display.flip()

    def _draw_box(self, rect: pygame.Rect, color: tuple[int, int, int],
                  brightness: float = 1.0) -> None:
        """一个“终端格子”：暗色底 + 1px 边线。"""
        screen = self.screen
        pygame.draw.rect(screen, _scale(color, 0.22 * brightness), rect)
        pygame.draw.rect(screen, GRID, rect, 1)

    def _blit_glyph(self, rect: pygame.Rect, bitmap: tuple[str, ...],
                    color: tuple[int, ...], pixel: int, dx: int = 0, dy: int = 0) -> None:
        img = _glyph(bitmap, color, pixel)
        self.screen.blit(img, img.get_rect(center=(rect.centerx + dx, rect.centery + dy)))

    def _draw_score(self) -> None:
        x = MARGIN
        for ch in str(self.game.score):
            img = _glyph(DIGITS[ch], SCORE_COLOR, 3)
            self.screen.blit(img, (x, 10))
            x += img.get_width() + 6

    def _tile_rect(self, x: int, y: int) -> pygame.Rect:
        return pygame.Rect(BOARD_X + x * CELL, BOARD_Y + y * CELL, CELL, CELL)

    def _draw_board(self) -> None:
        screen, game = self.screen, self.game
        playable = set()
        if not game.over and self.selected is not None and self.selected < len(game.hand):
            playable = {game.target(d) for d in game.legal_dirs(game.hand[self.selected])}
        for y in range(BOARD_SIZE):
            for x in range(BOARD_SIZE):
                rect = self._tile_rect(x, y)
                tile = game.board[y][x]
                dim = game.is_passed(x, y)
                base = COLORS[tile.color]
                self._draw_box(rect, base, DIM if dim else 1.0)
                self._blit_glyph(rect, DIGITS[str(tile.number)], _scale(base, DIM if dim else 1.0), PIXEL)
                if (x, y) in game.locked:
                    # 被轮空锁定颜色的格子：左上角的白色小方块
                    pygame.draw.rect(screen, WHITE, (rect.left + 6, rect.top + 6, 6, 6))
                if (x, y) == game.pos:
                    pygame.draw.rect(screen, WHITE, rect.inflate(-4, -4), 2)
                if (x, y) in playable:
                    # 可走的目标格：底部的白色光标横线
                    pygame.draw.rect(screen, WHITE, (rect.centerx - 18, rect.bottom - 12, 36, 4))

    def _draw_card(self, rect: pygame.Rect, card) -> None:
        base = COLORS[card.color] if card.color is not None else NEUTRAL
        self._draw_box(rect, base)
        if card.kind == NUMBER:
            self._blit_glyph(rect, DIGITS[str(card.number)], base, PIXEL)
        elif card.kind == SKIP:
            self._blit_glyph(rect, SKIP_ICON, base, ICON)
        elif card.kind == REVERSE:
            self._blit_glyph(rect, REVERSE_ICON, base, ICON)
        elif card.kind == WILD:
            cx, cy = rect.center
            for i, color in enumerate(COLORS):
                pygame.draw.rect(self.screen, color,
                                 (cx - 18 + i % 2 * 20, cy - 18 + i // 2 * 20, 16, 16))
        else:  # 加二 / 加四：点阵的 +2 / +4
            color = base if card.kind == DRAW2 else WHITE
            self._blit_glyph(rect, PLUS, color, ICON, dx=-12, dy=-4)
            self._blit_glyph(rect, DIGITS[str(card.draw_count)], color, ICON, dx=12, dy=-4)
            if card.kind == DRAW4:
                for i, c in enumerate(COLORS):   # 四色条：表示这是万色牌
                    pygame.draw.rect(self.screen, c, (rect.centerx - 24 + i * 12, rect.bottom - 13, 12, 6))

    def _draw_hand(self) -> None:
        self.hand_rects = []
        hand = self.game.hand
        # 正常间距放不下就收紧步长，保证最后一张整牌不出右边界
        avail = WIDTH - 2 * MARGIN
        loose = CARD_W + 8
        step = loose if len(hand) * loose - 8 <= avail else (avail - CARD_W) / (len(hand) - 1)
        for i, card in enumerate(hand):
            rect = pygame.Rect(MARGIN + round(i * step), HAND_Y, CARD_W, CARD_H)
            self._draw_card(rect, card)
            if i == self.selected:
                pygame.draw.rect(self.screen, WHITE, rect.inflate(-4, -4), 2)
            self.hand_rects.append(rect)

    # ---------- 事件 ----------

    def handle_event(self, event) -> bool:
        """处理一个事件；返回 False 表示要退出。"""
        if event.type == pygame.QUIT:
            return False
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                return False
            if event.key == pygame.K_r:
                self.new_game()
            elif not self.game.over:
                if event.key in (pygame.K_SPACE, pygame.K_RETURN):
                    self._end_turn()
                elif event.key in KEY_DIRS:
                    self._try_move(KEY_DIRS[event.key])
                elif event.key in NUMBER_KEYS:
                    self._select_slot(NUMBER_KEYS[event.key])
        elif (event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
              and not self.game.over):
            self._on_click(event.pos)
        return True

    def _on_click(self, pos: tuple[int, int]) -> None:
        # 手牌允许重叠，从最上层（后画的）往回找命中
        for i in range(len(self.hand_rects) - 1, -1, -1):
            if self.hand_rects[i].collidepoint(pos):
                self.selected = None if self.selected == i else i
                return
        # 点棋盘：按被点格与玩家位置的相对位置换算方向（点自己脚下 = 原地）
        x, y = (pos[0] - BOARD_X) // CELL, (pos[1] - BOARD_Y) // CELL
        if 0 <= x < BOARD_SIZE and 0 <= y < BOARD_SIZE:
            delta = (x - self.game.pos[0], y - self.game.pos[1])
            direction = STAY if delta == (0, 0) else DELTA_TO_DIR.get(delta)
            if direction:
                self._try_move(direction)

    # ---------- 操作 ----------

    def _select_slot(self, number: int) -> None:
        """数字键选牌：1–9 是第 1–9 张，0 是第 10 张；再按一次取消选中。"""
        index = 9 if number == 0 else number - 1
        if index < len(self.game.hand):
            self.selected = None if self.selected == index else index

    def _try_move(self, direction: str) -> None:
        if self.selected is None:
            return
        game, index = self.game, self.selected
        # 原地打出的反转牌没有方向可言，按任意方向键都算打出
        if game.move(index, direction) or (direction != STAY and game.move(index, STAY)):
            self.selected = None

    def _end_turn(self) -> None:
        self.game.end_turn()
        self.selected = None

    def run(self) -> None:
        clock = pygame.time.Clock()
        running = True
        while running:
            for event in pygame.event.get():
                if not self.handle_event(event):
                    running = False
                    break
            if not running:
                break
            self.draw()
            clock.tick(60)
        pygame.quit()


def main() -> None:
    App().run()


if __name__ == "__main__":
    main()
