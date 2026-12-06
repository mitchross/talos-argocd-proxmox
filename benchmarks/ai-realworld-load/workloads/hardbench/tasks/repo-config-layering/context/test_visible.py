import io
import json
import os
import tempfile
import unittest

from cfgkit import ConfigError, cli, load


class Visible(unittest.TestCase):
    def test_file_then_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "app.json")
            with open(path, "w") as f:
                json.dump({"db": {"port": 6000}}, f)
            cfg = load(path, ["db.host=cli-host"], environ={})
            self.assertEqual((cfg.get("db.port"), cfg.source("db.port")), (6000, f"file:{path}"))
            self.assertEqual((cfg.get("db.host"), cfg.source("db.host")), ("cli-host", "cli"))

    def test_unknown_file_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "app.json")
            with open(path, "w") as f:
                json.dump({"db": {"colour": "red"}}, f)
            with self.assertRaises(ConfigError):
                load(path, environ={})

    def test_env_sets_a_key(self):
        cfg = load(environ={"APP_DB__HOST": "db.internal"})
        self.assertEqual((cfg.get("db.host"), cfg.source("db.host")), ("db.internal", "env:APP_DB__HOST"))

    def test_cli_dump(self):
        out = io.StringIO()
        self.assertEqual(cli.main(["--set", "app.debug=yes"], out=out, environ={}), 0)
        self.assertEqual(json.loads(out.getvalue())["app.debug"], {"value": True, "source": "cli"})
