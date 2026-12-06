"""테스트용 실제 이미지 바이트. 업로드할 때 Pillow 로 열어 보므로 가짜 바이트는 거부된다."""

import io

from PIL import Image


def make_image(fmt: str, size: tuple[int, int] = (8, 8)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (200, 80, 40)).save(out, format=fmt)
    return out.getvalue()


JPEG = make_image("JPEG")
PNG = make_image("PNG")
WEBP = make_image("WEBP")
