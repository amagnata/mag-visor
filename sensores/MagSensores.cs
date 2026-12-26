// Reads hardware sensors with LibreHardwareMonitor and answers each local connection with one JSON document.
// It runs by itself so that only this small part needs administrator rights.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.Versioning;
using System.Security.Principal;
using System.Text;
using System.Threading;
using LibreHardwareMonitor.Hardware;

[assembly: TargetFramework(".NETFramework,Version=v4.7.2")]

static class MagSensores
{
    const int IdleAfterSeconds = 15;
    static volatile string json = "{\"ready\":false,\"sensors\":[]}";
    static long lastRequest = DateTime.UtcNow.Ticks;

    static int Main(string[] args)
    {
        AppDomain.CurrentDomain.AssemblyResolve += (sender, wanted) =>
        {
            string path = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, new AssemblyName(wanted.Name).Name + ".dll");
            return File.Exists(path) ? Assembly.LoadFrom(path) : null;
        };
        int port = args.Length > 0 ? int.Parse(args[0]) : 47653;
        var listener = new TcpListener(IPAddress.Loopback, port);
        listener.ExclusiveAddressUse = true;
        try { listener.Start(); }
        catch (SocketException) { return 2; }
        new Thread(Measure) { IsBackground = true }.Start();
        new Thread(CountFrames) { IsBackground = true }.Start();
        while (true)
        {
            try
            {
                using (TcpClient client = listener.AcceptTcpClient())
                {
                    Interlocked.Exchange(ref lastRequest, DateTime.UtcNow.Ticks);
                    client.SendTimeout = 1000;
                    byte[] data = Encoding.UTF8.GetBytes(json);
                    client.GetStream().Write(data, 0, data.Length);
                }
            }
            catch (IOException) { }
            catch (SocketException) { Thread.Sleep(100); }
        }
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    static void Measure()
    {
        bool admin = false;
        try { admin = new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator); }
        catch (Exception) { }
        Computer computer = null;
        while (true)
        {
            try
            {
                if (computer == null)
                {
                    var opened = new Computer
                    {
                        IsCpuEnabled = true, IsGpuEnabled = true, IsMotherboardEnabled = true, IsMemoryEnabled = true,
                        IsStorageEnabled = true, IsControllerEnabled = true, IsBatteryEnabled = true
                    };
                    opened.Open();
                    computer = opened;
                }
                var parts = new List<string>();
                foreach (IHardware hardware in computer.Hardware) Collect(hardware, hardware, parts);
                json = "{\"ready\":true,\"admin\":" + (admin ? "true" : "false") + ",\"fps\":" + Rates() + ",\"sensors\":[" + string.Join(",", parts.ToArray()) + "]}";
            }
            catch (Exception error)
            {
                json = "{\"ready\":false,\"error\":" + Quote(error.GetType().Name + ": " + error.Message) + ",\"sensors\":[]}";
                Thread.Sleep(4000);
            }
            do Thread.Sleep(1000);
            while (Unused());
        }
    }

    static bool Unused()
    {
        return DateTime.UtcNow.Ticks - Interlocked.Read(ref lastRequest) > TimeSpan.FromSeconds(IdleAfterSeconds).Ticks;
    }

    // Presentation times of the last second for each process and swap chain, reported by PresentMon.
    static readonly Dictionary<string, Queue<long>> frames = new Dictionary<string, Queue<long>>();

    static string Rates()
    {
        var best = new Dictionary<string, int>();
        long oldest = DateTime.UtcNow.Ticks - TimeSpan.TicksPerSecond;
        lock (frames)
        {
            foreach (string key in new List<string>(frames.Keys))
            {
                Queue<long> times = frames[key];
                while (times.Count > 0 && times.Peek() < oldest) times.Dequeue();
                if (times.Count == 0) { frames.Remove(key); continue; }
                string pid = key.Substring(0, key.IndexOf(' '));
                int count;
                if (!best.TryGetValue(pid, out count) || times.Count > count) best[pid] = times.Count;
            }
        }
        var parts = new List<string>();
        foreach (var pair in best) parts.Add("\"" + pair.Key + "\":" + pair.Value);
        return "{" + string.Join(",", parts.ToArray()) + "}";
    }

    static void CountFrames()
    {
        string tool = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "PresentMon.exe");
        while (File.Exists(tool))
        {
            if (Unused()) { Thread.Sleep(1000); continue; }
            try
            {
                var start = new ProcessStartInfo(tool, "--output_stdout --no_console_stats --v1_metrics --session_name MAG-FPS --stop_existing_session")
                    { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true };
                using (Process process = Process.Start(start))
                {
                    int pid = -1, chain = -1;
                    string line;
                    while ((line = process.StandardOutput.ReadLine()) != null)
                    {
                        string[] cells = line.Split(',');
                        if (pid < 0)
                        {
                            pid = Array.IndexOf(cells, "ProcessID");
                            chain = Array.IndexOf(cells, "SwapChainAddress");
                            continue;
                        }
                        if (chain < 0 || cells.Length <= Math.Max(pid, chain)) continue;
                        int number;
                        if (!int.TryParse(cells[pid], out number)) continue;
                        string key = number + " " + cells[chain];
                        lock (frames)
                        {
                            Queue<long> times;
                            if (!frames.TryGetValue(key, out times)) frames[key] = times = new Queue<long>();
                            times.Enqueue(DateTime.UtcNow.Ticks);
                            if (times.Count > 2000) times.Dequeue();
                        }
                        if (Unused()) { process.Kill(); break; }
                    }
                }
            }
            catch (Exception) { }
            Thread.Sleep(30000);
        }
    }

    static void Collect(IHardware root, IHardware hardware, List<string> parts)
    {
        try { hardware.Update(); }
        catch (Exception) { return; }
        foreach (ISensor sensor in hardware.Sensors)
        {
            if (!sensor.Value.HasValue || float.IsNaN(sensor.Value.Value) || float.IsInfinity(sensor.Value.Value)) continue;
            parts.Add("{\"id\":" + Quote(sensor.Identifier.ToString()) + ",\"kind\":" + Quote(root.HardwareType.ToString())
                + ",\"hardware\":" + Quote(hardware.Name) + ",\"type\":" + Quote(sensor.SensorType.ToString())
                + ",\"name\":" + Quote(sensor.Name) + ",\"value\":" + sensor.Value.Value.ToString("R", CultureInfo.InvariantCulture) + "}");
        }
        foreach (IHardware sub in hardware.SubHardware) Collect(root, sub, parts);
    }

    static string Quote(string text)
    {
        var result = new StringBuilder("\"");
        foreach (char c in text ?? "")
        {
            if (c == '"' || c == '\\') result.Append('\\').Append(c);
            else if (c < ' ') result.Append("\\u").Append(((int)c).ToString("x4"));
            else result.Append(c);
        }
        return result.Append('"').ToString();
    }
}
