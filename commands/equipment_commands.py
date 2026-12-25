import re

from ..utils.card_utils import json_path, load_json, player_info_path
from ..utils.download_utils import DownloadError
from ..data_source.draw_role_card import MissingIconSourceError
from ..data_source.damage.recommend import DamageTargetError
from ..data_source.draw_recommend_card import (
    gen_artifact_adapt,
    gen_artifact_recommend,
    gen_attribute_set_recommend,
    gen_suit_recommend,
)


async def send_import_instructions(import_artifact_hint):
    await import_artifact_hint.send(
        "导入7.3新套装需使用能识别它们的扫描器，以下旧版YAS可能漏扫。\n"
        "请在PC端按以下步骤操作\n1.下载https://github.com/1803233552/yas/releases/download/v0.1.28/yas_artifact_v0.1.28.exe\n2.打开原神，切换到背包圣遗物页面，将背包拉到最上面\n3.在该目录下命令行窗口输入./yas_artifact_v0.1.28.exe -f good --min-level 20命令,开始扫描\n4.扫描完成后，添加机器人为好友，将生成的good.json文件私聊发送给机器人即可。"
    )


async def import_equipment_file(bot, event):
    from .. import (
        artifact_info,
        client,
        get_enka_info,
        get_msg_uid,
        role_info_json,
    )

    file_segment = next((segment for segment in event.message if segment.type == "file"), None)
    if not file_segment or file_segment.data.get("file") != "good.json":
        return
    file_id = file_segment.data.get("file_id")
    if not file_id:
        await bot.send_private_msg(user_id=event.user_id, message="good.json缺少文件标识，请重新发送。")
        return

    convert = load_json(path=f"{json_path}/convert.json")
    role = role_info_json
    name = convert.get("名称")
    # icon = artifact.get('图标')
    icon = artifact_info.get("Name")
    suit = convert.get("套装")
    pos = convert.get("位置")
    main = convert.get("主词条")
    sub = convert.get("副词条")

    uid = await get_msg_uid(event)
    player_info, _ = await get_enka_info(uid, update_info=False, event=event)
    try:
        file_info = await bot.call_api("get_private_file_url", file_id=file_id)
        file_url = file_info.get("url", "")
        if not file_url:
            raise ValueError("未获取到私聊文件下载地址")
        response = await client.get(file_url, follow_redirects=True)
        response.raise_for_status()
        decoded_data = response.content
    except Exception as e:
        print(f"good.json读取失败: {e}")
        await bot.send_private_msg(
            user_id=event.user_id,
            message="good.json读取失败，请重新发送文件后再试。",
        )
        return

    with open(f"{player_info_path}/{uid}_artifact.json", "wb") as file:
        file.write(decoded_data)
    try:
        arti = load_json(path=f"{player_info_path}/{uid}_artifact.json")
    except Exception as e:
        print(f"good.json解析失败: {e}")
        await bot.send_private_msg(
            user_id=event.user_id,
            message="good.json格式不正确，无法导入。",
        )
        return
    if "artifacts" in arti:
        await bot.send_private_msg(user_id=event.user_id, message="检测到圣遗物缓存文件,正在导入...")
        same = 0
        diff = 0
        skipped = 0
        imported = [[], [], [], [], []]
        icons = {value: key for key, value in icon.items()}
        conver_name = ["生之花", "死之羽", "时之沙", "空之杯", "理之冠"]
        for item in arti.get("artifacts"):
            if item.get("level", 0) == 20 and item.get("rarity", 0) == 5:
                mainstatkey = item.get("mainStatKey", "")
                substats = item.get("substats", [])
                pos_id = pos.get(item.get("slotKey", ""))
                set_name = suit.get(item.get("setKey"))
                pieces = name.get(set_name, [])
                if pos_id is None or pos_id >= len(pieces) or pieces[pos_id] not in icons:
                    skipped += 1
                    continue
                pos_name = conver_name[pos_id]
                arti_name = pieces[pos_id]
                icon_name = icons[arti_name]
                role_name = ""
                for key, value in role.items():
                    print(value["英文名"], item.get("location", ""))
                    if value["英文名"] == item.get("location", ""):
                        role_name = key
                        break
                artifact_single = {
                    "名称": arti_name,
                    "图标": icon_name,
                    "部位": pos_name,
                    "所属套装": set_name,
                    "等级": item.get("level", 0),
                    "星级": item.get("rarity", 0),
                    "角色": role_name,
                    "主属性": {
                        "属性名": main.get(mainstatkey, "")["属性名"],
                        "属性值": main.get(mainstatkey, "")["属性值"],
                    },
                    "词条": [
                        {
                            "属性名": sub.get(substats[0].get("key", "")),
                            "属性值": int(substats[0].get("value", 0)) if substats[0].get("value", 0) % 1 == 0 else round(substats[0].get("value", 0), 1),
                        },
                        {
                            "属性名": sub.get(substats[1].get("key", "")),
                            "属性值": int(substats[1].get("value", 0)) if substats[1].get("value", 0) % 1 == 0 else round(substats[1].get("value", 0), 1),
                        },
                        {
                            "属性名": sub.get(substats[2].get("key", "")),
                            "属性值": int(substats[2].get("value", 0)) if substats[2].get("value", 0) % 1 == 0 else round(substats[2].get("value", 0), 1),
                        },
                        {
                            "属性名": sub.get(substats[3].get("key", "")),
                            "属性值": int(substats[3].get("value", 0)) if substats[3].get("value", 0) % 1 == 0 else round(substats[3].get("value", 0), 1),
                        },
                    ],
                }
                if artifact_single not in imported[pos_id]:
                    imported[pos_id].append(artifact_single)
                    diff += 1
                else:
                    same += 1
        notice = f"跳过未识别的圣遗物{skipped}个。" if skipped else ""
        if not diff:
            await bot.send_private_msg(
                user_id=event.user_id,
                message=f"没有可导入的五星满级圣遗物，已保留原缓存。{notice}",
            )
            return
        player_info.data["圣遗物列表"] = imported
        player_info.save()
        await bot.send_private_msg(
            user_id=event.user_id,
            message=f"UID{uid}的缓存圣遗物已导入,本次共导入{diff}个,重复圣遗物{same}个.{notice}",
        )


async def show_equipment_fit(event, args, artifact_adapt):
    from .. import (
        __plugin_version__,
        check_role_avaliable,
        get_enka_info,
        get_msg_uid,
        get_role_name,
    )

    msg = args[0].strip(), args[1].strip()
    uid = await get_msg_uid(event)
    if msg[1] not in ["花", "羽", "沙", "杯", "冠"]:
        return await artifact_adapt.finish("请输入正确角色名和圣遗物名称(花羽沙杯冠)...", at_sender=True)
    role = msg[0]
    pos = ["花", "羽", "沙", "杯", "冠"].index(msg[1])
    role_name = get_role_name(role)
    if not role_name:
        return
    player_info, _ = await get_enka_info(uid, update_info=False, event=event)
    roles_list = player_info.get_roles_list()
    await check_role_avaliable(role_name, roles_list, event)
    role_data = player_info.get_roles_info(role_name)
    pos_list = 0
    for index, item in enumerate(role_data["圣遗物"]):
        if item["部位"] == ["生之花", "死之羽", "时之沙", "空之杯", "理之冠"][pos]:
            pos_list = index
            break
    else:
        await artifact_adapt.finish(  # MessageSegment.reply(event.message_id) +
            f"{role_name}{pos}号位没有圣遗物！", at_sender=False
        )
    img, _ = await gen_artifact_adapt(  # MessageSegment.reply(event.message_id) +
        f"{role}圣遗物适配({msg[1]})",
        role_data["圣遗物"][pos_list],
        uid,
        role,
        pos,
        __plugin_version__,
    )
    await artifact_adapt.send(img)


async def recommend_equipment(event, args, artifact_recommend):
    from .. import (
        __plugin_version__,
        artifact_info,
        check_role_avaliable,
        get_enka_info,
        get_msg_uid,
        get_role_name,
    )

    msg = args[0].strip(), args[1].strip()
    damage_index = int(args[2]) if args[2] else None
    pos = ["花", "羽", "沙", "杯", "冠", "套"].index(msg[1])
    is_suit = msg[1] == "套"
    attribute_match = (
        re.fullmatch(r"(.+?)(独立)?(生命|攻击|精通)", msg[0])
        if is_suit
        else None
    )
    attribute_role = get_role_name(attribute_match[1].strip()) if attribute_match else ""
    main_prop = [
        "爆伤",
        "暴击",
        "精通",
        "生命",
        "防御",
        "攻击",
        "火伤",
        "冰伤",
        "雷伤",
        "物伤",
        "风伤",
        "水伤",
        "岩伤",
        "草伤",
        "治疗",
        "充能",
    ]
    suit_name = ""
    occupy = False
    if attribute_role:
        role_name = attribute_role
        element = attribute_match[3]
        occupy = bool(attribute_match[2])
    else:
        element = ""
        info = msg[0]
        for item in main_prop:
            if item in info:
                element = item
                info = info.replace(item, "")
                break
        if "独立" in info:
            info = info.replace("独立", "")
            occupy = True
        for item in artifact_info["Info"]:
            if item[:2] in info:
                suit_name = item
                info = info.replace(item[:2], "")
                break
        role_name = get_role_name(info)
        if not role_name or (is_suit and element and not suit_name):
            return
    uid = await get_msg_uid(event)
    player_info, _ = await get_enka_info(uid, update_info=False, event=event)
    artifact_pos_list = []
    if not is_suit:
        artifact_pos_list = player_info.get_artifact_list(pos)
        if not artifact_pos_list:
            return await artifact_recommend.finish(  # MessageSegment.reply(event.message_id) +
                f"{pos}号位没有圣遗物缓存！请先执行'更新面板'指令！", at_sender=False
            )
    roles_list = player_info.get_roles_list()
    await check_role_avaliable(role_name, roles_list, event)
    role_data = player_info.get_roles_info(role_name)
    command_suffix = str(damage_index) if damage_index is not None else ""
    recommendation_target = (
        f"五星{element}2+2套装"
        if attribute_role
        else f"{suit_name}{element}{'套装' if is_suit else msg[1]}"
    )
    recommendation_metric = "伤害" if damage_index is not None else "评分"
    if is_suit and damage_index is not None:
        progress = f"正在从圣遗物缓存中搜索{recommendation_target}搭配，按第{damage_index}项期望伤害比较，请稍后..."
    else:
        progress = f"正在从圣遗物缓存中匹配{recommendation_metric}最高的{recommendation_target}搭配，请稍后..."
    await artifact_recommend.send(progress, at_sender=True)
    try:
        if not is_suit:
            img, target_title = await gen_artifact_recommend(
                f"{role_name}{suit_name}{element}{msg[1]}推荐{command_suffix}",
                role_data,
                artifact_pos_list,
                uid,
                role_name,
                pos,
                element,
                suit_name,
                __plugin_version__,
                damage_index,
                player_info,
            )
        elif attribute_role:
            independent = "独立" if occupy else ""
            img, target_title = await gen_attribute_set_recommend(
                f"{independent}{element}套推荐{command_suffix}",
                role_data,
                player_info,
                uid,
                element,
                __plugin_version__,
                occupy=occupy,
                damage_index=damage_index,
            )
        else:
            img, target_title = await gen_suit_recommend(
                f"{suit_name}{element}套推荐{command_suffix}",
                role_data,
                player_info,
                uid,
                role_name,
                suit_name,
                occupy,
                __plugin_version__,
                damage_index,
            )
    except DamageTargetError as error:
        return await artifact_recommend.finish(str(error), at_sender=True)
    except (DownloadError, MissingIconSourceError):
        return await artifact_recommend.finish(
            "圣遗物图标资源获取失败，请发送「#更新面板」后重试。",
            at_sender=True,
        )
    if not img:
        if attribute_role:
            scope = "独立" if occupy else ""
            return await artifact_recommend.finish(
                f"未找到符合条件的五星{element}{scope}2+2搭配，需要两种不同的{element}两件套和一件五星散件。",
                at_sender=True,
            )
        return await artifact_recommend.finish("未找到符合条件的圣遗物推荐!")
    target_note = f"目标伤害：{damage_index}.{target_title}\n" if damage_index is not None and target_title else ""
    await artifact_recommend.send(  # MessageSegment.reply(event.message_id) +
        img + target_note + "注:仅根据当前缓存圣遗物进行推荐,发送'圣遗物导入'可导入背包内所有圣遗物."
    )
