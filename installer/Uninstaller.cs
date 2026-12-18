using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Desinstalador — Editor PDF AA Santos")]
[assembly: AssemblyDescription("Remove o Editor PDF AA Santos do computador")]
[assembly: AssemblyCompany("AA Santos")]
[assembly: AssemblyProduct("Editor PDF AA Santos")]

namespace EditorPdfAASantosInstaller
{
    internal static class UninstallerProgram
    {
        [DllImport("shell32.dll")]
        private static extern void SHChangeNotify(int wEventId, int uFlags, IntPtr dwItem1, IntPtr dwItem2);

        [STAThread]
        private static int Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            bool silent = false;
            bool skipRegistry = false;
            string targetDir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location) ?? "";

            foreach (string arg in args)
            {
                if (string.Equals(arg, "--silent", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(arg, "/S", StringComparison.OrdinalIgnoreCase))
                {
                    silent = true;
                }
                else if (string.Equals(arg, "--no-registry", StringComparison.OrdinalIgnoreCase))
                {
                    skipRegistry = true;
                }
                else if (arg.StartsWith("--dir=", StringComparison.OrdinalIgnoreCase))
                {
                    targetDir = arg.Substring(6).Trim('"');
                }
            }

            if (!silent)
            {
                DialogResult ans = MessageBox.Show(
                    "Deseja realmente desinstalar o Editor PDF AA Santos deste computador?\n\n" +
                    "(Seus documentos PDF salvos não serão afetados.)",
                    "Desinstalar — Editor PDF AA Santos",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Question
                );
                if (ans != DialogResult.Yes)
                {
                    return 0;
                }
            }

            try
            {
                foreach (Process proc in Process.GetProcessesByName("Editor PDF AA Santos"))
                {
                    try
                    {
                        proc.CloseMainWindow();
                        if (!proc.WaitForExit(1500))
                        {
                            proc.Kill();
                            proc.WaitForExit(1500);
                        }
                    }
                    catch { }
                }

                if (!skipRegistry)
                {
                    RemoveShortcut(Path.Combine(
                        Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
                        "Editor PDF AA Santos.lnk"));

                    string startMenuFolder = Path.Combine(
                        Environment.GetFolderPath(Environment.SpecialFolder.Programs),
                        "Editor PDF AA Santos");
                    if (Directory.Exists(startMenuFolder))
                    {
                        try { Directory.Delete(startMenuFolder, true); } catch { }
                    }
                    RemoveShortcut(Path.Combine(
                        Environment.GetFolderPath(Environment.SpecialFolder.Programs),
                        "Editor PDF AA Santos.lnk"));

                    CleanupRegistry();
                    try { SHChangeNotify(0x08000000, 0, IntPtr.Zero, IntPtr.Zero); } catch { }
                }

                string selfPath = Path.GetFullPath(Assembly.GetExecutingAssembly().Location);
                if (!string.IsNullOrEmpty(targetDir) && Directory.Exists(targetDir))
                {
                    foreach (string file in Directory.GetFiles(targetDir, "*", SearchOption.AllDirectories))
                    {
                        if (string.Equals(Path.GetFullPath(file), selfPath, StringComparison.OrdinalIgnoreCase))
                            continue;
                        try
                        {
                            File.SetAttributes(file, FileAttributes.Normal);
                            File.Delete(file);
                        }
                        catch { }
                    }

                    string[] dirs = Directory.GetDirectories(targetDir, "*", SearchOption.AllDirectories);
                    Array.Sort(dirs, (a, b) => b.Length.CompareTo(a.Length));
                    foreach (string d in dirs)
                    {
                        try { Directory.Delete(d, true); } catch { }
                    }

                    bool selfInsideTarget = selfPath.StartsWith(
                        Path.GetFullPath(targetDir).TrimEnd('\\') + "\\",
                        StringComparison.OrdinalIgnoreCase);

                    if (selfInsideTarget)
                    {
                        ProcessStartInfo psi = new ProcessStartInfo("cmd.exe",
                            "/C ping 127.0.0.1 -n 2 > nul & rmdir /S /Q \"" + targetDir + "\"")
                        {
                            CreateNoWindow = true,
                            UseShellExecute = false,
                            WindowStyle = ProcessWindowStyle.Hidden
                        };
                        try { Process.Start(psi); } catch { }
                    }
                    else
                    {
                        try { Directory.Delete(targetDir, true); } catch { }
                    }
                }

                if (!silent)
                {
                    MessageBox.Show(
                        "O Editor PDF AA Santos foi removido com sucesso.",
                        "Desinstalação Concluída",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Information
                    );
                }
                return 0;
            }
            catch (Exception ex)
            {
                if (!silent)
                {
                    MessageBox.Show(
                        "Ocorreu um erro durante a desinstalação:\n" + ex.Message,
                        "Erro ao Desinstalar",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                }
                return 1;
            }
        }

        private static void RemoveShortcut(string path)
        {
            try
            {
                if (File.Exists(path))
                    File.Delete(path);
            }
            catch { }
        }

        private static void CleanupRegistry()
        {
            string[] subKeys = new[]
            {
                @"Software\Microsoft\Windows\CurrentVersion\Uninstall\EditorPDFAASantos",
                @"Software\Classes\Applications\Editor PDF AA Santos.exe",
                @"Software\Classes\EditorPDFAASantos.PDF",
                @"Software\Classes\EditorPDFAASantos.OFX",
                @"Software\Classes\SystemFileAssociations\.pdf\shell\EditorPDFAASantos",
                @"Software\Classes\SystemFileAssociations\.ofx\shell\EditorPDFAASantos",
                @"Software\Classes\SystemFileAssociations\.qfx\shell\EditorPDFAASantos",
            };
            foreach (string sk in subKeys)
            {
                try { Registry.CurrentUser.DeleteSubKeyTree(sk, false); } catch { }
            }
            string[,] openWithPairs = new string[,]
            {
                { @"Software\Classes\.pdf\OpenWithProgids", "EditorPDFAASantos.PDF" },
                { @"Software\Classes\.ofx\OpenWithProgids", "EditorPDFAASantos.OFX" },
                { @"Software\Classes\.qfx\OpenWithProgids", "EditorPDFAASantos.OFX" },
            };
            for (int i = 0; i < openWithPairs.GetLength(0); i++)
            {
                try
                {
                    using (RegistryKey k = Registry.CurrentUser.OpenSubKey(openWithPairs[i, 0], true))
                    {
                        if (k != null)
                            k.DeleteValue(openWithPairs[i, 1], false);
                    }
                }
                catch { }
            }
        }
    }
}
