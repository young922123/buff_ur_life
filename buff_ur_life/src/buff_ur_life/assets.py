"""設計稿裡的原始圖片（寵物插畫、導覽列圖示），放在 resources/ 底下。

用 tools/extract_assets.py 從設計稿 PDF 匯出，或自己把 PNG 放進對應的檔名。
"""

from pathlib import Path

import toga

RESOURCES = Path(__file__).parent / "resources"

# 寵物：每一種有「平常」和「開心（被摸摸）」兩張圖
PETS = {
    "賓士貓": {
        "species": "cat",
        "normal": "pets/阿奇/阿奇_正常狀態.PNG",
        "happy": "pets/阿奇/阿奇_摸摸.PNG",
        "complete": "pets/阿奇/阿奇_伸懶腰.PNG",
        "heart": "pets/阿奇/素材_愛心.PNG",
        "star1": "pets/阿奇/素材_星星1.PNG",
        "star2": "pets/阿奇/素材_星星2.PNG",
    },
    "灰白貓": {"species": "cat", "normal": "pets/gray_lying.png", "happy": "pets/gray_stretch.png"},
    "白線貓": {"species": "cat", "normal": "pets/line_cat.png", "happy": "pets/line_cat.png",
              "dark_only": True},  # 白色線條，只在深色主題看得到
    "鸚鵡": {"species": "bird", "normal": "pets/parrot.png", "happy": "pets/parrot.png"},
}
DEFAULT_PET = "賓士貓"

# Visible artwork bounds, normalized to the source image size.
PET_VISIBLE_BOUNDS = {
    PETS["賓士貓"]["normal"]: (59 / 715, 19 / 758, 671 / 715, 1.0),
    PETS["賓士貓"]["happy"]: (101 / 749, 53 / 803, 691 / 749, 1.0),
}

NAV_ICONS = ["icons/home.png", "icons/schedule.png", None, "icons/mood.png",
             "icons/settings.png"]  # None = 中間的「＋」圓鈕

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


def pet_image(pet_name, state, dark=False):
    if pet_name not in available_pets(dark):
        pet_name = DEFAULT_PET
    pet = PETS[pet_name]
    key = state if state in ("normal", "happy", "complete") else "normal"
    name = pet.get(key) or pet.get("happy") or pet["normal"]
    return name, image(name)


def pet_effect(pet_name, effect):
    """Return an optional decorative image for a pet state."""
    pet = PETS.get(pet_name, {})
    name = pet.get(effect)
    return image(name) if name else None


def move_frame_paths(facing):
    """Files of the bottom cat's page-change animation, facing "left" or "right".

    pets/hop/ (tools/extract_transform_frames.py: sit -> run -> sit, frame 0 = sitting);
    falls back to the older pets/run/ frames. Empty if neither has been added.
    """
    for folder in ("pets/hop", "pets/run"):
        paths = []
        while path(f"{folder}/{facing}_{len(paths)}.png").exists():
            paths.append(path(f"{folder}/{facing}_{len(paths)}.png"))
        if paths:
            return paths
    return []


def run_frames(facing):
    """The bottom cat's page-change animation as toga Images (see move_frame_paths)."""
    return [image(str(p.relative_to(RESOURCES)).replace("\\", "/"))
            for p in move_frame_paths(facing)]


def species(pet_name):
    return (PETS.get(pet_name) or PETS[DEFAULT_PET])["species"]
