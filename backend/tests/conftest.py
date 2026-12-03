# -*- coding: utf-8 -*-
"""
pytest 公共夹具。

设计原则：测试只打「不该写库」的接口路径（未登录、越权、参数非法、伪造文件），
不改动真实业务数据。登录只读校验；临时操作员账号在会话结束后自动删除。

三级权限对应关系：
    admin_token  -> 总管理员 super_admin（种子账号，跨全部数据流）
    operator_auth -> 普通操作员 operator（自建临时账号，归默认数据流）
"""

import os
import sys

import pytest

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

# 测试期间不要开 reloader，也不要让后台清理线程跑起来
os.environ.setdefault("FLASK_DEBUG", "0")

from app import app as flask_app  # noqa: E402
from config import Config  # noqa: E402
from extensions import limiter  # noqa: E402
from utils.tenant_migrate import get_default_stream_id  # noqa: E402

# 临时操作员用户名 / 密码，仅测试期间存在
_TEMP_OPERATOR = "pytest_op"
_TEMP_OPERATOR_PWD = "op123456"


@pytest.fixture(scope="session")
def app():
    flask_app.config.update(TESTING=True)
    # 关掉限流：测试会连续登录/请求，不禁用会被 429 挡住，测的就不是鉴权逻辑了
    limiter.enabled = False
    with flask_app.app_context():
        yield flask_app


@pytest.fixture(scope="session")
def client(app):
    return app.test_client()


def login(client, username, password):
    return client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )


@pytest.fixture(scope="session")
def admin_token(client):
    """总管理员令牌：种子账号，对应新体系的 super_admin。"""
    resp = login(client, Config.DEFAULT_ADMIN_USER, Config.DEFAULT_ADMIN_PASSWORD)
    assert resp.status_code == 200, f"总管理员登录失败：{resp.get_json()}"
    return resp.get_json()["data"]["token"]


@pytest.fixture(scope="session")
def operator_token(client, app, admin_token):
    """
    普通操作员令牌：通过总管理员接口在默认数据流下创建临时账号，
    走完整 HTTP 链路；会话结束后由总管理员接口删除，避免污染真实账号。
    """
    admin_auth = {"Authorization": f"Bearer {admin_token}"}

    # 取默认数据流 id（板端上报等匿名数据归属的流）
    with app.app_context():
        stream_id = get_default_stream_id()

    # 清理上次异常退出可能残留的同名临时账号
    existing = client.get(
        f"/api/user/list?keyword={_TEMP_OPERATOR}", headers=admin_auth
    ).get_json()
    for row in (existing.get("data") or {}).get("items") or []:
        client.delete(f"/api/user/{row['id']}", headers=admin_auth)

    resp = client.post(
        "/api/user/create",
        json={
            "username": _TEMP_OPERATOR,
            "password": _TEMP_OPERATOR_PWD,
            "role": "operator",
            "stream_id": stream_id,
        },
        headers=admin_auth,
    )
    assert resp.status_code == 201, f"临时操作员创建失败：{resp.get_json()}"
    op_id = resp.get_json()["data"]["id"]

    login_resp = login(client, _TEMP_OPERATOR, _TEMP_OPERATOR_PWD)
    assert login_resp.status_code == 200, f"临时操作员登录失败：{login_resp.get_json()}"
    token = login_resp.get_json()["data"]["token"]

    yield token

    # 会话结束清理临时操作员
    client.delete(f"/api/user/{op_id}", headers=admin_auth)


@pytest.fixture(scope="session")
def auth(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture(scope="session")
def operator_auth(operator_token):
    return {"Authorization": f"Bearer {operator_token}"}


@pytest.fixture(scope="session")
def device_headers(app):
    return {"X-Device-Token": app.config["DEVICE_TOKEN"]}
