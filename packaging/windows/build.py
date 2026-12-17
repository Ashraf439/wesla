"""Build the Windows installer with the .NET Framework compiler included in Windows."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "dist" / "WeslaSetup.exe"


def build():
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    OUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, "-m", "pip", "wheel", "--no-deps", "--wheel-dir", tmp, "."],
                       cwd=ROOT, check=True)
        wheel, = Path(tmp).glob("wesla-*.whl")
        with ZipFile(wheel) as archive:
            for file in ["default_config.toml", "web/index.html", "web/wesla.svg",
                         "web/news.js", "web/india.json", "news.py"]:
                archive.getinfo("wesla/" + file)
            if archive.testzip() is not None:
                raise ValueError("Corrupt wheel")
        subprocess.run([str(compiler), "/nologo", "/target:exe", "/optimize+", "/platform:anycpu",
                        "/win32icon:wesla.ico", "/resource:wesla.ico,wesla.ico",
                        "/resource:../../install.ps1,install.ps1", f"/resource:{wheel},{wheel.name}",
                        f"/out:{OUT}", "Setup.cs"], cwd=HERE, check=True)
        report = subprocess.check_output([str(OUT), "--verify"], text=True)
        if hashlib.sha256(wheel.read_bytes()).hexdigest().upper() not in report:
            raise ValueError("Embedded wheel differs from the build")
    digest = hashlib.sha256(OUT.read_bytes()).hexdigest()
    OUT.with_suffix(".exe.sha256").write_text(f"{digest}  {OUT.name}\n", encoding="ascii")
    print(OUT, digest)


if __name__ == "__main__":
    build()
