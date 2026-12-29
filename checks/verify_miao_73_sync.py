"""Check 7.3 API conversion, constellation levels and weapon identification."""

import importlib
import sys
import types
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
package = types.ModuleType("_miao_73_check")
package.__path__ = [str(ROOT)]
sys.modules[package.__name__] = package
cards = importlib.import_module("_miao_73_check.utils.card_utils")
artifacts = importlib.import_module("_miao_73_check.utils.artifact_utils")


def make_role(name, cons, *, weapon_hash=None):
    metadata = cards.role_info_json[name]
    props = {str(key): 0 for key in (1, 4, 7, 20, 22, 23, 26, 27, 28, 30, 2000, 2001, 2002, *range(40, 47))}
    props.update({"1": 14000, "4": 1000, "7": 830, "20": .5, "22": 1, "23": 1.5, "2000": 20000, "2001": 2000, "2002": 1000})
    player = cards.PlayerInfo.__new__(cards.PlayerInfo)
    player.roles = {}
    player.data = {"圣遗物榜单": []}
    player.set_role({
        "avatarId": int(metadata["id"]),
        "propMap": {"4001": {"val": "90"}},
        "skillLevelMap": dict(reversed(list(zip(metadata["技能"], [6, 8, 10])))),
        "talentIdList": list(range(cons)),
        "fightPropMap": props,
        "equipList": [{
            "itemId": None if weapon_hash else (12517 if name == "达妮卡" else 15517),
            "weapon": {"level": 90},
            # The upstream item ID must work before Enka knows the name hash.
            "flat": {"nameTextMapHash": weapon_hash or "not-in-enka", "icon": "api_weapon_icon", "rankLevel": 5, "weaponStats": [{"statValue": 674}]},
        }],
    })
    return player, player.roles[name]


class Miao73Checks(unittest.TestCase):
    def test_enka_names_and_icons(self):
        for key, name in [(86159539, "春潮"), ("405838867", "银昼"), (986027107, "炎烈狮牙")]:
            _, role = make_role("达妮卡", 5, weapon_hash=key)
            self.assertEqual(role["武器"]["名称"], name)
            self.assertEqual(role["命座"][2::2], ["UI_Talent_U_Danica_02", "UI_Talent_U_Danica_01"])

    def test_new_roles_parse_with_correct_constellation_talents(self):
        for name in ("达妮卡", "安娜丝塔夏"):
            for cons in range(7):
                with self.subTest(name=name, cons=cons):
                    _, role = make_role(name, cons)
                    self.assertEqual([s["等级"] for s in role["天赋"]], [6, 11 if cons >= 5 else 8, 13 if cons >= 3 else 10])
                    self.assertEqual(len(role["命座"]), cons)
                    self.assertEqual(role["武器"]["名称"], "春潮" if name == "达妮卡" else "银昼")
                    self.assertEqual(role["武器"]["图标"], "api_weapon_icon")
                    weight, _ = artifacts.get_effective(role)
                    expected = (50 if cons else 100) if name == "达妮卡" else 40
                    self.assertEqual(weight["元素充能效率"], expected)

    def test_anastasia_weapon_recharge_weight(self):
        _, role = make_role("安娜丝塔夏", 0)
        role["武器"]["名称"] = "试作金珀"
        weight, title = artifacts.get_effective(role)
        self.assertEqual(weight["元素充能效率"], 50)
        self.assertNotIn("专武", title)

        role["武器"]["名称"] = "银昼"
        weight, title = artifacts.get_effective(role)
        self.assertEqual(weight["元素充能效率"], 40)
        self.assertIn("专武", title)

    def test_danica_combat_threshold(self):
        for cons in (0, 1):
            _, role = make_role("达妮卡", cons)
            for cdmg, combat in ((1.399, False), (1.4, True)):
                role["属性"].update(暴击率=.5, 暴击伤害=cdmg)
                weight, title = artifacts.get_effective(role)
                self.assertEqual("高配" in title, bool(cons))
                self.assertEqual("战斗" in title, combat)
                self.assertEqual(weight.get("元素精通", 0), 75 if combat else 0)
                if combat:
                    self.assertEqual(weight["百分比攻击力"], 75)

    def test_valeriy_recharge_weight(self):
        _, role = make_role("达妮卡", 0)
        role["名称"] = "瓦列里"
        weight, _ = artifacts.get_effective(role)
        self.assertEqual(weight["元素充能效率"], 100)

if __name__ == "__main__":
    unittest.main()
