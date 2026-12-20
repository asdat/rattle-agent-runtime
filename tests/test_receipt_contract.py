import json
import unittest
from unittest.mock import AsyncMock

from mcp.types import CallToolResult, TextContent

import gateway
from config_io import load
from team.receipts import confirm, validate


class Contract(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.spec = {"lookup": "lookup", "status": "reserved"}
        self.args = {"key": "fixture-2", "quantity": 1}
        self.route = {"receipt": self.spec, "arguments": self.args, "tool": "reserve"}

    def test_local_gateway_rejects_team_binding(self):
        manifest = load("examples/policy.yaml")
        manifest["routes"]["2"]["receipt"] = self.spec
        with self.assertRaisesRegex(ValueError, "team worker"):
            gateway.setup(None, manifest, [])

    def test_policy(self):
        validate({"2": self.route}, True)
        with self.assertRaises(ValueError):
            validate({"2": self.route}, False)
        with self.assertRaises(ValueError):
            validate({"2": self.route, "3": self.route}, True)
        for override in (
            {"receipt": None},
            {"receipt": {"lookup": "reserve", "status": "ok"}},
            {"receipt": dict(self.spec, status="unknown")},
            {"arguments": {}},
            {"arguments": dict(self.args, status="reserved")},
        ):
            with self.assertRaises(ValueError):
                validate({"2": dict(self.route, **override)}, True)

    async def test_exact_status(self):
        session = AsyncMock()
        record = dict(self.args, status="reserved")

        def result(text):
            session.call_tool.return_value = CallToolResult(
                content=[TextContent(type="text", text=text)]
            )

        result(json.dumps(record))
        self.assertEqual(await confirm(session, self.spec, self.args), record)
        session.call_tool.assert_awaited_once_with("lookup", {"key": "fixture-2"})
        for value in (
            dict(record, quantity=True),
            dict(record, key="other"),
            dict(record, extra=True),
            dict(record, status="pending"),
            {},
        ):
            result(json.dumps(value))
            with self.assertRaises(ValueError):
                await confirm(session, self.spec, self.args)
        result('{"key":"other","key":"fixture-2","quantity":1,"status":"reserved"}')
        with self.assertRaises(ValueError):
            await confirm(session, self.spec, self.args)
