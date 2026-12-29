import asyncio
import logging
from pathlib import Path

from ..utils.artifact_utils import get_artifact_suit
from ..utils.card_utils import PlayerInfo, player_info_path
from ..utils.image_utils import image_build
from ..utils.panel_ranks import _collect_panel_ranks, _number
from ..utils.rank_utils import collect_role_rank_entries

_log = logging.getLogger(__name__)


def eligible_panel(data):
    items = data.get("圣遗物") or []
    if not all(isinstance(i, dict) and i.get("等级") == 20 for i in items):
        return False
    return len(get_artifact_suit(items)) >= 2


async def score_board(role):
    return await asyncio.to_thread(
        collect_role_rank_entries, player_info_path, role, eligible=eligible_panel
    )


async def get_panel_ranks(uid, role, data, calculator=None, *, entries=None):
    try:
        if entries is None:
            entries = await score_board(role)
        if not any(row["uid"] == str(uid) for row in entries):
            return None
        return await asyncio.to_thread(
            _collect_panel_ranks, Path(player_info_path), str(uid), role, data, calculator, entries
        )
    except Exception:
        _log.exception("全局面板排名计算失败")
        return None


def check_role(role_name, ranks, score):
    if ranks is None or ranks.cached_score is None or _number(score) is None:
        return ""
    current = ranks.cached_score
    if not ranks.scores or current >= max(ranks.scores):
        label = "最强"
    elif current <= min(ranks.scores):
        label = "最菜"
    else:
        return ""
    tie = "并列" if current in ranks.scores else ""
    return f"你是全局{tie}{label}{role_name}!\n"


async def group_role_message(role: str, *, best: bool):
    try:
        entries = await score_board(role)
    except (OSError, ValueError):
        _log.exception("全局排名读取失败")
        return "排名读取失败，请稍后重试。"
    if not entries:
        return f"还没有{role}的有效面板。"
    if not best and entries[0]["value"] == entries[-1]["value"]:
        return f"{role}仅有一份有效面板或评分相同，暂不评最菜。"
    from .. import _render_panel

    entry = entries[0 if best else -1]
    uid = entry["uid"]
    try:
        player = await asyncio.to_thread(PlayerInfo, uid)
        img, rendered, _ = await _render_panel(uid, role, player, entries=entries)
        if _number(rendered) is None:
            return "当前面板不符合排名条件，请更新面板后重试。"
        image = image_build(img=img, quality=90, mode="RGB")
    except Exception:
        _log.exception("排名面板生成失败")
        return "排名面板生成失败，请更新面板后重试。"
    label = "最强" if best else "最菜"
    tie = "并列" if sum(row["value"] == entry["value"] for row in entries) > 1 else ""
    return f"全局{tie}{label}{role}！仅按圣遗物评分评判。\n玩家：{entry['nickname']}\n" + image
