"""Exercise a fresh, ephemeral Codex app-server thread. No model turn or saved chat."""

import argparse
import json
import os
import secrets
import subprocess
import tempfile
import threading
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
PYTHON = ROOT / (".venv/Scripts/python.exe" if WINDOWS else ".venv/bin/python")
APP_ID = "SkydiveFixture.exe" if WINDOWS else "local.skydivebridge.verification"
FIX = ROOT / (
    ".build/SkydiveFixture.exe"
    if WINDOWS
    else ".build/BridgeLab.app/Contents/MacOS/SkydiveFixture"
)
REQUIRED = {"skydive_status", "skydive_run", "skydive_self_test", "skydive_stop"}
RUN_FIELDS = {
    "submitted",
    "verified",
    "working_seen",
    "stopped",
    "elapsed_ms",
    "action_ms",
    "cancelled",
}


def rpc(p, method, params, idx):
    request = {"method": method, "params": params}
    if idx:
        request["id"] = idx
    p.stdin.write(json.dumps(request) + "\n")
    p.stdin.flush()
    if idx:
        for line in p.stdout:
            data = json.loads(line)
            if data.get("id") == idx and "method" not in data:
                if "error" in data:
                    raise RuntimeError(f"{method} failed: {data['error']['code']}")
                return data["result"]
        raise RuntimeError(f"{method}: lost connection")


def check(p, live, hold=False):
    rpc(
        p,
        "initialize",
        {
            "clientInfo": {"name": "skydive_check", "version": "1.0"},
            "capabilities": {"experimentalApi": True},
        },
        1,
    )
    rpc(p, "initialized", {}, None)
    thread = rpc(p, "thread/start", {"ephemeral": True, "cwd": str(ROOT)}, 2)["thread"][
        "id"
    ]
    servers = rpc(
        p, "mcpServerStatus/list", {"serverName": "skydive", "threadId": thread}, 3
    )
    found = next(x for x in servers["data"] if x["name"] == "skydive")
    report = {"tools": sorted(found["tools"]), "client": "codex app-server"}
    print("Found", report["tools"], flush=True)
    if set(report["tools"]) != REQUIRED:
        return {**report, "ok": False}

    def call(name, args, idx):
        r = rpc(
            p,
            "mcpServer/tool/call",
            {"threadId": thread, "server": "skydive", "tool": name, "arguments": args},
            idx,
        )
        if r.get("isError"):
            raise RuntimeError("MCP call failed: " + name)
        data = r.get("structuredContent") or json.loads(r["content"][0]["text"])
        if isinstance(data, dict) and set(data) == {"result"}:
            data = data["result"]
        if not isinstance(data, dict):
            raise RuntimeError("Invalid result for " + name)
        return data

    state = call("skydive_status", {}, 4)
    report["ready"] = state.get("ready") is True
    print("Ready", report["ready"], flush=True)
    if live and report["ready"]:
        with tempfile.TemporaryDirectory(prefix="sky-ui-") as d:
            token = "SKY-" + secrets.token_hex(3).upper()
            with subprocess.Popen(
                [str(FIX), d], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL
            ) as proc:
                try:
                    if not WINDOWS:
                        # The Swift fixture creates its log before showing its windows.
                        time.sleep(0.8)
                    deadline = time.monotonic() + 5
                    while not (Path(d) / "events.jsonl").exists():
                        if proc.poll() is not None or time.monotonic() >= deadline:
                            raise RuntimeError("Fixture unavailable")
                        time.sleep(0.1)
                    run = call(
                        "skydive_run",
                        {
                            "app_bundle_id": APP_ID,
                            "task": f"Enter {token} in the Test code field, click Verify once, and stop.",
                            "expected_text": f"Received {token}",
                            "timeout_seconds": 35,
                        },
                        5,
                    )
                    report["run"] = {
                        k: v
                        for k, v in run.items()
                        if k in RUN_FIELDS and type(v) in (bool, int)
                    }
                    if WINDOWS:
                        last = call("skydive_status", {}, 6).get("last_result")
                        report["last_result_match"] = (
                            isinstance(last, dict)
                            and last.get("verified") is True
                            and last.get("state") == run.get("state")
                        )
                    result = Path(d) / "result.json"
                    report["fixture_match"] = (
                        result.exists()
                        and json.loads(result.read_text(encoding="utf-8"))["value"]
                        == token
                    )
                    if hold:
                        snapshot = Path(d) / "response.tmp"
                        snapshot.write_text(
                            json.dumps(
                                {
                                    "verified": report["run"].get("verified") is True,
                                    "receipt": report["fixture_match"],
                                    "elapsed_ms": report["run"].get("elapsed_ms", 0),
                                }
                            )
                        )
                        snapshot.replace(Path(d) / "response.json")
                        print("Displaying the live result for 15 seconds.", flush=True)
                        time.sleep(15)
                finally:
                    (Path(d) / "quit").touch()
                    try:
                        proc.wait(2)
                    except subprocess.TimeoutExpired:
                        proc.terminate()
    report["ok"] = (
        report["ready"]
        and report.get("last_result_match", True)
        and (not live or report.get("fixture_match") and report["run"].get("verified"))
    )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument(
        "--checkout",
        action="store_true",
        help="Use this checkout for this client only.",
    )
    parser.add_argument(
        "--show-result",
        action="store_true",
        help="Keep the live test receipt on screen for 15 seconds.",
    )
    parser.add_argument("-o", type=Path)
    args = parser.parse_args()

    if WINDOWS and args.show_result:
        parser.error("--show-result is only available on macOS")
    # Disable other configured servers for this test client only.
    config_path = (
        Path(os.getenv("CODEX_HOME", str(Path.home() / ".codex"))) / "config.toml"
    )
    names = {}
    if config_path.is_file():
        with config_path.open("rb") as config:
            names = tomllib.load(config).get("mcp_servers", {})
    # The default app-server transport is stdio.
    cmd = ["codex.exe" if WINDOWS else "codex", "app-server"]
    if args.checkout:
        cmd += [
            "-c",
            "mcp_servers.skydive.command=" + json.dumps(str(PYTHON), ensure_ascii=False),
            "-c",
            "mcp_servers.skydive.args="
            + json.dumps(["-IB", str(ROOT / "src/server.py")], ensure_ascii=False),
        ]
        if WINDOWS:
            fields = ("EXE", "WINDOW", "EDITOR", "SEND", "STOP", "WORKING", "VOICE", "RESULT_ID")
            allowed = [
                "SKYDIVE_WIN_" + field
                for field in fields
                if "SKYDIVE_WIN_" + field in os.environ
            ]
            cmd += ["-c", "mcp_servers.skydive.env_vars=" + json.dumps(allowed)]
    for name in names:
        if name != "skydive" and name.replace("_", "").replace("-", "").isalnum():
            cmd.extend(["-c", f"mcp_servers.{name}.enabled=false"])
    with subprocess.Popen(
        cmd, cwd=ROOT, encoding="utf-8", stdin=-1, stdout=-1, stderr=subprocess.DEVNULL
    ) as server:
        # Windows has no SIGALRM. Limit only this ephemeral app-server process.
        watchdog = threading.Timer(80, server.kill)
        watchdog.start()
        try:
            report = check(server, args.live, args.show_result)
        finally:
            watchdog.cancel()
            server.stdin.close()
            try:
                server.wait(3)
            except subprocess.TimeoutExpired:
                server.terminate()
    if args.o:
        args.o.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
    raise SystemExit(0 if report["ok"] else 1)
