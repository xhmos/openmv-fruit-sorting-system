# -*- coding: utf-8 -*-
"""
日志落地。

原来只有 print，服务在后台跑时什么都看不到，出了问题只能靠复现。
这里改成标准 logging：同时输出到控制台和 backend/logs/app.log，
按天轮转，保留 14 天，Werkzeug 的访问日志也一并写进去。
"""

import logging
import os
from logging.handlers import TimedRotatingFileHandler

LOG_FORMAT = "%(asctime)s [%(levelname)s] [%(request_id)s] %(name)s: %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


class RequestIdFilter(logging.Filter):
    """
    给每条日志挂上请求 id（M9）。

    为什么用 filter 而不是在各处自己拼：
        werkzeug 的访问日志、第三方库、业务代码都往根 logger 写，
        在 handler 这一层统一注入最省事，也不会漏。
        没在请求上下文里（启动日志、后台线程）就填 "-"，格式仍然对得上。
    """

    def filter(self, record):
        try:
            from flask import g, has_request_context

            record.request_id = getattr(g, "request_id", "-") if has_request_context() else "-"
        except Exception:
            record.request_id = "-"
        return True


def setup_logging(log_dir=None, level=logging.INFO, backup_days=14):
    """初始化根 logger，返回日志文件路径。重复调用是安全的（会先清掉旧 handler）。"""
    from config import BASE_DIR

    target = log_dir or os.path.join(BASE_DIR, "logs")
    os.makedirs(target, exist_ok=True)
    log_file = os.path.join(target, "app.log")

    formatter = logging.Formatter(LOG_FORMAT, DATE_FORMAT)
    rid_filter = RequestIdFilter()

    file_handler = TimedRotatingFileHandler(
        log_file, when="midnight", backupCount=backup_days, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(level)
    file_handler.addFilter(rid_filter)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    console_handler.setLevel(level)
    console_handler.addFilter(rid_filter)

    root = logging.getLogger()
    root.setLevel(level)
    for old in list(root.handlers):
        root.removeHandler(old)
    root.addHandler(file_handler)
    root.addHandler(console_handler)

    # 让 Flask / Werkzeug 的请求日志也进同一个文件（"GET /api/... 200" 那些）
    logging.getLogger("werkzeug").setLevel(level)

    return log_file
