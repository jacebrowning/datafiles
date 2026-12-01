# pylint: disable=unused-variable

import platform
from dataclasses import dataclass
from pathlib import Path

import pytest

from datafiles.config import Meta
from datafiles.converters import Integer, String
from datafiles.mapper import Mapper, create_mapper


@dataclass
class MyClass:
    foobar: int


class MyField:
    @classmethod
    def to_preserialization_data(cls, python_value):
        return python_value


def describe_mapper():
    @pytest.fixture
    def mapper():
        return Mapper(
            instance=MyClass(foobar=42),
            attrs={},
            pattern=None,
            manual=Meta.datafile_manual,
            defaults=Meta.datafile_defaults,
            infer=Meta.datafile_infer,
        )

    def describe_path():
        def is_none_when_no_pattern(expect, mapper):
            expect(mapper.path).is_(None)

        def is_relative_to_file_by_default(expect, mapper):
            mapper._pattern = "../../tmp/sample.yml"
            root = Path(__file__).parents[2]
            expect(mapper.path) == root / "tmp" / "sample.yml"

        def is_absolute_when_specified(expect, mapper):
            mapper._pattern = "/private/tmp/sample.yml"
            if platform.system() == "Windows":
                path = Path("C:/private/tmp/sample.yml")
            else:
                path = Path("/private/tmp/sample.yml")
            expect(mapper.path) == path

        def is_relative_to_cwd_when_specified(expect, mapper):
            mapper._pattern = "./foobar/sample.yml"
            path = Path.cwd() / "foobar" / "sample.yml"
            expect(mapper.path) == path

        def is_relative_to_home_when_specified(expect, mapper):
            mapper._pattern = "~/foobar/sample.yml"
            path = Path.home() / "foobar" / "sample.yml"
            expect(mapper.path) == path

    def describe_relpath():
        def when_cwd_is_parent(expect, mapper):
            mapper._pattern = "../../tmp/sample.yml"
            expect(mapper.relpath) == Path("tmp", "sample.yml")

        def when_cwd_is_sibling(expect, mapper):
            mapper._pattern = "../../../tmp/sample.yml"
            expect(mapper.relpath) == Path("..", "tmp", "sample.yml")

    def describe_text():
        def is_blank_when_no_attrs(expect, mapper):
            expect(mapper.text) == ""

        def is_yaml_by_default(expect, mapper):
            mapper.attrs = {"foobar": MyField}
            expect(mapper.text) == "foobar: 42\n"

        def with_json_format(expect, mapper):
            mapper._pattern = "_.json"
            mapper.attrs = {"foobar": MyField}
            expect(mapper.text) == '{\n  "foobar": 42\n}'

        def with_toml_format(expect, mapper):
            mapper._pattern = "_.toml"
            mapper.attrs = {"foobar": MyField}
            expect(mapper.text) == "foobar = 42\n"

        def with_no_format(expect, mapper):
            mapper._pattern = "_"
            mapper.attrs = {"foobar": MyField}
            expect(mapper.text) == "foobar: 42\n"

        def with_unknown_format(expect, mapper):
            mapper._pattern = "_.xyz"
            mapper.attrs = {"foobar": MyField}
            with expect.raises(ValueError):
                print(mapper.text)

    def describe_load():
        def it_requires_path(expect, mapper):
            with expect.raises(RuntimeError):
                mapper.load()

    def describe_save():
        def it_requires_path(expect, mapper):
            with expect.raises(RuntimeError):
                mapper.save()


def describe_create_mapper():
    def it_reuses_existing_datafile(mocker, expect):
        obj = mocker.Mock()
        mapper = mocker.Mock()
        obj.datafile = mapper

        new_mapper = create_mapper(obj)

        expect(new_mapper) == obj.datafile

    @pytest.mark.parametrize(
        "pattern",
        [
            "{self.item_id}.yml",
            "{self.item_id:03d}.yml",
            "self.item/{self.item_id}.yml",
        ],
    )
    def it_maps_fields_that_prefix_pattern_placeholders(expect, pattern):
        @dataclass
        class Item:
            item_id: int
            item: str

            class Meta:
                datafile_pattern = pattern

        mapper = create_mapper(Item(item_id=1, item="hello"))

        expect(mapper.attrs) == {"item": String}
        expect(mapper.data) == {"item": "hello"}

    def it_excludes_nested_pattern_placeholder_fields(expect):
        @dataclass
        class Item:
            item_id: int
            item: str

            class Meta:
                datafile_pattern = "{self.item_id.real}.yml"

        mapper = create_mapper(Item(item_id=1, item="hello"))

        expect(mapper.attrs) == {"item": String}
        expect(mapper.data) == {"item": "hello"}

    def it_maps_all_fields_when_pattern_is_none(expect):
        @dataclass
        class Item:
            item_id: int
            item: str

        mapper = create_mapper(Item(item_id=1, item="hello"))

        expect(mapper.attrs) == {"item_id": Integer, "item": String}
