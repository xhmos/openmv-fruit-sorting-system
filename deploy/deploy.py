# -*- coding: utf-8 -*-
"""
一键部署：本地构建 → SFTP 同步代码 → 远程重建容器 → 健康检查。

为什么要有这个脚本：
    之前每次改代码都要现场拼 paramiko 上传脚本，容易漏文件（比如只传了
    Intro.vue 忘了 router/index.js），也容易把 .env、logs 这种不该覆盖的
    东西顶上去。这里把"要传什么、跳过什么"写成常量，跑一遍就同步干净。

用法（在项目根目录执行）：
    python deploy/deploy.py                       # 传代码 + 重建前后端
    python deploy/deploy.py --only frontend       # 只动前端
    python deploy/deploy.py --skip-build          # 跳过本地 npm run build
    python deploy/deploy.py --dry-run             # 只列出要传的文件，不执行

凭据优先级：命令行参数 > 环境变量 > deploy/deploy.env（这个文件不进仓库）
    DEPLOY_HOST / DEPLOY_USER / DEPLOY_PASSWORD
"""

import argparse
import fnmatch
import os
import subprocess
import sys
import time

try:
    import paramiko
except ImportError:
    print("缺少 paramiko：pip install paramiko")
    sys.exit(1)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))

# 上传范围：只传运行需要的代码，运行时产物一律不碰
INCLUDE = [
    "backend/routes",
    "backend/services",
    "backend/utils",
    "backend/tests",
    "backend/app.py",
    "backend/config.py",
    "backend/extensions.py",
    "backend/models.py",
    "backend/wsgi.py",
    "backend/requirements.txt",
    "backend/Dockerfile",
    "frontend/src",
    "frontend/public",
    "frontend/index.html",
    "frontend/package.json",
    "frontend/package-lock.json",
    "frontend/vite.config.js",
    "frontend/Dockerfile",
    "frontend/nginx.conf",
    "openmv_script",
    "docker-compose.yml",
]

# 这些目录/文件即使落在 INCLUDE 里也不传
EXCLUDE_DIRS = {"venv", "node_modules", "dist", "__pycache__", ".git", "logs", "uploads", ".vite"}
EXCLUDE_FILES = {"*.pyc", "*.log", ".env", ".env.local", "*.tmp", "*.bak", "Thumbs.db"}


def iter_files():
    for item in INCLUDE:
        path = os.path.join(ROOT, item)
        if not os.path.exists(path):
            continue
        if os.path.isfile(path):
            rel = item.replace(os.sep, "/")
            if not _skip(rel):
                yield path, rel
            continue
        for dirpath, dirnames, filenames in os.walk(path):
            dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS]
            for name in filenames:
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, ROOT).replace(os.sep, "/")
                if not _skip(rel):
                    yield full, rel


def _skip(rel):
    base = os.path.basename(rel)
    for pat in EXCLUDE_FILES:
        if fnmatch.fnmatch(base, pat):
            return True
    parts = rel.split("/")
    return any(p in EXCLUDE_DIRS for p in parts)


def read_env_file():
    path = os.path.join(ROOT, "deploy", "deploy.env")
    values = {}
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()
    return values


def build_frontend():
    print(">> 本地构建前端 dist")
    subprocess.run(
        ["npm", "run", "build"],
        cwd=os.path.join(ROOT, "frontend"),
        check=True,
        shell=(os.name == "nt"),
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.getenv("DEPLOY_HOST"))
    ap.add_argument("--user", default=os.getenv("DEPLOY_USER"))
    ap.add_argument("--password", default=os.getenv("DEPLOY_PASSWORD"))
    ap.add_argument("--remote", default="/home/ubuntu/openMV", help="服务器上的项目目录")
    ap.add_argument("--only", choices=["frontend", "backend"], help="只重建一个服务")
    ap.add_argument("--skip-build", action="store_true", help="跳过本地 npm build（只改了后端时用）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    env_file = read_env_file()
    host = args.host or env_file.get("DEPLOY_HOST")
    user = args.user or env_file.get("DEPLOY_USER")
    password = args.password or env_file.get("DEPLOY_PASSWORD")

    if not (host and user and password):
        print("缺少服务器凭据：用 --host/--user/--password，或写 deploy/deploy.env")
        sys.exit(1)

    files = list(iter_files())
    print(">> 待上传 %d 个文件 -> %s:%s" % (len(files), host, args.remote))

    if args.dry_run:
        for _, rel in files:
            print("   ", rel)
        return

    if not args.skip_build:
        build_frontend()

    print(">> 连接服务器")
    cli = paramiko.SSHClient()
    cli.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cli.connect(host, username=user, password=password, timeout=25)

    sftp = cli.open_sftp()
    uploaded = 0
    for full, rel in files:
        remote_path = os.path.join(args.remote, rel).replace(os.sep, "/")
        remote_dir = os.path.dirname(remote_path)
        try:
            sftp.stat(remote_dir)
        except IOError:
            cli.exec_command("mkdir -p %s" % remote_dir)
            time.sleep(0.05)
        sftp.put(full, remote_path)
        uploaded += 1
    sftp.close()
    print(">> 上传完成：%d 个文件" % uploaded)

    services = args.only or "backend frontend"
    cmd = "cd %s && docker compose up -d --build %s 2>&1 | tail -6" % (args.remote, services)
    stdin, stdout, stderr = cli.exec_command(cmd, timeout=600)
    print(stdout.read().decode("utf-8", "ignore").strip())

    # 健康检查：容器活着 + 首页能出 200
    stdin, stdout, stderr = cli.exec_command(
        'sleep 3; docker ps --format "{{.Names}} {{.Status}}"; '
        'curl -s -o /dev/null -w "home=%{http_code}\\n" http://127.0.0.1/; '
        'curl -s -o /dev/null -w "api=%{http_code}\\n" http://127.0.0.1/api/health',
        timeout=120,
    )
    print(stdout.read().decode("utf-8", "ignore").strip())
    cli.close()
    print(">> 完成")


if __name__ == "__main__":
    main()
