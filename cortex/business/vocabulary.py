"""Conservative vocabulary for discovery. A shared key is a lead, not equivalence."""

import re

# Titles and purposes describe a hypothesis. A decision needs separate evidence.
LEXICON = {
    "grade1": (
        "Грейд 1",
        "Проверить состав затрат первой ступени",
        "grade1 грейд1 gpgrade1 grossprofitgrade1 валоваяприбыльгрейд1 впгрейд1 валоваягрейд1",
    ),
    "grade2": (
        "Грейд 2",
        "Проверить состав затрат второй ступени",
        "grade2 грейд2 gpgrade2 grossprofitgrade2 валоваяприбыльгрейд2 впгрейд2 валоваягрейд2",
    ),
    "margin": (
        "Маржа",
        "Сопоставить результат и базу расчёта маржи",
        "margin маржа маржинальность grossmargin marginrate",
    ),
    "markup": ("Наценка", "Проверить базу наценки", "markup наценка markuprate"),
    "gross_profit": (
        "Валовая прибыль",
        "Проверить состав доходов и расходов",
        "grossprofit валоваяприбыль",
    ),
    "profit": ("Прибыль", "Проверить состав прибыли", "profit прибыль"),
    "revenue": (
        "Выручка",
        "Сопоставить состав продаж",
        "revenue выручка salesamount суммапродаж",
    ),
    "conversion": (
        "Конверсия",
        "Проверить числитель и базу воронки",
        "conversion conversionrate конверсия",
    ),
    "buyout": (
        "Выкуп",
        "Сопоставить базу и период выкупа",
        "buyout buyoutrate выкуп процентвыкупа",
    ),
    "discount": ("Скидка", "Проверить базу скидки", "discount скидка"),
    "sale_price": (
        "Цена продажи",
        "Проверить переход от базы к цене продажи",
        "saleprice sellingprice ценапродажи ценасоскидкой",
    ),
    "commission": ("Комиссия", "Сопоставить тариф с расходом", "commission комиссия"),
    "ad_share": (
        "Доля рекламных расходов",
        "Проверить выручку в знаменателе",
        "дрр drr acos долярекламныхрасходов",
    ),
    "payback": ("Окупаемость", "Сопоставить затраты с результатом", "roi окупаемость"),
    "roas": ("Отдача рекламы", "Сопоставить выручку с расходами на рекламу", "roas"),
    "duration_estimate": (
        "Оценка времени",
        "Оценить длительность до запуска",
        "estimateseconds estimatedseconds",
    ),
}
ALIASES = {
    alias: key for key, (_, _, values) in LEXICON.items() for alias in values.split()
}
SUFFIXES = {
    "percent": "percent percentage pct процент процентов",
    "rub": "rub руб рублей",
    "fact": "fact actual факт фактический",
    "norm": "norm normative норм норматив",
    "plan": "plan planned план",
    "fbo": "fbo фбо",
    "fbs": "fbs фбс",
    "unit": "perunit наштуку",
}


def compact(name):
    return name.replace("_", "").casefold().replace("ё", "е")


def classify(name, path=""):
    """Never merge plans with actuals, percentages with amounts, or distinct schemes."""
    token = compact(name)
    dims = set()
    short = bool(
        re.search(
            r"(?i)(?:^|[/_.])(pricing|price|grades?|wb|economics|цен[аы])(?:[/_.]|$)",
            path,
        )
    )
    while token and token not in ALIASES:
        if token in ("g1", "g2") and short:
            token = "grade" + token[-1]
            break
        suffix = next(
            (
                (k, s)
                for k, words in SUFFIXES.items()
                for s in words.split()
                if token.endswith(s)
            ),
            None,
        )
        if not suffix or suffix[0] in dims:
            return None
        dims.add(suffix[0])
        token = token[: -len(suffix[1])]
    if token not in ALIASES or any(
        len(dims & group) > 1
        for group in ({"percent", "rub"}, {"fact", "norm", "plan"}, {"fbo", "fbs"})
    ):
        return None
    key = ALIASES[token]
    return key, tuple(sorted(dims))


def topics(question):
    folded = compact(question.replace(" ", ""))
    words = re.findall(r"\w+", question.casefold())
    keys = {hit[0] for word in words if (hit := classify(word, "pricing"))}
    for key, (_, _, names) in LEXICON.items():
        if any(len(n) > 3 and n in folded for n in names.split()):
            keys.add(key)
    if re.search(
        r"грейд|\bgrades?\b|установк\w* цен|ценообразован", question, re.IGNORECASE
    ):
        keys.update(("grade1", "grade2"))
    return keys


def eligible(path):
    return not re.search(
        r"(?i)(?:^|/)(?:tests?|fixtures?|examples?|mocks?|vendor|node_modules|__tests__)(?:/|_)|\.(?:test|spec)\.",
        path,
    )
