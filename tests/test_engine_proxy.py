"""Proxy choices at the launch boundary. No CLI, browser, proxy or live settings."""
import tests  # noqa: F401
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest import mock

from core import catalog, codexmodel, engines, net
from hosts import codex, streamjson
from tests import test_web


OLD = "http://legacy.invalid:8000"
HUB = "https://common.invalid:443"
OWN = "http://example:p%40ss@private.invalid:8080"


def isolate(test, folder):
    env = mock.patch.dict(os.environ, {"HUB_CONFIG_DIR": folder, "CLAUDE_CONFIG_DIR": folder,
                                      "HUB_CONFIG": os.path.join(folder, "hub.json")})
    env.start()
    test.addCleanup(env.stop)
    for k in list(os.environ):
        if k.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
            del os.environ[k]
    catalog.write_settings(os.environ["HUB_CONFIG"], {})
    catalog.write_settings(os.path.join(folder, "settings.json"), {"env": {"HTTPS_PROXY": OLD, "NO_PROXY": "*"}})
    return Path(folder) / "proxy.json"


class Launch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="proxy test ")
        self.addCleanup(tmp.cleanup)
        self.state = tmp.name
        self.path = isolate(self, self.state)
        own = mock.patch.object(codex.platforms.current, "own_hub", return_value=(None, {}))
        own.start()
        self.addCleanup(own.stop)
        self.claude = streamjson.StreamHost(self.state)
        with mock.patch.object(codex.codex_rules, "prepare_home"):
            self.codex = codex.CodexHost(self.state, codex=["unused"])

    def set_routes(self, **routes):
        catalog.write_settings(str(self.path), routes, private=True)

    def session(self):
        return self.codex._env("sample", None, {})

    def direct(self, env):
        self.assertFalse(any(v for k, v in env.items() if k.lower() in ("http_proxy", "https_proxy", "all_proxy")))
        self.assertEqual(env["no_proxy"], "*")
        self.assertEqual(env["NO_PROXY"], "*")

    def custom(self, env, url):
        self.assertEqual({env[k] for k in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy",
                                           "ALL_PROXY", "all_proxy")}, {url})
        self.assertEqual(env["no_proxy"], env["NO_PROXY"])
        self.assertTrue(set(net.LOCAL).issubset(env["no_proxy"].split(",")))
        self.assertIsNone(net.proxy_from(env, "https", "127.0.0.1"))
        self.assertEqual(net.proxy_from(env, "https", "remote.invalid").geturl(), url)

    def test_codex_direct_overrides_claude_without_changing_claude(self):
        self.assertEqual(self.session()["HTTPS_PROXY"], OLD)
        self.assertIsNone(codexmodel.env(self.state).get("HTTPS_PROXY"))
        self.set_routes(engines={"codex": {"mode": "direct"}})
        self.direct(self.session())
        self.assertEqual(self.claude.launch_env("other")["HTTPS_PROXY"], OLD)
        self.set_routes()
        self.assertEqual(self.session()["HTTPS_PROXY"], OLD)

    def test_global_route_and_independent_overrides_for_service_and_session_calls(self):
        from modules.watch import watch
        os.environ.update(ALL_PROXY=OLD, HTTP_PROXY=OLD)
        self.claude.env.update(HtTpS_PrOxY=OLD, no_proxy="*")
        self.set_routes(hub={"mode": "custom", "url": HUB})
        for env in (self.session(), self.claude.launch_env("a"), watch.model_env(), codexmodel.env(self.state)):
            self.custom(env, HUB)
            self.assertIsNone(env.get("HtTpS_PrOxY"))
        self.set_routes(hub={"mode": "direct"}, engines={"codex": {"mode": "custom", "url": OWN,
                                                                    "no_proxy": "skip.invalid"}})
        for env in (self.session(), codex.codex_env(os.environ), codexmodel.env(self.state)):
            self.custom(env, OWN)
            self.assertIsNone(net.proxy_from(env, "http", "skip.invalid"))
        self.direct(self.claude.launch_env("b"))
        self.direct(watch.model_env())
        self.assertEqual(os.environ["ALL_PROXY"], OLD)
        self.assertIsNone(os.environ.get("HTTPS_PROXY"))

    def test_supervisor_parts_jobs_and_telegram_opt_in(self):
        from core import perms, profiles
        # Import functions only, without changing the test runner's umask or starting the supervisor.
        with mock.patch.object(perms, "private"), mock.patch.object(sys, "path", list(sys.path)):
            part = runpy.run_path(str(Path(__file__).resolve().parents[1] / "bin" / "hub-up"))["part_env"]
        catalog.write_settings(os.environ["HUB_CONFIG"], {"telegram": {"proxy": True}})
        self.assertIsNone(part("web").get("HTTPS_PROXY"))
        self.assertEqual(part("telegram")["HTTPS_PROXY"], OLD)
        os.environ["ALL_PROXY"] = OLD
        self.set_routes(hub={"mode": "direct"}, engines={"claude": {"mode": "custom", "url": OWN}})
        for name in ("telegram", "hubd", "mod:sample", "ext:sample"):
            self.direct(part(name))
        self.custom(part("gateway"), OWN)
        self.direct(profiles.job_env({**part("hubd"), **catalog.user_env()}, self.state, {}))
        self.set_routes(hub={"mode": "custom", "url": HUB})
        self.custom(part("telegram"), HUB)
        self.set_routes()
        self.assertEqual(part("telegram")["HTTPS_PROXY"], OLD)
        self.assertEqual(part("hubd")["ALL_PROXY"], OLD)

    def test_primary_secondary_and_codex_only_use_the_same_route(self):
        from core import daemon
        self.set_routes(hub={"mode": "custom", "url": HUB}, engines={"codex": {"mode": "direct"}})
        with mock.patch.object(daemon, "claude_command", return_value=["unused"]), \
                mock.patch.object(codex.codex_rules, "prepare_home") as prepare, \
                mock.patch.dict(os.environ, {"HUB_HOST": "stream"}):
            for main, allowed in (("claude", ["claude", "codex"]), ("codex", ["codex", "claude"]), ("codex", ["codex"])):
                catalog.write_settings(os.environ["HUB_CONFIG"], {"engines": {"default": main, "allowed": allowed}})
                host = daemon.make_host(self.state)
                if len(allowed) > 1:
                    self.custom(host.stream.launch_env("a"), HUB)
                    host = host.codex
                self.direct(host._env("b", None, {}))
                self.direct(prepare.call_args.kwargs["env"])

    def test_claude_settings_and_tmux_cannot_restore_an_old_proxy(self):
        from hosts.tmux import TmuxHost
        self.set_routes(hub={"mode": "custom", "url": HUB}, engines={"claude": {"mode": "direct"}})
        self.claude.fresh_prompt = False
        cmd = self.claude.command("sample", "session")
        settings = Path(cmd[cmd.index("--settings") + 1])
        overlay = json.loads(settings.read_text(encoding="utf-8"))["env"]
        self.direct({"HTTP_PROXY": OLD, "https_proxy": OLD, "all_proxy": OLD, **overlay})
        self.set_routes(engines={"claude": {"mode": "custom", "url": OWN}})
        host = TmuxHost(self.state, env={"aLL_pRoXy": OLD})
        with mock.patch.object(host, "_tmux") as start, mock.patch.object(host, "alive", return_value=False), \
                mock.patch.object(host, "_launch_file", return_value="unused") as spec:
            host.spawn("sample", "session", cwd=self.state)
        self.assertNotIn(OWN, str(start.call_args))
        env = spec.call_args.args[0]["env"]
        self.custom(env, OWN)
        self.assertIsNone(env.get("aLL_pRoXy"))
        self.set_routes()
        host.launch_settings()
        self.assertNotIn("env", json.loads(settings.read_text(encoding="utf-8")))

    def test_bad_file_and_bad_entries_do_not_break_launch_or_leak_data(self):
        from core import proxy
        for wrong in ("abc", -1, 0, None, 10**80, [], {"mode": "custom", "url": OWN + "?"}):
            self.set_routes(hub={"mode": "direct"}, engines={"codex": wrong})
            self.direct(self.session())
            self.assertNotIn(OWN, json.dumps(proxy.view({}, True)))
        self.path.write_text("[" + OWN, encoding="utf-8")
        self.assertEqual(proxy.view({}, True), {"broken": True})
        self.assertEqual(self.session()["HTTPS_PROXY"], OLD)

    def test_support_log_hides_the_proxy_login_and_password(self):
        from core import supportbundle
        log = Path(self.state) / "setup.log"
        log.write_text("HTTPS_PROXY=" + OWN, encoding="utf-8")
        text = supportbundle._tail(str(log))
        for value in ("example", "p%40ss", "private.invalid"):
            self.assertNotIn(value, text)

    def test_refusals_do_not_carry_credentials_into_a_fact_or_service_error(self):
        from core import codexcli, modelcall
        from modules.setup import job
        error = "Proxy connection refused at " + OWN
        facts = self.claude._line("a", {"type": "result", "is_error": True, "result": error})
        self.assertEqual(facts[-1][0], "turn.result")
        self.codex.procs["b"] = mock.Mock()
        self.codex._line("b", {"method": "error", "params": {"error": {"message": error}}})
        rpc = codexcli.Rpc.__new__(codexcli.Rpc)
        rpc.p, rpc.next, rpc.got = mock.Mock(), 1, {1: {"error": {"message": error}}}
        with self.assertRaises(RuntimeError) as refused:
            rpc.call("model/list", {})
        for text in (str(facts), self.codex.procs["b"].last_text, str(refused.exception),
                     str(codexmodel._failed(codexmodel.Error, error, (0, 0))), str(modelcall.Error("failed", error)),
                     job.tail(error)):
            self.assertIn("refused", text)
            self.assertNotIn("p%40ss", text)
            self.assertNotIn("private.invalid", text)

    def test_expanding_a_server_does_not_restore_the_other_engines_proxy(self):
        os.environ["HTTPS_PROXY"] = HUB
        self.set_routes(engines={"codex": {"mode": "direct"}, "claude": {"mode": "custom", "url": OWN}})
        tools = {"sample": {"kind": "mcp", "server": {"command": "unused", "env": {"HTTPS_PROXY": "$HTTPS_PROXY"}}},
                 "plug": {"kind": "plugin", "path": self.state}}
        server = {"command": "plugin-tool", "env": {"ROUTE": "${HTTPS_PROXY:-none}"}}
        with mock.patch.object(catalog, "_declared", return_value=({}, "plug", {"other": server})):
            for engine, expected in (("claude", OWN), ("codex", "none")):
                flags = catalog.launch_flags(list(tools), {}, tools, "work", self.state, "all", self.state,
                                             "sample", engine=engine)
                path = Path(flags[flags.index("--mcp-config") + 1])
                got = json.loads(path.read_text(encoding="utf-8"))["mcpServers"]
                self.assertEqual(got["plugin:plug:other"]["env"]["ROUTE"], expected)
                self.assertEqual(got["sample"]["env"].get("HTTPS_PROXY", "none"), expected)

    def test_proxy_response_never_echoes_credentials_in_an_exception(self):
        from urllib.parse import urlsplit
        reply = ("HTTP/1.1 407 " + OWN + "\r\n\r\n").encode()
        conn = mock.Mock()
        conn.recv.side_effect = [reply]
        with mock.patch.object(net.socket, "create_connection", return_value=conn), self.assertRaises(OSError) as exc:
            net.connect(urlsplit(OWN), "target.invalid", 443, 5)
        self.assertIn("407", str(exc.exception))
        self.assertNotIn(OWN, str(exc.exception))

    def test_normal_launch_custom_direct_inherit_forgets_the_old_secret(self):
        from core import proxy
        self.claude.fresh_prompt = False
        for mode, expected in (("custom", OWN), ("direct", None), ("inherit", OLD)):
            proxy.save({"rev": proxy.view({}, True)["rev"], "engine": "claude", "mode": mode,
                        **({"url": OWN} if mode == "custom" else {})})
            env = self.claude.launch_env("sample")
            cmd = self.claude.command("sample", "session")
            self.assertNotIn(OWN, str(cmd))
            self.assertEqual(env.get("HTTPS_PROXY"), expected)
            settings = Path(cmd[cmd.index("--settings") + 1])
            overlay = json.loads(settings.read_text(encoding="utf-8")).get("env", {})
            self.assertEqual(overlay.get("HTTPS_PROXY"), {"custom": OWN, "direct": ""}.get(mode))
            if mode != "custom":
                self.assertNotIn(OWN, str(overlay))
                self.assertNotIn(OWN, self.path.read_text(encoding="utf-8"))
                self.assertFalse(any(OWN in value for value in env.values()))

    def test_mcp_proxy_reference_stays_in_env_never_in_argv(self):
        from hosts import codex_set
        bad = {"command": "unused", "args": ["--proxy=${HTTPS_PROXY}"]}
        good = {"command": "unused", "args": ["--help"], "env": {"HTTPS_PROXY": "${HTTPS_PROXY}"}}
        tools = {"sample": {"kind": "mcp", "server": bad}, "plug": {"kind": "plugin", "path": self.state}}
        project = Path(self.state) / ".mcp.json"
        catalog.write_settings(str(project), {"mcpServers": {"project": bad, "other": good}})
        plugin = {"via": bad, "exe": {"command": "${all_proxy:-unused}"}, "keep": good}
        for url, automatic in ((OWN, False), (HUB, False), (OWN, True)):
            if automatic:
                self.set_routes()
                catalog.write_settings(os.path.join(self.state, "settings.json"),
                                       {"env": {"HTTPS_PROXY": url, "all_proxy": url}})
                catalog.write_settings(os.environ["HUB_CONFIG"], {"user_env": ["all_proxy"]})
            else:
                self.set_routes(hub={"mode": "custom", "url": url})
            for engine in ("claude", "codex"):
                with mock.patch.object(catalog, "_declared", return_value=({}, "plug", plugin)), \
                        contextlib.redirect_stderr(io.StringIO()) as log:
                    flags = catalog.launch_flags(list(tools), {}, tools, "work", self.state, "all", self.state,
                                                 "sample", engine=engine)
                self.assertNotIn(OWN, str(flags))
                servers = {}
                for i, flag in enumerate(flags):
                    if flag == "--mcp-config":
                        servers.update(json.loads(Path(flags[i + 1]).read_text(encoding="utf-8"))["mcpServers"])
                if engine == "codex":
                    servers = {}
                    codex_set.collect(flags, [], servers, {k: v for k, v in self.session().items() if k.lower().endswith("_proxy")})
                self.assertIn("other", servers)
                self.assertEqual(servers["plugin:plug:keep"]["env"]["HTTPS_PROXY"], url)
                if url == OWN:
                    self.assertEqual(set(servers), {"other", "plugin:plug:keep"})
                    for field in ("sample", "project", "via", "exe", "args", "command"):
                        self.assertIn(field, log.getvalue())
                    self.assertNotIn("private.invalid", log.getvalue())
                    self.assertNotIn("p%40ss", log.getvalue())
                else:
                    self.assertEqual(len(servers), 6)
                    self.assertEqual(servers["plugin:plug:via"]["args"], ["--proxy=" + HUB])
                    self.assertEqual(log.getvalue(), "")


class Page(test_web.WebTest):
    def setUp(self):
        super().setUp()
        self.path = isolate(self, self.state)
        self.settle()

    def view(self):
        code, data = self.req("GET", "/api/engines")
        self.assertEqual(code, 200)
        self.assert_private(data)
        return json.loads(data)["proxy"]

    def save(self, code=200, **body):
        data = {"do": "proxy", "rev": self.view()["rev"], **body}
        status, out = self.req("POST", "/api/engines", data)
        self.assert_private(out)
        self.assertEqual(status, code)

    def assert_private(self, data):
        for word in ("p%40ss", "private.invalid", "legacy.invalid", "skip.invalid"):
            self.assertNotIn(word.encode(), data)

    def test_sources_scoped_save_two_tabs_and_reset(self):
        extra = engines.Engine("third", "Third")
        with mock.patch.dict(engines.ENGINES, {extra.id: extra}):
            before = self.view()
            self.assertEqual(before["hub"]["mode"], "auto")
            self.assertEqual(before["engines"]["codex"], {"mode": "inherit", "source": "claude"})
            self.save(mode="custom", url=OWN, no_proxy="skip.invalid")
            self.save(409, mode="direct", rev=before["rev"])
            self.save(engine=extra.id, mode="direct")
            self.assertEqual(self.view()["engines"]["codex"]["source"], "hub")
            self.assertEqual(self.view()["engines"]["third"]["mode"], "direct")
            self.assertIn(OWN, self.path.read_text(encoding="utf-8"))
            if os.name != "nt":
                self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.assert_private(self.req("GET", "/api/snapshot")[1])
            self.assert_private(json.dumps(self.spooled()).encode())
            self.assert_private(Path(os.environ["HUB_CONFIG"]).read_bytes())
            self.save(engine=extra.id, mode="inherit")
            self.save(mode="auto")
            self.assert_private(self.path.read_bytes())
            self.assertEqual(self.view()["engines"], before["engines"])

    def test_refusals_never_return_input_or_overwrite_a_route(self):
        self.save(engine="codex", mode="custom", url=OWN)
        before = self.path.read_bytes()
        for bad in ("abc", -1, 0, None, 10**80, [], {}, "http://", "ftp://private.invalid", OWN + "/path",
                    OWN + "?q=1", OLD + "\n", "https://[bad", "http://proxy.invalid:65536"):
            self.save(400, mode="custom", url=bad)
        for bad in ({"mode": "custom"}, {"mode": "auto", "engine": "codex"}, {"mode": "inherit"},
                    {"mode": "direct", "engine": "unknown"}, {"mode": "direct", "engine": []},
                    {"mode": "custom", "url": OWN, "no_proxy": "bad\nname"}):
            self.save(400, **bad)
        self.assertEqual(self.path.read_bytes(), before)

    def test_remote_gate_and_failed_write_never_expose_a_value(self):
        from modules.web import secretsweb
        with mock.patch.object(secretsweb, "via", return_value="cloudflare"):
            self.assertFalse(self.view()["values"])
            self.save(403, mode="custom", url=OWN)
        with mock.patch.object(catalog, "write_settings", side_effect=OSError(OWN)):
            self.save(500, mode="custom", url=OWN)
        self.assertFalse(self.path.exists())


def load_tests(loader, standard, pattern):
    suite = loader.loadTestsFromTestCase(Launch)
    suite.addTests(Page(n) for n in Page.__dict__ if n.startswith("test"))
    return suite
