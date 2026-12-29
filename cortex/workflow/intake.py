"""Локальные подсказки для постановки. Не создают задач и не выдают разрешений."""
import re

from cortex.index.store import clean

# Для списков сохраняем порядок и формулировку. Не разрезаем произвольные запятые.
BOUNDARY = re.compile(r'(?:\n+|;\s*|(?<=[.!?])\s+(?=[А-ЯA-Z])|'
                      r',\s+(?=(?:не работает|не сохраня|не откры|исчез|пропал|неверн|неправильн|'
                      r'(?:ещ[её] )?пропал|кнопка|исправь|добавь|убери|сохрани|не меняй)))', re.I)
CONSTRAINT = r'^(?:не (?:меня|изменя|трог|удаля|публику|записыва)|без (?:измен|запис|публикац)|нельзя|только |must not|do not)'
FAULT = r'ошибк|сбой|слома|не работает|не сохраня|не откры|неверн|неправильн|пропал|зависа|регресси|исправ|почин|\bfix\b'
FEATURE = r'добав|созда|реализ|разработ|спроектиру|внедри|переработ|нужно|сдела|\b(?:add|build|implement)\b'
READ = r'^(?:изучи|проверь|исследуй|сравни|найди|объясни|покажи|почему|как |где |что |откуда |research|explain|find)|без изменени|ничего не (?:меня|изменя)|только исследован'

# Приоритет — необратимые эффекты. Глубина исследования сохраняется и при явном ответе.
CHECKS = (
    ('retention',r'\b(?:удал|очист|хранени|retention)',2,'Скрывать из рабочего списка или удалять историю?',
     r'не удаля|не (?:трог|меня)\w* истори|хранить \d+|сохра\w+ истори|безвозвратн|только скры|без удален',
     ['Скрыть и оставить историю','Удалить данные без восстановления'],
     'Сверить срок хранения и возможность восстановления.'),
    ('publication',r'\b(?:цен(?:[аыуе]|\b)|тариф|выгруз|публикац|оплат)',2,'Меняется отображение или также расчёт, выгрузка и публикация?',
     r'только (?:отображ|на экран|в интерфейс|в таблиц|показ)|без (?:выгруз|публикац)|не публику|с публикац',
     ['Изменить только представление','Менять расчёт и внешний результат'],
     'Проследить путь значения до внешней записи.'),
    ('access',r'\b(?:прав[ао]?\b|доступ|рол[ьи]\b|permission)',2,'Какие действия недоступны и что вернёт сервер при отказе?',
     r'\b(?:403|401|forbidden)\b.{0,50}(?:рол|прав|запрет)|(?:рол|прав|запрет).{0,50}\b(?:403|401|forbidden)\b',
     ['Запретить всю операцию','Разрешить доступную часть'],
     'Проверить отказ на сервере, не только видимость кнопки.'),
    ('partial_failure',r'массов|пакетн|\bbulk|\bbatch',2,'Что делать с остальными строками при частичной ошибке?',
     r'\bатомарн|вс[её] или ничего|откат\w* (?:вс|весь|пакет)|пропус\w* (?:ошибоч|невалид)|сохран\w* (?:успешн|валидн)|all.or.nothing',
     ['Откатить весь пакет','Сохранить успешные строки и вернуть ошибки'],
     'Проверить пакет с одной невалидной строкой и повтор после частичной ошибки.'),
    ('retry',r'очеред|воркер|перезапуск|повторн|\bretry|\bworker',3,'Как восстановиться после сбоя без повторного побочного действия?',
     r'ключ\w* идемпотент|дедуплик\w* по|без повтор\w* (?:отправ|запис|вызов)|не повторять',
     ['Повтор по ключу идемпотентности','Сверка результата до ручного повтора'],
     'Смоделировать потерю ответа после успешной записи.'),
    ('migration',r'миграц|перенос данн|migration',3,'Как подтвердить совместимость и откатить переход?',
     r'совместим\w*.{0,80}откат|откат\w*.{0,80}совместим',
     ['Переход с поддержкой обеих версий','Остановить запись на время переноса'],
     'Сверить чтение старых данных и откат после первой новой записи.'),
    ('integration',r'интеграц|внешн\w+ (?:сервис|api)',2,'Что должен увидеть пользователь, если внешний сервис недоступен?',
     r'при (?:сбое|отказе|недоступности).{0,60}(?:очеред|отмен|ошибк|отлож)|асинхронно|не блокир',
     ['Отклонить операцию сразу','Принять в очередь и показать статус'],
     'Сверить поведение при таймауте и после восстановления связи.'),
    ('compatibility',r'архитектур|переработ.{0,45}(?:платформ|всю систем)',3,'Нужно ли сохранить совместимость с действующими клиентами?',
     r'обратн\w+ совместим|без изменени\w* (?:контракт|api)|не меня\w* (?:контракт|api)|допустим разрыв',
     ['Оставить старый контракт на переходный период','Перевести клиентов одновременно'],
     'Найти потребителей контракта и проверить старый сценарий на новой версии.'),
)


def clarification(hints,board=None) -> dict:
    """Одна текущая развилка, не разрешение на действие и не замена очереди Q/B."""
    prompts=hints.get('check_before_asking',[])
    if board and board.mode:
        if board.closed:
            return {}
        for key,item in board.items.items():
            if item['kind'] not in ('question','blocker') or item.get('result'):
                continue
            text=item['text']
            if item['kind']=='blocker':
                text=f'Что позволит снять блокировку {key}: {text.rstrip(".?")}?'
            return dict(ask_next=text,question_id=key,**fork(text))
        answered={i['text'] for i in board.items.values() if i['kind']=='question' and i.get('result')}
        settled=[board.goal]+[i['text'] for i in board.items.values() if i['kind'] in ('requirement','constraint')]
        settled.extend(d['note'] for d in board.decisions if d['kind']=='decision')
        settled.extend(i['result']['note'] for i in board.items.values() if i['kind']=='question' and i.get('result'))
        prompts=[q for _,_,_,q,answer,_,_ in CHECKS if q in prompts and q not in answered
                 and not any(re.search(answer,s.casefold()) for s in settled)]
    if prompts and not hints.get('read_only'):
        return dict(ask_next=prompts[0],**fork(prompts[0]))
    return {}


def fork(question) -> dict:
    for key,_,_,prompt,_,options,check in CHECKS:
        if question==prompt:
            return dict(fork=dict(gap=key,options=list(options),verify=check))
    return {}


PRODUCT=(r'(?:созда(?:й|ть|дим)|разработ(?:ай|ать|ка|ку|аем)|сдела(?:й|ть|ем)|запусти(?:ть|м)?|хочу|спроектируй|начн[её]м|design|build|create|start)'
         r'.{0,55}?(?:(?:нов\w*|отдельн\w*|new)\s+(?:проду[к]?т\w*|сервис\w*|приложени\w*|проект\w*|систем\w*|'
         r'платформ\w*|игр\w*|бот\w*|product|app|service|project|tool)\b|с нуля|from scratch)|'
         r'^(?:новый продукт|новый проект|greenfield)\b|^(?:создай|разработай|сделай|хочу) (?:приложение|платформу|бота|игру) для\b')


def intent(value):
    product=bool(re.search(PRODUCT,value) or re.search(r'\bнов(?:ый|ого|ом) продукт(?:а|е)?\b',value) and ('?' in value or re.search(READ,value))) and not re.search(r'в (?:наш|текущ|существующ)\w* (?:проект|приложен)',value)
    if re.search(r'в (?:корзин|каталог|список товар|карточк|статью)|поле .{0,6}новый продукт',value):
        product=False
    audit=bool(re.search(r'\b(?:аудит|ревью|review|audit|проверь|оцени)',value))
    study=bool(re.search(r'\b(?:сравни|изучи|исследу|ресерч|подбери|research|compare|explore)',value))
    design=bool(re.search(r'спроектируй|предложи архитектуру|проработай концепцию|подготовь тз|design ',value))
    readonly=bool(re.search(READ,value) or re.search(r'^(?:можно|можем|возможно|стоит ли|как бы)\b',value)
                  or value.endswith('?') or audit or study or design)
    if readonly:
        kind='audit' if audit else 'research' if study else 'design' if design else 'question'
    elif product:
        kind='product'
    elif re.search(FAULT,value):
        kind='fix'
    elif re.search(r'рефактор|разбей модуль|приведи к стандарт|refactor',value):
        kind='refactor'
    elif re.search(r'документаци|напиши инструкц|document ',value):
        kind='docs'
    elif re.search(r'^(?:выпусти|выложи|деплой|deploy|release|смержи)\b',value):
        kind='release'
    elif re.search(FEATURE,value) or re.search(r'опечат|переимен|убери|измени|обнови',value):
        kind='feature'
    else:
        kind='unclear'
    return kind, 'greenfield' if product else 'unspecified' if readonly else 'existing', readonly


def add_research_focus(result,repeated,ui,level):
    focus=[]
    if repeated:
        focus.append('Разделить восстановление и системную причину. Проверить соседние реализации и регрессию.')
    if ui:
        focus.append('Сравнить реальные визуальные примеры, варианты макета, пустые состояния и ошибки до вёрстки.')
    if level>=2:
        focus.append('Сравнить текущую реализацию и внешние альтернативы по первоисточникам. Указать тесты и критерий выбора.')
    if level>=3:
        focus.append('Сравнить готовый сервис и собственное решение: сбои, сопровождение, наблюдаемость, откат.')
    if level==4:
        focus.append('Изолированный прототип, измерения, план миграции и условия отказа.')
    if focus:
        result['research']=focus


def assess(text):
    value=text.strip().casefold()
    if re.fullmatch(r'[a-z_$][a-z0-9_$.]*',value) and value not in ('audit','research','review'):
        return None
    fault=bool(re.search(FAULT,value))
    kind,lifecycle,research=intent(value)
    if kind=='unclear':
        return None
    repeated=fault and bool(re.search(r'снова|опять|периодич|регулярно|повторя|again',value))
    ui=bool(re.search(r'нов.{0,6} (?:экран|форм|интерфейс)|редизайн|компоновк|переработ.{0,24}интерфейс',value))
    simple=bool(re.search('опечат|переименуй кнопку',value)) and not repeated
    level=3 if lifecycle=='greenfield' else 0 if simple else 1
    prompts=[]
    for _,pattern,depth,prompt,answer,_,_ in CHECKS:
        if re.search(pattern,value) and not simple:
            level=max(level,depth)
            if not re.search(answer,value):
                prompts.append(prompt)
    if ui or re.search(r'механизм|интеграц|сервис|рефактор',value):
        level=max(level,2)
    if repeated or re.search(r'архитектур|оркестрац|распредел[её]н',value):
        level=max(level,3)
    if re.search(r'стратегич|переработ.{0,45}(?:платформ|всю систем)|полная миграция',value):
        level=4
    result: dict={'suggested':kind,'lifecycle':lifecycle,'depth':f'R{level}'}
    if research:
        result['read_only']=True
    if prompts and not research and lifecycle!='greenfield' and kind!='release':
        result['check_before_asking']=prompts
        result.update(clarification(result))
    add_research_focus(result,repeated,ui,level)
    return result


def draft(text):
    if clean(text)!=text:
        return []
    items=[]
    for part in BOUNDARY.split(text):
        part=re.sub(r'^\s*(?:[-*•]\s+|\d+[.)]\s+)','',part).strip()
        if not part:
            continue
        value=part.casefold()
        kind='constraint' if re.match(CONSTRAINT,value) else 'feedback' if re.search(FAULT,value) or 'слишком' in value else 'requirement'
        items.append({'candidate':kind,'text':clean(part)})
    return items if len(items)>1 else []
