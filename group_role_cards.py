from pathlib import Path

from nonebot.adapters.onebot.v11 import Bot, GroupMessageEvent, Message, MessageSegment

from .utils.card_utils import group_info_path
from .utils.image_utils import image_build, load_image


def _ranked_cards(directory: Path):
    cards = []
    for path in directory.glob("*.png"):
        score, separator, owner = path.stem.partition("-")
        if not separator or not owner.isdecimal() or not path.is_file():
            continue
        try:
            numeric_score = float(score)
        except ValueError:
            continue
        cards.append((numeric_score, path))
    return sorted(cards, key=lambda entry: entry[0])


def check_role(role_name, event, img, score):
    if not isinstance(event, GroupMessageEvent) or str(score).endswith("*"):
        return ""

    directory = Path(group_info_path) / str(event.group_id) / role_name
    directory.mkdir(parents=True, exist_ok=True)
    cards = _ranked_cards(directory)
    target = directory / f"{score}-{event.user_id}.png"
    if not cards:
        img.save(target)
        return f"恭喜成为本群最强{role_name}!\n"

    best_score, best = cards[-1]
    worst_score, worst = cards[0]
    if score >= best_score:
        previous = best
        is_best = True
    elif score <= worst_score:
        previous = worst
        is_best = False
    else:
        return ""

    img.save(target)
    if len(cards) >= 2 and previous != target:
        previous.unlink()
    if not is_best and len(cards) == 1:
        return f"恭喜你成为本群最菜{role_name}!\n"

    owner = int(previous.stem.split("-")[1])
    if is_best:
        if owner == event.user_id:
            return f"你仍然是本群最强{role_name}!\n"
        return Message(f"恭喜你击败{MessageSegment.at(owner)}成为本群最强{role_name}!\n")
    if owner == event.user_id:
        return f"你仍然是本群最菜{role_name}!\n"
    return Message(f"恭喜你帮助{MessageSegment.at(owner)}摆脱最菜{role_name}的头衔!\n")


async def group_role_message(bot: Bot, group_id: int, role: str, *, best: bool):
    cards = _ranked_cards(Path(group_info_path) / str(group_id) / role)
    if not cards or (not best and len(cards) < 2):
        label = "" if best else "最菜"
        return f"本群还没有{label}{role}的数据收录哦！赶快去查询吧！"

    _, path = cards[-1] if best else cards[0]
    image = image_build(img=load_image(str(path)), quality=100, mode="RGB")
    owner = int(path.stem.split("-")[1])
    try:
        member = await bot.get_group_member_info(group_id=group_id, user_id=owner)
        name = member["card"] or member["nickname"]
    except Exception:
        member = await bot.get_stranger_info(user_id=owner)
        name = member["nickname"]
    label = "最强" if best else "最菜"
    return f"本群{label}{role}!仅根据圣遗物评分评判.\n由'{name}'查询\n" + image
