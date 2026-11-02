"""Перевірка перекладу: кожен рядок у _()/N_() має англійський переклад
з тими самими підстановками."""
import ast
import pathlib
import string
import unittest

from gputinker import i18n

PKG = pathlib.Path(__file__).resolve().parent.parent / "gputinker"
# Повідомлення shell-скриптів (system.py), які перекладає last_error()
SHELL_MESSAGES = [
    "Драйвер не ввімкнув ручний режим вентилятора",
    "Не вдалося відновити попередній режим вентилятора",
    "Драйвер не повернув автоматичний режим вентилятора",
]


def msgids():
    for path in sorted(PKG.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id in ("_", "N_") and node.args
                    and isinstance(node.args[0], ast.Constant)):
                yield path.name, node.args[0].value
    for text in SHELL_MESSAGES:
        yield "system.py", text


def fields(text):
    return sorted(f for _, f, _, _ in string.Formatter().parse(text) if f)


class Translations(unittest.TestCase):
    def test_all_translated(self):
        missing = sorted({f"{f}: {m!r}" for f, m in msgids() if m not in i18n.EN})
        self.assertEqual(missing, [], "немає англійського перекладу")

    def test_placeholders_match(self):
        for _, m in msgids():
            if m in i18n.EN:
                self.assertEqual(fields(m), fields(i18n.EN[m]), m)

    def test_no_stale_entries(self):
        used = {m for _, m in msgids()}
        self.assertEqual(sorted(set(i18n.EN) - used), [], "зайві переклади")

    def test_shell_messages_present(self):
        src = (PKG / "system.py").read_text(encoding="utf-8")
        for text in SHELL_MESSAGES:
            self.assertIn(text, src)

    def test_switch(self):
        try:
            i18n.set_language("en")
            self.assertEqual(i18n._("Вт"), "W")
            i18n.set_language("uk")
            self.assertEqual(i18n._("Вт"), "Вт")
            self.assertEqual(i18n._("{a0} хв", a0=3), "3 хв")
        finally:
            i18n.set_language("en")


if __name__ == "__main__":
    unittest.main()
