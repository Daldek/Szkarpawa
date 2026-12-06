"""Tests for the JSON serialization of the result dataclasses of a tool."""

import dataclasses
import json
import subprocess
import sys
import textwrap
from enum import Enum
from pathlib import Path, PurePosixPath

import numpy as np
import pytest

from nogat_core._serialization import JsonResultMixin, to_jsonable


class Color(Enum):
    RED = "red"


class IntColor(int, Enum):
    ONE = 1


@dataclasses.dataclass
class _Inner:
    x: float
    tag: Color


@dataclasses.dataclass
class _Outer(JsonResultMixin):
    b: int
    a: np.ndarray
    inner: _Inner
    mapping: dict


class TestToJsonable:
    """Edge cases of the recursive converter."""

    def test_nan_and_inf_become_none(self):
        assert to_jsonable(float("nan")) is None
        assert to_jsonable(float("inf")) is None
        assert to_jsonable(-np.inf) is None
        assert to_jsonable(np.float32("nan")) is None

    def test_array_non_finite_values_become_none(self):
        arr = np.array([1.0, np.nan, np.inf, -np.inf, 2.5])
        assert to_jsonable(arr) == [1.0, None, None, None, 2.5]

    def test_nested_2d_array(self):
        arr = np.array([[1.0, np.nan], [3.0, 4.0]])
        assert to_jsonable(arr) == [[1.0, None], [3.0, 4.0]]

    def test_integer_and_bool_arrays_keep_type(self):
        ints = to_jsonable(np.array([1, 2, 3]))
        assert ints == [1, 2, 3]
        assert all(type(v) is int for v in ints)
        assert to_jsonable(np.array([True, False])) == [True, False]

    def test_numpy_scalars_become_python_scalars(self):
        assert type(to_jsonable(np.int64(5))) is int
        assert type(to_jsonable(np.float64(1.5))) is float
        assert type(to_jsonable(np.float32(0.5))) is float
        assert to_jsonable(np.bool_(True)) is True

    def test_python_scalars_unchanged(self):
        assert to_jsonable(None) is None
        assert to_jsonable(True) is True
        assert to_jsonable(3) == 3
        assert to_jsonable("zażółć") == "zażółć"

    def test_enum_becomes_value(self):
        assert to_jsonable(Color.RED) == "red"
        assert to_jsonable(IntColor.ONE) == 1
        assert type(to_jsonable(IntColor.ONE)) is int

    def test_tuple_becomes_list(self):
        assert to_jsonable((1, (2.0, np.nan))) == [1, [2.0, None]]

    def test_dict_keys_become_strings(self):
        data = {1: "a", np.int64(2): "b", "k": "c", Color.RED: "d", 1.5: "e"}
        assert to_jsonable(data) == {
            "1": "a",
            "2": "b",
            "k": "c",
            "red": "d",
            "1.5": "e",
        }

    def test_dict_with_unsupported_key_raises(self):
        with pytest.raises(TypeError):
            to_jsonable({(1, 2): "x"})

    def test_paths_become_posix_strings(self):
        assert to_jsonable(PurePosixPath("/a/b.json")) == "/a/b.json"
        assert to_jsonable(Path("dir") / "f.csv") == "dir/f.csv"

    def test_dataclass_fields_in_declaration_order(self):
        obj = _Outer(
            b=1, a=np.array([0.5, np.nan]), inner=_Inner(2.0, Color.RED), mapping={3: 4}
        )
        data = to_jsonable(obj)
        assert list(data) == ["b", "a", "inner", "mapping"]
        assert data == {
            "b": 1,
            "a": [0.5, None],
            "inner": {"x": 2.0, "tag": "red"},
            "mapping": {"3": 4},
        }

    @pytest.mark.parametrize(
        "value",
        [object(), {1, 2}, b"bytes", 1 + 2j, np.datetime64("2020-01-01"), _Inner],
    )
    def test_unknown_types_raise_type_error(self, value):
        with pytest.raises(TypeError):
            to_jsonable(value)

    def test_unknown_nested_type_raises(self):
        with pytest.raises(TypeError):
            to_jsonable({"ok": [1, 2, {"bad": object()}]})

    def test_plain_values_are_converted_without_importing_numpy(self):
        """A catalog document is built without NumPy (MCP ``tools/list`` stays light);
        a NumPy value can only exist once something else has imported NumPy."""
        code = textwrap.dedent(
            """
            import sys
            from enum import Enum
            from pathlib import PurePosixPath
            from nogat_core._serialization import to_jsonable

            class Kind(Enum):
                A = "a"

            data = {1: (1.5, float("nan")), "p": PurePosixPath("/x"), "k": Kind.A}
            assert to_jsonable(data) == {"1": [1.5, None], "p": "/x", "k": "a"}
            assert "numpy" not in sys.modules
            """
        )
        done = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, check=False
        )
        assert done.returncode == 0, done.stderr


class TestJsonResultMixin:
    """Behaviour of the mixin methods."""

    def _obj(self) -> _Outer:
        return _Outer(
            b=1, a=np.array([1.0, np.inf]), inner=_Inner(0.0, Color.RED), mapping={}
        )

    def test_to_dict_matches_to_jsonable(self):
        obj = self._obj()
        assert obj.to_dict() == to_jsonable(obj)

    def test_to_json_roundtrip_with_null(self):
        obj = self._obj()
        assert json.loads(obj.to_json())["a"] == [1.0, None]
        assert "NaN" not in obj.to_json()
        assert "Infinity" not in obj.to_json()

    def test_to_json_indent(self):
        text = self._obj().to_json(indent=2)
        assert text.startswith('{\n  "b": 1')

    def test_to_json_does_not_escape_unicode(self):
        obj = _Outer(
            b=1,
            a=np.array([]),
            inner=_Inner(1.0, Color.RED),
            mapping={"zażółć": 1},
        )
        assert "zażółć" in obj.to_json()

    def test_unsupported_field_raises(self):
        obj = _Outer(b=1, a=np.array([]), inner=_Inner(1.0, Color.RED), mapping={})
        obj.mapping = {"x": object()}
        with pytest.raises(TypeError):
            obj.to_json()
