"""Defines methods to synchronize model instances to the filesystem."""

from __future__ import annotations

import dataclasses
import inspect
import os
import string
from contextlib import suppress
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Optional

import log
from cached_property import cached_property

from . import config, formats, hooks
from .converters import Converter, map_type
from .types import Missing, Trilean
from .utils import display, get_default_field_value, recursive_update, write


class Mapper:
    def __init__(
        self,
        instance: Any,
        *,
        attrs: Dict,
        pattern: Optional[str],
        manual: bool,
        defaults: bool,
        infer: bool,
        root: Optional[Mapper] = None,
    ) -> None:
        assert manual is not None
        assert defaults is not None
        self._instance = instance
        self._frozen = (
            dataclasses.is_dataclass(self._instance)
            and self._instance.__dataclass_params__.frozen  # type: ignore[union-attr]
        )
        self.attrs = attrs
        self._pattern = pattern
        self._manual = manual
        self.defaults = defaults
        self._infer = infer
        self._last_load = 0.0
        self._last_data: Dict = {}
        self._loaded_lists: Dict[str, tuple[tuple, list]] = {}
        self._root = root

    @property
    def classname(self) -> str:
        return self._instance.__class__.__name__

    @cached_property
    def path(self) -> Optional[Path]:
        if not self._pattern:
            return None

        path = Path(self._pattern.format(self=self._instance)).expanduser()
        if path.is_absolute() or self._pattern.startswith("./"):
            log.debug(f"Detected static path pattern: {path}")
            return path.resolve()

        cls = self._instance.__class__
        try:
            root = Path(inspect.getfile(cls)).parent
        except (TypeError, OSError):
            level = log.DEBUG if "__main__" in str(cls) else log.WARNING
            log.log(level, f"Unable to determine module for {cls}")
            root = Path.cwd()

        log.debug(f"Detected relative path pattern: {path}")
        path = (root / path).resolve()
        return path

    @property
    def relpath(self) -> Path:
        return Path(os.path.relpath(self.path, Path.cwd()))

    @property
    def exists(self) -> bool:
        if self.path:
            return self.path.exists()
        return False

    @property
    def modified(self) -> bool:
        if self.path:
            return self._last_load != self.path.stat().st_mtime
        return True

    @modified.setter
    def modified(self, modified: bool):
        if modified:
            self._last_load = 0.0
        else:
            assert self.path, "Cannot mark a missing file as unmodified"
            self._last_load = self.path.stat().st_mtime

    @property
    def manual(self) -> bool:
        return self._root.manual if self._root else self._manual

    @property
    def infer(self) -> bool:
        return self._root.infer if self._root else self._infer

    @property
    def data(self) -> Dict:
        with hooks.disabled():
            return self._get_data()

    def _get_data(self, include_default_values: Trilean = None) -> Dict:
        log.debug(f"Preserializing object to data: {self._instance!r}")
        if include_default_values is None:
            include_default_values = self.defaults

        if self.infer:
            data = self._instance.__dict__.copy()
        else:
            data = dataclasses.asdict(self._instance)

        for name in list(data.keys()):
            if name not in self.attrs:
                log.debug(f"Removed unmapped attribute: {name}")
                data.pop(name)

        for name, converter in self.attrs.items():
            value = data[name]

            if getattr(converter, "DATACLASS", None):
                log.debug(f"Converting '{name}' dataclass with {converter}")
                default_to_skip = (
                    Missing
                    if include_default_values
                    else get_default_field_value(self._instance, name)
                )
                nested = getattr(self._instance, name, None)
                meta = getattr(nested.__class__, "Meta", None)
                # A 'config.Meta' instance only holds the default options, so it
                # does not override a parent that includes default values.
                explicit = isinstance(meta, type) and hasattr(meta, "datafile_defaults")
                if (
                    dataclasses.is_dataclass(nested)
                    and meta is not None
                    and getattr(meta, "datafile_defaults", False) is False
                    and (explicit or not include_default_values)
                ):
                    default_to_skip = {
                        field.name: get_default_field_value(nested, field.name)
                        for field in dataclasses.fields(nested)
                    }

                data[name] = converter.to_preserialization_data(
                    value,
                    default_to_skip=default_to_skip,
                )

            elif (
                value == get_default_field_value(self._instance, name)
                and not include_default_values
            ):
                log.debug(f"Skipped default value of {value!r} for {name!r} attribute")
                data.pop(name)

            else:
                log.debug(f"Converting '{name}' value with {converter}: {value!r}")
                data[name] = converter.to_preserialization_data(value)

        # Keep item comments for edits and appends only if every loaded
        # object is still in its original position.
        for name, (loaded, source) in self._loaded_lists.items():
            items = getattr(self._instance, name)
            converted = data.get(name)
            if (
                isinstance(items, list)
                and isinstance(converted, list)
                and len(converted) == len(items) >= len(loaded)
                and all(item is original for item, original in zip(items, loaded))
            ):
                for index, old in enumerate(source):
                    if isinstance(old, dict):
                        # YAML aliases can share a mapping between positions.
                        converted[index] = recursive_update(
                            deepcopy(old), converted[index], merge_lists=False
                        )

        data = recursive_update(self._last_data, data, merge_lists=False)
        log.debug(f"Preserialized object data: {data}")
        return data

    @property
    def text(self) -> str:
        return self._get_text()

    @text.setter
    def text(self, value: str):
        write(self.path, value.strip() + "\n", display=True)

    def _get_text(self, **kwargs) -> str:
        data = self._get_data(**kwargs)
        if self.path and self.path.suffix:
            return formats.serialize(data, self.path.suffix)
        return formats.serialize(data)

    def load(self, *, _log=True, _first_load=False) -> None:
        if self._frozen and not _first_load:
            raise dataclasses.FrozenInstanceError(
                "Cannot load frozen dataclass instances more than once."
            )

        if self._root:
            self._root.load(_log=_log, _first_load=_first_load)
            return

        if self.path:
            if _log:
                log.info(f"Loading '{self.classname}' object from '{self.relpath}'")
        else:
            raise RuntimeError("'pattern' must be set to load the model")

        data = formats.deserialize(self.path, self.path.suffix)
        self._last_data = data
        self._loaded_lists.clear()
        display(self.path, data)

        with hooks.disabled():

            for name, value in data.items():
                if name not in self.attrs and self.infer:
                    self.attrs[name] = self._infer_attr(name, value)

            for name, converter in self.attrs.items():
                self._set_value(name, converter, data, _first_load)

            hooks.apply(self._instance, self)

        self.modified = False

    @staticmethod
    def _infer_attr(name, value):
        cls: Any = type(value)
        if issubclass(cls, list):
            with suppress(TypeError):
                cls.__origin__ = list
            if value:
                item_cls = type(value[0])
                for item in value:
                    if not isinstance(item, item_cls):
                        log.warn(f"{name!r} list type cannot be inferred")
                        item_cls = Converter
                        break
            else:
                log.warn(f"{name!r} list type cannot be inferred")
                item_cls = Converter
            log.debug(f"Inferring {name!r} type: {cls} of {item_cls}")
            return map_type(cls, name=name, item_cls=item_cls)  # type: ignore

        if issubclass(cls, dict):
            with suppress(TypeError):
                cls.__origin__ = dict
            log.debug(f"Inferring {name!r} type: {cls}")
            return map_type(cls, name=name, item_cls=Converter)

        log.debug(f"Inferring {name!r} type: {cls}")
        return map_type(cls, name=name)

    def _set_value(self, name, converter, data, first_load):
        instance = self._instance
        log.debug(f"Converting '{name}' data with {converter}")

        file_value = data.get(name, Missing)
        init_value = getattr(instance, name, Missing)
        default_value = get_default_field_value(instance, name)

        if first_load:
            log.debug(
                "Initial load values: file=%r, init=%r, default=%r",
                file_value,
                init_value,
                default_value,
            )

            if init_value != default_value:
                log.debug(f"Keeping non-default '{name}' init value: {init_value!r}")
                return

        if file_value is Missing:
            if default_value is Missing:
                value = converter.to_python_value(None, target_object=init_value)
            else:
                value = converter.to_python_value(
                    default_value, target_object=init_value
                )
        else:
            value = converter.to_python_value(file_value, target_object=init_value)

        if (
            isinstance(file_value, list)
            and isinstance(value, list)
            and len(value) == len(file_value)
            and all(dataclasses.is_dataclass(item) for item in value)
        ):
            self._loaded_lists[name] = tuple(value), file_value

        log.debug(f"Setting '{name}' value: {value!r}")
        object.__setattr__(instance, name, value)

    def save(self, *, include_default_values: Trilean = None, _log=True) -> None:
        if self._root:
            self._root.save(include_default_values=include_default_values, _log=_log)
            return

        if self.path:
            if self.exists and self._frozen:
                raise dataclasses.FrozenInstanceError(
                    f"Cannot save frozen dataclass instances which already exist, "
                    f"delete '{self.path}' before saving."
                )
            if _log:
                log.info(f"Saving '{self.classname}' object to '{self.relpath}'")
        else:
            raise RuntimeError("'pattern' must be set to save the model")

        with hooks.disabled():
            text = self._get_text(include_default_values=include_default_values)

        write(self.path, text, display=True)

        self.modified = False


def _get_pattern_fields(pattern: Optional[str]) -> set[str]:
    if not pattern:
        return set()
    fields = set()
    for _, field_name, _, _ in string.Formatter().parse(pattern):
        if field_name and field_name.startswith("self."):
            attr = field_name.removeprefix("self.").split(".", 1)[0].split("[", 1)[0]
            fields.add(attr)
    return fields


def create_mapper(obj, root=None) -> Mapper:
    try:
        return object.__getattribute__(obj, "datafile")
    except AttributeError:
        log.debug(f"Building 'datafile' for {obj.__class__} object")

    meta = config.load(obj)
    attrs = meta.datafile_attrs
    pattern = meta.datafile_pattern

    if attrs is None and dataclasses.is_dataclass(obj):
        attrs = {}
        pattern_fields = _get_pattern_fields(pattern)
        log.debug(f"Mapping attributes for {obj.__class__} object")
        for field in [field for field in dataclasses.fields(obj) if field.init]:
            if field.name not in pattern_fields:
                attrs[field.name] = map_type(field.type, name=field.name)  # type: ignore

    return Mapper(
        obj,
        attrs=attrs or {},
        pattern=pattern,
        manual=meta.datafile_manual,
        defaults=meta.datafile_defaults,
        infer=meta.datafile_infer,
        root=root,
    )
