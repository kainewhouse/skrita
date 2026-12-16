"""Static checks for the web photo UI (no browser): contract strings and CSP-safe markup."""

from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "src" / "skrita" / "static"


def test_web_photo_ui_follows_the_photo_contract():
    js = (STATIC / "app.js").read_text()
    assert '"activity_photos"' in js
    for fragment in (
        "/order",
        "/cover",
        "/display",
        "/thumbnail",
        "createObjectURL",
        "revokeObjectURL",
    ):
        assert fragment in js
    assert "request === state.detailRequest" in js
    # Display and thumbnail limits match photos.py.
    from skrita.photos import (
        MAX_DISPLAY_BYTES,
        MAX_DISPLAY_EDGE,
        MAX_ORIGINAL_BYTES,
        MAX_THUMBNAIL_BYTES,
    )

    assert f"originalBytes: {MAX_ORIGINAL_BYTES // 1048576} * 1024 * 1024" in js
    assert f"displayBytes: {MAX_DISPLAY_BYTES // 1048576} * 1024 * 1024" in js
    assert f"displayEdge: {MAX_DISPLAY_EDGE}" in js
    assert f"thumbnailBytes: {MAX_THUMBNAIL_BYTES // 1048576} * 1024 * 1024" in js


def test_web_photo_ui_has_no_inline_markup_hazards():
    js = (STATIC / "app.js").read_text()
    html = (STATIC / "index.html").read_text()
    assert "innerHTML" not in js
    assert "style=" not in html
