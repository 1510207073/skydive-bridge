using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

// No UIA references here. Offline tests use the same gates with fake controls.
internal sealed class Blocked : Exception
{
    internal Blocked(string code) : base(code) { }
}

internal sealed class Composer
{
    internal string Value;                  // null when the value is unavailable
    internal Action<string> Write;
    internal bool SendAvailable;           // may be disabled until the draft is set
    internal Action Send;
    internal bool Working;
    internal bool Voice;
    internal Action Stop;
    internal string ResultText { get; set; }
    internal bool EditorFocused { get; set; }

    internal bool Draft { get { return !String.IsNullOrEmpty(Value); } }

    internal string Reason()
    {
        if (Voice || Working) return "skydive_busy";
        if (Draft) return "existing_draft";
        if (Value == null || Write == null) return "skydive_editor_unavailable";
        if (!SendAvailable) return "send_button_unavailable";
        return null;
    }
}

internal static class WindowsPolicy
{
    // IMEs can add a visible status window to the target process. Such a
    // window cannot be the foreground app the user wants to operate.
    internal static bool CanBeTarget(int extendedStyle)
    {
        const int WS_EX_NOACTIVATE = 0x08000000;
        return (extendedStyle & WS_EX_NOACTIVATE) == 0;
    }

    internal static bool SafeForeground(Composer current, bool atTarget, bool atLauncher)
    {
        // SetValue may activate the verified launcher and focus its editor.
        // Submit checks the draft is empty before writing and exact afterwards.
        return atTarget || (atLauncher && current.Draft && current.EditorFocused);
    }

    // Keep the previous response inside the native process, even when the
    // configured label contains an unrelated message before submission.
    internal static string Fingerprint(string text)
    {
        using (var hash = SHA256.Create())
            return Convert.ToBase64String(hash.ComputeHash(Encoding.UTF8.GetBytes(text ?? "")));
    }

    internal static string NewResult(string baseline, string text)
    {
        if (String.IsNullOrEmpty(baseline) || String.IsNullOrWhiteSpace(text) ||
            text.Length > 2000 || baseline == Fingerprint(text)) return null;
        return text;
    }

    internal static void Require(bool ok, string code)
    {
        if (!ok) throw new Blocked(code);
    }

    internal static bool Matches(string selector, string name, string automationId)
    {
        if (String.IsNullOrWhiteSpace(selector)) return false;
        if (selector.StartsWith("id:", StringComparison.Ordinal))
            return selector.Length > 3 && automationId == selector.Substring(3);
        return name == selector;
    }

    // Windows locks a separate guard byte. The Python server publishes only
    // the random lease id here, and deletes the matching signal after the job.
    internal static void CheckLease(string directory, string supplied, bool submitting)
    {
        string job;
        using (var file = new FileStream(Path.Combine(directory, "desktop.lock"),
                                         FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
        using (var reader = new StreamReader(file, Encoding.ASCII, false))
            job = reader.ReadToEnd();
        Require(Regex.IsMatch(job, @"\A[0-9a-f]{24}\z"), "missing_job");
        var signal = Path.Combine(directory, "cancel-" + job);
        Require(String.Equals(supplied, signal, StringComparison.OrdinalIgnoreCase),
                "session_changed");
        if (submitting) Require(!File.Exists(signal), "cancelled_before_submit");
    }

    internal static void Submit(string text, Func<Composer> read, Action guard)
    {
        Require(!String.IsNullOrWhiteSpace(text) && Encoding.UTF8.GetByteCount(text) < 8192,
                "invalid_request");
        var before = read();
        string reason = before.Reason();
        if (reason != null) throw new Blocked(reason);
        guard();
        before.Write(text);

        // Re-resolve controls after a UI refresh. On any disagreement leave
        // the draft alone. Never clear a user's edit or fall back to Enter.
        var after = read();
        Require(!after.Working && !after.Voice && after.Value == text && after.Write != null,
                "draft_changed_not_submitted");
        Require(after.SendAvailable && after.Send != null, "send_button_unavailable");
        guard();
        try { after.Send(); }
        catch (Blocked) { throw; }
        catch (Exception) { throw new Blocked("submission_unknown"); }
    }

    internal static void Stop(Composer current, Action guard)
    {
        Require(!current.Voice && !current.Draft, "manual_takeover");
        Require(current.Working && current.Stop != null, "no_active_task");
        guard();
        current.Stop();
    }
}
