"""Optional Windows desktop check with two local windows and no Skydive service."""

import asyncio
import shutil
import subprocess
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mcp_check import PYTHON, ROOT, WINDOWS, decode, sanitized

LAUNCHER = ROOT / ".build/FakeLauncher.exe"
TARGET = ROOT / ".build/SkydiveFixture.exe"


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


async def check(launcher, target, directory):
    root = directory.parent
    server = StdioServerParameters(
        command=str(PYTHON),
        args=["-IB", str(root / "src/server.py")],
        cwd=root,
        env={
            "SKYDIVE_WIN_EXE": str(LAUNCHER),
            "SKYDIVE_WIN_WINDOW": "Bridge UIA test launcher",
            "TEMP": str(root),
            "TMP": str(root),
            "TMPDIR": str(root),
        },
    )
    async with (
        stdio_client(server) as (reader, writer),
        ClientSession(reader, writer) as session,
    ):
        await session.initialize()

        async def call(name, **args):
            result = decode(await session.call_tool("skydive_" + name, args))
            require(result is not None, "MCP error calling " + name)
            if name == "run":
                print(args["task"], sanitized(result), flush=True)
            return result

        async with asyncio.timeout(12):
            while True:
                require(launcher.poll() is None and target.poll() is None, "Window closed")
                status = await call("status")
                if status.get("ready") and (directory / "events.jsonl").exists():
                    break
                await asyncio.sleep(0.2)
        require(status.get("pid") == launcher.pid, "Unexpected launcher")
        args = {"app_bundle_id": target.args[0].name, "timeout_seconds": 15}
        pre = await call("run", task="SKY-SIM-PRE", expected_text="Test code", **args)
        require(pre.get("state") == "expected_text_already_present", "Preflight failed")
        run = await call("run", task="SKY-SIM-RUN", **args)
        require(run.get("state") == "idle_unverified" and run.get("working_seen"),
                "Missing working to idle transition")

        # Stop via a second real MCP request while run is still in flight.
        async with asyncio.TaskGroup() as group:
            pending = group.create_task(call("run", task="SKY-SIM-HOLD", **args))
            async with asyncio.timeout(10):
                while True:
                    status = await call("status")
                    if status.get("bridge_active") and status.get("working"):
                        break
                    require(not pending.done(), "Hold ended too soon")
                    await asyncio.sleep(0.2)
            require((await call("stop")).get("requested"), "Stop request failed")
        stopped = pending.result()
        require(stopped.get("stopped") and stopped.get("cancelled"), "Unconfirmed stop")
        last = (await call("status")).get("last_result")
        require(last and last["state"] == "cancelled", "Missing cancellation result")
        require((await call("stop")).get("requested") is False, "Stale lease")
        print("Simulated UIA submission, idle, cancellation and result checks passed.")


async def main():
    if not WINDOWS:
        raise SystemExit("Windows only")
    with tempfile.TemporaryDirectory(prefix="sky-uia-") as temp:
        # Both server.py and sky-uia resolve the lease next to the helper.
        # Keep even the final no-job Stop check away from other MCP clients.
        root = Path(temp)
        directory = root / "fixture"
        directory.mkdir()
        (root / "src").mkdir()
        (root / ".build").mkdir()
        shutil.copyfile(ROOT / "src/server.py", root / "src/server.py")
        shutil.copyfile(ROOT / ".build/sky-uia.exe", root / ".build/sky-uia.exe")
        test_target = root / (root.name + ".exe")
        shutil.copyfile(TARGET, test_target)
        with subprocess.Popen([LAUNCHER]) as launcher:
            try:
                with subprocess.Popen([test_target, directory]) as target:
                    try:
                        async with asyncio.timeout(55):
                            await check(launcher, target, directory)
                    finally:
                        (directory / "quit").touch()
                        try:
                            target.wait(2)
                        except subprocess.TimeoutExpired:
                            target.terminate()
            finally:
                launcher.terminate()


if __name__ == "__main__":
    asyncio.run(main())
