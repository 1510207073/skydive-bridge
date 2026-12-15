"""Exercise a fresh, ephemeral Codex app-server thread. No model turn or saved chat."""

import argparse
import json
import os
import secrets
import signal
import subprocess
import tempfile
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_ID = "local.skydivebridge.verification"
FIX = ROOT / ".build/BridgeLab.app/Contents/MacOS/SkydiveFixture"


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

    def call(name, args, idx):
        r = rpc(
            p,
            "mcpServer/tool/call",
            {"threadId": thread, "server": "skydive", "tool": name, "arguments": args},
            idx,
        )
        if r.get("isError"):
            raise RuntimeError("MCP call failed: " + name)
        return r.get("structuredContent") or json.loads(r["content"][0]["text"])

    state = call("skydive_status", {}, 4)
    report["ready"] = state.get("ready", False)
    print("Status", state, flush=True)
    if live and report["ready"]:
        with tempfile.TemporaryDirectory(prefix="sky-ui-") as d:
            token = "SKY-" + secrets.token_hex(3).upper()
            with subprocess.Popen(
                [str(FIX), d], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL
            ) as proc:
                try:
                    time.sleep(0.8)
                    report["run"] = call(
                        "skydive_run",
                        {
                            "app_bundle_id": APP_ID,
                            "task": f"Enter {token} in the Test code field, click Verify once, and stop.",
                            "expected_text": f"Received {token}",
                            "timeout_seconds": 35,
                        },
                        5,
                    )
                    result = Path(d) / "result.json"
                    report["fixture_match"] = (
                        result.exists()
                        and json.loads(result.read_text())["value"] == token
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
        and len(report["tools"]) == 4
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

    def expire(*_):
        raise TimeoutError("check timed out")

    signal.signal(signal.SIGALRM, expire)
    signal.alarm(80)
    # Disable other configured servers for this test client only.
    config_path = (
        Path(os.getenv("CODEX_HOME", str(Path.home() / ".codex"))) / "config.toml"
    )
    names = tomllib.loads(config_path.read_text()).get("mcp_servers", {})
    cmd = ["codex", "app-server", "--stdio"]
    if args.checkout:
        cmd += [
            "-c",
            "mcp_servers.skydive.command=" + json.dumps(str(ROOT / ".venv/bin/python")),
            "-c",
            "mcp_servers.skydive.args="
            + json.dumps(["-IB", str(ROOT / "src/server.py")]),
        ]
    for name in names:
        if name != "skydive" and name.replace("_", "").replace("-", "").isalnum():
            cmd.extend(["-c", f"mcp_servers.{name}.enabled=false"])
    with subprocess.Popen(
        cmd, cwd=ROOT, text=True, stdin=-1, stdout=-1, stderr=subprocess.DEVNULL
    ) as server:
        try:
            report = check(server, args.live, args.show_result)
        finally:
            server.stdin.close()
            try:
                server.wait(3)
            except subprocess.TimeoutExpired:
                server.terminate()
    if args.o:
        args.o.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
    raise SystemExit(0 if report["ok"] else 1)
