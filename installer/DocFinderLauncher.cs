using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("DocFinder")]
[assembly: AssemblyProduct("DocFinder")]
[assembly: AssemblyDescription("DocFinder AI 文档搜索")]
[assembly: AssemblyVersion("3.0.0.0")]
[assembly: AssemblyFileVersion("3.0.0.0")]

namespace DocFinderLauncher
{
    internal static class Program
    {
        [DllImport("user32.dll", CharSet = CharSet.Unicode)]
        private static extern int MessageBoxW(IntPtr hWnd, string text, string caption, uint type);

        private const uint MB_OK = 0x00000000;
        private const uint MB_ICONERROR = 0x00000010;

        [STAThread]
        private static int Main(string[] args)
        {
            bool hostTray = args.Length == 0;
            if (hostTray && SendTrayCommand("show"))
            {
                return 0;
            }

            string installDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\', '/');
            string mainPy = Path.Combine(installDir, "app", "main.py");
            if (!File.Exists(mainPy))
            {
                mainPy = Path.Combine(installDir, "main.py");
            }
            if (!File.Exists(mainPy))
            {
                MessageBoxW(
                    IntPtr.Zero,
                    "找不到 DocFinder 主程序脚本：\n" + mainPy + "\n\n请重新安装 DocFinder。",
                    "DocFinder 启动失败",
                    MB_OK | MB_ICONERROR
                );
                return 2;
            }

            bool waitExit = false;
            for (int i = 0; i < args.Length; i++)
            {
                if (string.Equals(args[i], "--cleanup", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(args[i], "--sync", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(args[i], "--scan", StringComparison.OrdinalIgnoreCase))
                {
                    waitExit = true;
                    break;
                }
            }

            string pythonExe = FindPythonExecutable(installDir, preferWindowless: !waitExit);
            if (string.IsNullOrEmpty(pythonExe))
            {
                MessageBoxW(
                    IntPtr.Zero,
                    "未找到可用的 Python 3.10 及以上运行环境。\n\n" +
                    "请重新运行 DocFinder 安装包并勾选「内置 Python 运行环境」，" +
                    "或在系统中安装 Python 3.10+ 并加入 PATH。",
                    "DocFinder 需要 Python 运行环境",
                    MB_OK | MB_ICONERROR
                );
                return 3;
            }

            var argList = new List<string>();
            argList.Add("-X");
            argList.Add("utf8");
            argList.Add(mainPy);
            argList.AddRange(args);

            var psi = new ProcessStartInfo
            {
                FileName = pythonExe,
                Arguments = BuildCommandLine(argList),
                WorkingDirectory = Path.GetDirectoryName(mainPy) ?? installDir,
                UseShellExecute = false,
                CreateNoWindow = true,
            };

            // 隔离内置 Python 的 PYTHONHOME/PYTHONPATH 干扰
            if (pythonExe.StartsWith(Path.Combine(installDir, "runtime", "python"), StringComparison.OrdinalIgnoreCase))
            {
                psi.EnvironmentVariables.Remove("PYTHONHOME");
                psi.EnvironmentVariables.Remove("PYTHONPATH");
            }

            try
            {
                if (hostTray)
                {
                    psi.EnvironmentVariables["DOCFINDER_HOST_TRAY"] = "1";
                    return RunWithTray(psi, installDir);
                }

                using (Process proc = Process.Start(psi))
                {
                    if (proc == null)
                    {
                        return 1;
                    }
                    if (waitExit)
                    {
                        proc.WaitForExit();
                        return proc.ExitCode;
                    }
                    return 0;
                }
            }
            catch (Exception ex)
            {
                MessageBoxW(
                    IntPtr.Zero,
                    "无法启动 DocFinder：\n" + ex.Message,
                    "DocFinder 启动失败",
                    MB_OK | MB_ICONERROR
                );
                return 1;
            }
        }

        private static int RunWithTray(ProcessStartInfo startInfo, string installDir)
        {
            using (var context = new ApplicationContext())
            using (var dispatcher = new Control())
            using (var icon = new Icon(Path.Combine(installDir, "docfinder.ico")))
            using (var menu = new ContextMenuStrip())
            using (var tray = new NotifyIcon())
            using (var child = new Process { StartInfo = startInfo, EnableRaisingEvents = true })
            {
                Action show = () => SendTrayCommand("show");
                menu.Items.Add("打开主界面", null, (sender, args) => show());
                menu.Items.Add("退出", null, (sender, args) => StopChild(child));
                tray.Icon = icon;
                tray.Text = "DocFinder · 左键搜索 / 右键菜单";
                tray.ContextMenuStrip = menu;
                tray.MouseClick += (sender, args) =>
                {
                    if (args.Button == MouseButtons.Left) show();
                };
                tray.MouseDoubleClick += (sender, args) =>
                {
                    if (args.Button == MouseButtons.Left) show();
                };

                // Process.Exited runs off the UI thread, including when Python exits during startup.
                IntPtr handle = dispatcher.Handle;
                child.Exited += (sender, args) => dispatcher.BeginInvoke(new Action(context.ExitThread));
                if (!child.Start())
                {
                    return 1;
                }
                tray.Visible = true;
                Application.Run(context);
                return child.ExitCode;
            }
        }

        private static void StopChild(Process child)
        {
            if (child.HasExited) return;

            var elapsed = Stopwatch.StartNew();
            SendTrayCommand("quit");
            if (child.WaitForExit(Math.Max(0, 2000 - (int)elapsed.ElapsedMilliseconds)))
            {
                return;
            }

            try
            {
                child.Kill();
            }
            catch (InvalidOperationException)
            {
                if (!child.HasExited) throw;
            }
            catch (System.ComponentModel.Win32Exception ex)
            {
                if (!child.HasExited)
                {
                    MessageBoxW(IntPtr.Zero, ex.Message, "DocFinder 退出失败", MB_OK | MB_ICONERROR);
                }
            }
        }

        private static bool SendTrayCommand(string command)
        {
            try
            {
                using (var client = new TcpClient(AddressFamily.InterNetwork))
                {
                    var pending = client.BeginConnect(IPAddress.Loopback, 48922, null, null);
                    using (var signal = pending.AsyncWaitHandle)
                    {
                        if (!signal.WaitOne(300)) return false;
                        client.EndConnect(pending);
                    }

                    using (NetworkStream stream = client.GetStream())
                    {
                        stream.WriteTimeout = 300;
                        stream.ReadTimeout = 300;
                        byte[] request = Encoding.ASCII.GetBytes(command + "\n");
                        stream.Write(request, 0, request.Length);
                        client.Client.Shutdown(SocketShutdown.Send);
                        if (command == "quit") return true;

                        foreach (char expected in "ok\n")
                        {
                            if (stream.ReadByte() != expected) return false;
                        }
                        return true;
                    }
                }
            }
            catch (SocketException)
            {
                return false;
            }
            catch (IOException)
            {
                return false;
            }
        }

        private static string FindPythonExecutable(string installDir, bool preferWindowless)
        {
            // 1. 优先使用安装包内置的 {app}\runtime\python
            string bundledDir = Path.Combine(installDir, "runtime", "python");
            string bundled = PickFromDirectory(bundledDir, preferWindowless);
            if (!string.IsNullOrEmpty(bundled))
            {
                return bundled;
            }

            // 2. 回退查找系统 PATH 中 Python >= 3.10
            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
            foreach (string rawDir in pathEnv.Split(Path.PathSeparator))
            {
                string dir = rawDir.Trim().Trim('"');
                if (string.IsNullOrEmpty(dir) || !Directory.Exists(dir))
                {
                    continue;
                }
                string candidate = PickFromDirectory(dir, preferWindowless);
                if (!string.IsNullOrEmpty(candidate) && IsPython310OrNewer(dir, candidate))
                {
                    return candidate;
                }
            }

            // 3. 回退查询 Windows PythonCore 注册表（3.10 及以上）
            foreach (RegistryKey hive in new[] { Registry.CurrentUser, Registry.LocalMachine })
            {
                string found = FindPythonInRegistry(hive, preferWindowless);
                if (!string.IsNullOrEmpty(found))
                {
                    return found;
                }
            }

            return null;
        }

        private static string PickFromDirectory(string dir, bool preferWindowless)
        {
            if (string.IsNullOrEmpty(dir) || !Directory.Exists(dir))
            {
                return null;
            }
            string first = Path.Combine(dir, preferWindowless ? "pythonw.exe" : "python.exe");
            string second = Path.Combine(dir, preferWindowless ? "python.exe" : "pythonw.exe");
            if (File.Exists(first)) return first;
            if (File.Exists(second)) return second;
            return null;
        }

        private static bool IsPython310OrNewer(string dir, string exePath)
        {
            // 快速跳过 WindowsApps 商店占位符
            if (exePath.IndexOf("WindowsApps", StringComparison.OrdinalIgnoreCase) >= 0)
            {
                return false;
            }
            // 快速判断同目录 python3XX.dll
            try
            {
                foreach (string dll in Directory.GetFiles(dir, "python3*.dll"))
                {
                    string name = Path.GetFileNameWithoutExtension(dll).ToLowerInvariant();
                    if (name.StartsWith("python3") && name.Length > 7)
                    {
                        int minor;
                        if (int.TryParse(name.Substring(7), out minor) && minor >= 10)
                        {
                            return true;
                        }
                    }
                }
            }
            catch
            {
            }

            // 回退执行 python.exe --version
            string cli = Path.Combine(dir, "python.exe");
            if (!File.Exists(cli))
            {
                return false;
            }
            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = cli,
                    Arguments = "-c \"import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)\"",
                    UseShellExecute = false,
                    CreateNoWindow = true,
                };
                using (Process p = Process.Start(psi))
                {
                    if (p != null && p.WaitForExit(3000))
                    {
                        return p.ExitCode == 0;
                    }
                }
            }
            catch
            {
            }
            return false;
        }

        private static string FindPythonInRegistry(RegistryKey hive, bool preferWindowless)
        {
            try
            {
                using (RegistryKey core = hive.OpenSubKey(@"Software\Python\PythonCore"))
                {
                    if (core == null) return null;
                    string[] versions = core.GetSubKeyNames();
                    Array.Sort(versions, StringComparer.OrdinalIgnoreCase);
                    Array.Reverse(versions);
                    foreach (string ver in versions)
                    {
                        if (!IsVersionAtLeast310(ver)) continue;
                        using (RegistryKey ip = core.OpenSubKey(ver + @"\InstallPath"))
                        {
                            if (ip == null) continue;
                            string dir = ip.GetValue(null) as string;
                            string picked = PickFromDirectory(dir, preferWindowless);
                            if (!string.IsNullOrEmpty(picked))
                            {
                                return picked;
                            }
                        }
                    }
                }
            }
            catch
            {
            }
            return null;
        }

        private static bool IsVersionAtLeast310(string ver)
        {
            if (string.IsNullOrEmpty(ver)) return false;
            string clean = ver.Split('-')[0];
            string[] parts = clean.Split('.');
            if (parts.Length < 2) return false;
            int major, minor;
            return int.TryParse(parts[0], out major)
                && int.TryParse(parts[1], out minor)
                && (major > 3 || (major == 3 && minor >= 10));
        }

        private static string BuildCommandLine(IEnumerable<string> arguments)
        {
            var sb = new StringBuilder();
            bool first = true;
            foreach (string arg in arguments)
            {
                if (!first) sb.Append(' ');
                first = false;
                sb.Append(QuoteArgument(arg));
            }
            return sb.ToString();
        }

        private static string QuoteArgument(string arg)
        {
            if (string.IsNullOrEmpty(arg)) return "\"\"";
            bool needsQuotes = false;
            for (int i = 0; i < arg.Length; i++)
            {
                char c = arg[i];
                if (char.IsWhiteSpace(c) || c == '"')
                {
                    needsQuotes = true;
                    break;
                }
            }
            if (!needsQuotes) return arg;

            var sb = new StringBuilder();
            sb.Append('"');
            int backslashes = 0;
            for (int i = 0; i < arg.Length; i++)
            {
                char c = arg[i];
                if (c == '\\')
                {
                    backslashes++;
                }
                else if (c == '"')
                {
                    sb.Append('\\', backslashes * 2 + 1);
                    sb.Append('"');
                    backslashes = 0;
                }
                else
                {
                    if (backslashes > 0)
                    {
                        sb.Append('\\', backslashes);
                        backslashes = 0;
                    }
                    sb.Append(c);
                }
            }
            if (backslashes > 0)
            {
                sb.Append('\\', backslashes * 2);
            }
            sb.Append('"');
            return sb.ToString();
        }
    }
}
