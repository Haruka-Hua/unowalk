"""unowalk 的随机地图生成器：在矩形棋盘上随机挖掉一些格子，返回带起点的 GameMap。

只依赖标准库；所有随机数都来自调用方传入的 rng，同样的 rng 状态一定得到同样的地图。

一张“合法好用”的地图要同时满足（返回前用 map_problems 逐条校验）：
1. cells 正好是 height 行 × width 列，起点可走；
2. 起点至少有 MIN_START_NEIGHBOURS = 2 个可走的四邻格；
3. 所有可走格都能从起点按上下左右到达（没有孤岛）；
4. 可走格数 ≥ MIN_OPEN_RATIO = 0.5 × width × height；
5. 纵深：从起点到最远可走格的最短路径长度 ≥ min_reach，
   min_reach = min((width + height) // 2, 整张棋盘都可走时从中心到最远格的步数)。
   长宽都是奇数时后者要小 1（9×9 从中心最远只能走 8 步），不封顶的话连“整图可走”的
   回退地图都过不了校验；
6. 死胡同（四邻格里可走数 ≤ 1 的可走格）占比 ≤ MAX_DEAD_END_RATIO = 0.15。

做法（每次尝试）：
- 先算出要挖的格子数 n = round(hole_density × width × height)，再一小块一小块地挖：
  PILLAR_CHANCE = 20% 的小块是单格的“柱子”，其余是 2～6 格、从随机种子格向外随机长出来的
  连通块。种子格尽量挑周围还没有洞的地方，让洞分散开、少连成一堵墙。
  （没有用“每格按概率挖 + 细胞自动机平滑”：多数派的平滑规则会把小洞整个抹掉，
  密度 0.1～0.4 两轮之后实际挖空比例只剩 0%～2%，难度旋钮等于失效。）
- 洞把可走区域隔成几块时，先试着补回夹在中间的那一格“门”把它们接起来，接不回来的才丢掉；
  最后只保留离棋盘中心最近的可走格所在的连通块。
- 反复剪掉死胡同直到一个都不剩，这样形状是“挖了洞的棋盘”而不是带刺的走廊
  （只有 1 格宽的棋盘不剪，那种棋盘的死胡同不可避免，阈值会相应放宽）。
- 把洞数调回 n：多了就补回一些四周已有 ≥ 2 个可走邻格的洞（不会造出新死胡同、不会断连通、
  纵深不减），少了就贴着旧洞再挖一格（要求它的每个可走邻格已经有 ≥ 3 个可走邻格，而且不会把
  区域切开）。
- 起点取离中心最近、并且至少有 2 个可走邻格的格子。
- 校验不过就换随机数重来，每档密度最多 MAX_ATTEMPTS = 200 次；全失败就把 hole_density
  乘 DENSITY_DECAY = 0.8 降一档（含原密度最多 MAX_DENSITY_LEVELS 档）；还不行就回退到
  整张棋盘都可走、起点在中心的地图。所以只要 width、height ≥ 1，generate_map 永远不抛异常。
"""

import math
import random
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass

__all__ = [
    "GameMap", "MapLimits", "MapReport", "MapStats",
    "analyze_map", "generate_map", "generate_map_with_report", "is_valid_map", "limits_for", "map_problems",
    "DENSITY_DECAY", "FALLBACK_DENSITY", "FALLBACK_FULL", "FALLBACK_NONE", "MAX_ATTEMPTS",
    "MAX_DEAD_END_RATIO", "MAX_DENSITY_LEVELS", "MAX_HOLE_DENSITY", "MIN_OPEN_RATIO", "MIN_START_NEIGHBOURS",
]

MIN_OPEN_RATIO = 0.5           # 可走格至少占棋盘的一半
MAX_DEAD_END_RATIO = 0.15      # 死胡同占比上限
MIN_START_NEIGHBOURS = 2       # 起点至少这么多个可走邻格
MAX_HOLE_DENSITY = 0.4         # hole_density 超出 0～0.4 的部分按边界处理
MAX_ATTEMPTS = 200             # 每档密度最多重试多少次
DENSITY_DECAY = 0.8            # 降档系数
MAX_DENSITY_LEVELS = 4         # 含原密度最多试几档
PILLAR_CHANCE = 0.2            # 挖单格“柱子”而不是多格小块的概率
MIN_BLOB_SIZE = 2
MAX_BLOB_SIZE = 6
MAX_GATE_PASSES = 2            # 最多补几轮门：第 2 轮处理紧挨着刚补的门、新露出来的门

FALLBACK_NONE = "none"         # 按请求的密度一次成功，没有回退
FALLBACK_DENSITY = "density"   # 请求的密度全部失败，降档后成功
FALLBACK_FULL = "full"         # 所有档都失败，回退到整张棋盘都可走


@dataclass(frozen=True)
class GameMap:
    width: int
    height: int
    cells: tuple[tuple[bool, ...], ...]   # cells[y][x] 为 True 表示这一格可走，False 表示被挖掉
    start: tuple[int, int]                # 起点 (x, y)，必须是可走格

    def __post_init__(self) -> None:
        # 允许用 list 构造（比如测试里手写一张小地图），统一存成 tuple，这样实例可哈希。
        object.__setattr__(self, "cells", tuple(tuple(bool(c) for c in row) for row in self.cells))
        object.__setattr__(self, "start", (int(self.start[0]), int(self.start[1])))

    def is_open(self, x: int, y: int) -> bool:
        """坐标在棋盘内且可走才返回 True（越界返回 False，不抛异常）。"""
        return 0 <= x < self.width and 0 <= y < self.height and bool(self.cells[y][x])


@dataclass(frozen=True)
class MapLimits:
    """一张 width × height 的地图要过的几条线的具体数值，由 limits_for 按尺寸算出。"""
    min_open: int                 # 可走格数下限
    min_reach: int                # 纵深下限（到最远可走格的步数）
    max_dead_end_ratio: float     # 死胡同占比上限
    min_start_degree: int         # 起点至少几个可走邻格


@dataclass(frozen=True)
class MapStats:
    """一张结构正确的地图的各项指标（analyze_map 的返回值）。"""
    width: int
    height: int
    open_count: int               # 可走格数
    hole_ratio: float             # 实际挖空比例 = 1 - 可走格数 / (width × height)
    start_degree: int             # 起点的可走邻格数
    reachable_count: int          # 从起点能走到的可走格数
    max_distance: int             # 到最远可走格的最短路径长度
    dead_end_count: int           # 死胡同数
    dead_end_ratio: float         # 死胡同 / 可走格


@dataclass(frozen=True)
class MapReport:
    """generate_map_with_report 的诊断信息：这次生成有没有回退、试了几次。"""
    requested_density: float      # 调用方请求的 hole_density（裁到 0～MAX_HOLE_DENSITY 之后）
    used_density: float           # 最后成功那一次实际用的密度；整图回退时为 0.0
    attempts: int                 # 一共试了多少次（含失败的档）
    fallback: str                 # FALLBACK_NONE / FALLBACK_DENSITY / FALLBACK_FULL


_DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def _neighbours(x: int, y: int, width: int, height: int) -> Iterator[tuple[int, int]]:
    """(x, y) 的四邻格里落在棋盘内的那些，按右、左、下、上的固定顺序。"""
    for dx, dy in _DIRS:
        nx, ny = x + dx, y + dy
        if 0 <= nx < width and 0 <= ny < height:
            yield nx, ny


def _centre_distance(x: int, y: int, width: int, height: int) -> int:
    """到棋盘几何中心的距离平方（乘 4 避免小数）。"""
    dx = 2 * x - (width - 1)
    dy = 2 * y - (height - 1)
    return dx * dx + dy * dy


def limits_for(width: int, height: int) -> MapLimits:
    """按棋盘尺寸算出各条阈值。

    纵深、起点邻格数、死胡同上限都以“整张棋盘都可走、起点在中心时能做到的程度”封顶 / 托底，
    这样极小的棋盘（比如 1×N）也存在能过校验的地图，最终回退一定合格。
    长宽都 ≥ 2 时就是模块文档里写的那几个常数。
    """
    total = width * height
    cx, cy = width // 2, height // 2
    full_degree = sum(1 for _ in _neighbours(cx, cy, width, height))
    full_reach = max(abs(cx - x) + abs(cy - y) for x in (0, width - 1) for y in (0, height - 1))
    full_dead = sum(
        1 for y in range(height) for x in range(width) if sum(1 for _ in _neighbours(x, y, width, height)) <= 1
    ) / total
    return MapLimits(
        min_open=math.ceil(MIN_OPEN_RATIO * total - 1e-9),
        min_reach=min((width + height) // 2, full_reach),
        max_dead_end_ratio=max(MAX_DEAD_END_RATIO, full_dead),
        min_start_degree=min(MIN_START_NEIGHBOURS, full_degree),
    )


def _structure_problem(game_map: GameMap) -> str | None:
    """只看“尺寸对不对、起点在不在可走格上”这一层；没问题返回 None。"""
    width, height, cells = game_map.width, game_map.height, game_map.cells
    if width < 1 or height < 1:
        return f"棋盘尺寸必须 ≥ 1×1，实际是 {width}×{height}"
    if len(cells) != height or any(len(row) != width for row in cells):
        columns = len(cells[0]) if cells else 0
        return f"cells 应为 {height} 行 × {width} 列，实际是 {len(cells)} 行 × {columns} 列"
    sx, sy = game_map.start
    if not (0 <= sx < width and 0 <= sy < height) or not cells[sy][sx]:
        return f"起点 {(sx, sy)} 不在可走格上"
    return None


def _survey(cells: tuple[tuple[bool, ...], ...], start: tuple[int, int]) -> MapStats:
    """要求 cells 是规则的二维网格且 start 是棋盘内的可走格。"""
    height, width = len(cells), len(cells[0])
    open_cells = [(x, y) for y in range(height) for x in range(width) if cells[y][x]]
    degrees = {
        (x, y): sum(1 for nx, ny in _neighbours(x, y, width, height) if cells[ny][nx])
        for x, y in open_cells
    }
    dist = {start: 0}
    queue = deque([start])
    while queue:
        x, y = queue.popleft()
        for nx, ny in _neighbours(x, y, width, height):
            if cells[ny][nx] and (nx, ny) not in dist:
                dist[nx, ny] = dist[x, y] + 1
                queue.append((nx, ny))
    dead_ends = sum(1 for cell in open_cells if degrees[cell] <= 1)
    open_count = len(open_cells)
    return MapStats(
        width=width,
        height=height,
        open_count=open_count,
        hole_ratio=1.0 - open_count / (width * height),
        start_degree=degrees[start],
        reachable_count=len(dist),
        max_distance=max(dist.values()),
        dead_end_count=dead_ends,
        dead_end_ratio=dead_ends / open_count,
    )


def analyze_map(game_map: GameMap) -> MapStats:
    """算一张地图的各项指标。要求结构正确（尺寸对、起点在可走格上），否则抛 ValueError；
    只想知道合不合格请用 map_problems。"""
    problem = _structure_problem(game_map)
    if problem:
        raise ValueError(f"analyze_map 需要一张结构正确的地图：{problem}")
    return _survey(game_map.cells, game_map.start)


def map_problems(game_map: GameMap, limits: MapLimits | None = None) -> list[str]:
    """逐条校验模块文档里的 6 条，返回不合格原因的列表；空列表表示合格。"""
    problem = _structure_problem(game_map)
    if problem:
        return [problem]
    stats = _survey(game_map.cells, game_map.start)
    if limits is None:
        limits = limits_for(game_map.width, game_map.height)
    problems: list[str] = []
    if stats.start_degree < limits.min_start_degree:
        problems.append(f"起点只有 {stats.start_degree} 个可走邻格，至少要 {limits.min_start_degree}")
    if stats.reachable_count != stats.open_count:
        problems.append(f"有 {stats.open_count - stats.reachable_count} 个可走格从起点到不了（孤岛）")
    if stats.open_count < limits.min_open:
        problems.append(f"可走格 {stats.open_count} 个，至少要 {limits.min_open} 个（占比 ≥ {MIN_OPEN_RATIO}）")
    if stats.max_distance < limits.min_reach:
        problems.append(f"纵深只有 {stats.max_distance} 步，至少要 {limits.min_reach} 步")
    if stats.dead_end_ratio > limits.max_dead_end_ratio + 1e-9:
        problems.append(f"死胡同占比 {stats.dead_end_ratio:.1%}，上限 {limits.max_dead_end_ratio:.1%}")
    return problems


def is_valid_map(game_map: GameMap) -> bool:
    return not map_problems(game_map)


# ---------------------------------------------------------------- 生成
# 下面这些函数都在 closed[y][x]（list 的 list，True = 挖掉）上原地工作。

def _open_degree(closed: list[list[bool]], x: int, y: int, width: int, height: int) -> int:
    """(x, y) 的四邻格里有几个可走。"""
    return sum(1 for nx, ny in _neighbours(x, y, width, height) if not closed[ny][nx])


def _near_hole(closed: list[list[bool]], x: int, y: int, width: int, height: int) -> bool:
    """(x, y) 周围 8 格（含自己）里有没有洞。"""
    return any(
        closed[y + dy][x + dx]
        for dy in (-1, 0, 1)
        for dx in (-1, 0, 1)
        if 0 <= x + dx < width and 0 <= y + dy < height
    )


def _dig_holes(rng: random.Random, width: int, height: int, count: int) -> list[list[bool]]:
    """随机挖出恰好 count 个洞。

    一个洞是一小块连通的格子：20% 是单格柱子，其余从随机种子格出发，每次从块的外沿随机挑一格
    长上去。种子格尽量挑周围 8 格还没有洞的地方（最多试 5 个），洞就分散、少连成墙；
    新块压在旧洞上的格子不重复计数。
    """
    closed = [[False] * width for _ in range(height)]
    dug = 0
    for _ in range((count + 1) * 20):           # 保险上限；正常情况挖够就 break
        if dug >= count:
            break
        size = 1 if rng.random() < PILLAR_CHANCE else rng.randint(MIN_BLOB_SIZE, MAX_BLOB_SIZE)
        seed = (rng.randrange(width), rng.randrange(height))
        for _retry in range(4):                 # 最多再换 4 次，找周围还没有洞的种子格
            if not _near_hole(closed, *seed, width, height):
                break
            seed = (rng.randrange(width), rng.randrange(height))
        blob = [seed]
        seen = {seed}
        frontier = [(nx, ny) for nx, ny in _neighbours(seed[0], seed[1], width, height)]
        seen.update(frontier)
        while len(blob) < size and frontier:
            i = rng.randrange(len(frontier))
            x, y = frontier[i]
            frontier[i] = frontier[-1]
            frontier.pop()
            blob.append((x, y))
            for cell in _neighbours(x, y, width, height):
                if cell not in seen:
                    seen.add(cell)
                    frontier.append(cell)
        for x, y in blob:
            if not closed[y][x]:
                closed[y][x] = True
                dug += 1
    return closed


def _label_components(closed: list[list[bool]], width: int, height: int) -> list[list[int]]:
    """给每个可走格标上所在连通块的编号（1, 2, …），洞是 0。按行优先顺序编号。"""
    labels = [[0] * width for _ in range(height)]
    next_label = 0
    for y in range(height):
        for x in range(width):
            if closed[y][x] or labels[y][x]:
                continue
            next_label += 1
            labels[y][x] = next_label
            queue = deque([(x, y)])
            while queue:
                cx, cy = queue.popleft()
                for nx, ny in _neighbours(cx, cy, width, height):
                    if not closed[ny][nx] and not labels[ny][nx]:
                        labels[ny][nx] = next_label
                        queue.append((nx, ny))
    return labels


def _connect_and_keep_central(
    closed: list[list[bool]], width: int, height: int, min_start_degree: int
) -> bool:
    """让可走区域只剩一块：离棋盘中心最近的可走格所在的那一块。

    被洞隔开的其他块先试着接回来：一个洞如果四邻格里有两块不同的可走区域，就把它补回可走当“门”。
    接不回来的块整个改成挖掉。一块可走格都没有时返回 False。
    """
    labels = _label_components(closed, width, height)
    for _ in range(MAX_GATE_PASSES):
        gates = [
            (x, y)
            for y in range(height)
            for x in range(width)
            if closed[y][x]
            and len({labels[ny][nx] for nx, ny in _neighbours(x, y, width, height) if labels[ny][nx]}) >= 2
        ]
        if not gates:
            break
        for x, y in gates:
            closed[y][x] = False
        labels = _label_components(closed, width, height)
    origin = None
    for min_degree in (min_start_degree, 1):    # 先找够格当起点的，找不到再退而求其次
        origin = _nearest_open(closed, width, height, min_degree)
        if origin is not None:
            break
    if origin is None:
        return False
    main = labels[origin[1]][origin[0]]
    for y in range(height):
        for x in range(width):
            if not closed[y][x] and labels[y][x] != main:
                closed[y][x] = True
    return True


def _nearest_open(closed: list[list[bool]], width: int, height: int, min_degree: int) -> tuple[int, int] | None:
    """离棋盘中心最近、并且至少有 min_degree 个可走邻格的可走格（并列取行号、列号小的）。"""
    best, best_key = None, None
    for y in range(height):
        for x in range(width):
            if closed[y][x] or _open_degree(closed, x, y, width, height) < min_degree:
                continue
            key = (_centre_distance(x, y, width, height), y, x)
            if best_key is None or key < best_key:
                best, best_key = (x, y), key
    return best


def _prune_dead_ends(closed: list[list[bool]], width: int, height: int) -> int:
    """反复剪掉死胡同（可走邻格数 ≤ 1 的可走格），直到一个都不剩；返回剪掉的格数。

    剪掉一个死胡同只会让它的邻格少一个邻居，所以用队列增量维护，整个过程是 O(格子数)。
    """
    degree = [[_open_degree(closed, x, y, width, height) for x in range(width)] for y in range(height)]
    queue = deque((x, y) for y in range(height) for x in range(width) if not closed[y][x] and degree[y][x] <= 1)
    pruned = 0
    while queue:
        x, y = queue.popleft()
        if closed[y][x]:
            continue
        closed[y][x] = True
        pruned += 1
        for nx, ny in _neighbours(x, y, width, height):
            if not closed[ny][nx]:
                degree[ny][nx] -= 1
                if degree[ny][nx] <= 1:
                    queue.append((nx, ny))
    return pruned


def _isolates(closed: list[list[bool]], x: int, y: int, width: int, height: int) -> bool:
    """(x, y) 已经被改成挖掉之后，调用这个看它有没有把可走区域切成几块。

    原来连通的区域去掉一格之后还连不连通，只取决于这一格原来的可走邻格现在是否还互相连着。
    """
    nbrs = [(nx, ny) for nx, ny in _neighbours(x, y, width, height) if not closed[ny][nx]]
    if len(nbrs) < 2:
        return False
    reached = {nbrs[0]}                  # 只从第一个邻格出发泛洪，其余邻格要靠路走得到
    queue = deque([nbrs[0]])
    while queue:
        cx, cy = queue.popleft()
        for nx, ny in _neighbours(cx, cy, width, height):
            if not closed[ny][nx] and (nx, ny) not in reached:
                reached.add((nx, ny))
                queue.append((nx, ny))
    return any(cell not in reached for cell in nbrs)


def _balance_holes(
    rng: random.Random, closed: list[list[bool]], width: int, height: int, target: int
) -> None:
    """把洞数调回 target（补门、剪死胡同之后可能多了或少了）。

    补回可走的洞必须有 ≥ 2 个可走邻格：它自己不会是死胡同，邻格的邻格数只增不减，
    而且它一定接在唯一那块可走区域上，所以这一步只会让地图更好。
    新挖掉的格子，它的每个可走邻格都得已经有 ≥ 3 个可走邻格（挖完还剩 ≥ 2 个），优先贴着旧洞挖；
    挖下去会把区域切开的不挖。找不到合适的格子就提前停下，洞数会有一点偏差。
    """
    holes = sum(row.count(True) for row in closed)
    while holes > target:
        candidates = [
            (x, y)
            for y in range(height)
            for x in range(width)
            if closed[y][x] and _open_degree(closed, x, y, width, height) >= 2
        ]
        if not candidates:
            break
        x, y = candidates[rng.randrange(len(candidates))]
        closed[y][x] = False
        holes -= 1
    blocked: set[tuple[int, int]] = set()
    while holes < target:
        candidates = []
        for y in range(height):
            for x in range(width):
                if closed[y][x] or (x, y) in blocked:
                    continue
                nbrs = list(_neighbours(x, y, width, height))
                if all(closed[ny][nx] or _open_degree(closed, nx, ny, width, height) >= 3 for nx, ny in nbrs):
                    candidates.append((x, y))
        if not candidates:
            break
        near_holes = [cell for cell in candidates if _near_hole(closed, *cell, width, height)]
        pool = near_holes or candidates
        x, y = pool[rng.randrange(len(pool))]
        closed[y][x] = True
        if _isolates(closed, x, y, width, height):
            closed[y][x] = False
            blocked.add((x, y))
            continue
        holes += 1


def _full_map(width: int, height: int) -> GameMap:
    """整张棋盘都可走、起点在中心。"""
    cells = tuple(tuple(True for _ in range(width)) for _ in range(height))
    return GameMap(width, height, cells, (width // 2, height // 2))


def _try_build(
    rng: random.Random, width: int, height: int, hole_count: int, limits: MapLimits
) -> GameMap | None:
    """按 hole_count 个洞试生成一次；不合格返回 None。"""
    closed = _dig_holes(rng, width, height, hole_count)
    if not _connect_and_keep_central(closed, width, height, limits.min_start_degree):
        return None
    if width >= 2 and height >= 2:
        _prune_dead_ends(closed, width, height)
    _balance_holes(rng, closed, width, height, hole_count)
    start = _nearest_open(closed, width, height, limits.min_start_degree)
    if start is None:
        return None
    cells = tuple(tuple(not c for c in row) for row in closed)
    game_map = GameMap(width, height, cells, start)
    return None if map_problems(game_map, limits) else game_map


def _check_size(width: int, height: int) -> tuple[int, int]:
    """generate_map 唯一会抛异常的地方：尺寸不是整数或小于 1 时不存在合法地图。"""
    try:
        width, height = int(width), int(height)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"width / height 必须是整数，收到 {width!r}、{height!r}") from None
    if width < 1 or height < 1:
        raise ValueError(f"棋盘尺寸必须 ≥ 1×1，收到 {width}×{height}")
    return width, height


def _check_density(hole_density: float) -> float:
    """把 hole_density 裁到 0～MAX_HOLE_DENSITY；传进来的是 NaN 或根本不是数字时按 0 处理。"""
    try:
        density = float(hole_density)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    if math.isnan(density):
        return 0.0
    return min(max(density, 0.0), MAX_HOLE_DENSITY)


def generate_map_with_report(
    rng: random.Random, width: int, height: int, hole_density: float
) -> tuple[GameMap, MapReport]:
    """和 generate_map 相同，但额外返回这次生成的诊断信息（有没有回退、试了几次）。"""
    width, height = _check_size(width, height)
    requested = _check_density(hole_density)
    limits = limits_for(width, height)
    attempts = 0
    for level in range(MAX_DENSITY_LEVELS):
        density = requested * DENSITY_DECAY ** level
        hole_count = int(density * width * height + 0.5)      # 四舍五入到整数格
        fallback = FALLBACK_NONE if level == 0 else FALLBACK_DENSITY
        if hole_count == 0:
            # 密度是 0（或降档后四舍五入成 0）：要的就是整张棋盘都可走，直接给。
            return _full_map(width, height), MapReport(requested, 0.0, attempts, fallback)
        for _ in range(MAX_ATTEMPTS):
            attempts += 1
            game_map = _try_build(rng, width, height, hole_count, limits)
            if game_map is not None:
                return game_map, MapReport(requested, density, attempts, fallback)
    # 全部失败：整张棋盘都可走、起点在中心。limits_for 的封顶保证它一定通过 map_problems
    # （可走格占比 1、全连通、死胡同和起点邻格数按它的实际值放宽、纵深按它的最远步数封顶）。
    return _full_map(width, height), MapReport(requested, 0.0, attempts, FALLBACK_FULL)


def generate_map(rng: random.Random, width: int, height: int, hole_density: float) -> GameMap:
    """生成一张 width × height 的随机地图，大约 hole_density（0～0.4）的格子被挖掉。

    只用传入的 rng 产生随机数；同样的 rng 状态一定得到同样的地图。
    每张返回的地图都通过 map_problems 的全部校验；width、height ≥ 1 时不会抛异常。
    """
    return generate_map_with_report(rng, width, height, hole_density)[0]
