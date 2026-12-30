"""经原始字节请求验证 CLI 和回环 HTTP 的解析边界。"""

import json
import os
import subprocess
import sys
import unittest
import uuid
from http.client import HTTPConnection
from pathlib import Path

from bank import BASE

LIMIT = 1024 * 1024
# 仅在该测试的私有运行目录留下标记，验证拒绝请求确实没有启动用户程序。
JAVA = """public class Main {
    /** 将运行证据写入本例专属目录，不使用命令行参数。 */
    public static void main(String[] args) throws Exception {
        java.nio.file.Files.writeString(java.nio.file.Path.of("..", "executed.txt"), "42");
        System.out.print(42);
    }
}"""
DUPLICATE = "JSON 对象包含重复字段"


class RequestBoundary(unittest.TestCase):
    """从两个正式入口检查参数覆盖、授权和请求体大小。"""

    def setUp(self):
        """为每项测试分配新的独立库和 Java 临时目录。"""
        self.root = Path(r"D:\Codex\AlgoDrill\tests") / uuid.uuid4().hex
        self.home = self.root / "db"
        self.marker = self.root / "runs" / "executed.txt"
        self.env = dict(
            os.environ,
            ALGODRILL_HOME=str(self.home),
            ALGODRILL_TEMP=str(self.marker.parent),
        )

    def cli(self, raw):
        """保留重复字段，传入原始字节并返回进程退出码和 JSON 回执。"""
        p = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(BASE / "app.py")],
            input=raw,
            env=self.env,
            capture_output=True,
            timeout=45,
        )
        return p.returncode, json.loads(p.stdout)

    def test_before_storage(self):
        """即使重复值相同或字段经过转义，也要在首次建库前拒绝。"""
        for raw in (
            rb'{"action":"profile","action":"list"}',
            rb'{"action":"changes","consent":false,"consent":true,"after":0}',
            rb'{"action":"dispatch","packet":{"owner":"A","owner":"B"}}',
            rb'{"action":"list","items":[{"a":1,"\u0061":1}]}',
        ):
            with self.subTest(raw=raw):
                self.assertEqual(self.cli(raw), (1, {"error": DUPLICATE}))
                self.assertFalse(self.home.exists())

    def test_cli_size(self):
        """按字节限制 stdin，合法 JSON 仅多一个空格也不能超限。"""
        payload = b'{"action":"list"}'.ljust(LIMIT)
        self.assertEqual(self.cli(payload + b" ")[0], 1)
        self.assertFalse(self.home.exists())
        self.assertEqual(self.cli(payload), (0, []))

    def check_java(self, send, sid, ok, bad):
        """比较重复授权与唯一授权，核查执行标记和正式提交数量。"""
        status, view = send(json.dumps(dict(action="view", sid=sid)).encode())
        self.assertEqual(status, ok)
        key = view["tasks"][0]["problem"]
        prefix = json.dumps(
            dict(action="submit", sid=sid, problem=key, source=JAVA, rev=0)
        ).encode()[:-1]
        status, reply = send(prefix + b',"trusted":false,"trusted":true}')
        self.assertEqual(
            (status, reply.get("error"), self.marker.exists()), (bad, DUPLICATE, False)
        )
        self.assertEqual(
            self.cli(b'{"action":"changes","after":0,"consent":true}'), (0, [])
        )
        status, reply = send(prefix + b',"trusted":true}')
        self.assertEqual(status, ok)
        self.assertEqual(reply["stdout"], "42")
        self.assertEqual(self.marker.read_text(), "42")
        self.assertEqual(reply["verdict"], "WA")
        status, rows = self.cli(b'{"action":"changes","after":0,"consent":true}')
        self.assertEqual(
            (status, [row["id"] for row in rows]), (0, [reply["submission"]])
        )

    def test_cli_trust(self):
        """通过 stdin 复现 trusted 覆盖并验证正常提交。"""
        status, task = self.cli(b'{"action":"new"}')
        self.assertEqual(status, 0)
        self.check_java(self.cli, task["sid"], 0, 1)

    def test_http_trust(self):
        """用真实回环服务发送原始 HTTP 正文，最后关闭本次服务。"""
        status, opened = self.cli(b'{"action":"daily","choice":"start"}')
        self.assertEqual(status, 0)
        base, fragment = opened["url"].split("/#")
        sid, secret = fragment.split(".")

        def post(raw):
            """在当前场次提交原始字节，返回状态及响应对象。"""
            conn = HTTPConnection(base.split("//")[1], timeout=30)
            try:
                conn.request(
                    "POST",
                    "/api",
                    raw,
                    {
                        "Content-Type": "application/json",
                        "Origin": base,
                        "X-Session": secret,
                    },
                )
                reply = conn.getresponse()
                return reply.status, json.loads(reply.read())
            finally:
                conn.close()

        try:
            self.check_java(post, sid, 200, 400)
            prefix = json.dumps(dict(sid=sid, action="view")).encode()[:-1]
            for tail in (
                b',"action":"stop"}',
                b',"packet":{"id":1,"id":2}}',
                b',"consent":false,"consent":true}',
            ):
                self.assertEqual(post(prefix + tail), (400, {"error": DUPLICATE}))
            payload = (prefix + b"}").ljust(LIMIT)
            self.assertEqual(post(payload)[0], 200)
            self.assertEqual(post(payload + b" ")[0], 400)
        finally:
            self.assertEqual(
                post(json.dumps(dict(action="stop", sid=sid)).encode())[0], 200
            )
