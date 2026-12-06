using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading;
using System.Windows.Forms;

internal sealed class JobSearchLauncher : Form
{
    private const string AppMutex = @"Local\JobSearchWorkspace";
    private readonly string appRoot = AppDomain.CurrentDomain.BaseDirectory;
    private readonly string dataHome = Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"), "Job Search");
    private readonly Label status = new Label { AutoSize = true, MaximumSize = new Size(370, 0) };
    private readonly Button demo = new Button { Text = "Try Demo", AutoSize = true };
    private readonly Button workspace = new Button { Text = "Open Workspace", AutoSize = true };
    private Process backend;
    private bool runningDemo;
    private bool ready;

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
        Font = SystemFonts.MessageBoxFont;
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition = FormStartPosition.CenterScreen;
        AutoScaleMode = AutoScaleMode.Font;
        AutoSize = true;
        AutoSizeMode = AutoSizeMode.GrowAndShrink;
        MaximizeBox = false;
        FormBorderStyle = FormBorderStyle.FixedSingle;
        var layout = new FlowLayoutPanel
        {
            AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Dock = DockStyle.Fill,
            FlowDirection = FlowDirection.TopDown, WrapContents = false, Padding = new Padding(18)
        };
        layout.Controls.Add(new Label
        {
            Text = "Explore with fictional jobs or open your personal workspace.",
            AutoSize = true, MaximumSize = new Size(370, 0), Margin = new Padding(3, 3, 3, 10)
        });
        var actions = new FlowLayoutPanel { AutoSize = true, WrapContents = false };
        actions.Controls.Add(demo);
        actions.Controls.Add(workspace);
        layout.Controls.Add(actions);
        layout.Controls.Add(status);
        Controls.Add(layout);
        AcceptButton = demo;
        demo.Click += (sender, e) => StartBackend(true);
        workspace.Click += (sender, e) => StartBackend(false);
        FormClosing += (sender, e) => StopBackend();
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
