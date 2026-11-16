"""
Local AI Assistant - Unified Single-Terminal Launcher
Runs Ollama, FastAPI Backend, and Next.js Frontend in ONE terminal.
Press Ctrl+C to stop all services simultaneously.
"""

import os
import sys
import time
import signal
import webbrowser
import subprocess
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = ROOT_DIR / "frontend"
VENV_PYTHON = ROOT_DIR / "venv" / "Scripts" / "python.exe"
UVICORN_EXE = ROOT_DIR / "venv" / "Scripts" / "uvicorn.exe"

active_processes = []


def kill_proc_tree(pid: int):
    """Recursively kill a process tree on Windows."""
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False
        )
    except Exception:
        pass


def cleanup(*args):
    print("\n[Shutting down] Stopping all services...")
    for proc in active_processes:
        try:
            kill_proc_tree(proc.pid)
        except Exception:
            pass
    print("[Done] All services stopped.")
    sys.exit(0)


def is_port_in_use(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def main():
    signal.signal(signal.SIGINT, cleanup)
    signal.signal(signal.SIGTERM, cleanup)

    print("=" * 65)
    print("  Local AI Assistant - Unified Runner (Ollama + BE + FE)")
    print("  Press Ctrl+C at any time to stop all services")
    print("=" * 65)

    # 1. Ollama
    if is_port_in_use(11434):
        print("[AI] Ollama is already running on port 11434.")
    else:
        print("[AI] Starting Ollama serve...")
        ollama_p = subprocess.Popen(
            ["ollama", "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        )
        active_processes.append(ollama_p)
        time.sleep(2)

    # 2. Backend (FastAPI)
    if is_port_in_use(8000):
        print("[BE] Port 8000 is already in use (Backend running).")
    else:
        print("[BE] Starting FastAPI Backend on http://127.0.0.1:8000...")
        be_cmd = [str(UVICORN_EXE), "backend.main:app", "--host", "127.0.0.1", "--port", "8000"]
        be_p = subprocess.Popen(be_cmd, cwd=str(ROOT_DIR))
        active_processes.append(be_p)

    # 3. Frontend (Next.js)
    if is_port_in_use(3000):
        print("[FE] Port 3000 is already in use (Frontend running).")
    else:
        print("[FE] Starting Next.js Frontend on http://localhost:3000...")
        fe_cmd = "npm run dev"
        fe_p = subprocess.Popen(fe_cmd, cwd=str(FRONTEND_DIR), shell=True)
        active_processes.append(fe_p)

    print("\n[Status] Everything is live! Press Ctrl+C in this terminal to exit.\n")

    try:
        while True:
            time.sleep(1)
            # Check if critical processes died unexpectedly
            for p in active_processes:
                if p.poll() is not None:
                    print(f"[Warning] Process {p.args} exited with code {p.returncode}")
    except KeyboardInterrupt:
        cleanup()


if __name__ == "__main__":
    main()
