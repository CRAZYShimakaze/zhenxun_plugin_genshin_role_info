from nonebot import on_command, on_regex
from nonebot.adapters.onebot.v11 import Message, MessageEvent, MessageSegment

from zhenxun.services.log import logger

from ..reports.battle_records import BATTLE_COMMAND_PATTERN, build_battle_report, parse_battle_command
from ..data_source.draw_update_card import draw_role_pic
from ..utils.card_utils import PlayerInfo

mys_update_panel = on_command(
    "米游社更新原神面板", aliases={"#米游社更新面板"}, priority=3, block=True
)
battle_record = on_regex(BATTLE_COMMAND_PATTERN, priority=3, block=True)
_battle_record_inflight: set[int] = set()
exploration_record = on_regex(r"^\s*原神探索度\s*$", priority=3, block=True)
_exploration_inflight: set[int] = set()


def _mys_role_error(user: dict | None) -> str:
    if not user:
        return "请先发送「扫码登录」绑定米游社账号"
    roles = user.get("game_roles", {}).get("genshin", [])
    if not isinstance(roles, list) or not roles:
        return "当前米游社账号没有原神角色"
    chosen_count = sum(
        isinstance(role, dict) and role.get("is_chosen") is True for role in roles
    )
    if len(roles) > 1 and chosen_count != 1:
        return "检测到多个原神 UID，且无法确定米游社当前角色"
    return ""


async def _update_panel_from_mys(event: MessageEvent, check_artifact) -> str | Message:
    try:
        from ...mys_sign.data_store import load_user
        from ...mys_sign.mys_api import MysAPI
        from ..mys_sync import sync_single_genshin_uid
    except Exception as error:
        return f"加载米游社面板更新服务失败: {error}"

    user = load_user(event.user_id)
    if error := _mys_role_error(user):
        return error

    async def notify_captcha(link: str) -> None:
        await mys_update_panel.send(
            MessageSegment.reply(event.message_id)
            + "更新原神面板需要完成验证码，请在 3 分钟内打开链接：\n"
            + link
            + "\n验证完成后将自动继续更新"
        )

    api = MysAPI()
    try:
        result = await sync_single_genshin_uid(
            event.user_id,
            user,
            api,
            notify_captcha,
        )
    finally:
        await api.close()

    if result.status == "synced":
        player_info = PlayerInfo(result.uid)
        roles_list = player_info.get_roles_list()
        try:
            await check_artifact(event, player_info, roles_list, result.uid, True)
        except Exception as error:
            return (
                f"原神角色信息已更新，共更新 {result.role_count} 个角色；"
                f"圣遗物列表和榜单更新失败: {error}"
            )
        try:
            update_image = await draw_role_pic(result.uid, roles_list, player_info)
        except Exception as error:
            return (
                f"原神面板数据更新完成，共更新 {result.role_count} 个角色，"
                f"但更新图生成失败: {error}"
            )
        return update_image + (
            f"\n原神面板更新完成，共更新 {result.role_count} 个角色，"
            "已同步角色装备圣遗物及榜单"
        )
    if result.status == "failed":
        return f"原神面板更新失败: {result.error}"
    return "当前米游社账号无法确定唯一原神 UID"


async def _query_battle_record(event: MessageEvent) -> str | MessageSegment:
    query = parse_battle_command(event.get_plaintext())
    if query is None:
        return "请使用「深渊」「剧诗」或「幽境 / 危战」，末尾可加「上期」"
    if event.user_id in _battle_record_inflight:
        return "你的战绩正在查询中，请稍候"
    try:
        from ...mys_sign.data_store import load_user
        from ...mys_sign.mys_api import MysAPI
        from ..mys_sync import select_genshin_role

        user = load_user(event.user_id)
    except Exception:
        return "读取米游社登录状态失败，请稍后重试"
    if error := _mys_role_error(user):
        return error
    role = select_genshin_role(user)
    if not role or not role.get("game_uid") or not role.get("region"):
        return "米游社原神角色信息不完整，请重新扫码登录"

    async def notify_captcha(link: str) -> None:
        await battle_record.send(
            MessageSegment.reply(event.message_id)
            + "查询原神战绩需要完成验证码，请在 3 分钟内打开链接：\n"
            + link
            + "\n验证完成后将自动继续查询"
        )

    _battle_record_inflight.add(event.user_id)
    try:
        await battle_record.send(MessageSegment.reply(event.message_id) + "正在查询米游社战绩，请稍候…")
        api = MysAPI()
        try:
            data = await api.get_genshin_battle_records(
                user,
                uid=str(role["game_uid"]),
                region=str(role["region"]),
                kind=query.kind,
                schedule_type=query.schedule_type,
                captcha_notifier=notify_captcha,
            )
        finally:
            await api.close()
        report = build_battle_report(
            query.kind, data,
            uid=str(role["game_uid"]),
            nickname=str(role.get("nickname") or "旅行者"),
            schedule_type=query.schedule_type,
        )
        try:
            from ..reports.battle_render import render_battle_report

            image = await render_battle_report(report)
        except Exception as error:
            logger.warning(f"原神战绩图片生成失败: kind={query.kind}, error={type(error).__name__}")
            if report["empty_message"]:
                return report["empty_message"]
            summary = "\n".join(f"{item['label']}：{item['value']}" for item in report["metrics"])
            hero = report["hero"]
            return (
                f"{report['title']}（{report['period_label']}）\n"
                f"{hero['label']}：{hero['value']} {hero['unit']}\n{summary}\n"
                "战绩数据已获取，图片生成失败，请稍后重试"
            )
        return MessageSegment.image(image)
    except RuntimeError as error:
        return f"原神战绩查询失败：{error}"
    except Exception as error:
        logger.warning(f"原神战绩查询失败: kind={query.kind}, error={type(error).__name__}")
        return "原神战绩查询失败，请稍后重试"
    finally:
        _battle_record_inflight.discard(event.user_id)


async def _query_exploration(event: MessageEvent) -> str | MessageSegment:
    if event.user_id in _exploration_inflight:
        return "你的探索度正在查询中，请稍候"
    try:
        from ...mys_sign.data_store import load_user
        from ...mys_sign.mys_api import MysAPI
        from ..mys_sync import select_genshin_role

        user = load_user(event.user_id)
    except Exception:
        return "读取米游社登录状态失败，请稍后重试"
    if error := _mys_role_error(user):
        return error
    role = select_genshin_role(user)
    if not role or not role.get("game_uid") or not role.get("region"):
        return "米游社原神角色信息不完整，请重新扫码登录"

    async def notify_captcha(link: str) -> None:
        await exploration_record.send(
            MessageSegment.reply(event.message_id)
            + "查询原神探索度需要完成验证码，请在 3 分钟内打开链接：\n"
            + link
            + "\n验证完成后将自动继续查询"
        )

    _exploration_inflight.add(event.user_id)
    try:
        api = MysAPI()
        try:
            data = await api.get_genshin_exploration(
                user,
                uid=str(role["game_uid"]),
                region=str(role["region"]),
                captcha_notifier=notify_captcha,
            )
        finally:
            await api.close()
        from ..reports.exploration import build_exploration_report
        from ..reports.exploration_render import render_exploration_report

        report = build_exploration_report(
            data, uid=str(role["game_uid"]),
            nickname=str(role.get("nickname") or "旅行者"),
        )
        try:
            image = await render_exploration_report(report)
        except Exception as error:
            logger.warning(f"原神探索度图片生成失败: error={type(error).__name__}")
            if report["empty_message"]:
                return report["empty_message"]
            summary = "\n".join(
                f"{region['name']}：{region['percentage'] + '%' if region['available'] else '—'}"
                for region in report["regions"]
            )
            return f"原神探索度\n{summary}\n探索数据已获取，图片生成失败，请稍后重试"
        return MessageSegment.image(image)
    except RuntimeError as error:
        return f"原神探索度查询失败：{error}"
    except Exception as error:
        logger.warning(f"原神探索度查询失败: error={type(error).__name__}")
        return "原神探索度查询失败，请稍后重试"
    finally:
        _exploration_inflight.discard(event.user_id)
