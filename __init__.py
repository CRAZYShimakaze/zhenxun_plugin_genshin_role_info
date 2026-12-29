import asyncio
import copy
import os
import random
import re
import time
from datetime import datetime

import httpx
import nonebot
from nonebot import Driver, on_command, on_message, on_regex
from nonebot.adapters.onebot.v11 import (
    Bot,
    GroupMessageEvent,
    Message,
    MessageEvent,
    MessageSegment,
)
from nonebot.adapters.onebot.v11.permission import GROUP, PRIVATE
from nonebot.params import CommandArg, RegexGroup
from nonebot.permission import SUPERUSER
from nonebot.plugin import PluginMetadata
from nonebot_plugin_apscheduler import scheduler

from zhenxun.configs.utils import PluginExtraData
from zhenxun.services.log import logger

# from zhenxun.plugins.call import capture
from zhenxun.utils.enum import PluginType

from .commands.binding import bind_uid, get_uid, unbind_uid
from .commands.group_role_cards import (
    check_role, eligible_panel, get_panel_ranks, group_role_message, score_board,
)
from .commands import equipment_commands
from .commands.mys_commands import (
    mys_update_panel,
    battle_record,
    exploration_record,
    _mys_role_error,
    _update_panel_from_mys,
    _query_battle_record,
    _query_exploration,
)
from .utils.download_utils import DownloadError
from .data_source.damage import get_role_dmg
from .data_source.draw_diagnosis import build_diagnosis
from .data_source.draw_artifact_card import draw_artifact_card
from .data_source.draw_role_rank_card import draw_role_rank_card
from .data_source.draw_role_card import MissingIconSourceError, draw_role_card
from .data_source.draw_update_card import draw_role_pic
from .utils.card_utils import (
    PlayerInfo,
    get_name_by_id,
    group_info_path,
    json_path,
    load_json,
    other_path,
    player_info_path,
    save_json,
)
from .utils.image_utils import image_build, load_image
from .utils.json_utils import get_message_at
from .utils.rank_utils import collect_damage_titles, collect_role_rank_entries, find_own_entry

__plugin_meta__ = PluginMetadata(
    name="原神角色面板",
    description="原神角色面板",
    homepage="https://github.com/CRAZYShimakaze/zhenxun_plugin_genshin_role_info",
    usage="""
    查询橱窗内角色的面板
    指令：
        原神绑定UID/uidXXX
        原神解绑
        #米游社更新面板 / 米游社更新原神面板
        深渊 / 深渊上期
        剧诗 / 剧诗上期
        幽境 / 危战 / 危战上期
        原神探索度
        #角色面板 (例:#刻晴面板、#刻晴面板@XXX、#刻晴面板+uid)
        #角色名诊断 (例:#胡桃诊断，使用自己的本地面板)
        #更新面板 / #刷新面板 / 更新原神面板 (uid)
        圣遗物导入
        #XX(花羽沙杯冠)适配
        #XX(花羽沙杯冠)推荐
        #XX(乐团/魔女/...)套推荐
        #XX(乐团/魔女/...)独立套推荐
        #XX(生命/攻击/精通)套推荐 (五星2+2，例:#胡桃精通套推荐)
        #XX独立(生命/攻击/精通)套推荐 (例:#胡桃独立精通套推荐)
        推荐命令末尾可加伤害序号 (例:#胡桃独立精通套推荐2)
        原神角色排行
        #最强XX (例:#最强甘雨)
        #最菜XX
        #XX排行默认查评分 (例:#胡桃排行、#胡桃评分排行)
        #XX伤害排行序号 (例:#胡桃伤害排行5)
        可指定命座筛选，例如 #胡桃0命伤害排行1
        圣遗物榜单
        群圣遗物榜单
    """.strip(),
    extra=PluginExtraData(
        author="CRAZYSHIMAKAZE",
        version="4.3.26",
        plugin_type=PluginType.NORMAL,
    ).to_dict(),
)
__zx_plugin_name__ = __plugin_meta__.name
__plugin_version__ = __plugin_meta__.extra.get("version")

enka_url = "https://enka.network/api/uid/{}"
microgg_url = "https://profile.microgg.cn/api/uid/{}"
headers = {"User-Agent": "Miao-Plugin/3.0"}

weapon_loc_url = "https://raw.githubusercontent.com/EnkaNetwork/API-docs/refs/heads/master/store/gi/locs.json"
api_url = [enka_url, microgg_url]
bind = on_regex(r"(?:原神绑定|绑定原神).*?(\d+)", priority=5, block=True)
unbind = on_command("原神解绑", priority=5, block=True)
card_list = on_command("原神角色排行", priority=4, block=True)

driver: Driver = nonebot.get_driver()

get_card = on_regex(r"^#\s*(.+?)面板(.*)$", priority=4, block=False)
role_diagnosis = on_regex(r"^#\s*([^\[\]\n]{1,32}?)诊断\s*$", priority=4, block=True)
update_card = on_regex(r"^(更新)原神面板\s*(\d*|\[CQ:at,qq=[0-9]+\])\s*$", priority=4, block=False)
group_best = on_regex(r"^#\s*最强(.+)$", priority=4)
group_worst = on_regex(r"^#\s*最菜(.+)$", priority=4)
ROLE_RANK_PATTERN = re.compile(
    r"^#\s*(.+?)(?:(\d+)(?:命座?|星魂)(?=伤害))?(评分|伤害|(?=排行$))(?:排行|榜单)(\d*)$"
)


async def is_role_rank(event: GroupMessageEvent) -> bool:
    match = ROLE_RANK_PATTERN.search(str(event.get_message()))
    return bool(match and get_role_name(match[1].strip()))


role_rank = on_regex(
    ROLE_RANK_PATTERN.pattern,
    rule=is_role_rank,
    permission=GROUP,
    priority=4,
    block=True,
)
artifact_adapt = on_regex(r"^#\s*(.*?)([花羽沙杯冠])适配$", priority=4)
artifact_recommend = on_regex(r"^#\s*(.*?)([花羽沙杯冠套])推荐(\d*)$", priority=4)
artifact_list = on_command("圣遗物榜单", aliases={"圣遗物排行"}, priority=4, block=True)
group_artifact_list = on_command("群圣遗物榜单", aliases={"群圣遗物排行"}, priority=4, block=True)
reset_best = on_regex(r"^#\s*重置最强(.+)$", permission=SUPERUSER, priority=3, block=False)
check_update = on_command("检查原神面板更新", permission=SUPERUSER, priority=3, block=True)
artifact_info = load_json(f"{json_path}/artifact.json")
role_info_json = load_json(f"{json_path}/role_info.json")
import_artifact = on_message(permission=PRIVATE, priority=1, block=False)
# import_artifact = on_notice(priority=1, block=False)
import_artifact_hint = on_command("圣遗物导入", priority=4, block=True)
check = on_command("gsck", permission=SUPERUSER, priority=4, block=True)
client = httpx.AsyncClient(timeout=120)


@mys_update_panel.handle()
async def _(event: MessageEvent):
    message = await _update_panel_from_mys(event, check_artifact)
    await mys_update_panel.finish(MessageSegment.reply(event.message_id) + message)


@battle_record.handle()
async def _(event: MessageEvent):
    message = await _query_battle_record(event)
    await battle_record.finish(MessageSegment.reply(event.message_id) + message)


@exploration_record.handle()
async def _(event: MessageEvent):
    message = await _query_exploration(event)
    await exploration_record.finish(MessageSegment.reply(event.message_id) + message)


@check.handle()
async def _(event: MessageEvent):
    uid = await get_msg_uid(event)
    url = f"https://enka.network/u/{uid}"
    # await capture(url)


def get_role_name(role):
    role_name = ""
    for item in role_info_json.keys():
        if role in role_info_json.get(item).get("别名", []) or role == item:
            role_name = item
            break
    return role_name

@role_diagnosis.handle()
async def diagnose_role(event: MessageEvent, args: tuple[str, ...] = RegexGroup()):
    name = get_role_name(args[0].strip())
    if not name:
        await role_diagnosis.finish("未识别原神角色，请发送如「#胡桃诊断」。")
    try:
        uid = await get_uid(event.user_id)
        if not uid:
            await role_diagnosis.finish("请先发送「绑定原神UID数字」绑定账号。")
        result = await asyncio.to_thread(build_diagnosis, uid, name)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError) as exc:
        logger.warning(f"原神角色诊断失败：{name} / {type(exc).__name__}")
        result = "角色面板数据不完整，请发送「#更新面板」后重试。"
    await role_diagnosis.finish(result, at_sender=False)


async def get_msg_uid(event):
    at_user = get_message_at(event.json())
    user_qq = at_user[0] if at_user else event.user_id
    uid = await get_uid(user_qq)
    # uid = genshin_user.uid if genshin_user else None
    if not uid:
        await artifact_list.finish(  # MessageSegment.reply(event.message_id) +
            "请发送'绑定原神uidxxxx'后再查询！"
        )
    print(f"UID={uid}")
    return uid


async def get_enka_info(uid, update_info, event):
    update_role_list = []
    if not os.path.exists(f"{player_info_path}/{uid}.json") or update_info:
        status_hint_map = {
            400: "UID 格式错误...",
            404: "玩家不存在（MHY 服务器说的）...",
            424: "查询接口维护中...",
            429: "请求频率限制（被我的或者MHY的服务器）...",
            500: "服务器错误...",
            503: "我搞砸了...",
        }
        req = None
        for url_template in api_url[:2]:
            url = url_template.format(uid)
            try:
                print(f"请求 {url}...")
                req = await client.get(url=url, headers=headers, follow_redirects=True)
            except Exception as e:
                print(f"请求失败: {e}")
                continue

            if req.status_code == 200:
                break
            else:
                print(f"状态码异常: {req.status_code}")
        else:
            status_code = req.status_code if req else None
            hint = status_hint_map.get(status_code, "未知问题...")

            return await get_card.finish(hint)

        data = req.json()
        player_info = PlayerInfo(uid)
        player_info.set_player(data["playerInfo"])
        if data.get("avatarInfoList", ""):
            for role in data["avatarInfoList"]:
                try:
                    player_info.set_role(role)
                    update_role_list.append(get_name_by_id(str(role["avatarId"])))
                except Exception as e:
                    await get_card.send(str(e))
            player_info.save()
        else:
            guide = load_image(f"{other_path}/collections.png")
            guide = image_build(img=guide, quality=90, mode="RGB")
            return await get_card.finish(  # MessageSegment.reply(event.message_id) +
                guide + "在游戏中打开显示详情选项!"
            )
    else:
        player_info = PlayerInfo(uid)
    return player_info, update_role_list


async def check_artifact(event, player_info, roles_list, uid, group_save):
    artifact_all = player_info.data["圣遗物列表"]
    pos_name = ["生之花", "死之羽", "时之沙", "空之杯", "理之冠"]
    for i in range(5):
        for item in player_info.data["圣遗物列表"][i]:
            if "角色" not in item:
                item["角色"] = ""
            elif item["角色"] in roles_list:
                item["角色"] = ""
        for role_name in roles_list:
            role_data = player_info.get_roles_info(role_name)
            artifact_list = [{} for _ in range(5)]
            if "圣遗物" not in role_data:
                continue
            for j in range(len(role_data["圣遗物"])):
                artifact_list[pos_name.index(role_data["圣遗物"][j]["部位"])] = role_data["圣遗物"][j]
            artifact_copy = copy.deepcopy(artifact_list[i])
            if artifact_copy.get("等级", 0) >= 10:
                artifact_copy["角色"] = role_name
                # PlayerInfo.save merges source variants using artifact stats.
                artifact_all[i].append(artifact_copy)
    roles_list = player_info.get_roles_list()
    player_info.data["圣遗物榜单"] = []
    player_info.data["大毕业圣遗物"] = 0
    player_info.data["小毕业圣遗物"] = 0

    for role_name in roles_list:
        role_data = player_info.get_roles_info(role_name)
        try:
            _, _ = await draw_role_card(uid, role_data, player_info, __plugin_version__, only_cal=True)
        except:
            pass
    player_info.save()
    if group_save and isinstance(event, GroupMessageEvent):
        check_group_artifact(event, player_info)


async def check_role_avaliable(role_name, roles_list, event):
    if not roles_list:
        guide = load_image(f"{other_path}/collections.png")
        guide = image_build(img=guide, quality=90, mode="RGB")
        await get_card.finish(  # MessageSegment.reply(event.message_id) +
            guide + "无角色信息,在游戏中将角色放入展柜并输入#更新面板!",
            at_sender=False,
        )
    if role_name not in roles_list:
        await get_card.finish(  # MessageSegment.reply(event.message_id) +
            f"角色展柜里没有{role_name}的信息哦!可查询:{','.join(roles_list)}",
            at_sender=False,
        )


@bind.handle()
async def _(event: MessageEvent, arg: tuple[str, ...] = RegexGroup()):
    msg = arg[0].strip()
    uid = await get_uid(event.user_id)
    if not msg.isdigit():
        await bind.finish(  # MessageSegment.reply(event.message_id) +
            "uid/id必须为纯数字！", at_senders=False
        )
    msg = int(msg)
    if uid:
        await bind.finish(  # MessageSegment.reply(event.message_id) +
            f"您已绑定过uid：{uid}，如果希望更换uid，请先发送原神解绑"
        )
    else:
        if not check_uid(msg):
            await bind.finish(  # MessageSegment.reply(event.message_id) +
                f"绑定的uid{msg}不合法，请重新绑定!"
            )
        bind_uid(event.user_id, msg)
        await bind.finish(  # MessageSegment.reply(event.message_id) +
            f"已成功添加原神uid：{msg}\n"
            "在游戏内公开要查询的角色及其详情，然后发送「#更新面板」。\n"
            "发送「#角色名面板」查看角色，例如「#刻晴面板」。\n"
            "发送「圣遗物榜单」查看自己的装备评分排行。"
        )


@unbind.handle()
async def _(event: MessageEvent):
    if unbind_uid(event.user_id):
        await unbind.send(  # MessageSegment.reply(event.message_id) +
            "用户数据删除成功..."
        )


@import_artifact_hint.handle()
async def _():
    return await equipment_commands.send_import_instructions(import_artifact_hint)


@import_artifact.handle()
async def import_artifact(bot: Bot, event):
    return await equipment_commands.import_equipment_file(bot, event)


@artifact_adapt.handle()
# @gold_cost(coin=1, percent=1)
async def test(bot: Bot, event: MessageEvent, args: tuple[str, ...] = RegexGroup()):
    return await equipment_commands.show_equipment_fit(event, args, artifact_adapt)


@artifact_recommend.handle()
# @gold_cost(coin=1, percent=1)
async def test(bot: Bot, event: MessageEvent, args: tuple[str, ...] = RegexGroup()):
    return await equipment_commands.recommend_equipment(event, args, artifact_recommend)


@group_artifact_list.handle()
# @gold_cost(coin=1, percent=1)
async def _(bot: Bot, event: MessageEvent):
    group_id = event.group_id
    if not os.path.exists(f"{group_info_path}/{group_id}.json"):
        return await group_artifact_list.finish(  # MessageSegment.reply(event.message_id) +
            "未收录任何圣遗物信息,请先进行查询!"
        )
    else:
        group_artifact_info = load_json(f"{group_info_path}/{group_id}.json")
        img, _ = await draw_artifact_card(
            "群圣遗物榜单",
            None,
            group_id,
            group_artifact_info,
            None,
            None,
            __plugin_version__,
            1,
        )
        await group_artifact_list.send(  # MessageSegment.reply(event.message_id) +
            img
        )


@role_rank.handle()
# @gold_cost(coin=1, percent=1)
async def _(
    event: GroupMessageEvent,
    args: tuple[str, str | None, str, str] = RegexGroup(),
):
    role_text, rank_text, metric, damage_index_text = args
    metric = metric or "评分"
    role_name = get_role_name(role_text.strip())
    if not role_name:
        return await role_rank.finish()
    if rank_text and (len(rank_text) != 1 or int(rank_text) > 6):
        return await role_rank.finish("请输入 0 到 6 的命座等级。", at_sender=False)
    rank_filter = int(rank_text) if rank_text else None
    role_label = f"{role_name}{rank_filter}命" if rank_filter is not None else role_name
    if metric == "伤害" and (
        not damage_index_text or int(damage_index_text) < 1
    ):
        damage_titles = await asyncio.to_thread(
            collect_damage_titles, player_info_path, role_name, get_role_dmg,
            eligible=eligible_panel, rank_filter=rank_filter,
        )
        if damage_titles:
            damage_items = "\n".join(
                f"{index}. {title}"
                for index, title in enumerate(damage_titles, start=1)
            )
            return await role_rank.finish(
                f"请指定{role_label}伤害面板中的项目序号，例如："
                f"#{role_label}伤害排行1\n"
                f"各数字对应的伤害项目：\n{damage_items}",
                at_sender=False,
            )
        return await role_rank.finish(
            f"请指定{role_label}伤害面板中的项目序号，例如："
            f"#{role_label}伤害排行1\n"
            f"暂未找到{role_label}的伤害面板，请先#更新面板后重试。",
            at_sender=False,
        )
    if metric == "评分" and damage_index_text:
        return await role_rank.finish(
            f"评分排行不需要项目序号，请发送：#{role_name}评分排行",
            at_sender=False,
        )
    damage_index = int(damage_index_text) if damage_index_text else None
    if metric == "伤害":
        entries = await asyncio.to_thread(
            collect_role_rank_entries, player_info_path, role_name,
            eligible=eligible_panel, damage_calculator=get_role_dmg,
            damage_index=damage_index, rank_filter=rank_filter,
        )
    else:
        entries = await score_board(role_name)
    if not entries:
        if metric == "伤害":
            return await role_rank.finish(
                f"暂无可用于{role_label}第{damage_index}个伤害项目的排行数据，"
                "请确认序号未超出伤害面板范围，并#更新面板。",
                at_sender=False,
            )
        return await role_rank.finish(
            f"暂无可用于{role_name}{metric}排行的数据，"
            "请先#更新面板。",
            at_sender=False,
        )
    own_entry = find_own_entry(entries, player_info_path, event.user_id)
    image = await draw_role_rank_card(
        f"{role_label}{metric}排行{damage_index or ''}",
        role_name,
        entries,
        __plugin_version__,
        metric,
        own_entry=own_entry,
    )
    await role_rank.send(image_build(image, quality=90), at_sender=False)


@artifact_list.handle()
# @gold_cost(coin=1, percent=1)
async def _(bot: Bot, event: MessageEvent):
    uid = await get_msg_uid(event)
    if not os.path.exists(f"{player_info_path}/{uid}.json"):
        return await artifact_list.finish(  # MessageSegment.reply(event.message_id) +
            "未收录任何角色信息,请先进行角色查询!", at_sender=False
        )
    else:
        player_info = PlayerInfo(uid)
        if not player_info.data["圣遗物榜单"]:
            return await artifact_list.finish(  # MessageSegment.reply(event.message_id) +
                "未收录任何圣遗物信息,请先输入'#更新面板'命令!", at_sender=False
            )
        roles_list = player_info.get_roles_list()
        img, text = await draw_artifact_card(
            "圣遗物榜单",
            None,
            uid,
            player_info.data["圣遗物榜单"],
            player_info.data["大毕业圣遗物"],
            player_info.data["小毕业圣遗物"],
            __plugin_version__,
        )
        await artifact_list.send(  # MessageSegment.reply(event.message_id) +
            img + text, at_sender=False
        )  # + f"\n数据来源:{','.join(roles_list)}", at_sender=True)


@get_card.handle()
@update_card.handle()
async def _(event: MessageEvent, args: tuple[str, ...] = RegexGroup()):
    role = args[0].strip()
    at_user = args[1].strip()
    is_update = role in {"更新", "刷新"}
    if not is_update:
        role = get_role_name(role)
    if not role:
        return
    if at_user.isdigit():
        uid = int(at_user)
    else:
        uid = await get_msg_uid(event)
    if is_update:
        if at_user:
            await update(event, uid, group_save=False)
        else:
            await update(event, uid, group_save=True)
    else:
        await gen(event, uid, role, at_user=at_user)


@group_best.handle()
async def _(event: GroupMessageEvent, args: tuple[str, ...] = RegexGroup()):
    role = get_role_name(args[0].strip())
    if role:
        message = await group_role_message(role, best=True)
        await group_best.finish(message, at_sender=False)


@group_worst.handle()
async def _(event: GroupMessageEvent, args: tuple[str, ...] = RegexGroup()):
    role = get_role_name(args[0].strip())
    if role:
        message = await group_role_message(role, best=False)
        await group_worst.finish(message, at_sender=False)


@reset_best.handle()
async def _(event: GroupMessageEvent, args: tuple[str, ...] = RegexGroup()):
    role = get_role_name(args[0].strip())
    if not role:
        return
    await reset_best.finish(f"{role}已按全局面板缓存实时排名，无需重置。")


@card_list.handle()
async def _(event: MessageEvent, arg: Message = CommandArg()):
    msg = arg.extract_plain_text().strip().split()
    if msg:
        return
    uid = await get_msg_uid(event)
    await get_char(uid, event)


async def get_char(uid, event):
    player_info, _ = await get_enka_info(uid, update_info=False, event=event)
    roles_list = player_info.get_roles_list()
    if not roles_list:
        guide = load_image(f"{other_path}/collections.png")
        guide = image_build(img=guide, quality=90, mode="RGB")
        await get_card.finish(  # MessageSegment.reply(event.message_id) +
            guide + "无角色信息,在游戏中将角色放入展柜并输入#更新面板XXXX(uid)!",
            at_sender=False,
        )
    else:
        await card_list.send(  # MessageSegment.reply(event.message_id) +
            await draw_role_pic(uid, roles_list, player_info), at_sender=False
        )


# @gold_cost(coin=1, percent=1)
async def gen(event: MessageEvent, uid, role_name, at_user):
    player_info, _ = await get_enka_info(uid, update_info=False, event=event)
    roles_list = player_info.get_roles_list()
    await check_role_avaliable(role_name, roles_list, event)
    try:
        img, score, ranks = await _render_panel(
            uid, role_name, player_info, show_ranks=isinstance(event, GroupMessageEvent)
        )
    except (DownloadError, MissingIconSourceError):
        return await get_card.finish(
            "角色数据尚未适配,请耐心等待...",
            at_sender=False,
        )
    msg = "" if at_user else check_role(role_name, ranks, score)
    img = image_build(img=img, quality=90, mode="RGB")
    await get_card.send(  # MessageSegment.reply(event.message_id) +
        msg + img, at_sender=False
    )


async def _render_panel(uid, role_name, player_info, *, show_ranks=True, entries=None):
    role_data = player_info.get_roles_info(role_name)
    panel_ranks = None
    if show_ranks:
        panel_ranks = await get_panel_ranks(
            uid, role_name, role_data, get_role_dmg, entries=entries
        )
    img, score = await draw_role_card(
        uid,
        role_data,
        player_info,
        __plugin_version__,
        only_cal=False,
        panel_ranks=panel_ranks,
    )
    return img, score, panel_ranks


# @gold_cost(coin=1, percent=1)
async def update(event: MessageEvent, uid, group_save):
    if os.path.exists(f"{player_info_path}/{uid}.json"):
        data = load_json(f"{player_info_path}/{uid}.json")
        if "玩家信息" in data.keys():
            given_time_str = data["玩家信息"]["更新时间"]
            given_time = datetime.strptime(given_time_str, "%Y-%m-%d %H:%M:%S")

            # 获取当前时间的datetime对象
            current_time = datetime.now()

            # 计算时间差并转换为秒数
            time_difference_seconds = (current_time - given_time).total_seconds()
            mod_time = os.path.getmtime(f"{player_info_path}/{uid}.json")
            cd_time = int(time.time() - mod_time)
            if time_difference_seconds < 60:
                await get_card.finish(  # MessageSegment.reply(event.message_id) +
                    f"{60 - cd_time}秒后可再次更新!", at_sender=False
                )
    player_info, update_role_list = await get_enka_info(uid, update_info=True, event=event)
    await check_artifact(event, player_info, update_role_list, uid, group_save)
    await get_card.send(  # MessageSegment.reply(event.message_id) +
        await draw_role_pic(uid, update_role_list, player_info)
    )


def check_group_artifact(event, player_info):
    if not os.path.exists(f"{group_info_path}/{event.group_id}.json"):
        group_artifact_info = []
    else:
        group_artifact_info = load_json(f"{group_info_path}/{event.group_id}.json")
    group_player_info = copy.deepcopy(player_info.data["圣遗物榜单"])
    for item in group_player_info:
        item["QQ"] = event.user_id
        if item not in group_artifact_info:
            group_artifact_info.append(item)
    group_artifact_info_20 = sorted(group_artifact_info, key=lambda x: float(x["评分"]), reverse=True)[:20]
    save_json(group_artifact_info_20, f"{group_info_path}/{event.group_id}.json")


def check_uid(uid):
    return re.search(r"^[123456789]\d{8}$", str(uid)) is not None


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


async def get_update_info():
    url = "https://raw.githubusercontent.com/CRAZYShimakaze/zhenxun_plugin_genshin_role_info/main/README.md"
    try:
        version = await client.get(url, follow_redirects=True)
        version = re.search(r"\*\*\[v\d.\d.\d]((?:.|\n)*?)\*\*", str(version.text))
    except Exception as e:
        print(f"{__zx_plugin_name__}插件获取更新内容失败，请检查github连接性是否良好!: {e}")
        return ""
    return version.group(1).strip()


async def _get_update_message():
    url = "https://raw.githubusercontent.com/CRAZYShimakaze/zhenxun_plugin_genshin_role_info/main/__init__.py"
    try:
        version = await client.get(url, follow_redirects=True)
        version = re.search(r'version="(\d+\.\d+\.\d+)"', str(version.text))
    except Exception as e:
        print(f"{__zx_plugin_name__}插件检查更新失败，请检查github连接性是否良好!: {e}")
        return None
    if not version:
        print(f"{__zx_plugin_name__}插件检查更新失败，远端版本号格式无效")
        return None
    latest_version = version.group(1)
    if _version_key(latest_version) <= _version_key(__plugin_version__):
        return None
    update_info = await get_update_info()
    return f"检测到{__zx_plugin_name__}插件有更新(当前V{__plugin_version__},最新V{latest_version})！请前往github下载！\n本次更新内容如下:\n{update_info}"


async def _notify_update_to_superusers():
    message = await _get_update_message()
    if not message:
        return
    bot = nonebot.get_bot()
    for admin in bot.config.superusers:
        await bot.send_private_msg(user_id=int(admin), message=message)


@check_update.handle()
async def _check_update():
    message = await _get_update_message()
    if message:
        await check_update.send(message)


@driver.on_startup
async def _():
    scheduler.add_job(
        _notify_update_to_superusers,
        "cron",
        hour=random.randint(9, 22),
        minute=random.randint(0, 59),
        id="genshin_role_info",
    )
