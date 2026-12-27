"""Tests for the shared settings (DEV-18.1): precedence, lenient values, the file,
``data_dir`` and ``state_dir`` (DEV-18.2), the credentials (DEV-18.4), the GUI
addresses of the app menu (DEV-15.4), the request limit of a public server (DEV-15.9)
and its operator (DEV-15.7), for the toy tool (``TOY_*``, ``[toy]``)."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import platformdirs
import pytest

from szkarpawa import InvalidParameterError, SzkarpawaError
from szkarpawa._settings import (
    DEFAULTS,
    KEYS,
    api_key,
    config_path,
    credential,
    credential_source,
    credentials,
    gui_addresses,
    load_file,
    operator_table,
    resolve_setting,
    server_credentials,
    settings_file_problem,
)


def _key(path: Path, text: str) -> Path:
    """Write a key file that only its owner reads."""
    path.write_text(text, encoding="utf-8")
    path.chmod(0o600)
    return path


def _toml(tmp_path, text: str):
    path = tmp_path / "nogat.toml"
    path.write_text(text, encoding="utf-8")
    return path


class TestPrecedence:
    """option > TOY_ > NOGAT_ > [toy] > [nogat] > default."""

    FILE = {"toy": {"lang": "en"}, "nogat": {"lang": "pl"}}

    def test_the_defaults_are_polish_warning_the_user_directories_and_300_in_60(
        self,
    ):
        assert DEFAULTS == {
            "lang": "pl",
            "log_level": "warning",
            "port": "",
            "hosts": "",
            "request_limit": "300",
            "request_window": "60",
            "job_limit": "2",
        }
        expected = {
            **DEFAULTS,
            "data_dir": str(platformdirs.user_data_path("nogat")),
            "state_dir": str(platformdirs.user_state_path("nogat")),
        }
        for key in KEYS:
            setting = resolve_setting(key, tool="toy", environ={}, file_data={})
            assert (setting.value, setting.source, setting.name) == (
                expected[key],
                "default",
                None,
            )

    def test_the_option_wins_over_everything(self):
        setting = resolve_setting(
            "lang",
            tool="toy",
            explicit="en",
            environ={"TOY_LANG": "pl", "NOGAT_LANG": "pl"},
            file_data=self.FILE,
        )
        assert (setting.value, setting.source, setting.name) == (
            "en",
            "option",
            "--lang",
        )

    def test_the_tool_variable_wins_over_the_shared_one(self):
        setting = resolve_setting(
            "lang",
            tool="toy",
            environ={"TOY_LANG": "en", "NOGAT_LANG": "pl"},
            file_data=self.FILE,
        )
        assert (setting.value, setting.source, setting.name) == (
            "en",
            "env",
            "TOY_LANG",
        )

    def test_the_variable_of_another_tool_is_not_read(self):
        setting = resolve_setting(
            "lang", tool="toy", environ={"OTHER_LANG": "en"}, file_data={}
        )
        assert setting.source == "default"

    def test_the_shared_variable_wins_over_the_file(self):
        setting = resolve_setting(
            "lang",
            tool="toy",
            environ={"NOGAT_LANG": "en"},
            file_data={"toy": {"lang": "pl"}},
        )
        assert (setting.value, setting.name) == ("en", "NOGAT_LANG")

    def test_the_tool_section_wins_over_the_shared_section(self):
        setting = resolve_setting("lang", tool="toy", environ={}, file_data=self.FILE)
        assert (setting.value, setting.source, setting.name) == (
            "en",
            "file",
            "[toy] lang",
        )

    def test_the_section_of_another_tool_is_not_read(self):
        setting = resolve_setting(
            "lang", tool="toy", environ={}, file_data={"other": {"lang": "en"}}
        )
        assert setting.source == "default"

    def test_the_shared_section_applies_when_the_tool_section_lacks_the_key(self):
        setting = resolve_setting(
            "lang",
            tool="toy",
            environ={},
            file_data={"toy": {"log_level": "info"}, "nogat": {"lang": "en"}},
        )
        assert (setting.value, setting.name) == ("en", "[nogat] lang")

    def test_each_key_is_resolved_on_its_own(self):
        environ = {"TOY_LOG_LEVEL": "debug"}
        assert (
            resolve_setting(
                "log_level", tool="toy", environ=environ, file_data={}
            ).value
            == "debug"
        )
        assert (
            resolve_setting("lang", tool="toy", environ=environ, file_data={}).source
            == "default"
        )

    def test_an_unknown_key_is_refused(self):
        with pytest.raises(KeyError):
            resolve_setting("cache_dir", tool="toy", environ={}, file_data={})

    def test_the_process_environment_is_used_by_default(self, monkeypatch):
        monkeypatch.setenv("TOY_LANG", "en")
        assert resolve_setting("lang", tool="toy", file_data={}).name == "TOY_LANG"


class TestLenientValues:
    """An ambient setting that cannot be used never stops a calculation."""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("en", "en"),
            ("EN", "en"),
            ("  pl  ", "pl"),
            ("en_US.UTF-8", "en"),
            ("pl_PL", "pl"),
            ("en-GB", "en"),
            ("pl@euro", "pl"),
        ],
    )
    def test_locale_values_give_their_language(self, raw, expected):
        setting = resolve_setting(
            "lang", tool="toy", environ={"TOY_LANG": raw}, file_data={}
        )
        assert (setting.value, setting.source) == (expected, "env")

    @pytest.mark.parametrize("raw", ["de", "C", "POSIX", "", "   ", "english"])
    def test_an_unsupported_language_is_ignored(self, raw):
        """The next source applies: here the lower-priority variable."""
        setting = resolve_setting(
            "lang",
            tool="toy",
            environ={"TOY_LANG": raw, "NOGAT_LANG": "en"},
            file_data={},
        )
        assert (setting.value, setting.name) == ("en", "NOGAT_LANG")

    def test_an_unsupported_value_everywhere_gives_the_default(self):
        setting = resolve_setting(
            "lang",
            tool="toy",
            environ={"TOY_LANG": "de"},
            file_data={"toy": {"lang": 5}},
        )
        assert (setting.value, setting.source) == ("pl", "default")

    @pytest.mark.parametrize("raw", ["DEBUG", " Info ", "warning", "error"])
    def test_log_levels_are_case_insensitive(self, raw):
        setting = resolve_setting(
            "log_level", tool="toy", environ={"TOY_LOG_LEVEL": raw}, file_data={}
        )
        assert setting.value == raw.strip().lower()

    @pytest.mark.parametrize("raw", ["verbose", "critical", "10"])
    def test_an_unknown_log_level_is_an_error(self, raw):
        for environ, section, name in (
            ({"TOY_LOG_LEVEL": raw}, {}, "TOY_LOG_LEVEL"),
            ({}, {"nogat": {"log_level": raw}}, "[nogat] log_level"),
        ):
            with pytest.raises(InvalidParameterError) as caught:
                resolve_setting(
                    "log_level", tool="toy", environ=environ, file_data=section
                )
            assert caught.value.details["reason"] == "invalid_level"
            assert caught.value.details["name"] == name

    @pytest.mark.parametrize("raw", [5, True, ["en"], {"a": 1}])
    def test_a_file_value_of_the_wrong_type_is_ignored(self, raw):
        setting = resolve_setting(
            "lang", tool="toy", environ={}, file_data={"toy": {"lang": raw}}
        )
        assert setting.source == "default"

    def test_a_section_that_is_not_a_table_is_ignored(self):
        setting = resolve_setting(
            "lang",
            tool="toy",
            environ={},
            file_data={"toy": "en", "nogat": {"lang": "en"}},
        )
        assert setting.name == "[nogat] lang"


class TestFile:
    """``nogat.toml``: read leniently."""

    def test_the_file_is_read(self, tmp_path, monkeypatch):
        path = _toml(tmp_path, '[toy]\nlang = "en"\n')
        monkeypatch.setenv("NOGAT_CONFIG", str(path))
        setting = resolve_setting("lang", tool="toy")
        assert (setting.value, setting.source) == ("en", "file")

    def test_a_missing_file_is_an_empty_configuration(self, tmp_path):
        assert load_file(tmp_path / "absent.toml") == {}

    def test_a_broken_file_is_ignored(self, tmp_path, monkeypatch):
        path = _toml(tmp_path, "[toy\nlang = ")
        assert load_file(path) == {}
        monkeypatch.setenv("NOGAT_CONFIG", str(path))
        assert resolve_setting("lang", tool="toy").source == "default"

    @pytest.mark.parametrize(
        ("content", "problem"),
        [
            (b"[toy\nlang = ", "it is not valid TOML: "),
            (b'[toy]\nlang = "\xff\xfe"\n', "it is not UTF-8"),
            (b"[toy]\n", None),
            (None, None),
        ],
    )
    def test_why_the_file_is_ignored(self, tmp_path, content, problem):
        path = tmp_path / "nogat.toml"
        if content is not None:
            path.write_bytes(content)
        found = settings_file_problem({"NOGAT_CONFIG": str(path)})
        assert found == problem if problem is None else found.startswith(problem)

    def test_a_directory_instead_of_a_file_is_ignored(self, tmp_path):
        assert load_file(tmp_path) == {}

    def test_a_file_with_non_utf8_bytes_is_ignored(self, tmp_path):
        path = tmp_path / "nogat.toml"
        path.write_bytes(b'[toy]\nlang = "\xff\xfe"\n')
        assert load_file(path) == {}


class TestConfigPath:
    """Where ``nogat.toml`` is looked for."""

    def test_nogat_config_names_the_file(self):
        assert config_path({"NOGAT_CONFIG": "/tmp/x/nogat.toml"}) == Path(
            "/tmp/x/nogat.toml"
        )

    def test_the_home_directory_is_expanded(self, home):
        assert config_path({"NOGAT_CONFIG": "~/n.toml"}) == home / "n.toml"

    @pytest.mark.parametrize("value", ["", "   "])
    def test_a_blank_variable_falls_back_to_the_user_directory(self, value):
        path = config_path({"NOGAT_CONFIG": value})
        assert path.name == "nogat.toml"
        assert path == config_path({})

    def test_the_default_is_in_the_user_configuration_directory(self):
        assert config_path({}) == platformdirs.user_config_path("nogat") / "nogat.toml"

    def test_the_process_environment_is_the_default_source(self, tmp_path):
        """The autouse fixture points ``NOGAT_CONFIG`` at an absent file."""
        assert config_path() == tmp_path / "absent.toml"


@pytest.mark.parametrize(
    ("key", "variable"), [("data_dir", "DATA"), ("state_dir", "STATE")]
)
class TestDirectories:
    """``data_dir`` and ``state_dir``: a path in the platform's notation, its case
    kept, ``~`` expanded.

    Windows writes ``/Dane/Nogat`` as ``\\Dane\\Nogat``.
    """

    def test_the_variables_give_a_path_as_written(self, key, variable):
        for environ in (
            {f"TOY_{variable}_DIR": "/Dane/Nogat", f"NOGAT_{variable}_DIR": "/x"},
            {f"NOGAT_{variable}_DIR": "/Dane/Nogat"},
        ):
            setting = resolve_setting(key, tool="toy", environ=environ, file_data={})
            expected = str(Path("/Dane/Nogat"))
            assert (setting.value, setting.source) == (expected, "env")

    def test_the_home_directory_is_expanded(self, home, key, variable):
        setting = resolve_setting(
            key, tool="toy", environ={f"TOY_{variable}_DIR": " ~/Dane "}, file_data={}
        )
        assert setting.value == str(home / "Dane")

    def test_the_shared_section_of_the_file_gives_it(self, key, variable):
        setting = resolve_setting(
            key, tool="toy", environ={}, file_data={"nogat": {key: "/srv/Nogat"}}
        )
        expected = str(Path("/srv/Nogat"))
        assert (setting.value, setting.name) == (expected, f"[nogat] {key}")


class TestCredentials:
    """A credential from its fixed key file, else from the file a variable names, never
    from a variable that holds it (DEV-13.1, DEV-18.4)."""

    @pytest.mark.parametrize(
        ("name", "file"),
        [
            ("TOY_API_KEY", "toy-api.key"),
            ("TOY_ADMIN_KEY", "toy-admin.key"),
            ("PROVIDER_TOKEN", "toy-provider-token.key"),
            ("CDSAPI_KEY", "toy-cdsapi-key.key"),
        ],
    )
    def test_the_fixed_file_comes_before_the_named_one(
        self, keys, tmp_path, name, file
    ):
        named = _key(tmp_path / "named", "wskazany")
        environ = {**os.environ, f"{name}_FILE": str(named)}
        assert credential("toy", name, environ) == "wskazany"

        _key(keys / file, "staly\n")

        assert credential("toy", name, environ) == "staly"
        assert credentials("toy", [name], environ) == [
            {
                "name": name,
                "state": "present",
                "files": [f"keys/{file}", f"{name}_FILE"],
                "source": f"keys/{file}",
                "hidden": True,
            }
        ]

    def test_without_a_file_there_is_no_key(self):
        assert credential("toy", "TOY_ADMIN_KEY") is None
        assert credentials("toy", ["TOY_ADMIN_KEY"]) == [
            {
                "name": "TOY_ADMIN_KEY",
                "state": "missing",
                "files": ["keys/toy-admin.key", "TOY_ADMIN_KEY_FILE"],
                "source": None,
                "hidden": False,
            }
        ]

    @pytest.mark.parametrize("read", [credential, credential_source])
    def test_a_value_in_the_environment_is_refused_and_not_shown(self, read):
        with pytest.raises(SzkarpawaError) as raised:
            read("toy", "PROVIDER_TOKEN", {"PROVIDER_TOKEN": "sekret"})

        assert raised.value.code == "validation_error"
        assert raised.value.details["reason"] == "credential_in_environment"
        assert "sekret" not in str(raised.value)

    @pytest.mark.parametrize(
        ("content", "code"),
        [(None, "io_error"), ("", "data_error"), ("two values", "data_error")],
    )
    def test_a_file_that_gives_no_key_is_an_error(self, tmp_path, content, code):
        path = tmp_path / "admin.key"
        if content is not None:
            _key(path, content)
        with pytest.raises(SzkarpawaError) as raised:
            credential("toy", "TOY_ADMIN_KEY", {"TOY_ADMIN_KEY_FILE": str(path)})

        assert raised.value.code == code

    def test_the_run_key_of_the_server(self, tmp_path):
        path = _key(tmp_path / "api.key", "z-pliku\n")
        assert server_credentials("toy") == ("TOY_FRONT_KEY", "TOY_API_KEY")
        assert api_key("toy", {"TOY_API_KEY_FILE": str(path)}) == "z-pliku"
        assert api_key("toy", {"NOGAT_API_KEY_FILE": str(path)}) is None

    def test_the_file_of_the_settings_never_gives_a_key(self, tmp_path):
        """DEV-18.4: a credential in nogat.toml is not read."""
        path = _toml(tmp_path, '[toy]\napi_key = "z-pliku"\n[nogat]\napi_key = "x"\n')
        assert api_key("toy", {"NOGAT_CONFIG": str(path)}) is None


class TestServerSettings:
    """``port``, ``hosts`` and ``job_limit`` of the tool's server."""

    def test_the_port_is_the_tools_own(self):
        shared = {"nogat": {"port": 9000}}
        assert (
            resolve_setting(
                "port", tool="toy", environ={"NOGAT_PORT": "9001"}, file_data=shared
            ).source
            == "default"
        )
        own = resolve_setting(
            "port", tool="toy", environ={}, file_data={**shared, "toy": {"port": 9002}}
        )
        assert (own.value, own.name) == ("9002", "[toy] port")

    @pytest.mark.parametrize(
        ("environ", "table"),
        [
            ({"TOY_HOSTS": "a.example,b.example"}, {}),
            ({}, {"toy": {"hosts": ["a.example", "b.example"]}}),
            ({}, {"nogat": {"hosts": "a.example,b.example"}}),
        ],
    )
    def test_hosts_are_a_list_in_the_file_or_a_text(self, environ, table):
        setting = resolve_setting("hosts", tool="toy", environ=environ, file_data=table)
        assert setting.value == "a.example,b.example"

    def test_an_empty_list_of_hosts_is_no_setting(self):
        table = {"toy": {"hosts": []}}
        setting = resolve_setting("hosts", tool="toy", environ={}, file_data=table)
        assert (setting.value, setting.source) == ("", "default")


class TestGuiAddresses:
    """``[nogat] gui``: the deployment's GUIs for Nogat's app menu, no default."""

    def test_the_table_of_the_file(self, tmp_path):
        path = _toml(
            tmp_path,
            '[nogat]\ngui = { toy = "http://127.0.0.1:8070/", other = "/o/" }\n',
        )
        assert gui_addresses({"NOGAT_CONFIG": str(path)}) == {
            "toy": "http://127.0.0.1:8070/",
            "other": "/o/",
        }

    def test_entries_without_a_usable_address_are_left_out(self):
        data = {
            "nogat": {"gui": {"toy": " /t/ ", "blank": "  ", "number": 5, "x": "/x/"}}
        }
        assert gui_addresses({}, file_data=data) == {"toy": "/t/", "x": "/x/"}

    @pytest.mark.parametrize(
        "data",
        [
            {},
            {"nogat": {"lang": "pl"}},
            {"nogat": "gui"},
            {"nogat": {"gui": "http://127.0.0.1:8080/"}},
            {"toy": {"gui": {"other": "http://127.0.0.1:8080/"}}},
        ],
    )
    def test_no_table_in_nogat_is_no_menu(self, data):
        assert gui_addresses({}, file_data=data) is None


class TestRequestLimit:
    """``request_limit`` (1 to 1 000 000) and ``request_window`` (1 to 86 400 s):
    whole numbers, a TOML integer or digits; anything else is ignored (DEV-15.9)."""

    @pytest.mark.parametrize(
        ("key", "environ", "name"),
        [
            ("request_limit", {"TOY_REQUEST_LIMIT": "500"}, "TOY_REQUEST_LIMIT"),
            ("request_limit", {"NOGAT_REQUEST_LIMIT": "500"}, "NOGAT_REQUEST_LIMIT"),
            (
                "request_window",
                {"TOY_REQUEST_WINDOW": "500", "NOGAT_REQUEST_WINDOW": "9"},
                "TOY_REQUEST_WINDOW",
            ),
            (
                "request_window",
                {"NOGAT_REQUEST_WINDOW": " 500 "},
                "NOGAT_REQUEST_WINDOW",
            ),
        ],
    )
    def test_the_variables_give_it(self, key, environ, name):
        setting = resolve_setting(
            key, tool="toy", environ=environ, file_data={"toy": {key: 7}}
        )
        assert (setting.value, setting.source, setting.name) == (
            "500",
            "env",
            name,
        )

    @pytest.mark.parametrize("key", ["request_limit", "request_window"])
    def test_the_tool_section_wins_over_the_shared_one(self, key):
        data = {"toy": {key: 120}, "nogat": {key: 30}}
        setting = resolve_setting(key, tool="toy", environ={}, file_data=data)
        assert (setting.value, setting.name) == ("120", f"[toy] {key}")

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [(120, "120"), ("120", "120"), (" 120 ", "120"), ("0120", "120"), (1, "1")],
    )
    def test_an_integer_or_digits_are_a_count(self, raw, expected):
        setting = resolve_setting(
            "request_limit",
            tool="toy",
            environ={},
            file_data={"nogat": {"request_limit": raw}},
        )
        assert (setting.value, setting.source) == (expected, "file")

    @pytest.mark.parametrize(
        ("key", "largest"),
        [("request_limit", 1_000_000), ("request_window", 86_400)],
    )
    def test_each_has_a_largest_value(self, key, largest):
        def value(raw):
            return resolve_setting(
                key, tool="toy", environ={}, file_data={"nogat": {key: raw}}
            ).value

        assert value(largest) == str(largest)
        assert value(largest + 1) == DEFAULTS[key]
        assert value(str(largest + 1)) == DEFAULTS[key]

    @pytest.mark.parametrize(
        "raw",
        [
            0,
            -5,
            True,
            False,
            1.5,
            60.0,
            "0",
            "-5",
            "+5",
            "1.5",
            "1e3",
            "abc",
            "",
            " ",
            "٣٠",
            None,
            [60],
        ],
    )
    @pytest.mark.parametrize("key", ["request_limit", "request_window"])
    def test_anything_else_is_ignored(self, key, raw):
        """The next source applies: here ``[nogat]``, after the variables."""
        environ = {f"TOY_{key.upper()}": raw} if isinstance(raw, str) else {}
        data = {"toy": {key: raw}, "nogat": {key: 42}}
        setting = resolve_setting(key, tool="toy", environ=environ, file_data=data)
        assert (setting.value, setting.name) == ("42", f"[nogat] {key}")


class TestOperatorTable:
    """``[nogat.operator]``: the operator of a public GUI, only from ``[nogat]``."""

    def test_the_table_of_the_file_as_toml_gives_it(self, tmp_path):
        path = _toml(
            tmp_path,
            '[nogat.operator]\nname = "Jan Kowalski"\nterms_effective = 2026-11-20\n',
        )
        assert operator_table({"NOGAT_CONFIG": str(path)}) == {
            "name": "Jan Kowalski",
            "terms_effective": date(2026, 11, 20),
        }

    def test_the_process_environment_names_the_file(self, tmp_path, monkeypatch):
        path = _toml(tmp_path, '[nogat.operator]\nemail = "a@example.org"\n')
        monkeypatch.setenv("NOGAT_CONFIG", str(path))
        assert operator_table() == {"email": "a@example.org"}

    @pytest.mark.parametrize(
        "data",
        [
            {},
            {"nogat": {"lang": "pl"}},
            {"nogat": "operator"},
            {"nogat": {"operator": "Jan Kowalski"}},
            {"toy": {"operator": {"name": "Jan Kowalski"}}},
        ],
    )
    def test_no_table_in_nogat_is_no_operator(self, data):
        assert operator_table({}, file_data=data) is None

    def test_a_missing_file_is_no_operator(self, tmp_path):
        assert operator_table({"NOGAT_CONFIG": str(tmp_path / "absent.toml")}) is None
