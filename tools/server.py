#!/usr/bin/env python3
"""Loopback-only CrashProbe control panel; run inside Linux/WSL."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import secrets
import signal
import sys
import threading
import traceback
from urllib.parse import unquote, urlsplit
import uuid
import zipfile

try:
    from .experiment import BINARY, ROOT, ExperimentCancelled, read_trace, write_report
    from .lab import Configuration, build_plan, execute_plan, summarize, suite_conditions, write_analysis
except ImportError:
    from experiment import BINARY, ROOT, ExperimentCancelled, read_trace, write_report
    from lab import Configuration, build_plan, execute_plan, summarize, suite_conditions, write_analysis

WEB = ROOT / "web"
TERMINAL = {"completed", "failed", "cancelled", "interrupted"}


def timestamp():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class BusyError(Exception):
    pass


class Manager:
    def __init__(self, root: Path, *, figures=True):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.figures = figures
        self.lock = threading.RLock()
        self.tasks = {}
        self.active = None
        self.thread = None
        self.cancel_event = threading.Event()
        for path in sorted(self.root.glob("web-*/task.json"), reverse=True)[:30]:
            try:
                task = json.loads(path.read_text(encoding="utf-8"))
                if not re.fullmatch(r"[0-9a-f]{32}", task["id"]) or path.parent.name != "web-" + task["id"]:
                    continue
                task["folder"] = path.parent
                task["cases"] = json.loads((path.parent / "experiments.json").read_text(encoding="utf-8")) if (path.parent / "experiments.json").exists() else []
                if task["state"] not in TERMINAL:
                    task.update(state="interrupted", error="Server stopped before the experiment finished.")
                self.tasks[task["id"]] = task
            except (ValueError, KeyError, OSError):
                continue

    def save(self, task):
        public = {k: v for k, v in task.items() if k not in ("folder", "cases", "current")}
        target = task["folder"] / "task.json"
        temporary = target.with_suffix(".tmp")
        temporary.write_text(json.dumps(public, indent=2), encoding="utf-8")
        temporary.replace(target)

    def start(self, value):
        if not isinstance(value, dict) or set(value) - {"kind", "configuration", "repeats"}:
            raise ValueError("Expected kind, configuration, and repetitions")
        kind = value.get("kind", "single")
        if kind not in ("single", "compare", "suite"):
            raise ValueError("Choose single, compare, or suite")
        config = Configuration() if kind == "suite" else Configuration.validate(value.get("configuration", {}))
        repeats = value.get("repeats", 10)
        plan = build_plan(kind, config, repeats)
        if not BINARY.exists():
            raise ValueError("Native engine is missing. Run make first.")
        with self.lock:
            if self.active and self.tasks[self.active]["state"] not in TERMINAL:
                raise BusyError("An experiment is already running")
            identifier = uuid.uuid4().hex
            folder = self.root / ("web-" + identifier)
            folder.mkdir()
            task = {"id": identifier, "kind": kind, "configuration": asdict(config),
                    "repeats": repeats if kind == "suite" else 1, "state": "running",
                    "created_at": timestamp(), "finished_at": None, "error": None,
                    "total": len(plan), "completed": 0, "cases": [], "current": None,
                    "folder": folder}
            self.tasks[identifier] = task
            self.active = identifier
            self.cancel_event = threading.Event()
            self.save(task)
            self.thread = threading.Thread(target=self._run, args=(task, plan, self.cancel_event), daemon=True)
            self.thread.start()
            return identifier

    def _run(self, task, plan, cancel):
        def progress(data):
            with self.lock:
                index = int(data["name"].split("-", 1)[0]) - 1
                condition, repeat = plan[index]
                task["current"] = dict(data, configuration=asdict(condition.config),
                                       group=condition.group, condition=condition.label, repeat=repeat + 1)

        def completed(data):
            with self.lock:
                task["cases"].append(data)
                task["completed"] = len(task["cases"])
                task["current"] = data
                if task["completed"] == task["total"]:
                    task["state"] = "analysing"

        state = "completed"
        try:
            _, analysis = execute_plan(task["folder"], plan, cancel=cancel,
                                       on_progress=progress, on_result=completed, figures=self.figures)
            if analysis["unexpected_outcomes"]:
                state = "failed"
                task["error"] = f"{analysis['unexpected_outcomes']} run(s) did not match the expected outcome. Inspect the evidence."
        except ExperimentCancelled:
            state = "cancelled"
        except Exception as error:
            state = "failed"
            task["error"] = str(error)
            (task["folder"] / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        finally:
            try:
                if task["cases"] and not (task["folder"] / "analysis.json").exists():
                    write_report(task["folder"], task["cases"], "Partial results; this task did not finish its entire plan.")
                    write_analysis(task["folder"], task["cases"], figures=False)
                with zipfile.ZipFile(task["folder"] / "evidence.zip", "w", zipfile.ZIP_DEFLATED) as archive:
                    for path in sorted(task["folder"].rglob("*")):
                        if path.is_file() and path.name != "task.json" and path.suffix in (".json", ".jsonl", ".csv", ".html", ".svg", ".png", ".txt"):
                            archive.write(path, path.relative_to(task["folder"]))
                    manifest = {k: v for k, v in task.items() if k not in ("folder", "cases", "current")}
                    manifest.update(state=state, finished_at=timestamp())
                    archive.writestr("task.json", json.dumps(manifest, indent=2))
            except Exception as error:
                state = "failed"
                task["error"] = f"Export failed: {error}"
            with self.lock:
                task["state"] = state
                task["finished_at"] = timestamp()
                self.save(task)

    def snapshot(self, identifier):
        with self.lock:
            task = self.tasks[identifier]
            result = {k: v for k, v in task.items() if k not in ("folder", "cases", "current")}
            result["summary"] = summarize(task["cases"])
            result["cases"] = [{k: v for k, v in case.items() if k not in ("trace", "command")}
                               for case in task["cases"]]
            current = task.get("current")
            result["current"] = current or (task["cases"][-1] if task["cases"] else None)
            result["files"] = self.files(task)
            return result

    def files(self, task):
        if task["state"] not in TERMINAL:
            return []
        names = ["report.html", "analysis.html", "analysis.json", "results.csv", "summary.csv", "experiments.json", "evidence.zip"]
        names += [str(path.relative_to(task["folder"])) for path in sorted((task["folder"] / "figures").glob("*"))]
        return [name for name in names if (task["folder"] / name).is_file()]

    def history(self):
        with self.lock:
            return [{k: task.get(k) for k in ("id", "kind", "state", "created_at", "total", "completed", "error")}
                    for task in sorted(self.tasks.values(), key=lambda t: t["created_at"], reverse=True)[:30]]

    def stop(self, identifier):
        with self.lock:
            task = self.tasks[identifier]
            if task["state"] == "analysing":
                raise BusyError("Native runs are finished; evidence export is completing")
            if identifier == self.active and task["state"] not in TERMINAL:
                self.cancel_event.set()
                task["state"] = "cancelling"

    def shutdown(self):
        self.cancel_event.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=20)


class Handler(BaseHTTPRequestHandler):
    server_version = "CrashProbe/1.0"

    def log_message(self, format, *args):
        # Avoid a console line for every dashboard refresh.
        if args and str(args[1] if len(args) > 1 else "").startswith(("4", "5")):
            super().log_message(format, *args)

    def reply(self, status, content, mime="application/json; charset=utf-8", *, download=None):
        body = json.dumps(content).encode() if not isinstance(content, bytes) else content
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if mime.startswith("text/html") and not download:
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def trusted_host(self):
        return self.headers.get("Host") in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}

    def do_GET(self):
        if not self.trusted_host():
            return self.reply(403, {"error": "Loopback host required"})
        path = urlsplit(self.path).path
        manager = self.server.manager
        if path == "/api/bootstrap":
            try:
                import matplotlib
                figures = True
            except ImportError:
                figures = False
            return self.reply(200, {"token": self.server.token, "engine_ready": BINARY.exists(),
                                    "figures_available": figures, "defaults": asdict(Configuration()),
                                    "conditions": [{"group": c.group, "label": c.label, "configuration": asdict(c.config)} for c in suite_conditions()],
                                    "active": manager.active})
        if path == "/api/tasks":
            return self.reply(200, {"tasks": manager.history()})
        match = re.fullmatch(r"/api/tasks/([0-9a-f]{32})(?:/(.*))?", path)
        if match:
            identifier, suffix = match.groups()
            try:
                if suffix is None:
                    return self.reply(200, manager.snapshot(identifier))
                if suffix == "results":
                    with manager.lock:
                        return self.reply(200, {"cases": manager.tasks[identifier]["cases"]})
                if suffix.startswith("files/"):
                    name = unquote(suffix[6:])
                    with manager.lock:
                        task = manager.tasks[identifier]
                        if name not in manager.files(task):
                            return self.reply(404, {"error": "Unknown artifact"})
                        target = (task["folder"] / name).resolve()
                        if not target.is_relative_to(task["folder"].resolve()):
                            return self.reply(403, {"error": "Invalid artifact path"})
                        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
                        return self.reply(200, target.read_bytes(), mime, download=target.name if not name.endswith((".png", ".svg")) else None)
            except KeyError:
                return self.reply(404, {"error": "Unknown experiment"})
        static = {"/": "index.html", "/app.js": "app.js", "/style.css": "style.css"}
        if path in static:
            target = WEB / static[path]
            return self.reply(200, target.read_bytes(), mimetypes.guess_type(target.name)[0] + "; charset=utf-8")
        return self.reply(404, {"error": "Not found"})

    def do_POST(self):
        if not self.trusted_host():
            return self.reply(403, {"error": "Loopback host required"})
        origin = self.headers.get("Origin")
        if origin and origin != "http://" + self.headers.get("Host", ""):
            return self.reply(403, {"error": "Same-origin request required"})
        if self.headers.get("X-CrashProbe-Token") != self.server.token:
            return self.reply(403, {"error": "Invalid session token; reload the dashboard"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192 or self.headers.get_content_type() != "application/json":
                raise ValueError("Expected a small JSON request")
            value = json.loads(self.rfile.read(length))
            if self.path == "/api/tasks":
                return self.reply(202, {"id": self.server.manager.start(value)})
            match = re.fullmatch(r"/api/tasks/([0-9a-f]{32})/cancel", self.path)
            if match:
                self.server.manager.stop(match.group(1))
                return self.reply(202, {"message": "Cancellation requested"})
            return self.reply(404, {"error": "Not found"})
        except (ValueError, TypeError) as error:
            return self.reply(400, {"error": str(error)})
        except BusyError as error:
            return self.reply(409, {"error": str(error)})
        except KeyError:
            return self.reply(404, {"error": "Unknown experiment"})


def create_server(port=18925, *, root=None, figures=True):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.token = secrets.token_urlsafe(32)
    server.manager = Manager(root or ROOT / "runs", figures=figures)
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18925)
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("Run the native engine and server inside Linux or Ubuntu/WSL")
    if not 1024 <= args.port <= 65535:
        parser.error("Choose a port between 1024 and 65535")
    if not BINARY.exists():
        parser.error("Build the engine first: make")
    def terminate(*_):
        raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM, terminate)
    server = create_server(args.port)
    print(f"CrashProbe: http://localhost:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.manager.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
