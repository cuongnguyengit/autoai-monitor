"""Validate the upload processor's raster output before either CLI starts."""
from __future__ import annotations

from base64 import b64encode


def encode_images(images: tuple[bytes, ...]) -> list[tuple[str, str]]:
    """Return media types and raw base64 for native image blocks, never file paths."""
    if (not isinstance(images, tuple) or len(images) > 8
            or any(not isinstance(image, bytes) or len(image) > 3 * 1024**2 for image in images)
            or sum(map(len, images)) > 16 * 1024**2):
        raise RuntimeError("Mỗi lượt nhận tối đa 8 ảnh, 3 MiB mỗi ảnh và 16 MiB tổng cộng.")
    result = []
    for image in images:
        if image.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "image/png"
        elif image.startswith(b"\xff\xd8\xff"):
            mime = "image/jpeg"
        else:
            raise RuntimeError("Chỉ nhận ảnh PNG hoặc JPEG đã xử lý.")
        result.append((mime, b64encode(image).decode("ascii")))
    return result
