from __future__ import annotations

from pathlib import Path

import pytest

from src.gameart import (
    InvalidFilePathError,
    build_attribution,
    build_fts_query,
    classify_modality,
    expand_type_filters,
    guess_media_type,
    resolve_cached_file,
    validate_file_name,
)


def test_build_fts_query_handles_hyphens_and_punctuation() -> None:
    assert build_fts_query("dog-like creature") == '"dog"* OR "creature"*'
    assert build_fts_query('NOT -foo "bar" (baz):*') == '"not"* OR "foo"* OR "bar"* OR "baz"*'
    assert build_fts_query("   ") is None
    assert build_fts_query("---") is None
    # Stopword-only queries still fall back to tokens instead of returning None
    assert build_fts_query("like the") == '"like"* OR "the"*'


def test_classify_modality_and_expand_type_filters() -> None:
    assert classify_modality("2D Art") == "image"
    assert classify_modality("Concept Art") == "image"
    assert classify_modality("Texture") == "image"
    assert classify_modality("Sound Effect") == "sfx"
    assert classify_modality("Music") == "audio"
    assert classify_modality("3D Art") == "3d"
    assert classify_modality("Document") == "document"
    assert classify_modality("Other Stuff") == "other"

    assert expand_type_filters("image") == ["2d art", "concept art", "texture"]
    assert expand_type_filters("sfx,music") == ["sound effect", "music"]
    assert expand_type_filters("audio") == ["music", "sound effect"]
    assert expand_type_filters("2D Art, Texture") == ["2d art", "texture"]


def test_attribution_formatting_across_licenses() -> None:
    cc0 = build_attribution(
        "Dog Bark",
        "Bob Foley",
        ["CC0"],
        "https://opengameart.org/content/dog-bark",
    )
    assert cc0["required"] is False
    assert "CC0 / Public Domain" in cc0["creditLine"]
    assert "Bob Foley" in cc0["creditLine"]
    assert "https://opengameart.org/content/dog-bark" in cc0["creditLine"]

    cc_by = build_attribution(
        "Hound Sprite",
        "Alice Artist",
        ["CC-BY 4.0"],
        "https://opengameart.org/content/hound",
    )
    assert cc_by["required"] is True
    assert "CC-BY 4.0" in cc_by["creditLine"]
    assert "Attribution required" in cc_by["notice"]

    oga_by = build_attribution(
        "Theme",
        "Clara",
        ["OGA-BY 3.0"],
        "https://opengameart.org/content/theme",
    )
    assert oga_by["required"] is True
    assert "OGA-BY 3.0" in oga_by["creditLine"]

    gpl = build_attribution(
        "Cobble",
        "",
        ["GPL 3.0"],
        "https://opengameart.org/content/cobble",
    )
    assert gpl["required"] is True
    assert gpl["author"] == "Unknown author"
    assert "Unknown author" in gpl["creditLine"]
    assert "copyleft" in gpl["notice"].lower()


def test_validate_file_name_rejects_traversal() -> None:
    assert validate_file_name("sprite.png") == "sprite.png"
    assert validate_file_name("nested/sprite.png") == "nested/sprite.png"

    bad_names = [
        "",
        "   ",
        "../secret.txt",
        "a/../../secret.txt",
        "..%2Fsecret.txt",
        "/etc/passwd",
        "foo\\bar.png",
        "foo\x00.png",
        "./sprite.png",
        "C:/Windows/win.ini",
    ]
    for bad in bad_names:
        with pytest.raises(InvalidFilePathError):
            validate_file_name(bad)


def test_resolve_cached_file_rejects_symlink_escape(tmp_path: Path) -> None:
    cache_dir = tmp_path / "hf_cache"
    asset_dir = cache_dir / "assets" / "9"
    asset_dir.mkdir(parents=True)
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")

    escape_link = asset_dir / "escape.png"
    escape_link.symlink_to(outside)

    with pytest.raises(InvalidFilePathError):
        resolve_cached_file(cache_dir, 9, "escape.png", allowed_names={"escape.png"})


def test_guess_media_type_audio_and_images() -> None:
    assert guess_media_type("bark.ogg") == "audio/ogg"
    assert guess_media_type("growl.wav") == "audio/wav"
    assert guess_media_type("theme.mp3") == "audio/mpeg"
    assert guess_media_type("sheet.png") == "image/png"
    assert guess_media_type("preview.webp") == "image/webp"
    assert guess_media_type("vector.svg") == "image/svg+xml"
