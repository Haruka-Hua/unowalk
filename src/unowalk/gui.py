"""unowalk 的 Pygame 界面层：像素终端风，画面上只有图形、数字和按键标签，没有操作说明文字。

四个画面（状态见 session.Session）：
- 模式选择：上面左右两个面板，左边是单局模式（图标是一小块棋盘），右边是爬塔模式（图标是塔）；
  面板角落的小数字是对应的按键，按 1 / 2 或点击选择。
  下面一排是存档位：最左是自动存档位（右上角有白色小方块标记），右边三个是手动存档位；
  有存档的面板里画着那一局的模式、得分和“第几回合 / 共几回合”，角落的数字是按键（3–6）。
- 选地图：候选地图的缩略图并排，白色光标框是起点；爬塔模式下缩略图上方是这一层的过关分数，
  下方的小数字是按键。按 1 / 2 / 3 或点击选择。
- 对局：棋盘 + 手牌。左上角是得分（爬塔模式后面跟斜线和目标分），右上角是剩余回合数，
  爬塔模式顶部中间是层数（塔形指示，亮到当前层）和剩余的命（小方块）。
  选中的手牌能走到的格子底部有一条白色光标横线；轮空牌跳过镂空时，横线标在镂空对面的落点上。
- 结算：画面变暗，中间是大号得分；爬塔模式下斜线下方是目标分，达标是白色、没达标是红色；
  爬塔结束显示总分，通关是黄色、失败是红色。

按键标签（界面上仅有的字符提示）：能操作的地方都标着对应的按键。手牌左上角的小数字是选牌键
（1–9 对应第 1–9 张，0 对应第 10 张，再往后的牌只能用鼠标点）；其余按键做成小键帽，
写在主内容下方一行——对局和结算是 SPACE（结束回合 / 继续）、R（重打 / 继续）、F1 F2 F3（手动存档），
选地图是 R（返回）、F1 F2 F3；ESC（返回上一级 / 退出）单独靠右。键帽只是标注，不能用鼠标点。

存档（见 save.py）：每次操作后自动写入自动存档位；对局中按 F1 / F2 / F3 存入三个手动存档位，
存成后右上角会亮一下黄色小方块。Esc 返回模式选择时，正在打的那一局留在自动存档位里。
右上角出现红色小方块：程序出过内部错误（堆栈打印在终端），游戏没有退出、进度还在。

对局操作：点手牌或按数字键选中（1–9 对应第 1–9 张，0 对应第 10 张），
方向键 / WASD 或点击目标格移动（原地打出的反转牌按任意方向键即可）；
空格 / 回车结束回合；R 重打本局（同一张地图）。
其他按键：结算画面按 R / 空格继续；Esc 返回上一级（正在打的那一局留在自动存档位里），
在模式选择界面退出。
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

import pygame

from .game import DRAW2, DRAW4, NUMBER, REVERSE, SKIP, STAY, WILD
from .save import (
    AUTO,
    END_STATES,
    MANUAL,
    SLOTS,
    delete_save,
    read_save,
    save_dir as default_save_dir,
    write_save,
)
from .session import (
    CANDIDATES,
    CHOOSE_MAP,
    FLOORS,
    MODE_SELECT,
    PLAYING,
    RUN_ENDED,
    SINGLE,
    TOWER,
    TOWER_OVER,
    TOWER_WON,
    Session,
)

WIDTH, HEIGHT = 572, 724
MARGIN = 16
TOP = 40                                   # 顶部状态栏高度，棋盘从这里开始
CELL_FOR_SIZE = {9: 60, 11: 48, 13: 41}    # 棋盘长边格数 → 每格像素（最宽 13 × 41 = 533，留得出边距）
PIXEL_FOR_CELL = {60: 7, 48: 6, 41: 5}     # 每格像素 → 格子数字的点边长
CARD_W, CARD_H = 56, 72
CARD_PIXEL = 7
ICON_PIXEL = 4                             # 手牌上功能牌图标 / 标签的点边长
HAND_Y = HEIGHT - MARGIN - CARD_H
SMALL = 3                                  # 状态栏数字的点边长
BIG = 7                                    # 结算画面的数字点边长
KEY_PIXEL = 2                              # 按键标签的点边长：手牌角上的数字、键帽里的按键名
KEY_GAP = 8                                # 键帽之间的间距
KEY_Y = HAND_Y - 40                        # 对局画面里键帽那一行的位置（棋盘和手牌之间）
CARD_ART_DY = 7                            # 手牌图案整体下移，给左上角的按键数字让位
GAME_KEYS = ("SPACE", "R", "F1", "F2", "F3")   # 对局 / 结算画面的键帽；退出键 ESC 单独靠右
CHOOSE_KEYS = ("R", "F1", "F2", "F3")          # 选地图画面的键帽

MODE_PANEL = 240
MODE_PANEL_H = 220
MODE_PANEL_Y = 44
SLOT_W, SLOT_H = 128, 150                   # 模式选择界面上的存档位面板
SLOT_GAP = 8
SLOT_Y = 316
PREVIEW_CELL = 15                          # 选地图缩略图每格像素
PREVIEW_SLOT_W = 172
PREVIEW_GAP = 12
PREVIEW_Y = 120
PREVIEW_SLOT_H = 280                        # 选地图缩略图槽位的高度

BG = (14, 16, 20)
HOLE = (21, 23, 29)                        # 被挖掉的格子
PANEL = (24, 26, 32)
GRID = (38, 41, 48)
OFF = (84, 88, 100)                        # 没点亮的指示
WHITE = (235, 237, 242)
NEUTRAL = (128, 132, 142)
SCORE_COLOR = (130, 134, 142)
RED = (235, 85, 80)
YELLOW = (240, 200, 70)
COLORS = [RED, YELLOW, (90, 200, 110), (90, 150, 240)]
DIM = 0.3                                  # 走过的格子的亮度

# 点阵字形，# 或 1 表示点亮。数字、字母、加号、斜线是 5×7，轮空（圆圈加斜线）和反转（双向箭头）是 9×9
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
SLASH = ("....#", "...#.", "...#.", "..#..", ".#...", ".#...", "#....")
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

# 字母只定义按键名用得到的那几个
LETTERS = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
}
GLYPHS = {**DIGITS, **LETTERS}

KEY_DIRS = {
    pygame.K_UP: "up", pygame.K_w: "up",
    pygame.K_DOWN: "down", pygame.K_s: "down",
    pygame.K_LEFT: "left", pygame.K_a: "left",
    pygame.K_RIGHT: "right", pygame.K_d: "right",
}
DELTA_TO_DIR = {(0, -1): "up", (0, 1): "down", (-1, 0): "left", (1, 0): "right"}
# 数字键：主键盘和小键盘的 1–9、0 都算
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


def _text_width(text: str, pixel: int) -> int:
    n = len(text)
    return n * 5 * pixel + (n - 1) * pixel


def _number_width(value: int, pixel: int) -> int:
    return _text_width(str(value), pixel)


def _key_rect(text: str, topleft: tuple[int, int]) -> pygame.Rect:
    """一个键帽（写着按键名的小方块）的位置和大小。"""
    return pygame.Rect(topleft[0], topleft[1], _text_width(text, KEY_PIXEL) + 12, 7 * KEY_PIXEL + 8)


class App:
    """持有窗口和一份 Session，负责绘制与事件分发。"""

    screen: pygame.Surface
    session: Session
    selected: int | None

    def __init__(self, session: Session | None = None, save_dir=None) -> None:
        pygame.init()
        self.screen = pygame.display.set_mode((WIDTH, HEIGHT))
        pygame.display.set_caption("unowalk")
        self.session = session if session is not None else Session()
        self.selected = None
        self.hand_rects: list[pygame.Rect] = []   # draw() 里更新，供点击命中
        self.error_count = 0                      # 兜底捕获到的错误次数；> 0 时右上角亮红色小方块
        self._logged: set[tuple] = set()          # 已经打印过堆栈的错误，避免刷屏
        self.save_dir = Path(save_dir) if save_dir is not None else default_save_dir()
        self.saved_until = 0                      # 手动存档之后，右上角的黄色小方块亮到这个时刻
        self.slots: list[Session | None] = []     # 各存档位里的对局（None = 空存档位）
        self._refresh_slots()

    def _refresh_slots(self) -> None:
        self.slots = [read_save(self.save_dir, slot) for slot in SLOTS]

    # ---------- 绘制：总入口 ----------

    def draw(self) -> None:
        s = self.session
        self.screen.fill(BG)
        if s.state == MODE_SELECT:
            self._draw_mode_select()
        elif s.state == CHOOSE_MAP:
            self._draw_level_select()
        else:
            self._draw_game()
        if s.state in (RUN_ENDED, TOWER_OVER, TOWER_WON):
            self._draw_result()
            self._draw_keys(GAME_KEYS, KEY_Y, "ESC")     # 键帽重新画在变暗的画面之上
        if self.error_count:
            # 出过内部错误：右上角的红色小方块，详情看终端
            pygame.draw.rect(self.screen, RED, (WIDTH - 6 - 8, 2, 8, 8))
        elif pygame.time.get_ticks() < self.saved_until:
            # 刚刚手动存档成功：右上角的黄色小方块
            pygame.draw.rect(self.screen, YELLOW, (WIDTH - 6 - 8, 2, 8, 8))
        pygame.display.flip()

    # ---------- 绘制：小工具 ----------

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

    def _draw_number(self, value: int, color: tuple[int, ...], pixel: int,
                     topleft: tuple[int, int]) -> int:
        """在 topleft 画一串点阵数字，返回画出来的宽度。"""
        return self._draw_text(str(value), color, pixel, topleft)

    def _draw_text(self, text: str, color: tuple[int, ...], pixel: int,
                   topleft: tuple[int, int]) -> int:
        """画一串点阵字符（数字和大写字母），返回画出来的宽度。"""
        x, y = topleft
        for ch in text:
            img = _glyph(GLYPHS[ch], color, pixel)
            self.screen.blit(img, (x, y))
            x += img.get_width() + pixel
        return x - topleft[0] - pixel

    def _draw_key(self, text: str, topleft: tuple[int, int]) -> pygame.Rect:
        """一个键帽：小方块里写着按键名（比如 SPACE、R、F1、ESC）。"""
        rect = _key_rect(text, topleft)
        pygame.draw.rect(self.screen, PANEL, rect)
        pygame.draw.rect(self.screen, OFF, rect, 1)
        self._draw_text(text, WHITE, KEY_PIXEL, (rect.x + 6, rect.y + 4))
        return rect

    def _draw_keys(self, left: tuple[str, ...], y: int, right: str | None = None) -> None:
        """一行键帽：left 从左往右排开；right（退出键）靠右。"""
        x = MARGIN
        for text in left:
            x = self._draw_key(text, (x, y)).right + KEY_GAP
        if right is not None:
            self._draw_key(right, (WIDTH - MARGIN - _key_rect(right, (0, 0)).width, y))

    def _draw_number_right(self, value: int, color: tuple[int, ...], pixel: int,
                           right: int, y: int) -> None:
        self._draw_number(value, color, pixel, (right - _number_width(value, pixel), y))

    def _draw_number_centered(self, value: int, color: tuple[int, ...], pixel: int,
                              center: tuple[int, int]) -> None:
        w, h = _number_width(value, pixel), 7 * pixel
        self._draw_number(value, color, pixel, (center[0] - w // 2, center[1] - h // 2))

    def _draw_glyph_centered(self, bitmap: tuple[str, ...], color: tuple[int, ...], pixel: int,
                             center: tuple[int, int]) -> None:
        img = _glyph(bitmap, color, pixel)
        self.screen.blit(img, img.get_rect(center=center))

    def _draw_tower(self, x: int, y: int, lit: int, color=WHITE) -> None:
        """塔形指示（层数 = len(FLOORS)）：从下往上亮到第 lit 层（0 = 全灭）。"""
        n = len(FLOORS)
        for i in range(n):
            w = 30 - i * (20 // (n - 1))
            yy = y + (n - 1 - i) * 5
            pygame.draw.rect(self.screen, color if i < lit else OFF, (x + (30 - w) // 2, yy, w, 3))

    def _draw_lives(self, x: int, y: int, lives: int) -> None:
        for i in range(3):
            pygame.draw.rect(self.screen, WHITE if i < lives else OFF, (x + i * 12, y, 8, 8))

    # ---------- 绘制：模式选择 ----------

    def _mode_panels(self) -> list[pygame.Rect]:
        return [pygame.Rect(46, MODE_PANEL_Y, MODE_PANEL, MODE_PANEL_H),
                pygame.Rect(WIDTH - 46 - MODE_PANEL, MODE_PANEL_Y, MODE_PANEL, MODE_PANEL_H)]

    def _slot_panels(self) -> list[pygame.Rect]:
        """存档位面板：最左是自动存档位，右边依次是手动存档位。"""
        x0 = (WIDTH - (len(SLOTS) * SLOT_W + (len(SLOTS) - 1) * SLOT_GAP)) // 2
        return [pygame.Rect(x0 + i * (SLOT_W + SLOT_GAP), SLOT_Y, SLOT_W, SLOT_H)
                for i in range(len(SLOTS))]

    def _draw_mode_select(self) -> None:
        screen, mouse = self.screen, pygame.mouse.get_pos()
        for i, rect in enumerate(self._mode_panels()):
            pygame.draw.rect(screen, PANEL, rect)
            pygame.draw.rect(screen, GRID, rect, 1)
            if rect.collidepoint(mouse):
                pygame.draw.rect(screen, WHITE, rect.inflate(-4, -4), 2)
            if i == 0:
                self._icon_single(rect)
            else:
                self._icon_tower(rect)
            self._draw_number_right(i + 1, SCORE_COLOR, SMALL, rect.right - 10, rect.bottom - 10 - 7 * SMALL)
        for i, (rect, parked) in enumerate(zip(self._slot_panels(), self.slots)):
            pygame.draw.rect(screen, PANEL if parked is not None else BG, rect)
            pygame.draw.rect(screen, GRID if parked is None else OFF, rect, 1)
            if parked is not None and rect.collidepoint(mouse):
                pygame.draw.rect(screen, WHITE, rect.inflate(-4, -4), 2)
            if parked is None:
                # 空存档位：中间一个暗色的小方框
                pygame.draw.rect(screen, GRID, (rect.centerx - 12, rect.centery - 12, 24, 24), 2)
            else:
                self._draw_slot_summary(rect, parked)
            key_color = OFF if parked is None else (SCORE_COLOR if i == 0 else WHITE)
            self._draw_number_right(3 + i, key_color, SMALL, rect.right - 8, rect.bottom - 8 - 7 * SMALL)
        # 自动存档位的标记：面板右上角一个白色小方块
        auto = self._slot_panels()[0]
        pygame.draw.rect(screen, WHITE, (auto.right - 14, auto.top + 8, 6, 6))
        self._draw_keys((), SLOT_Y + SLOT_H + 24, "ESC")

    def _draw_slot_summary(self, rect: pygame.Rect, s: Session) -> None:
        """存档位里那一局的概要：模式图标（爬塔带层数和命）、当前得分、第几回合 / 共几回合。
        彻底结束的那一局（单局打完、爬塔通关或失败）用暗色。"""
        screen = self.screen
        # 爬塔两层之间的结算画面还不算结束（按 R 继续选下一层的图），照常亮着
        ended = s.state in (TOWER_OVER, TOWER_WON) or (s.mode == SINGLE and s.state == RUN_ENDED)
        bright, faint = (OFF, OFF) if ended else (WHITE, SCORE_COLOR)
        x = rect.left + 10
        if s.mode == TOWER:
            self._draw_tower(x, rect.top + 12, s.floor, OFF if ended else WHITE)
            self._draw_lives(x + 46, rect.top + 16, 0 if ended else s.lives)
        else:
            for row in range(2):
                for col in range(2):
                    pygame.draw.rect(screen, OFF if ended else COLORS[row * 2 + col],
                                     (x + col * 11, rect.top + 12 + row * 11, 9, 9))
        game = s.game
        score = game.score if game is not None else s.total
        self._draw_number_centered(score, bright, SMALL, (rect.centerx, rect.top + 66))
        if game is not None:
            # 第几回合 / 共几回合（打完之后回合数会多加 1，显示时压回上限）
            turn = min(game.turn, game.turn_limit)
            parts = (turn, SLASH, game.turn_limit)
            widths = (_number_width(turn, SMALL), 5 * SMALL, _number_width(game.turn_limit, SMALL))
            xx = rect.centerx - (sum(widths) + 12) // 2
            for part, w in zip(parts, widths):
                if isinstance(part, int):
                    self._draw_number(part, faint, SMALL, (xx, rect.top + 100))
                else:
                    self.screen.blit(_glyph(part, faint, SMALL), (xx, rect.top + 100))
                xx += w + 6

    def _icon_single(self, rect: pygame.Rect) -> None:
        """一小块 3×3 棋盘，中间那格是起点。"""
        cell, gap = 40, 6
        origin = rect.centerx - (3 * cell + 2 * gap) // 2, rect.centery - (3 * cell + 2 * gap) // 2
        pattern = ((0, 1, 2), (3, 0, 1), (2, 3, 0))
        for y in range(3):
            for x in range(3):
                r = pygame.Rect(origin[0] + x * (cell + gap), origin[1] + y * (cell + gap), cell, cell)
                self._draw_box(r, COLORS[pattern[y][x]])
                if (x, y) == (1, 1):
                    pygame.draw.rect(self.screen, WHITE, r.inflate(-6, -6), 2)

    def _icon_tower(self, rect: pygame.Rect) -> None:
        """三层塔。"""
        widths, h, gap = (136, 100, 64), 30, 10
        total = 3 * h + 2 * gap
        for i, w in enumerate(widths):          # 从下往上
            y = rect.centery + total // 2 - (i + 1) * h - i * gap
            pygame.draw.rect(self.screen, WHITE, (rect.centerx - w // 2, y, w, h))

    # ---------- 绘制：选地图 ----------

    def _level_slots(self) -> list[pygame.Rect]:
        return [pygame.Rect(MARGIN + i * (PREVIEW_SLOT_W + PREVIEW_GAP), PREVIEW_Y,
                            PREVIEW_SLOT_W, PREVIEW_SLOT_H) for i in range(CANDIDATES)]

    def _draw_level_select(self) -> None:
        s, screen, mouse = self.session, self.screen, pygame.mouse.get_pos()
        for i, (slot, level) in enumerate(zip(self._level_slots(), s.levels)):
            if slot.collidepoint(mouse):
                pygame.draw.rect(screen, WHITE, slot.inflate(-4, -4), 2)
            if level.target is not None:
                self._draw_number_centered(level.target, SCORE_COLOR, SMALL, (slot.centerx, slot.top + 10))
            m = level.map
            ox = slot.centerx - m.width * PREVIEW_CELL // 2
            oy = slot.top + 7 * SMALL + 16
            for y in range(m.height):
                for x in range(m.width):
                    if not m.is_open(x, y):
                        continue
                    r = pygame.Rect(ox + x * PREVIEW_CELL, oy + y * PREVIEW_CELL, PREVIEW_CELL, PREVIEW_CELL)
                    self._draw_box(r, NEUTRAL, 0.9)
                    if (x, y) == m.start:
                        pygame.draw.rect(screen, WHITE, r.inflate(-6, -6), 2)
            key_y = oy + m.height * PREVIEW_CELL + 14
            self._draw_number_centered(i + 1, WHITE, SMALL, (slot.centerx, key_y + 10))
        if s.mode == TOWER:
            self._draw_meta(s.total, s.floor, s.lives)
        self._draw_keys(CHOOSE_KEYS, PREVIEW_Y + PREVIEW_SLOT_H + 24, "ESC")

    def _draw_meta(self, total: int, floor: int, lives: int) -> None:
        """爬塔模式的顶部状态：总分、层数、命。"""
        self._draw_number(total, WHITE, SMALL, (MARGIN, 10))
        self._draw_tower(250, 10, floor)
        self._draw_lives(296, 17, lives)

    # ---------- 绘制：对局 ----------

    def _cell(self) -> int:
        m = self.session.game.map
        return CELL_FOR_SIZE[max(m.width, m.height)]

    def _tile_rect(self, x: int, y: int) -> pygame.Rect:
        cell = self._cell()
        return pygame.Rect(MARGIN + x * cell, TOP + y * cell, cell, cell)

    def _draw_game(self) -> None:
        self._draw_hud()
        self._draw_board()
        self._draw_hand()
        self._draw_keys(GAME_KEYS, KEY_Y, "ESC")

    def _draw_hud(self) -> None:
        s, game = self.session, self.session.game
        x = MARGIN + self._draw_number(game.score, WHITE, SMALL, (MARGIN, 10))
        if s.mode == TOWER:
            x += 6
            img = _glyph(SLASH, SCORE_COLOR, SMALL)
            self.screen.blit(img, (x, 10))
            self._draw_number(s.level.target, SCORE_COLOR, SMALL, (x + img.get_width() + 6, 10))
            self._draw_tower(250, 10, s.floor)
            self._draw_lives(296, 17, s.lives)
        left = game.turn_limit - game.turn + 1
        self._draw_number_right(left, WHITE if left > 3 else RED, SMALL, WIDTH - MARGIN, 10)

    def _draw_board(self) -> None:
        screen, game = self.screen, self.session.game
        cell = self._cell()
        pixel = PIXEL_FOR_CELL[cell]
        inset = max(3, cell // 15)
        playable = set()
        if self.selected is not None and self.selected < len(game.hand):
            card = game.hand[self.selected]
            # 每张牌的落点：轮空牌跳过镂空时，落点在镂空对面而不是相邻格
            playable = {game.landing(card, d) for d in game.legal_dirs(card)}
        for y in range(game.map.height):
            for x in range(game.map.width):
                rect = self._tile_rect(x, y)
                tile = game.board[y][x]
                if tile is None:                   # 被挖掉的格子
                    pygame.draw.rect(screen, HOLE, rect)
                    continue
                base = COLORS[tile.color]
                dim = game.is_passed(x, y)
                self._draw_box(rect, base, DIM if dim else 1.0)
                self._blit_glyph(rect, DIGITS[str(tile.number)], _scale(base, DIM if dim else 1.0), pixel)
                if (x, y) == game.pos:
                    pygame.draw.rect(screen, WHITE, rect.inflate(-2 * inset, -2 * inset), 2)
                if (x, y) in playable:
                    # 可走的目标格：底部的白色光标横线
                    w = cell * 3 // 5
                    pygame.draw.rect(screen, WHITE, (rect.centerx - w // 2, rect.bottom - cell // 5, w, 3))

    def _draw_card(self, rect: pygame.Rect, card, index: int | None = None) -> None:
        base = COLORS[card.color] if card.color is not None else NEUTRAL
        self._draw_box(rect, base)
        if index is not None:
            # 左上角的按键数字：1–9 选第 1–9 张，0 选第 10 张
            key = DIGITS[str((index + 1) % 10)]
            self.screen.blit(_glyph(key, WHITE, KEY_PIXEL), (rect.x + 5, rect.y + 4))
        # 图案整体下移，给左上角的按键数字让位
        if card.kind == NUMBER:
            self._blit_glyph(rect, DIGITS[str(card.number)], base, CARD_PIXEL, dy=CARD_ART_DY)
        elif card.kind == SKIP:
            self._blit_glyph(rect, SKIP_ICON, base, ICON_PIXEL, dy=CARD_ART_DY)
        elif card.kind == REVERSE:
            self._blit_glyph(rect, REVERSE_ICON, base, ICON_PIXEL, dy=CARD_ART_DY)
        elif card.kind == WILD:
            cx, cy = rect.center
            for i, color in enumerate(COLORS):
                pygame.draw.rect(self.screen, color,
                                 (cx - 18 + i % 2 * 20, cy - 18 + i // 2 * 20 + CARD_ART_DY, 16, 16))
        else:  # 加二 / 加四：点阵的 +2 / +4
            color = base if card.kind == DRAW2 else WHITE
            self._blit_glyph(rect, PLUS, color, ICON_PIXEL, dx=-12, dy=-4 + CARD_ART_DY)
            self._blit_glyph(rect, DIGITS[str(card.draw_count)], color, ICON_PIXEL, dx=12, dy=-4 + CARD_ART_DY)
            if card.kind == DRAW4:
                for i, c in enumerate(COLORS):   # 四色条：表示这是万色牌
                    pygame.draw.rect(self.screen, c, (rect.centerx - 24 + i * 12, rect.bottom - 13, 12, 6))

    def _draw_hand(self) -> None:
        self.hand_rects = []
        hand = self.session.game.hand
        # 正常间距放不下就收紧步长，保证最后一张整牌不出右边界
        avail = WIDTH - 2 * MARGIN
        loose = CARD_W + 8
        step = loose if len(hand) * loose - 8 <= avail else (avail - CARD_W) / (len(hand) - 1)
        for i, card in enumerate(hand):
            rect = pygame.Rect(MARGIN + round(i * step), HAND_Y, CARD_W, CARD_H)
            self._draw_card(rect, card, i if i < 10 else None)
            if i == self.selected:
                pygame.draw.rect(self.screen, WHITE, rect.inflate(-4, -4), 2)
            self.hand_rects.append(rect)

    # ---------- 绘制：结算 ----------

    def _draw_result(self) -> None:
        s, screen = self.session, self.screen
        overlay = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        overlay.fill((8, 9, 12, 185))
        screen.blit(overlay, (0, 0))
        cx, cy = WIDTH // 2, HEIGHT // 2
        if s.state == RUN_ENDED:
            r = s.result
            color = RED if r.passed is False else WHITE
            if r.target is None:
                self._draw_number_centered(r.score, color, BIG, (cx, cy))
            else:
                self._draw_number_centered(r.score, color, BIG, (cx, cy - 34))
                self._draw_glyph_centered(SLASH, SCORE_COLOR, BIG, (cx, cy))
                self._draw_number_centered(r.target, SCORE_COLOR, BIG, (cx, cy + 34))
        elif s.state == TOWER_OVER:
            self._draw_tower(cx - 15, cy - 82, len(FLOORS), RED)
            self._draw_number_centered(s.total, RED, BIG, (cx, cy))
        else:
            self._draw_tower(cx - 15, cy - 82, len(FLOORS), YELLOW)
            self._draw_number_centered(s.total, YELLOW, BIG, (cx, cy))

    # ---------- 事件 ----------

    def handle_event(self, event) -> bool:
        """处理一个事件；返回 False 表示要退出。"""
        s = self.session
        before = s.state
        keep_running = True
        if event.type == pygame.QUIT:
            return False
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_ESCAPE:
                keep_running = self._back()
            elif s.state != MODE_SELECT and event.key in (pygame.K_F1, pygame.K_F2, pygame.K_F3):
                # 手动存档：F1 / F2 / F3 对应三个手动存档位
                write_save(self.save_dir, MANUAL[event.key - pygame.K_F1], s)
                self.saved_until = pygame.time.get_ticks() + 800
            elif s.state == MODE_SELECT:
                if event.key in (pygame.K_1, pygame.K_KP1):
                    s.choose_mode(SINGLE)
                elif event.key in (pygame.K_2, pygame.K_KP2):
                    s.choose_mode(TOWER)
                else:
                    n = NUMBER_KEYS.get(event.key, 0)
                    if 3 <= n < 3 + len(SLOTS):
                        self._load_slot(n - 3)
            elif s.state == CHOOSE_MAP:
                n = NUMBER_KEYS.get(event.key, 0)
                if 1 <= n <= len(s.levels):
                    s.choose_level(n - 1)
                elif event.key == pygame.K_r:
                    s.to_mode_select()
            elif s.state == PLAYING:
                if event.key == pygame.K_r:
                    s.restart_run()
                    self.selected = None
                elif event.key in (pygame.K_SPACE, pygame.K_RETURN):
                    self._end_turn()
                elif event.key in KEY_DIRS:
                    self._try_move(KEY_DIRS[event.key])
                elif event.key in NUMBER_KEYS:
                    self._select_slot(NUMBER_KEYS[event.key])
            elif event.key in (pygame.K_r, pygame.K_SPACE, pygame.K_RETURN):
                if s.state == RUN_ENDED:
                    s.confirm_result()
                else:
                    s.to_mode_select()
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            self._on_click(event.pos)
        if keep_running:
            self._after_event(before)
        return keep_running

    def _after_event(self, before: str) -> None:
        """每处理完一个事件：更新自动存档；回到模式选择界面时刷新存档位列表。"""
        s = self.session
        if s.state == MODE_SELECT:
            if before in END_STATES:
                delete_save(self.save_dir, AUTO)      # 这一局已经打完，自动存档位清空
            self._refresh_slots()
        else:
            write_save(self.save_dir, AUTO, s)

    def _load_slot(self, index: int) -> None:
        """从存档位读回那一局；空存档位什么都不做。"""
        parked = self.slots[index]
        if parked is not None:
            self.session = parked
            self.selected = None

    def _back(self) -> bool:
        """Esc：返回上一级（正在打的那一局留在自动存档位里，可以接着打）；已经在模式选择界面就退出。"""
        if self.session.state == MODE_SELECT:
            return False
        self.session.to_mode_select()
        self.selected = None
        return True

    def _on_click(self, pos: tuple[int, int]) -> None:
        s = self.session
        if s.state == MODE_SELECT:
            for i, rect in enumerate(self._mode_panels()):
                if rect.collidepoint(pos):
                    s.choose_mode(SINGLE if i == 0 else TOWER)
                    return
            for i, rect in enumerate(self._slot_panels()):
                if rect.collidepoint(pos):
                    self._load_slot(i)
                    return
            return
        if s.state == CHOOSE_MAP:
            for i, slot in enumerate(self._level_slots()):
                if slot.collidepoint(pos):
                    s.choose_level(i)
            return
        if s.state != PLAYING:
            return
        # 手牌允许重叠，从最上层（后画的）往回找命中
        for i in range(len(self.hand_rects) - 1, -1, -1):
            if self.hand_rects[i].collidepoint(pos):
                self.selected = None if self.selected == i else i
                return
        # 点棋盘：被点格相对玩家位置的方向就是移动方向（点自己脚下 = 原地）；
        # 点的不一定是相邻格，比如轮空牌跳过镂空之后的落点
        cell = self._cell()
        x, y = (pos[0] - MARGIN) // cell, (pos[1] - TOP) // cell
        if s.game.in_bounds(x, y):
            dx, dy = x - s.game.pos[0], y - s.game.pos[1]
            step = (0 if dx == 0 else (1 if dx > 0 else -1), 0 if dy == 0 else (1 if dy > 0 else -1))
            direction = None if dx and dy else (STAY if step == (0, 0) else DELTA_TO_DIR[step])
            if direction:
                self._try_move(direction)

    # ---------- 操作 ----------

    def _select_slot(self, number: int) -> None:
        """数字键选牌：1–9 是第 1–9 张，0 是第 10 张；再按一次取消选中。"""
        index = 9 if number == 0 else number - 1
        if index < len(self.session.game.hand):
            self.selected = None if self.selected == index else index

    def _try_move(self, direction: str) -> None:
        if self.selected is None:
            return
        game, index = self.session.game, self.selected
        # 原地打出的反转牌没有方向可言，按任意方向键都算打出
        if game.move(index, direction) or (direction != STAY and game.move(index, STAY)):
            self.selected = None

    def _end_turn(self) -> None:
        s = self.session
        s.game.end_turn()
        self.selected = None
        s.settle()

    def _report_error(self, where: str) -> None:
        """兜底：处理某个事件或画某一帧时出了错，也不让游戏退出，当前进度不丢。
        同一个错误只在终端打印一次完整堆栈；之后右上角会一直亮着红色小方块。"""
        exc = sys.exc_info()[1]
        key = (where, type(exc).__name__, str(exc))
        self.error_count += 1
        if key not in self._logged:
            self._logged.add(key)
            print(f"[unowalk] {where}，已忽略并继续：", file=sys.stderr)
            traceback.print_exc()

    def run(self) -> None:
        clock = pygame.time.Clock()
        running = True
        while running:
            for event in pygame.event.get():
                try:
                    if not self.handle_event(event):
                        running = False
                        break
                except Exception:
                    self._report_error("处理输入时出错")
            if not running:
                break
            try:
                self.draw()
            except Exception:
                self._report_error("绘制画面时出错")
            clock.tick(60)
        pygame.quit()


def main() -> None:
    App().run()


if __name__ == "__main__":
    main()
