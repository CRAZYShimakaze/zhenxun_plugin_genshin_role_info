"""Build a read-only diagnosis from an already cached Genshin panel."""

from __future__ import annotations

import copy
import math
from collections import Counter

from ..utils.artifact_utils import (
    check_effective,
    get_artifact_score,
    get_artifact_upgrade_counts,
    get_effective,
    get_miao_score,
    grow_max_value,
)
from ..utils.card_utils import convert, role_info_json, role_ori
from .damage import get_role_dmg
from .damage.artifact_stats import artifact_attributes, static_set_attributes
from .damage.recommend import apply_artifact_combination

_SLOTS = ("生之花", "死之羽", "时之沙", "空之杯", "理之冠")
_SKILLS = ("普通攻击", "元素战技", "元素爆发")
_ELEMENT_INDEX = {"火": 1, "雷": 2, "水": 3, "草": 4, "风": 5, "岩": 6, "冰": 7}
_SUBSTATS = {
    "暴击率": 3.1,
    "暴击伤害": 6.2,
    "百分比攻击力": 4.7,
    "百分比生命值": 4.7,
    "百分比防御力": 5.8,
    "元素精通": 18.65,
    "元素充能效率": 5.2,
}
_MAIN_STATS = {
    2: ("百分比攻击力", "百分比生命值", "百分比防御力", "元素精通", "元素充能效率"),
    3: (
        "百分比攻击力",
        "百分比生命值",
        "百分比防御力",
        "元素精通",
        "元素伤害加成",
        "物理伤害加成",
    ),
    4: (
        "暴击率",
        "暴击伤害",
        "百分比攻击力",
        "百分比生命值",
        "百分比防御力",
        "元素精通",
        "治疗加成",
    ),
}
_MAX_CACHE_PER_SLOT = 500
# get_artifact_score caps each of the five artifact scores at 70.
_ARTIFACT_SCORE_LIMIT = 5 * 70


def _number(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _display(value):
    value = _number(value)
    return "未知" if value is None else f"{value:,.2f}".rstrip("0").rstrip(".")


def _stat_value(name, value):
    suffix = (
        "%"
        if name.startswith("百分比")
        or name in {"暴击率", "暴击伤害", "元素充能效率", "治疗加成", "物理伤害加成"}
        or "元素伤害加成" in name
        else ""
    )
    return f"{_display(value)}{suffix}"


def _substats(piece, weights, score):
    entries = piece.get("词条") if piece else None
    if not isinstance(entries, list):
        return []
    try:
        upgrades = score[2] if score else get_artifact_upgrade_counts(piece)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        upgrades = []
    rows = []
    for index, entry in enumerate(entries[:4]):
        if not isinstance(entry, dict):
            continue
        name = entry.get("属性名")
        value = _number(entry.get("属性值"))
        if not isinstance(name, str) or not name or value is None:
            continue
        effective = not weights or check_effective(name, weights)
        count = (
            upgrades[index] if index < len(upgrades) else _number(entry.get("强化次数"))
        )
        rows.append((name, _stat_value(name, value), effective, count))
    return rows


def _weight_key(name, element):
    if element and name == f"{element}元素伤害加成":
        return "元素伤害加成"
    return name


def _slot_score(artifact, index, element, name, scoring):
    if not scoring:
        return None
    try:
        grade, score, upgrades = get_artifact_score(
            scoring[0], scoring[1], artifact, element, index, name
        )
        score = _number(score)
        return (grade, score, upgrades) if score is not None and score >= 0 else None
    except (KeyError, TypeError, ValueError, ZeroDivisionError, IndexError):
        return None


def _damage(role):
    try:
        rows = get_role_dmg(role, default_only=True) or {}
        title, values = next(iter(rows.items()))
        if not values or getattr(values, "is_text", False):
            return None
        value = _number(values[0])
        if value is None or value <= 0:
            return None
        return str(title), value, len(values) > 1
    except (KeyError, TypeError, ValueError, IndexError, StopIteration):
        return None


def _delta(base, simulated):
    if not simulated or simulated[0] != base[0]:
        return None
    return (simulated[1] / base[1] - 1) * 100


def _apply_combination(role, artifacts):
    result = apply_artifact_combination(role, artifacts)
    # The general recommendation helper clamps panel stats at zero. Negative
    # crit rate is a valid panel value (e.g. Kokomi), and buffs may change it
    # later, so preserve its actual value when comparing equipment.
    for name, scale in (
        ("暴击率", 100),
        ("暴击伤害", 100),
        ("元素精通", 1),
        ("元素充能效率", 100),
        ("治疗加成", 100),
    ):
        original = _number(role["属性"].get(name))
        if original is None or original >= 0:
            continue
        totals = []
        for pieces in (role.get("圣遗物", []), artifacts):
            values = [entry for piece in pieces for entry in artifact_attributes(piece)]
            values.extend(static_set_attributes(pieces))
            totals.append(sum(value for key, value in values if key == name))
        result["属性"][name] = original + (totals[1] - totals[0]) / scale
    return result


def _virtual_substat(role, stat, amount):
    artifacts = copy.deepcopy(role["圣遗物"])
    # This is a virtual extra roll, not a claim that this particular piece can
    # accept another substat. Include it in the artifact data because the
    # existing engine also reads artifact percentages for conditional buffs.
    target = next(
        (
            a
            for a in artifacts
            if any(sub.get("属性名") == stat for sub in a.get("词条", []))
        ),
        None,
    )
    if target is None:
        target = next(
            (a for a in artifacts if a.get("主属性", {}).get("属性名") != stat), None
        )
    if target is None:
        return None
    subs = target.setdefault("词条", [])
    existing = next((sub for sub in subs if sub.get("属性名") == stat), None)
    if existing is not None:
        existing["属性值"] = float(existing["属性值"]) + amount
    else:
        subs.append({"属性名": stat, "属性值": amount})
    return _apply_combination(role, artifacts)


def _main_choices(index, weights, element):
    candidates = [(weights.get(key, 0), key) for key in _MAIN_STATS.get(index, ())]
    top = max((weight for weight, _ in candidates), default=0)
    if not top:
        return []
    return [
        f"{element}元素伤害加成" if key == "元素伤害加成" else key
        for weight, key in sorted(candidates, key=lambda item: -item[0])
        if weight >= top * 0.75 and (key != "元素伤害加成" or element)
    ][:3]


def _stats(prop, weights, element):
    entries = []
    for weight_name, label, base, extra in (
        ("百分比生命值", "生命值", "基础生命", "额外生命"),
        ("百分比攻击力", "攻击力", "基础攻击", "额外攻击"),
        ("百分比防御力", "防御力", "基础防御", "额外防御"),
    ):
        first, second = _number(prop.get(base)), _number(prop.get(extra))
        if first is not None and second is not None:
            entries.append(
                (weights.get(weight_name, 0), label, _display(first + second))
            )
    for name, scale in (
        ("元素精通", 1),
        ("暴击率", 100),
        ("暴击伤害", 100),
        ("元素充能效率", 100),
        ("治疗加成", 100),
    ):
        value = _number(prop.get(name))
        if value is not None:
            entries.append(
                (weights.get(name, 0), name, _stat_value(name, value * scale))
            )
    bonus = prop.get("伤害加成")
    if isinstance(bonus, (list, tuple)):
        for index, name, weight in (
            (0, "物理伤害加成", "物理伤害加成"),
            (_ELEMENT_INDEX.get(element), f"{element}元素伤害加成", "元素伤害加成"),
        ):
            if index is not None and index < len(bonus):
                value = _number(bonus[index])
                if value is not None:
                    entries.append(
                        (weights.get(weight, 0), name, _stat_value(name, value * 100))
                    )
    entries.sort(key=lambda item: -item[0])
    return [(name, value) for _, name, value in entries[:6]]


def _candidate(player, slots, scores, scoring, element, name):
    data = getattr(player, "data", {})
    lists = data.get("圣遗物列表", []) if isinstance(data, dict) else []
    if not isinstance(lists, (list, tuple)) or not scoring:
        return None
    counts = Counter(a.get("所属套装") for a in slots if a and a.get("所属套装"))
    best = None
    for index, current in enumerate(slots):
        if not current or not scores[index] or index >= len(lists):
            continue
        candidates = lists[index]
        if not isinstance(candidates, (list, tuple)):
            continue
        for artifact in candidates[:_MAX_CACHE_PER_SLOT]:
            if not isinstance(artifact, dict) or artifact.get("部位") != _SLOTS[index]:
                continue
            if artifact.get("角色") not in (None, "", name):
                continue
            old_suit, new_suit = current.get("所属套装"), artifact.get("所属套装")
            if old_suit != new_suit and counts[old_suit] in (2, 4):
                continue
            new_score = _slot_score(artifact, index, element, name, scoring)
            if new_score is None:
                continue
            gain = new_score[1] - scores[index][1]
            if gain >= 2 and (best is None or gain > best[0]):
                best = (gain, index, artifact, new_score)
    return best


def diagnose(role: dict, player) -> dict:
    """Diagnose a cached panel without mutating the panel or the player's cache.

    Damage work is capped at eight default-project calculations: one baseline,
    at most three talent changes, three virtual substat rolls, and one cached
    artifact replacement. Missing or unsupported data is left unscored.
    """
    role = role if isinstance(role, dict) else {}
    name = str(role.get("名称") or "未知角色")
    element = str(role.get("元素") or "")
    prop = role.get("属性") if isinstance(role.get("属性"), dict) else {}
    weapon = role.get("武器") if isinstance(role.get("武器"), dict) else {}
    talents = role.get("天赋") if isinstance(role.get("天赋"), list) else []
    levels = [
        _number(t.get("等级")) if isinstance(t, dict) else None for t in talents[:3]
    ]
    levels += [None] * (3 - len(levels))
    artifacts = role.get("圣遗物") if isinstance(role.get("圣遗物"), list) else []
    slots = [None] * 5
    for artifact in artifacts:
        if isinstance(artifact, dict) and artifact.get("部位") in _SLOTS:
            slots[_SLOTS.index(artifact["部位"])] = artifact
    present = sum(a is not None for a in slots)

    # get_effective has position-dependent build rules. Pad absent slots only
    # in this private copy so missing pieces cannot shift the other positions.
    private = copy.deepcopy(role)
    private["圣遗物"] = [
        copy.deepcopy(a)
        if a
        else {
            "部位": _SLOTS[i],
            "所属套装": "",
            "图标": "",
            "主属性": {"属性名": "", "属性值": 0},
            "词条": [],
            "等级": 0,
        }
        for i, a in enumerate(slots)
    ]
    private["武器"] = {"名称": "", "精炼等级": 1, **weapon}
    private["属性"] = {
        "暴击率": 0,
        "暴击伤害": 0,
        "元素精通": 0,
        "基础生命": 0,
        "额外生命": 0,
        **prop,
    }
    private.setdefault("命座", [])
    weight_name = f"{element}主" if name in ("空", "荧", "旅行者") else name
    source = role_ori.get(weight_name)
    weights = {convert[k]: v for k, v in (source or {}).items() if convert.get(k) and v}
    info = role_info_json.get(name) or role_info_json.get(weight_name) or {}
    scoring = None
    if weights and isinstance(info.get("属性"), dict):
        try:
            weights, _ = get_effective(private)
            _, point_mark, max_mark = get_miao_score(weights.copy(), info["属性"])
            scoring = point_mark, max_mark
        except (KeyError, TypeError, ValueError, ZeroDivisionError, IndexError):
            pass

    scores = [
        _slot_score(a, i, element, name, scoring) if a else None
        for i, a in enumerate(slots)
    ]
    pieces = []
    notes = []
    for i, artifact in enumerate(slots):
        if not artifact:
            pieces.append((_SLOTS[i], "未装备", "--", "待补齐"))
            continue
        main = artifact.get("主属性") or {}
        main_name = str(main.get("属性名") or "未知主词条")
        main_text = f"{main_name} {_stat_value(main_name, main.get('属性值'))}"
        current_score = scores[i]
        if not current_score:
            pieces.append((_SLOTS[i], main_text, "无法评分", "待核对"))
            continue
        grade, value, _ = current_score
        choices = _main_choices(i, weights, element)
        key = _weight_key(main_name, element)
        if name == "法尔伽" and "元素伤害加成" in main_name:
            key = "元素伤害加成"
        main_weight = scoring[0].get(key, 0) * grow_max_value.get(key, 0)
        max_main = scoring[1][str(i)]["main"] if i >= 2 else 0
        if max_main and main_weight < max_main * 0.5:
            comment = "查主词条"
            if choices:
                notes.append(f"{_SLOTS[i]}主词条权重偏低，可对比{'/'.join(choices)}。")
        elif (_number(artifact.get("等级")) or 0) < min(
            20, 4 * (_number(artifact.get("星级")) or 5)
        ):
            comment = "未满级"
        elif value < 25:
            comment = "可替换"
        elif value >= 40:
            comment = "保留"
        else:
            comment = "可优化"
        pieces.append((_SLOTS[i], main_text, f"{grade}-{value:.1f}", comment))

    counts = Counter(a.get("所属套装") for a in slots if a and a.get("所属套装"))
    suits = [f"{suit}{count}件" for suit, count in counts.most_common() if count >= 2]
    level = _number(role.get("等级"))
    weapon_level = _number(weapon.get("等级"))
    skill_text = "/".join(_display(value) for value in levels)
    weapon_text = str(weapon.get("名称") or "未装备或未知")
    if weapon_level is not None:
        weapon_text += f" · {_display(weapon_level)}级"
    if weapon.get("精炼等级") is not None:
        weapon_text += f" · 精{_display(weapon['精炼等级'])}"
    scored_count = sum(score is not None for score in scores)
    total = sum(score[1] for score in scores if score)
    facts = [
        ("角色等级", f"{_display(level)}级" if level is not None else "未知"),
        ("武器", weapon_text),
        ("天赋", f"普攻/战技/爆发 {skill_text}（面板等级）"),
        ("套装", "、".join(suits) if suits else "未激活两件套或数据不足"),
        (
            "圣遗物评分",
            f"{total:.1f}分（已评分{scored_count}/5件）"
            if scored_count
            else "暂无可评分装备",
        ),
    ]

    candidate = _candidate(player, slots, scores, scoring, element, name)
    baseline = None
    skill_gains = []
    damage = []
    if (
        present == len(artifacts) == 5
        and prop
        and weapon.get("名称")
        and all(level is not None for level in levels)
    ):
        # Use the original list, not placeholders; the panel's attributes are
        # already the attributes with these pieces and their set effects.
        simulation = copy.deepcopy(role)
        baseline = _damage(simulation)
        if baseline:
            for i, skill_level in enumerate(levels):
                step = 1 if skill_level < 10 else -1
                if skill_level + step < 1:
                    continue
                trial = copy.deepcopy(simulation)
                trial["天赋"][i] = {**trial["天赋"][i], "等级": skill_level + step}
                change = _delta(baseline, _damage(trial))
                if change is not None and change * step > 0:
                    skill_gains.append((change * step, i, step))
            choices = sorted(_SUBSTATS, key=lambda key: -weights.get(key, 0))
            for stat in [key for key in choices if weights.get(key, 0) > 0][:3]:
                try:
                    trial = _virtual_substat(simulation, stat, _SUBSTATS[stat])
                    change = _delta(baseline, _damage(trial)) if trial else None
                except (KeyError, TypeError, ValueError, IndexError):
                    change = None
                if change is not None:
                    amount = _stat_value(stat, _SUBSTATS[stat])
                    damage.append((stat, amount, change))

    skill_gains.sort(reverse=True)
    key_skill = skill_gains[0][1] if skill_gains else None
    score = None
    if (
        scoring
        and level is not None
        and weapon_level is not None
        and all(value is not None for value in levels)
        and scored_count == present
    ):
        talent_values = [min(10, max(0, value)) / 10 for value in levels]
        if key_skill is None:
            talent_score = sum(talent_values) / 3
        else:
            talent_score = 0.6 * talent_values[key_skill] + 0.2 * sum(
                value for i, value in enumerate(talent_values) if i != key_skill
            )
        score = round(
            15 * min(1, max(0, level) / 90)
            + 15 * min(1, max(0, weapon_level) / 90)
            + 20 * talent_score
            + 50 * min(1, total / _ARTIFACT_SCORE_LIMIT)
        )

    advice = []
    missing = [slot for slot, artifact in zip(_SLOTS, slots) if not artifact]
    if missing:
        advice.append(f"先补齐{'、'.join(missing)}；圣遗物评分目前仅统计已装备部位。")
    if not weapon.get("名称") or weapon_level is None:
        advice.append("确认已装备武器并更新面板，再评估武器和伤害。")
    elif weapon_level < 80:
        advice.append(
            f"优先将{weapon.get('名称')}从{_display(weapon_level)}级提升至80级以上。"
        )
    if level is not None and level < 80:
        advice.append(f"将角色从{_display(level)}级提升至80级以上，再按资源考虑突破。")
    for gain, index, step in skill_gains:
        if step == 1:
            advice.append(
                f"优先提升{_SKILLS[index]}：面板{_display(levels[index])}→{_display(levels[index] + 1)}级，默认项目模拟{gain:+.2f}%。"
            )
            break
    highlight = None
    candidate_substats = []
    if candidate:
        gain, index, artifact, candidate_score = candidate
        new_score = candidate_score[1]
        change = None
        main = artifact.get("主属性") or {}
        subs = "/".join(
            f"{s.get('属性名')}{_stat_value(s.get('属性名', ''), s.get('属性值'))}"
            for s in artifact.get("词条", [])[:2]
            if isinstance(s, dict)
        )
        detail = f"{artifact.get('所属套装', '未知套装')}·{artifact.get('名称', _SLOTS[index])} +{_display(artifact.get('等级'))}，{main.get('属性名', '未知主词条')}"
        if subs:
            detail += f"，{subs}"
        message = (
            f"缓存{_SLOTS[index]}：{detail}；评分{scores[index][1]:.1f}→{new_score:.1f}"
        )
        if baseline:
            try:
                replacement = list(role["圣遗物"])
                original_index = next(
                    i
                    for i, item in enumerate(replacement)
                    if item.get("部位") == _SLOTS[index]
                )
                replacement[original_index] = artifact
                change = _delta(
                    baseline, _damage(_apply_combination(role, replacement))
                )
                if change is not None:
                    message += (
                        f"，默认项目模拟{change:+.2f}%"
                        + ("，慎换" if change < 0 else "")
                        + "。"
                    )
                else:
                    message += "（仅比较评分）。"
            except (KeyError, TypeError, ValueError, IndexError, StopIteration):
                message += "（仅比较评分）。"
        else:
            message += "（仅比较评分）。"
        if not advice:
            highlight = (index, artifact, scores[index][1], new_score, change)
            candidate_substats = _substats(artifact, weights, candidate_score)
        advice.append(message)
    advice.extend(notes)
    focus = None
    ranked = [(score[1], i) for i, score in enumerate(scores) if score]
    if ranked:
        _, index = min(ranked)
        main_name = (slots[index].get("主属性") or {}).get("属性名")
        priorities = sorted(
            (key for key in _SUBSTATS if key != main_name and weights.get(key, 0) > 0),
            key=lambda key: -weights[key],
        )[:3]
        if priorities:
            focus = index
            advice.append(
                f"{_SLOTS[index]}优先选{'、'.join(priorities)}，保留套装效果。"
            )
    if not scoring:
        advice.append("角色权重或装备数据不完整；更新角色面板后再比较圣遗物。")
    if len(advice) < 2:
        advice.append("根据实际队伍检查元素充能与套装效果，再决定是否替换装备。")
    if len(advice) < 2:
        advice.append("补全角色、武器和天赋面板后再评估养成优先级。")

    return {
        "name": name,
        "score": score,
        "facts": facts,
        "stats": _stats(prop, weights, element),
        "pieces": pieces,
        "slots": slots,
        "substats": [
            _substats(piece, weights, score_info)
            for piece, score_info in zip(slots, scores)
        ],
        "candidate_substats": candidate_substats,
        "total": total if scored_count == 5 else None,
        "highlight": highlight,
        "focus": focus,
        "advice": advice[:4],
        "baseline": baseline,
        "damage": damage,
    }
