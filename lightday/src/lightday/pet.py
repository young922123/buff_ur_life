"""陪你的小貓 / 小狗。"""

import random

FACES = {
    "cat": {"happy": "😸", "normal": "🐱", "sad": "😿", "sleepy": "🐱💤"},
    "dog": {"happy": "🐶✨", "normal": "🐶", "sad": "🐶💧", "sleepy": "🐶💤"},
}
PAT_LINES = {
    "cat": ["喵～", "呼嚕呼嚕……", "（蹭蹭你的手）", "再摸一下嘛", "喵嗚？"],
    "dog": ["汪！", "（尾巴瘋狂搖）", "再摸摸！", "嗚汪～最喜歡你了", "（翻肚子）"],
}


def face(pet_type, mood):
    return FACES.get(pet_type, FACES["cat"])[mood]


def status(pet_type, total, done, user_mood):
    """Return (face, line) for today's situation."""
    sound = "喵" if pet_type == "cat" else "汪"
    if user_mood == "tired":
        if total and done == total:
            return face(pet_type, "happy"), f"累了還是做完了，超厲害！今天早點休息{sound}～"
        return face(pet_type, "sleepy"), f"今天辛苦了，任務已經幫你減量，做一件就很棒了{sound}"
    if total == 0:
        return face(pet_type, "normal"), f"今天沒有任務～去「傾倒」把腦袋清空吧{sound}！"
    if done == total:
        return face(pet_type, "happy"), f"全部完成！{sound}{sound}！要摸摸頭嗎？"
    if done == 0:
        return face(pet_type, "normal"), f"今天只有 {total} 件事，先從最小的開始{sound}"
    return face(pet_type, "happy"), f"還剩 {total - done} 件，一件一件來{sound}～"


def pat_line(pet_type):
    return random.choice(PAT_LINES.get(pet_type, PAT_LINES["cat"]))


def hearts(affection):
    level = min(affection // 5, 5)
    return "❤" * level + "♡" * (5 - level)
