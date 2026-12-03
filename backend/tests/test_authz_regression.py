# -*- coding: utf-8 -*-
"""
M10 回归用例：越权、令牌失效、幂等键。

清单要求的四个越权用例：
    1. 二级操作员带别的流的 stream_id —— 读不到、删不动；
    2. 伪造 token —— 401；
    3. 过期 token —— 401；
    4. 改密之后旧 token —— 401。

另外验两件事：
    · user 表确实补上了 token_version 列，签发出来的令牌里带着 tv；
    · 带 Idempotency-Key 的写请求重复提交只执行一次，第二次原样回放。

跑法（在 backend 目录）：
    .\\venv\\Scripts\\python.exe -m pytest tests\\test_authz_regression.py -v

只造临时数据、测完删干净，不动真实账号和真实记录。
"""

import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from config import Config
from extensions import db
from models import SortRecord, Stream, User
from utils.tenant_migrate import get_default_stream_id

TMP_PREFIX = "pytest_m10_"


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _login(client, username, password):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def _flush(app):
    """
    上报走批量写队列（最多等一个 tick 才落库），断言库里的行数前必须先冲一次。

    直接调 flush() 而不是 sleep：测试不能靠时序，靠时序的用例在慢机器上必然偶发失败。
    """
    from services import write_buffer

    with app.app_context():
        write_buffer.flush()


@pytest.fixture()
def other_stream(app):
    """
    造一条「别的数据流」+ 一条属于它的记录，测完删干净。

    直接写库而不是走注册接口：注册会消耗真实名额，测试不该动配额。
    """
    with app.app_context():
        s = Stream(
            name="pytest_stream_" + uuid.uuid4().hex[:6],
            note="临时：越权用例，测完自动删除",
            is_active=True,
        )
        db.session.add(s)
        db.session.flush()
        rec = SortRecord(
            fruit_type="lemon",
            result="good",
            confidence=0.9,
            area=1000,
            stream_id=s.id,
            create_time=datetime.now(),
        )
        db.session.add(rec)
        db.session.commit()
        sid, rid = s.id, rec.id

    yield sid, rid

    with app.app_context():
        SortRecord.query.filter_by(id=rid).delete()
        Stream.query.filter_by(id=sid).delete()
        db.session.commit()


@pytest.fixture()
def group_admin(app, client, auth):
    """
    造一个归属默认流的一级管理员（临时），测完删掉。

    一级管理员能删别流的记录吗？必须在后端被挡成 404 ——
    这是「越权」和「不存在」故意不做区分，免得让人探到别流有没有这条记录。
    """
    # 用户名带随机后缀：这个 fixture 每个用例都会重建一次，
    # 用固定名字时一旦上一个用例的清理没跑完（断言失败中断），下一次就会撞「用户名已存在」
    username = TMP_PREFIX + "ga_" + uuid.uuid4().hex[:6]
    password = "ga123456"

    with app.app_context():
        stream_id = get_default_stream_id()
        existing = User.query.filter_by(username=username).first()
        if existing is not None:
            db.session.delete(existing)
            db.session.commit()

    resp = client.post(
        "/api/user/create",
        json={"username": username, "password": password, "role": "group_admin", "stream_id": stream_id},
        headers=auth,
    )
    assert resp.status_code == 201, f"临时一级管理员创建失败：{resp.get_json()}"
    uid = resp.get_json()["data"]["id"]

    token = _login(client, username, password).get_json()["data"]["token"]

    yield {"token": token, "id": uid, "stream_id": stream_id}

    # 一级管理员被删前先停用，避免删除时 stream.owner 指向处理出错；直接删也可以
    with app.app_context():
        row = User.query.filter_by(id=uid).first()
        if row is not None:
            stream = Stream.query.filter_by(id=row.stream_id).first()
            if stream is not None and stream.owner_id == row.id:
                stream.owner_id = None
            db.session.delete(row)
            db.session.commit()


@pytest.fixture()
def fake_redis(monkeypatch):
    """把 kv 换成进程内假 Redis，用于验幂等（本地开发往往没起 Redis）。"""
    fakeredis = pytest.importorskip("fakeredis")
    from utils import kv

    client = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(kv, "_client", client, raising=False)
    monkeypatch.setattr(kv, "_URL", "redis://fake", raising=False)
    monkeypatch.setattr(kv, "_SWITCH", True, raising=False)
    monkeypatch.setattr(kv, "_checked", True, raising=False)
    monkeypatch.setattr(kv, "_failed", False, raising=False)
    yield client
    monkeypatch.setattr(kv, "_client", None, raising=False)


# ---------------------------------------------------------------- 用例 1：越权读
def test_operator_cannot_read_other_stream_records(client, operator_auth, other_stream):
    """
    二级操作员带别流的 stream_id 查列表：结果只可能是自己流的。

    二级账号的 data scope 在后端由 current_stream_id() 决定，
    URL 上的 stream_id 对它完全无效 —— 这正是「前端藏按钮」和「后端真拦截」的区别。
    """
    sid, rid = other_stream
    resp = client.get(f"/api/record/list?stream_id={sid}", headers=operator_auth)
    assert resp.status_code == 200
    ids = [row["id"] for row in (resp.get_json().get("data") or {}).get("items") or []]
    assert rid not in ids, "二级操作员不应看到别流的记录"


# ---------------------------------------------------------------- 用例 1b：越权写
def test_group_admin_cannot_delete_other_stream_record(client, other_stream, group_admin):
    """一级管理员跨流删除：必须是 404，而不是删成功。"""
    _, rid = other_stream
    resp = client.delete(f"/api/record/{rid}", headers=_auth(group_admin["token"]))
    assert resp.status_code == 404
    assert resp.get_json()["code"] == 404


def test_operator_cannot_delete_anything(client, other_stream, operator_auth):
    """二级操作员连删除接口的权限都没有：403。"""
    _, rid = other_stream
    resp = client.delete(f"/api/record/{rid}", headers=operator_auth)
    assert resp.status_code == 403


# ---------------------------------------------------------------- 用例 2：伪造 token
def test_forged_token_rejected(client):
    forged = jwt.encode({"uid": 1, "tv": 0}, "definitely-not-the-secret", algorithm="HS256")
    resp = client.get("/api/record/list", headers=_auth(forged))
    assert resp.status_code == 401


# ---------------------------------------------------------------- 用例 3：过期 token
def test_expired_token_rejected(client, group_admin):
    """用正确的密钥签、但过期时间在过去：必须按过期处理，不能当有效令牌。"""
    now = datetime.now(timezone.utc)
    expired = jwt.encode(
        {
            "uid": group_admin["id"],
            "username": "expired_case",
            "role": "group_admin",
            "tv": 0,
            "iat": now - timedelta(hours=10),
            "exp": now - timedelta(hours=1),
        },
        Config.JWT_SECRET,
        algorithm="HS256",
    )
    resp = client.get("/api/record/list", headers=_auth(expired))
    assert resp.status_code == 401
    assert "过期" in resp.get_json()["msg"] or resp.get_json()["code"] == 401


# ---------------------------------------------------------------- 用例 4：改密后旧 token
def test_old_token_dies_after_password_change(app, client, auth):
    """
    改密之后，旧令牌下一次请求就该 401（M10 的核心）。

    改造前这种情况要等 8 小时自然过期 —— 也就是「密码泄漏后改了密码也没用」。
    """
    username = TMP_PREFIX + "pw"
    old_pwd, new_pwd = "pw123456", "pw654321"

    with app.app_context():
        existing = User.query.filter_by(username=username).first()
        if existing is not None:
            db.session.delete(existing)
            db.session.commit()
        stream_id = get_default_stream_id()

    resp = client.post(
        "/api/user/create",
        json={"username": username, "password": old_pwd, "role": "operator", "stream_id": stream_id},
        headers=auth,
    )
    assert resp.status_code == 201, resp.get_json()
    uid = resp.get_json()["data"]["id"]

    old_token = _login(client, username, old_pwd).get_json()["data"]["token"]

    # 改密前旧令牌是好的
    assert client.get("/api/auth/me", headers=_auth(old_token)).status_code == 200

    changed = client.post(
        "/api/auth/password",
        json={"old_password": old_pwd, "new_password": new_pwd},
        headers=_auth(old_token),
    )
    assert changed.status_code == 200, changed.get_json()

    # 同一个令牌立刻失效
    after = client.get("/api/auth/me", headers=_auth(old_token))
    assert after.status_code == 401
    assert "失效" in after.get_json()["msg"]

    # 新密码能正常登录，新令牌可用
    fresh = _login(client, username, new_pwd)
    assert fresh.status_code == 200
    new_token = fresh.get_json()["data"]["token"]
    assert client.get("/api/auth/me", headers=_auth(new_token)).status_code == 200

    with app.app_context():
        row = User.query.filter_by(id=uid).first()
        if row is not None:
            db.session.delete(row)
            db.session.commit()


# ---------------------------------------------------------------- 环境与字段
def test_token_version_column_and_payload(app, client, auth):
    """迁移补了列，签发的令牌里带着 tv，而且和库里的值一致。"""
    with app.app_context():
        me = User.query.filter_by(username=Config.DEFAULT_ADMIN_USER).first()
        assert hasattr(me, "token_version")
        assert int(me.token_version or 0) >= 0
        db_tv = int(me.token_version or 0)

    payload = jwt.decode(auth["Authorization"].split()[1], Config.JWT_SECRET, algorithms=["HS256"])
    assert "tv" in payload
    assert int(payload["tv"]) == db_tv


def test_disable_kills_token(app, client, auth):
    """被停用的账号，手里那张还没过期的令牌也必须立刻 401（不只是 is_active 一步）。"""
    username = TMP_PREFIX + "ban"
    password = "ban123456"

    with app.app_context():
        existing = User.query.filter_by(username=username).first()
        if existing is not None:
            db.session.delete(existing)
            db.session.commit()
        stream_id = get_default_stream_id()

    resp = client.post(
        "/api/user/create",
        json={"username": username, "password": password, "role": "operator", "stream_id": stream_id},
        headers=auth,
    )
    assert resp.status_code == 201, resp.get_json()
    uid = resp.get_json()["data"]["id"]
    token = _login(client, username, password).get_json()["data"]["token"]
    assert client.get("/api/auth/me", headers=_auth(token)).status_code == 200

    banned = client.put(f"/api/user/{uid}/status", json={"is_active": False}, headers=auth)
    assert banned.status_code == 200

    assert client.get("/api/auth/me", headers=_auth(token)).status_code == 401

    with app.app_context():
        row = User.query.filter_by(id=uid).first()
        if row is not None:
            db.session.delete(row)
            db.session.commit()


# ---------------------------------------------------------------- 幂等键
def test_idempotent_report_only_once(app, client, device_headers, fake_redis):
    """
    同一个 Idempotency-Key 连发两次上报：库里只多一条，第二次是回放。

    这正是「板子网络超时后重发」的场景：不幂等就会多记一条不合格的重复数据。
    """
    key = "case-" + uuid.uuid4().hex

    _flush(app)
    with app.app_context():
        before = SortRecord.query.count()

    first = client.post(
        "/api/device/report",
        data={"fruit_type": "lemon", "result": "good", "confidence": "0.9", "area": "1200"},
        content_type="multipart/form-data",
        headers={**device_headers, "Idempotency-Key": key},
    )
    assert first.status_code == 201, first.get_json()
    _flush(app)

    second = client.post(
        "/api/device/report",
        data={"fruit_type": "lemon", "result": "good", "confidence": "0.9", "area": "1200"},
        content_type="multipart/form-data",
        headers={**device_headers, "Idempotency-Key": key},
    )
    assert second.status_code == 201
    body = second.get_json()
    assert body.get("replayed") is True
    assert body["data"]["id"] == first.get_json()["data"]["id"]
    _flush(app)

    with app.app_context():
        after = SortRecord.query.count()
        assert after == before + 1, f"重复提交不应多写记录：{before} -> {after}"
        # 清掉这条测试记录（没带图，只有行）
        SortRecord.query.filter_by(id=first.get_json()["data"]["id"]).delete()
        db.session.commit()


def test_idempotent_failure_can_retry(client, device_headers, fake_redis):
    """
    第一次失败（4xx）不占用幂等键：改正参数后用同一个键重发，要能正常执行。

    这条防的是「键被一次参数错误永久锁死 5 分钟」。
    """
    key = "case-bad-" + uuid.uuid4().hex
    bad = client.post(
        "/api/device/report",
        data={"fruit_type": "lemon", "result": "bad-value"},
        content_type="multipart/form-data",
        headers={**device_headers, "Idempotency-Key": key},
    )
    assert bad.status_code == 400

    good = client.post(
        "/api/device/report",
        data={"fruit_type": "lemon", "result": "good", "confidence": "0.9", "area": "1200"},
        content_type="multipart/form-data",
        headers={**device_headers, "Idempotency-Key": key},
    )
    assert good.status_code in (200, 201), good.get_json()

    _flush(client.application)
    with client.application.app_context():
        SortRecord.query.filter_by(id=good.get_json()["data"]["id"]).delete()
        db.session.commit()


def test_without_idempotency_key_still_works(client, device_headers):
    """不带幂等键时行为与改造前完全一致（老固件不受影响）。"""
    resp = client.post(
        "/api/device/report",
        data={"fruit_type": "lemon", "result": "good", "confidence": "0.9", "area": "1200"},
        content_type="multipart/form-data",
        headers=device_headers,
    )
    assert resp.status_code == 201
    assert "replayed" not in resp.get_json()

    _flush(client.application)
    with client.application.app_context():
        SortRecord.query.filter_by(id=resp.get_json()["data"]["id"]).delete()
        db.session.commit()
