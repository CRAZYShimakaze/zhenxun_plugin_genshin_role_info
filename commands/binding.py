from ..utils.card_utils import player_info_path
from ..utils.json_utils import load_json, save_json


async def get_uid(user_qq):
    qq2uid = load_json(f"{player_info_path}/qq2uid.json")
    return qq2uid.get(str(user_qq), "")


def bind_uid(user_qq, uid):
    qq2uid = load_json(f"{player_info_path}/qq2uid.json")
    qq2uid[str(user_qq)] = uid
    save_json(qq2uid, f"{player_info_path}/qq2uid.json")


def unbind_uid(user_qq):
    qq2uid = load_json(f"{player_info_path}/qq2uid.json")
    key = str(user_qq)
    if key not in qq2uid:
        return False
    del qq2uid[key]
    save_json(qq2uid, f"{player_info_path}/qq2uid.json")
    return True
