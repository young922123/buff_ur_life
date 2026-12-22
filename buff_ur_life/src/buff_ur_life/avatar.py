"""大頭貼: pick a picture, make it a round icon, and carry it in the profile.

The icon is the picture's centre square, cut into a circle with transparent corners
(SIZE px), so it fits every round holder in the app (settings, the 好友 bars and
circles) without any cropping at draw time. It is saved on this device and, signed in,
in the account's profile (base64 PNG), where friends see it and other devices get it.
"""

import base64
import io
import sys

SIZE = 192  # px: the stored icon (shown at most ~130 px)


def round_icon(data):
    """Picture bytes (any format) -> PNG bytes of the round SIZE x SIZE icon.
    (iOS: `data` is the UIImage its photo chooser gave.)"""
    if sys.platform == "ios":
        from . import ios

        return ios.round_icon(data, SIZE)
    try:
        from PIL import Image, ImageDraw, ImageOps
    except ImportError:  # Android: no Pillow build there; Android's own Bitmap does it
        return _round_icon_android(data)

    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("RGBA")  # phone photos: turn upright
    except Exception:
        raise ValueError("這個檔案不是圖片。")
    side = min(img.size)
    left, top = (img.width - side) // 2, (img.height - side) // 2
    img = img.crop((left, top, left + side, top + side)).resize((SIZE, SIZE), Image.LANCZOS)
    flat = Image.new("RGBA", (SIZE, SIZE), (255, 255, 255, 255))  # a see-through picture
    flat.alpha_composite(img)  # goes on white (its clear parts showed black otherwise)
    img = flat
    big = SIZE * 4  # draw the circle 4x larger and shrink it: smooth edge
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, big - 1, big - 1), fill=255)
    img.putalpha(mask.resize((SIZE, SIZE), Image.LANCZOS))
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


def _round_icon_android(data):
    from android.graphics import (Bitmap, BitmapFactory, Canvas, Matrix, Paint, PorterDuff,
                                  PorterDuffXfermode, RectF)
    from android.media import ExifInterface
    from java.io import ByteArrayInputStream, ByteArrayOutputStream

    source = BitmapFactory.decodeByteArray(data, 0, len(data))
    if source is None:
        raise ValueError("這個檔案不是圖片。")
    turn = Matrix()
    try:  # phone photos: turn upright
        exif = ExifInterface(ByteArrayInputStream(data))
        degrees = {ExifInterface.ORIENTATION_ROTATE_90: 90,
                   ExifInterface.ORIENTATION_ROTATE_180: 180,
                   ExifInterface.ORIENTATION_ROTATE_270: 270}.get(
            exif.getAttributeInt(ExifInterface.TAG_ORIENTATION,
                                 ExifInterface.ORIENTATION_NORMAL), 0)
        turn.postRotate(float(degrees))
    except Exception:
        pass
    w, h = source.getWidth(), source.getHeight()
    side = min(w, h)
    square = Bitmap.createBitmap(source, (w - side) // 2, (h - side) // 2, side, side, turn, True)
    scaled = Bitmap.createScaledBitmap(square, SIZE, SIZE, True)
    flat = Bitmap.createBitmap(SIZE, SIZE, Bitmap.Config.ARGB_8888)
    flat_canvas = Canvas(flat)
    flat_canvas.drawColor(-1)  # white under a see-through picture
    flat_canvas.drawBitmap(scaled, 0.0, 0.0, None)
    scaled = flat
    icon = Bitmap.createBitmap(SIZE, SIZE, Bitmap.Config.ARGB_8888)
    canvas = Canvas(icon)
    paint = Paint(Paint.ANTI_ALIAS_FLAG)
    canvas.drawOval(RectF(0.0, 0.0, float(SIZE), float(SIZE)), paint)  # the circle...
    paint.setXfermode(PorterDuffXfermode(PorterDuff.Mode.SRC_IN))
    canvas.drawBitmap(scaled, 0.0, 0.0, paint)  # ...filled with the picture
    out = ByteArrayOutputStream()
    icon.compress(Bitmap.CompressFormat.PNG, 100, out)
    return bytes(out.toByteArray())


def to_text(png):
    return base64.b64encode(png).decode("ascii")


def from_text(text):
    try:
        return base64.b64decode(text) if text else None
    except (ValueError, TypeError):
        return None


_images = {}


def image_from_text(text):
    """A friend's icon (profile text) as a toga Image; None if there is none."""
    if not text:
        return None
    if text not in _images:
        data = from_text(text)
        try:
            import toga

            _images[text] = toga.Image(src=data) if data else None
        except Exception:
            _images[text] = None
    return _images[text]


async def pick_picture(app):
    """Let the user choose a picture; its bytes, or None if they cancelled.

    Desktop: a file dialog. Android, iOS: the system picture chooser (toga has no
    file dialog there).
    """
    import toga

    android = getattr(app._impl, "start_activity", None)
    if android is not None and type(app._impl).__module__.startswith("toga_android"):
        return await _pick_android(app)
    if sys.platform == "ios":
        from . import ios

        return await ios.pick_picture(app)
    chosen = await app.main_window.dialog(toga.OpenFileDialog(
        "選一張大頭貼", file_types=["png", "jpg", "jpeg", "gif", "bmp", "webp"]))
    if not chosen:
        return None
    with open(chosen, "rb") as f:
        return f.read()


async def _pick_android(app):
    import asyncio

    from android.content import Intent

    intent = Intent(Intent.ACTION_GET_CONTENT)
    intent.setType("image/*")
    intent.addCategory(Intent.CATEGORY_OPENABLE)
    done = asyncio.get_running_loop().create_future()

    def finished(code, data):
        if not done.done():
            done.set_result(data)

    app._impl.start_activity(intent, on_complete=finished)
    data = await done
    if data is None or data.getData() is None:
        return None
    resolver = app._impl.native.getContentResolver()
    stream = resolver.openInputStream(data.getData())
    try:
        from java import jarray, jbyte

        buffer, chunks = jarray(jbyte)(65536), []
        while (n := stream.read(buffer)) > 0:
            chunks.append(bytes(buffer)[:n])
        return b"".join(chunks)
    finally:
        stream.close()
