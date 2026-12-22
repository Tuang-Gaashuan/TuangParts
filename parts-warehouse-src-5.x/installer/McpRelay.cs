// Keep the configured stdio endpoint alive without pinning Python or the application.
// Its file version is the relay protocol revision, independent of the desktop version.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Threading;

[assembly: AssemblyTitle("TuangParts 查询连接")]
[assembly: AssemblyProduct("TuangParts MCP Relay")]
[assembly: AssemblyFileVersion("1.0.0.0")]

internal static class McpRelay
{
    private static readonly string App = AppDomain.CurrentDomain.BaseDirectory;
    private static readonly object Sync = new object();
    private static readonly Timer Idle = new Timer(StopIfIdle);
    private static readonly Stopwatch SinceWrite = new Stopwatch();
    private static Process worker;
    private static FileStream lease;
    private const int IdleMs = 3000;

    private static void Start()
    {
        // Setup takes the same file exclusively before checking for locked DLLs.
        // File sharing is enforced by the OS and released even if setup crashes.
        var wait = Stopwatch.StartNew();
        for (;;)
        {
            try
            {
                lease = File.Open(Path.Combine(App, ".tuangparts-mcp.lock"),
                                  FileMode.OpenOrCreate, FileAccess.Read, FileShare.Read);
                break;
            }
            catch (IOException ex)
            {
                if ((ex.HResult & 0xffff) != 32 || wait.ElapsedMilliseconds > 75000) throw;
                Thread.Sleep(100);
            }
        }
        worker = Process.Start(new ProcessStartInfo(Path.Combine(App, "TuangParts-MCP-Worker.exe"), "--mcp")
        {
            UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = App,
            RedirectStandardInput = true
            // stdout and stderr go directly to the client, including large responses.
        });
    }

    private static void Drain()
    {
        try
        {
            if (worker == null) return;
            // EOF lets the worker finish any outstanding request before exiting.
            worker.StandardInput.Close();
            worker.WaitForExit();
        }
        finally
        {
            if (worker != null) worker.Dispose();
            worker = null;
            if (lease != null) lease.Dispose();
            lease = null;
        }
    }

    private static void StopIfIdle(object state)
    {
        lock (Sync)
        {
            // A queued callback may race with the beginning of the next frame.
            if (!SinceWrite.IsRunning) return;
            long remaining = IdleMs - SinceWrite.ElapsedMilliseconds;
            if (remaining > 0) Idle.Change((int)remaining, Timeout.Infinite);
            else Drain();
        }
    }

    public static int Main()
    {
        try
        {
            using (var input = Console.OpenStandardInput())
            {
                var bytes = new byte[16384];
                int n;
                while ((n = input.Read(bytes, 0, bytes.Length)) > 0)
                {
                    lock (Sync)
                    {
                        if (worker == null) Start();
                        worker.StandardInput.BaseStream.Write(bytes, 0, n);
                        worker.StandardInput.BaseStream.Flush();
                        SinceWrite.Reset();
                        if (bytes[n - 1] == 10)
                        {
                            SinceWrite.Start();
                            Idle.Change(IdleMs, Timeout.Infinite);
                        }
                    }
                }
            }
            return 0;
        }
        catch (System.ComponentModel.Win32Exception)
        {
            Console.Error.WriteLine("无法启动本机查料，请确认安装目录中的程序文件完整。");
            return 1;
        }
        catch (IOException)
        {
            Console.Error.WriteLine("TuangParts 查询连接暂时不可用，请在升级完成后重试。");
            return 1;
        }
        finally
        {
            lock (Sync) Drain();
        }
    }
}
