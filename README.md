# Skydive Bridge for Codex

Ask Codex to hand a short task to a local Skydive window, watch it work, and get the result back in the same conversation.

> Open Calculator, then ask Codex, “Use Skydive to multiply 37 by 17 in Calculator. Check that 629 appears, then stop.”

![The local demo window where Skydive enters a random code and clicks Verify](docs/demo.png)

In this [macOS live run](docs/demo-result.json), the Codex test client generated a random code. Skydive entered it and clicked **Verify**. The client checked both the on-screen confirmation and the independent receipt written by the button. The 7.07 seconds shown are for this one run.

**Experimental and unofficial.** The same four stdio MCP tools use macOS Accessibility or Windows UI Automation. Changes to the app, its controls or language can break the bridge.

**Live tasks use your visible desktop and consume Skydive usage allowance.** Hide private windows first. Keep an eye on the screen and leave the mouse and keyboard free. Click **Stop** in Skydive if you need to intervene.

## Windows (experimental)

See the [Windows setup, checks and limitations / Windows 配置、测试与限制](docs/windows.md). The Windows adapter requires an already running, compatible local UI. This project does not establish whether your account or Windows installation has one. The selectors are configurable examples and have not been validated against a real Windows Skydive window.

Build with Python 3.11+ and the .NET Framework 4.x compiler. No Swift, elevation or persistent MCP registration is needed. Run the steps in the Windows guide separately to distinguish offline tests, simulated desktop tests and metered tasks.

## Install on macOS

1. Set up [Skydive in the ChatGPT desktop app](https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac). Try a typed request manually. Finish any active task, turn off voice, and clear the draft.
2. Install [Codex CLI](https://developers.openai.com/codex/cli/), [uv](https://docs.astral.sh/uv/getting-started/installation/), and Apple's Command Line Tools (`xcode-select --install` if needed).
3. Clone the repository and register the local server.

```sh
git clone https://github.com/1510207073/skydive-bridge.git
cd skydive-bridge
./build.sh
codex mcp add skydive -- "$PWD/.venv/bin/python" -IB "$PWD/src/server.py"
codex mcp get skydive
```

The build runs `uv sync --frozen` and compiles the Swift helper and demo app. Codex stores the full paths, so keep this folder in place. If you move it, remove the registration and repeat the setup.

## Try the demo on macOS

Start a new Codex chat and ask **“Call skydive_status and tell me whether it's ready.”** This check leaves the desktop alone.

- If `trusted` is false, check **System Settings → Privacy & Security → Accessibility** for the app running the bridge. Only grant access to software you trust.
- If `installed` is false, check that the official signed app exists at `~/.codex/skydive/Skydive.app`. Other install locations are currently unsupported.
- If `ready` is true, the local checks passed. Your account still needs access, allowance, and a working connection.

When you're ready to use the desktop, ask **“Run skydive_self_test once and report the result.”** A temporary window opens. Skydive enters a random code and clicks **Verify**. The bridge compares the value recorded by the button with the generated code, then closes the window. Look for `verified: true`.

## Tools

| MCP tool | What it does |
| --- | --- |
| `skydive_status` | Read UI state, `bridge_active` and the last completed report in this MCP process. Pass `{"include_result_text": true}` to include an explicitly configured Windows reply. |
| `skydive_self_test` | Run the live demo. Pass `{"cancel": true}` to test stopping it mid-task. |
| `skydive_run` | Send one task and wait for its report. Use a macOS bundle ID or a Windows executable filename such as `notepad.exe` in `app_bundle_id`. |
| `skydive_stop` | Request cancellation of the current bridge task. Check the original call for `stopped` and `cancelled`. |

For the macOS Calculator example, open a fresh Calculator window and give `skydive_run` these arguments.

```json
{
  "task": "Calculate 37 times 17, show the result, then stop.",
  "app_bundle_id": "com.apple.calculator",
  "expected_text": "629",
  "timeout_seconds": 30
}
```

`timeout_seconds` accepts 5–45 seconds and defaults to 30. Choose a distinctive `expected_text` that appears only after the action. The bridge declines to submit if that text is already present.

A successful submission means the bridge sent Return on macOS or invoked the Windows send button. For a regular task, `verified: true` means the bridge saw Skydive work, return to idle, and the expected text appear in the target window's accessible controls. A matching label or input field can produce a false positive. Without `expected_text`, check the result yourself. After a timeout or uncertain submission, inspect the screen before trying again.

## Limits and privacy

- Run one task at a time. Avoid other desktop automation while the bridge is active. Stopping a task cannot undo completed actions.
- The target app is named in the instructions. Skydive can still see and interact with the rest of the visible desktop. Stick to low-risk tasks. Keep passwords, payments, messages, publishing, deletion, and permission changes out of scope.
- The bridge communicates over standard input and output. It does not capture screenshots, read account credentials, or start a network listener. Codex and Skydive still use their normal online services.

## Test from Terminal on macOS

Run the unit tests and a read-only MCP check from the project folder.

```sh
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python tests/mcp_check.py
```

These optional commands use the real desktop and consume allowance. Run one at a time. The last test uses Codex app-server and shows a live result like the screenshot above. Add `--checkout` to use this source tree in the test client without changing your regular MCP registration.

```sh
.venv/bin/python tests/mcp_check.py --live
.venv/bin/python tests/mcp_check.py --cancel
.venv/bin/python tests/codex_check.py --live --show-result
```

## Remove

Finish any active task. If you registered the server persistently, run `codex mcp remove skydive` to remove that registration. The Windows guide uses session-only configuration. You can then delete the project folder. The official ChatGPT and Skydive apps stay installed.

## License

[MIT](LICENSE) covers this bridge and its demo. Skydive, ChatGPT and Codex are separate products. This project is independent of OpenAI.
