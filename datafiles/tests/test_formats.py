# pylint: disable=unused-variable


import pytest

from datafiles import formats
from datafiles.utils import dedent


def describe_serialize():
    @pytest.fixture
    def data():
        return {"key": "value", "items": [1, "a", None]}

    def describe_default():
        def it_uses_yaml_when_no_extension(expect, data):
            text = formats.serialize(data, "")
            expect(text).contains("key: value")

    def describe_yaml():
        def it_indents_blocks_by_default(expect, data):
            text = formats.serialize(data, ".yaml")
            expect(text) == dedent("""
            key: value
            items:
              - 1
              - a
              -
            """)

        def it_handles_lists_of_dicts(expect):
            data = [{"one": 1, "two": 2}]
            text = formats.serialize(data, ".yaml")
            expect(text) == dedent("""
            - one: 1
              two: 2
            """)

    def describe_toml():
        def it_writes_empty_lists_as_arrays(expect):
            data = {"key": "value", "items": []}
            text = formats.serialize(data, ".toml")
            expect(text) == dedent("""
            key = "value"
            items = []
            """)


def describe_deserialize():
    @pytest.fixture
    def path(tmp_path):
        path = tmp_path / "sample"
        path.write_text("")
        return path

    def describe_yaml():
        def with_empty_file(expect, path):
            data = formats.deserialize(path, ".yaml")
            expect(data) == {}

    def describe_json():
        def with_empty_file(expect, path):
            path.write_text("{}")
            data = formats.deserialize(path, ".json")
            expect(data) == {}

    def describe_json5():
        def with_empty_file(expect, path):
            path.write_text("{}")
            data = formats.deserialize(path, ".json5")
            expect(data) == {}

    def describe_toml():
        def with_empty_file(expect, path):
            data = formats.deserialize(path, ".toml")
            expect(data) == {}

    def describe_byte_order_mark():
        @pytest.mark.parametrize(
            ("extension", "text"),
            [
                (".yaml", "key: 1"),
                (".json", '{"key": 1}'),
                (".json5", '{"key": 1}'),
                (".toml", "key = 1"),
            ],
        )
        def it_is_ignored(expect, path, extension, text):
            path.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
            data = formats.deserialize(path, extension)
            expect(data) == {"key": 1}

    def with_unknown_extension(expect, path):
        with expect.raises(ValueError):
            formats.deserialize(path, ".xyz")
