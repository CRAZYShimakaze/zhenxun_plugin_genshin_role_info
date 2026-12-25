import asyncio
import logging
from pathlib import Path
from threading import Lock

from nonebot.adapters.onebot.v11 import Bot, GroupMessageEvent

from ..utils.artifact_utils import get_artifact_suit
from ..utils.card_utils import PlayerInfo, group_info_path, player_info_path
from ..utils.image_utils import image_build
from ..utils.json_utils import load_json, save_json
from ..utils.panel_ranks import _collect_panel_ranks, _number, _read_object

_lock = Lock()
_log = logging.getLogger(__name__)


def _members(group_id, role, *, entry=None, reset=False):
    path = Path(group_info_path) / str(group_id) / "ranks.json"
    with _lock:
        ranks = load_json(path)
        if not isinstance(ranks, dict) or not isinstance(ranks.get(role, {}), dict):
            raise ValueError("群排名文件格式错误")
        if reset:
            if ranks.pop(role, None) is not None:
                save_json(ranks, path)
            return {}
        members = ranks.setdefault(role, {})
        if entry:
            uid, owner = entry
            if members.get(uid) != owner:
                members[uid] = owner
                save_json(ranks, path)
        return members


async def reset_group_role(group_id, role):
    await asyncio.to_thread(_members, group_id, role, reset=True)


def _eligible(data):
    items = data.get("圣遗物") or []
    if not all(isinstance(i, dict) and i.get("等级") == 20 for i in items):
        return False
    return len(get_artifact_suit(items)) >= 2


def _ranked(group_id, role, entry=None):
    rows = []
    for uid, owner in _members(group_id, role, entry=entry).items():
        if not uid.isdecimal() or not str(owner).isdecimal():
            continue
        roles = _read_object(Path(player_info_path) / f"{uid}.json").get("角色")
        data = roles.get(role) if isinstance(roles, dict) else None
        if not isinstance(data, dict):
            continue
        score = _number(data.get("评分"))
        try:
            if score is not None and _eligible(data):
                rows.append((round(score, 2), uid, int(owner)))
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(rows, key=lambda row: row[0], reverse=True)


async def get_group_panel_ranks(group_id, uid, role, data, calculator=None, *, lookup=False):
    if group_id is None:
        return None
    try:
        if not _eligible(data):
            return None
        rows = await asyncio.to_thread(_ranked, group_id, role)
        # The chart adds the displayed UID once, even on its first personal query.
        if lookup and not any(key == str(uid) for _, key, _ in rows):
            return None
        return await asyncio.to_thread(
            _collect_panel_ranks, Path(player_info_path), str(uid), role, data, calculator, rows
        )
    except Exception:
        _log.exception("群面板排名计算失败")
        return None


async def check_role(role_name, event, uid, score):
    if not isinstance(event, GroupMessageEvent) or _number(score) is None:
        return ""
    uid = str(uid)
    try:
        rows = await asyncio.to_thread(
            _ranked, event.group_id, role_name, (uid, str(event.user_id))
        )
    except (OSError, ValueError):
        _log.exception("群排名读写失败")
        return ""
    current = next((s for s, key, _ in rows if key == uid), None)
    if current is None:
        return ""
    if current == rows[0][0]:
        label = "最强"
    elif current == rows[-1][0]:
        label = "最菜"
    else:
        return ""
    tie = "并列" if sum(s == current for s, _, _ in rows) > 1 else ""
    return f"你是本群{tie}{label}{role_name}!\n"


async def group_role_message(bot: Bot, group_id: int, role: str, *, best: bool):
    from .. import _render_panel

    try:
        rows = await asyncio.to_thread(_ranked, group_id, role)
    except (OSError, ValueError):
        _log.exception("群排名读取失败")
        return "群排名读取失败，请稍后重试。"
    if not rows:
        return f"本群还没有{role}的有效面板。"
    if not best and rows[0][0] == rows[-1][0]:
        return f"本群{role}仅有一份有效面板或评分相同，暂不评最菜。"
    score, uid, owner = rows[0 if best else -1]
    try:
        player = await asyncio.to_thread(PlayerInfo, uid)
        img, rendered = await _render_panel(uid, role, player, group_id, lookup=True)
        if _number(rendered) is None:
            return "当前面板不符合排名条件，请更新面板后重试。"
        image = image_build(img=img, quality=90, mode="RGB")
    except Exception:
        _log.exception("群排名面板生成失败")
        return "群排名面板生成失败，请更新面板后重试。"
    try:
        member = await bot.get_group_member_info(group_id=group_id, user_id=owner)
        name = member["card"] or member["nickname"]
    except Exception:
        name = str(owner)
    label = "最强" if best else "最菜"
    tie = "并列" if sum(s == score for s, _, _ in rows) > 1 else ""
    return f"本群{tie}{label}{role}!仅根据圣遗物评分评判.\n由'{name}'查询\n" + image
