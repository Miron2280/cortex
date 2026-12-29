"""Изолированное чтение. Временный LOCALAPPDATA, без Git, серверов и моделей."""
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cortex.index.store import connect
from tests.map_checks import CHECK_MAP, PRIVATE_SDK
PACKAGE = Path(__file__).resolve().parents[1] / 'extensions' / 'dev-system'
BRIDGE = runpy.run_path(str(PACKAGE / '__init__.py'))
SHA = 'a' * 40
PRIVATE = 'NEVER_EXPOSE_THIS'


class Desktop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='dev-desktop-')
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.temp)))
        self.folder = self.temp / 'DevSystem'
        self.db = connect(self.folder)
        self.addCleanup(self.db.close)
        self.root = self.temp / 'work' / PRIVATE
        self.db.executemany('INSERT INTO projects VALUES(?,?,?)', [
            ('demo', str(self.root), SHA), ('other', str(self.root / 'nested'), SHA)])
        self.event('T-1', 'create/fix', 'requirement/R1', 'blocker/B1', 'question/Q1')
        self.event('T-2', 'create/research', project='other')
        self.db.commit()

    def event(self, task, *kinds, project='demo', start=1):
        self.db.executemany('INSERT INTO events(project,task,version,sha,kind,note) VALUES(?,?,?,?,?,?)',
            [(project, task, i, SHA, 'task/' + k, PRIVATE) for i, k in enumerate(kinds, start)])

    def job(self):
        future = time.time() + 1800
        self.db.execute('''INSERT INTO work(id,project,task,sha,job,state,deadline,expires,attempts,lease,detail)
            VALUES('job','demo','T-1',?,'develop','running',?,?,1,?,?)''', (SHA, future, future, PRIVATE, PRIVATE))
        self.db.execute('INSERT INTO plans(job_id,version,scope,revision) VALUES(?,?,?,?)',
                        ('job', 4, json.dumps({'paths': [PRIVATE]}), 0))
        self.db.execute('INSERT INTO rounds(job_id,seq,role,state,chars,report) VALUES(?,?,?,?,?,?)',
            ('job', 1, 'developer', 'accepted', 10,
             json.dumps({'usage': {'input_total': 20, 'cached': 4, 'output': 3}, 'extra': PRIVATE})))
        self.db.commit()

    def view(self, **params):
        # Обратная совместимость для явного чтения старого журнала.
        data = BRIDGE['read_local'](**{'offset': 0, **params})
        self.assertNotIn(PRIVATE, json.dumps(data))
        return data

    def hook(self, cwd, **options):
        hooks = {}
        BRIDGE['register'](SimpleNamespace(session_cwd=lambda: str(cwd), register_hook=hooks.__setitem__))
        self.assertEqual(list(hooks), ['pre_llm_call','post_api_request','pre_tool_call','transform_tool_result'])
        args = dict(platform='desktop', is_first_turn=True, user_message=PRIVATE, parent_session_id='')
        result = hooks['pre_llm_call'](**{**args, **options})
        self.assertNotIn(PRIVATE, str(result))
        return result

    def test_project_task_costs_and_privacy(self):
        self.job()
        self.db.execute('CREATE TABLE IF NOT EXISTS product_ideas(id TEXT PRIMARY KEY, version INTEGER, '
                        'state TEXT, body TEXT, project TEXT, updated TEXT)')
        self.db.execute("INSERT INTO product_ideas VALUES('catalog',2,'linked',?,'demo','')", (PRIVATE,))
        self.db.execute("INSERT INTO meters VALUES('demo','T-1',?,?,'')", (PRIVATE, PRIVATE))
        counters = json.dumps({'counters': {'input_tokens': 23, 'output_tokens': 8, 'extra': PRIVATE}})
        self.db.executemany("INSERT INTO periods VALUES(?,?,'','',?)",
            [('demo', 'T-1', counters), ('demo', 'T-3', counters), ('other', 'T-2', counters)])
        self.db.execute("INSERT INTO traffic(project,task,chars) VALUES('demo','T-1',74)")
        self.db.commit()
        before = (self.folder / 'local.db').read_bytes()
        d = self.view(project='demo', task='T-1')
        self.assertNotIn('error', d)
        self.assertEqual(d['jobs'], {'running': 1})
        self.assertEqual(d['products'], [{'id': 'catalog', 'state': 'linked', 'version': 2}])
        t, = d['tasks']
        self.assertEqual((t['task'], t['status'], t['next'], t['role']), ('T-1', 'blocked', 'clarify', 'developer'))
        self.assertEqual(t['blockers'], ['B1', 'Q1'])
        self.assertEqual(d['detail']['attempt']['number'], 1)
        self.assertEqual(d['costs']['closed']['input_tokens'], 46)
        c = d['detail']['costs']
        self.assertEqual(c['closed']['input_tokens'], 23)
        self.assertIsNone(c['closed']['cache_read_tokens'])
        self.assertEqual((c['direct']['input_total'], c['opened'], c['chars']), (20, 1, 74))
        self.assertEqual(before, (self.folder / 'local.db').read_bytes())
        self.assertEqual(self.view(project='other', task='T-1')['detail'], None)
        self.assertEqual(self.view(project='unknown'), {'error': 'query'})
        self.db.execute("INSERT INTO rounds(job_id,seq,role,state,chars,report) VALUES('job',2,?,'running',8,?)",
                        (PRIVATE, PRIVATE))
        self.db.commit()
        self.assertIsNone(self.view()['costs']['direct']['input_total'])

    def test_paging_and_fresh_reads(self):
        self.event('T-1', 'resolve/B1', 'answer/Q1', *['requirement/R' + str(i) for i in range(2, 10)], start=5)
        self.db.commit()
        d = self.view(project='demo', task='T-1')
        self.assertEqual(d['tasks'][0]['blockers'], [])
        self.assertEqual(d['detail']['next_part'], 8)
        self.assertEqual(self.view(project='demo', task='T-1', part=8)['detail']['items'][-1]['id'], 'R9')
        for i in range(10):
            self.event('task-' + str(i), 'create/fix')
        self.db.commit()
        self.assertTrue(self.view()['more'])
        self.assertEqual(self.view(offset=10)['tasks'][0]['task'], 'T-1')
        self.assertIn('inbox', self.hook(self.root)['context'])
        self.job()
        self.assertIn('task=T-1', self.hook(self.root)['context'])

    def test_without_follow_only_first_matching_desktop_turn(self):
        hint = self.hook(self.root / 'src')['context']
        self.assertIn('project=demo', hint)
        self.assertIn('task=T-1', hint)
        self.assertIn('next=clarify', hint)
        self.assertLess(len(hint), 300)
        self.assertIn('project=other', self.hook(self.root / 'nested')['context'])
        self.assertIsNone(self.hook(str(self.root) + '-other'))
        self.assertIsNone(self.hook(self.root, is_first_turn=False))
        self.assertIsNone(self.hook(self.root, platform='telegram'))
        self.assertIsNone(self.hook(self.root, parent_session_id='parent'))
        self.event('T-3', 'create/fix')
        self.db.commit()
        self.assertIn('inbox', self.hook(self.root)['context'])
        self.db.execute('INSERT INTO projects VALUES(?,?,?)', ('alias', str(self.root), SHA))
        self.db.commit()
        self.assertIsNone(self.hook(self.root))

    def test_sensitive_ids_and_missing_database(self):
        self.event('sk-' + PRIVATE, 'create/fix')
        self.db.commit()
        self.assertTrue(self.view()['hidden'])
        with patch.dict(os.environ, LOCALAPPDATA=str(self.temp / 'absent')):
            self.assertEqual(self.view(), {'error': 'database'})
            self.assertIsNone(self.hook(self.root))
            self.assertFalse((self.temp / 'absent').exists())

    def test_ideas_without_registered_project(self):
        self.db.execute('DELETE FROM projects')
        self.db.execute("INSERT INTO product_ideas VALUES('fleet',3,'stack',?,NULL,'')",(PRIVATE,))
        self.db.commit()
        screen=self.view()
        self.assertFalse(screen['projects'])
        self.assertEqual(screen['ideas'],[{'id':'fleet','state':'stack','version':3}])

    def test_old_schema_and_lock(self):
        self.db.execute('DROP TABLE IF EXISTS product_ideas')
        self.db.commit()
        self.assertEqual(self.view()['products'], [])
        self.db.execute('BEGIN EXCLUSIVE')
        try:
            self.assertEqual(self.view(), {'error': 'database'})
            self.assertIsNone(self.hook(self.root))
        finally:
            self.db.rollback()
        self.assertEqual(self.view()['project'], 'demo')

    @unittest.skipUnless(os.environ.get('DEV_SYSTEM_DESKTOP'), 'Нужны исходники SDK и Node')
    def test_desktop_sdk(self):
        from tests.test_desktop_cortex import fixture
        fixture(self.db, self.root)
        self.job()
        env = {k: os.environ[k] for k in ('SystemRoot', 'PATH', 'LOCALAPPDATA') if k in os.environ}
        env.update(USERPROFILE=str(self.temp), HOME=str(self.temp),
                   TMPDIR=str(self.temp), TEMP=str(self.temp), TMP=str(self.temp))
        subprocess.run(['node', '-', os.environ['DEV_SYSTEM_DESKTOP'], str(PACKAGE),
                        os.environ.get('DEV_SYSTEM_CHROME', 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'),
                        str(self.root)],
                       input=SDK_TEST.encode(), env=env, timeout=90, check=True)

    @unittest.skipUnless(os.environ.get('DEV_SYSTEM_HERMES_PYTHON'), 'Нужен Python Hermes')
    def test_installed_hermes(self):
        self.job()
        env = {k: os.environ[k] for k in ('SystemRoot', 'PATH', 'LOCALAPPDATA') if k in os.environ}
        env.update(HERMES_HOME=str(self.temp / 'empty'), USERPROFILE=str(self.temp), HOME=str(self.temp),
                   TMPDIR=str(self.temp), TEMP=str(self.temp), TMP=str(self.temp), PYTHONDONTWRITEBYTECODE='1')
        subprocess.run([os.environ['DEV_SYSTEM_HERMES_PYTHON'], '-IB', '-X', 'utf8', '-c', HERMES,
                        str(PACKAGE), str(self.root)], env=env, check=True, timeout=60)


# Настоящие компоненты SDK, реестр, pluginRest. Без оболочки и транспорта Electron.
SDK_TEST = r'''
const [desktop, pkg, executablePath, projectRoot] = process.argv.slice(2)
const path = require('node:path')
const assert = require('node:assert/strict')
const load = require('node:module').createRequire(path.join(desktop, 'package.json'))
const { chromium } = load('@playwright/test')
const sdk = `
  import { atom } from 'nanostores'
  export const host = {state: {profile:atom('isolated'), connectionId:atom('local'),cwd:atom(${JSON.stringify(projectRoot)})}}
  export { ROUTES_AREA, SIDEBAR_NAV_AREA } from '@/app/routes'
  export { Input } from '@/components/ui/input'
  export { Button } from '@/components/ui/button'
  export * from '@/components/ui/select'
  export { Tip, Tooltip, TooltipTrigger, TooltipContent, TooltipProvider } from '@/components/ui/tooltip'
  export { useStore as useValue } from '@nanostores/react'
  export { useQuery } from '@tanstack/react-query'
`
const main = `
  import plugin from 'dev-system-test'
  import { host, ROUTES_AREA, SIDEBAR_NAV_AREA } from '@hermes/plugin-sdk'
  import { registry } from '@/contrib/registry'
  import { pluginRest } from '@/api/plugins'
  import { createElement as h } from 'react'
  import { createRoot } from 'react-dom/client'
  import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
  window.reads = 0
  window.hermesDesktop = {api: async request => {
    const data = await window.snapshot(request)
    window.reads++
    return data
  }}
  window.switchRoot = cwd => host.state.cwd.set(cwd)
  window.disconnect = () => host.state.connectionId.set('remote')
''' + PRIVATE_SDK + r'''
  const page = registry.getArea(ROUTES_AREA)[0]
  const nav = registry.getArea(SIDEBAR_NAV_AREA)[0].data
  if (plugin.id !== 'dev-system' || plugin.name !== 'Cortex' || nav.label !== 'Cortex' ||
      page.data.path !== nav.path || nav.path !== '/dev-system') throw Error('route')
  createRoot(document.body).render(h(QueryClientProvider, {client: new QueryClient()}, page.render()))
`
async function test() {
  const build = await load('esbuild').build({ stdin:{contents:main, resolveDir:desktop},
    platform:'browser', bundle:true, write:false, jsx:'automatic', loader:{'.css':'empty'}, nodePaths:[path.join(desktop,'node_modules')],
    alias:{'@':path.join(desktop,'src'), 'dev-system-test':path.join(pkg,'desktop/plugin.js')},
    plugins:[{name:'fixture',setup(b){
      b.onResolve({filter:/^@hermes\/plugin-sdk$/}, () => ({path:'sdk',namespace:'fixture'}))
      b.onResolve({filter:/pane-shell\/tree\/store$/}, () => ({path:'tree',namespace:'fixture'}))
      // У TipKeybindLabel есть зависимости от горячих клавиш всего Desktop. Сам Tip и его события настоящие.
      b.onResolve({filter:/^@\/(i18n|lib\/keybinds\/use-keybind-hint)$/}, a =>
        a.importer.endsWith('tooltip.tsx') ? {path:'hotkeys',namespace:'unused'} : undefined)
      b.onLoad({filter:/.*/,namespace:'unused'},()=>({contents:`
        export function useI18n(){throw Error('unexpected keybind hint')}
        export const useKeybindHint=useI18n`}))
      b.onLoad({filter:/.*/,namespace:'fixture'}, a => ({resolveDir:desktop,
        contents:a.path==='sdk'?sdk:'export const noteActiveTreeGroup=null, revealTreePane=null'}))
    }}] })
  const browser = await chromium.launch({executablePath,headless:true})
  try {
    const page = await browser.newPage({offline:true})
    const errors = [], calls = []
    let mode = 'current'
    page.setDefaultTimeout(5000)
    page.on('pageerror', e => { errors.push(e); console.error(e.message) })
    await page.exposeFunction('snapshot', req => {
      const url = new URL(req.path,'http://localhost')
      assert.equal(req.method,'GET')
      assert.equal(url.pathname,'/api/plugins/dev-system/snapshot')
      calls.push(req.path)
      let params = Object.fromEntries(url.searchParams)
      if (mode === 'incomplete') return {projects:['demo'], project:'demo', files:{}}
      if (mode === 'old') {
        // В уже запущенном процессе Python остаётся прежний маршрут, reader.py запускается заново.
        const {project='',task='',offset=0,part=0} = params
        assert(project.length <= 60 && task.length <= 80 && (!task || project))
        params = {project:project || 'other', task, offset:Number(offset), part:Number(part)}
      }
      assert(!/NEVER_EXPOSE_THIS|symbol=|read_data|render|missing/.test(req.path))
      for (const k of ['node']) if (k in params) params[k] = Number(params[k])
      const result = require('node:child_process').execFileSync('.venv/Scripts/python.exe',
        ['-IB',path.join(pkg,'reader.py')], {input:JSON.stringify(params)})
      return JSON.parse(result)
    })
    await page.route('**/*', route => route.fulfill({ contentType:'text/html', body:`<!doctype html>
      <html lang="ru"><style>body{font:13px system-ui;margin:0}button,input{font:inherit}
      html,body{height:100%}*{box-sizing:border-box}</style><body></body></html>` }))
    await page.goto('https://cortex.invalid/')
    await page.addStyleTag({path:path.join(desktop,'src/components/ui/tooltip.css')})
    await page.addScriptTag({content:build.outputFiles[0].text})
    const click = name => page.getByRole('button',{name,exact:true}).click()
    const visible = text => page.getByText(text,{exact:true}).first().waitFor()
    const tooltip = page.locator('[data-slot="tooltip-label"]')
    const checkHelp = async (label,part,how='hover') => {
      const target = page.getByRole('button',{name:label,exact:true})
      const before = calls.length
      if (how==='tab') { await page.mouse.move(1,1); await target.focus(); await page.keyboard.press('Shift+Tab'); await page.keyboard.press('Tab') }
      else if (how==='click') { await target.click(); await page.mouse.move(1,1) }
      else await target.hover()
      await tooltip.filter({hasText:part}).waitFor({timeout:2200})
      assert(await target.getAttribute('aria-describedby'))
      await page.waitForFunction(()=>{const tips=document.querySelectorAll('[data-slot=tooltip-content]')
        if(tips.length!==1 || tips[0].dataset.state==='closed')return false
        const e=tips[0]
        const r=e.getBoundingClientRect();return r.width && r.left>=0 && r.right<=innerWidth && r.top>=0 && r.bottom<=innerHeight})
      await page.keyboard.press('Escape')
      await page.waitForFunction(()=>!document.querySelector('[data-slot=tooltip-label]'),null,{timeout:1300})
      assert.equal(calls.length,before)
    }
    const fits = async () => {
      for (const width of [1280,1001,1000,760,420,320,960]) {
        await page.setViewportSize({width,height:720})
        assert(await page.locator('main').evaluate(el=>el.clientHeight > 0 && el.scrollWidth <= el.clientWidth),`overflow ${width}`)
        assert(await page.locator('.cx-body').evaluate(el=>el.scrollWidth<=el.clientWidth),`page overflow ${width}`)
        const rail = page.getByRole('complementary',{name:'Навигация Cortex'})
        assert.equal(await rail.getByRole('button',{name:'Обзор проектов'}).isVisible(),width>1000)
        assert.equal(await page.getByRole('combobox').isVisible(),width<=1000)
        const covered = await page.locator('.cx-badge,.cx-time,.cx-foot,.cx-brand,.cx-picker').evaluateAll(nodes=>
          nodes.some(e=>{const r=e.getBoundingClientRect();return r.width && r.top<40 && r.right>innerWidth-140}))
        assert(!covered,`window controls ${width}`)
        const body = await page.locator('body').innerText()
        assert(!/NEVER_EXPOSE_THIS|T-1|T-2|Задачи|Исполнитель|Попытка|app\.py|Dev System/.test(body))
      }
    }
    await visible('Cortex')
    await visible('Ветка: main')
    await visible('Уникальных файлов: 0')
    await visible('Определения 4')
    assert.equal(calls.length,1)
    assert(calls[0].includes('roots='))
    await checkHelp('Обновить','не перестраивает')
    await checkHelp('Подсказка: HEAD и снимок','текущий коммит','tab')
    await checkHelp('Подсказка: Уникальных файлов: 0','один раз','click')
    const version='Подсказка: HEAD и снимок'
    await click(version);await page.mouse.move(1,1);await tooltip.filter({hasText:'текущий коммит'}).waitFor()
    await click(version);await tooltip.waitFor({state:'hidden',timeout:1200})
    await page.mouse.move(1,1);await click(version);await page.mouse.move(1,1)
    await tooltip.filter({hasText:'текущий коммит'}).waitFor({timeout:1800})
    await page.locator('h1').click();await tooltip.waitFor({state:'hidden',timeout:1200})
    await checkHelp(version,'перед правкой')
    for (const [section,message] of [['Изменения','на диске'],['Связи','имя функции'],['Качество','не полностью'],
      ['Знания и решения','Другой SHA'],['Расходы','Прочерк'],['Последние чтения','тип']]) await checkHelp(section,message)
    await page.setViewportSize({width:320,height:680})
    await checkHelp('Подсказка: HEAD и снимок','перед правкой')
    await page.setViewportSize({width:960,height:720})
    assert.equal(await page.locator('textarea,input').count(),0)
    await fits()
    await page.setViewportSize({width:1280,height:740})
    const rail = page.getByRole('complementary',{name:'Навигация Cortex'})
    assert.equal(await rail.locator('[aria-current=page]').innerText(),'demo')
    await click('Обзор проектов')
    await page.getByRole('heading',{name:'Обзор проектов'}).waitFor()
    assert.equal(await page.locator('nav').count(),0)
    assert.equal(calls.length,1)
    await checkHelp('Открыть other','сравните версии')
    await click('Открыть other')
    await visible('Не удалось сверить Git')
    await rail.getByRole('button',{name:'demo',exact:true}).click()
    await visible('Уникальных файлов: 0')
    assert.equal(await page.getByRole('button',{name:'Изменения'}).getAttribute('aria-pressed'),'true')
    const fs = require('node:fs')
    assert(path.relative(process.env.LOCALAPPDATA,projectRoot) === path.join('work','NEVER_EXPOSE_THIS'))
    fs.appendFileSync(path.join(projectRoot,'app.py'),'changed')
    await click('Обновить')
    await visible('Есть локальные расхождения')
    await visible('Уникальных файлов: 1')
    fs.writeFileSync(path.join(projectRoot,'.git','HEAD'),'b'.repeat(40))
    await click('Обновить')
    await visible('HEAD отличается от снимка')
    await visible('Вне ветки')
    await fits()
    await click('Связи')
    await click('render')
    await visible('Кто ссылается')
    await visible('На что ссылается')
    await visible('check_data')
    await checkHelp('Подсказка: Кто ссылается','используют выбранный')
    await checkHelp('Подсказка: На что ссылается','использует выбранный')
    await fits()
''' + CHECK_MAP + r'''
    await click('read_data')
    await visible('Код, строка 1')
    const search = page.getByRole('textbox',{name:'Имя символа'})
    const beforeInvalid = calls.length
    await search.fill('secret_NEVER_EXPOSE_THIS')
    await search.press('Enter')
    await page.getByRole('alert').waitFor()
    assert.equal(calls.length,beforeInvalid)
    await search.fill('missing')
    await search.press('Enter')
    await visible('Определение не найдено. Проверьте имя и регистр.')
    await click('Знания и решения')
    await visible('Отклонён вариант')
    await fits()
    await click('Качество')
    await visible('Пройден')
    await fits()
    assert(!calls.some(k => /view=(reads|costs)/.test(k)))
    await click('Расходы')
    await visible('Контроль агентов');await visible('Расход по дням · 30 дней');await fits()
    await page.getByText('Настроить через CLI',{exact:true}).click()
    await click('Ограничения');await visible('Сравнение режимов');await fits()
    await visible('Вход 20, выход 3')
    await checkHelp('Подсказка: Локальные чтения','не токены')
    await click('Последние чтения')
    await visible('74 зн.')
    await visible('12 мс')
    await fits()
    await page.getByRole('combobox').click()
    await page.getByRole('option',{name:'other'}).click()
    await visible('Не удалось сверить Git')
    assert(!(await page.locator('body').innerText()).includes('74 зн.'))
    await click('Последние чтения')
    await visible('У проекта пока нет зарегистрированных чтений.')
    const before = calls.length
    await click('Обновить')
    await page.waitForFunction(n => window.reads > n, before)
    await page.evaluate(()=>window.switchRoot(''))
    await visible('Выберите проект, чтобы сверить версию кода и посмотреть связи.')
    mode = 'incomplete'
    await click('Обновить')
    await visible('Формат снимка не поддерживается. Обновите Cortex и повторите чтение.')
    assert.equal(await page.locator('nav').count(),0)
    mode = 'old'
    await click('Обновить')
    await visible('Выберите проект. До перезапуска Hermes используется совместимый режим.')
    await page.getByRole('combobox').click()
    await page.getByRole('option',{name:'demo'}).click()
    await visible('HEAD отличается от снимка')
    await click('Связи')
    await click('render')
    await visible('Кто ссылается')
    await click('Знания и решения')
    await visible('Отклонён вариант')
    await click('Качество')
    await visible('Пройден')
    await click('Расходы')
    await visible('Вход 20, выход 3')
    await checkHelp('Подсказка: Локальные чтения','не токены')
    await click('Последние чтения')
    await visible('74 зн.')
    await fits()
    await page.getByRole('combobox').click()
    await page.getByRole('option',{name:'other'}).click()
    await visible('Не удалось сверить Git')
    const count = calls.length
    await page.evaluate(()=>window.disconnect())
    await page.getByRole('alert').waitFor()
    assert.equal(calls.length,count)
    assert.deepEqual(errors,[])
    console.log('SDK: Cortex, cwd, changes, graph, knowledge, quality, costs, reads, switch, refresh, remote guard, tips: hover/keyboard/click/Escape, 320–1280px, GETs:',count)
  } finally { await browser.close() }
}
test().catch(e=>{ console.error(e); process.exitCode=1 })
'''

HERMES = '''
import asyncio, os, sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import FastAPI
import httpx
from hermes_cli.plugin_validate import validate_plugin_dir
from hermes_cli.plugins import PluginManager, parse_manifest_file
from hermes_cli.web_server_dashboard import _discover_dashboard_plugins, _mount_one_plugin_api
from agent.runtime_cwd import set_session_cwd
from agent.turn_context import _collect_pre_llm_call_context

package = Path(sys.argv[1])
report = validate_plugin_dir(package)
assert report.ok, report.failures
print('Hermes validator:', len(report.checks), 'checks, warnings:', report.warnings)
manager = PluginManager(owner_home=Path(os.environ['HERMES_HOME']))
manifest = parse_manifest_file(package / 'plugin.yaml', package, 'user', '')
manager._load_plugin(manifest)
set_session_cwd(sys.argv[2])
agent = SimpleNamespace(session_id='isolated', model='unused', platform='desktop')
def collect(history):
    return _collect_pre_llm_call_context(agent, effective_task_id='isolated', turn_id='turn',
        original_user_message='NEVER_EXPOSE_THIS', messages=[], conversation_history=history)
with patch('hermes_cli.plugins._delivery_manager', return_value=manager):
    hint = collect([])
    assert 'task=T-1' in hint and 'NEVER_EXPOSE_THIS' not in hint, 'missing or unsafe hint'
    assert not collect([{'role': 'user', 'content': 'fixture'}])
print('Hermes pre_llm_call: unconfigured project, first turn only')
plugins = _discover_dashboard_plugins([(package.parent, 'user')])
plugin, = [p for p in plugins if p['name'] == 'dev-system']
app = FastAPI()
assert not _mount_one_plugin_api(app, plugin, set(), set())
assert _mount_one_plugin_api(app, plugin, {'dev-system'}, set())
async def exercise():
    path = '/api/plugins/dev-system/snapshot'
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://localhost') as client:
        resp = await client.get(path, params={'project': 'demo', 'task': 'T-1'})
        assert resp.status_code == 200 and resp.headers['cache-control'] == 'no-store'
        assert resp.json()['detail']['attempt']['state'] == 'running'
        assert 'NEVER_EXPOSE_THIS' not in resp.text
        project = (await client.get(path, params={'project':'demo'})).json()
        assert project['project'] == 'demo' and 'tasks' not in project and 'costs' not in project
        assert project['git']['state'] == 'unavailable'
        for view in ('links','quality','knowledge','reads','costs'):
            data = await client.get(path, params={'project':'demo','view':view})
            assert data.status_code == 200 and view in data.json() and 'NEVER_EXPOSE_THIS' not in data.text
        for query in ('view=links&symbol=../bad','project=demo&view=links&lookup=bad','project=demo&view=reads&task=T-1',
                      'view=unknown','project=demo&project=other','roots=bad','cwd=bad','node=-1'):
            assert (await client.get(path+'?'+query)).status_code == 400
        assert (await client.post(path)).status_code == 405
        assert (await client.get(path + '?offset=-1')).status_code == 400
    remote = httpx.ASGITransport(app=app, client=('192.0.2.1', 42))
    async with httpx.AsyncClient(transport=remote, base_url='http://localhost') as client:
        assert (await client.get(path)).status_code == 403
asyncio.run(exercise())
print('Hermes dashboard: enabled gate, GET 200, POST 405, invalid 400, remote 403')
'''


if __name__ == '__main__':
    unittest.main()
