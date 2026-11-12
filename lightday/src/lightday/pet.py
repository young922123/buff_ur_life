"""陪你的小貓 / 小狗會說的話。"""

import random

PAT_LINES = {
    "cat": ["喵～", "呼嚕呼嚕……", "（蹭蹭你的手）", "再摸一下嘛", "喵嗚？", "（翻肚子）"],
    "dog": ["汪！", "（尾巴瘋狂搖）", "再摸摸！", "嗚汪～最喜歡你了", "（翻肚子）"],
    "bird": ["啾！", "（歪頭）", "今天也要用心生活！", "啾啾～再摸一下", "（拍拍翅膀）"],
}

# 冷笑話，摸摸的時候偶爾會講
PUNS = [
    "高麗菜死了會變什麼？\n……高利貸",
    "哪種動物最沒禮貌？\n……豬，因為豬不謝",
    "什麼東西越洗越髒？\n……水",
    "布跟紙怕什麼？\n……布怕一萬，紙怕萬一",
    "為什麼海是藍的？\n……因為魚在裡面吐泡泡：blue blue blue",
    "哪個城市最冷？\n……台中，因為台中有冷氣團",
]

EMOTION_GOOD = [
    "收進罐罐了！以後難過的時候拿出來看{s}",
    "聽起來好棒，我也替你開心{s}～",
    "又多一顆好心情，罐罐變重了{s}！",
]
EMOTION_BAD = [
    "丟掉了！壞心情不准回來{s}",
    "辛苦了，抱一下。那些事不是你的錯{s}",
    "揉成一團丟掉，今天先對自己好一點{s}",
]


def sound(species):
    return {"cat": "喵", "dog": "汪", "bird": "啾"}.get(species, "喵")


def status(pet_type, total, done, user_mood):
    """A line for the thought bubble when there's no fresh AI message."""
    s = sound(pet_type)
    if user_mood == "tired":
        if total and done == total:
            return f"累了還是做完了，超厲害！早點休息{s}～"
        return f"今天辛苦了，做一件就很棒了{s}"
    if total == 0:
        return f"今天沒有任務～\n按「＋」把腦袋清空吧{s}！"
    if done == total:
        return f"全部完成！{s}{s}！\n要摸摸頭嗎？"
    if done == 0:
        return f"今天有 {total} 件事，\n先從最小的開始{s}"
    return f"還剩 {total - done} 件，\n一件一件來{s}～"


def pat_line(pet_type):
    if random.random() < 0.4:
        return random.choice(PUNS)
    return random.choice(PAT_LINES.get(pet_type, PAT_LINES["cat"]))


def emotion_reply(pet_type, good):
    return random.choice(EMOTION_GOOD if good else EMOTION_BAD).format(s=sound(pet_type))
