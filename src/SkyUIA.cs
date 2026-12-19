using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Automation;
using Record = System.Collections.Generic.Dictionary<string, object>;

// One command per process. A blocked UIA provider is bounded by the parent
// process timeout. All task text travels on stdin, never in command arguments.
internal static class SkyUIA
{
    private delegate bool WindowCallback(IntPtr hwnd, IntPtr param);
    [DllImport("user32.dll")] private static extern bool EnumWindows(WindowCallback callback, IntPtr param);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern int GetWindowLongW(IntPtr hwnd, int index);
    private const int GWL_EXSTYLE = -20;
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out int pid);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowText(IntPtr hwnd, StringBuilder buffer, int length);
    [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] private static extern bool SetForegroundWindow(IntPtr hwnd);

    private static Record input;
    private static readonly string DirectoryPath = AppDomain.CurrentDomain.BaseDirectory;
    private static readonly string SkyPath = Environment.GetEnvironmentVariable("SKYDIVE_WIN_EXE");
    private static readonly string SkyTitle = Environment.GetEnvironmentVariable("SKYDIVE_WIN_WINDOW")
                                              ?? "Skydive Launcher";
    private static readonly string ResultId = Environment.GetEnvironmentVariable("SKYDIVE_WIN_RESULT_ID");

    private static string Field(string key)
    {
        object value;
        return input.TryGetValue(key, out value) ? value as string : null;
    }

    private static void Require(bool ok, string code)
    {
        WindowsPolicy.Require(ok, code);
    }

    private static bool HasLauncherTitle(IntPtr handle)
    {
        var title = new StringBuilder(512);
        GetWindowText(handle, title, title.Capacity);
        return title.ToString() == SkyTitle;
    }

    private sealed class Window
    {
        internal int Pid;
        internal IntPtr Handle;
        internal long Started;
        internal bool Launcher;

        internal string Key
        {
            get { return Pid + "-" + Started + "-" + Handle.ToInt64(); }
        }

        internal void Check(string code)
        {
            int pid;
            GetWindowThreadProcessId(Handle, out pid);
            Require(pid == Pid && IsWindowVisible(Handle) && !IsIconic(Handle), code);
            if (Launcher) Require(HasLauncherTitle(Handle), code);
            else Require(WindowsPolicy.CanBeTarget(GetWindowLongW(Handle, GWL_EXSTYLE)), code);
            using (var p = Process.GetProcessById(pid))
                Require(p.StartTime.ToUniversalTime().Ticks == Started, code);
        }
    }

    // Restrict the search to visible top-level HWNDs of the requested image.
    // Never use a title alone to identify a process, or send a title to the model.
    private static Window FindWindow(string file, bool sky, out bool running)
    {
        var handles = new Dictionary<int, List<IntPtr>>();
        Require(EnumWindows(delegate(IntPtr hwnd, IntPtr unused) {
            if (!IsWindowVisible(hwnd) || IsIconic(hwnd)) return true;
            int pid;
            GetWindowThreadProcessId(hwnd, out pid);
            if (!handles.ContainsKey(pid)) handles[pid] = new List<IntPtr>();
            handles[pid].Add(hwnd);
            return true;
        }, IntPtr.Zero), "window_query_failed");

        Window found = null;
        running = false;
        foreach (var p in Process.GetProcessesByName(Path.GetFileNameWithoutExtension(file)))
        using (p)
        {
            if (!handles.ContainsKey(p.Id) && !sky) continue;
            if (p.HasExited) continue;
            string path = p.MainModule.FileName;
            if (!String.Equals(sky ? path : Path.GetFileName(path), file,
                               StringComparison.OrdinalIgnoreCase)) continue;
            running = true;
            if (!handles.ContainsKey(p.Id)) continue;
            foreach (var handle in handles[p.Id])
            {
                if (sky && !HasLauncherTitle(handle)) continue;
                if (!sky && !WindowsPolicy.CanBeTarget(GetWindowLongW(handle, GWL_EXSTYLE))) continue;
                Require(found == null, sky ? "ambiguous_skydive_instances" : "open_one_target_app_first");
                found = new Window {
                    Handle = handle, Pid = p.Id, Started = p.StartTime.ToUniversalTime().Ticks,
                    Launcher = sky
                };
            }
        }
        if (found != null) found.Check(sky ? "session_changed" : "target_changed");
        return found;
    }

    private static Window Target(bool submitting)
    {
        string app = Field("app");
        Require(app != null && Regex.IsMatch(app, @"\A[A-Za-z0-9][A-Za-z0-9_.()+ -]{0,119}\.[eE][xX][eE]\z")
                && !String.Equals(app, Path.GetFileName(SkyPath), StringComparison.OrdinalIgnoreCase),
                "invalid_target");
        bool running;
        var target = FindWindow(app, false, out running);
        Require(target != null, "open_one_target_app_first");
        if (submitting || input.ContainsKey("pid"))
            Require(input.ContainsKey("pid") && target.Pid.Equals(input["pid"]), "target_changed");
        if (submitting || input.ContainsKey("target_window"))
            Require(target.Key == Field("target_window"), "target_changed");

        if (!submitting && input.ContainsKey("activate") && true.Equals(input["activate"]))
        {
            if (GetForegroundWindow() != target.Handle)
            {
                SetForegroundWindow(target.Handle);
                for (int i = 0; i < 10 && GetForegroundWindow() != target.Handle; i++)
                    Thread.Sleep(50);
            }
            Require(GetForegroundWindow() == target.Handle, "target_not_foreground");
            target.Check("target_changed");
        }
        return target;
    }

    private static IEnumerable<AutomationElement> Controls(Window window, int limit)
    {
        var root = AutomationElement.FromHandle(window.Handle);
        Require(root != null && root.Current.ProcessId == window.Pid, "window_query_failed");
        var cache = new CacheRequest();
        cache.Add(AutomationElement.ProcessIdProperty);
        cache.Add(AutomationElement.IsPasswordProperty);
        cache.Add(AutomationElement.IsOffscreenProperty);
        cache.Add(AutomationElement.ControlTypeProperty);
        var walker = TreeWalker.ControlViewWalker;
        var queue = new Queue<AutomationElement>();
        queue.Enqueue(root);
        while (queue.Count != 0)
        {
            var parent = queue.Dequeue();
            for (var e = walker.GetFirstChild(parent, cache); e != null;
                 e = walker.GetNextSibling(e, cache))
            {
                // Truncation could hide a duplicate selector or pre-existing evidence.
                Require(--limit >= 0, "ui_tree_too_large");
                var c = e.Cached;
                if (c.ProcessId != window.Pid || c.IsPassword) continue;
                queue.Enqueue(e);
                if (!c.IsOffscreen) yield return e;
            }
        }
    }

    private static bool TargetMatch(Window window, string expected)
    {
        if (String.IsNullOrEmpty(expected)) return false;
        foreach (var e in Controls(window, 750))
        {
            var type = e.Cached.ControlType;
            if (type != ControlType.Text && type != ControlType.Button &&
                type != ControlType.Edit && type != ControlType.Document) continue;
            if ((e.Current.Name ?? "").Contains(expected)) return true;
            if (type != ControlType.Edit && type != ControlType.Document) continue;
            object pattern;
            if (e.TryGetCurrentPattern(ValuePattern.Pattern, out pattern))
            {
                if ((((ValuePattern)pattern).Current.Value ?? "").Contains(expected)) return true;
            }
            else if (e.TryGetCurrentPattern(TextPattern.Pattern, out pattern))
            {
                string value = ((TextPattern)pattern).DocumentRange.GetText(32769);
                if (value.Contains(expected)) return true;
                Require(value.Length <= 32768, "target_text_too_large");
            }
        }
        return false;
    }

    private static bool Matches(string key, string name, string id, params string[] defaults)
    {
        string configured = Environment.GetEnvironmentVariable("SKYDIVE_WIN_" + key);
        if (configured != null) return WindowsPolicy.Matches(configured, name, id);
        return Array.IndexOf(defaults, name) >= 0;
    }

    private static Composer Inspect(Window sky, bool readResult = false)
    {
        var result = new Composer();
        AutomationElement editor = null, send = null, stop = null;
        foreach (var e in Controls(sky, 300))
        {
            var type = e.Cached.ControlType;
            string name = e.Current.Name;
            string id = e.Current.AutomationId;
            if (readResult && type == ControlType.Text && id == ResultId)
            {
                Require(result.ResultText == null, "ambiguous_result_label");
                result.ResultText = name ?? "";
            }
            if (Matches("VOICE", name, id, "Listening", "Mute", "Mute microphone",
                        "Stop listening", "Disconnect voice")) result.Voice = true;
            if (Matches("WORKING", name, id, "Working")) result.Working = true;
            if ((type == ControlType.Edit || type == ControlType.Document) &&
                Matches("EDITOR", name, id, "Instructions", "Control computer"))
            {
                Require(editor == null, "ambiguous_editor");
                editor = e;
            }
            if (type != ControlType.Button) continue;
            if (Matches("SEND", name, id, "Send"))
            {
                Require(send == null, "ambiguous_send_button");
                send = e;
            }
            if (Matches("STOP", name, id, "Stop Skydive"))
            {
                Require(stop == null && !Object.ReferenceEquals(send, e), "ambiguous_stop_button");
                stop = e;
                result.Working = true;
            }
        }
        object pattern;
        ValuePattern field = null;
        if (editor != null && editor.TryGetCurrentPattern(ValuePattern.Pattern, out pattern))
        {
            field = (ValuePattern)pattern;
            result.Value = field.Current.Value;
            result.EditorFocused = editor.Current.HasKeyboardFocus;
            if (editor.Current.IsEnabled && !field.Current.IsReadOnly)
                result.Write = delegate(string text) {
                    Require(!editor.Current.IsPassword && field.Current.Value == "", "existing_draft");
                    field.SetValue(text);
                };
        }
        if (send != null && send.TryGetCurrentPattern(InvokePattern.Pattern, out pattern))
        {
            result.SendAvailable = true;
            if (send.Current.IsEnabled && field != null)
            {
                var invoke = (InvokePattern)pattern;
                result.Send = delegate {
                    Require(!editor.Current.IsPassword && field.Current.Value == result.Value,
                            "draft_changed_not_submitted");
                    invoke.Invoke();
                };
            }
        }
        if (stop != null && stop.Current.IsEnabled &&
            stop.TryGetCurrentPattern(InvokePattern.Pattern, out pattern))
            result.Stop = ((InvokePattern)pattern).Invoke;
        return result;
    }

    private static object Run(string command)
    {
        Require(!String.IsNullOrWhiteSpace(SkyPath), "configure_skydive_exe");
        Require(Regex.IsMatch(SkyPath, @"\A[A-Za-z]:\\") &&
                SkyPath.EndsWith(".exe", StringComparison.OrdinalIgnoreCase) &&
                Path.GetFullPath(SkyPath) == SkyPath && !String.IsNullOrWhiteSpace(SkyTitle) &&
                SkyTitle.Length < 511, "invalid_skydive_config");
        if (command == "target")
        {
            var target = Target(false);
            bool match = TargetMatch(target, Field("expected"));
            target.Check("target_changed");
            return new { pid = target.Pid, window = target.Key, name = Field("app"), match = match };
        }

        bool installed = File.Exists(SkyPath);
        bool running = false;
        var sky = installed ? FindWindow(SkyPath, true, out running) : null;
        if (command == "status")
        {
            if (sky == null)
                return new {
                    installed = installed, running = running, open = false, trusted = false,
                    working = false, reason = installed ? "open_skydive_window" : "skydive_exe_missing"
                };
            var s = Inspect(sky);
            sky.Check("session_changed");
            return new {
                installed = true, running = true, open = true, trusted = true,
                pid = sky.Pid, session = sky.Key, editor = s.Value != null,
                draft = s.Draft, working = s.Working, voice = s.Voice,
                stop_button = s.Stop != null, send_button = s.SendAvailable,
                automation_ready = s.Reason() == null, reason = s.Reason()
            };
        }

        Require(sky != null && sky.Key == Field("session"), "session_changed");
        string cancel = Field("cancel_path");
        bool readResult = !String.IsNullOrWhiteSpace(ResultId);
        if (command == "result")
        {
            Require(readResult, "result_not_configured");
            var final = Inspect(sky, true);
            sky.Check("session_changed");
            Require(final.Reason() == null, "not_idle");
            return new { result_text = WindowsPolicy.NewResult(Field("baseline"), final.ResultText) };
        }
        if (command == "stop")
        {
            Require(input.ContainsKey("pid") && sky.Pid.Equals(input["pid"]), "session_changed");
            WindowsPolicy.Stop(Inspect(sky), delegate {
                sky.Check("session_changed");
                WindowsPolicy.CheckLease(DirectoryPath, cancel, false);
            });
            return new { stop_pressed = true };
        }
        Require(command == "submit", "invalid_request");
        var app = Target(true);
        Composer snapshot = null;
        string baseline = null;
        readResult = readResult && input.ContainsKey("fixture") && false.Equals(input["fixture"]);
        WindowsPolicy.Submit(Field("text"), delegate {
            bool firstRead = snapshot == null;
            if (!firstRead) Thread.Sleep(150);
            snapshot = Inspect(sky, firstRead && readResult);
            if (firstRead && readResult) baseline = WindowsPolicy.Fingerprint(snapshot.ResultText);
            return snapshot;
        }, delegate {
            sky.Check("session_changed");
            app.Check("target_changed");
            IntPtr foreground = GetForegroundWindow();
            Require(WindowsPolicy.SafeForeground(snapshot, foreground == app.Handle,
                                                 foreground == sky.Handle), "target_not_foreground");
            WindowsPolicy.CheckLease(DirectoryPath, cancel, true);
        });
        return new { submitted = true, pid = sky.Pid, session = sky.Key, baseline = baseline };
    }

    [MTAThread]
    private static void Main(string[] args)
    {
        var json = new JavaScriptSerializer { MaxJsonLength = 65536 };
        object result;
        try
        {
            Require(args.Length == 1, "invalid_request");
            using (var reader = new StreamReader(Console.OpenStandardInput(), Encoding.UTF8))
                input = json.Deserialize<Record>(reader.ReadToEnd());
            result = Run(args[0]);
        }
        catch (Blocked err) { result = new { error = err.Message }; }
        catch (Exception) { result = new { error = "uia_access_failed" }; }
        // The opt-in result label is the only UI text returned to the bridge.
        using (var writer = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)))
            writer.Write(json.Serialize(result));
    }
}
