"""Synthetic, offline extraction. A candidate is not an executable formula or a decision."""

import unittest

from cortex.business.discovery import discover


def row(name, expression, line, provider):
    return dict(name=name, expression=expression, line=line, provider=provider)


class SourceFormulas(unittest.TestCase):
    def test_python_locations_grouping_and_no_alias_substitution(self):
        text = '''\ufeffclass Model:
    def ratio(self, x, y):
        """Result measured against the base."""
        delta = x - y
        return round(delta / (x + y) * 100, 2)
net: float = gross - fee
share = lambda units, total: units / total
'''
        self.assertEqual(
            discover("lib/rates.PY", text.replace("\n", "\r\n")),
            (
                [
                    row("delta", "x - y", 4, "python"),
                    row("ratio", "round(delta / (x + y) * 100, 2)", 5, "python"),
                    row("net", "gross - fee", 6, "python"),
                    row("share", "units / total", 7, "python"),
                ],
                [],
            ),
        )

    def test_python_multiline(self):
        text = "def share(x, y):\n    return (\n        (x - y)\n        / (x + y)\n    )"
        rows, gaps = discover("m.py", text)
        self.assertEqual(gaps, [])
        self.assertEqual(rows, [row("share", "( (x - y) / (x + y) )", 2, "python")])

    def test_js_ts_arrows_functions_and_assignments(self):
        text = """export const share = (x: number, y: number): number => (x - y) / x;
class Model {
  rate(x: number, y: number) {
    return x / y * 100;
  }
}
let cost: number = x * y;
"""
        self.assertEqual(
            discover("model.ts", text),
            (
                [
                    row("share", "(x - y) / x", 1, "ts"),
                    row("rate", "x / y * 100", 4, "ts"),
                    row("cost", "x * y", 7, "ts"),
                ],
                [],
            ),
        )
        self.assertEqual(
            discover(
                "model.mjs",
                """function net(x, y) { return x - y; }
const ratio = (x, y) => { return x / y; };
let plus = function(x, y) { return x + y; };
amount = x * y;
""",
            ),
            (
                [
                    row("net", "x - y", 1, "js"),
                    row("ratio", "x / y", 2, "js"),
                    row("plus", "x + y", 3, "js"),
                    row("amount", "x * y", 4, "js"),
                ],
                [],
            ),
        )

    def test_other_direct_returns(self):
        for ext, tag, source in [
            ("c", "c", "double rate(double x, double y) { return x / y; }"),
            ("cpp", "cpp", "double rate(double x, double y) { return x / y; }"),
            ("java", "java", "class Model { double rate(double x, double y) { return x / y; } }"),
            ("cs", "csharp", "class Model { double rate(double x, double y) => x / y; }"),
            ("go", "go", "func rate(x, y float64) float64 { return x / y }"),
            ("rs", "rust", "fn rate(x: f64, y: f64) -> f64 { x / y }"),
        ]:
            with self.subTest(ext=ext):
                self.assertEqual(discover("model." + ext, source), ([row("rate", "x / y", 1, tag)], []))

    def test_bsl_preserves_grouping_original_names_and_keywords(self):
        text = """&НаКлиенте
Функция Доля(Объём, План) Экспорт
    Возврат Окр((Объём - План) / (План + 1) * 100, 2);
КонецФункции
Процедура Расчёт()
    Выручка = Количество * Цена;
КонецПроцедуры
"""
        self.assertEqual(
            discover(r"Ext\Module.BSL", text),
            (
                [
                    row("Доля", "Окр((Объём - План) / (План + 1) * 100, 2)", 3, "bsl"),
                    row("Выручка", "Количество * Цена", 6, "bsl"),
                ],
                [],
            ),
        )
        self.assertEqual(
            discover("model.os", "Function Net(x, y) Export\n Return x-y;\nEndFunction"),
            ([row("Net", "x-y", 2, "bsl")], []),
        )

    def test_no_inferred_branch_or_fallback(self):
        for ext, source in [
            ("py", "def f(x,y):\n    if y == 0: return 0\n    return x/y"),
            ("py", "if flag:\n    r=x/y\nelse:\n    r=y/x"),
            ("py", "def f(x,y):\n    a=x-y if flag else y-x\n    return a/y"),
            ("py", "def f(x,y):\n    try: return x/y\n    except: return y/x"),
            ("py", "def f(x,y):\n    return x/y\n    return y/x"),
            ("js", "function f(x,y) { if (!x) return 0; return y / x; }"),
            ("ts", "const f = (x,y) => y ? x/y : y/x; if (flag) rate = a/b;"),
            ("js", "function f(x,y) { const a = flag ? x-y : y-x; return a/y; }"),
            (
                "bsl",
                "Функция Доля(А,Б)\n Если Б = 0 Тогда Возврат 0; КонецЕсли;\n Возврат А/Б;\nКонецФункции",
            ),
            ("bsl", "Если Флаг Тогда\n Р = а/б;\nИначе\n Р = б/а;\nКонецЕсли;"),
            ("bsl", "#Если Сервер Тогда\n Р = а/б;\n#КонецЕсли"),
            ("bsl", "#Иначе\n Р = а/б;\n#КонецЕсли"),
            ("bsl", "Р = ?(Флаг, а/б, б/а);"),
            ("sql", "SELECT CASE WHEN x=0 THEN y/x ELSE x/y END AS r FROM t"),
            ("sql", "SELECT x/y AS r FROM t UNION ALL SELECT y/x AS r FROM u"),
            ("sql", "SELECT SUM(x) FILTER(WHERE ok) AS r, SUM(y) OVER () AS g FROM t"),
        ]:
            with self.subTest(ext=ext, source=source):
                self.assertEqual(discover("model." + ext, source)[0], [])

    def test_strings_comments_unknown_calls_and_mutations_are_not_formulas(self):
        for ext, source in [
            ("py", '"""\nx = a/b\n# @metric leak = x/y\n"""\n# y = a/b\ns = "@metric leak = x/y"'),
            ("py", "p = f(x) / y\nr = obj.value / size\nz = x // y\nv = a ** b\nx += a/b"),
            ("ts", "const s = `\n// @metric leak = x/y\nlet r=x/y;\n`; /* const a=x/y; */"),
            ("js", 'const hint = "// @metric fake = x/y"; // r = x/y\nobj.rate = a/b;'),
            ("bsl", 'Текст = "ВЫБРАТЬ\n | Сумма / Вес КАК Цена\n | // @metric leak = a/b";\n// Р = x/y;'),
            ("sql", "SELECT '-- @metric fake = a/b' AS hint, 'x/y' AS r; /* a/b AS m */"),
            ("sql", "SELECT $$-- @metric fake = a/b$$ AS hint;"),
            ("md", "```python\nrate=x/y\n# @metric fake = a/b\n```\n\n<!--\nx = a/b\n-->"),
            ("unknown", 'text = """\n// @metric leak = a/b\n"""'),
        ]:
            with self.subTest(ext=ext):
                self.assertEqual(discover("model." + ext, source)[0], [])


class ReportFormulas(unittest.TestCase):
    def test_select_list_only_with_aggregates_intact(self):
        source = """SELECT
  ROUND((income - fee) / income * 100, 2) AS margin,
  SUM(x) / SUM(y) AS ratio,
  SUM(x / y) AS row_ratio,
  count(*) AS n,
  CASE WHEN flag THEN x/y ELSE y/x END AS choice
FROM sample;"""
        self.assertEqual(
            discover("model.sql", source),
            (
                [
                    row("margin", "ROUND((income - fee) / income * 100, 2)", 2, "sql"),
                    row("ratio", "SUM(x) / SUM(y)", 3, "sql"),
                    row("row_ratio", "SUM(x / y)", 4, "sql"),
                ],
                ["aggregate"],
            ),
        )

    def test_sql_unicode_and_no_implicit_scalar_mapping(self):
        source = """SELECT Сумма(Объём) / Сумма(Количество) AS "Цена" FROM Данные;
-- @metric unit_price = sum_volume / sum_quantity"""
        self.assertEqual(
            discover("q.chsql", source),
            (
                [
                    row("Цена", "Сумма(Объём) / Сумма(Количество)", 1, "sql"),
                    row("unit_price", "sum_volume / sum_quantity", 2, "sql"),
                ],
                ["aggregate"],
            ),
        )

    def test_qualified_columns_are_not_rewritten_as_scalar_inputs(self):
        text = "SELECT SUM(t.x) / SUM(t.y) AS rate, t.x / t.y AS scalar FROM sample t"
        self.assertEqual(
            discover("r.sql", text), ([row("rate", "SUM(t.x) / SUM(t.y)", 1, "sql")], ["aggregate"])
        )
        self.assertFalse(discover("r.sql", text.replace("t.x", "t.private_key"))[0])
        self.assertFalse(discover("r.py", "rate = sum(t.x) / sum(t.y)")[0])

    def test_grouped_totals_are_separate_and_flagged(self):
        text = """<schema>
<totalField><dataPath>r</dataPath><expression>Сумма(Т.а) / Сумма(Т.б)</expression><group>g</group></totalField>
<totalField><dataPath>r</dataPath><expression>Сумма(Т.а / Т.б)</expression><group>h</group></totalField>
</schema>"""
        self.assertEqual(
            discover("report.xml", text),
            (
                [
                    row("r", "Сумма(Т.а) / Сумма(Т.б)", 2, "skd"),
                    row("r", "Сумма(Т.а / Т.б)", 3, "skd"),
                ],
                ["aggregate", "group_scope"],
            ),
        )

    def test_namespaced_skd_zero_slot_is_not_the_total(self):
        source = """<s:DataCompositionSchema xmlns:s="urn:synthetic">
<s:calculatedField><s:dataPath>Доля</s:dataPath><s:expression>0</s:expression></s:calculatedField>
<s:calculatedField><s:dataPath>Разница</s:dataPath>
  <s:expression><![CDATA[Выручка - Затраты]]></s:expression></s:calculatedField>
<s:totalField><s:dataPath>Доля</s:dataPath>
  <s:expression>Сумма(Разница) / Сумма(Выручка) * 100</s:expression></s:totalField>
<s:totalField><s:dataPath>ДругаяДоля</s:dataPath>
  <s:expression>Сумма(Разница / Выручка) * 100</s:expression></s:totalField>
</s:DataCompositionSchema>"""
        self.assertEqual(
            discover("Template.xml", source),
            (
                [
                    row("Разница", "Выручка - Затраты", 4, "skd"),
                    row("Доля", "Сумма(Разница) / Сумма(Выручка) * 100", 6, "skd"),
                    row("ДругаяДоля", "Сумма(Разница / Выручка) * 100", 8, "skd"),
                ],
                ["aggregate"],
            ),
        )

    def test_skd_scope_malformed_content_and_entities(self):
        for xml in [
            "<schema><totalField><dataPath>x</dataPath><expression>a/b</expression></totalField>",
            '<!DOCTYPE schema [<!ENTITY x "a/b">]><schema><totalField><dataPath>r</dataPath>'
            "<expression>&x;</expression></totalField></schema>",
            "<totalField><dataPath>x</dataPath><expression>u/v</expression><group>g</group></totalField>",
            "<totalField><dataPath>x</dataPath><expression>ВЫБОР КОГДА ф ТОГДА а/б КОНЕЦ</expression></totalField>",
            "<totalField><dataPath>x</dataPath><expression>a<!-- gap -->/b</expression></totalField>",
            "<totalField><dataPath>x</dataPath><expression>a/b</expression><expression>b/a</expression></totalField>",
            "<schema><calculatedField><dataPath>x</dataPath></calculatedField>"
            "<totalField><expression>a/b</expression></totalField></schema>",
            "<x>" * 100 + "<totalField/>" + "</x>" * 100,
        ]:
            with self.subTest(xml=xml[:45]):
                rows, issues = discover("report.xml", xml)
                self.assertFalse(rows)
                self.assertTrue(issues)

    def test_markdown_list_inline_code_and_aliases(self):
        text = "# Rules\n\n- **net** = income - fee\n- `margin` = `net / income * 100`\n\n`gain = x-y`\nДоля: х / у"
        self.assertEqual(
            discover("rules.md", text),
            (
                [
                    row("net", "income - fee", 3, "markdown"),
                    row("margin", "net / income * 100", 4, "markdown"),
                    row("gain", "x-y", 6, "markdown"),
                    row("Доля", "х / у", 7, "markdown"),
                ],
                [],
            ),
        )


class AnnotationsAndBounds(unittest.TestCase):
    def test_cross_language_comments_and_declarations(self):
        for ext, text in [
            ("py", "data = load()  # @metric rate = x / y * 100"),
            ("ts", "let value = other(); // @metric rate = x / y * 100"),
            ("js", "/* @metric rate = x / y * 100 */"),
            ("bsl", "Результат = Расчёт(); // @metric rate = x / y * 100"),
            ("sql", "SELECT 1; -- @metric rate = x / y * 100"),
            ("xml", "<schema><!-- @metric rate = x / y * 100 --></schema>"),
            ("md", "<!-- @metric rate = x / y * 100 -->"),
            ("rb", "# @metric rate = x / y * 100"),
            ("py", "@metric rate = x / y * 100"),
            ("txt", "@metric rate = x / y * 100"),
        ]:
            with self.subTest(ext=ext):
                rows, issues = discover("example." + ext, text)
                self.assertEqual(issues, [])
                self.assertEqual(len(rows), 1)
                self.assertRegex(rows[0]["provider"], r"^[a-z]+$")
                self.assertEqual(rows, [row("rate", "x / y * 100", 1, rows[0]["provider"])])

    def test_no_duplicate_for_identical_trailing_mapping(self):
        self.assertEqual(
            discover("m.ts", "const rate = x/y; // @metric rate = x / y"),
            ([row("rate", "x/y", 1, "ts")], []),
        )

    def test_block_marker_has_its_own_line(self):
        self.assertEqual(
            discover("m.ts", "/*\n @metric rate = x/y\n*/"), ([row("rate", "x/y", 2, "ts")], [])
        )
        self.assertEqual(
            discover("m.xml", "<schema>\n<!--\n @metric rate = x/y\n-->\n</schema>"),
            ([row("rate", "x/y", 3, "skd")], []),
        )

    def test_privacy_and_fail_closed(self):
        source = """[скрыто]
base = income / cost
api_key = x / y
danger = session_token / size
# @metric ratio = x / [скрыто]
# @metric auth = bearer_value + x
# @metric пароль = a/b
# @metric bad = __import__(module) / count
# @metric noisy = x/y; run()
"""
        rows, issues = discover("source.py", source)
        self.assertEqual(rows, [row("base", "income / cost", 2, "python")])
        self.assertEqual(issues, ["redacted", "unsupported"])
        self.assertEqual(discover("model.py", "x = a/b\0"), ([], ["invalid"]))
        self.assertFalse(discover("model.py", "x = (a/b")[0])
        self.assertEqual(discover("model.bsl", "Если Флаг Тогда\n Р = а/б;"), ([], ["syntax"]))

    def test_limits_and_determinism(self):
        source = "\n".join(f"m{i} = x / y" for i in range(64))
        rows, issues = discover("m.py", source)
        self.assertEqual(issues, [])
        self.assertEqual(rows, [row(f"m{i}", "x / y", i + 1, "python") for i in range(64)])
        for _ in range(2):
            self.assertEqual(discover("m.py", source + "\nextra = y/x"), (rows, ["incomplete"]))
        self.assertEqual(discover("m.py", "x = " + "y + " * 100 + "z"), ([], ["incomplete"]))
        self.assertEqual(discover("m.py", "x" * 512001), ([], ["incomplete"]))
