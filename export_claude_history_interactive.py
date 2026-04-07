#!/usr/bin/env python3
"""Tkinter GUI for exporting Claude chat history from discovered JSONL files."""

import os
import queue
import sys
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from export_claude_history import (
    collect_records,
    find_history_files,
    format_records_jsonl,
    format_records_markdown,
    format_records_txt,
    parse_timestamp,
)


class FenceAnimation:
    FRAMES = [
        "                  \n"
        "                  \n"
        "##################\n"
        "##################\n",
        "      ╭───╮       \n"
        "      │   │       \n"
        "######│   │#######\n"
        "##################\n",
        "      ╭───╮       \n"
        "      │o o│       \n"
        "######╰───╯#######\n"
        "##################\n",
        "      ╭───╮       \n"
        "      │o o│       \n"
        "######│ ‿ │#######\n"
        "######╰───╯#######\n",
        "   ╭╮  ╭───╮      \n"
        "   ╰╯  │o o│      \n"
        "#######│ ‿ │######\n"
        "#######╰───╯######\n",
        "      ╭───╮       \n"
        "      │   │       \n"
        "######│   │#######\n"
        "##################\n",
    ]

    DONE_FRAME = (
        "      ╭───╮       \n"
        "      │^ ^│       \n"
        "######│ ◡ │#######\n"
        "######╰───╯#######\n"
        "   ✓ Done!        \n"
    )

    def __init__(self, text_widget: tk.Text) -> None:
        self.text_widget = text_widget
        self.frame_index = 0
        self.after_id = None

    def start(self) -> None:
        try:
            self.text_widget.configure(state=tk.NORMAL)
            self.text_widget.delete("1.0", tk.END)
            self.text_widget.configure(state=tk.DISABLED)
        except tk.TclError:
            return
        self.frame_index = 0
        self._tick()

    def _tick(self) -> None:
        frame = self.FRAMES[self.frame_index]
        try:
            self.text_widget.configure(state=tk.NORMAL)
            self.text_widget.delete("1.0", tk.END)
            self.text_widget.insert("1.0", frame, "center")
            self.text_widget.configure(state=tk.DISABLED)
        except tk.TclError:
            return

        self.frame_index = (self.frame_index + 1) % len(self.FRAMES)
        try:
            self.after_id = self.text_widget.after(450, self._tick)
        except tk.TclError:
            self.after_id = None

    def stop(self, done: bool = False) -> None:
        if self.after_id is not None:
            try:
                self.text_widget.after_cancel(self.after_id)
            except tk.TclError:
                pass
            self.after_id = None

        if done:
            try:
                self.text_widget.configure(state=tk.NORMAL)
                self.text_widget.delete("1.0", tk.END)
                self.text_widget.insert("1.0", self.DONE_FRAME, "center")
                self.text_widget.configure(state=tk.DISABLED)
            except tk.TclError:
                return


class ClaudeHistoryExporterApp:
    DATE_PLACEHOLDER = "YYYY-MM-DD"

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Claude Chat History Exporter")
        self.root.minsize(900, 650)

        self.queue = queue.Queue()
        self.item_paths = {}
        self.scan_running = False
        self.export_running = False

        self._build_ui()
        self._check_queue()
        self.root.after(100, self._scan_thread)

    def _build_ui(self) -> None:
        self.root.grid_columnconfigure(0, weight=3)
        self.root.grid_columnconfigure(1, weight=1)
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_rowconfigure(1, weight=0)
        self.root.grid_rowconfigure(2, weight=0)

        self._build_file_panel()
        self._build_status_panel()
        self._build_options_panel()
        self._build_progress_panel()

    def _build_file_panel(self) -> None:
        file_frame = ttk.LabelFrame(self.root, text="Discovered JSONL Files")
        file_frame.grid(row=0, column=0, padx=10, pady=10, sticky="nsew")
        file_frame.grid_columnconfigure(0, weight=1)
        file_frame.grid_rowconfigure(0, weight=1)

        columns = (" ", "Filename", "Size", "Path")
        self.tree = ttk.Treeview(file_frame, columns=columns, show="headings", selectmode="browse")
        self.tree.grid(row=0, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(file_frame, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)

        self.tree.heading(" ", text=" ")
        self.tree.heading("Filename", text="Filename")
        self.tree.heading("Size", text="Size")
        self.tree.heading("Path", text="Path")

        self.tree.column(" ", width=30, anchor="center", stretch=False)
        self.tree.column("Filename", width=240, anchor="w")
        self.tree.column("Size", width=90, anchor="center", stretch=False)
        self.tree.column("Path", width=380, anchor="w")

        self.tree.bind("<Button-1>", self._on_tree_click)

        controls = ttk.Frame(file_frame)
        controls.grid(row=1, column=0, columnspan=2, pady=(8, 0), sticky="ew")
        controls.grid_columnconfigure(0, weight=1)
        controls.grid_columnconfigure(1, weight=1)
        controls.grid_columnconfigure(2, weight=1)

        ttk.Button(controls, text="☑ Select All", command=self._select_all).grid(
            row=0, column=0, padx=(0, 4), sticky="ew"
        )
        ttk.Button(controls, text="☐ Deselect All", command=self._deselect_all).grid(
            row=0, column=1, padx=4, sticky="ew"
        )
        ttk.Button(controls, text="🔍 Scan for Files", command=self._scan_thread).grid(
            row=0, column=2, padx=(4, 0), sticky="ew"
        )

        self.files_status_var = tk.StringVar(value="No files found. Click Scan.")
        ttk.Label(file_frame, textvariable=self.files_status_var).grid(
            row=2, column=0, columnspan=2, pady=(8, 0), sticky="w"
        )

    def _build_status_panel(self) -> None:
        status_frame = ttk.LabelFrame(self.root, text="Status")
        status_frame.grid(row=0, column=1, padx=(0, 10), pady=10, sticky="nsew")
        status_frame.grid_columnconfigure(0, weight=1)
        status_frame.grid_rowconfigure(0, weight=1)

        self.animation_text = tk.Text(
            status_frame,
            font=("Courier", 10),
            height=12,
            width=22,
            state=tk.DISABLED,
            wrap="none",
        )
        self.animation_text.grid(row=0, column=0, padx=8, pady=8, sticky="nsew")
        self.animation_text.tag_configure("center", justify="center")

        self.status_var = tk.StringVar(value="Ready")
        tk.Label(status_frame, textvariable=self.status_var).grid(row=1, column=0, padx=8, pady=(0, 8), sticky="ew")

        self.animation = FenceAnimation(self.animation_text)

    def _build_options_panel(self) -> None:
        options_frame = ttk.LabelFrame(self.root, text="Export Options")
        options_frame.grid(row=1, column=0, columnspan=2, padx=10, pady=(0, 10), sticky="ew")
        options_frame.grid_columnconfigure(1, weight=1)
        options_frame.grid_columnconfigure(2, weight=1)
        options_frame.grid_columnconfigure(4, weight=1)

        ttk.Label(options_frame, text="Format:").grid(row=0, column=0, padx=8, pady=6, sticky="w")
        self.format_var = tk.StringVar(value="Markdown (.md)")
        self.format_combo = ttk.Combobox(
            options_frame,
            textvariable=self.format_var,
            values=["Markdown (.md)", "Plain Text (.txt)", "JSONL (.jsonl)"],
            state="readonly",
        )
        self.format_combo.grid(row=0, column=1, columnspan=2, padx=8, pady=6, sticky="ew")

        ttk.Label(options_frame, text="Include:").grid(row=1, column=0, padx=8, pady=6, sticky="w")
        self.user_var = tk.BooleanVar(value=True)
        self.assistant_var = tk.BooleanVar(value=True)
        self.system_var = tk.BooleanVar(value=False)
        self.tools_var = tk.BooleanVar(value=False)

        ttk.Checkbutton(options_frame, text="User", variable=self.user_var).grid(row=1, column=1, padx=4, pady=6, sticky="w")
        ttk.Checkbutton(options_frame, text="Assistant", variable=self.assistant_var).grid(
            row=1, column=2, padx=4, pady=6, sticky="w"
        )
        ttk.Checkbutton(options_frame, text="System", variable=self.system_var).grid(row=1, column=3, padx=4, pady=6, sticky="w")
        ttk.Checkbutton(options_frame, text="Tool I/O", variable=self.tools_var).grid(row=1, column=4, padx=4, pady=6, sticky="w")

        ttk.Label(options_frame, text="Date range:").grid(row=2, column=0, padx=8, pady=6, sticky="w")
        self.start_entry = ttk.Entry(options_frame)
        self.start_entry.grid(row=2, column=1, padx=8, pady=6, sticky="ew")
        ttk.Label(options_frame, text="to").grid(row=2, column=2, padx=4, pady=6, sticky="w")
        self.end_entry = ttk.Entry(options_frame)
        self.end_entry.grid(row=2, column=3, padx=8, pady=6, sticky="ew")

        self._apply_placeholder(self.start_entry, self.DATE_PLACEHOLDER)
        self._apply_placeholder(self.end_entry, self.DATE_PLACEHOLDER)

        ttk.Label(options_frame, text="Output folder:").grid(row=3, column=0, padx=8, pady=6, sticky="w")
        self.output_var = tk.StringVar(value=self._default_output_dir())
        self.output_var.trace_add("write", lambda *_: self._update_export_button_state())
        self.output_entry = ttk.Entry(options_frame, textvariable=self.output_var)
        self.output_entry.grid(row=3, column=1, columnspan=3, padx=8, pady=6, sticky="ew")
        ttk.Button(options_frame, text="Browse…", command=self._browse_output_dir).grid(
            row=3, column=4, padx=8, pady=6, sticky="ew"
        )

        button_row = ttk.Frame(options_frame)
        button_row.grid(row=4, column=0, columnspan=5, padx=8, pady=(8, 8), sticky="ew")
        button_row.grid_columnconfigure(0, weight=1)

        self.export_btn = ttk.Button(button_row, text="⬇ Export Selected Files", command=self._start_export)
        self.export_btn.grid(row=0, column=1, sticky="e")
        self._update_export_button_state()

    def _build_progress_panel(self) -> None:
        progress_frame = ttk.Frame(self.root)
        progress_frame.grid(row=2, column=0, columnspan=2, padx=10, pady=(0, 10), sticky="ew")
        progress_frame.grid_columnconfigure(0, weight=1)

        self.progress = ttk.Progressbar(progress_frame, mode="determinate")
        self.progress.grid(row=0, column=0, sticky="ew")

        self.progress_text_var = tk.StringVar(value="Idle")
        tk.Label(progress_frame, textvariable=self.progress_text_var).grid(row=1, column=0, sticky="w", pady=(4, 0))

    def _apply_placeholder(self, entry: ttk.Entry, placeholder: str) -> None:
        entry.insert(0, placeholder)

        def on_focus_in(_event: tk.Event) -> None:
            if entry.get().strip() == placeholder:
                entry.delete(0, tk.END)

        def on_focus_out(_event: tk.Event) -> None:
            if not entry.get().strip():
                entry.delete(0, tk.END)
                entry.insert(0, placeholder)

        entry.bind("<FocusIn>", on_focus_in)
        entry.bind("<FocusOut>", on_focus_out)

    def _default_output_dir(self) -> str:
        documents = os.path.expandvars(r"%USERPROFILE%\Documents")
        if os.path.isdir(documents):
            return documents
        return os.getcwd()

    def _truncate_path(self, path: str, max_len: int = 56) -> str:
        if len(path) <= max_len:
            return path
        return "..." + path[-(max_len - 3) :]

    def _on_tree_click(self, event: tk.Event):
        item_id = self.tree.identify_row(event.y)
        if not item_id:
            return None

        current = self.tree.set(item_id, " ")
        self.tree.set(item_id, " ", "☑" if current == "☐" else "☐")
        self._update_export_button_state()
        return "break"

    def _populate_tree(self, files: list[str]) -> None:
        for item_id in self.tree.get_children():
            self.tree.delete(item_id)
        self.item_paths.clear()

        for path in files:
            filename = os.path.basename(path)
            try:
                size_kb = os.path.getsize(path) // 1024
            except OSError:
                size_kb = 0
            directory = os.path.dirname(path)
            item_id = self.tree.insert(
                "",
                tk.END,
                values=("☐", filename, f"{size_kb} KB", self._truncate_path(directory)),
            )
            self.item_paths[item_id] = path

        if files:
            self.files_status_var.set(f"Discovered {len(files)} file(s).")
        else:
            self.files_status_var.set("No files found. Click Scan.")

        self._update_export_button_state()

    def _select_all(self) -> None:
        for item_id in self.tree.get_children():
            self.tree.set(item_id, " ", "☑")
        self._update_export_button_state()

    def _deselect_all(self) -> None:
        for item_id in self.tree.get_children():
            self.tree.set(item_id, " ", "☐")
        self._update_export_button_state()

    def _get_checked(self) -> list[str]:
        checked = []
        for item_id in self.tree.get_children():
            if self.tree.set(item_id, " ") == "☑":
                path = self.item_paths.get(item_id)
                if path:
                    checked.append(path)
        return checked

    def _browse_output_dir(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.output_var.get() or self._default_output_dir())
        if selected:
            self.output_var.set(selected)

    def _update_export_button_state(self) -> None:
        can_export = bool(self._get_checked()) and bool(self.output_var.get().strip()) and not self.export_running
        self.export_btn.configure(state=tk.NORMAL if can_export else tk.DISABLED)

    def _set_busy_scan(self) -> None:
        self.scan_running = True
        self.status_var.set("Scanning for history files...")
        self.progress_text_var.set("Scanning...")
        self.progress.configure(mode="indeterminate")
        self.progress.start(10)
        self.animation.start()

    def _set_busy_export(self, count: int) -> None:
        self.export_running = True
        self.status_var.set("Exporting selected files...")
        self.progress_text_var.set(f"Exporting 0/{count} files")
        self.progress.stop()
        self.progress.configure(mode="determinate", maximum=max(1, count), value=0)
        self.animation.start()
        self._update_export_button_state()

    def _scan_thread(self) -> None:
        if self.scan_running:
            return

        self._set_busy_scan()

        def worker() -> None:
            try:
                files = find_history_files(
                    progress_cb=lambda n: self.queue.put(("progress", f"Scanning... {n} files found"))
                )
                self.queue.put(("scan_done", files))
            except Exception as exc:
                self.queue.put(("scan_error", f"Scan failed: {exc}"))

        threading.Thread(target=worker, daemon=True).start()

    def _parse_date(self, value: str):
        cleaned = value.strip()
        if not cleaned or cleaned == self.DATE_PLACEHOLDER:
            return None
        try:
            return datetime.strptime(cleaned, "%Y-%m-%d")
        except ValueError:
            pass
        try:
            return parse_timestamp({"timestamp": cleaned})
        except Exception:
            return None

    def _selected_format(self):
        value = self.format_var.get()
        if value == "Plain Text (.txt)":
            return "txt", format_records_txt
        if value == "JSONL (.jsonl)":
            return "jsonl", lambda records, _files: format_records_jsonl(records)
        return "md", lambda records, files: format_records_markdown(records, files, session_label="")

    def _start_export(self) -> None:
        checked_files = self._get_checked()
        output_dir = self.output_var.get().strip()

        if not checked_files:
            messagebox.showwarning("No files selected", "Please check at least one file.")
            return
        if not output_dir:
            messagebox.showwarning("No output folder", "Please choose an output folder.")
            return
        if self.export_running:
            return

        self._set_busy_export(len(checked_files))

        speakers = set()
        if self.user_var.get():
            speakers.add("user")
        if self.assistant_var.get():
            speakers.add("assistant")
        if self.system_var.get():
            speakers.add("system")

        include_tools = self.tools_var.get()
        start_dt = self._parse_date(self.start_entry.get())
        end_dt = self._parse_date(self.end_entry.get())
        ext, formatter = self._selected_format()

        def worker() -> None:
            exported_count = 0
            for index, path in enumerate(checked_files, start=1):
                try:
                    records = collect_records([path], speakers, start_dt, end_dt, include_tools)
                    output_text = formatter(records, [path])
                    base = os.path.splitext(os.path.basename(path))[0]
                    output_name = f"{base}.{ext}"
                    output_path = os.path.join(output_dir, output_name)
                    with open(output_path, "w", encoding="utf-8") as handle:
                        handle.write(output_text)
                    exported_count += 1
                    self.queue.put(("export_progress", index, output_name))
                except Exception as exc:
                    self.queue.put(("error", f"Export failed for {path}: {exc}"))
            self.queue.put(("export_done", exported_count, output_dir))

        threading.Thread(target=worker, daemon=True).start()

    def _check_queue(self) -> None:
        try:
            while True:
                msg = self.queue.get_nowait()
                kind = msg[0]

                if kind == "progress":
                    self.status_var.set(msg[1])
                    self.progress_text_var.set(msg[1])

                elif kind == "scan_done":
                    files = msg[1]
                    self.scan_running = False
                    self.progress.stop()
                    self.progress.configure(mode="determinate", value=0)
                    self.animation.stop(done=False)
                    self._populate_tree(files)
                    self.status_var.set(f"Scan complete. Found {len(files)} file(s).")
                    self.progress_text_var.set("Scan complete")

                elif kind == "export_progress":
                    index, filename = msg[1], msg[2]
                    self.progress.configure(value=index)
                    total = int(self.progress.cget("maximum"))
                    self.progress_text_var.set(f"Exported {index}/{total}: {filename}")
                    self.status_var.set(f"Exporting: {filename}")

                elif kind == "export_done":
                    count, output_dir = msg[1], msg[2]
                    self.export_running = False
                    self.animation.stop(done=True)
                    self.status_var.set(f"Export complete. {count} file(s) written.")
                    self.progress_text_var.set(f"Export complete: {count} file(s)")
                    self._update_export_button_state()
                    messagebox.showinfo(
                        "Export Complete",
                        f"Exported {count} file(s) to:\n{output_dir}",
                    )

                elif kind == "scan_error":
                    self.scan_running = False
                    self.animation.stop(done=False)
                    self.progress.stop()
                    self.progress.configure(mode="determinate", value=0)
                    self.status_var.set(msg[1])
                    self.progress_text_var.set(msg[1])

                elif kind == "error":
                    self.status_var.set(msg[1])
                    self.progress_text_var.set(msg[1])

        except queue.Empty:
            pass
        finally:
            self.root.after(100, self._check_queue)


def main() -> None:
    root = tk.Tk()
    ClaudeHistoryExporterApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
