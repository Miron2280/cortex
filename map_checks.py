"""Проверки открытия локальной карты в настоящих компонентах Hermes."""
PRIVATE_SDK=r"""
  window.fileReads=0
  window.changeProfile=value=>host.state.profile.set(value)
  const files={dataFolder:'data',readText:async(folder,name)=>{
    if(folder!=='data'||!/^[a-f0-9]{32}-[a-f0-9]{24}-map-0[.]json$/.test(name))throw Error('wrong chunk')
    window.fileReads++
    return {ok:true,text:JSON.stringify(window.privateMap)}
  }}
  plugin.register({register:registry.register, files, rest:async(p,o)=>{
    const reply=await pluginRest(plugin.id,p,o)
    if(window.privateMap && reply?.links)return {...reply,generation:'b'.repeat(24)+':1:1',git:{...reply.git,head:reply.sha}}
    return reply
  }})
"""

CHECK_MAP=r"""
    const attach = async doc => {
      await page.locator('.cx-file input[type=file]').setInputFiles({name:'atlas.json',mimeType:'application/json',
        buffer:Buffer.from(JSON.stringify(doc))})
    }
    const start=calls.length
    const data={schema:'cortex-map-1',name:'demo',sha:'a'.repeat(40),focus:'helper',atlas:{nodes:[
      {name:'helper',kind:'symbol',path:'module.py',line:9},
      {name:'GET /reports',kind:'http',path:'',line:0},
      {name:'ledger',kind:'sql',path:'',line:0},
      {name:'report',kind:'module',path:'',line:0},
      {name:'test_report',kind:'test',path:'test_module.py',line:1}],edges:[
        [0,1,'serves',10],[0,2,'reads',11],[0,2,'reads',12],[3,0,'contains',1],[4,0,'call',4]]},
      delta:{files:[{path:'module.py',diff:['@@ -1 +1 @@','-old','+<script>window.untrusted=2</script>']}]}}
    await attach({...data,name:'other'})
    await visible('Не совпадает проект или версия снимка.')
    await attach({...data,sha:'a'.repeat(39)+'b'})
    await visible('Не совпадает проект или версия снимка.')
    await attach({...data,atlas:{...data.atlas,edges:[[0,-1,'bad',2]]}})
    await visible('Не удалось прочитать карту Cortex. Выберите JSON, а не HTML.')
    await attach(data)
    await visible('Входящие · 2')
    await visible('Исходящие · 2')
    await click('Больше');await visible('125%');await click('По модулям');await visible('По узлам')
    await click('Сбросить вид');await visible('100%')
    await page.locator('.cx-canvas').getByRole('button',{name:'Перейти: ledger'}).press('Enter')
    await page.locator('.cx-node strong').filter({hasText:'ledger'}).waitFor()
    await click('Вернуться к узлу')
    await page.locator('.cx-delta').evaluate(x=>x.closest('details').open=true)
    await visible('+<script>window.untrusted=2</script>')
    await fits()
    await page.locator('.cx-network button').filter({hasText:'ledger'}).press('Enter')
    await page.locator('.cx-node strong').filter({hasText:'ledger'}).waitFor()
    await click('Вернуться к узлу')
    for (const kind of ['Модули','Файлы','Символы','HTTP','Таблицы','Тесты']) {
      await page.locator('.cx-file').getByRole('button',{name:kind,exact:true}).click()
      if(kind!=='Файлы')assert(await page.locator('.cx-results button').count()>0)
    }
    await page.getByRole('textbox',{name:'Поиск узла карты'}).fill('test_report')
    await page.locator('.cx-results button').first().click()
    await page.locator('.cx-node strong').filter({hasText:'test_report'}).waitFor()
    assert.equal(await page.evaluate(()=>typeof window.untrusted),'undefined')
    await click('Закрыть карту')
    await visible('Кто ссылается')
    assert.equal(calls.length,start)
    await page.evaluate(map=>window.privateMap=map,data)
    await click('Обновить');await page.waitForTimeout(110)
    assert.equal(await page.evaluate(()=>window.fileReads),0)
    await page.evaluate(()=>window.changeProfile('default'))
    await click('Связи');await visible('Закрыть карту');await visible('Входящие · 2')
    assert.equal(await page.evaluate(()=>window.fileReads),1)
    await page.evaluate(()=>{window.privateMap=null;window.changeProfile('isolated')})
    await click('Связи');await click('render');await visible('Кто ссылается')
    assert.equal(await page.evaluate(()=>window.fileReads),1)
"""
