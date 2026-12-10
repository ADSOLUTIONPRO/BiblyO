# SPDX-License-Identifier: EUPL-1.2
"""Les fichiers statiques gardent leur vrai type, même sans table des types du système (image Debian de production)."""

from __future__ import annotations

import mimetypes

from biblyo.app import register_static_types


def test_static_types_do_not_depend_on_the_system():
    mimetypes.init(files=[])
    # Comme dans l'image Debian (Python sans table du système) : ces deux types y sont inconnus
    for extension in (".webp", ".woff2"):
        mimetypes.types_map.pop(extension, None)
    assert mimetypes.guess_type("badge.webp")[0] is None
    try:
        register_static_types()
        assert mimetypes.guess_type("badge.webp")[0] == "image/webp"
        assert mimetypes.guess_type("police.woff2")[0] == "font/woff2"
    finally:
        mimetypes.init()
        register_static_types()


def test_painted_illustrations_and_fonts_are_served_with_their_type(client):
    for path, expected in (("/static/illustrations/pack/badges/bd.webp", "image/webp"),
                           ("/static/fonts/manrope-latin-wght-normal.woff2", "font/woff2")):  # fmt: skip
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.headers["content-type"] == expected, path
