"""Windows protocol tests. No native binaries, UI, installed Skydive or account needed."""

import asyncio
import itertools
import json
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import call, patch

from src import server

READY = {
    "pid": 88,
    "session": "launcher-session-1",
    "trusted": True,
    "installed": True,
    "open": True,
    "editor": True,
    "working": False,
    "automation_ready": True,
}
ACTIVE = {**READY, "working": True, "automation_ready": False}
APP = "Example Editor (1).EXE"
TARGET = {"pid": 52, "name": APP, "window": "target-window-1", "match": False}
SUBMITTED = {"submitted": True, "pid": 88, "session": READY["session"]}
TASK = "Enter sample"
EXPECTED = "sample"


class WindowsTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(server, "WINDOWS", True))
        self.enterContext(patch.object(server, "LOCK", folder / "desktop.lock"))
        self.enterContext(patch.object(server, "_last_result", None))
        self.enterContext(
            patch.object(server.subprocess, "Popen", side_effect=AssertionError("live UI"))
        )
        clock = self.enterContext(patch.object(server, "time"))
        # The first idle observation lasts 0.25s, the second clears 0.48s.
        clock.monotonic.side_effect = itertools.count(1, 0.25)

    def job(self, timeout=10, expected=EXPECTED):
        return server.execute(
            threading.Event(), app=APP, task=TASK, expected=expected, timeout=timeout
        )

    def test_status_requires_usable_controls_and_session(self):
        with patch.object(server, "ax", return_value=READY.copy()):
            status = server.skydive_status()
        self.assertTrue(status["ready"])
        self.assertNotIn("session", status)
        self.assertFalse(status["bridge_active"])
        self.assertIsNone(status["last_result"])
        for key in ("trusted", "installed", "automation_ready", "session"):
            with self.subTest(key=key):
                status = READY.copy()
                del status[key]
                with patch.object(server, "ax", return_value=status) as ax:
                    self.assertFalse(self.job()["submitted"])
                    ax.assert_called_once_with("status")

    def test_only_executable_names_are_valid(self):
        with patch.object(server, "dispatch") as dispatch:
            for name in (
                "", "Editor", "com.example.editor", ".exe", r"C:\Temp\editor.exe",
                r"..\editor.exe", "dir/editor.exe", "*.exe", "editor.exe /q",
                "editor.exe\n", "editor:copy.exe", "foo.exe & bar.exe",
            ):
                with self.subTest(name=name):
                    result = asyncio.run(server.skydive_run(TASK, name))
                    self.assertEqual(result["state"], "invalid_request")
            dispatch.assert_not_called()

    def test_run_binds_both_windows_and_reports_only_outcome(self):
        replies = [
            READY, TARGET, SUBMITTED, ACTIVE, READY, READY,
            {**TARGET, "match": True}, READY.copy(),
        ]
        with patch.object(server, "ax", side_effect=replies) as ax:
            report = asyncio.run(server.skydive_run(TASK, APP, EXPECTED))
            status = server.skydive_status()
        self.assertEqual(report["state"], "verified")
        self.assertTrue(report["submitted"] and report["working_seen"])
        self.assertEqual(
            ax.call_args_list[1], call("target", app=APP, activate=True, expected=EXPECTED)
        )
        submit = ax.call_args_list[2]
        self.assertEqual(submit.args, ("submit",))
        self.assertEqual(submit.kwargs["session"], READY["session"])
        self.assertIn(TASK, submit.kwargs["text"])
        target = {"app": APP, "pid": TARGET["pid"], "target_window": TARGET["window"]}
        for key, value in target.items():
            self.assertEqual(submit.kwargs[key], value)
        self.assertEqual(ax.call_args_list[-2], call("target", expected=EXPECTED, **target))
        self.assertFalse(status["bridge_active"])
        self.assertTrue(status["last_result"]["verified"])
        for private in (APP, EXPECTED, READY["session"], TARGET["window"]):
            self.assertNotIn(private, json.dumps(status))

    def test_target_change_cannot_verify_a_completed_task(self):
        replies = [
            READY, TARGET, SUBMITTED, ACTIVE, READY, READY,
            server.Blocked("target_changed"),
        ]
        with patch.object(server, "ax", side_effect=replies) as ax:
            report = self.job()
        self.assertEqual(report["state"], "target_changed")
        self.assertTrue(report["submitted"] and report["working_seen"])
        self.assertFalse(report["verified"])
        self.assertEqual(ax.call_args_list[-1].kwargs["target_window"], TARGET["window"])

    def test_explicit_reply_never_verifies_an_action_or_leaks_into_default_status(self):
        replies = [
            READY, TARGET, {**SUBMITTED, "baseline": "old"}, ACTIVE, READY, READY,
            {"result_text": "完成"}, READY.copy(), READY.copy(),
        ]
        with patch.object(server, "ax", side_effect=replies) as ax:
            report = self.job(expected="")
            self.assertEqual(report["result_text"], "完成")
            self.assertFalse(report["verified"])
            self.assertEqual(
                ax.call_args, call("result", session=READY["session"], baseline="old")
            )
            self.assertNotIn("result_text", server.skydive_status()["last_result"])
            last = server.skydive_status(include_result_text=True)["last_result"]
            self.assertEqual(last["result_text"], "完成")

    def test_cached_result_survives_status_failure_and_excludes_private_fields(self):
        report = {
            "state": "idle_unverified", "verified": False, "submitted_at": "timestamp",
            "task": TASK, "target": TARGET, "result": "private UI text",
        }
        with patch.object(server, "run_job", return_value=report):
            self.job()
        with patch.object(server, "ax", side_effect=server.Blocked("native_helper_failed")):
            status = server.skydive_status()
        self.assertFalse(status["ready"])
        self.assertEqual(
            status["last_result"], {"state": "idle_unverified", "verified": False}
        )

    def test_takeover_or_session_loss_never_presses_stop(self):
        for updates, reason in (
            ([{**ACTIVE, "draft": True}], "manual_takeover"),
            ([{**ACTIVE, "voice": True}], "manual_takeover"),
            ([{**ACTIVE, "pid": 89}], "session_changed"),
            ([{**ACTIVE, "session": "new"}], "session_changed"),
            ([{**ACTIVE, "trusted": False}], "session_changed"),
            ([READY, ACTIVE], "session_changed"),
            ([{**READY, "editor": False, "automation_ready": False}, ACTIVE], "session_changed"),
            ([server.Blocked("window_query_failed")], "window_query_failed"),
        ):
            replies = [READY, TARGET, SUBMITTED, ACTIVE, *updates]
            with (
                self.subTest(updates=updates),
                patch.object(server, "ax", side_effect=replies) as ax,
            ):
                report = self.job()
                self.assertEqual(report["state"], reason)
                self.assertFalse(report["verified"])
                self.assertIn("warning", report)
                self.assertNotIn("stop", [c.args[0] for c in ax.call_args_list])

    def test_late_active_window_cannot_be_claimed_by_bridge(self):
        replies = [READY, TARGET, SUBMITTED] + [READY] * 10 + [ACTIVE]
        with patch.object(server, "ax", side_effect=replies) as ax:
            report = self.job(timeout=45)
        self.assertEqual(report["state"], "start_unconfirmed")
        self.assertTrue(report["submitted"])
        self.assertFalse(report["working_seen"])
        self.assertNotIn("stop", [c.args[0] for c in ax.call_args_list])

    def test_cancel_before_submission(self):
        def replies():
            yield READY
            self.assertTrue(server.skydive_stop()["requested"])
            yield TARGET

        with patch.object(server, "ax", side_effect=replies()) as ax:
            report = self.job()
        self.assertEqual(report["state"], "cancelled_before_submit")
        self.assertFalse(report["submitted"])
        self.assertEqual(ax.call_count, 2)

    def test_stop_does_not_cross_a_lease_change(self):
        with server.exclusive() as signal:
            with patch.object(Path, "read_text", side_effect=["a" * 24, "b" * 24]):
                self.assertEqual(
                    server.skydive_stop(),
                    {"requested": False, "reason": "bridge_task_changed"},
                )
            self.assertFalse(list(signal.parent.glob("cancel-*")))

    def test_failed_cleanup_cannot_turn_a_submission_into_a_safe_retry(self):
        with (
            patch.object(server, "run_job", return_value={"submitted": True}),
            patch.object(Path, "unlink", side_effect=OSError("locked")),
        ):
            result = self.job()
        self.assertTrue(result["submitted"])
        self.assertTrue(result["cleanup_failed"])

    def test_stop_is_bound_to_the_submission_and_requires_idle_confirmation(self):
        def replies():
            yield READY
            yield TARGET
            yield SUBMITTED
            with patch.object(server, "ax", return_value=READY.copy()):
                during = server.skydive_status()
            self.assertTrue(during["bridge_active"])
            self.assertFalse(during["ready"])
            self.assertTrue(server.skydive_stop()["requested"])
            yield ACTIVE
            yield {"stop_pressed": True}
            yield READY
            yield READY

        with patch.object(server, "ax", side_effect=replies()) as ax:
            report = self.job(expected="")
        self.assertTrue(report["cancelled"] and report["stopped"])
        path = ax.call_args_list[2].kwargs["cancel_path"]
        self.assertEqual(
            ax.call_args_list[-3:],
            [
                call("stop", pid=88, session=READY["session"], cancel_path=path),
                call("status"),
                call("status"),
            ],
        )
        self.assertFalse(Path(path).exists())
        self.assertFalse(server.skydive_stop()["requested"])
        with patch.object(server, "ax", return_value=READY.copy()):
            last = server.skydive_status()["last_result"]
        self.assertEqual(last["state"], "cancelled")

    def test_timeout_does_not_confirm_stop_in_another_window(self):
        replies = [
            READY, TARGET, SUBMITTED, ACTIVE, {"stop_pressed": True}, READY,
        ] + [{**READY, "session": "new"}] * 11
        with patch.object(server, "ax", side_effect=replies) as ax:
            report = self.job(timeout=0)
        self.assertEqual(report["state"], "timeout")
        self.assertFalse(report["stopped"] or report["cancelled"])
        self.assertIn("warning", report)
        self.assertEqual([c.args[0] for c in ax.call_args_list].count("stop"), 1)

    def test_uncertain_submission_is_not_retried(self):
        def response(data):
            return subprocess.CompletedProcess([], 0, stdout=json.dumps(data))

        for failure in (
            subprocess.TimeoutExpired("helper", 8),
            subprocess.CompletedProcess([], 0, stdout="broken"),
            response({"submitted": True, "pid": 88}),
            response({**SUBMITTED, "session": "new"}),
            response({**SUBMITTED, "pid": 89}),
            response({**SUBMITTED, "pid": True}),
        ):
            with (
                self.subTest(failure=failure),
                patch.object(
                    server.subprocess, "run",
                    side_effect=[response(READY), response(TARGET), failure],
                ) as run,
            ):
                report = self.job()
                self.assertEqual(report["state"], "submission_unknown")
                self.assertIsNone(report["submitted"])
                self.assertIn("warning", report)
                self.assertEqual(run.call_count, 3)
