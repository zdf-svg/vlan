import argparse
import fcntl
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener
from uuid import UUID, uuid4

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".runtime"
INSTANCE = RUNTIME / "service-8766.instance"
LAN_INTERFACE = RUNTIME / "lan-interface"
HOST = "127.0.0.1"
PORT = 8766
URL = f"http://{HOST}:{PORT}"
PRIVATE_NETWORKS = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def lan_address():
    if not LAN_INTERFACE.is_file():
        return None
    interface = LAN_INTERFACE.read_text().strip()
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", interface):
        raise RuntimeError("局域网接口名称无效。")
    result = subprocess.run(["/sbin/ifconfig", interface], capture_output=True, text=True, check=False)
    for candidate in re.findall(r"^\s+inet\s+(\d+\.\d+\.\d+\.\d+)\b", result.stdout, flags=re.MULTILINE):
        address = ipaddress.ip_address(candidate)
        if any(address in subnet for subnet in PRIVATE_NETWORKS):
            return str(address)
    return None


def listening():
    try:
        with socket.create_connection((HOST, PORT), timeout=0.25):
            return True
    except ConnectionRefusedError:
        return False


def stop_request(instance):
    return RUNTIME / f"service-stop-{instance}"


def wait_until(check):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.1)
    return False


def serve(instance):
    os.environ["VLAN_SERVICE_INSTANCE"] = instance
    request = stop_request(instance)
    server = uvicorn.Server(uvicorn.Config("backend.api:app", host=HOST, port=PORT))
    finished = threading.Event()

    def watch():
        while not finished.wait(0.2):
            if request.exists():
                server.should_exit = True
                return

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        address = os.environ.get("VLAN_SERVICE_LAN_IP")
        if not address:
            server.run()
            return
        with ExitStack() as resources:
            listeners = []
            for host in (HOST, address):
                listener = resources.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                listener.bind((host, PORT))
                listeners.append(listener)
            server.run(sockets=listeners)
    finally:
        finished.set()
        watcher.join()
        request.unlink(missing_ok=True)


def stop():
    if not listening():
        INSTANCE.unlink(missing_ok=True)
        return
    if not INSTANCE.exists():
        raise RuntimeError(f"{URL} 仍由此前的服务占用，请先停止该实例。")
    stop_request(INSTANCE.read_text().strip()).touch()
    if not wait_until(lambda: not listening()):
        raise RuntimeError(f"{URL} 的服务未在超时前退出。")
    INSTANCE.unlink(missing_ok=True)


def start():
    if listening():
        raise RuntimeError(f"{URL} 已在运行。")
    instance = uuid4().hex
    address = lan_address()
    environment = os.environ.copy()
    environment.pop("VLAN_SERVICE_LAN_IP", None)
    if address:
        environment["VLAN_SERVICE_LAN_IP"] = address
    urls = [URL] + ([f"http://{address}:{PORT}"] if address else [])
    log_path = RUNTIME / "service-8766.log"
    with log_path.open("ab") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "backend.local_service", "serve", instance],
            cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
            env=environment,
        )
    INSTANCE.write_text(instance)
    opener = build_opener(ProxyHandler({}))

    def ready():
        if process.poll() is not None:
            INSTANCE.unlink(missing_ok=True)
            raise RuntimeError(f"服务启动失败，详见 {log_path}")
        try:
            for url in urls:
                with opener.open(f"{url}/api/health", timeout=0.5) as response:
                    health = json.load(response)
                if health.get("status") != "ready" or health.get("instanceId") != instance:
                    return False
            return True
        except (URLError, TimeoutError, ValueError):
            return False

    if not wait_until(ready):
        stop_request(instance).touch()
        raise RuntimeError(f"服务启动超时，详见 {log_path}")
    print(f"面板已启动 {' · '.join(urls)}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("deploy", "start", "stop", "restart", "status", "serve"), nargs="?", default="deploy")
    parser.add_argument("instance", type=UUID, nargs="?")
    parser.add_argument("--migrate-legacy", action="store_true", help="部署前迁移已确认的旧项目实例")
    args = parser.parse_args()
    if args.migrate_legacy and args.action != "deploy":
        parser.error("--migrate-legacy is only used by deploy")
    if args.action == "serve":
        if args.instance is None:
            parser.error("serve requires an instance ID")
        serve(args.instance.hex)
        return
    if args.instance is not None:
        parser.error("instance ID is only used by serve")
    RUNTIME.mkdir(exist_ok=True)
    with (RUNTIME / "service-8766.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if args.action == "deploy":
            from backend.deploy import deploy

            deploy(migrate=args.migrate_legacy)
            return
        if args.action == "status":
            state = "未启动"
            if listening():
                state = "已启动" if INSTANCE.is_file() else "旧实例占用"
            print(f"{URL} {state}")
            return
        if args.action in ("start", "restart") and not (ROOT / "web" / "dist" / "index.html").is_file():
            raise RuntimeError("需要先构建前端。")
        if args.action in ("stop", "restart"):
            stop()
        if args.action in ("start", "restart"):
            start()


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as error:
        sys.exit(str(error))
