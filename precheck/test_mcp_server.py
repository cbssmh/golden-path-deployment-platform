"""Tests of the MCP tool through the SDK client. No cluster needed."""

import asyncio
import importlib.util
import os
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

# In CI the SDK must be present, so a missing install fails instead of skipping.
HAS_SDK = importlib.util.find_spec("mcp") is not None or bool(os.environ.get("CI"))
if HAS_SDK:
    from mcp import Client, StdioServerParameters

    import mcp_server
    import precheck

OVERLAY = "services/service-a/overlays/dev"


def call(server, *arguments):
    async def run():
        async with Client(server) as client:
            return [await client.call_tool("check_deployment", a)
                    for a in arguments]
    return asyncio.run(run())


def list_tools(server):
    async def run():
        async with Client(server) as client:
            return (await client.list_tools()).tools
    return asyncio.run(run())


@unittest.skipUnless(HAS_SDK, "the MCP SDK is not installed")
class McpServerTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(precheck, "check")
        self.check = patcher.start()
        self.addCleanup(patcher.stop)
        self.check.return_value = {"verdict": "passed"}
        self.now = 0.0
        self.server = mcp_server.build_server("/gitops", clock=lambda: self.now)

    def test_offers_one_read_only_tool_with_one_input(self):
        tools = list_tools(self.server)
        self.assertEqual([t.name for t in tools], ["check_deployment"])
        self.assertEqual(list(tools[0].input_schema["properties"]), ["overlay"])
        self.assertTrue(tools[0].annotations.read_only_hint)

    def test_only_error_verdicts_are_tool_errors(self):
        self.check.side_effect = [
            {"verdict": "passed"}, {"verdict": "rejected"},
            precheck.CheckError("no cluster"), RuntimeError("private detail")]
        results = call(self.server, *[{"overlay": OVERLAY}] * 4)
        self.assertEqual([r.is_error for r in results],
                         [False, False, True, True])
        self.assertEqual(results[2].structured_content["error"], "no cluster")
        self.assertNotIn("private detail", results[3].content[0].text)

    def test_other_paths_never_reach_the_checker(self):
        bad = ["../x", "/etc/passwd", "services/a/overlays/prod",
               "services/../overlays/dev", "https://example.com/x"]
        results = call(self.server, *[{"overlay": path} for path in bad])
        self.assertTrue(all(r.is_error for r in results))
        self.check.assert_not_called()

    def test_extra_arguments_cannot_change_the_target(self):
        call(self.server, {"overlay": OVERLAY, "context": "prod", "gitops": "/"})
        self.check.assert_called_once_with(
            "/gitops", OVERLAY, precheck.DEFAULT_CONTEXT)

    def test_rate_limit(self):
        arguments = [{"overlay": OVERLAY}] * (mcp_server.CALLS_PER_MINUTE + 1)
        results = call(self.server, *arguments)
        self.assertTrue(results[-1].is_error)
        self.assertEqual(self.check.call_count, mcp_server.CALLS_PER_MINUTE)
        self.now = 60.0
        self.assertFalse(call(self.server, arguments[0])[0].is_error)

    def test_one_check_at_a_time(self):
        started, release = threading.Event(), threading.Event()

        def slow(*_):
            started.set()
            release.wait(5)
            return {"verdict": "passed"}

        self.check.side_effect = slow

        async def run():
            async with Client(self.server) as client:
                first = asyncio.create_task(client.call_tool(
                    "check_deployment", {"overlay": OVERLAY}))
                await asyncio.to_thread(started.wait, 5)
                second = asyncio.create_task(client.call_tool(
                    "check_deployment", {"overlay": OVERLAY}))
                await asyncio.sleep(0.2)
                release.set()
                return await first, await second

        first, second = asyncio.run(run())
        self.assertFalse(first.is_error)
        self.assertIn("still running", second.content[0].text)

    def test_starts_over_stdio(self):
        script = str(Path(__file__).with_name("mcp_server.py"))
        parameters = StdioServerParameters(command=sys.executable, args=[script])
        self.assertEqual([t.name for t in list_tools(parameters)],
                         ["check_deployment"])


if __name__ == "__main__":
    unittest.main()
