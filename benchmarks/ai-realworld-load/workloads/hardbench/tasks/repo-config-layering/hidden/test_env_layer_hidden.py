import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

from cfgkit import ConfigError, load
from cfgkit import cli, schema


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def file(self, tree):
        path = os.path.join(self.tmp.name, "app.json")
        with open(path, "w") as f:
            json.dump(tree, f)
        return path


class Precedence(Base):
    def test_four_layers(self):
        path = self.file({"db": {"port": 6000, "host": "db.file"}, "log": {"level": "warning"}})
        env = {"APP_DB__PORT": "7000", "APP_LOG__LEVEL": "ERROR"}
        cfg = load(path, ["log.level=debug"], environ=env)
        self.assertEqual(cfg.get("db.port"), 7000)
        self.assertEqual(cfg.source("db.port"), "env:APP_DB__PORT")
        self.assertEqual(cfg.get("db.host"), "db.file")
        self.assertEqual(cfg.source("db.host"), f"file:{path}")
        self.assertEqual(cfg.get("log.level"), "debug")
        self.assertEqual(cfg.source("log.level"), "cli")
        self.assertEqual(cfg.source("db.user"), "default")

    def test_env_beats_file_for_every_type(self):
        path = self.file({"db": {"timeout_s": 1.5, "pool": {"max": 4}}, "features": {"beta_search": True,
                                                                                    "regions": ["us"]}})
        env = {"APP_DB__TIMEOUT_S": "2.25", "APP_DB__POOL__MAX": "9", "APP_FEATURES__BETA_SEARCH": "off",
               "APP_FEATURES__REGIONS": " eu , ap ,"}
        cfg = load(path, environ=env)
        self.assertEqual((cfg.get("db.timeout_s"), cfg.get("db.pool.max")), (2.25, 9))
        self.assertIs(cfg.get("features.beta_search"), False)
        self.assertEqual(cfg.get("features.regions"), ["eu", "ap"])
        self.assertEqual(load(path, environ={"APP_FEATURES__REGIONS": ""}).get("features.regions"), [])

    def test_validation_runs_on_final_values(self):
        self.assertEqual(load(environ={"APP_DB__POOL__MIN": "8"}).get("db.pool.min"), 8)
        with self.assertRaises(ConfigError):
            load(environ={"APP_DB__POOL__MIN": "12"})
        cfg = load(None, ["db.pool.max=20"], environ={"APP_DB__POOL__MIN": "12"})
        self.assertEqual((cfg.get("db.pool.min"), cfg.get("db.pool.max")), (12, 20))
        path = self.file({"db": {"pool": {"max": 3}}})
        self.assertEqual(load(path, environ={"APP_DB__POOL__MAX": "30", "APP_DB__POOL__MIN": "25"}).get("db.pool.max"), 30)


class Naming(Base):
    def test_unknown_and_foreign_names_are_ignored(self):
        env = {"APP_DB": "x", "APP_LOG_LEVEL": "debug", "APP_NOPE__X": "1", "HOME": "/root", "DB__PORT": "1",
               "APP_DB___PORT": "1", "APP_": "1"}
        cfg = load(environ=env)
        self.assertEqual(cfg.get("log.level"), "info")
        self.assertEqual(cfg.source("db.port"), "default")
        with self.assertRaises(ConfigError):
            load(None, ["nope.x=1"], environ={})

    def test_prefix_is_case_sensitive_rest_is_not(self):
        self.assertEqual(load(environ={"app_DB__PORT": "1"}).get("db.port"), 5432)
        cfg = load(environ={"APP_db__Port": "1234"})
        self.assertEqual((cfg.get("db.port"), cfg.source("db.port")), (1234, "env:APP_db__Port"))

    def test_custom_prefix_and_disabled_layer(self):
        env = {"INV_DB__PORT": "7001", "APP_DB__PORT": "7002"}
        self.assertEqual(load(environ=env, env_prefix="INV_").get("db.port"), 7001)
        self.assertEqual(load(environ=env).get("db.port"), 7002)
        self.assertEqual(load(environ=env, use_env=False).get("db.port"), 5432)
        self.assertEqual(load(environ={"LOG__MAX_SIZE_MB": "7"}, env_prefix="").get("log.max_size_mb"), 7)

    def test_collision_names_both(self):
        with self.assertRaises(ConfigError) as cm:
            load(environ={"APP_DB__PORT": "1", "APP_db__port": "2"})
        self.assertIn("APP_DB__PORT", str(cm.exception))
        self.assertIn("APP_db__port", str(cm.exception))

    def test_env_var_helper(self):
        self.assertEqual(schema.env_var("db.pool.max"), "APP_DB__POOL__MAX")
        self.assertEqual(schema.env_var("log.max_size_mb", "X_"), "X_LOG__MAX_SIZE_MB")
        with self.assertRaises(ConfigError):
            schema.env_var("db")


class Errors(Base):
    def test_bad_values_name_the_variable(self):
        for name, raw in (("APP_DB__PORT", "54x"), ("APP_DB__PORT", ""), ("APP_APP__DEBUG", "maybe"),
                          ("APP_LOG__LEVEL", "loud"), ("APP_DB__TIMEOUT_S", "fast")):
            with self.subTest(name=name, raw=raw):
                with self.assertRaises(ConfigError) as cm:
                    load(environ={name: raw})
                self.assertIn(name, str(cm.exception))

    def test_default_environ_is_read_at_call_time(self):
        with patch.dict(os.environ, {"APP_DB__HOST": "from-os"}):
            self.assertEqual(load().get("db.host"), "from-os")
        with patch.dict(os.environ, {"APP_DB__HOST": "again"}):
            self.assertEqual(load().get("db.host"), "again")

    def test_environ_is_not_modified(self):
        env = {"APP_DB__PORT": "1", "APP_X": "y"}
        load(environ=env)
        self.assertEqual(env, {"APP_DB__PORT": "1", "APP_X": "y"})


class Cli(Base):
    def run_cli(self, argv, env):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stderr(err):
            code = cli.main(argv, out=out, environ=env)
        return code, out.getvalue(), err.getvalue()

    def test_explain_and_dump(self):
        env = {"APP_DB__PORT": "6000", "APP_DB__PASSWORD": "hunter2", "INV_DB__PORT": "6001"}
        code, out, _ = self.run_cli(["--explain", "db.port"], env)
        self.assertEqual((code, out), (0, "db.port = 6000 (env:APP_DB__PORT) [env: APP_DB__PORT]\n"))
        code, out, _ = self.run_cli(["--env-prefix", "INV_", "--explain", "db.port"], env)
        self.assertEqual(out, "db.port = 6001 (env:INV_DB__PORT) [env: INV_DB__PORT]\n")
        code, out, _ = self.run_cli(["--no-env", "--explain", "db.pool.max"], env)
        self.assertEqual(out, "db.pool.max = 10 (default) [env: APP_DB__POOL__MAX]\n")
        code, out, _ = self.run_cli(["--set", "db.port=1", "--explain", "db.port"], env)
        self.assertEqual(out, "db.port = 1 (cli) [env: APP_DB__PORT]\n")
        code, out, _ = self.run_cli([], env)
        dump = json.loads(out)
        self.assertEqual(dump["db.password"], {"value": "***", "source": "env:APP_DB__PASSWORD"})
        self.assertNotIn("hunter2", out)

    def test_bad_env_is_a_config_error(self):
        code, out, err = self.run_cli([], {"APP_DB__PORT": "nope"})
        self.assertEqual(code, 2)
        self.assertTrue(err.startswith("config error: "))
        self.assertIn("APP_DB__PORT", err)
