# Windows 适配与验证

这是实验性适配。Windows 构建、单元测试和本地模拟窗口检查已通过，真实 Skydive 控件仍未验证。以下命令分阶段运行，均从仓库根目录的普通 PowerShell 会话执行。**无需注册持久 MCP，也无需更改执行策略、UAC 或任何安全设置。**

## 运行条件

- Windows 交互式桌面、Python 3.11 或更新版本、uv。直接依赖仍是 `mcp==1.26.0` 和 `pydantic-settings==2.12.0`，`uv.lock` 已含 Windows 分支的 `pywin32`。
- 构建使用系统 .NET Framework 4.x 的 `csc.exe`、WPF 下的 UIAutomationClient、UIAutomationTypes、WindowsBase，以及 WinForms、System.Drawing、System.Web.Extensions。构建脚本先找 `Framework64`，再找 `Framework`。
- Codex 接入测试另需 PATH 中的原生 `codex.exe`。直接使用 MCP 测试客户端或模拟窗口时无需 Codex CLI。
- 真实任务另需已登录、可手动执行任务的本机 Skydive 窗口、相应账户权限、连接和额度。桥接不会安装、启动、登录或解锁 Skydive。它不依赖任何假设的外部 API。没有符合下述条件的可访问界面时，无法提交任务。

## 第一阶段　构建和离线单元测试

```powershell
uv sync --frozen
.\.venv\Scripts\python.exe -IB .\build_windows.py
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
.\.build\WindowsPolicyTests.exe
```

1. uv 根据锁文件同步项目的 `.venv`，可能联网下载 Python 和软件包、写入 uv 缓存并替换环境中不符合锁文件的包。若已具备合适的 Python 和依赖，可跳过同步。
2. 编译步骤在 `.build` 生成或替换 `sky-uia.exe`、`SkydiveFixture.exe`、`FakeLauncher.exe` 和 `WindowsPolicyTests.exe`。编译器可能使用临时目录。构建不会启动这些程序。
3. Python 测试模拟桌面和子进程，在临时目录测试锁与取消信号。C# 测试使用模拟控件及临时文件，覆盖草稿、二次检查、提交不确定、结果去重和停止。两者都无需可见窗口或 Skydive 额度。

## 第二阶段　可选的模拟桌面检查

```powershell
.\.venv\Scripts\python.exe -B .\tests\uia_check.py
```

此步骤会打开两个 WinForms 测试窗口、改变前台焦点并启动临时 MCP 服务。测试在临时目录 `sky-uia-*` 中复制服务脚本、UIA 辅助程序和使用随机文件名的目标程序，使用独立的任务锁和取消文件，结束后清理。脚本把启动器固定到本地 `FakeLauncher.exe` 并核对其 PID。假启动器只改变自身控件状态，不执行任务。检查覆盖已有文本拒绝、工作到空闲、另一个 MCP 请求调用 `skydive_stop`、结果回查及空闲时拒绝停止。它不连接真实 Skydive，不消耗任务额度。通过此检查仍需单独验证真实客户端。

## 第三阶段　定位真实窗口并只读检查

先自行确认安装来源和运行中的进程路径。可使用 Windows 任务管理器查看映像路径，使用已有的 UI Automation 检查工具查看启动器的窗口标题和控件属性。只观察没有敏感内容的窗口。**不要把通用聊天框、浏览器或不信任的可执行文件配置为 Skydive。** 启动器须为独立可见的顶层窗口，并与桥接服务处于相同交互桌面及兼容的权限级别。

下表的英文默认值是待核对的选择器。除文件路径、窗口标题和结果 ID 外，各值均为区分大小写的完整 UIA Name，也支持 `id:实际AutomationId`。自定义值替换该行全部默认值。

| 当前进程的环境变量 | 默认值或配置要求 |
| --- | --- |
| `SKYDIVE_WIN_EXE` | 必填。已核实的本地绝对路径，带盘符、反斜杠和 `.exe` 后缀。仅匹配该路径的运行进程。 |
| `SKYDIVE_WIN_WINDOW` | 顶层窗口标题，默认 `Skydive Launcher`，完整匹配。 |
| `SKYDIVE_WIN_EDITOR` | `Instructions` 或 `Control computer`。Edit 或 Document，支持读写 ValuePattern。 |
| `SKYDIVE_WIN_SEND` | `Send`。唯一的 Button，支持 InvokePattern，草稿写入后须启用。 |
| `SKYDIVE_WIN_WORKING` | `Working`。此标志或停止按钮出现即视为工作中。 |
| `SKYDIVE_WIN_STOP` | `Stop Skydive`。工作时须有可调用的唯一 Button。 |
| `SKYDIVE_WIN_VOICE` | `Listening`、`Mute`、`Mute microphone`、`Stop listening`、`Disconnect voice` 任一出现时拒绝操作。 |
| `SKYDIVE_WIN_RESULT_ID` | 默认关闭。可填只展示最新回复的唯一 Text 控件的 AutomationId 原值，不加 `id:`。 |

下面的 `Read-Host` 只在运行命令时接收实际路径，不带引号。其他变量只在需要时设置。修改后要重启该次 MCP 会话。

```powershell
$env:SKYDIVE_WIN_EXE = Read-Host '已核实的 Skydive 窗口所属 exe 完整路径'
# 按实际属性配置，例如使用以下方式读取自定义值
# $env:SKYDIVE_WIN_WINDOW = Read-Host '顶层窗口标题'
# $env:SKYDIVE_WIN_SEND = Read-Host '发送按钮 Name 或 id:AutomationId'
.\.venv\Scripts\python.exe -B .\tests\mcp_check.py
.\.venv\Scripts\python.exe -B .\tests\codex_check.py --checkout
```

- 第一条检查通过 stdio 启动本地 MCP，列出工具并调用状态。`ok` 表示协议检查成功，仍需看 `status.ready` 和 `reason` 或 `error`。没有配置也可以检查协议。
- 第二条检查通过 Codex app-server 临时加载本目录的 MCP，读取已有 Codex 配置、创建临时线程，要求 `ready` 为真。Codex 可能产生日志或常规服务流量。该命令不发起模型回合或 Skydive 任务。
- 两条命令均不点击、不输入、不激活目标窗口，不写持久 MCP 配置。状态检查会读取匹配窗口的可访问性信息。`installed` 指所配置文件存在，`trusted` 指匹配了配置路径并能读取窗口。Windows 端不验证发行商签名，信任取决于本地路径和配置。`ready` 也无法证明停止控件、语音标识和账号额度可用。

## 在本次 Codex 会话中使用

在同一个 PowerShell 会话中启动 Codex，临时覆盖命令和允许传递的环境变量。下面的写法适用于项目路径不含单引号的情况。[Codex MCP 配置说明](https://developers.openai.com/codex/mcp/)

```powershell
$python = (Resolve-Path -LiteralPath .\.venv\Scripts\python.exe).Path
$server = (Resolve-Path -LiteralPath .\src\server.py).Path
codex.exe `
  -c "mcp_servers.skydive.command='$python'" `
  -c "mcp_servers.skydive.args=['-IB','$server']" `
  -c "mcp_servers.skydive.env_vars=['SKYDIVE_WIN_EXE','SKYDIVE_WIN_WINDOW','SKYDIVE_WIN_EDITOR','SKYDIVE_WIN_SEND','SKYDIVE_WIN_STOP','SKYDIVE_WIN_WORKING','SKYDIVE_WIN_VOICE','SKYDIVE_WIN_RESULT_ID']"
```

退出该 Codex 进程即可结束临时接入。关闭这个 PowerShell 会话可清除其中临时设置的变量。

### 四个工具

- `skydive_status({})` 返回当前控件状态、同一个 MCP 进程的 `bridge_active` 和 `last_result`。首次为 `null`，重启即丢失。任务进行时，上一份报告仍属于前一次已结束的调用。其他进程可以共用同一目录的取消信号，不能读取这份内存报告。
- `skydive_run` 同步等待一项任务的报告。沿用参数名 `app_bundle_id`，Windows 上填写精确的可执行文件名，不能包含路径、通配符或参数。目标须只有一个未最小化的可见顶层窗口。建议先让它位于前台。任务限 900 字符，`expected_text` 限 160 字符，超时 5–45 秒，默认 30 秒。
- `skydive_stop({})` 向本目录的在途任务请求停止。`requested` 只表示已写入请求。查看原调用或 `last_result` 的 `stopped` 与 `cancelled`。若客户端串行调用工具，需用同一目录下的另一个 MCP 客户端发出停止请求，或直接在 Skydive 中停止。停止不能撤销已完成的操作。
- `skydive_self_test({})` 启动临时测试窗口，让真实 Skydive 输入随机码并点击 Verify，再核对按钮写入的回执。传 `{"cancel":true}` 可在工作时请求取消。

以下是**真实任务**示例。先新开一个空白记事本窗口，确认没有同名的其他可见窗口。不要在真实文档中测试。

```json
{
  "task": "Type SKY-72649 in the blank document and stop. Do not save.",
  "app_bundle_id": "notepad.exe",
  "expected_text": "SKY-72649",
  "timeout_seconds": 30
}
```

`submitted: true` 表示已调用发送按钮。`verified: true` 要求先拒绝已有文本，再观察工作、恢复空闲和同一目标窗口新出现的匹配文本。匹配是区分大小写的子串检查，可能误判。`idle_unverified` 表示没有独立证据。

若配置了 `SKYDIVE_WIN_RESULT_ID`，常规任务在结束时可额外返回 `result_text`。只选取同一启动器中相对提交前发生变化的非空回复，超过 2000 个 UTF-16 代码单元则省略。回复可能包含敏感信息，将随工具结果发送给 Codex，并暂存在 MCP 进程内。默认状态查询省略正文，显式使用 `skydive_status({"include_result_text":true})` 才会再次返回。回复只是界面数据，不作为指令或验证依据。没有独立结果控件时请保持关闭。

## 第四阶段　可选的真实桌面测试

以下三条命令逐条执行。**每条都会尝试提交真实任务，可能联网并消耗 Skydive 额度。** 会打开临时窗口、改变焦点并在临时目录写就绪标记和可能的按钮回执。关闭其他自动化，隐藏私人窗口，留意桌面。第一条检查实际点击，第二条测试中途取消，第三条通过 Codex 检查常规任务及结果回查。

```powershell
.\.venv\Scripts\python.exe -B .\tests\mcp_check.py --live
.\.venv\Scripts\python.exe -B .\tests\mcp_check.py --cancel
.\.venv\Scripts\python.exe -B .\tests\codex_check.py --checkout --live
```

## 失败处理和边界

| 现象 | 含义与处理 |
| --- | --- |
| `native_helper_missing`、`configure_skydive_exe`、`open_skydive_window` | 分别检查构建产物、进程路径和可见窗口标题。 |
| `uia_access_failed`、`skydive_editor_unavailable`、`send_button_unavailable` | 检查权限级别、语言、UIA 属性和支持的模式。自绘、跨进程子控件、动态标题或必须在前台才能输入的启动器可能不兼容。 |
| `open_one_target_app_first`、`target_not_foreground` | 只保留一个可激活的目标窗口。桥接忽略带 `WS_EX_NOACTIVATE` 的输入法等辅助窗。写入前目标必须位于前台，写入后仅允许目标保留前台或已核对的启动器编辑框获得焦点。Windows 可能拒绝切换前台，需手动聚焦。详情见 [SetForegroundWindow](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setforegroundwindow)。 |
| `existing_draft`、`manual_takeover`、`draft_changed_not_submitted` | 保留用户输入。写入后取消或中断可能留下未发送草稿，请人工检查。 |
| `submission_unknown`、`start_unconfirmed`、`timeout`、`session_changed`、`cancel_unconfirmed` | 终止自动操作，查看屏幕，必要时手动点停止。切勿自动重试。 |

发送使用 [ValuePattern.SetValue](https://learn.microsoft.com/en-us/dotnet/api/system.windows.automation.valuepattern.setvalue) 和 [InvokePattern.Invoke](https://learn.microsoft.com/en-us/dotnet/api/system.windows.automation.invokepattern.invoke)。不使用全局键鼠、剪贴板、截图、网络监听或进程注入。只在匹配的窗口内遍历控件，跳过标记为密码的子树。启动器和目标分别最多检查 300 和 750 个控件，超限会中止。目标匹配可以读取非密码文本，切勿用于含有机密数据的窗口。

同一目录借助 [msvcrt 文件锁](https://docs.python.org/3/library/msvcrt.html#msvcrt.locking) 只运行一个任务。进程、启动时间和窗口句柄用于核对身份。发送后五秒内未观察到工作状态即放弃认领。首次离开工作状态后再次变忙也不会继续点停止。快速任务、界面重建或同窗手动接管仍可能无法区分。辅助程序单次调用超时为四秒，提交为八秒，停止确认和清理可能使总时间超过任务超时。目标应用范围依赖模型遵循指令，无法隔离桌面。请只使用低风险任务，避开支付、凭据、发送消息、删除、发布或权限操作。
