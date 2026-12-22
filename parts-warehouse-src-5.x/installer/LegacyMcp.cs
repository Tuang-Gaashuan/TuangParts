// Only run for the two pre-relay releases verified by Setup. They wait on a
// blocking stdin read without a shutdown protocol. Never terminate a process.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading;

internal static class LegacyMcp
{
    [DllImport("kernel32.dll")]
    private static extern IntPtr OpenThread(uint access, bool inherit, int id);
    [DllImport("kernel32.dll")]
    private static extern int GetProcessIdOfThread(IntPtr thread);
    [DllImport("kernel32.dll")]
    private static extern bool CancelSynchronousIo(IntPtr thread);
    [DllImport("kernel32.dll")]
    private static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll")]
    private static extern bool GetProcessIoCounters(IntPtr process, out Counters counters);
    [StructLayout(LayoutKind.Sequential)]
    private struct Counters
    {
        public ulong Reads, Writes, Other, ReadBytes, WrittenBytes, OtherBytes;
    }

    private static bool Waiting(Process process, string path, int session, out Counters io)
    {
        io = default(Counters);
        process.Refresh();
        return !process.HasExited && process.SessionId == session &&
               process.MainWindowHandle == IntPtr.Zero &&
               String.Equals(process.MainModule.FileName, path, StringComparison.OrdinalIgnoreCase) &&
               GetProcessIoCounters(process.Handle, out io);
    }

    public static int Main(string[] args)
    {
        if (args.Length != 1) return 1;
        string path = Path.GetFullPath(args[0]);
        int session = Process.GetCurrentProcess().SessionId;
        var pending = new List<Action>();
        foreach (Process p in Process.GetProcessesByName("TuangParts-MCP"))
        {
            try
            {
                Counters before;
                if (!Waiting(p, path, session, out before)) continue;
                TimeSpan cpu = p.TotalProcessorTime;
                ProcessThread main = p.Threads.Cast<ProcessThread>().OrderBy(t => t.StartTime).First();
                if (main.ThreadState != System.Diagnostics.ThreadState.Wait) continue;
                pending.Add(delegate {
                    Counters after;
                    if (!Waiting(p, path, session, out after) || !before.Equals(after) ||
                        cpu != p.TotalProcessorTime || p.HasExited) return;
                    // CancelSynchronousIo requires THREAD_TERMINATE. Also verify thread ownership.
                    IntPtr handle = OpenThread(0x0801, false, main.Id);
                    if (handle == IntPtr.Zero) return;
                    try
                    {
                        if (GetProcessIdOfThread(handle) == p.Id && !p.HasExited &&
                            CancelSynchronousIo(handle)) p.WaitForExit(1000);
                    }
                    finally { CloseHandle(handle); }
                });
            }
            catch (InvalidOperationException) { }
            catch (System.ComponentModel.Win32Exception) { }
        }
        if (pending.Count > 0) Thread.Sleep(1600);
        foreach (var release in pending)
        {
            try { release(); }
            catch (InvalidOperationException) { }
            catch (System.ComponentModel.Win32Exception) { }
        }
        return 0; // Restart Manager still checks any busy or inaccessible processes.
    }
}
