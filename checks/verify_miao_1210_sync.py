"""Exercise December Miao changes through panel conversion and damage APIs."""

import unittest

from verify_miao_73_sync import artifacts, cards, make_role
from verify_mitya_damage import profile

from data_source.damage.adapter import build_context
from data_source.damage.artifact_stats import static_two_piece_suits
from data_source.damage.buffs import apply_common_buffs
from data_source.damage.engine import get_role_dmg
from data_source.damage.rules import get_rule


class DecemberSyncChecks(unittest.TestCase):
    def test_danica_damage_and_guard_bonus(self):
        rule = get_rule("达妮卡")
        self.assertEqual(rule.details[1].title, "Q后E荡除之志星超导伤害")
        for cons in range(7):
            _, role = make_role("达妮卡", cons)
            rows = get_role_dmg(role)
            self.assertEqual(len(rows), 8)
            for title, values in rows.items():
                if title != "额外说明":
                    self.assertGreater(float(values[0]), 0)
            self.assertEqual(get_role_dmg(role, default_only=True), {"E护盾吸收量": rows["E护盾吸收量"]})
            if cons <= 1:
                bonus = "御前护卫形态攻击力提升"
                self.assertEqual(rows[bonus], ("472" if cons else "236",))
                role["属性"]["额外攻击"] = 5000
                self.assertEqual(get_role_dmg(role)[bonus], ("800" if cons else "400",))

    def test_weapon_element_gates(self):
        for element in ("雷", "冰", "火"):
            _, role = make_role("达妮卡", 0)
            role["元素"] = element
            for name in ("春潮", "炎烈狮牙", "秘星典谕"):
                role["武器"]["名称"] = name
                context = build_context(role)
                apply_common_buffs(context)
                attr = context.attr
                tide = name == "春潮" and element == "雷"
                self.assertEqual(attr.atk_pct, 20 if name == "炎烈狮牙" else 16 if tide else 0)
                self.assertEqual(attr.reaction_bonus.get("stellarConduct", 0), 40 if tide else 0)
                self.assertEqual(attr.mastery, 120 if name == "秘星典谕" else 0)
                self.assertEqual(attr.talent("stellar").cdmg, 36 if name == "秘星典谕" and element in ("冰", "雷") else 0)

    def test_anastasia_stellar_damage(self):
        for cons in range(7):
            _, role = make_role("安娜丝塔夏", cons)
            context = build_context(role)
            apply_common_buffs(context)
            self.assertEqual(context.attr.talent("stellar").cdmg, 40)
            rows = get_role_dmg(role)
            self.assertEqual(len(rows), 6)
            for title, values in rows.items():
                if title != "额外说明":
                    self.assertGreater(float(values[0]), 0)

    def test_default_damage_and_klee_constellation_gate(self):
        for name, title in (
            ("八重神子", "【辉映·星超导】强化落雷命中后额外星超导伤害"),
            ("妮露", "丰穰之核伤害"),
        ):
            rule = get_rule(name)
            self.assertEqual(rule.details[rule.default_detail].title, title)

        for cons in range(7):
            data = profile(cons, 0, 0)
            data.update({"名称": "可莉", "元素": "火"})
            rows = get_role_dmg(data)
            self.assertTrue(rows)
            six_rows = [title for title in rows if "6命Q后" in title]
            self.assertEqual(len(six_rows), 2 if cons == 6 else 0)

    def test_xilonen_output_score_threshold(self):
        _, role = make_role("达妮卡", 0)
        role["名称"] = "希诺宁"
        for crit_damage, expected in ((1.399, 0), (1.4, 100)):
            role["属性"]["暴击率"] = .5
            role["属性"]["暴击伤害"] = crit_damage
            weight, title = artifacts.get_effective(role)
            self.assertEqual(weight.get("元素伤害加成", 0), expected)
            self.assertEqual("战斗" in title, expected == 100)

    def test_new_set_effects_and_recommendation_groups(self):
        self.assertIn("肇史之遗", static_two_piece_suits("百分比攻击力"))
        for suit, element, crit, skill_bonus in (
            ("肇史之遗", "冰", 20, 0),
            ("肇史之遗", "雷", 0, 0),
            ("遥天奉翠华引", "冰", 0, 25),
        ):
            for count in (2, 4):
                data = profile(0, 0, 0)
                data["元素"] = element
                data["圣遗物"] = [{"所属套装": suit}] * count
                context = build_context(data)
                apply_common_buffs(context)
                self.assertEqual(context.attr.cpct, 50 + (crit if count == 4 else 0))
                self.assertEqual(context.attr.talent("stellar").cpct, crit if count == 4 and suit == "肇史之遗" else 0)
                self.assertEqual(context.attr.talent("e").dmg, skill_bonus if count == 4 else 0)
                self.assertEqual(context.attr.talent("q").dmg, skill_bonus if count == 4 else 0)
                self.assertEqual(context.attr.atk_pct, 18 if suit == "肇史之遗" else 0)

    def test_new_equipment_converts_without_enka_localization(self):
        metadata = cards.role_info_json["达妮卡"]
        props = dict.fromkeys(map(str, (1, 4, 7, 20, 22, 23, 26, 27, 28, 30, 2000, 2001, 2002, *range(40, 47))), 0)
        props.update({"1": 14000, "4": 1000, "7": 800, "2000": 20000, "2001": 2000, "2002": 1000})
        for prefix, suit, flower in ((15049, "肇史之遗", "恩典之华"), (15050, "遥天奉翠华引", "尘露一捻")):
            player = cards.PlayerInfo.__new__(cards.PlayerInfo)
            player.roles = {}
            player.data = {"圣遗物榜单": []}
            player.set_role({
                "avatarId": int(metadata["id"]),
                "propMap": {"4001": {"val": "90"}},
                "skillLevelMap": dict(zip(metadata["技能"], (6, 8, 10))),
                "fightPropMap": props,
                "equipList": [{
                    "reliquary": {"level": 21},
                    "flat": {"icon": f"UI_RelicIcon_{prefix}_4", "rankLevel": 5,
                             "reliquaryMainstat": {"mainPropId": "FIGHT_PROP_HP", "statValue": 4780}},
                }, {
                    "itemId": 12438, "weapon": {"level": 90},
                    "flat": {"nameTextMapHash": "not-in-enka", "icon": "api_weapon_icon", "rankLevel": 4,
                             "weaponStats": [{"statValue": 510}]},
                }],
            })
            role = player.roles["达妮卡"]
            self.assertEqual(role["武器"]["名称"], "炎烈狮牙")
            self.assertEqual(role["武器"]["图标"], "api_weapon_icon")
            self.assertEqual(role["圣遗物"][0]["名称"], flower)
            self.assertEqual(role["圣遗物"][0]["所属套装"], suit)


if __name__ == "__main__":
    unittest.main()
