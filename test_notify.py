"""Offline tests with synthetic messages, temporary files and mock transports."""

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("notify", ROOT / "notify.py")
notify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notify)
WRAPPER = (ROOT / "smartd-wxpusher").read_text(encoding="utf-8")
FAKE = "SPT_fixture_only"
OK = {"code": 1000, "success": True, "data": [{"code": 1000}]}


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise AssertionError("no external requests in this test")


sys.addaudithook(offline)


class AlertTests(unittest.TestCase):
    def setUp(self):
        conn = mock.patch.object(notify.http.client, "HTTPSConnection")
        self.addCleanup(conn.stop)
        self.https = conn.start()
        self.conn = self.https.return_value
        self.resp = self.conn.getresponse.return_value
        self.resp.status = 200
        self.resp.read.return_value = json.dumps(OK).encode()

    def invoke(self, args):
        with mock.patch.object(notify, "read_token", return_value=FAKE), \
                contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            status = notify.main(args)
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))
        return status

    def test_preview_ignores_environment_and_never_reads_token(self):
        with mock.patch.dict(os.environ, {"SMARTD_FAILTYPE": "Temperature"}, clear=True), \
                mock.patch.object(notify, "read_token") as opened, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(notify.main([]), 0)
            self.assertEqual(notify.main(["--send"]), 64)
            self.assertEqual(notify.main(["--send", "private-name"]), 64)
            self.assertEqual(notify.main(["--send", "Health", "SelfTest"]), 64)
            opened.assert_not_called()
        text = out.getvalue()
        self.assertEqual(text.count("→"), 3)
        self.assertIn("健康状态异常", text)
        self.assertIn("读取硬盘健康状态失败", text)
        self.assertIn("通知测试", text)
        self.assertNotIn("Temperature", text)
        self.https.assert_not_called()

    def test_single_fixed_message(self):
        with mock.patch.dict(os.environ, {"SMARTD_DEVICE": "synthetic-device",
                                         "SMARTD_FULLMESSAGE": "synthetic-private-body"}, clear=True):
            self.assertEqual(self.invoke(["--send", "FailedHealthCheck"]), 0)
        self.https.assert_called_once_with("wxpusher.zjiecode.com", timeout=5)
        self.conn.request.assert_called_once()
        args, kw = self.conn.request.call_args
        self.assertEqual(args, ("POST", "/api/send/message/simple-push"))
        self.assertEqual(json.loads(kw["body"]), {
            "spt": FAKE, "contentType": 1,
            "content": "smartd：读取硬盘健康状态失败，请检查监控链路。",
        })
        self.resp.read.assert_called_once_with(65537)
        self.conn.close.assert_called_once()

    def test_redirects_and_http_errors(self):
        for status in (301, 302, 307, 308, 403, 503):
            with self.subTest(status=status):
                self.resp.status = status
                self.conn.request.reset_mock()
                self.assertEqual(self.invoke(["--send", "Health"]), 3)
                self.conn.request.assert_called_once()
        self.resp.read.assert_not_called()

    def test_errors_do_not_reveal_tokens_or_responses(self):
        self.conn.request.side_effect = TimeoutError(FAKE)
        self.assertEqual(self.invoke(["--send", "Health"]), 3)
        self.conn.request.side_effect = None
        for data in (b"X" * 65537, b"{", FAKE.encode(), b"[]"):
            self.resp.read.return_value = data
            self.assertEqual(self.invoke(["--send", "EmailTest"]), 4)

    def test_only_one_accepted_recipient(self):
        ok = {"code": 1000}
        self.assertTrue(notify.accepted(OK))
        self.assertTrue(notify.accepted({"code": 1000, "data": [ok]}))
        for data in (None, [], ok, [ok, ok], [None], [{"code": "1000"}],
                     [{"code": 1000, "success": False}], [{"code": 1001, "msg": FAKE}]):
            self.assertFalse(notify.accepted({"code": 1000, "data": data}))
        self.assertFalse(notify.accepted({"code": 1001, "data": [ok]}))
        self.assertFalse(notify.accepted(dict(OK, success=False)))
        self.assertFalse(notify.accepted(dict(OK, code="1000")))

    def test_root_sender_refused(self):
        with mock.patch.object(notify.os, "geteuid", return_value=0), \
                mock.patch.object(notify.os, "open") as opened:
            self.assertEqual(notify.main(["--send", "Health"]), 2)
            opened.assert_not_called()
        self.https.assert_not_called()

    @unittest.skipIf(os.geteuid() == 0, "run as an ordinary user for file tests")
    def test_private_file_only(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            p = Path(tmp) / "spt"
            with mock.patch.object(notify, "TOKEN_FILE", str(p)):
                self.assertEqual(notify.main(["--send", "Health"]), 2)
                p.write_bytes((FAKE + "\r\n").encode())
                p.chmod(0o600)
                self.assertEqual(notify.read_token(), FAKE)
                p.chmod(0o644)
                self.assertEqual(notify.main(["--send", "Health"]), 2)
                p.chmod(0o600)
                for raw in (b"SPT_", b"AT_fixture", b"SPT_A\nSPT_B", b"SPT_" + b"A" * 509):
                    p.write_bytes(raw)
                    self.assertEqual(notify.main(["--send", "Health"]), 2)
                p.write_bytes(FAKE.encode())
                with mock.patch.object(notify.os, "geteuid", return_value=p.stat().st_uid + 1):
                    self.assertEqual(notify.main(["--send", "Health"]), 2)
                linked = p.with_name("linked")
                os.link(p, linked)
                self.assertEqual(notify.main(["--send", "Health"]), 2)
                p.unlink()
                p.symlink_to(linked)
                self.assertEqual(notify.main(["--send", "Health"]), 2)
        self.https.assert_not_called()


class MailerTests(unittest.TestCase):
    def simulate(self, event, enabled=True, mail=0, push=0, args=None):
        # Intercept both commands before running the local shell with fake stdin.
        command = WRAPPER.replace("/usr/bin/mail ", "fixture_mail ")
        command = command.replace("/usr/bin/env -i ", "fixture_sender -i ")
        command = command.replace("[ -f /etc/wxpsmart/enabled ]", "true" if enabled else "false")
        self.assertNotIn("/usr/bin/mail ", command)
        self.assertNotIn("/usr/bin/env ", command)
        self.assertNotIn("/etc/wxpsmart/", command)
        prelude = """
exec 3>&1
fixture_mail() {
    IFS= read -r body
    printf 'mail|%s|%s|%s|%s|%s\\n' "$#" "$1" "$2" "$3" "$body" >&3
    return $sim_mail_status
}
fixture_sender() {
    if read -r ignored; then exit 77; fi
    printf 'send|%s\\n' "$*" >&3
    return $sim_send_status
}
"""
        if args is None:
            args = ["-s", "synthetic alert", "demo@example.invalid"]
        return subprocess.run(
            ["/bin/sh", "-c", prelude + command, "fixture", *args], timeout=3,
            env={"SMARTD_FAILTYPE": event, "PATH": "/nonexistent",
                 "sim_mail_status": str(mail), "sim_send_status": str(push)},
            input="synthetic body\nextra line\n", text=True, capture_output=True,
        )

    def test_original_mail_only_when_disabled(self):
        result = self.simulate("Health", enabled=False)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "mail|3|-s|synthetic alert|demo@example.invalid|synthetic body\n")
        self.assertEqual(result.stderr, "")

    def test_existing_mail_runs_first_and_only_category_passed(self):
        for event in (*notify.TEXT, "unrecognized payload"):
            with self.subTest(event=event):
                result = self.simulate(event)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                mail, send = result.stdout.splitlines()
                self.assertTrue(mail.startswith("mail|"))
                expected = event if event in notify.TEXT else "Other"
                self.assertEqual(send, "send|-i PATH=/usr/bin:/bin /usr/sbin/runuser -u wxpsmart -- "
                                 "/usr/bin/timeout -k 2s 10s /usr/bin/python3 -I -S -B "
                                 "/usr/local/libexec/wxpsmart/notify.py --send " + expected)

    def test_independent_failures_keep_mail_exit_code(self):
        for mail, push in ((8, 0), (0, 3), (9, 4)):
            result = self.simulate("Health", mail=mail, push=push)
            self.assertEqual(result.returncode, mail)
            self.assertIn("--send Health", result.stdout)
            self.assertEqual(result.stderr,
                             f"WxPusher hook failed (status {push})\n" if push else "")

    def test_nomailer_is_not_supported(self):
        result = self.simulate("Health", args=[])
        self.assertEqual((result.returncode, result.stdout, result.stderr), (64, "", ""))


if __name__ == "__main__":
    unittest.main(verbosity=2)
