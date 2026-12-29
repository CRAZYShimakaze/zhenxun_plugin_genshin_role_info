"""Render a diagnosis from local panel assets without updating the player cache."""

import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from ..utils import card_utils as assets
from ..utils.artifact_utils import get_mark_class, get_upgrade_count_mark
from ..utils.image_utils import image_build
from .diagnosis import diagnose

UPDATE = "#更新面板"
GOLD, DIM, GREEN = "#ffde6b", "#d4d8e5", "#9bef91"
NUMBER, TITLE = "number.ttf", "优设标题黑.ttf"


def build_diagnosis(uid, name):
    player = assets.PlayerInfo(uid)
    role = player.get_roles_info(name)
    if not role:
        return f"本地没有{name}的面板，请先发送「{UPDATE}」。"
    return image_build(
        draw_diagnosis(diagnose(role, player), role), quality=90, mode="RGB"
    )


def _image(folder, key, size=None):
    if not key or Path(str(key)).name != str(key):
        return None
    try:
        with Image.open(Path(folder) / f"{key}.png") as source:
            image = source.convert("RGBA")
        return image.resize(size, Image.Resampling.LANCZOS) if size else image
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def _short(value):
    return (
        str(value)
        .replace("百分比", "")
        .replace("元素伤害加成", "伤")
        .replace("暴击伤害", "暴伤")
        .replace("能量自动回复", "能量回复")
    )


def _wrap(message, font, width):
    line = ""
    for token in re.findall(
        r"(?:[+-]?\d[\d,.]*%?|[A-Za-z]+|.)[，。、；：）】]*", message
    ):
        if line and font.getlength(line + token) > width:
            yield line
            line = ""
        line += token
    if line:
        yield line


def _advice(report):
    lines = list(report["advice"])
    highlight = report["highlight"]
    if highlight:
        change = highlight[-1]
        lines.pop(0)
        if change is not None and change < 0:
            lines.insert(0, "单件评分更高，但默认项目模拟数值下降，建议保留原件。")
        elif change is None:
            lines.insert(0, "仅比较单件评分，未计算换装收益，请先核对套装和主词条。")
    font = assets.get_font(29)
    return [line for message in lines for line in _wrap(message, font, 886)]


def draw_diagnosis(report, role):
    name = report["name"]
    element = role.get("元素") or ""
    highlight = report["highlight"]
    slots = report["slots"]
    substats = report["substats"]
    card_height = 340 if any(substats) else 170
    advice = _advice(report)
    # Reserve space for the actual advice and skip unavailable simulation rows.
    comparison_height = 0
    if highlight:
        comparison = (substats[highlight[0]], report["candidate_substats"])
        comparison_height = 139 + 40 * max(map(len, comparison))
    advice_height = 96 + comparison_height + 43 * len(advice) + 18
    grid_y = 940 + advice_height + 15
    background = _image(assets.bg_path, f"背景_{element}")
    fallback = "#402536"
    bottom = grid_y + 2 * card_height + 12
    baseline, rolls = report["baseline"], report["damage"]
    simulation_y = bottom + 15
    if baseline:
        bottom = simulation_y + (217 if rolls else 87)
    height = bottom + 80
    bg = (
        background.resize((1080, height), Image.Resampling.LANCZOS)
        if background
        else Image.new("RGBA", (1080, height), fallback)
    )
    draw = ImageDraw.Draw(bg)
    fonts = {}

    def text(x, y, value, size, color="white", face="hywh.ttf", align="l", width=970):
        label = str(value)
        while True:
            if (size, face) not in fonts:
                fonts[size, face] = assets.get_font(size, face)
            font = fonts[size, face]
            length = font.getlength(label)
            if length <= width or size <= 21:
                break
            size = max(21, min(size - 1, int(size * width / length)))
        if length > width:
            label = label[: width // 6]
            while label and font.getlength(label + "…") > width:
                label = label[:-1]
            label += "…"
        a, b, c, e = draw.textbbox((0, 0), label, font=font)
        x -= {"l": a, "m": (a + c) / 2, "r": c}[align]
        draw.text((round(x), round(y - (b + e) / 2)), label, font=font, fill=color)
        return c - a

    def put(folder, key, x, y, w, h=None):
        icon = _image(folder, key, (w, h or w))
        if icon is not None:
            bg.alpha_composite(icon, (x, y))
        return icon is not None

    def other(key, *args):
        return put(assets.other_path, key, *args)

    def line(x, y, end):
        bg.alpha_composite(Image.new("RGBA", (end - x, 2), (255, 255, 255, 82)), (x, y))

    def panel(x, y, w, h, opacity=130):
        layer = Image.new("RGBA", (2 * w, 2 * h))
        ImageDraw.Draw(layer).rounded_rectangle(
            (0, 0, 2 * w - 1, 2 * h - 1), 36, fill=(14, 36, 60, opacity)
        )
        bg.alpha_composite(layer.resize((w, h), Image.Resampling.LANCZOS), (x, y))

    def relic(piece, x, y, size):
        return put(assets.reli_path, piece.get("图标"), x, y, size)

    def draw_substats(rows, x, y, width):
        if not rows:
            text(x + width // 2, y, "暂无副词条", 25, DIM, align="m")
        for j, (label, value, effective, count) in enumerate(rows):
            color = "white" if effective else "#afafaf"
            cy = y + 40 * j
            mark = get_upgrade_count_mark(count)
            label_width = width - 110 - (19 if mark else 0)
            offset = text(x, cy, _short(label), 25, color, width=label_width)
            if mark:
                text(x + offset + 2, cy - 8, mark, 25, color, "tahomabd.ttf")
            text(x + width, cy, f"+{value}", 27, color, NUMBER, "r", 110)

    def rank(label, x, y, step):
        for i, letter in enumerate(label):
            icon = (
                ("ACE-" if letter in "ACE" else "MAX-") + letter
                if label in ("MAX", "ACE")
                else "评分" + letter
            )
            if not other(icon, x + step * i, y, step + 4, round(step * 1.5)):
                text(x + step * i, y + step * 0.75, letter, step, GOLD, NUMBER)

    hero = _image(assets.char_pic_path, name)
    meta = assets.role_info_json.get(name, {})
    avatar = "UI_AvatarIcon_" + meta.get("英文名", "")
    hero_x = {"荧": 450, "空": 400, "嘉明": 400, "闲云": 200}.get(name, -190)
    hero_y, hero_h = 0, 872
    top = 60
    if hero:
        hero = hero.resize(
            (round(hero.width * hero_h / hero.height), hero_h), Image.Resampling.LANCZOS
        )
        fade = Image.frombytes(
            "L",
            (1, hero_h),
            bytes(min(255, round((hero_h - 1 - i) * 1.58)) for i in range(hero_h)),
        ).resize(hero.size)
        hero.putalpha(
            Image.composite(hero.getchannel("A"), Image.new("L", hero.size), fade)
        )
        bg.alpha_composite(hero, (hero_x, hero_y))
    else:
        icon = _image(assets.avatar_path, avatar)
        if icon:
            icon = ImageOps.contain(icon, (420, 420), Image.Resampling.LANCZOS)
            bg.alpha_composite(icon, (760 - icon.width // 2, 355 - icon.height // 2))
        else:
            text(760, 360, "暂无立绘", 34, DIM, align="m")
    shade = Image.new("RGBA", (1080, 940), (24, 10, 23, 0))
    ramp = Image.frombytes(
        "L", (1080, 1), bytes(max(0, min(155, (664 - x) // 2)) for x in range(1080))
    )
    fade = Image.frombytes(
        "L", (1, 940), bytes(min(255, round(255 * (939 - i) / 320)) for i in range(940))
    )
    shade.putalpha(
        Image.composite(
            ramp.resize(shade.size), Image.new("L", shade.size), fade.resize(shade.size)
        )
    )
    bg.alpha_composite(shade)
    put(assets.regoin_path, meta.get("区域"), 43, 42, 104)
    put(assets.regoin_path, element, 932, 22, 125)
    weapon = role.get("武器")
    refine = "精炼{}阶"
    mask = _image(assets.other_path, "底遮罩")
    if mask:
        bg.alpha_composite(mask.crop((0, 0, 1080, 930)))
    text(153, 64 + top // 2, "角色养成诊断", 46, "white", TITLE)
    left = min(335, 145 + 65 * len(name))
    text(84, 137 + top, name, 78, "white", TITLE, width=left - 100)
    other("等级遮罩", left, 114 + top, 150, 46)
    text(
        left + 75,
        137 + top,
        "LV" + str(role.get("等级") or "--"),
        41,
        "#1c1a2c",
        NUMBER,
        "m",
        140,
    )
    score = report["score"]
    text(96, 253 + top, "养成参考分", 35)
    text(
        398, 248 + top, score if score is not None else "--", 77, GOLD, NUMBER, "r", 118
    )
    text(473, 264 + top, "/100", 29, DIM, NUMBER, "r")
    line(96, 305 + top, 472)
    stats = report["stats"]
    if not stats:
        text(283, 510, "属性数据不足", 32, DIM, align="m")
    for i, (label, value) in enumerate(stats):
        y = 305 + top + round((i + 0.5) * (412 - top) / len(stats))
        text(96, y, label, 34, width=222)
        text(472, y, value, 39, "white", NUMBER, "r", 146)
    if isinstance(weapon, dict) and weapon.get("名称"):
        stars = weapon.get("星级")
        stars = stars if isinstance(stars, int) and 1 <= stars <= 5 else 0
        if stars:
            other(f"star{stars}", 91, 760, 150)
        if not put(assets.weapon_path, weapon.get("图标"), 91, 760, 150):
            text(166, 835, "?", 55, "white", NUMBER, "m")
        text(267, 776, weapon["名称"], 34, width=216)
        for i in range(stars):
            other("star", 267 + 30 * i, 798, 29)
        text(
            316,
            849,
            "LV" + str(weapon.get("等级") or "--"),
            27,
            "#241f2b",
            NUMBER,
            "m",
            90,
        )
        text(267, 892, refine.format(weapon.get("精炼等级") or "--"), 32, width=210)
    else:
        text(283, 835, report["facts"][1][0] + "未装备或未知", 32, DIM, align="m")

    skills = role.get("天赋")
    ranks = role.get("命座")
    count = 3
    for i in range(count):
        skill = (
            skills[i]
            if isinstance(skills, list)
            and i < len(skills)
            and isinstance(skills[i], dict)
            else {}
        )
        step = 484 // count
        size = min(83, step - 51)
        x = 520 + i * step + (step - size + 42) // 2
        put(
            assets.outline_path,
            "图标_" + element,
            x,
            793 - size // 2 - 3,
            size,
            size + 6,
        )
        if not put(assets.skill_path, skill.get("图标"), x + size // 2 - 20, 773, 40):
            text(
                x + size // 2,
                793,
                str(skill.get("名称") or i + 1),
                21,
                align="m",
                width=size,
            )
        text(
            x - 22,
            793,
            skill.get("等级") or "--",
            min(34, size // 2),
            "white",
            NUMBER,
            "m",
            40,
        )
    if isinstance(ranks, list):
        for i in range(6):
            x = 511 + i * 84
            active = i < len(ranks)
            put(
                assets.outline_path,
                "图标_" + (element if active else "灰"),
                x,
                834,
                83,
                90,
            )
            if active:
                key = ranks[i].get("图标") if isinstance(ranks[i], dict) else ranks[i]
                if not put(assets.talent_path, key, x + 20, 857, 44):
                    text(x + 42, 880, i + 1, 32, GOLD, NUMBER, "m")
            else:
                other("锁", x + 20, 857, 44)
    total = report["total"]
    summary = report["facts"][-1][1]
    suits = dict(report["facts"])["套装"]
    panel(72, 940, 946, advice_height, 149)
    if highlight:
        pos, candidate, before, after, change = highlight
        slot = report["pieces"][pos][0]
        current = slots[pos]
        positive = change is not None and change > 0
        heading = ("优先更换" if positive else "对比") + slot
        metric = (
            "单件评分提升"
            if change is None
            else ("期望伤害变化" if baseline[2] else "默认项目变化")
        )
        delta = f"{after - before:+.1f}" if change is None else f"{change:+.2f}%"
        text(102, 981, heading, 39, GOLD, width=430)
        text(797, 982, metric, 29, DIM, align="r", width=245)
        text(
            987,
            981,
            delta,
            46,
            "#ffab99" if delta.startswith("-") else GREEN,
            NUMBER,
            "r",
            174,
        )
        line(101, 1018, 988)
        for x, piece, label, value, rows in zip(
            (103, 599),
            (current, candidate),
            ("当前", "备选"),
            (before, after),
            comparison,
        ):
            relic(piece, x - 10, 1026, 124)
            text(x + 120, 1064, piece.get("名称") or slot, 31, width=267)
            text(x + 120, 1115, label, 25, DIM)
            text(x + 194, 1113, f"{value:.1f}", 43, GOLD, NUMBER, width=100)
            text(x + 299, 1115, "分", 25, DIM)
            if any(comparison):
                draw_substats(rows, x, 1168, 387)
        for x in (530, 544):
            draw.line((x, 1073, x + 11, 1087, x, 1101), fill=GOLD, width=5)
        line(101, 1018 + comparison_height, 988)
    else:
        text(102, 981, "优先建议", 39, GOLD)
        line(101, 1018, 988)
    y = 1058 + comparison_height
    for i, message in enumerate(advice):
        text(103, y + 43 * i, message, 29, width=891)

    panel(72, grid_y, 309, card_height)
    text(226, grid_y + 32, "圣遗物总评", 31, align="m")
    if total is not None:
        grade = get_mark_class(total / 5)
        rank(grade, 98 + (3 - len(grade)) * 18, grid_y + 58, 36)
        text(354, grid_y + 88, f"{total:.1f}", 49, "white", NUMBER, "r", 138)
    else:
        text(226, grid_y + 88, summary, 26, DIM, align="m", width=282)
    if any(substats):
        text(226, grid_y + 137, "已激活套装", 25, DIM, align="m")
        line(89, grid_y + 165, 363)
        sets = suits.split("、")
        for j, suit in enumerate(sets):
            cy = grid_y + 165 + (2 * j + 1) * 85 // len(sets)
            text(226, cy, suit, 28, align="m", width=284)
    else:
        text(226, grid_y + 142, suits, 25, DIM, align="m", width=284)
    for i, (piece, (label, stat, grade, tip)) in enumerate(
        zip(slots, report["pieces"])
    ):
        cell = i + 1
        if i == report["focus"] and tip == "保留":
            tip = "可优化"
        x, y = 72 + 319 * (cell % 3), grid_y + (card_height + 12) * (cell // 3)
        panel(x, y, 309, card_height)
        if piece:
            stars = piece.get("星级")
            if stars in (1, 2, 3, 4, 5):
                other(f"star{stars}", x + 17, y + 17, 88)
            if not relic(piece, x + 17, y + 17, 88):
                text(x + 61, y + 61, label, 24, align="m", width=86)
            if piece.get("等级") is not None:
                text(x + 290, y + 35, f"+{piece['等级']}", 25, DIM, NUMBER, "r", 54)
        else:
            other("锁", x + 37, y + 37, 48)
        if highlight and i == highlight[0]:
            tip = "优先换" if positive else "慎换" if change is not None else "可对比"
        text(x + 118, y + 35, label, 31, width=112)
        text(
            x + 118,
            y + 82,
            grade,
            33,
            GOLD,
            NUMBER if "-" in grade else "hywh.ttf",
            width=176,
        )
        text(x + 17, y + 137, _short(stat), 25, width=169)
        text(
            x + 291,
            y + 137,
            tip,
            26,
            GOLD if tip != "保留" else DIM,
            align="r",
            width=97,
        )
        if piece and any(substats):
            line(x + 17, y + 165, x + 291)
            draw_substats(substats[i], x + 17, y + 192, 274)
    if baseline:
        title, value, expected = baseline
        y = simulation_y
        panel(72, y, 946, bottom - y)
        text(102, y + 41, "伤害模拟", 38, GOLD)
        text(505, y + 41, title, 32, align="m", width=432)
        metric = "期望" if expected else "数值"
        text(
            989,
            y + 41,
            metric + " " + f"{value:,.2f}".rstrip("0").rstrip("."),
            34,
            align="r",
            width=246,
        )
        if rolls:
            line(101, y + 81, 988)
            step = 948 // len(rolls)
            for i, (label, amount, gain) in enumerate(rolls):
                x = 71 + i * step
                if i:
                    bg.alpha_composite(
                        Image.new("RGBA", (2, 90), (255, 255, 255, 82)), (x, y + 103)
                    )
                text(
                    x + step // 2,
                    y + 122,
                    f"{_short(label)} +{amount}",
                    29,
                    align="m",
                    width=step - 20,
                )
                text(
                    x + step // 2,
                    y + 176,
                    f"{gain:+.2f}%",
                    41,
                    GREEN if gain >= 0 else "#ffab99",
                    NUMBER,
                    "m",
                    step - 20,
                )
    stamp = str(role.get("更新时间") or "")[:16]
    text(
        540,
        height - 40,
        f"Updated on {stamp}" if stamp else "面板更新时间未知",
        32,
        "white",
        TITLE,
        "m",
    )
    return bg.convert("RGB")
