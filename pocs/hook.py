import sys
from pathlib import Path
import frida

TARGET_PROCESSES = [
    "CC40.exe",
    "DCHUService.exe",
    "FnKey.exe",
]
# Path to js, which is used for InsydeDCHU.dll hooks 
# For example: hook.js or hook_telemetry.js 
JS_SCRIPT_PATH = Path(__file__).with_name("hook.js")


def make_on_message(proc_name: str):
    def on_message(message, data):
        if message["type"] == "send":
            payload = message["payload"]
            print(f"\n[{proc_name}] {payload}")
        elif message["type"] == "error":
            print(f"\n[{proc_name}] [JS ERROR] {message['description']}")
        else:
            print(f"\n[{proc_name}] {message}")
    return on_message


def main():
    if not JS_SCRIPT_PATH.is_file():
        print(f"[!] Frida script not found: {JS_SCRIPT_PATH}")
        sys.exit(1)

    jscode = JS_SCRIPT_PATH.read_text(encoding="utf-8")
    sessions = []

    for proc_name in TARGET_PROCESSES:
        print(f"[*] Attaching to {proc_name}...")
        try:
            session = frida.attach(proc_name)
            script = session.create_script(jscode)
            script.on("message", make_on_message(proc_name))
            script.load()
            sessions.append((proc_name, session))
            print(f"[+] Attached to {proc_name}")
        except Exception as e:
            print(f"[!] Failed to attach to {proc_name}: {e}")

    if not sessions:
        print("[!] Could not attach to any target process. Run as Administrator.")
        sys.exit(1)

    print(f"\n[*] Monitoring {len(sessions)} process(es). Press Ctrl+C to exit.")

    try:
        sys.stdin.read()
    except KeyboardInterrupt:
        print("\n[*] Detaching sessions...")
        for proc_name, session in sessions:
            try:
                session.detach()
                print(f"[*] Detached from {proc_name}")
            except Exception:
                pass


if __name__ == "__main__":
    main()