# super-duper-guacamole

A desktop GUI tool for exporting your [Claude](https://claude.ai) chat history from local JSONL files into readable formats.

## Features

- **Auto-discovers** Claude JSONL history files from standard Windows installation paths
- **GUI interface** — no command-line knowledge required
- **Three export formats**: Markdown (`.md`), Plain Text (`.txt`), JSONL (`.jsonl`)
- **Filter by date range** using `YYYY-MM-DD` start/end dates
- **Selectively include** user messages, assistant replies, system events, and tool I/O
- **Deduplicates** records by UUID across files
- Also usable as a **Python library** (`export_claude_history.py`) for scripting

## Requirements

- Python **3.10 or newer**
- Windows (Claude desktop app stores history in `%LOCALAPPDATA%` / `%APPDATA%`)
- No third-party packages — uses the Python standard library only (`tkinter`, `json`, `datetime`, etc.)

## Installation

```bash
git clone https://github.com/mrhobbeys/super-duper-guacamole.git
cd super-duper-guacamole

# Optional but recommended: create a virtual environment
python -m venv .venv
.venv\Scripts\activate
```

## Usage

### GUI (recommended)

```bash
python export_claude_history_interactive.py
```

The app will automatically scan for Claude JSONL files on launch. From there:

1. Check the files you want to export
2. Choose your export format and optional date range
3. Select an output folder
4. Click **Export Selected Files**

### Library / scripting

`export_claude_history.py` exposes reusable functions:

```python
from export_claude_history import find_history_files, collect_records, format_records_markdown

files = find_history_files()
records = collect_records(
    input_paths=files,
    speakers={"user", "assistant"},
    start_dt=None,
    end_dt=None,
    include_tools=False,
)
output = format_records_markdown(records, source_files=files)
print(output)
```

#### Key functions

| Function | Description |
|---|---|
| `find_history_files()` | Locate all Claude `.jsonl` files on the system |
| `collect_records(paths, speakers, start, end, include_tools)` | Parse and filter records from one or more files |
| `format_records_markdown(records, source_files)` | Render records as a Markdown document |
| `format_records_txt(records, source_files)` | Render records as plain text |
| `format_records_jsonl(records)` | Render records as newline-delimited JSON |
| `parse_timestamp(rec)` | Extract a `datetime` from a raw JSONL record dict |

## Export formats

| Format | Best for |
|---|---|
| **Markdown** | Reading in Obsidian, VS Code, GitHub, Notion |
| **Plain Text** | Simple archiving, grep, diff |
| **JSONL** | Programmatic processing, re-importing |

## Where Claude stores history

The app searches these paths in order:

```
%LOCALAPPDATA%\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\Claude
%APPDATA%\Claude
Current working directory
```

## License

MIT
