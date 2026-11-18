"""設計稿裡的原始圖片（寵物插畫、導覽列圖示），放在 resources/ 底下。

用 tools/extract_assets.py 從設計稿 PDF 匯出，或自己把 PNG 放進對應的檔名。
"""

from pathlib import Path

import toga

RESOURCES = Path(__file__).parent / "resources"

# 寵物：每一種有「平常」和「開心（被摸摸）」兩張圖
PETS = {
    "賓士貓": {"species": "cat", "normal": "pets/tuxedo_sit.png", "happy": "pets/tuxedo_stretch.png"},
    "灰白貓": {"species": "cat", "normal": "pets/gray_lying.png", "happy": "pets/gray_stretch.png"},
    "白線貓": {"species": "cat", "normal": "pets/line_cat.png", "happy": "pets/line_cat.png",
              "dark_only": True},  # 白色線條，只在深色主題看得到
    "鸚鵡": {"species": "bird", "normal": "pets/parrot.png", "happy": "pets/parrot.png"},
}
DEFAULT_PET = "賓士貓"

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
    key = "happy" if state == "happy" else "normal"
    return pet[key], image(pet[key])


def run_frames(facing):
    """The running-pet animation (tools/extract_run_frames.py), facing "left" or "right".

    Empty list if the frames haven't been added to resources/pets/run/ yet.
    """
    frames = []
    while (img := image(f"pets/run/{facing}_{len(frames)}.png")) is not None:
        frames.append(img)
    return frames


def species(pet_name):
    return (PETS.get(pet_name) or PETS[DEFAULT_PET])["species"]
