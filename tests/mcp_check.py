"""Check the local MCP server over stdio. Only --live and --cancel drive the UI."""

import argparse
import asyncio
import json
import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
PYTHON = ROOT / (".venv/Scripts/python.exe" if WINDOWS else ".venv/bin/python")
REQUIRED = {"skydive_status", "skydive_run", "skydive_self_test", "skydive_stop"}
FLAGS = {
    "ok",
    "installed",
    "running",
    "ready",
    "visible",
    "busy",
    "available",
    "trusted",
    "ax_trusted",
    "accessibility",
    "input_ready",
    "submitted",
    "verified",
    "cancelled",
    "stopped",
    "timed_out",
    "matched",
    "sent",
    "working_seen",
    "button_clicked",
    "draft",
    "voice",
    "working",
    "editor",
    "open",
    "stop_button",
    "send_button",
    "automation_ready",
    "bridge_active",
}


def decode(result):
    """Handle both structured MCP responses and the text fallback."""
    if result.isError:
        return None
    data = result.structuredContent
    if data is None:
        data = next((item.text for item in result.content if item.type == "text"), None)
    if isinstance(data, dict) and set(data) == {"result"}:
        data = data["result"]
    if isinstance(data, str):
        data = json.loads(data)
    return data if isinstance(data, dict) else None


def sanitized(data):
    """Keep only flags, timings and short status codes."""
    if not isinstance(data, dict):
        return None
    clean = {k: v for k, v in data.items() if k in FLAGS and type(v) is bool}
    for k in ("elapsed_ms", "action_ms"):
        if type(data.get(k)) is int:
            clean[k] = data[k]
    for k in ("error", "state", "reason"):
        v = data.get(k)
        if (
            isinstance(v, str)
            and v.isascii()
            and v.replace("_", "").isalpha()
            and len(v) < 70
        ):
            clean[k] = v
    return clean


async def check(report):
    env = {}
    if WINDOWS:
        for field in ("EXE", "WINDOW", "EDITOR", "SEND", "STOP", "WORKING", "VOICE", "RESULT_ID"):
            name = "SKYDIVE_WIN_" + field
            if name in os.environ:
                env[name] = os.environ[name]
    server = StdioServerParameters(
        command=str(PYTHON),
        args=["-IB", str(ROOT / "src/server.py")],
        env=env,
        cwd=ROOT,
    )
    async with asyncio.timeout(65):
        async with (
            stdio_client(server) as (reader, writer),
            ClientSession(reader, writer) as session,
        ):
            report["stage"] = "initialize"
            await session.initialize()
            report["stage"] = "tools/list"
            names = {t.name for t in (await session.list_tools()).tools}
            report["tools"] = sorted(REQUIRED & names)
            if REQUIRED - names:
                report["missing"] = sorted(REQUIRED - names)
                return
            report["stage"] = "skydive_status"
            status = sanitized(decode(await session.call_tool("skydive_status", {})))
            if not status or "ready" not in status:
                return
            report["status"] = status
            if report["mode"] != "status":
                if not status["ready"]:
                    return
                report["stage"] = "skydive_self_test"
                cancel = report["mode"] == "cancel"
                started = time.monotonic()
                result = await session.call_tool(
                    "skydive_self_test", {"cancel": True} if cancel else {}
                )
                report["self_test_ms"] = round((time.monotonic() - started) * 1000)
                report["self_test"] = sanitized(decode(result))
                key = "cancelled" if cancel else "verified"
                if not report["self_test"] or report["self_test"].get(key) is not True:
                    return
                if cancel and not (
                    report["self_test"].get("working_seen")
                    and report["self_test"].get("stopped")
                ):
                    return
                if WINDOWS:
                    report["stage"] = "last_result"
                    after = decode(await session.call_tool("skydive_status", {}))
                    last = sanitized((after or {}).get("last_result"))
                    report["last_result"] = last
                    if (
                        not last
                        or last.get(key) is not True
                        or last.get("state") != report["self_test"].get("state")
                    ):
                        return
            report["stage"] = "done"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", dest="mode", action="store_const", const="live")
    mode.add_argument("--cancel", dest="mode", action="store_const", const="cancel")
    parser.add_argument("-o", type=Path)
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    started = time.monotonic()
    report = {
        "mode": args.mode or "status",
        "started_at": datetime.now(UTC).isoformat(),
        "stage": "startup",
        "ok": False,
    }
    try:
        asyncio.run(check(report))
        report["ok"] = report["stage"] == "done"
    except TimeoutError:
        report["error"] = "timeout"
    except (ExceptionGroup, OSError, ValueError, RuntimeError):
        report["error"] = "mcp_check_failed"
    report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    if args.o:
        try:
            args.o.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        except OSError:
            report.update(ok=False, error="output_write_failed")
    print(json.dumps(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
