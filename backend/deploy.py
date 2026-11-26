import json
import os
import signal
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4

from backend import local_service as service


class FrontendAssets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = set()

    def handle_starttag(self, tag, attrs):
        attribute = {"script": "src", "link": "href"}.get(tag)
        path = dict(attrs).get(attribute, "")
        if path and path.startswith("/assets/"):
            self.paths.add(path)


def bundle_files(directory):
    index = (directory / "index.html").read_bytes()
    assets = FrontendAssets()
    assets.feed(index.decode("utf-8"))
    if not assets.paths or not any(path.endswith(".js") for path in assets.paths):
        raise RuntimeError("构建结果缺少前端脚本。")
    files = {
        f"/{asset.relative_to(directory).as_posix()}": asset.read_bytes()
        for asset in sorted((directory / "assets").rglob("*")) if asset.is_file()
    }
    for path in assets.paths:
        if ".." in Path(path).parts:
            raise RuntimeError("构建结果包含无效资源路径。")
        if path not in files:
            raise RuntimeError(f"构建结果缺少 {path}。")
    return {"/": index, **files}


def build(directory, release):
    environment = os.environ.copy()
    environment["VITE_PANEL_RELEASE"] = release
    bundled = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin"
    runtime = environment.get("VLAN_NODE_BIN")
    if runtime or (bundled / "node").is_file():
        environment["PATH"] = os.pathsep.join((runtime or str(bundled), environment.get("PATH", "")))
    try:
        subprocess.run(
            ["npm", "--prefix", "web", "run", "build", "--", "--outDir", str(directory), "--emptyOutDir"],
            cwd=service.ROOT, env=environment, check=True,
        )
    except subprocess.CalledProcessError as error:
        raise RuntimeError("前端构建失败，当前服务未重启。") from error
    return bundle_files(directory)


def verify(files, release):
    opener = build_opener(ProxyHandler({}))
    with opener.open(f"{service.URL}/api/health", timeout=3) as response:
        if json.load(response).get("release") != release:
            raise RuntimeError("上线验证失败，服务发布编号与本次构建不一致。")
    for path, expected in files.items():
        try:
            with opener.open(service.URL + path, timeout=3) as response:
                actual = response.read()
        except URLError as error:
            raise RuntimeError(f"上线验证无法读取 {path}。") from error
        if actual != expected:
            raise RuntimeError(f"上线验证失败，服务返回的 {path} 与本次构建不一致。")


def listener_ids(port):
    result = subprocess.run(
        ["lsof", "-nP", "-t", f"-iTCP:{port}", "-sTCP:LISTEN"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode not in (0, 1) or result.stderr:
        raise RuntimeError(f"无法确认端口 {port} 的占用者。")
    return {int(pid) for pid in result.stdout.split()}


def migrate_legacy():
    verified = {}
    for port, log_name in ((8765, "panel.log"), (service.PORT, "panel-inventory.log")):
        pids = listener_ids(port)
        if not pids or (port == service.PORT and service.INSTANCE.exists()):
            continue
        log_path = service.RUNTIME / log_name
        log = log_path.read_text() if log_path.is_file() else ""
        for pid in pids:
            cwd = subprocess.run(
                ["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"],
                capture_output=True, text=True, check=False,
            )
            if f"n{service.ROOT}" not in cwd.stdout.splitlines() or f"Started server process [{pid}]" not in log:
                raise RuntimeError(f"端口 {port} 的进程归属未通过校验。")
        verified[port] = pids

    for port, pids in verified.items():
        for pid in pids & listener_ids(port):
            try:
                os.kill(pid, signal.SIGTERM)
            except PermissionError as error:
                raise RuntimeError("当前沙箱无法停止旧实例。请在 Mac 终端运行同一条迁移部署命令。") from error
            except ProcessLookupError:
                continue
        if not service.wait_until(lambda: not listener_ids(port)):
            raise RuntimeError(f"旧实例未释放端口 {port}。")


def deploy(migrate=False):
    destination = service.ROOT / "web" / "dist"
    release = uuid4().hex[:8]
    with TemporaryDirectory(prefix="deploy-", dir=service.RUNTIME) as workspace:
        staged = Path(workspace) / "dist"
        previous = staged.with_name("previous")
        files = build(staged, release)
        (staged / "release.json").write_text(json.dumps({"release": release}))
        if migrate:
            migrate_legacy()
        service.stop()
        if destination.exists():
            destination.rename(previous)
        try:
            staged.rename(destination)
        except OSError:
            if previous.exists():
                previous.rename(destination)
            raise
        service.start()
        verify(files, release)
        print(f"部署完成 · 版本 {release} · {service.URL}")
