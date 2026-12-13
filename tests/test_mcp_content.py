"""Tests for content_to_text (Phase 10: the function YOU write).

An MCP tool reply carries a list of content blocks. AgentGuard passes on
text only; anything else becomes a visible "[<type> omitted]" marker.
"""

from mcp.types import AudioContent, ImageContent, TextContent

from app.mcp_forwarder import content_to_text


def text(value: str) -> TextContent:
    return TextContent(type="text", text=value)


# A 1x1 picture is enough: content_to_text must never look inside it.
IMAGE = ImageContent(type="image", data="iVBORw0KGgo=", mime_type="image/png")


def test_one_text_block() -> None:
    assert content_to_text([text("hello")]) == "hello"


def test_text_blocks_are_joined_with_newlines_in_order() -> None:
    assert content_to_text([text("a"), text("b"), text("c")]) == "a\nb\nc"


def test_empty_list_gives_empty_string() -> None:
    assert content_to_text([]) == ""


def test_image_becomes_a_marker() -> None:
    assert content_to_text([IMAGE]) == "[image omitted]"


def test_markers_keep_their_place_between_text() -> None:
    assert content_to_text([text("a"), IMAGE, text("b")]) == "a\n[image omitted]\nb"


def test_image_data_never_leaks_into_the_text() -> None:
    assert "iVBOR" not in content_to_text([IMAGE])


def test_empty_text_block_is_kept() -> None:
    # An empty block is still a block: "a", "", "b" -> two newlines in a row.
    assert content_to_text([text("a"), text(""), text("b")]) == "a\n\nb"


def test_every_non_text_type_becomes_a_marker() -> None:
    # Not just images: audio, resources and any type MCP adds later.
    # Dropping them silently would hide from the agent that something was removed.
    audio = AudioContent(type="audio", data="AAAA", mime_type="audio/wav")
    assert content_to_text([text("a"), audio]) == "a\n[audio omitted]"
