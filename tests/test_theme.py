"""Giao diện sáng/tối: cửa sổ app lưu lựa chọn vào config.json."""
import json
import re
from pathlib import Path

import pytest

import run
from backend.config import load_config
from backend.schemas import ConfigError

HTML = (Path(run.__file__).parent / "web" / "control.html").read_text(encoding="utf-8")


def themes():
    dark = dict(re.findall(r"(--[\w-]+): (#[0-9a-f]{6})", re.search(r":root \{(.*?)\}", HTML, re.S)[1]))
    light = dict(re.findall(r"(--[\w-]+): (#[0-9a-f]{6})", re.search(r':root\[data-theme="light"\] \{(.*?)\}', HTML, re.S)[1]))
    return {"dark": dark, "light": light}


def test_theme_is_saved_and_loaded(config_file):
    assert load_config(config_file)["theme"] == "dark"
    api = run.DesktopApi(str(config_file))
    api.set_theme("light")
    cfg = load_config(config_file)
    assert cfg["theme"] == "light" and cfg["pin"] == "4321"
    api.set_theme("<script>")
    assert load_config(config_file)["theme"] == "light"


def test_bad_theme_in_config_is_reported(config_file):
    config_file.write_text(json.dumps({"theme": "blue"}), encoding="utf-8")
    with pytest.raises(ConfigError, match="theme"):
        load_config(config_file)


def test_both_themes_define_the_same_colors():
    t = themes()
    assert set(t["dark"]) == set(t["light"])
    assert {k: v["--base"] for k, v in t.items()} == run.WINDOW_COLORS


def contrast(a, b):
    def lum(c):
        v = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in v]
        return .2126 * r + .7152 * g + .0722 * b
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + .05) / (lo + .05)


def test_light_theme_text_is_readable():
    c = themes()["light"]
    for fg in ("--text", "--muted", "--ready", "--live", "--warn"):
        for bg in ("--base", "--panel", "--row"):
            assert contrast(c[fg], c[bg]) >= 4.5, (fg, bg)
    assert contrast(c["--on-ready"], c["--ready"]) >= 4.5
