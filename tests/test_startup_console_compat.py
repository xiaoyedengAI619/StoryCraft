"""Windows 中文控制台兼容性回归测试。"""
import ast
from pathlib import Path


def test_startup_print_literals_are_gbk_encodable():
    """一键启动脚本不得在默认 GBK 控制台因状态图标直接崩溃。"""
    path = Path(__file__).parents[1] / "scripts" / "start_all.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    invalid: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) or node.func.id != "print":
            continue
        for arg in node.args:
            for part in ast.walk(arg):
                if not isinstance(part, ast.Constant) or not isinstance(part.value, str):
                    continue
                try:
                    part.value.encode("gbk")
                except UnicodeEncodeError:
                    invalid.append((node.lineno, part.value))
    assert not invalid, f"默认 GBK 控制台无法输出这些内容: {invalid}"
