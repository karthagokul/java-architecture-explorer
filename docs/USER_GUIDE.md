# User Guide — Java Architecture Explorer (`v2.0.0`)

## Prerequisites

- **Python 3.10 or newer** must be installed on your Windows or Linux machine (the repository does not bundle Python).
- **No internet access and no `pip install`** are required. Only Python's standard library is used.
- **Java and Maven are optional.** Static analysis of POMs, Java source files, existing JAR/WAR/EAR archives, and descriptors runs without Java or Maven.

## Running an Analysis

### Windows (PowerShell)
```powershell
.\scripts\run.ps1 analyze "C:\path\to\project" --profile java21 --output report.html
```

Or without the wrapper script:
```powershell
$env:PYTHONPATH = "src"
python -m java_architecture_explorer analyze "C:\path\to\project" --profile java21 --output report.html
```

### Linux (Bash)
```bash
bash scripts/run.sh analyze /path/to/project --profile java21 --output report.html
```

Or directly:
```bash
PYTHONPATH=src python3 -m java_architecture_explorer analyze /path/to/project --profile java21 --output report.html
```

Open `report.html` locally in any web browser (works completely offline, even with JavaScript disabled).

## Optional Checks Using Existing Local Java / Maven Installations

Check detected local installations without changing any settings:
```powershell
.\scripts\run.ps1 doctor
```

Run approved offline Maven dependency resolution and/or JDK API checks (`jdeps` / `jdeprscan`):
```powershell
.\scripts\run.ps1 analyze "C:\path\to\project" `
  --profile java21 `
  --approve-maven `
  --approve-jdk-checks `
  --java-home "C:\tools\jdk-21" `
  --maven-path "C:\tools\apache-maven-3.9.9" `
  --output report.html
```

If an approved Java or Maven tool is missing or incompatible, the analyzer explains the limitation, continues static analysis, writes the HTML report, and returns exit code `2` (partial analysis).

## Supplying Optional Archives or Runtime Evidence

```powershell
.\scripts\run.ps1 analyze "C:\path\to\project" `
  --artifacts "C:\builds\app.war" `
  --server-inventory "C:\evidence\weblogic_libs.txt" `
  --runtime-log "C:\evidence\server_startup.log" `
  --json-output report.json `
  --csv-output dependencies.csv `
  --output report.html
```
