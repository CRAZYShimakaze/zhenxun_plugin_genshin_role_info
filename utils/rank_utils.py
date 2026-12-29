from __future__ import annotations

from collections.abc import Callable, Mapping
import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any


RankEntry = dict[str, Any]
DamageCalculator = Callable[[dict], Mapping[str, tuple[str, ...]] | None]


def _number(value: object) -> float | None:
    try:
        number = float(str(value).replace(",", "").rstrip("%"))
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def select_damage_metric(
    damage: Mapping[str, tuple[str, ...]] | None,
    damage_index: int,
) -> tuple[str, float, float | None] | None:
    """Select a one-based row from the rendered role damage table."""
    rows = [item for item in (damage or {}).items() if item[0] != "额外说明"]
    if damage_index < 1 or damage_index > len(rows):
        return None
    title, values = rows[damage_index - 1]
    # Miao ``type: text`` rows are explanatory output, not damage metrics.
    if getattr(values, "is_text", False):
        return None
    if not values or (expected := _number(values[0])) is None:
        return None
    critical = _number(values[1]) if len(values) > 1 else None
    return title, expected, critical


def _rank_level(role_data: Mapping[str, object]) -> int | None:
    ranks = role_data.get("命座")
    return len(ranks) if isinstance(ranks, list) else None


def _total_stat(properties: Mapping[str, object], stat: str) -> float:
    return float(properties.get(f"基础{stat}", 0) or 0) + float(
        properties.get(f"额外{stat}", 0) or 0
    )


def _percent(value: object) -> str:
    return f"{float(value or 0) * 100:.1f}%"


def build_rank_entry(
    uid: str,
    nickname: str,
    role_data: dict,
) -> RankEntry | None:
    properties = role_data.get("属性")
    if not isinstance(properties, Mapping):
        return None

    value = _number(role_data.get("评分"))
    if value is None:
        return None

    rows = [
        ("生命值", f"{_total_stat(properties, '生命'):,.0f}"),
        ("暴击率", _percent(properties.get("暴击率"))),
        ("暴击伤害", _percent(properties.get("暴击伤害"))),
        ("元素精通", f"{float(properties.get('元素精通', 0) or 0):,.0f}"),
        ("元素充能效率", _percent(properties.get("元素充能效率"))),
    ]

    weapon = role_data.get("武器")
    weapon_info: dict[str, object] = {}
    if isinstance(weapon, Mapping):
        weapon_info = {
            "星级": weapon.get("星级", 1),
            "图标": weapon.get("图标", ""),
            "图标链接": weapon.get("图标链接", ""),
        }
        if "精炼等级" in weapon:
            weapon_info["精炼等级"] = weapon["精炼等级"]
    return {
        "uid": uid,
        "nickname": nickname,
        "rank": _rank_level(role_data),
        "value": value,
        "rows": rows,
        "weapon": weapon_info,
    }


def _read_object(path: Path) -> dict:
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


@lru_cache(maxsize=4096)
def _score_entries(path, version, eligible):
    # Cache only compact leaderboard fields; a changed player file gets a new key.
    payload = _read_object(path)
    roles = payload.get("角色")
    if not isinstance(roles, dict):
        return {}
    player = payload.get("玩家信息")
    nickname = player.get("昵称") if isinstance(player, dict) else None
    if not isinstance(nickname, str) or not nickname.strip() or nickname == "unknown":
        nickname = "无昵称"
    entries = {}
    for name, role in roles.items():
        try:
            if not isinstance(role, dict) or not eligible(role):
                continue
            entry = build_rank_entry(path.stem, nickname, role)
            if entry and entry["value"] >= 0:
                entry["value"] = round(entry["value"], 2)
                entries[name] = entry
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return entries


def _candidates(directory, role_name, eligible):
    for path in Path(directory).glob("*.json"):
        if not path.stem.isascii() or not path.stem.isdecimal():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        version = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        entry = _score_entries(path, version, eligible).get(role_name)
        if entry:
            yield path, version, entry


@lru_cache(maxsize=4096)
def _damage_table(path, version, role_name, calculator):
    roles = _read_object(path).get("角色")
    role = roles.get(role_name) if isinstance(roles, dict) else None
    if not isinstance(role, dict):
        return None
    return calculator(role)


def _damage_candidates(directory, role_name, eligible, calculator, rank_filter):
    for path, version, entry in _candidates(directory, role_name, eligible):
        if rank_filter is not None and entry["rank"] != rank_filter:
            continue
        try:
            result = _damage_table(path, version, role_name, calculator)
        except Exception:
            # A failed calculation for one player must not discard the whole board.
            continue
        if isinstance(result, Mapping):
            yield entry, result


def collect_damage_titles(directory, role_name, calculator, *, eligible, rank_filter=None):
    for _, damage in _damage_candidates(directory, role_name, eligible, calculator, rank_filter):
        titles = [str(title) for title in damage if title != "额外说明"]
        if titles:
            return titles
    return []


def collect_role_rank_entries(
    directory: str | Path,
    role_name: str,
    *,
    eligible: Callable[[dict], bool],
    damage_calculator: DamageCalculator | None = None,
    damage_index: int | None = None,
    rank_filter: int | None = None,
) -> list[RankEntry]:
    if damage_index is None:
        entries = [row.copy() for _, _, row in _candidates(directory, role_name, eligible)]
    elif damage_calculator is None:
        return []
    else:
        entries = []
        for row, damage in _damage_candidates(
            directory, role_name, eligible, damage_calculator, rank_filter
        ):
            metric = select_damage_metric(damage, damage_index)
            if metric is None:
                continue
            title, value, _ = metric
            entries.append(dict(row, value=value, damage_title=title))
    entries.sort(key=lambda row: (-row["value"], row["uid"]))
    for index, row in enumerate(entries, 1):
        if index == 1 or row["value"] != entries[index - 2]["value"]:
            position = index
        row["position"] = position
    return entries


def find_own_entry(entries, directory, user_id):
    uid = _read_object(Path(directory) / "qq2uid.json").get(str(user_id))
    if uid:
        uid = str(uid).strip()
        return next((row for row in entries if row["uid"] == uid), None)
    return None
