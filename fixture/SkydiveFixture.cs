using System;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using System.Windows.Forms;

// Independent live-test target. Only the caller knows the expected code.
internal static class SkydiveFixture
{
    [STAThread]
    private static int Main(string[] args)
    {
        if (args.Length != 1) return 64;
        try
        {
            var dir = new DirectoryInfo(args[0]);
            if (!dir.Exists || (dir.Attributes & FileAttributes.ReparsePoint) != 0 ||
                dir.GetFileSystemInfos().Length != 0) return 64;
            var owner = dir.GetAccessControl(AccessControlSections.Owner)
                           .GetOwner(typeof(SecurityIdentifier));
            using (var user = WindowsIdentity.GetCurrent())
                if (!owner.Equals(user.User)) return 64;

            Application.EnableVisualStyles();
            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
            ShowTestWindow(dir.FullName);
            return 0;
        }
        catch (IOException) { return 1; }
        catch (UnauthorizedAccessException) { return 1; }
    }

    private static void ShowTestWindow(string directory)
    {
        using (var window = new Form())
        using (var timer = new Timer { Interval = 200 })
        using (var font = new Font("Segoe UI", 12))
        {
            window.Text = "Skydive Bridge - Windows test window";
            window.StartPosition = FormStartPosition.CenterScreen;
            window.FormBorderStyle = FormBorderStyle.FixedDialog;
            window.MaximizeBox = false;
            window.Font = font;
            window.ClientSize = new Size(450, 226);
            window.AutoScaleDimensions = new SizeF(96, 96);
            window.AutoScaleMode = AutoScaleMode.Dpi;

            var label = new Label { Text = "Test code", AutoSize = true, Left = 28, Top = 24 };
            var field = new TextBox {
                AccessibleName = "Test code", MaxLength = 12, TabIndex = 0,
                Left = 28, Top = 56, Width = 394
            };
            var verify = new Button {
                Text = "Verify", TabIndex = 1, Left = 28, Top = 104, Width = 394, Height = 46
            };
            var status = new Label {
                Text = "Waiting for input", AutoSize = true, Left = 28, Top = 170
            };
            window.Controls.AddRange(new Control[] { label, field, verify, status });

            verify.Click += delegate {
                var value = field.Text;
                if (!Regex.IsMatch(value, @"\ASKY-(?:[A-F0-9]{6}|[A-F0-9]{8})\z"))
                {
                    status.Text = "Check the test code";
                    return;
                }

                // Never log keystrokes or overwrite an earlier receipt.
                verify.Enabled = false;
                field.ReadOnly = true;
                var receipt = new JavaScriptSerializer().Serialize(new {
                    timestamp = DateTime.UtcNow.ToString("o", CultureInfo.InvariantCulture),
                    value = value
                });
                var temp = Path.Combine(directory, "result.tmp");
                using (var file = File.Open(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                using (var writer = new StreamWriter(file, new UTF8Encoding(false)))
                    writer.Write(receipt);
                File.Move(temp, Path.Combine(directory, "result.json"));
                status.Text = "Received " + value;
            };

            var lifetime = Stopwatch.StartNew();
            timer.Tick += delegate {
                if (lifetime.Elapsed.TotalSeconds >= 120 || !Directory.Exists(directory) ||
                    File.Exists(Path.Combine(directory, "quit"))) window.Close();
            };
            window.Shown += delegate {
                field.Focus();
                File.Open(Path.Combine(directory, "events.jsonl"), FileMode.CreateNew).Dispose();
                timer.Start();
            };
            Application.Run(window);
        }
    }
}
