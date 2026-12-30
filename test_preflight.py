"""运行前检测和 Windows 原生评测入口回归。"""

import json
import os
import subprocess
import sys
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from preflight import detect_nontermination


def main(body, methods=""):
    return (
        "public class Main { public static void main(String[] args) {"
        + body + "} " + methods + "}"
    )


class StaticPreflight(unittest.TestCase):
    def test_loops(self):
        for body in (
            "while(true){}", "for(;;){}", "while(true){continue;}",
            "int i=0; while(true){i++;}", "for(;;);", "while(true);",
        ):
            with self.subTest(body=body):
                self.assertEqual(detect_nontermination(main(body))[0], "TLE")

    def test_recursion(self):
        for definition in (
            "static int f(int x){return f(x-1);}",
            "static void f(){f();}",
            "static long f(long x){return f(x+1);}",
        ):
            with self.subTest(definition=definition):
                self.assertEqual(detect_nontermination(main("", definition))[0], "RE")
        self.assertEqual(detect_nontermination(main("main(args);"))[0], "RE")

    def test_non_matches(self):
        cases = (
            main("while(true){break;}"),
            main("do { break; } while(true);"),
            main("do if(args.length==0)break; while(true);"),
            main("for(;;){if(args.length==0) break;}"),
            main('System.out.println("while(true){}"); /* for(;;){} */'),
            main('String s = """\nwhile(true){}\n""";'),
            main("int i=0; while(i<3){i++;}"),
            main("", "static int f(int x){if(x<=0)return 0;return f(x-1);}"),
            main("", "static int f(int x){return g(x);} static int g(int x){return x;}"),
            main("while(System.nanoTime()!=0){}"),
            main("// while(true){}\nSystem.out.print(42);"),
            main('System.out.print("\\u0061");'),
        )
        for source in cases:
            with self.subTest(source=source):
                self.assertIsNone(detect_nontermination(source))


@unittest.skipUnless(os.name == "nt", "Windows 原生 JDK 和 Job Object 验证")
class NativePreflight(unittest.TestCase):
    def test_judge_skips_user_process_after_compile(self):
        from judge import execute, judge
        for code, expected in (
            (main("while(true){}"), "TLE"),
            (main("f();", "static void f(){f();}"), "RE"),
        ):
            with self.subTest(expected=expected):
                # 调用真实 javac，但检查没有启动用户 Java 进程。
                with patch("judge.execute", side_effect=execute) as run:
                    result = judge(code, [{"input": ""}], trusted=True)
                    self.assertEqual(run.call_count, 1)
                    self.assertEqual(run.call_args.args[1][0], "javac")
                self.assertTrue(result["preflight"])
                self.assertEqual((result["verdict"], result["ms"], result["mib"]),
                                 (expected, 0, 0))

    def test_valid_program_still_runs(self):
        from judge import judge
        result = judge(main("do { break; } while(true); System.out.print(f(4));",
                            "static int f(int x){if(x<=1)return 1;return x*f(x-1);}"),
                       [{"input": ""}], trusted=True)
        self.assertEqual((result["verdict"], result["stdout"]), ("OK", "24"))
        self.assertNotIn("preflight", result)

    def test_untrusted_still_rejected(self):
        from judge import judge
        with self.assertRaises(PermissionError):
            judge(main("while(true){}"), [{"input": ""}], trusted=False)

    def test_preflight_is_not_formal_submission(self):
        root = Path(r"D:\Codex\AlgoDrill\tests") / uuid.uuid4().hex
        env = dict(os.environ, ALGODRILL_HOME=str(root / "db"),
                   ALGODRILL_TEMP=str(root / "runs"))
        def cli(action, **data):
            result = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name("app.py"))],
                input=json.dumps(dict(action=action, **data)).encode(),
                capture_output=True, env=env, timeout=45,
            )
            self.assertEqual(result.returncode, 0, result.stdout.decode("utf-8"))
            return json.loads(result.stdout)
        sid = cli("new")["sid"]
        task = cli("view", sid=sid)["tasks"][0]
        result = cli("submit", sid=sid, problem=task["problem"], rev=task["rev"],
                     source=main("while(true){}"), trusted=True, independent=True)
        self.assertTrue(result["preflight"])
        self.assertNotIn("submission", result)
        self.assertEqual(cli("changes", after=0, consent=True), [])

    def test_runtime_limit_remains(self):
        from judge import judge
        result = judge(main("while(System.nanoTime()!=0){}"),
                       [{"input": ""}], trusted=True)
        self.assertEqual(result["verdict"], "TLE")
        self.assertNotIn("preflight", result)


if __name__ == "__main__":
    unittest.main()
