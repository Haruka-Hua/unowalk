"""存档：把一局对局的完整状态（Session 和其中的 Game）存成 JSON，下次可以原样接着玩。

- 自动存档位 AUTO：界面层每处理完一次操作就覆盖写一次；
- 手动存档位 MANUAL：对局中按 F1 / F2 / F3 写入。
文件放在用户数据目录下的 unowalk/saves/<存档位>.json；
可以用环境变量 UNOWALK_SAVE_DIR 换一个目录（测试时用）。
读回来的状态和存档那一刻完全一样，包括随机数发生器的状态，所以之后的发展也一致。
"""

from __future__ import annotations

import json
import os
import random
import sys
import traceback
from pathlib import Path

from .game import Card, Game, Tile, TurnResult
from .maps import GameMap
from .session import (
    RUN_ENDED,
    TOWER_OVER,
    TOWER_WON,
    FloorConfig,
    Level,
    RunResult,
    Session,
)

SAVE_VERSION = 1
AUTO = "auto"
MANUAL = ("slot1", "slot2", "slot3")
SLOTS = (AUTO,) + MANUAL
END_STATES = (RUN_ENDED, TOWER_OVER, TOWER_WON)     # 一局已经打完的状态


def save_dir() -> Path:
    """存档目录：默认用户数据目录下的 unowalk/saves。"""
    if os.environ.get("UNOWALK_SAVE_DIR"):
        return Path(os.environ["UNOWALK_SAVE_DIR"])
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return Path(base) / "unowalk" / "saves"


def save_path(directory, slot: str) -> Path:
    return Path(directory) / f"{slot}.json"


# ---------- 基础类型的转换 ----------

def _rng(rng: random.Random) -> list:
    version, keys, gauss = rng.getstate()
    return [version, list(keys), gauss]


def _restore_rng(data: list) -> random.Random:
    rng = random.Random()
    rng.setstate((data[0], tuple(data[1]), data[2]))
    return rng


def _pos(p) -> list:
    return [p[0], p[1]]


def _unpos(p) -> tuple:
    return (p[0], p[1])


def _card(c: Card) -> list:
    return [c.color, c.number, c.kind]


def _uncard(d) -> Card:
    return Card(d[0], d[1], d[2])


def _tile(t: Tile | None):
    return None if t is None else [t.color, t.number]


def _untile(d) -> Tile | None:
    return None if d is None else Tile(d[0], d[1])


def _map(m: GameMap) -> dict:
    return {
        "width": m.width,
        "height": m.height,
        "start": _pos(m.start),
        "cells": ["".join("." if open else "#" for open in row) for row in m.cells],
    }


def _unmap(d) -> GameMap:
    return GameMap(d["width"], d["height"],
                   tuple(tuple(ch == "." for ch in row) for row in d["cells"]),
                   _unpos(d["start"]))


def _config(c: FloorConfig | None):
    if c is None:
        return None
    return [c.turns, list(c.map_size), c.hole_density, sorted(c.kinds), c.target]


def _unconfig(d) -> FloorConfig | None:
    if d is None:
        return None
    return FloorConfig(d[0], (d[1][0], d[1][1]), d[2], frozenset(d[3]), d[4])


# ---------- Game ----------

def game_to_dict(g: Game) -> dict:
    return {
        "rng": _rng(g.rng),
        "map": _map(g.map),
        "turn_limit": g.turn_limit,
        "kinds": sorted(g.kinds),
        "board": [[_tile(t) for t in row] for row in g.board],
        "deck": [_card(c) for c in g.deck],
        "discard": [_card(c) for c in g.discard],
        "hand": [_card(c) for c in g.hand],
        "pos": _pos(g.pos),
        "path": [_pos(p) for p in g.path],
        "walked": [_pos(p) for p in sorted(g.walked)],
        "score": g.score,
        "turn": g.turn,
        "steps": g.steps,
        "finished": g.finished,
        "last_turn": None if g.last_turn is None else [
            g.last_turn.steps, g.last_turn.bonus, g.last_turn.drawn,
            g.last_turn.discarded, g.last_turn.reshuffled,
        ],
    }


def game_from_dict(d: dict) -> Game:
    g = Game.__new__(Game)
    g.rng = _restore_rng(d["rng"])
    g.map = _unmap(d["map"])
    g.turn_limit = d["turn_limit"]
    g.kinds = frozenset(d["kinds"])
    g.board = [[_untile(t) for t in row] for row in d["board"]]
    g.deck = list(map(_uncard, d["deck"]))
    g.discard = list(map(_uncard, d["discard"]))
    g.hand = list(map(_uncard, d["hand"]))
    g.pos = _unpos(d["pos"])
    g.path = list(map(_unpos, d["path"]))
    g.walked = set(map(_unpos, d["walked"]))
    g.score = d["score"]
    g.turn = d["turn"]
    g.steps = d["steps"]
    g.finished = d["finished"]
    lt = d["last_turn"]
    g.last_turn = None if lt is None else TurnResult(*lt)
    return g


# ---------- Session ----------

def session_to_dict(s: Session) -> dict:
    return {
        "state": s.state,
        "mode": s.mode,
        "floor": s.floor,
        "lives": s.lives,
        "total": s.total,
        "rng": _rng(s.rng),
        "config": _config(s.config),
        "levels": [{"map": _map(level.map), "target": level.target} for level in s.levels],
        "level": None if s.level is None else {"map": _map(s.level.map), "target": s.level.target},
        "game": None if s.game is None else game_to_dict(s.game),
        "result": None if s.result is None else [
            s.result.mode, s.result.floor, s.result.score, s.result.target, s.result.passed,
        ],
    }


def session_from_dict(d: dict) -> Session:
    s = Session.__new__(Session)
    s.state = d["state"]
    s.mode = d["mode"]
    s.floor = d["floor"]
    s.lives = d["lives"]
    s.total = d["total"]
    s.rng = _restore_rng(d["rng"])
    s.config = _unconfig(d["config"])
    s.levels = [Level(_unmap(level["map"]), level["target"]) for level in d["levels"]]
    s.level = None if d["level"] is None else Level(_unmap(d["level"]["map"]), d["level"]["target"])
    s.game = None if d["game"] is None else game_from_dict(d["game"])
    s.result = None if d["result"] is None else RunResult(*d["result"])
    return s


# ---------- 文件读写 ----------

def write_save(directory, slot: str, session: Session) -> None:
    """写入存档位（先写临时文件再替换，避免写到一半退出留下坏文件）。"""
    path = save_path(directory, slot)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": SAVE_VERSION, "session": session_to_dict(session)}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def read_save(directory, slot: str) -> Session | None:
    """读出存档位里的对局；存档位是空的、文件损坏或版本不兼容时返回 None。"""
    path = save_path(directory, slot)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") != SAVE_VERSION:
            raise ValueError(f"存档版本 {data.get('version')!r} 和当前的 {SAVE_VERSION} 不一致")
        return session_from_dict(data["session"])
    except FileNotFoundError:
        return None
    except Exception:
        print(f"[unowalk] 存档位 {slot} 读不出来，按空存档位处理：", file=sys.stderr)
        traceback.print_exc()
        return None


def delete_save(directory, slot: str) -> None:
    save_path(directory, slot).unlink(missing_ok=True)
