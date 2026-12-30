"""仅拦截高置信度的不终止结构；不替代 JVM/Job 的运行时限制。"""

import re

# 避免在注释、普通字符串、字符和 Java 文本块里匹配代码。
LEX = re.compile(
    r'//[^\n]*|/\*[\s\S]*?\*/|"""(?:\\[\s\S]|(?!""")[\s\S])*"""'
    r'|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\''
    r'|[A-Za-z_$][\w$]*|\d+|\+\+|--|[^\s]'
)
NAME = r"[A-Za-z_$][\w$]*"
# 空循环、无条件 continue、单纯局部变量增减；不猜测含调用/分支的循环。
STEP = rf"(?:{NAME} (?:\+\+|--) ;|(?:\+\+|--) {NAME} ;|;)"
LOOP = re.compile(
    rf"\b(?:while \( true \)|for \( ; ; \)) (?:continue ;|\{{ (?:{STEP} )*(?:continue ; )?\}})"
    r"|\bfor \( ; ; \) ;|\{ while \( true \) ;"
)
METHOD = re.compile(
    rf"\bstatic (?:[A-Za-z_$][\w$]*)(?: \[ \])* (?P<name>{NAME}) "
    rf"\( (?P<params>[^(){{}}]*?)\) \{{ (?:return )?(?P=name) "
    r"\( (?P<args>[^(){}]*?)\) ; \}"
)
PARAM = re.compile(rf"(int|long|boolean|String(?: \[ \])?) ({NAME})")


def detect_nontermination(source):
    """返回 (预计错误类别, 拦截说明)，无法证明明显结构则交由运行时处理。"""
    # Java 在词法分析前解释 Unicode 转义，遇到它或未支持的标识符时不冒险猜测。
    if "\\u" in source:
        return None
    tokens = []
    for match in LEX.finditer(source):
        token = match.group()
        if token.startswith(("//", "/*")):
            continue
        tokens.append("<literal>" if token.startswith(('"', "'")) else token)
    code = " ".join(tokens)
    if LOOP.search(code):
        return "TLE", "运行前检查：发现明显无退出条件的空循环或单纯增减循环，请检查循环条件或退出路径。"
    for match in METHOD.finditer(code):
        params = match["params"].strip()
        args = match["args"].strip()
        entries = [PARAM.fullmatch(x.strip()) for x in params.split(",")] if params else []
        values = [x.strip() for x in args.split(",")] if args else []
        if not all(entries) or len(entries) != len(values):
            continue
        # 只认可精确同名、同类型参数或 int/long 的常量增减；不推断任意表达式。
        direct = all(
            value == entry[2] or (
                entry[1] in ("int", "long")
                and re.fullmatch(re.escape(entry[2]) + r" [+-] \d+", value)
            )
            for entry, value in zip(entries, values)
        )
        if direct:
            return "RE", "运行前检查：发现无条件直接递归且没有终止分支，请添加可达的递归出口。"
    return None
