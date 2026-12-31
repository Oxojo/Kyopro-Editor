from __future__ import annotations

from kyopro_editor.templates import (
    DEFAULT_TEMPLATE,
    ensure_template_file,
    load_template,
    render_template,
    save_template,
)


def test_load_template_falls_back_to_default(tmp_path):
    assert load_template(tmp_path / "template.cpp") == DEFAULT_TEMPLATE


def test_save_and_load_template_roundtrip(tmp_path):
    path = tmp_path / "template.cpp"
    custom = "// custom\r\nint main() {\r\n}\r\n"
    save_template(path, custom)
    assert path.is_file()
    # Written as UTF-8 / LF.
    assert path.read_bytes() == b"// custom\nint main() {\n}\n"
    assert load_template(path) == "// custom\nint main() {\n}\n"


def test_empty_template_is_preserved(tmp_path):
    path = tmp_path / "template.cpp"
    save_template(path, "")
    assert load_template(path) == ""


def test_ensure_template_file_creates_default(tmp_path):
    path = tmp_path / "template.cpp"
    ensure_template_file(path)
    assert path.read_text(encoding="utf-8") == DEFAULT_TEMPLATE


def test_render_template_cursor_behavior():
    text, cursor = render_template(DEFAULT_TEMPLATE)
    assert text == DEFAULT_TEMPLATE
    assert text[cursor - 1] == "\t"
    assert cursor == DEFAULT_TEMPLATE.find("\t\n}") + 1

    marked = "int main() {\n\t$0\n}\n"
    text, cursor = render_template(marked)
    assert text == "int main() {\n\t\n}\n"
    assert cursor == len("int main() {\n\t")

    plain = "// no marker\n"
    text, cursor = render_template(plain)
    assert text == plain
    assert cursor == len(plain)
