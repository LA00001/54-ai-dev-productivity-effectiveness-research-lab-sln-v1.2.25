using System.Diagnostics;
using System.Net.Http;
using System.Text;
using System.Text.Json;

namespace AIToolEffectivenessLab.Launcher;

internal static class Program
{
    private const string MutexName = "Local\\AIToolEffectivenessLab.Launcher.v1.1";

    [STAThread]
    private static void Main()
    {
        using var mutex = new Mutex(true, MutexName, out var createdNew);
        if (!createdNew)
        {
            MessageBox.Show(
                "Лаунчер уже открыт. Используйте существующее окно.",
                "AI Dev Productivity Effectiveness Research Lab",
                MessageBoxButtons.OK,
                MessageBoxIcon.Information);
            return;
        }

        ApplicationConfiguration.Initialize();
        Application.Run(new LauncherForm());
    }
}

internal sealed class LauncherForm : Form
{
    private const string LauncherBuildVersion = "1.2.25";
    private string _appVersion = LauncherBuildVersion;
    private const string ProjectId = "51-ai-dev-productivity-effectiveness-research-lab";
    private const int Port = 8151;

    private readonly Label _status = new()
    {
        AutoSize = false,
        Dock = DockStyle.Top,
        Height = 84,
        Padding = new Padding(16),
        Text = "Подготовка автоматического запуска…",
        TextAlign = ContentAlignment.MiddleLeft,
        Font = new Font(SystemFonts.MessageBoxFont.FontFamily, 11f, FontStyle.Regular),
    };

    private readonly Button _start = new()
    {
        Text = "Запустить и открыть UI",
        Width = 210,
        Height = 42,
        BackColor = Color.FromArgb(74, 222, 128),
        ForeColor = Color.FromArgb(5, 46, 22),
        FlatStyle = FlatStyle.Flat,
    };

    private readonly Button _open = new()
    {
        Text = "Открыть страницу",
        Width = 160,
        Height = 42,
        Enabled = false,
    };

    private readonly Button _stop = new()
    {
        Text = "Остановить все процессы",
        Width = 220,
        Height = 42,
        Enabled = false,
        BackColor = Color.FromArgb(239, 68, 68),
        ForeColor = Color.White,
        FlatStyle = FlatStyle.Flat,
    };

    private readonly Button _openLogs = new()
    {
        Text = "Логи запуска",
        Width = 150,
        Height = 42,
        Enabled = false,
    };

    private readonly TextBox _log = new()
    {
        Dock = DockStyle.Fill,
        Multiline = true,
        ReadOnly = true,
        ScrollBars = ScrollBars.Vertical,
        Font = new Font(FontFamily.GenericMonospace, 9f),
    };

    private readonly SemaphoreSlim _operationGate = new(1, 1);
    private readonly HttpClient _http = new() { Timeout = TimeSpan.FromSeconds(8) };
    private readonly string _url = $"http://127.0.0.1:{Port}";

    private Process? _server;
    private DirectoryInfo? _projectRoot;
    private string? _launcherLogPath;
    private string? _consoleLogPath;
    private string? _runLogDirectory;
    private string? _runId;
    private string? _stateFilePath;
    private bool _ownsServer;
    private bool _closing;
    private bool _browserOpenedForRun;
    private CancellationTokenSource? _startCancellation;
    private LauncherState _state = LauncherState.Stopped;

    public LauncherForm()
    {
        Text = $"AI Dev Productivity Effectiveness Research Lab v{LauncherBuildVersion}";
        Width = 930;
        Height = 560;
        StartPosition = FormStartPosition.CenterScreen;
        MinimumSize = new Size(780, 430);

        _start.FlatAppearance.BorderSize = 0;
        _stop.FlatAppearance.BorderSize = 0;

        var buttons = new FlowLayoutPanel
        {
            Dock = DockStyle.Top,
            Height = 68,
            Padding = new Padding(12, 11, 12, 10),
            FlowDirection = FlowDirection.LeftToRight,
            WrapContents = false,
        };
        buttons.Controls.AddRange(new Control[] { _start, _open, _stop, _openLogs });

        Controls.Add(_log);
        Controls.Add(buttons);
        Controls.Add(_status);

        _start.Click += async (_, _) => await StartOrRestartAsync();
        _open.Click += (_, _) => OpenBrowser(force: true);
        _stop.Click += async (_, _) => await StopEverythingAsync(userRequested: true);
        _openLogs.Click += (_, _) => OpenRunLogs();
        Shown += async (_, _) => await StartOrRestartAsync();
        FormClosing += OnFormClosing;

        ApplyState(LauncherState.Stopped, "Готов к запуску.");
    }

    private async void OnFormClosing(object? sender, FormClosingEventArgs e)
    {
        if (_closing) return;
        e.Cancel = true;
        _closing = true;
        await StopEverythingAsync(userRequested: false);
        e.Cancel = false;
        BeginInvoke(new Action(Close));
    }

    private async Task StartOrRestartAsync()
    {
        if (!await _operationGate.WaitAsync(0))
        {
            AppendLog("start_ignored operation_already_running");
            return;
        }

        try
        {
            _startCancellation?.Dispose();
            _startCancellation = new CancellationTokenSource();
            var cancellationToken = _startCancellation.Token;
            ApplyState(LauncherState.Starting, "Подготавливаю чистый запуск и освобождаю порт 8151…");
            _projectRoot = FindProjectRoot();
            if (_projectRoot is null)
            {
                ApplyState(LauncherState.Faulted,
                    "Не найден start_ui.py. Откройте 51-ai-dev-productivity-effectiveness-research-lab.sln из корня распакованного проекта.");
                return;
            }

            _appVersion = ReadProjectVersion(_projectRoot.FullName);
            Text = $"AI Dev Productivity Effectiveness Research Lab v{_appVersion}";
            CreateRunLogContext(_projectRoot.FullName);
            AppendLog($"launcher_started launcher_build={LauncherBuildVersion} project_version={_appVersion} run_id={_runId}");

            await StopEverythingInternalAsync(writeFinalStatus: false, releaseAiRuntimes: false);
            _browserOpenedForRun = false;

            var python = await ResolvePythonExecutableAsync(_projectRoot.FullName);
            AppendLog($"python_resolved path={python}");

            var info = new ProcessStartInfo
            {
                FileName = python,
                WorkingDirectory = _projectRoot.FullName,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
            };
            info.ArgumentList.Add(Path.Combine(_projectRoot.FullName, "start_ui.py"));
            info.ArgumentList.Add("--no-browser");
            info.Environment["PYTHONPATH"] = Path.Combine(_projectRoot.FullName, "src");
            info.Environment["AI_TOOL_EFFECTIVENESS_RUN_ID"] = _runId!;
            info.Environment["AI_TOOL_EFFECTIVENESS_RUN_LOG_DIR"] = _runLogDirectory!;
            info.Environment["AI_TOOL_EFFECTIVENESS_APP_VERSION"] = _appVersion;
            var managedHome = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "AIToolEffectivenessResearchLab");
            info.Environment["AI_TOOL_EFFECTIVENESS_AGENT_HOME"] = managedHome;
            info.Environment["AI_TOOL_EFFECTIVENESS_RUNTIME_ROOT"] = Path.Combine(managedHome, "runtime");
            info.Environment["PYTHONUNBUFFERED"] = "1";

            _server = new Process { StartInfo = info, EnableRaisingEvents = true };
            _server.OutputDataReceived += (_, eventArgs) => AppendLog(eventArgs.Data);
            _server.ErrorDataReceived += (_, eventArgs) => AppendLog(eventArgs.Data);
            _server.Exited += (_, _) => BeginInvoke(new Action(OnOwnedServerExited));

            if (!_server.Start())
            {
                throw new InvalidOperationException("Python-сервер не запустился.");
            }

            _ownsServer = true;
            _server.BeginOutputReadLine();
            _server.BeginErrorReadLine();
            WriteServerState(_server.Id, python, _projectRoot.FullName);
            ApplyState(LauncherState.Starting,
                $"Запускаю v{_appVersion}. Страница откроется автоматически после готовности сервера.");

            for (var attempt = 0; attempt < 240; attempt++)
            {
                cancellationToken.ThrowIfCancellationRequested();
                if (_server.HasExited)
                {
                    var exitCode = _server.ExitCode;
                    throw new InvalidOperationException(
                        $"Python-сервер завершился до готовности, код {exitCode}. Откройте логи запуска.");
                }

                var serverInfo = await GetServerInfoAsync();
                if (serverInfo.Reachable &&
                    string.Equals(serverInfo.Project, ProjectId, StringComparison.OrdinalIgnoreCase))
                {
                    if (!string.Equals(serverInfo.Version, _appVersion, StringComparison.OrdinalIgnoreCase))
                    {
                        throw new InvalidOperationException(
                            $"Несовпадение версий: launcher/project v{_appVersion}, server v{serverInfo.Version ?? "unknown"}. " +
                            "Распакуйте сборку в новую папку и запустите её снова.");
                    }

                    AppendLog($"server_ready version={serverInfo.Version} pid={serverInfo.ProcessId} run_id={serverInfo.RunId}");
                    var browserOpened = OpenBrowser(force: false);
                    ApplyState(LauncherState.Running,
                        browserOpened
                            ? $"UI v{_appVersion} запущен. Порт {Port}, PID {serverInfo.ProcessId ?? _server.Id}. Страница открыта автоматически."
                            : $"UI v{_appVersion} запущен. Автооткрытие браузера не сработало — нажмите «Открыть страницу».");
                    return;
                }

                if (attempt % 20 == 0)
                {
                    AppendLog($"health_wait attempt={attempt + 1} reachable={serverInfo.Reachable} project={serverInfo.Project ?? "-"} version={serverInfo.Version ?? "-"}");
                }
                await Task.Delay(250, cancellationToken);
            }

            throw new TimeoutException(
                "Сервер не подтвердил готовность за 60 секунд. Нажмите «Логи запуска» — health-проверки и console.log уже сохранены.");
        }
        catch (OperationCanceledException)
        {
            AppendLog("start_cancelled");
            await StopEverythingInternalAsync(writeFinalStatus: false, releaseAiRuntimes: false);
            ApplyState(LauncherState.Stopped, "Запуск отменён, процессы UI проекта остановлены; локальные AI runtime сохранены.");
        }
        catch (Exception ex)
        {
            AppendLog(ex.ToString());
            await StopEverythingInternalAsync(writeFinalStatus: false, releaseAiRuntimes: false);
            ApplyState(LauncherState.Faulted, $"Ошибка запуска: {ex.Message}");
        }
        finally
        {
            _operationGate.Release();
        }
    }

    private async Task StopEverythingAsync(bool userRequested)
    {
        _startCancellation?.Cancel();
        await _operationGate.WaitAsync();
        try
        {
            ApplyState(LauncherState.Stopping,
                "Останавливаю сервер, освобождаю порт 8151 и завершаю процессы Python этого проекта…");
            await StopEverythingInternalAsync(writeFinalStatus: false, releaseAiRuntimes: userRequested);
            ApplyState(LauncherState.Stopped,
                userRequested
                    ? "Всё остановлено. Порт 8151 свободен, процессы проекта завершены."
                    : "Сервер остановлен.");
        }
        catch (Exception ex)
        {
            AppendLog(ex.ToString());
            ApplyState(LauncherState.Faulted, $"Ошибка остановки: {ex.Message}");
        }
        finally
        {
            _operationGate.Release();
        }
    }

    private async Task StopEverythingInternalAsync(bool writeFinalStatus, bool releaseAiRuntimes)
    {
        _ownsServer = false;
        var pids = new HashSet<int>();

        var currentInfo = await GetServerInfoAsync();
        if (currentInfo.Reachable &&
            string.Equals(currentInfo.Project, ProjectId, StringComparison.OrdinalIgnoreCase))
        {
            if (currentInfo.ProcessId is int apiPid) pids.Add(apiPid);
            try
            {
                using var content = new StringContent("{}", Encoding.UTF8, "application/json");
                using var shutdownHttp = new HttpClient { Timeout = TimeSpan.FromSeconds(12) };
                using var response = await shutdownHttp.PostAsync($"{_url}/api/system/shutdown", content);
                AppendLog($"graceful_shutdown status={(int)response.StatusCode}");
            }
            catch (Exception ex)
            {
                AppendLog($"graceful_shutdown_failed error={ex.Message}");
            }
        }

        if (_server is not null)
        {
            try
            {
                if (!_server.HasExited) pids.Add(_server.Id);
            }
            catch
            {
                // Process may already be gone.
            }
        }

        foreach (var pid in ReadRegisteredServerPids()) pids.Add(pid);
        foreach (var process in await FindLabManagedProcessesAsync()) pids.Add(process.ProcessId);

        var listeningPid = await FindListeningPidAsync(Port);
        if (listeningPid is int portPid)
        {
            var portProcess = await GetProcessRecordAsync(portPid);
            if (portProcess is not null && IsLabPythonProcess(portProcess))
            {
                pids.Add(portPid);
            }
        }

        foreach (var pid in pids.Where(pid => pid > 0 && pid != Environment.ProcessId).Distinct())
        {
            await KillProcessTreeAsync(pid);
        }

        _ownsServer = false;
        if (_server is not null)
        {
            _server.Dispose();
            _server = null;
        }

        DeleteServerState();

        for (var attempt = 0; attempt < 50; attempt++)
        {
            var remaining = await FindLabManagedProcessesAsync();
            var listener = await FindListeningPidAsync(Port);
            if (remaining.Count == 0 && listener is null) break;

            foreach (var process in remaining) await KillProcessTreeAsync(process.ProcessId);
            if (listener is int listenerPid)
            {
                var record = await GetProcessRecordAsync(listenerPid);
                if (record is not null && IsLabPythonProcess(record))
                {
                    await KillProcessTreeAsync(listenerPid);
                }
            }
            await Task.Delay(120);
        }

        if (writeFinalStatus)
        {
            ApplyState(LauncherState.Stopped, "Все процессы проекта остановлены.");
        }
    }

    private async Task<List<ProcessRecord>> FindLabManagedProcessesAsync()
    {
        var script = """
$items = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe' OR Name='py.exe' OR Name='dotnet.exe' OR Name='AIToolEffectivenessLab.Launcher.exe'" | Where-Object {
    ($_.ProcessId -ne __CURRENT_PID__) -and
    ($null -ne $_.CommandLine) -and
    (
        (
            ($_.Name -in @('python.exe','pythonw.exe','py.exe')) -and
            (
                $_.CommandLine -match '51-ai-dev-productivity-effectiveness-research-lab' -or
                $_.CommandLine -match 'ai_productivity_effectiveness_lab'
            )
        ) -or
        (
            ($_.Name -in @('AIToolEffectivenessLab.Launcher.exe','dotnet.exe')) -and
            $_.CommandLine -match 'AIToolEffectivenessLab\.Launcher'
        )
    )
} | Select-Object ProcessId,Name,CommandLine,ExecutablePath
@($items) | ConvertTo-Json -Compress
""".Replace("__CURRENT_PID__", Environment.ProcessId.ToString());

        try
        {
            var result = await RunProcessCaptureAsync(
                "powershell.exe",
                new[] { "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script },
                timeoutMs: 8000);
            if (result.ExitCode != 0 || string.IsNullOrWhiteSpace(result.StandardOutput))
            {
                return new List<ProcessRecord>();
            }

            return ParseProcessRecords(result.StandardOutput);
        }
        catch (Exception ex)
        {
            AppendLog($"process_scan_failed error={ex.Message}");
            return new List<ProcessRecord>();
        }
    }

    private async Task<ProcessRecord?> GetProcessRecordAsync(int pid)
    {
        var script = $"$p=Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\" | Select-Object ProcessId,Name,CommandLine,ExecutablePath; if ($null -eq $p) {{ 'null' }} else {{ $p | ConvertTo-Json -Compress }}";
        try
        {
            var result = await RunProcessCaptureAsync(
                "powershell.exe",
                new[] { "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script },
                timeoutMs: 10000);
            if (result.ExitCode != 0 || string.IsNullOrWhiteSpace(result.StandardOutput) || result.StandardOutput.Trim() == "null")
            {
                return null;
            }

            return ParseProcessRecords(result.StandardOutput).FirstOrDefault();
        }
        catch
        {
            return null;
        }
    }

    private static List<ProcessRecord> ParseProcessRecords(string json)
    {
        var records = new List<ProcessRecord>();
        using var document = JsonDocument.Parse(json.Trim());
        var root = document.RootElement;
        if (root.ValueKind == JsonValueKind.Array)
        {
            foreach (var element in root.EnumerateArray()) AddProcessRecord(records, element);
        }
        else if (root.ValueKind == JsonValueKind.Object)
        {
            AddProcessRecord(records, root);
        }
        return records;
    }

    private static void AddProcessRecord(List<ProcessRecord> records, JsonElement element)
    {
        if (!element.TryGetProperty("ProcessId", out var pidElement) || !pidElement.TryGetInt32(out var pid)) return;
        records.Add(new ProcessRecord(
            pid,
            ReadString(element, "Name") ?? string.Empty,
            ReadString(element, "CommandLine") ?? string.Empty,
            ReadString(element, "ExecutablePath") ?? string.Empty));
    }

    private static bool IsLabPythonProcess(ProcessRecord process)
    {
        var name = process.Name.ToLowerInvariant();
        if (name is not ("python.exe" or "pythonw.exe" or "py.exe")) return false;
        var command = process.CommandLine.ToLowerInvariant();
        return command.Contains("51-ai-dev-productivity-effectiveness-research-lab", StringComparison.Ordinal) ||
               command.Contains("ai_productivity_effectiveness_lab", StringComparison.Ordinal);
    }

    private async Task KillProcessTreeAsync(int pid)
    {
        if (pid <= 0 || pid == Environment.ProcessId) return;
        try
        {
            var record = await GetProcessRecordAsync(pid);
            AppendLog($"terminating_process pid={pid} name={record?.Name ?? "unknown"}");

            var result = await RunProcessCaptureAsync(
                "taskkill.exe",
                new[] { "/PID", pid.ToString(), "/T", "/F" },
                timeoutMs: 12000);
            AppendLog($"taskkill pid={pid} exit={result.ExitCode} output={Compact(result.StandardOutput)} error={Compact(result.StandardError)}");
        }
        catch (Exception ex)
        {
            AppendLog($"taskkill_failed pid={pid} error={ex.Message}");
            try
            {
                using var process = Process.GetProcessById(pid);
                process.Kill(entireProcessTree: true);
                process.WaitForExit(5000);
            }
            catch
            {
                // Already stopped or inaccessible.
            }
        }
    }

    private async Task<int?> FindListeningPidAsync(int port)
    {
        // netstat is substantially faster than Get-NetTCPConnection on some Windows
        // installations, so use it first and keep PowerShell only as a fallback.
        try
        {
            var result = await RunProcessCaptureAsync("netstat.exe", new[] { "-ano", "-p", "tcp" }, 5000);
            foreach (var rawLine in result.StandardOutput.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries))
            {
                var line = rawLine.Trim();
                var parts = line.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries);
                if (parts.Length < 5) continue;
                var localAddress = parts[1];
                var state = parts[^2];
                var isListening = state.Contains("LISTEN", StringComparison.OrdinalIgnoreCase) ||
                                  state.Contains("ПРОСЛУШ", StringComparison.OrdinalIgnoreCase);
                if (!localAddress.EndsWith($":{port}", StringComparison.Ordinal) || !isListening) continue;
                if (int.TryParse(parts[^1], out var pid)) return pid;
            }
        }
        catch
        {
            // Fall back to PowerShell below.
        }

        var script = $"$p=Get-NetTCPConnection -State Listen -LocalPort {port} -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty OwningProcess; if ($null -ne $p) {{ $p }}";
        try
        {
            var result = await RunProcessCaptureAsync(
                "powershell.exe",
                new[] { "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script },
                timeoutMs: 6000);
            if (int.TryParse(result.StandardOutput.Trim(), out var pid)) return pid;
        }
        catch
        {
            return null;
        }
        return null;
    }

    private async Task<string> ResolvePythonExecutableAsync(string projectRoot)
    {
        var configured = Environment.GetEnvironmentVariable("AI_TOOL_EFFECTIVENESS_PYTHON");
        if (!string.IsNullOrWhiteSpace(configured) && File.Exists(configured)) return configured;

        var localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var managedVenv = Path.Combine(localAppData, "AIToolEffectivenessResearchLab", "runtime", "python-venv");
        var managedPython = Path.Combine(managedVenv, "Scripts", "python.exe");
        if (File.Exists(managedPython)) return managedPython;

        string? basePython = null;
        var local = Path.Combine(projectRoot, ".venv", "Scripts", "python.exe");
        if (File.Exists(local)) basePython = local;

        foreach (var knownPython in new[]
                 {
                     Path.Combine(localAppData, "Python", "pythoncore-3.11-64", "python.exe"),
                     Path.Combine(localAppData, "Programs", "Python", "Python311", "python.exe"),
                     Path.Combine(localAppData, "Programs", "Python", "Python312", "python.exe"),
                 })
        {
            if (basePython is null && File.Exists(knownPython)) basePython = knownPython;
        }

        if (basePython is null) foreach (var candidate in new[]
                 {
                     (FileName: "py.exe", Arguments: new[] { "-3.11", "-c", "import sys; print(sys.executable)" }),
                     (FileName: "py.exe", Arguments: new[] { "-3", "-c", "import sys; print(sys.executable)" }),
                     (FileName: "python.exe", Arguments: new[] { "-c", "import sys; print(sys.executable)" }),
                 })
        {
            try
            {
                var result = await RunProcessCaptureAsync(candidate.FileName, candidate.Arguments, 4000);
                var executable = result.StandardOutput.Trim().Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries).LastOrDefault();
                if (result.ExitCode == 0 && !string.IsNullOrWhiteSpace(executable) && File.Exists(executable))
                {
                    basePython = executable;
                    break;
                }
            }
            catch
            {
                // Try the next candidate.
            }
        }

        if (basePython is null)
        {
            throw new InvalidOperationException("Python 3.11+ не найден. Установите Python 3.11+ один раз и повторно запустите solution; AI provider runtime дальше управляется из web UI.");
        }

        Directory.CreateDirectory(managedVenv);
        AppendLog($"python_managed_venv_create base={basePython} target={managedVenv}");
        var creation = await RunProcessCaptureAsync(basePython, new[] { "-m", "venv", managedVenv }, 180000);
        if (creation.ExitCode != 0 || !File.Exists(managedPython))
        {
            throw new InvalidOperationException(
                $"Не удалось создать управляемое Python-окружение {managedVenv}: {creation.StandardError.Trim()}");
        }
        return managedPython;
    }

    private static async Task<ProcessCaptureResult> RunProcessCaptureAsync(
        string fileName,
        IEnumerable<string> arguments,
        int timeoutMs)
    {
        var info = new ProcessStartInfo
        {
            FileName = fileName,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        foreach (var argument in arguments) info.ArgumentList.Add(argument);

        using var process = new Process { StartInfo = info };
        if (!process.Start()) throw new InvalidOperationException($"Не удалось запустить {fileName}.");

        var outputTask = process.StandardOutput.ReadToEndAsync();
        var errorTask = process.StandardError.ReadToEndAsync();
        using var cancellation = new CancellationTokenSource(timeoutMs);
        try
        {
            await process.WaitForExitAsync(cancellation.Token);
        }
        catch (OperationCanceledException)
        {
            try { process.Kill(entireProcessTree: true); } catch { }
            throw new TimeoutException($"Процесс {fileName} не завершился вовремя.");
        }

        return new ProcessCaptureResult(process.ExitCode, await outputTask, await errorTask);
    }

    private void WriteServerState(int pid, string python, string projectRoot)
    {
        var stateRoot = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "AIToolEffectivenessResearchLab", "state");
        Directory.CreateDirectory(stateRoot);
        _stateFilePath = Path.Combine(stateRoot, "server-process.json");
        var payload = new
        {
            project = ProjectId,
            version = _appVersion,
            process_id = pid,
            launcher_process_id = Environment.ProcessId,
            python,
            project_root = projectRoot,
            run_id = _runId,
            port = Port,
            created_at = DateTimeOffset.Now.ToString("O"),
        };
        File.WriteAllText(
            _stateFilePath,
            JsonSerializer.Serialize(payload, new JsonSerializerOptions { WriteIndented = true }),
            Encoding.UTF8);
    }

    private IEnumerable<int> ReadRegisteredServerPids()
    {
        var stateFile = _stateFilePath ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "AIToolEffectivenessResearchLab", "state", "server-process.json");
        if (!File.Exists(stateFile)) yield break;

        JsonDocument? document = null;
        try
        {
            document = JsonDocument.Parse(File.ReadAllText(stateFile, Encoding.UTF8));
            if (document.RootElement.TryGetProperty("process_id", out var pidElement) && pidElement.TryGetInt32(out var pid))
            {
                yield return pid;
            }
        }
        finally
        {
            document?.Dispose();
        }
    }

    private void DeleteServerState()
    {
        var stateFile = _stateFilePath ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "AIToolEffectivenessResearchLab", "state", "server-process.json");
        try
        {
            if (File.Exists(stateFile)) File.Delete(stateFile);
        }
        catch (Exception ex)
        {
            AppendLog($"state_cleanup_failed error={ex.Message}");
        }
    }

    private async Task<ServerInfo> GetServerInfoAsync()
    {
        try
        {
            // /api/health is deliberately tiny.  The previous launcher polled the
            // heavy /api/status endpoint with a two-second timeout; the server did
            // answer, but the launcher timed out while runtime/model status was built.
            using var request = new HttpRequestMessage(HttpMethod.Get, $"{_url}/api/health");
            using var response = await _http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead);
            if (!response.IsSuccessStatusCode) return ServerInfo.Unreachable;
            var json = await response.Content.ReadAsStringAsync();
            using var document = JsonDocument.Parse(json);
            var root = document.RootElement;
            var project = ReadString(root, "project");
            var version = ReadString(root, "version");
            int? processId = null;
            if (root.TryGetProperty("process_id", out var pidElement) && pidElement.TryGetInt32(out var pid)) processId = pid;
            var runId = ReadString(root, "run_id");
            return new ServerInfo(true, project, version, processId, runId);
        }
        catch
        {
            return ServerInfo.Unreachable;
        }
    }

    private void OnOwnedServerExited()
    {
        if (!_ownsServer || _state is LauncherState.Stopping or LauncherState.Stopped) return;
        _ownsServer = false;
        AppendLog("owned_server_exited");
        ApplyState(LauncherState.Faulted, "Python-сервер неожиданно остановился. Откройте логи запуска.");
    }

    private static string ReadProjectVersion(string projectRoot)
    {
        var versionFile = Path.Combine(projectRoot, "VERSION");
        if (!File.Exists(versionFile))
        {
            throw new InvalidOperationException(
                "Не найден файл VERSION в корне проекта. Архив распакован неполностью.");
        }

        var version = File.ReadAllText(versionFile, Encoding.UTF8).Trim();
        if (string.IsNullOrWhiteSpace(version))
        {
            throw new InvalidOperationException("Файл VERSION пуст.");
        }
        return version;
    }

    private DirectoryInfo? FindProjectRoot()
    {
        foreach (var candidate in new[]
                 {
                     new DirectoryInfo(AppContext.BaseDirectory),
                     new DirectoryInfo(Environment.CurrentDirectory),
                 })
        {
            var current = candidate;
            for (var depth = 0; depth < 10 && current is not null; depth++, current = current.Parent)
            {
                if (File.Exists(Path.Combine(current.FullName, "start_ui.py"))) return current;
            }
        }
        return null;
    }

    private void CreateRunLogContext(string projectRoot)
    {
        var logsRoot = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "AIToolEffectivenessResearchLab", "logs");
        var versionRoot = Path.Combine(logsRoot, $"v{_appVersion}");
        var sessionsRoot = Path.Combine(versionRoot, "sessions");
        var stamp = DateTimeOffset.Now.ToString("yyyy-MM-dd_HH-mm-ss.fff");
        _runId = $"session-{stamp}-pid{Environment.ProcessId}-{Guid.NewGuid():N}";
        _runId = _runId[..Math.Min(_runId.Length, 68)];
        _runLogDirectory = Path.Combine(sessionsRoot, _runId);
        Directory.CreateDirectory(_runLogDirectory);
        _launcherLogPath = Path.Combine(_runLogDirectory, "launcher.log");
        _consoleLogPath = Path.Combine(_runLogDirectory, "console.log");
        _openLogs.Enabled = true;

        var metadata = new
        {
            version = _appVersion,
            build_channel = "v1.2.25-14b-three-quant-capacity",
            session_id = _runId,
            catalog_root = logsRoot,
            version_root = versionRoot,
            sessions_root = sessionsRoot,
            session_dir = _runLogDirectory,
            started_at_utc = DateTimeOffset.UtcNow.ToString("O"),
            started_at_local = DateTimeOffset.Now.ToString("O"),
            project_root = projectRoot,
            launcher_process_id = Environment.ProcessId,
            launcher = "Visual Studio .sln WinForms one-click launcher",
        };
        var json = JsonSerializer.Serialize(metadata, new JsonSerializerOptions { WriteIndented = true });
        File.WriteAllText(Path.Combine(_runLogDirectory, "session.json"), json, Encoding.UTF8);
        Directory.CreateDirectory(versionRoot);
        File.WriteAllText(Path.Combine(logsRoot, "latest-session.json"), json, Encoding.UTF8);
        File.WriteAllText(Path.Combine(versionRoot, "latest-session.json"), json, Encoding.UTF8);
        File.AppendAllText(Path.Combine(logsRoot, "sessions.jsonl"), JsonSerializer.Serialize(metadata) + Environment.NewLine, Encoding.UTF8);
    }

    private bool OpenBrowser(bool force)
    {
        if (!force && _browserOpenedForRun) return true;
        var suffix = string.IsNullOrWhiteSpace(_runId)
            ? $"?version={Uri.EscapeDataString(_appVersion)}&t={DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()}"
            : $"?version={Uri.EscapeDataString(_appVersion)}&run={Uri.EscapeDataString(_runId)}&t={DateTimeOffset.UtcNow.ToUnixTimeMilliseconds()}";
        var targetUrl = _url + "/" + suffix;

        // cmd /c start is the most reliable way to open the user's default browser
        // from a WinForms app started under Visual Studio.
        try
        {
            var cmd = new ProcessStartInfo
            {
                FileName = "cmd.exe",
                Arguments = $"/d /s /c start \"\" \"{targetUrl}\"",
                UseShellExecute = false,
                CreateNoWindow = true,
            };
            Process.Start(cmd);
            _browserOpenedForRun = true;
            AppendLog("browser_opened method=cmd-start url=" + targetUrl);
            return true;
        }
        catch (Exception cmdError)
        {
            AppendLog($"browser_cmd_failed error={cmdError.Message}");
        }

        try
        {
            Process.Start(new ProcessStartInfo(targetUrl) { UseShellExecute = true });
            _browserOpenedForRun = true;
            AppendLog("browser_opened method=shell url=" + targetUrl);
            return true;
        }
        catch (Exception shellError)
        {
            AppendLog($"browser_shell_failed error={shellError.Message}");
        }

        try
        {
            var explorer = new ProcessStartInfo
            {
                FileName = "explorer.exe",
                UseShellExecute = false,
                CreateNoWindow = true,
            };
            explorer.ArgumentList.Add(targetUrl);
            Process.Start(explorer);
            _browserOpenedForRun = true;
            AppendLog("browser_opened method=explorer url=" + targetUrl);
            return true;
        }
        catch (Exception explorerError)
        {
            AppendLog($"browser_explorer_failed error={explorerError.Message}");
        }

        try
        {
            var handler = new ProcessStartInfo
            {
                FileName = "rundll32.exe",
                UseShellExecute = false,
                CreateNoWindow = true,
            };
            handler.ArgumentList.Add("url.dll,FileProtocolHandler");
            handler.ArgumentList.Add(targetUrl);
            Process.Start(handler);
            _browserOpenedForRun = true;
            AppendLog("browser_opened method=rundll32 url=" + targetUrl);
            return true;
        }
        catch (Exception handlerError)
        {
            AppendLog($"browser_rundll32_failed error={handlerError.Message}");
            return false;
        }
    }

    private void OpenRunLogs()
    {
        var path = _runLogDirectory;
        if (string.IsNullOrWhiteSpace(path))
        {
            path = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "AIToolEffectivenessResearchLab", "logs");
        }
        Directory.CreateDirectory(path);
        Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
    }

    private void ApplyState(LauncherState state, string status)
    {
        if (InvokeRequired)
        {
            BeginInvoke(new Action(() => ApplyState(state, status)));
            return;
        }

        _state = state;
        _status.Text = status;
        switch (state)
        {
            case LauncherState.Stopped:
                _start.Text = "Запустить и открыть UI";
                _start.Enabled = true;
                _open.Enabled = false;
                _stop.Enabled = false;
                break;
            case LauncherState.Starting:
                _start.Text = "Запускается…";
                _start.Enabled = false;
                _open.Enabled = false;
                _stop.Enabled = true;
                break;
            case LauncherState.Running:
                _start.Text = "Перезапустить и открыть UI";
                _start.Enabled = true;
                _open.Enabled = true;
                _stop.Enabled = true;
                break;
            case LauncherState.Stopping:
                _start.Text = "Остановка…";
                _start.Enabled = false;
                _open.Enabled = false;
                _stop.Enabled = false;
                break;
            case LauncherState.Faulted:
                _start.Text = "Повторить запуск";
                _start.Enabled = true;
                _open.Enabled = false;
                _stop.Enabled = true;
                break;
        }
    }

    private void AppendLog(string? text)
    {
        if (string.IsNullOrWhiteSpace(text)) return;
        if (InvokeRequired)
        {
            BeginInvoke(new Action(() => AppendLog(text)));
            return;
        }

        _log.AppendText(text + Environment.NewLine);
        try
        {
            if (!string.IsNullOrWhiteSpace(_launcherLogPath))
            {
                File.AppendAllText(_launcherLogPath, $"{DateTimeOffset.Now:O} {text}{Environment.NewLine}", Encoding.UTF8);
            }
            if (!string.IsNullOrWhiteSpace(_consoleLogPath))
            {
                File.AppendAllText(_consoleLogPath, text + Environment.NewLine, Encoding.UTF8);
            }
        }
        catch
        {
            // Launcher remains usable if a log file is temporarily locked.
        }
    }

    private static string Compact(string value)
    {
        return string.Join(" ", value.Split(new[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries)).Trim();
    }

    private static string? ReadString(JsonElement element, string property)
    {
        if (!element.TryGetProperty(property, out var value)) return null;
        return value.ValueKind == JsonValueKind.String ? value.GetString() : value.ToString();
    }

    private enum LauncherState
    {
        Stopped,
        Starting,
        Running,
        Stopping,
        Faulted,
    }

    private sealed record ServerInfo(bool Reachable, string? Project, string? Version, int? ProcessId, string? RunId)
    {
        public static ServerInfo Unreachable { get; } = new(false, null, null, null, null);
    }

    private sealed record ProcessRecord(int ProcessId, string Name, string CommandLine, string ExecutablePath);
    private sealed record ProcessCaptureResult(int ExitCode, string StandardOutput, string StandardError);
}
