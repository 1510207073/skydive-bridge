"""Local state-machine tests. All live desktop operations are mocked."""

import asyncio
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import call, patch

from src import server

IDLE = {
    "pid": 88,
    "open": True,
    "editor": True,
    "working": False,
    "trusted": True,
    "installed": True,
}
ACTIVE = {**IDLE, "working": True}


class BridgeTests(unittest.TestCase):
    def setUp(self):
        d = self.enterContext(tempfile.TemporaryDirectory())
        # Exercise the existing macOS protocol even on a Windows test host.
        # Keep the real host's file lock implementation for all tests.
        self.enterContext(patch.object(server, "WINDOWS", False))
        self.enterContext(patch.object(server, "_last_result", None))
        self.enterContext(
            patch.object(server.subprocess, "Popen", side_effect=AssertionError("live UI"))
        )
        self.enterContext(patch.object(server, "LOCK", Path(d) / "lock"))
        self.enterContext(patch.object(server.time, "sleep", return_value=None))

    def test_lock_rejects_second_client(self):
        with server.exclusive() as signal:
            with (
                self.assertRaisesRegex(server.Blocked, "bridge_busy"),
                server.exclusive(),
            ):
                self.fail("another process acquired the lease")
            self.assertTrue(server.skydive_stop()["requested"])
            self.assertTrue(signal.exists())
        self.assertFalse(signal.exists())
        self.assertFalse(server.skydive_stop()["requested"])

    def test_status_rejects_drafts_voice_busy_and_missing_permission(self):
        self.assertTrue(server.ready(IDLE))
        for flag in ("draft", "voice", "working"):
            with patch.object(server, "ax", return_value={**IDLE, flag: True}) as mock:
                self.assertFalse(
                    server.execute(threading.Event(), timeout=5)["submitted"]
                )
                mock.assert_called_once_with("status")
        self.assertFalse(server.ready({**IDLE, "trusted": False}))

    def test_macos_uses_bundle_id_and_restores_hidden_composer(self):
        replies = [
            {**IDLE, "open": False, "editor": False},
            {"pid": 52, "name": "Editor"},
            {"submitted": True, "pid": 88},
            ACTIVE,
            IDLE,
            IDLE,
            {"match": True},
            {"hide_sent": True},
        ]
        with (
            patch.object(server, "ax", side_effect=replies) as ax,
            patch.object(server, "time") as clock,
        ):
            clock.monotonic.side_effect = (tick / 4 for tick in range(1, 20))
            result = asyncio.run(
                server.skydive_run("Enter sample", "com.example.editor", "sample")
            )
        self.assertTrue(result["verified"])
        self.assertNotIn("session", ax.call_args_list[2].kwargs)
        self.assertEqual(
            ax.call_args_list[-2],
            call("target", app="com.example.editor", pid=52, expected="sample"),
        )
        ax.assert_called_with("hide", pid=88)

    def test_existing_text_is_not_evidence(self):
        with patch.object(server, "ax", side_effect=[IDLE, {"match": True}]):
            out = server.execute(
                threading.Event(),
                app="local.test",
                task="sample",
                expected="already",
                timeout=5,
            )
            self.assertEqual(out["state"], "expected_text_already_present")
            self.assertFalse(out["verified"] or out["submitted"])

    def test_pid_change_and_user_draft_abort(self):
        with server.exclusive() as signal:
            for s in ({**IDLE, "pid": 92}, {**IDLE, "draft": True}):
                with (
                    patch.object(server, "ax", return_value=s),
                    self.assertRaises(server.Blocked),
                ):
                    server.monitor(
                        88,
                        time.monotonic() + 1,
                        signal,
                        threading.Event(),
                        lambda: True,
                        {},
                    )

    def test_timeout_sends_stop_and_requires_idle_twice(self):
        with (
            server.exclusive() as signal,
            patch.object(
                server, "ax", side_effect=[ACTIVE, {"stop_pressed": True}, IDLE, IDLE]
            ) as ax,
        ):
            out = {}
            server.monitor(88, 0, signal, threading.Event(), lambda: False, out)
            self.assertEqual(out["state"], "timeout")
            self.assertTrue(out["stopped"])
            self.assertEqual(ax.call_count, 4)

    def test_uncertain_stop(self):
        with patch.object(
            server,
            "ax",
            side_effect=[
                {"stop_pressed": True},
                IDLE,
                server.Blocked("window_query_failed"),
            ],
        ):
            self.assertFalse(server.halt(88))

    def test_uncertain_submit(self):
        with (
            patch.object(
                server.subprocess,
                "run",
                side_effect=subprocess.TimeoutExpired("helper", 8),
            ),
            self.assertRaisesRegex(server.Blocked, "submission_unknown"),
        ):
            server.ax("submit")

    def test_reject_invalid_requests(self):
        for app, task in (
            ("abc", "open"),
            ("com.example.editor", ""),
            ("com.example.editor", "a\nb"),
        ):
            self.assertEqual(
                asyncio.run(server.skydive_run(task, app))["state"], "invalid_request"
            )

    def test_idle_not_success_without_evidence(self):
        with (
            server.exclusive() as signal,
            patch.object(server, "ax", side_effect=[ACTIVE, IDLE, IDLE]),
            patch.object(server.time, "monotonic", side_effect=[1, 2, 2, 3]),
        ):
            out = {}
            server.monitor(88, 10, signal, threading.Event(), lambda: False, out)
            self.assertFalse(out["verified"])
            self.assertEqual(out["state"], "idle_unverified")
