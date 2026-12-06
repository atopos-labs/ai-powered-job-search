using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

internal sealed class JobSearchLauncher : Form
{
    private const string AppMutex = @"Local\JobSearchWorkspace";
    private readonly string appRoot = AppDomain.CurrentDomain.BaseDirectory;
    private readonly string dataHome = Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"), "Job Search");
    private static readonly Color Canvas = Color.FromArgb(247, 248, 251);
    private static readonly Color Ink = Color.FromArgb(22, 35, 60);
    private static readonly Color Muted = Color.FromArgb(75, 91, 116);
    private static readonly Color Line = Color.FromArgb(204, 214, 228);
    private static readonly Color Blue = Color.FromArgb(30, 78, 140);
    private readonly Label status = new Label { AutoSize = true, MaximumSize = new Size(350, 0) };
    private readonly Button demo = CreateButton("Try Demo", true);
    private readonly Button workspace = CreateButton("Open Workspace", false);
    private Process backend;
    private bool runningDemo;
    private bool ready;

    [DllImport("user32.dll")]
    private static extern bool SetProcessDPIAware();

    [STAThread]
    private static void Main(string[] args)
    {
        bool ownsMutex;
        using (var mutex = new Mutex(true, AppMutex, out ownsMutex))
        {
            if (!ownsMutex)
            {
                MessageBox.Show("Job Search is already open. Use its window on the taskbar.", "Job Search");
                return;
            }
            SetProcessDPIAware();
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var window = new JobSearchLauncher())
            {
                if (args.Length == 1 && (args[0] == "--demo" || args[0] == "--workspace"))
                    window.Shown += (sender, e) => window.StartBackend(args[0] == "--demo");
                Application.Run(window);
            }
        }
    }

    private JobSearchLauncher()
    {
        Text = "Job Search";
        Font = new Font("Segoe UI", 10f);
        BackColor = Canvas;
        ForeColor = Ink;
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition = FormStartPosition.CenterScreen;
        AutoScaleDimensions = new SizeF(96f, 96f);
        AutoScaleMode = AutoScaleMode.Dpi;
        AutoSize = true;
        AutoSizeMode = AutoSizeMode.GrowAndShrink;
        MaximizeBox = false;
        FormBorderStyle = FormBorderStyle.FixedSingle;
        var layout = new FlowLayoutPanel
        {
            AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Dock = DockStyle.Fill,
            FlowDirection = FlowDirection.TopDown, WrapContents = false, Padding = new Padding(28, 24, 28, 22)
        };
        var brand = new FlowLayoutPanel
        {
            AutoSize = true, WrapContents = false, Margin = new Padding(0, 0, 0, 24)
        };
        var logo = new PictureBox
        {
            Size = new Size(46, 46), SizeMode = PictureBoxSizeMode.Zoom,
            Margin = new Padding(0, 0, 12, 0)
        };
        using (var source = Image.FromFile(Path.Combine(appRoot, "app", "extension", "icons", "compass-128.png")))
            logo.Image = new Bitmap(source);
        brand.Controls.Add(logo);
        brand.Controls.Add(new Label
        {
            Text = "Job Search", AutoSize = true, Font = new Font(Font.FontFamily, 22f, FontStyle.Bold),
            Margin = new Padding(0, 1, 0, 0)
        });
        layout.Controls.Add(brand);
        AddAction(layout, demo, "Explore five fictional jobs. No setup needed.");
        AddAction(layout, workspace, "Open your profile, saved jobs, and applications.");
        layout.Controls.Add(new Panel { Size = new Size(352, 1), BackColor = Line, Margin = new Padding(0, 0, 0, 12) });
        status.Margin = Padding.Empty;
        status.ForeColor = Muted;
        status.MinimumSize = new Size(0, 24);
        status.Text = "Choose a workspace to open it in your browser.";
        layout.Controls.Add(status);
        Controls.Add(layout);
        AcceptButton = demo;
        demo.Click += (sender, e) => StartBackend(true);
        workspace.Click += (sender, e) => StartBackend(false);
        FormClosing += (sender, e) => StopBackend();
    }

    private static Button CreateButton(string text, bool primary)
    {
        var button = new Button
        {
            Text = text, Size = new Size(352, 43), Margin = Padding.Empty, FlatStyle = FlatStyle.Flat,
            Font = new Font("Segoe UI", 10f, FontStyle.Bold), UseVisualStyleBackColor = false,
            Cursor = Cursors.Hand, BackColor = primary ? Blue : Color.White,
            ForeColor = primary ? Color.White : Ink
        };
        button.FlatAppearance.BorderColor = primary ? Blue : Line;
        button.FlatAppearance.MouseOverBackColor = primary ? Color.FromArgb(26, 67, 119) : Color.FromArgb(238, 241, 247);
        button.FlatAppearance.MouseDownBackColor = primary ? Color.FromArgb(24, 53, 93) : Color.FromArgb(226, 234, 249);
        return button;
    }

    private static void AddAction(FlowLayoutPanel layout, Button button, string description)
    {
        button.AccessibleDescription = description;
        layout.Controls.Add(button);
        layout.Controls.Add(new Label
        {
            Text = description, AutoSize = true, ForeColor = Muted, Margin = new Padding(0, 6, 0, 16)
        });
    }

    private void StartBackend(bool demoMode)
    {
        if (ready && backend != null && !backend.HasExited && runningDemo == demoMode)
        {
            OpenBrowser();
            return;
        }
        StopBackend();
        runningDemo = demoMode;
        var python = Path.Combine(appRoot, "runtime", "python");
        var node = Path.Combine(appRoot, "runtime", "node");
        var app = Path.Combine(appRoot, "app");
        var launch = new ProcessStartInfo(Path.Combine(python, "python.exe"),
            "-m scripts.launcher --desktop --port " + (demoMode ? "8051 --demo" : "8050"))
        {
            WorkingDirectory = app, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true
        };
        launch.EnvironmentVariables["PATH"] = python + ";" + node + ";" + launch.EnvironmentVariables["PATH"];
        var process = new Process { StartInfo = launch, EnableRaisingEvents = true };
        try
        {
            Directory.CreateDirectory(dataHome);
            var log = Path.Combine(dataHome, demoMode ? "demo-startup.log" : "workspace-startup.log");
            File.WriteAllText(log, "");
            process.OutputDataReceived += (sender, e) =>
            {
                if (e.Data != "JOB_SEARCH_READY")
                    return;
                OnUiThread(() =>
                {
                    if (backend != process || process.HasExited)
                        return;
                    ready = true;
                    SetStarting(false, "Keep this window open while using Job Search.");
                    OpenBrowser();
                });
            };
            process.ErrorDataReceived += (sender, e) =>
            {
                if (e.Data != null)
                    try { File.AppendAllText(log, e.Data + Environment.NewLine); } catch (IOException) { }
            };
            process.Exited += (sender, e) => OnUiThread(() =>
            {
                if (backend != process)
                    return;
                backend = null;
                ready = false;
                process.Dispose();
                SetStarting(false, "Job Search stopped. If another copy is open, close it and try again.");
            });
            backend = process;
            SetStarting(true, demoMode ? "Starting the demo…" : "Opening your workspace…");
            process.Start();
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
        }
        catch (Exception error)
        {
            backend = null;
            process.Dispose();
            SetStarting(false, "Could not start Job Search. " + error.Message);
        }
    }

    private void OnUiThread(Action action)
    {
        if (!IsHandleCreated)
            return;
        try { BeginInvoke(action); } catch (InvalidOperationException) { }
    }

    private void SetStarting(bool starting, string message)
    {
        demo.Enabled = workspace.Enabled = !starting;
        status.Text = message;
    }

    private void OpenBrowser()
    {
        if (Environment.GetEnvironmentVariable("JOB_SEARCH_NO_BROWSER") == "1")
            return;
        var address = "http://127.0.0.1:" + (runningDemo ? "8051" : "8050");
        try { Process.Start(new ProcessStartInfo(address) { UseShellExecute = true }); }
        catch (System.ComponentModel.Win32Exception) { status.Text = "Open " + address + " in your browser."; }
    }

    private void StopBackend()
    {
        var process = backend;
        backend = null;
        ready = false;
        if (process == null)
            return;
        using (process)
        {
            if (process.HasExited)
                return;
            try { process.StandardInput.Close(); } catch (IOException) { }
            if (!process.WaitForExit(5000) && !process.HasExited)
                process.Kill();
        }
    }
}
