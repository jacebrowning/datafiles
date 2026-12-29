import dataclasses
import types
from enum import Enum
from inspect import isclass
from typing import Any, Dict, Mapping, Optional, Union

import log
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.scalarfloat import ScalarFloat
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from ..utils import cached, subclasses
from ._bases import Converter
from .builtins import Boolean, Float, Integer, String
from .containers import Dataclass, Dictionary, List, Set
from .enumerations import Enumeration
from .extensions import *  # pylint: disable=unused-wildcard-import

_REGISTRY: Dict[Union[type, str], type] = {}


def register(cls: Union[type, str], converter: type):
    """Associate the given type signature with a converter class."""
    _REGISTRY[cls] = converter
    if not isinstance(cls, str):
        _REGISTRY[cls.__name__] = converter


register(Integer.TYPE, Integer)
register(Float.TYPE, Float)
register(ScalarFloat, Float)
register(Boolean.TYPE, Boolean)
register(String.TYPE, String)
register(DoubleQuotedScalarString, String)
register(CommentedMap, Dictionary)
register(list, List)
register(dict, Dictionary)


def _convert_union(args: tuple[type, ...]) -> type | None:
    """Return converter for currently supported unions."""
    if len(args) != 2:
        return None
    none_type = type(None)
    if args[0] is none_type or args[1] is none_type:
        value_type = args[1] if args[0] is none_type else args[0]
        return map_type(value_type).as_optional()
    if str in args:
        return map_type(str)
    if args in {(int, float), (float, int)}:
        return Number
    return None


@cached
def map_type(cls, *, name: str = "", item_cls: Optional[type] = None):
    """Infer the converter type from a dataclass, type, or annotation."""
    if name:
        log.debug(f"Mapping {name!r} of {cls!r} to converter")
    else:
        log.debug(f"Mapping {cls!r} to converter")

    if cls in _REGISTRY:
        converter: Any = _REGISTRY[cls]
        log.debug(f"Mapped {cls!r} to existing converter: {converter}")
        return converter

    if dataclasses.is_dataclass(cls):
        converters = {}
        for field in [field for field in dataclasses.fields(cls) if field.init]:
            converters[field.name] = map_type(field.type, name=field.name)  # type: ignore
        converter = Dataclass.of_mappings(cls, converters)
        log.debug(f"Mapped {cls!r} to new converter: {converter}")
        return converter

    if hasattr(types, "UnionType") and isinstance(cls, types.UnionType):  # type: ignore
        args = tuple(getattr(cls, "__args__", ()))
        converter = _convert_union(args)
        if converter is None:
            raise TypeError(f"Unsupported union type: {cls}")
        return converter

    if hasattr(cls, "__origin__"):
        converter = None

        if cls.__origin__ == list:
            try:
                converter = map_type(item_cls or cls.__args__[0])
            except TypeError as e:  # Python 3.8 behavior
                assert "~T" in str(e), f"Unhandled error: {e}"
                raise TypeError("Type is required with 'List' annotation") from None
            except AttributeError as e:  # Python 3.9 behavior
                assert "__args__" in str(e), f"Unhandled error: {e}"
                raise TypeError("Type is required with 'List' annotation") from None
            converter = List.of_type(converter)

        elif cls.__origin__ == set:
            try:
                converter = map_type(item_cls or cls.__args__[0])
            except TypeError as e:  # Python 3.8 behavior
                assert "~T" in str(e), f"Unhandled error: {e}"
                raise TypeError("Type is required with 'Set' annotation") from None
            except AttributeError as e:  # Python 3.9 behavior
                assert "__args__" in str(e), f"Unhandled error: {e}"
                raise TypeError("Type is required with 'Set' annotation") from None
            converter = Set.of_type(converter)

        elif isclass(cls.__origin__) and issubclass(cls.__origin__, Mapping):
            if item_cls:
                key = map_type(str)
                value = map_type(item_cls)
            else:
                log.warn("Schema enforcement not possible with 'Dict' annotation")
                try:
                    key = map_type(cls.__args__[0])
                    value = map_type(cls.__args__[1])
                except TypeError as e:  # Python 3.8 behavior
                    assert "~" in str(e), f"Unhandled error: {e}"
                    raise TypeError(
                        "Types are required with 'Dict' annotation"
                    ) from None
                except AttributeError as e:  # Python 3.9 behavior
                    assert "__args__" in str(e), f"Unhandled error: {e}"
                    raise TypeError(
                        "Types are required with 'Dict' annotation"
                    ) from None

            converter = Dictionary.of_mapping(key, value)

        elif cls.__origin__ == Union:
            args = tuple(cls.__args__)
            if len(args) == 2:
                converter = _convert_union(args)
            else:
                if str in cls.__args__:
                    converter = map_type(str)
                    if type(None) in cls.__args__:
                        converter = converter.as_optional()
            if converter is None:
                raise TypeError(f"Unsupported union type: {cls}")

        elif issubclass(cls.__origin__, Converter):
            subtypes = [map_type(t) for t in cls.__args__]
            converter = cls.__origin__.as_generic(subtypes)

        if converter:
            log.debug(f"Mapped {cls!r} to new converter: {converter}")
            return converter

        raise TypeError(f"Unsupported container type: {cls.__origin__}")

    if isinstance(cls, str):
        log.debug(f"Searching for class matching {cls!r} annotation")
        for cls2 in subclasses(Converter):
            if cls2.__name__ == cls:
                register(cls, cls2)
                log.debug(f"Registered {cls2} as new converter")
                return cls2

    if not isclass(cls):
        raise TypeError(f"Annotation is not a type: {cls!r}")

    if issubclass(cls, Converter):
        log.debug(f"Mapped {cls!r} to existing converter (itself)")
        return cls

    if issubclass(cls, Enum):
        return Enumeration.of_type(cls)

    if issubclass(cls, dict):
        log.warn("Schema enforcement not possible with 'TypedDict' annotation")
        key = map_type(str)
        value = Any
        return Dictionary.of_mapping(key, value)

    raise TypeError(f"Could not map type: {cls}")
