"""Preview smartd notifications locally, or send one explicit personal alert."""

from contextlib import closing
import http.client
import json
import os
import re
import stat
import sys

TOKEN_FILE = "/etc/wxpsmart/spt"
HOST = "wxpusher.zjiecode.com"
PATH = "/api/send/message/simple-push"
LIMIT = 64 * 1024

TEXT = {
    "Health": "smartd：硬盘健康状态异常，请尽快核对 NAS 和备份。",
    "FailedHealthCheck": "smartd：读取硬盘健康状态失败，请检查监控链路。",
    "EmailTest": "smartd：这是一次通知测试。",
    "SelfTest": "smartd：硬盘自检失败次数增加，请在本地核对。",
    "ErrorCount": "smartd：硬盘错误日志计数增加，请在本地核对。",
    "CurrentPendingSector": "smartd：发现待重新分配的扇区，请核对备份和磁盘状态。",
    "OfflineUncorrectableSector": "smartd：离线检查或自检发现不可读扇区，请核对备份。",
    "Temperature": "smartd：硬盘温度达到告警阈值，请在本地核对。",
    "Other": "smartd：有新的硬盘监控提醒，请在本地核对。",
}


def read_token():
    """Use one private file belonging to the unprivileged caller."""
    uid = os.geteuid()
    if uid == 0:
        raise PermissionError
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(TOKEN_FILE, flags)
    try:
        st = os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != uid
                or stat.S_IMODE(st.st_mode) not in (0o400, 0o600) or st.st_size > 512):
            raise PermissionError
        raw = os.read(fd, 513)
        if len(raw) != st.st_size:
            raise ValueError
    finally:
        os.close(fd)
    match = re.fullmatch(rb"(SPT_[A-Za-z0-9_-]+)(?:\r?\n)?", raw)
    if not match:
        raise ValueError
    return match.group(1).decode("ascii")


def accepted(result):
    def ok(item):
        return (isinstance(item, dict) and type(item.get("code")) is int
                and item["code"] == 1000 and item.get("success", True) is True)

    if not ok(result):
        return False
    items = result.get("data")
    return isinstance(items, list) and len(items) == 1 and ok(items[0])


def send(kind):
    try:
        token = read_token()
    except (OSError, ValueError):
        return 2
    payload = {"spt": token, "content": TEXT[kind], "contentType": 1}
    try:
        # One direct TLS request. Do not follow redirects or print server data.
        with closing(http.client.HTTPSConnection(HOST, timeout=5)) as conn:
            conn.request("POST", PATH,
                         body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                         headers={"Content-Type": "application/json; charset=utf-8"})
            resp = conn.getresponse()
            if resp.status != 200:
                return 3
            raw = resp.read(LIMIT + 1)
    except (OSError, http.client.HTTPException):
        return 3
    if len(raw) > LIMIT:
        return 4
    try:
        return 0 if accepted(json.loads(raw)) else 4
    except (ValueError, RecursionError):
        return 4


def main(args):
    if args and args[0] == "--send":
        if len(args) != 2 or args[1] not in TEXT:
            return 64
        return send(args[1])
    kinds = args or ["Health", "FailedHealthCheck", "EmailTest"]
    if any(name not in TEXT for name in kinds):
        return 64
    for name in kinds:
        print(f"{name} → {TEXT[name]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
