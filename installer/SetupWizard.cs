using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Instalador — Editor PDF AA Santos")]
[assembly: AssemblyDescription("Instalador oficial do Editor PDF AA Santos (100% Offline e Sem Limites)")]
[assembly: AssemblyCompany("AA Santos")]
[assembly: AssemblyProduct("Editor PDF AA Santos")]

namespace EditorPdfAASantosInstaller
{
    /// <summary>
    /// Stream de leitura limitada que permite abrir o pacote ZIP anexado ao final do próprio .exe
    /// diretamente do disco, sem copiar centenas de MB para arquivos temporários ou memória RAM.
    /// </summary>
    internal sealed class BoundedReadStream : Stream
    {
        private readonly Stream _inner;
        private readonly long _start;
        private readonly long _length;
        private long _pos;

        public BoundedReadStream(Stream inner, long start, long length)
        {
            _inner = inner;
            _start = start;
            _length = length;
            _pos = 0;
            _inner.Seek(_start, SeekOrigin.Begin);
        }

        public override bool CanRead { get { return true; } }
        public override bool CanSeek { get { return true; } }
        public override bool CanWrite { get { return false; } }
        public override long Length { get { return _length; } }

        public override long Position
        {
            get { return _pos; }
            set { Seek(value, SeekOrigin.Begin); }
        }

        public override void Flush() { }

        public override int Read(byte[] buffer, int offset, int count)
        {
            long remaining = _length - _pos;
            if (remaining <= 0)
                return 0;
            if (count > remaining)
                count = (int)remaining;
            _inner.Seek(_start + _pos, SeekOrigin.Begin);
            int read = _inner.Read(buffer, offset, count);
            _pos += read;
            return read;
        }

        public override long Seek(long offset, SeekOrigin origin)
        {
            long target = _pos;
            if (origin == SeekOrigin.Begin)
                target = offset;
            else if (origin == SeekOrigin.Current)
                target = _pos + offset;
            else if (origin == SeekOrigin.End)
                target = _length + offset;

            if (target < 0)
                target = 0;
            if (target > _length)
                target = _length;

            _pos = target;
            _inner.Seek(_start + _pos, SeekOrigin.Begin);
            return _pos;
        }

        public override void SetLength(long value) { throw new NotSupportedException(); }
        public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
    }

    internal static class InstallerCore
    {
        public const string AppName = "Editor PDF AA Santos";
        public const string AppExeName = "Editor PDF AA Santos.exe";
        public const string UninstallerExeName = "Desinstalar Editor PDF AA Santos.exe";
        public const string AppVersion = BuildMeta.AppVersion;
        public const string MagicFooter = "EDPDSETUP1"; // 10 bytes ASCII

        [DllImport("shell32.dll")]
        private static extern void SHChangeNotify(int wEventId, int uFlags, IntPtr dwItem1, IntPtr dwItem2);

        public static string GetDefaultInstallDir()
        {
            string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            return Path.Combine(localAppData, "Programs", AppName);
        }

        public static bool TryLocatePayload(string exePath, out long offset, out long length)
        {
            offset = 0;
            length = 0;
            using (FileStream fs = new FileStream(exePath, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                if (fs.Length < 32)
                    return false;
                fs.Seek(-26, SeekOrigin.End);
                byte[] footer = new byte[26];
                int n = fs.Read(footer, 0, 26);
                if (n != 26)
                    return false;

                string magic = Encoding.ASCII.GetString(footer, 16, 10);
                if (magic != MagicFooter)
                    return false;

                offset = BitConverter.ToInt64(footer, 0);
                length = BitConverter.ToInt64(footer, 8);
                if (offset <= 0 || length <= 0 || offset + length + 26 > fs.Length)
                    return false;
                return true;
            }
        }

        public static int VerifyPayload(string exePath)
        {
            long off, len;
            if (!TryLocatePayload(exePath, out off, out len))
                return 2;

            using (FileStream fs = new FileStream(exePath, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (BoundedReadStream bs = new BoundedReadStream(fs, off, len))
            using (ZipArchive zip = new ZipArchive(bs, ZipArchiveMode.Read, false))
            {
                bool foundMainExe = false;
                bool foundUninstaller = false;
                foreach (ZipArchiveEntry entry in zip.Entries)
                {
                    if (string.Equals(entry.FullName, AppExeName, StringComparison.OrdinalIgnoreCase))
                        foundMainExe = true;
                    if (string.Equals(entry.FullName, UninstallerExeName, StringComparison.OrdinalIgnoreCase))
                        foundUninstaller = true;
                }
                return (zip.Entries.Count > 50 && foundMainExe && foundUninstaller) ? 0 : 3;
            }
        }

        public static void PerformInstall(
            string selfExePath,
            string installDir,
            bool createDesktopShortcut,
            bool createStartMenuShortcut,
            bool associatePdfFiles,
            bool writeRegistry,
            Action<int, int, string> onProgress)
        {
            long off, len;
            if (!TryLocatePayload(selfExePath, out off, out len))
            {
                throw new InvalidOperationException("Pacote de instalação interno não encontrado ou corrompido.");
            }

            foreach (Process proc in Process.GetProcessesByName(AppName))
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

            Directory.CreateDirectory(installDir);
            string fullRoot = Path.GetFullPath(installDir).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            long totalBytesExtracted = 0;

            using (FileStream fs = new FileStream(selfExePath, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (BoundedReadStream bs = new BoundedReadStream(fs, off, len))
            using (ZipArchive zip = new ZipArchive(bs, ZipArchiveMode.Read, false))
            {
                int total = Math.Max(1, zip.Entries.Count);
                byte[] buffer = new byte[65536];
                int idx = 0;

                foreach (ZipArchiveEntry entry in zip.Entries)
                {
                    idx++;
                    string relPath = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                    if (string.IsNullOrEmpty(relPath))
                        continue;

                    string destPath = Path.GetFullPath(Path.Combine(installDir, relPath));
                    if (!destPath.StartsWith(fullRoot, StringComparison.OrdinalIgnoreCase))
                        continue;

                    if (entry.FullName.EndsWith("/") || entry.FullName.EndsWith("\\"))
                    {
                        Directory.CreateDirectory(destPath);
                        continue;
                    }

                    string parentDir = Path.GetDirectoryName(destPath);
                    if (!string.IsNullOrEmpty(parentDir))
                        Directory.CreateDirectory(parentDir);

                    using (Stream entryStream = entry.Open())
                    using (FileStream outStream = new FileStream(destPath, FileMode.Create, FileAccess.Write, FileShare.None))
                    {
                        int read;
                        while ((read = entryStream.Read(buffer, 0, buffer.Length)) > 0)
                        {
                            outStream.Write(buffer, 0, read);
                            totalBytesExtracted += read;
                        }
                    }

                    if (onProgress != null && (idx == 1 || idx == total || idx % 15 == 0))
                    {
                        onProgress(idx, total, entry.Name);
                    }
                }
            }

            string installedExe = Path.Combine(installDir, AppExeName);
            string uninstallerExe = Path.Combine(installDir, UninstallerExeName);

            if (createDesktopShortcut)
            {
                string desktopLnk = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
                    AppName + ".lnk");
                CreateWindowsShortcut(desktopLnk, installedExe, installDir, "Abrir o " + AppName);
            }

            if (createStartMenuShortcut)
            {
                string startFolder = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.Programs),
                    AppName);
                Directory.CreateDirectory(startFolder);
                CreateWindowsShortcut(
                    Path.Combine(startFolder, AppName + ".lnk"),
                    installedExe,
                    installDir,
                    "Abrir o " + AppName);
                if (File.Exists(uninstallerExe))
                {
                    CreateWindowsShortcut(
                        Path.Combine(startFolder, "Desinstalar " + AppName + ".lnk"),
                        uninstallerExe,
                        installDir,
                        "Desinstalar o " + AppName);
                }
            }

            if (writeRegistry)
            {
                int sizeKb = (int)Math.Max(1024, totalBytesExtracted / 1024);
                RegisterUninstaller(installDir, installedExe, uninstallerExe, sizeKb);
                if (associatePdfFiles)
                {
                    RegisterPdfAssociation(installedExe);
                }
                try { SHChangeNotify(0x08000000, 0, IntPtr.Zero, IntPtr.Zero); } catch { }
            }
        }

        private static void CreateWindowsShortcut(string lnkPath, string targetExe, string workDir, string description)
        {
            try
            {
                Type shellType = Type.GetTypeFromProgID("WScript.Shell");
                if (shellType == null)
                    return;
                object shell = Activator.CreateInstance(shellType);
                object shortcut = shellType.InvokeMember(
                    "CreateShortcut",
                    BindingFlags.InvokeMethod,
                    null,
                    shell,
                    new object[] { lnkPath });

                Type scType = shortcut.GetType();
                scType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, shortcut, new object[] { targetExe });
                scType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, shortcut, new object[] { workDir });
                scType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, shortcut, new object[] { targetExe + ",0" });
                scType.InvokeMember("Description", BindingFlags.SetProperty, null, shortcut, new object[] { description });
                scType.InvokeMember("Save", BindingFlags.InvokeMethod, null, shortcut, null);
            }
            catch { }
        }

        private static void RegisterUninstaller(string installDir, string installedExe, string uninstallerExe, int estimatedSizeKb)
        {
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(@"Software\Microsoft\Windows\CurrentVersion\Uninstall\EditorPDFAASantos"))
            {
                if (key == null)
                    return;
                key.SetValue("DisplayName", AppName, RegistryValueKind.String);
                key.SetValue("DisplayVersion", AppVersion, RegistryValueKind.String);
                key.SetValue("Publisher", "AA Santos", RegistryValueKind.String);
                key.SetValue("DisplayIcon", "\"" + installedExe + "\",0", RegistryValueKind.String);
                key.SetValue("InstallLocation", installDir, RegistryValueKind.String);
                key.SetValue("UninstallString", "\"" + uninstallerExe + "\"", RegistryValueKind.String);
                key.SetValue("QuietUninstallString", "\"" + uninstallerExe + "\" --silent", RegistryValueKind.String);
                key.SetValue("InstallDate", DateTime.Now.ToString("yyyyMMdd"), RegistryValueKind.String);
                key.SetValue("NoModify", 1, RegistryValueKind.DWord);
                key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                key.SetValue("EstimatedSize", estimatedSizeKb, RegistryValueKind.DWord);
            }
        }

        private static void RegisterPdfAssociation(string installedExe)
        {
            string openCmd = "\"" + installedExe + "\" \"%1\"";
            string iconSpec = "\"" + installedExe + "\",0";
            string exeName = Path.GetFileName(installedExe);

            // Registro de aplicação no menu "Abrir com..." do Windows 10/11 para .pdf, .ofx e .qfx
            using (RegistryKey appKey = Registry.CurrentUser.CreateSubKey(@"Software\Classes\Applications\" + exeName))
            {
                if (appKey != null)
                {
                    appKey.SetValue("FriendlyAppName", AppName, RegistryValueKind.String);
                    using (RegistryKey di = appKey.CreateSubKey("DefaultIcon"))
                    {
                        if (di != null) di.SetValue("", iconSpec, RegistryValueKind.String);
                    }
                    using (RegistryKey st = appKey.CreateSubKey("SupportedTypes"))
                    {
                        if (st != null)
                        {
                            st.SetValue(".pdf", "", RegistryValueKind.String);
                            st.SetValue(".ofx", "", RegistryValueKind.String);
                            st.SetValue(".qfx", "", RegistryValueKind.String);
                        }
                    }
                    using (RegistryKey cmd = appKey.CreateSubKey(@"shell\open\command"))
                    {
                        if (cmd != null) cmd.SetValue("", openCmd, RegistryValueKind.String);
                    }
                }
            }

            // Associação .pdf
            using (RegistryKey progId = Registry.CurrentUser.CreateSubKey(@"Software\Classes\EditorPDFAASantos.PDF"))
            {
                if (progId != null)
                {
                    progId.SetValue("", "Documento PDF — " + AppName, RegistryValueKind.String);
                    using (RegistryKey di = progId.CreateSubKey("DefaultIcon"))
                    {
                        if (di != null) di.SetValue("", iconSpec, RegistryValueKind.String);
                    }
                    using (RegistryKey cmd = progId.CreateSubKey(@"shell\open\command"))
                    {
                        if (cmd != null) cmd.SetValue("", openCmd, RegistryValueKind.String);
                    }
                }
            }

            using (RegistryKey ow = Registry.CurrentUser.CreateSubKey(@"Software\Classes\.pdf\OpenWithProgids"))
            {
                if (ow != null)
                {
                    ow.SetValue("EditorPDFAASantos.PDF", "", RegistryValueKind.String);
                }
            }

            using (RegistryKey verb = Registry.CurrentUser.CreateSubKey(@"Software\Classes\SystemFileAssociations\.pdf\shell\EditorPDFAASantos"))
            {
                if (verb != null)
                {
                    verb.SetValue("", "Abrir com " + AppName, RegistryValueKind.String);
                    verb.SetValue("Icon", iconSpec, RegistryValueKind.String);
                    using (RegistryKey cmd = verb.CreateSubKey("command"))
                    {
                        if (cmd != null) cmd.SetValue("", openCmd, RegistryValueKind.String);
                    }
                }
            }

            // Associação .ofx e .qfx (Extrato Bancário OFX)
            using (RegistryKey progOfx = Registry.CurrentUser.CreateSubKey(@"Software\Classes\EditorPDFAASantos.OFX"))
            {
                if (progOfx != null)
                {
                    progOfx.SetValue("", "Extrato Bancário OFX — " + AppName, RegistryValueKind.String);
                    using (RegistryKey di = progOfx.CreateSubKey("DefaultIcon"))
                    {
                        if (di != null) di.SetValue("", iconSpec, RegistryValueKind.String);
                    }
                    using (RegistryKey cmd = progOfx.CreateSubKey(@"shell\open\command"))
                    {
                        if (cmd != null) cmd.SetValue("", openCmd, RegistryValueKind.String);
                    }
                }
            }

            foreach (string ext in new[] { ".ofx", ".qfx" })
            {
                using (RegistryKey ow = Registry.CurrentUser.CreateSubKey(@"Software\Classes\" + ext + @"\OpenWithProgids"))
                {
                    if (ow != null)
                    {
                        ow.SetValue("EditorPDFAASantos.OFX", "", RegistryValueKind.String);
                    }
                }
                using (RegistryKey verb = Registry.CurrentUser.CreateSubKey(@"Software\Classes\SystemFileAssociations\" + ext + @"\shell\EditorPDFAASantos"))
                {
                    if (verb != null)
                    {
                        verb.SetValue("", "Abrir com " + AppName, RegistryValueKind.String);
                        verb.SetValue("Icon", iconSpec, RegistryValueKind.String);
                        using (RegistryKey cmd = verb.CreateSubKey("command"))
                        {
                            if (cmd != null) cmd.SetValue("", openCmd, RegistryValueKind.String);
                        }
                    }
                }
            }
        }
    }

    internal sealed class SetupWizardForm : Form
    {
        private readonly string _selfExe;
        private readonly Panel _panelOptions;
        private readonly Panel _panelProgress;
        private readonly Panel _panelFinish;

        private readonly TextBox _txtDir;
        private readonly CheckBox _chkDesktop;
        private readonly CheckBox _chkStartMenu;
        private readonly CheckBox _chkAssocPdf;
        private readonly CheckBox _chkLaunchNow;

        private readonly ProgressBar _progressBar;
        private readonly Label _lblPct;
        private readonly Label _lblCurrentFile;

        private readonly Button _btnPrimary;
        private readonly Button _btnCancel;

        private int _stage = 0; // 0 = opções, 1 = instalando, 2 = concluído
        private string _installedDir = "";
        private readonly bool _autoUpdateMode;
        private readonly bool _relaunchAfterUpdate;
        private readonly int _waitPid;

        public SetupWizardForm(
            string selfExe,
            bool autoUpdateMode = false,
            string initialDir = "",
            int waitPid = 0,
            bool relaunchAfterUpdate = false)
        {
            _selfExe = selfExe;
            _autoUpdateMode = autoUpdateMode;
            _waitPid = waitPid;
            _relaunchAfterUpdate = relaunchAfterUpdate;

            Text = (autoUpdateMode ? "Atualizando — " : "Instalador — ") + InstallerCore.AppName + " v" + InstallerCore.AppVersion;
            ClientSize = new Size(600, 424);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.White;
            Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);

            try
            {
                Icon assocIcon = Icon.ExtractAssociatedIcon(selfExe);
                if (assocIcon != null)
                    Icon = assocIcon;
            }
            catch { }

            // Faixa superior laranja corporativa
            Panel topAccent = new Panel
            {
                Dock = DockStyle.Top,
                Height = 5,
                BackColor = Color.FromArgb(234, 88, 12)
            };

            // Cabeçalho branco clean
            Panel header = new Panel
            {
                Dock = DockStyle.Top,
                Height = 86,
                BackColor = Color.White
            };

            PictureBox picLogo = new PictureBox
            {
                Location = new Point(24, 17),
                Size = new Size(52, 52),
                SizeMode = PictureBoxSizeMode.Zoom
            };
            if (Icon != null)
                picLogo.Image = Icon.ToBitmap();
            header.Controls.Add(picLogo);

            Label lblTitle = new Label
            {
                Text = InstallerCore.AppName,
                Font = new Font("Segoe UI", 15f, FontStyle.Bold),
                ForeColor = Color.FromArgb(28, 25, 23),
                AutoSize = true,
                Location = new Point(90, 17)
            };
            header.Controls.Add(lblTitle);

            Label lblSubtitle = new Label
            {
                Text = "Versão " + InstallerCore.AppVersion + "  •  Edição, Conversão, PDF/A e OCR Offline sem limites",
                Font = new Font("Segoe UI", 9f, FontStyle.Regular),
                ForeColor = Color.FromArgb(194, 65, 12),
                AutoSize = true,
                Location = new Point(92, 48)
            };
            header.Controls.Add(lblSubtitle);

            Panel headerLine = new Panel
            {
                Dock = DockStyle.Bottom,
                Height = 1,
                BackColor = Color.FromArgb(254, 215, 170)
            };
            header.Controls.Add(headerLine);
            Controls.Add(header);
            Controls.Add(topAccent);

            // Rodapé branco com botão laranja primário
            Panel footer = new Panel
            {
                Dock = DockStyle.Bottom,
                Height = 64,
                BackColor = Color.White
            };
            Panel footerLine = new Panel
            {
                Dock = DockStyle.Top,
                Height = 1,
                BackColor = Color.FromArgb(241, 229, 220)
            };
            footer.Controls.Add(footerLine);

            _btnCancel = new Button
            {
                Text = "Cancelar",
                Size = new Size(110, 36),
                Location = new Point(332, 14),
                BackColor = Color.White,
                ForeColor = Color.FromArgb(87, 83, 78),
                FlatStyle = FlatStyle.Flat,
                Cursor = Cursors.Hand
            };
            _btnCancel.FlatAppearance.BorderColor = Color.FromArgb(231, 221, 214);
            _btnCancel.Click += OnCancelClicked;
            footer.Controls.Add(_btnCancel);

            _btnPrimary = new Button
            {
                Text = "Instalar Agora",
                Size = new Size(140, 36),
                Location = new Point(452, 14),
                BackColor = Color.FromArgb(234, 88, 12),
                ForeColor = Color.White,
                Font = new Font("Segoe UI", 9.5f, FontStyle.Bold),
                FlatStyle = FlatStyle.Flat,
                Cursor = Cursors.Hand
            };
            _btnPrimary.FlatAppearance.BorderSize = 0;
            _btnPrimary.Click += OnPrimaryClicked;
            footer.Controls.Add(_btnPrimary);
            Controls.Add(footer);

            // ---------------- PÁGINA 1: OPÇÕES ----------------
            _panelOptions = new Panel
            {
                Location = new Point(0, 91),
                Size = new Size(600, 269),
                BackColor = Color.FromArgb(255, 253, 251)
            };

            Label lblDir = new Label
            {
                Text = "Pasta de destino da instalação:",
                Font = new Font("Segoe UI", 9.5f, FontStyle.Bold),
                ForeColor = Color.FromArgb(41, 37, 36),
                AutoSize = true,
                Location = new Point(28, 22)
            };
            _panelOptions.Controls.Add(lblDir);

            _txtDir = new TextBox
            {
                Text = string.IsNullOrEmpty(initialDir) ? InstallerCore.GetDefaultInstallDir() : initialDir,
                Location = new Point(28, 48),
                Size = new Size(432, 27),
                Font = new Font("Segoe UI", 9.5f)
            };
            _panelOptions.Controls.Add(_txtDir);

            Button btnBrowse = new Button
            {
                Text = "Procurar...",
                Location = new Point(468, 46),
                Size = new Size(104, 29),
                BackColor = Color.White,
                ForeColor = Color.FromArgb(28, 25, 23),
                FlatStyle = FlatStyle.Flat,
                Cursor = Cursors.Hand
            };
            btnBrowse.FlatAppearance.BorderColor = Color.FromArgb(253, 186, 116);
            btnBrowse.Click += OnBrowseClicked;
            _panelOptions.Controls.Add(btnBrowse);

            _chkDesktop = new CheckBox
            {
                Text = "Criar atalho na Área de Trabalho (Desktop)",
                Checked = true,
                AutoSize = true,
                Location = new Point(30, 98),
                ForeColor = Color.FromArgb(28, 25, 23)
            };
            _panelOptions.Controls.Add(_chkDesktop);

            _chkStartMenu = new CheckBox
            {
                Text = "Criar atalhos no Menu Iniciar do Windows",
                Checked = true,
                AutoSize = true,
                Location = new Point(30, 130),
                ForeColor = Color.FromArgb(28, 25, 23)
            };
            _panelOptions.Controls.Add(_chkStartMenu);

            _chkAssocPdf = new CheckBox
            {
                Text = "Registrar \"Abrir com " + InstallerCore.AppName + "\" para arquivos .pdf e .ofx",
                Checked = true,
                AutoSize = true,
                Location = new Point(30, 162),
                ForeColor = Color.FromArgb(28, 25, 23)
            };
            _panelOptions.Controls.Add(_chkAssocPdf);

            Label lblHint = new Label
            {
                Text = "✔ Instalação 100% offline (inclui motores de PDF, PDF/A ISO 19005 e OCR em Português).\n" +
                       "✔ Não exige privilégios de administrador na pasta padrão.",
                Font = new Font("Segoe UI", 8.5f),
                ForeColor = Color.FromArgb(120, 113, 108),
                Location = new Point(28, 206),
                Size = new Size(545, 48)
            };
            _panelOptions.Controls.Add(lblHint);
            Controls.Add(_panelOptions);

            // ---------------- PÁGINA 2: PROGRESSO ----------------
            _panelProgress = new Panel
            {
                Location = new Point(0, 91),
                Size = new Size(600, 269),
                BackColor = Color.FromArgb(255, 253, 251),
                Visible = false
            };

            Label lblInstalling = new Label
            {
                Text = "Instalando o " + InstallerCore.AppName + "...",
                Font = new Font("Segoe UI", 11f, FontStyle.Bold),
                ForeColor = Color.FromArgb(28, 25, 23),
                AutoSize = true,
                Location = new Point(28, 42)
            };
            _panelProgress.Controls.Add(lblInstalling);

            _lblPct = new Label
            {
                Text = "0%",
                Font = new Font("Segoe UI", 10f, FontStyle.Bold),
                ForeColor = Color.FromArgb(234, 88, 12),
                Location = new Point(512, 44),
                Size = new Size(60, 22),
                TextAlign = ContentAlignment.MiddleRight
            };
            _panelProgress.Controls.Add(_lblPct);

            _progressBar = new ProgressBar
            {
                Location = new Point(28, 78),
                Size = new Size(544, 24),
                Minimum = 0,
                Maximum = 1000,
                Value = 0
            };
            _panelProgress.Controls.Add(_progressBar);

            _lblCurrentFile = new Label
            {
                Text = "Preparando arquivos...",
                Font = new Font("Segoe UI", 8.8f),
                ForeColor = Color.FromArgb(120, 113, 108),
                Location = new Point(28, 114),
                Size = new Size(544, 24),
                AutoEllipsis = true
            };
            _panelProgress.Controls.Add(_lblCurrentFile);
            Controls.Add(_panelProgress);

            // ---------------- PÁGINA 3: CONCLUÍDO ----------------
            _panelFinish = new Panel
            {
                Location = new Point(0, 91),
                Size = new Size(600, 269),
                BackColor = Color.FromArgb(255, 253, 251),
                Visible = false
            };

            Label lblDoneTitle = new Label
            {
                Text = "✔  Instalação concluída com sucesso!",
                Font = new Font("Segoe UI", 13f, FontStyle.Bold),
                ForeColor = Color.FromArgb(234, 88, 12),
                AutoSize = true,
                Location = new Point(28, 38)
            };
            _panelFinish.Controls.Add(lblDoneTitle);

            Label lblDoneDesc = new Label
            {
                Text = "O " + InstallerCore.AppName + " foi instalado neste computador com todos os recursos desbloqueados " +
                       "(Edição Direta, PDF/A ISO 19005, Conversão Word/Excel/PPT, OCR em Português e Lote).",
                Font = new Font("Segoe UI", 9.5f),
                ForeColor = Color.FromArgb(68, 64, 60),
                Location = new Point(30, 80),
                Size = new Size(540, 56)
            };
            _panelFinish.Controls.Add(lblDoneDesc);

            _chkLaunchNow = new CheckBox
            {
                Text = "Iniciar o " + InstallerCore.AppName + " agora",
                Checked = true,
                Font = new Font("Segoe UI", 10f, FontStyle.Bold),
                ForeColor = Color.FromArgb(28, 25, 23),
                AutoSize = true,
                Location = new Point(32, 154)
            };
            _panelFinish.Controls.Add(_chkLaunchNow);
            Controls.Add(_panelFinish);
            if (_autoUpdateMode)
            {
                Shown += (s, e) =>
                {
                    string target = _txtDir.Text.Trim();
                    if (string.IsNullOrEmpty(target))
                        target = InstallerCore.GetDefaultInstallDir();
                    StartInstallation(target, true, true, true);
                };
            }
        }

        private void OnBrowseClicked(object sender, EventArgs e)
        {
            using (FolderBrowserDialog dlg = new FolderBrowserDialog())
            {
                dlg.Description = "Escolha a pasta onde o " + InstallerCore.AppName + " será instalado:";
                dlg.SelectedPath = _txtDir.Text;
                if (dlg.ShowDialog(this) == DialogResult.OK && !string.IsNullOrWhiteSpace(dlg.SelectedPath))
                {
                    string picked = dlg.SelectedPath.Trim();
                    if (!picked.EndsWith(InstallerCore.AppName, StringComparison.OrdinalIgnoreCase))
                        picked = Path.Combine(picked, InstallerCore.AppName);
                    _txtDir.Text = picked;
                }
            }
        }

        private void OnCancelClicked(object sender, EventArgs e)
        {
            if (_stage == 1)
                return;
            Close();
        }

        private void OnPrimaryClicked(object sender, EventArgs e)
        {
            if (_stage == 0)
            {
                string dir = _txtDir.Text.Trim();
                if (string.IsNullOrEmpty(dir))
                {
                    MessageBox.Show(this, "Informe uma pasta válida para instalação.", "Instalador", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return;
                }
                StartInstallation(dir, _chkDesktop.Checked, _chkStartMenu.Checked, _chkAssocPdf.Checked);
            }
            else if (_stage == 2)
            {
                if (_chkLaunchNow.Checked)
                {
                    string exe = Path.Combine(_installedDir, InstallerCore.AppExeName);
                    if (File.Exists(exe))
                    {
                        try
                        {
                            ProcessStartInfo psi = new ProcessStartInfo(exe)
                            {
                                WorkingDirectory = _installedDir,
                                UseShellExecute = true
                            };
                            Process.Start(psi);
                        }
                        catch { }
                    }
                }
                Close();
            }
        }

        private void StartInstallation(string dir, bool desktop, bool startMenu, bool assocPdf)
        {
            _stage = 1;
            _installedDir = dir;
            _panelOptions.Visible = false;
            _panelProgress.Visible = true;
            _btnPrimary.Enabled = false;
            _btnCancel.Enabled = false;

            Thread worker = new Thread(() =>
            {
                try
                {
                    if (_waitPid > 0)
                    {
                        try
                        {
                            BeginInvoke((Action)(() =>
                            {
                                _lblCurrentFile.Text = "Aguardando encerramento da versão anterior...";
                            }));
                        }
                        catch { }
                        try
                        {
                            Process oldProc = Process.GetProcessById(_waitPid);
                            if (oldProc != null && !oldProc.HasExited)
                                oldProc.WaitForExit(15000);
                        }
                        catch { }
                        Thread.Sleep(500);
                    }

                    InstallerCore.PerformInstall(
                        _selfExe,
                        dir,
                        desktop,
                        startMenu,
                        assocPdf,
                        true,
                        (curr, total, fileName) =>
                        {
                            int permille = Math.Min(1000, (int)((curr * 1000L) / Math.Max(1, total)));
                            int pct = permille / 10;
                            try
                            {
                                BeginInvoke((Action)(() =>
                                {
                                    _progressBar.Value = permille;
                                    _lblPct.Text = pct + "%";
                                    _lblCurrentFile.Text = (_autoUpdateMode ? "Atualizando: " : "Extraindo: ") + fileName;
                                }));
                            }
                            catch { }
                        });

                    BeginInvoke((Action)(() =>
                    {
                        _stage = 2;
                        if (_autoUpdateMode && _relaunchAfterUpdate)
                        {
                            string exe = Path.Combine(_installedDir, InstallerCore.AppExeName);
                            if (File.Exists(exe))
                            {
                                try
                                {
                                    Process.Start(new ProcessStartInfo(exe)
                                    {
                                        WorkingDirectory = _installedDir,
                                        UseShellExecute = true
                                    });
                                }
                                catch { }
                            }
                            Close();
                            return;
                        }
                        _panelProgress.Visible = false;
                        _panelFinish.Visible = true;
                        _btnCancel.Visible = false;
                        _btnPrimary.Enabled = true;
                        _btnPrimary.Text = "Concluir";
                    }));
                }
                catch (Exception ex)
                {
                    BeginInvoke((Action)(() =>
                    {
                        MessageBox.Show(
                            this,
                            "Não foi possível concluir a instalação:\n\n" + ex.Message,
                            "Erro na Instalação",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Error);
                        _stage = 0;
                        _panelProgress.Visible = false;
                        _panelOptions.Visible = true;
                        _btnPrimary.Enabled = true;
                        _btnCancel.Enabled = true;
                    }));
                }
            });
            worker.IsBackground = true;
            worker.Start();
        }

        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if (_stage == 1 && e.CloseReason == CloseReason.UserClosing)
            {
                e.Cancel = true;
                return;
            }
            base.OnFormClosing(e);
        }
    }

    internal static class SetupProgram
    {
        [STAThread]
        private static int Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            string selfExe = Assembly.GetExecutingAssembly().Location;
            bool verifyOnly = false;
            bool silent = false;
            bool autoUpdate = false;
            bool relaunch = false;
            int waitPid = 0;
            bool createShortcuts = true;
            bool writeRegistry = true;
            string customDir = InstallerCore.GetDefaultInstallDir();

            foreach (string arg in args)
            {
                if (string.Equals(arg, "--verify-payload", StringComparison.OrdinalIgnoreCase))
                    verifyOnly = true;
                else if (string.Equals(arg, "--silent", StringComparison.OrdinalIgnoreCase) ||
                         string.Equals(arg, "/S", StringComparison.OrdinalIgnoreCase))
                    silent = true;
                else if (string.Equals(arg, "--update", StringComparison.OrdinalIgnoreCase))
                    autoUpdate = true;
                else if (string.Equals(arg, "--relaunch", StringComparison.OrdinalIgnoreCase))
                    relaunch = true;
                else if (arg.StartsWith("--wait-pid=", StringComparison.OrdinalIgnoreCase))
                    int.TryParse(arg.Substring(11).Trim(), out waitPid);
                else if (string.Equals(arg, "--no-shortcuts", StringComparison.OrdinalIgnoreCase))
                    createShortcuts = false;
                else if (string.Equals(arg, "--no-registry", StringComparison.OrdinalIgnoreCase))
                    writeRegistry = false;
                else if (arg.StartsWith("--dir=", StringComparison.OrdinalIgnoreCase))
                    customDir = arg.Substring(6).Trim('"');
            }

            if (verifyOnly)
            {
                return InstallerCore.VerifyPayload(selfExe);
            }

            if (silent)
            {
                try
                {
                    if (waitPid > 0)
                    {
                        try
                        {
                            Process oldProc = Process.GetProcessById(waitPid);
                            if (oldProc != null && !oldProc.HasExited)
                                oldProc.WaitForExit(15000);
                        }
                        catch { }
                        Thread.Sleep(500);
                    }
                    InstallerCore.PerformInstall(
                        selfExe,
                        customDir,
                        createShortcuts,
                        createShortcuts,
                        writeRegistry,
                        writeRegistry,
                        null);
                    if (relaunch)
                    {
                        string exe = Path.Combine(customDir, InstallerCore.AppExeName);
                        if (File.Exists(exe))
                        {
                            try
                            {
                                Process.Start(new ProcessStartInfo(exe)
                                {
                                    WorkingDirectory = customDir,
                                    UseShellExecute = true
                                });
                            }
                            catch { }
                        }
                    }
                    return 0;
                }
                catch (Exception ex)
                {
                    Console.Error.WriteLine("Erro na instalacao silenciosa: " + ex.Message);
                    return 1;
                }
            }

            Application.Run(new SetupWizardForm(selfExe, autoUpdate, customDir, waitPid, relaunch));
            return 0;
        }
    }
}
