using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;

[assembly: AssemblyTitle("Wesla Setup")]
[assembly: AssemblyProduct("Wesla")]

internal static class Setup
{
    static int Main(string[] args)
    {
        bool verify = args.Length == 1 && args[0] == "--verify";
        if (args.Length != 0 && !verify) return 2;
        string temp = Path.Combine(Path.GetTempPath(), "Wesla-" + Guid.NewGuid().ToString("N"));
        try {
            var assembly = Assembly.GetExecutingAssembly();
            string wheel = Array.Find(assembly.GetManifestResourceNames(), n => n.EndsWith(".whl"));
            if (wheel == null) throw new InvalidDataException("Missing Wesla package.");
            Console.WriteLine("WESLA   /   Windows Setup");
            Console.WriteLine("Package: " + wheel);
            if (!verify) {
                Console.WriteLine("Install for this account in " + Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "WESLA"));
                Console.WriteLine("Setup downloads libraries, adds the wesla command and creates a Start menu shortcut.");
                Console.WriteLine("If needed it will use WinGet to install Python and Ollama. Choose AI models after setup.");
                Console.Write("Continue? [y/N] ");
                if (!String.Equals(Console.ReadLine(), "y", StringComparison.OrdinalIgnoreCase)) return 1;
            }
            Directory.CreateDirectory(temp);
            foreach (string name in new [] {"install.ps1", wheel, "wesla.ico"}) {
                using (Stream input = assembly.GetManifestResourceStream(name))
                using (var output = new FileStream(Path.Combine(temp, name), FileMode.CreateNew))
                    input.CopyTo(output);
            }
            if (verify) {
                using (var hash = SHA256.Create())
                using (var input = File.OpenRead(Path.Combine(temp, wheel)))
                    Console.WriteLine("Package SHA256: " + BitConverter.ToString(hash.ComputeHash(input)).Replace("-", ""));
                return 0;
            }
            var start = new ProcessStartInfo {
                FileName = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe"),
                Arguments = "-NoProfile -ExecutionPolicy Bypass -File install.ps1",
                WorkingDirectory = temp, UseShellExecute = false
            };
            start.EnvironmentVariables["WESLA_SOURCE"] = Path.Combine(temp, wheel);
            using (var process = Process.Start(start)) {
                process.WaitForExit();
                if (process.ExitCode != 0) throw new Exception("Setup failed. Check the messages above.");
            }
            return 0;
        } catch (Exception error) {
            Console.Error.WriteLine(error.Message);
            if (!verify && !Console.IsInputRedirected) {
                Console.WriteLine("Press Enter to close.");
                Console.ReadLine();
            }
            return 1;
        } finally {
            try { if (Directory.Exists(temp)) Directory.Delete(temp, true); }
            catch (IOException) { Console.Error.WriteLine("Temporary files remain in " + temp); }
        }
    }
}
