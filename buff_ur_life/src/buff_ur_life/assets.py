"""設計稿裡的原始圖片（寵物插畫、導覽列圖示），放在 resources/ 底下。

用 tools/extract_assets.py 從設計稿 PDF 匯出，或自己把 PNG 放進對應的檔名。
"""

import json
from pathlib import Path

import toga

RESOURCES = Path(__file__).parent / "resources"

# 寵物：主頁的圖（平常 / 開心（被摸摸）/ 完成）、特效，和左下角小寵物的動畫：
#   roll = 離開主頁時從大圖翻滾到左下角的動畫（資料夾裡有 0.png… 和 frames.json）
#   hop  = 其他頁之間換頁時跑步的動畫（right_0.png… / left_0.png…，第 0 格是坐著）
#   scale = 主頁圖在各狀態下縮放多少（沒寫就是 1）
# 動畫用 tools/extract_transform_frames.py 從 GIF 拆出來。
EFFECTS = {
    "heart": "pets/阿奇/素材_愛心.PNG",
    "star1": "pets/阿奇/素材_星星1.PNG",
    "star2": "pets/阿奇/素材_星星2.PNG",
}
PETS = {
    "賓士貓": {
        "species": "cat",
        "label": "貓咪",  # name under its picture in the settings
        "normal": "pets/阿奇/home_cat.png",  # the clean drawing (home.png, petted.GIF frame 0)
        "happy": "pets/阿奇/阿奇_摸摸.PNG",
        "complete": "pets/阿奇/home_cat.png",  # (the day's done: the yawn clip, then stars)
        **EFFECTS,
        "roll": "pets/roll",
        "petted": "pets/petted",  # 摸摸 (tap the pet on 主頁): tools/extract_petted.py
        "done": "pets/yawn",  # 今天的任務全部完成: played once (same tool)
        "hop": "pets/hop",
        "run": "pets/run",  # older run frames, used if hop/ is missing
        "scale": {"normal": 0.62, "happy": 0.72, "complete": 0.62},  # home_cat.png is cropped tight
    },
    "邊境牧羊犬": {
        "species": "dog",
        "label": "狗狗",
        "normal": "pets/dog/static.png",  # 只有一張圖：開心、完成也用它（加上愛心、星星）
        **EFFECTS,
        "roll": "pets/dog/roll",
        "hop": "pets/dog/hop",
        "done": "pets/dog/done",  # 今天的任務全部完成: dog_finish.gif
        "scale": {"normal": 0.72, "happy": 0.72, "complete": 0.72},
    },
}
DEFAULT_PET = "賓士貓"

# Visible artwork bounds, normalized to the source image size.
PET_VISIBLE_BOUNDS = {
    PETS["賓士貓"]["normal"]: (0.0123, 0.0115, 0.9877, 0.9885),
    PETS["賓士貓"]["happy"]: (101 / 749, 53 / 803, 691 / 749, 1.0),
    PETS["邊境牧羊犬"]["normal"]: (2 / 518, 2 / 570, 516 / 518, 568 / 570),
}

NAV_ICONS = ["icons/home.png", "icons/schedule.png", None, "icons/mood.png",
             "icons/friends.png"]  # None = 中間的「＋」圓鈕

_cache = {}


def path(name):
    return RESOURCES / name


def image(name):
    """A toga.Image for resources/<name>, or None if that file isn't there."""
    if name not in _cache:
        p = path(name)
        _cache[name] = toga.Image(p) if p.exists() else None
    return _cache[name]


def available_pets(dark=False):
    """Pets whose pictures are in resources/ and show up on this theme."""
    found = [name for name, pet in PETS.items()
             if path(pet["normal"]).exists() and (dark or not pet.get("dark_only"))]
    return found or [DEFAULT_PET]


def pet_key(pet_name):
    """`pet_name` if it's a known pet, else the default one (e.g. an old saved choice)."""
    return pet_name if pet_name in PETS else DEFAULT_PET


def pet_image(pet_name, state, dark=False):
    if pet_name not in available_pets(dark):
        pet_name = DEFAULT_PET
    pet = PETS[pet_name]
    key = state if state in ("normal", "happy", "complete") else "normal"
    name = pet.get(key) or pet.get("happy") or pet["normal"]
    return name, image(name)


def pet_scale(pet_name, state):
    """How much of its box the home picture fills in this state (see PETS "scale")."""
    return PETS[pet_key(pet_name)].get("scale", {}).get(state, 1.0)


def petted_frames(pet_name):
    """The pet's 被摸 animation: (frames.json info, [image names]) or (None, [])."""
    return clip_frames(pet_name, "petted")


def clip_frames(pet_name, clip):
    """One of the pet's home-page clips ("petted", "done"): (frames.json info,
    [image names]) or (None, []) if the pet doesn't have it."""
    folder = PETS.get(pet_key(pet_name), {}).get(clip)
    if not folder:
        return None, []
    try:
        import json

        info = json.loads(path(f"{folder}/frames.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, []
    names = [f"{folder}/{i}.png" for i in range(info.get("count", 0))]
    return info, [n for n in names if path(n).exists()]


def pet_effect(pet_name, effect):
    """Return an optional decorative image for a pet state."""
    pet = PETS.get(pet_name, {})
    name = pet.get(effect)
    return image(name) if name else None


# The bottom cat's run between pages: True = mirrored (running left) when going to the
# previous page; False = always the original frames.
MIRROR_RUN_LEFT = True
# Which way the bottom cat sits when it isn't running: always the original picture, so
# the tail is always on the same side (also after running left).
SIT_FACING = "right"


def run_facing(step):
    """Which way the bottom cat runs for a page change of `step` (+1 next, -1 previous)."""
    return "left" if step < 0 and MIRROR_RUN_LEFT else "right"


def move_frame_paths(facing, pet_name=DEFAULT_PET):
    """Files of the bottom pet's page-change animation, facing "left" or "right".

    The pet's hop/ folder (tools/extract_transform_frames.py: sit -> run -> sit, frame 0 =
    sitting); falls back to its older run/ frames. Empty if neither has been added.
    """
    pet = PETS[pet_key(pet_name)]
    for folder in (pet.get("hop"), pet.get("run")):
        if not folder:
            continue
        paths = []
        while path(f"{folder}/{facing}_{len(paths)}.png").exists():
            paths.append(path(f"{folder}/{facing}_{len(paths)}.png"))
        if paths:
            return paths
    return []


def run_frames(facing, pet_name=DEFAULT_PET):
    """The bottom pet's page-change animation as toga Images (see move_frame_paths)."""
    return [image(str(p.relative_to(RESOURCES)).replace("\\", "/"))
            for p in move_frame_paths(facing, pet_name)]


def roll_info(pet_name=DEFAULT_PET):
    """The pet's roll animation (big home picture <-> bottom-left corner): its frames.json
    (each frame's visible box, plus "rest" / "home") and frame files, or (None, [])."""
    folder = PETS[pet_key(pet_name)].get("roll")
    if not folder:
        return None, []
    try:
        info = json.loads(path(f"{folder}/frames.json").read_text(encoding="utf8"))
    except (OSError, ValueError):
        return None, []
    return info, [path(f"{folder}/{i}.png") for i in range(len(info["frames"]))]


def species(pet_name):
    return PETS[pet_key(pet_name)]["species"]
