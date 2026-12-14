import io
import json
import logging

import pytest

from siftline.config import Config
from siftline.logs import configure_logging


@pytest.fixture
def restore_root():
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


def test_json_lines_carry_extra_fields(restore_root):
    buf = io.StringIO()
    configure_logging("json", stream=buf)
    logging.getLogger("siftline.test").info("cycle done", extra={"published": 3, "new": 5})
    rec = json.loads(buf.getvalue().strip())
    assert rec["msg"] == "cycle done"
    assert rec["level"] == "info"
    assert rec["logger"] == "siftline.test"
    assert rec["published"] == 3 and rec["new"] == 5
    assert rec["ts"].endswith("+00:00")


def test_json_includes_exception(restore_root):
    buf = io.StringIO()
    configure_logging("json", stream=buf)
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        logging.getLogger("siftline.test").exception("failed")
    rec = json.loads(buf.getvalue().strip())
    assert "RuntimeError: boom" in rec["exc"]


def test_text_appends_key_values(restore_root):
    buf = io.StringIO()
    configure_logging("text", stream=buf)
    logging.getLogger("siftline.test").info("cycle done", extra={"published": 2})
    line = buf.getvalue().strip()
    assert line.endswith("siftline.test: cycle done published=2")


def test_debug_only_when_verbose(restore_root):
    buf = io.StringIO()
    configure_logging("text", verbose=False, stream=buf)
    logging.getLogger("siftline.test").debug("hidden")
    assert buf.getvalue() == ""


def test_unknown_format_rejected():
    with pytest.raises(ValueError):
        configure_logging("xml")


def test_log_format_from_env():
    assert Config.from_env({}).log_format == "text"
    assert Config.from_env({"SIFTLINE_LOG_FORMAT": "JSON"}).log_format == "json"
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_LOG_FORMAT": "xml"})
