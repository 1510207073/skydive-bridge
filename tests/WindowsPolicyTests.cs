using System;
using System.IO;

// Offline test executable. No UI Automation references or live controls.
internal static class WindowsPolicyTests
{
    static void Check(bool ok, string label)
    {
        if (!ok) throw new Exception(label);
    }

    static void Expect(string code, Action call)
    {
        try { call(); }
        catch (Blocked e)
        {
            Check(e.Message == code, "Expected " + code + ", got " + e.Message);
            return;
        }
        throw new Exception("Missing block: " + code);
    }

    static Composer Ready()
    {
        return new Composer { Value = "", Write = value => { }, SendAvailable = true };
    }

    static void Readiness()
    {
        Check(WindowsPolicy.CanBeTarget(0x50101), "normal form");
        Check(!WindowsPolicy.CanBeTarget(0x08080088), "non-activating IME window");
        Check(WindowsPolicy.CanBeTarget(0x00000080), "activatable tool window counts");
        Check(WindowsPolicy.Matches("Send", "Send", ""), "name");
        Check(WindowsPolicy.Matches("id:send", "Other", "send"), "automation ID");
        Check(!WindowsPolicy.Matches("Send", "Send now", "Send"), "partial name");
        Check(!WindowsPolicy.Matches("id:send", "id:send", "SEND"), "ID case");
        Check(!WindowsPolicy.Matches("id:", "", ""), "empty ID");
        Check(!WindowsPolicy.Matches(" ", " ", ""), "blank selector");

        var ui = Ready();
        Check(WindowsPolicy.SafeForeground(ui, true, false), "target initially focused");
        ui.EditorFocused = true;
        Check(!WindowsPolicy.SafeForeground(ui, false, true), "target required before write");
        ui.Value = "task";
        Check(WindowsPolicy.SafeForeground(ui, false, true), "SetValue focused launcher editor");
        Check(!WindowsPolicy.SafeForeground(ui, false, false), "other app took focus");
        ui.EditorFocused = false;
        Check(!WindowsPolicy.SafeForeground(ui, false, true), "focus left launcher editor");
        ui.Value = "";
        Check(ui.Reason() == null, "send may be disabled before typing");
        ui.Write = value => { throw new Exception("unexpected write"); };
        Action submit = () => WindowsPolicy.Submit("task", () => ui, () => { });
        ui.Voice = true;
        Expect("skydive_busy", submit);
        ui.Voice = false;
        ui.Working = true;
        Expect("skydive_busy", submit);
        ui.Working = false;
        ui.Value = " ";
        Expect("existing_draft", submit);
        ui.Value = null;
        Expect("skydive_editor_unavailable", submit);
        ui.Value = "";
        ui.SendAvailable = false;
        Expect("send_button_unavailable", submit);
        ui.Write = null;
        Expect("skydive_editor_unavailable", submit);
    }

    static void Submission()
    {
        var before = Ready();
        var after = Ready();
        string trace = "";
        bool written = false;
        int cancelAt = 0;
        before.Write = value => { trace += "W"; written = true; after.Value = value; };
        after.Send = () => trace += "S";
        Action submit = () => {
            int guards = 0;
            written = false;
            trace = "";
            WindowsPolicy.Submit("task", () => {
                trace += "R";
                return written ? after : before;
            }, () => {
                trace += "G";
                if (++guards == cancelAt) throw new Blocked("cancelled_before_submit");
            });
        };
        submit();
        Check(trace == "RGWRGS" && after.Value == "task", "read and guard each action");
        cancelAt = 1;
        Expect("cancelled_before_submit", submit);
        Check(trace == "RG", "no write");
        cancelAt = 2;
        Expect("cancelled_before_submit", submit);
        Check(trace == "RGWRG" && after.Value == "task", "no send or clearing");
        cancelAt = 0;
        after.Send = () => { trace += "S"; throw new InvalidOperationException(); };
        Expect("submission_unknown", submit);
        Check(trace == "RGWRGS", "no retry");
        after.Send = null;
        Expect("send_button_unavailable", submit);
        after.Voice = true;
        Expect("draft_changed_not_submitted", submit);
        after.Voice = false;
        before.Write = value => { written = true; after.Value = "edited"; };
        Expect("draft_changed_not_submitted", submit);
        Check(after.Value == "edited", "preserve user edit");
    }

    static void Stopping()
    {
        var ui = Ready();
        string trace = "";
        Action stop = () => WindowsPolicy.Stop(ui, () => trace += "G");
        ui.Working = true;
        Expect("no_active_task", stop);
        ui.Stop = () => trace += "S";
        ui.Working = false;
        Expect("no_active_task", stop);
        ui.Working = true;
        ui.Voice = true;
        Expect("manual_takeover", stop);
        ui.Voice = false;
        ui.Value = "manual";
        Expect("manual_takeover", stop);
        ui.Value = "";
        Expect("session_changed", () => WindowsPolicy.Stop(ui,
            () => { throw new Blocked("session_changed"); }));
        stop();
        Check(trace == "GS", "only the guarded stop was sent");
        ui.Stop = () => { trace += "S"; throw new InvalidOperationException(); };
        try { stop(); throw new Exception("stop failure swallowed"); }
        catch (InvalidOperationException) { Check(trace == "GSGS", "no stop retry"); }
    }

    static void Results()
    {
        string old = WindowsPolicy.Fingerprint("previous answer");
        Check(WindowsPolicy.NewResult(old, "previous answer") == null, "stale result");
        Check(WindowsPolicy.NewResult(old, null) == null, "no result label");
        Check(WindowsPolicy.NewResult(null, "new") == null, "missing baseline");
        Check(WindowsPolicy.NewResult(old, new string('x', 2001)) == null, "result limit");
        Check(WindowsPolicy.NewResult(old, "新回复") == "新回复", "changed label");
    }

    static void Lease()
    {
        string dir = Path.Combine(Path.GetTempPath(), "sky-test-" + Guid.NewGuid().ToString("N"));
        string file = Path.Combine(dir, "desktop.lock");
        const string id = "0123456789abcdef01234567";
        string signal = Path.Combine(dir, "cancel-" + id);
        Action check = () => WindowsPolicy.CheckLease(dir, signal, true);
        Directory.CreateDirectory(dir);
        try
        {
            File.WriteAllText(file, id + "\n");
            Expect("missing_job", check);
            File.WriteAllText(file, id);
            check();
            File.WriteAllText(signal, "");
            Expect("cancelled_before_submit", check);
            WindowsPolicy.CheckLease(dir, signal, false);
            File.WriteAllText(file, new string('b', 24));
            Expect("session_changed", check);
            Expect("session_changed", () => WindowsPolicy.CheckLease(dir, signal, false));
        }
        finally
        {
            File.Delete(signal);
            File.Delete(file);
            Directory.Delete(dir);
        }
    }

    static int Main()
    {
        try
        {
            Readiness();
            Submission();
            Stopping();
            Results();
            Lease();
            Console.WriteLine("Windows policy tests passed.");
            return 0;
        }
        catch (Exception e)
        {
            Console.Error.WriteLine(e);
            return 1;
        }
    }
}
