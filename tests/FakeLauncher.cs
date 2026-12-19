using System;
using System.Drawing;
using System.Windows.Forms;

// Local UIA integration test double. No task execution, recording or forwarding.
internal sealed class FakeLauncher : Form
{
    private readonly TextBox editor = new TextBox {
        AccessibleName = "Instructions", Left = 20, Top = 50, Width = 420, MaxLength = 8192
    };
    private readonly Button send = new Button {
        Text = "Send", AccessibleName = "Send", Left = 290, Top = 92, Width = 150, Height = 36
    };
    private readonly Label working = new Label {
        Text = "Working", AccessibleName = "Working", Left = 20, Top = 100, AutoSize = true
    };
    private readonly Button stop = new Button {
        Text = "Stop Skydive", AccessibleName = "Stop Skydive",
        Left = 290, Top = 92, Width = 150, Height = 36
    };
    private readonly Timer finish = new Timer { Interval = 2000 };
    private readonly Timer lifetime = new Timer { Interval = 75000 };

    // Let the test target take focus even if this form takes longer to load.
    protected override bool ShowWithoutActivation { get { return true; } }

    private FakeLauncher()
    {
        Text = "Bridge UIA test launcher";
        ClientSize = new Size(460, 150);
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        Controls.AddRange(new Control[] {
            new Label { Text = "Instructions", Left = 20, Top = 20, AutoSize = true },
            editor, send, working, stop
        });
        ResetLauncher();
        send.Click += delegate {
            if (!send.Visible || !editor.Text.Contains("SKY-SIM-")) return;
            bool hold = editor.Text.Contains("SKY-SIM-HOLD");
            editor.Clear();
            editor.ReadOnly = true;
            send.Visible = false;
            working.Visible = stop.Visible = true;
            if (!hold) finish.Start();
        };
        stop.Click += delegate { ResetLauncher(); };
        finish.Tick += delegate { ResetLauncher(); };
        lifetime.Tick += delegate { Close(); };
        lifetime.Start();
    }

    private void ResetLauncher()
    {
        finish.Stop();
        editor.Clear();
        editor.ReadOnly = false;
        working.Visible = stop.Visible = false;
        send.Visible = true;
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            finish.Dispose();
            lifetime.Dispose();
        }
        base.Dispose(disposing);
    }

    [STAThread]
    private static void Main()
    {
        Application.EnableVisualStyles();
        using (var launcher = new FakeLauncher())
            Application.Run(launcher);
    }
}
