#!/usr/bin/env python3
"""Small desktop front end for category → subcategory classification."""

import json
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import structure_data as sd
import benchmark_models as benchmark


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Computer Facts Structurer")
        self.geometry("1560x900")
        self.minsize(1100, 650)
        self.messages = queue.Queue()
        self.cancel_event = threading.Event()
        self.worker = None
        self.result = None
        self.taxonomy = sd.DEFAULT_TAXONOMY
        self.model_names = ()
        self.total_records = 0
        self.schema_window = None

        settings = ttk.Frame(self, padding=10)
        settings.pack(fill="x")
        ttk.Label(settings, text="Model").pack(side="left")
        self.model = tk.StringVar(value="")
        self.model_box = ttk.Combobox(settings, textvariable=self.model, state="normal", width=36)
        self.model_box.pack(side="left", padx=(6, 5))
        self.refresh_button = ttk.Button(settings, text="Refresh models", command=self.refresh_models)
        self.refresh_button.pack(side="left", padx=(0, 16))
        ttk.Label(settings, text="Ollama host").pack(side="left")
        self.host = tk.StringVar(value="http://localhost:11434")
        ttk.Entry(settings, textvariable=self.host, width=34).pack(side="left", padx=(6, 16))

        buttons = ttk.Frame(self, padding=(10, 0, 10, 8))
        buttons.pack(fill="x")
        ttk.Button(buttons, text="Open JSON…", command=self.open_file).pack(side="left")
        ttk.Button(buttons, text="Load computer facts", command=self.load_sample).pack(side="left", padx=6)
        ttk.Button(buttons, text="Open criteria…", command=self.open_taxonomy).pack(side="left")
        self.run_button = ttk.Button(buttons, text="Structure data", command=self.run)
        self.run_button.pack(side="left", padx=(18, 6))
        self.test_all_button = ttk.Button(buttons, text=f"Test all models (v{benchmark.TEST_VERSION})", command=self.test_all)
        self.test_all_button.pack(side="left", padx=6)
        self.stop_button = ttk.Button(buttons, text="Stop", command=self.cancel_event.set, state="disabled")
        self.stop_button.pack(side="left")
        ttk.Button(buttons, text="Save output…", command=self.save_output).pack(side="right")
        self.status = tk.StringVar(value="Open the sample facts file or another JSON file to begin.")
        ttk.Label(self, textvariable=self.status, padding=(10, 0, 10, 8)).pack(fill="x")

        panes = ttk.Panedwindow(self, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        left = ttk.Frame(panes, padding=5)
        right = ttk.Frame(panes, padding=5)
        panes.add(left, weight=1)
        panes.add(right, weight=1)
        ttk.Label(left, text="Unstructured input JSON").pack(anchor="w")
        ttk.Label(right, text="Structured output JSON").pack(anchor="w")
        self.input_text = self._with_scrollbars(left, wrap="none", font=("Consolas", 10), undo=True)
        self.output_text = self._with_scrollbars(right, wrap="none", font=("Consolas", 10))
        self.output_text.configure(state="disabled")
        self.after(100, self.poll)
        self.after(200, self.refresh_models)

    @staticmethod
    def _with_scrollbars(parent, **text_options):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True, pady=(4, 0))
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        widget = tk.Text(frame, **text_options)
        ys = ttk.Scrollbar(frame, orient="vertical", command=widget.yview)
        xs = ttk.Scrollbar(frame, orient="horizontal", command=widget.xview)
        widget.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        widget.grid(row=0, column=0, sticky="nsew")
        ys.grid(row=0, column=1, sticky="ns")
        xs.grid(row=1, column=0, sticky="ew")
        return widget

    def load_sample(self):
        path = Path(__file__).with_name("data") / "computer_systems_facts.json"
        try:
            tax_path = path.with_name("computer_systems_taxonomy.json")
            tax_data = json.loads(tax_path.read_text(encoding="utf-8"))
            self.taxonomy = tax_data.get("taxonomy", tax_data.get("categories", sd.DEFAULT_TAXONOMY))
            self.input_text.delete("1.0", "end")
            self.input_text.insert("1.0", path.read_text(encoding="utf-8"))
            self.status.set(f"Loaded {path.name} with separate decision criteria.")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Could not load sample", str(exc))

    def open_taxonomy(self):
        path = filedialog.askopenfilename(filetypes=[("JSON", "*.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            tax_data = json.loads(Path(path).read_text(encoding="utf-8"))
            taxonomy = tax_data.get("taxonomy", tax_data.get("categories"))
            sd.validate_taxonomy(taxonomy)
            self.taxonomy = taxonomy
            self.show_schema(taxonomy, Path(path).name)
            self.status.set(f"Loaded decision criteria from {Path(path).name}.")
        except (OSError, ValueError, AttributeError, json.JSONDecodeError) as exc:
            messagebox.showerror("Could not load criteria", str(exc))

    def show_schema(self, taxonomy=None, title="Decision criteria"):
        taxonomy = taxonomy or self.taxonomy
        if self.schema_window and self.schema_window.winfo_exists():
            self.schema_window.destroy()
        win = tk.Toplevel(self)
        self.schema_window = win
        win.title(f"Schema — {title}")
        win.geometry("1500x850")
        win.minsize(1000, 600)
        bar = ttk.Frame(win, padding=(12, 10))
        bar.pack(fill="x")
        ttk.Label(bar, text=title, font=("Segoe UI", 11, "bold")).pack(side="left")
        panes = ttk.Panedwindow(win, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        nav, detail = ttk.Frame(panes, padding=6), ttk.Frame(panes, padding=6)
        panes.add(nav, weight=1)
        panes.add(detail, weight=3)
        ttk.Label(nav, text="Schema categories").pack(anchor="w", pady=(0, 5))
        tree = ttk.Treeview(nav, show="tree", selectmode="browse")
        tree.pack(fill="both", expand=True)
        ttk.Label(detail, text="Selected schema item").pack(anchor="w", pady=(0, 5))
        viewer = tk.Text(detail, wrap="word", font=("Consolas", 11), padx=18, pady=14,
                         background="#f7f9fc", foreground="#243247", relief="flat")
        viewer.pack(fill="both", expand=True)
        viewer.configure(state="disabled")
        viewer.tag_configure("key", foreground="#7c3aed", font=("Consolas", 10, "bold"))
        viewer.tag_configure("value", foreground="#176b45")
        viewer.tag_configure("heading", foreground="#174ea6", font=("Segoe UI", 15, "bold"))
        viewer.tag_configure("muted", foreground="#64748b")
        nodes = {}
        root = tree.insert("", "end", text="categories", open=True)
        for category, cat_data in taxonomy.items():
            cid = tree.insert(root, "end", text=category, open=False)
            nodes[cid] = ("category", category, cat_data)
            for subcategory, sub_data in cat_data.get("subcategories", {}).items():
                sid = tree.insert(cid, "end", text=subcategory, open=False)
                nodes[sid] = ("subcategory", category, subcategory, sub_data)
                for label, description in sub_data.get("labels", {}).items():
                    lid = tree.insert(sid, "end", text=label)
                    nodes[lid] = ("label", category, subcategory, label, description)
        def render(item):
            viewer.configure(state="normal")
            viewer.delete("1.0", "end")
            if item is None:
                viewer.insert("end", "Decision schema\n", "heading")
                viewer.insert("end", "Select a category, subcategory, or label in the tree.\n", "muted")
            elif item[0] == "category":
                _, name, data = item
                viewer.insert("end", name + "\n", "heading")
                self._schema_field(viewer, "description", data.get("description", ""))
                viewer.insert("end", "Subcategories\n", "key")
                for sub in data.get("subcategories", {}):
                    viewer.insert("end", f"  {sub}\n", "value")
            elif item[0] == "subcategory":
                _, category, name, data = item
                viewer.insert("end", f"{category}  /  {name}\n", "heading")
                self._schema_field(viewer, "description", data.get("description", ""))
                viewer.insert("end", "Labels\n", "key")
                for label, desc in data.get("labels", {}).items():
                    viewer.insert("end", label + "\n", "key")
                    viewer.insert("end", f"  {desc}\n\n", "value")
            else:
                _, category, sub, label, desc = item
                viewer.insert("end", label + "\n", "heading")
                viewer.insert("end", f"{category}  /  {sub}\n\n", "muted")
                self._schema_field(viewer, "description", desc)
            viewer.configure(state="disabled")
        tree.bind("<<TreeviewSelect>>", lambda _e: render(nodes.get(tree.selection()[0]) if tree.selection() else None))
        tree.selection_set(root)
        render(None)
        win.after(100, lambda: panes.sashpos(0, 400))

    @staticmethod
    def _schema_field(widget, key, value):
        widget.insert("end", key + "\n", "key")
        widget.insert("end", (value or "—") + "\n\n", "value")

    def open_file(self):
        path = filedialog.askopenfilename(filetypes=[("JSON", "*.json *.jsonl"), ("All files", "*.*")])
        if not path:
            return
        try:
            raw = Path(path).read_text(encoding="utf-8")
            self.input_text.delete("1.0", "end")
            self.input_text.insert("1.0", raw)
            self.status.set(f"Loaded {Path(path).name}.")
        except OSError as exc:
            messagebox.showerror("Could not open file", str(exc))

    def refresh_models(self):
        host = self.host.get().strip().rstrip("/")
        self.refresh_button.configure(state="disabled")
        self.status.set("Loading available model choices…")

        def work():
            names = ["gemini-decision-1"]
            model_dir = Path(os.environ.get("MEDIAPIPE_MODEL_DIR", Path(__file__).parent))
            if model_dir.is_file() and model_dir.suffix.lower() == ".litertlm":
                names.append(str(model_dir.resolve()))
            elif model_dir.is_dir():
                names.extend(str(p.resolve()) for p in model_dir.glob("*.litertlm"))
            error = None
            try:
                if not host:
                    raise ValueError("Ollama host is blank")
                import ollama
                client = ollama.Client(host=host)
                models = client.list().models
                names.extend(m.model or m.name for m in models if m.model or m.name)
            except Exception as exc:
                error = str(exc)
            self.messages.put(("models", sorted(set(names)), error))

        threading.Thread(target=work, daemon=True).start()

    def run(self):
        if self.worker and self.worker.is_alive():
            return
        try:
            data = json.loads(self.input_text.get("1.0", "end"))
            if isinstance(data, list):
                data = {"records": data}
            embedded = data.get("schema", {}).get("taxonomy") if isinstance(data.get("schema"), dict) else None
            taxonomy = embedded or self.taxonomy
            sd.validate_taxonomy(taxonomy)
        except (json.JSONDecodeError, ValueError, AttributeError) as exc:
            messagebox.showerror("Input needs attention", str(exc))
            return
        model = self.model.get().strip()
        if not model:
            self.status.set("Select an Ollama model, enter a Gemini model, or choose a .litertlm model file.")
            return
        self.total_records = len(data.get("records", []))
        self.cancel_event.clear()
        self.run_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.status.set("Starting classification…")
        self.worker = threading.Thread(
            target=self._work,
            args=(data, model, self.host.get().strip(), taxonomy),
            daemon=True,
        )
        self.worker.start()

    def _work(self, data, model, host, taxonomy):
        try:
            kind, _ = sd.detect(model)
            client = sd.get_backend(model, host=host if kind == "ollama" else None)
            result = sd.structure_data(
                data, client=client, model=model,
                progress=lambda i, n: self.messages.put(("progress", i, n)),
                cancel=self.cancel_event.is_set,
                taxonomy=taxonomy,
            )
            self.messages.put(("done", result))
        except Exception as exc:
            self.messages.put(("error", str(exc)))

    def test_all(self):
        if self.worker and self.worker.is_alive():
            return
        self.test_all_button.configure(state="disabled")
        self.run_button.configure(state="disabled")
        self.status.set(f"Checking for missing v{benchmark.TEST_VERSION} model results…")
        host = self.host.get().strip()

        def work():
            try:
                summary = benchmark.run_all(
                    host=host,
                    progress=lambda message: self.messages.put(("benchmark_progress", message)),
                )
                self.messages.put(("benchmark_done", summary))
            except Exception as exc:
                self.messages.put(("benchmark_error", str(exc)))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def poll(self):
        try:
            while True:
                kind, *payload = self.messages.get_nowait()
                if kind == "progress":
                    i, n = payload
                    self.status.set(f"Classified {i} of {n} records…")
                elif kind == "models":
                    self.model_names = tuple(payload[0])
                    error = payload[1] if len(payload) > 1 else None
                    self.model_box.configure(values=self.model_names)
                    self.refresh_button.configure(state="normal")
                    if self.model_names:
                        message = f"Found {len(self.model_names)} model options. Choose one or enter a model/file path."
                    else:
                        message = "No local models found. Enter a Gemini model or a .litertlm file path."
                    self.status.set(message + (f" Ollama list unavailable: {error}" if error else ""))
                elif kind == "models_error":
                    self.refresh_button.configure(state="normal")
                    self.status.set(f"Couldn't load Ollama models: {payload[0]}")
                elif kind == "done":
                    self.result = payload[0]
                    self.output_text.configure(state="normal")
                    self.output_text.delete("1.0", "end")
                    self.output_text.insert("1.0", json.dumps(self.result, indent=2, ensure_ascii=False))
                    self.output_text.configure(state="disabled")
                    self._finish()
                    n = self._count_details(self.result)
                    stopped = self.cancel_event.is_set() and n < self.total_records
                    self.status.set(f"Finished {n} records." + (" Stopped early." if stopped else ""))
                elif kind == "error":
                    self._finish()
                    self.status.set("Classification failed.")
                    messagebox.showerror("Classification failed", payload[0])
                elif kind == "benchmark_progress":
                    self.status.set(payload[0])
                elif kind == "benchmark_done":
                    summary = payload[0]
                    self._finish()
                    self.test_all_button.configure(state="normal")
                    self.status.set(
                        f"v{summary['version']} complete: {len(summary['completed'])} tested, "
                        f"{len(summary['skipped'])} skipped, {len(summary['failed'])} failed. "
                        "Comparison HTML updated."
                    )
                    if summary["failed"]:
                        details = "\n".join(f"{x['model']}: {x['error']}" for x in summary["failed"])
                        messagebox.showwarning("Some models could not be tested", details)
                elif kind == "benchmark_error":
                    self._finish()
                    self.test_all_button.configure(state="normal")
                    self.status.set("Model test run failed.")
                    messagebox.showerror("Model test run failed", payload[0])
        except queue.Empty:
            pass
        self.after(100, self.poll)

    @staticmethod
    def _count_details(node):
        if isinstance(node, dict):
            return sum(App._count_details(value) for value in node.values())
        return len(node) if isinstance(node, list) else 0

    def _finish(self):
        self.run_button.configure(state="normal")
        self.stop_button.configure(state="disabled")

    def save_output(self):
        if self.result is None:
            messagebox.showinfo("No output yet", "Run the structuring step first.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".json", initialfile="structured_computer_facts.json",
                                            filetypes=[("JSON", "*.json")])
        if path:
            Path(path).write_text(json.dumps(self.result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            self.status.set(f"Saved {Path(path).name}.")


if __name__ == "__main__":
    App().mainloop()
