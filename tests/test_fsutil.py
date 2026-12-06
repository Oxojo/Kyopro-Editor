from __future__ import annotations

from kyopro_editor.fsutil import file_stamp, read_source, write_text_atomic


def test_write_is_utf8_with_lf(tmp_path):
    target = tmp_path / "main.cpp"
    write_text_atomic(target, "int main() {\r\n}\r\n")
    assert target.read_bytes() == b"int main() {\r\n}\r\n"
    # The writer itself never injects CRLF; the caller passes the text through.
    write_text_atomic(target, "a\nb\n")
    assert target.read_bytes() == b"a\nb\n"


def test_read_source_utf8_bom_and_cp932(tmp_path):
    utf8 = tmp_path / "u.cpp"
    utf8.write_bytes("\ufeff// 日本語\nint main(){}\n".encode("utf-8"))
    assert read_source(utf8).startswith("// 日本語")

    sjis = tmp_path / "s.cpp"
    sjis.write_bytes("// 日本語\nint main(){}\n".encode("cp932"))
    assert read_source(sjis).startswith("// 日本語")


def test_file_stamp_changes(tmp_path):
    target = tmp_path / "a.cpp"
    write_text_atomic(target, "a")
    first = file_stamp(target)
    write_text_atomic(target, "ab")
    second = file_stamp(target)
    assert first is not None and second is not None
    assert first != second
    target.unlink()
    assert file_stamp(target) is None
