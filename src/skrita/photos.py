"""Pure photo byte checks: media type sniffing, pixel sizes, metadata-free JPEG validation.

No image decoding and no metadata extraction. Originals are only sniffed by their
leading magic bytes and, for JPEG/PNG, their declared pixel size. Derivatives must be
JPEGs with no metadata-bearing segments. See docs/ARCHITECTURE.md § Activity photos.
"""

import struct
from dataclasses import dataclass

MAX_ORIGINAL_BYTES = 25 * 1024 * 1024
MAX_DISPLAY_BYTES = 8 * 1024 * 1024
MAX_THUMBNAIL_BYTES = 1024 * 1024
MAX_DISPLAY_EDGE = 2048
MAX_THUMBNAIL_EDGE = 512

DERIVATIVE_LIMITS = {
    "display": (MAX_DISPLAY_BYTES, MAX_DISPLAY_EDGE),
    "thumbnail": (MAX_THUMBNAIL_BYTES, MAX_THUMBNAIL_EDGE),
}

MEDIA_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/heic": ".heic"}

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_HEIF_BRANDS = {b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1"}

# Markers without a length field.
_STANDALONE = {0x01, *range(0xD0, 0xD8)}
# Start-of-frame markers carrying the image size (not DHT C4, JPG C8, DAC CC).
_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
# Structural segments allowed in a derivative besides SOF/SOS.
_STRUCTURAL = {0xC4, 0xCC, 0xDB, 0xDD, 0xDC, 0xDE, 0xDF}


class PhotoError(ValueError):
    pass


@dataclass(frozen=True)
class ImageInfo:
    media_type: str
    width: int | None
    height: int | None

    @property
    def extension(self) -> str:
        return MEDIA_TYPES[self.media_type]


def sniff(data: bytes) -> ImageInfo:
    """Identify an original by magic bytes only. Raises PhotoError for anything else."""
    if data.startswith(b"\xff\xd8\xff"):
        width, height = _jpeg_size(data)
        return ImageInfo("image/jpeg", width, height)
    if data.startswith(_PNG_SIGNATURE):
        if len(data) >= 24 and data[12:16] == b"IHDR":
            width, height = struct.unpack(">II", data[16:24])
            if width and height:
                return ImageInfo("image/png", width, height)
        return ImageInfo("image/png", None, None)
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in _HEIF_BRANDS:
        return ImageInfo("image/heic", None, None)
    raise PhotoError("Unsupported image type; upload a JPEG, HEIC or PNG photo")


def _jpeg_size(data: bytes) -> tuple[int | None, int | None]:
    """Best-effort frame size of an original JPEG; walks headers without reading APP data."""
    try:
        for marker, start, end in _segments(data, stop_at_scan=True):
            if marker in _SOF and end - start >= 5:
                height, width = struct.unpack(">HH", data[start + 1 : start + 5])
                return (width or None, height or None)
    except PhotoError:
        pass
    return (None, None)


def _segments(data: bytes, stop_at_scan: bool = False):
    """Yield (marker, payload start, payload end) for each JPEG segment after SOI.

    Entropy-coded scan data is skipped (stuffed 0xFF00 bytes and restart markers stay in
    the scan). The final yielded marker is EOI with its end at the EOI position + 2.
    """
    if not data.startswith(b"\xff\xd8"):
        raise PhotoError("Not a JPEG image")
    position, size = 2, len(data)
    while True:
        if position >= size or data[position] != 0xFF:
            raise PhotoError("Malformed JPEG segment structure")
        while position < size and data[position] == 0xFF:
            position += 1  # Fill bytes before a marker.
        if position >= size:
            raise PhotoError("Truncated JPEG")
        marker = data[position]
        position += 1
        if marker == 0xD9:
            yield marker, position, position
            return
        if marker in _STANDALONE or marker == 0xD8:
            raise PhotoError("Unexpected JPEG marker")
        if position + 2 > size:
            raise PhotoError("Truncated JPEG")
        length = struct.unpack(">H", data[position : position + 2])[0]
        if length < 2 or position + length > size:
            raise PhotoError("Truncated JPEG")
        start, end = position + 2, position + length
        yield marker, start, end
        position = end
        if marker == 0xDA:
            if stop_at_scan:
                return
            # Skip entropy-coded data up to the next real marker.
            while True:
                index = data.find(b"\xff", position)
                if index < 0 or index + 1 >= size:
                    raise PhotoError("Truncated JPEG scan")
                following = data[index + 1]
                if following == 0x00 or 0xD0 <= following <= 0xD7:
                    position = index + 2
                    continue
                position = index
                break


def validate_derivative(data: bytes, kind: str) -> tuple[int, int]:
    """Return (width, height) of a metadata-free derivative JPEG, or raise PhotoError.

    Allowed segments: APP0 (JFIF/JFXX), APP2 ICC_PROFILE, APP14 (Adobe), frame, tables,
    restart interval, scans and EOI with nothing after it. APP1 (EXIF/XMP, where GPS
    lives), APP13 (IPTC), other APPn and comments are rejected.
    """
    max_bytes, max_edge = DERIVATIVE_LIMITS[kind]
    if not data:
        raise PhotoError("Empty image")
    if len(data) > max_bytes:
        raise PhotoError(f"The {kind} image exceeds {max_bytes} bytes")
    if not data.startswith(b"\xff\xd8\xff"):
        raise PhotoError(f"The {kind} image must be a JPEG")
    width = height = None
    scans = 0
    for marker, start, end in _segments(data):
        if marker == 0xD9:
            if end != len(data):
                raise PhotoError(f"The {kind} image has data after its end marker")
            break
        if marker == 0xE0:
            if not data[start:end].startswith((b"JFIF\x00", b"JFXX\x00")):
                raise PhotoError(f"The {kind} image has an unsupported APP0 segment")
        elif marker == 0xE2:
            if not data[start:end].startswith(b"ICC_PROFILE\x00"):
                raise PhotoError(f"The {kind} image contains metadata (APP2)")
        elif marker == 0xEE:
            if not data[start:end].startswith(b"Adobe"):
                raise PhotoError(f"The {kind} image has an unsupported APP14 segment")
        elif 0xE0 <= marker <= 0xEF:
            label = "EXIF/XMP" if marker == 0xE1 else f"APP{marker - 0xE0}"
            raise PhotoError(
                f"The {kind} image contains metadata ({label}); strip it before upload"
            )
        elif marker == 0xFE:
            raise PhotoError(f"The {kind} image contains a comment; strip it before upload")
        elif marker in _SOF:
            if width is not None or end - start < 6:
                raise PhotoError(f"The {kind} image has an invalid frame header")
            height, width = struct.unpack(">HH", data[start + 1 : start + 5])
        elif marker == 0xDA:
            if width is None:
                raise PhotoError(f"The {kind} image has a scan before its frame header")
            scans += 1
        elif marker not in _STRUCTURAL:
            raise PhotoError(f"The {kind} image has an unsupported JPEG segment")
    if not scans or not width or not height:
        raise PhotoError(f"The {kind} image has no image data")
    if max(width, height) > max_edge:
        raise PhotoError(f"The {kind} image long edge must be at most {max_edge} pixels")
    return width, height
