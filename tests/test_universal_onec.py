"""Synthetic BSL and Designer XML, without a 1C installation or repository access."""
import unittest
from unittest.mock import patch

from cortex.universal.model import Analysis, Fact
from cortex.universal.onec import analyze as provider


def analyze(path: str, text: str) -> Analysis:
    result = provider(path, text)
    if result is None:
        raise AssertionError('1C input not recognized')
    return result


def edges(a: Analysis):
    return {(f.source, f.relation, f.target, f.line) for f in a.facts}


def xml(body):
    return ('<MetaDataObject xmlns="http://v8.1c.ru/8.3/MDClasses" '
            'xmlns:v8="http://v8.1c.ru/8.1/data/core" xmlns:xr="http://v8.1c.ru/8.3/xcf/readable">\n'
            + body + '\n</MetaDataObject>')


class BSL(unittest.TestCase):
    def test_ast_real_owners_calls_and_annotations(self):
        code = '''&НаКлиенте
&Перед("ПриЗаписи")
// Процедура Ложная() Вызов(); КонецПроцедуры
Асинх Процедура Расш_Учёт() Экспорт
    А = "Скрытый() Документы.Лишний.Записать()";
    Общий.
        Проверить(Найти(1), Ещё());
    Ждать Завершить();
КонецПроцедуры
&AtServer
Function Compute(X) Export
    Return M.Build(X).Run(Inner());
EndFunction
Compute(1);
'''
        a = analyze(r'CommonModules\Общий\Ext\Module.BSL', '\ufeff' + code.replace('\n', '\r\n'))
        self.assertEqual((a.language, a.level, a.issues), ('bsl', 4, []))
        self.assertEqual(a.definitions, [('Расш_Учёт', 4, 9), ('Compute', 11, 13)])
        self.assertEqual(a.calls, [('Расш_Учёт', 4, 7, 'Проверить'), ('Расш_Учёт', 4, 7, 'Найти'),
                                   ('Расш_Учёт', 4, 7, 'Ещё'), ('Расш_Учёт', 4, 8, 'Завершить'),
                                   ('Compute', 11, 12, 'Build'), ('Compute', 11, 12, 'Run'),
                                   ('Compute', 11, 12, 'Inner'), ('@file', 1, 14, 'Compute')])
        self.assertIn(('symbol:Расш_Учёт', 'ANNOTATED_WITH', 'annotation:НаКлиенте', 1), edges(a))
        self.assertIn(('symbol:Расш_Учёт', 'EXTENDS', 'symbol:ПриЗаписи', 2), edges(a))
        self.assertIn(('symbol:Compute', 'ANNOTATED_WITH', 'annotation:AtServer', 10), edges(a))
        self.assertIn(('module:Общий', 'EXPORTS', 'symbol:Compute', 11), edges(a))
        self.assertFalse(any(f.relation in ('CALLS', 'DEFINES', 'WRITES') for f in a.facts))

    def test_onescript_and_english_hook(self):
        a = analyze('entry.OS', '''&Around("Original")
Procedure Override()
    Run();
EndProcedure''')
        self.assertEqual(a.calls, [('Override', 2, 3, 'Run')])
        self.assertIn(Fact('symbol:Override', 'EXTENDS', 'symbol:Original', 1,
                           'DECLARED', 'tree-sitter-bsl'), a.facts)
        self.assertEqual(a.issues, [])

    def test_access_aliases_and_movement(self):
        a = analyze('module.bsl', '''Процедура Провести()
    Набор = РЕГИСТРЫСВЕДЕНИЙ.Тарифы.СоздатьНаборЗаписей();
    набор.Прочитать();
    Набор.Записать();
    Ссылка = Справочники.Товары.НайтиПоКоду(1);
    Ссылка.ПолучитьОбъект().Записать();
    Движения.Остатки.Записывать = Истина;
    Движения.Остатки.Добавить();
    Константы.Включено.Установить(Истина);
    Счет = Документы.Счёт.СоздатьДокумент();
    Копия = Счет;
    Копия.Записать();
КонецПроцедуры''')
        self.assertEqual(a.issues, [])
        self.assertEqual([(f.target, f.line) for f in a.facts if f.relation == 'WRITES'], [
            ('register:Тарифы', 4), ('catalog:Товары', 6), ('register:Остатки', 7),
            ('register:Остатки', 8), ('constant:Включено', 9), ('document:Счёт', 12)])
        self.assertIn(('symbol:Провести', 'READS', 'register:Тарифы', 3), edges(a))
        self.assertIn(('symbol:Провести', 'READS', 'catalog:Товары', 5), edges(a))
        self.assertTrue(all(f.status == 'INFERRED' and not f.detail for f in a.facts))

    def test_english_managers(self):
        a = analyze('module.os', '''Function Load()
    price = InformationRegisters.Prices.GetLast();
    Documents.Invoice.CreateDocument().Write();
    rec = AccumulationRegisters.Stock.CreateRecordSet();
    rec.Read();
    rec.Write();
    Return Catalogs.Items.FindByCode(3);
EndFunction''')
        self.assertEqual(a.issues, [])
        self.assertIn(('symbol:Load', 'READS', 'register:Prices', 2), edges(a))
        self.assertIn(('symbol:Load', 'WRITES', 'document:Invoice', 3), edges(a))
        self.assertIn(('symbol:Load', 'READS', 'register:Stock', 5), edges(a))
        self.assertIn(('symbol:Load', 'WRITES', 'register:Stock', 6), edges(a))
        self.assertIn(('symbol:Load', 'READS', 'catalog:Items', 7), edges(a))

    def test_no_alias_guessing_across_scope_index_or_assignment(self):
        a = analyze('plain.bsl', '''Procedure Start()
    X = Documents.Order.CreateDocument();
    X = Other();
    X.Write();
    Y = Documents.Order.CreateDocument();
    If Flag Then
        Z = Y;
    EndIf;
    Z.Write();
    Documents[Key].CreateDocument().Write();
    Log(Catalogs.Items.FindByCode(1)).Write();
    Y = Documents.Order.CreateDocument();
EndProcedure
Procedure StopNow()
    Y.Write();
EndProcedure''')
        self.assertEqual(a.issues, [])
        self.assertFalse(any(f.relation == 'WRITES' for f in a.facts))
        self.assertIn(('symbol:Start', 'READS', 'catalog:Items', 11), edges(a))

    def test_sdbl_multiline_nested_alias_virtual_and_temp(self):
        a = analyze('query.bsl', '''Функция Пример()
    Запрос = Новый Запрос("ВЫБРАТЬ Док.Ссылка, ""ИЗ Документ.Ложный"" КАК Текст
    |ПОМЕСТИТЬ ВТ
    |ИЗ Документ.Заказ.Товары КАК Док // ИЗ Документ.Лишний
    | ЛЕВОЕ СОЕДИНЕНИЕ РегистрНакопления.Остатки.Остатки(&Дата, ) КАК Ост
    | ПО Док.Товар = Ост.Товар
    | ГДЕ Док.Товар В (ВЫБРАТЬ Ссылка ИЗ Справочник.Товары);
    |ВЫБРАТЬ * ИЗ ВТ");
    Возврат Запрос.Выполнить();
КонецФункции''')
        self.assertEqual(a.issues, [])
        self.assertEqual(edges(a), {
            ('symbol:Пример', 'WRITES', 'temp:ВТ', 3), ('symbol:Пример', 'READS', 'document:Заказ', 4),
            ('symbol:Пример', 'READS', 'register:Остатки', 5), ('symbol:Пример', 'READS', 'catalog:Товары', 7),
            ('symbol:Пример', 'READS', 'temp:ВТ', 8)})
        self.assertTrue(all(f.analyzer == 'sdbl' and not f.detail for f in a.facts))
        self.assertEqual(a.calls, [('Пример', 1, 9, 'Выполнить')])

    def test_sdbl_comments_and_quoted_literals(self):
        a = analyze('query.os', '''Q.Text = "// SELECT * FROM Document.Ignored
|Select ""FROM Document.NotReal"" as Name Into Temp
|FROM Catalog.Items, Document.Invoice AS D
|LEFT JOIN InformationRegister.Prices.SliceLast() ON True;
| SELECT * FROM temp";
// Q.Text = "SELECT * FROM Document.Hidden";
Log("Received FROM Document.Hidden");''')
        self.assertEqual(a.issues, [])
        self.assertEqual(edges(a), {('@file', 'WRITES', 'temp:Temp', 2),
                                    ('@file', 'READS', 'catalog:Items', 3),
                                    ('@file', 'READS', 'document:Invoice', 3),
                                    ('@file', 'READS', 'register:Prices', 4),
                                    ('@file', 'READS', 'temp:Temp', 5)})

    def test_bad_syntax_limits_and_redaction(self):
        for source in ('Procedure Bad(\nEndProcedure', '\ud800', 'я' * 510_000, 'F();\n' * 10_001):
            a = analyze('x.bsl', source)
            self.assertTrue(a.issues)
            self.assertNotIn(source, repr(a.issues))
            self.assertLessEqual(len(a.calls), 10_000)
        a = analyze('x.bsl', '&Перед("Не печатать!")\nПроцедура П()\nКонецПроцедуры')
        self.assertNotIn('Не печатать', repr(a))
        self.assertTrue(all(f.relation != 'EXTENDS' for f in a.facts))
        self.assertIsNone(provider('unknown.txt', 'Procedure Start() EndProcedure'))


class DesignerXML(unittest.TestCase):
    def test_document_qualified_fields_and_form(self):
        a = analyze('Documents/Заказ.xml', xml('''<Document>
<Properties><Name>Заказ</Name>
<RegisterRecords><xr:Item>AccumulationRegister.Остатки</xr:Item></RegisterRecords></Properties>
<ChildObjects>
<Attribute><Properties><Name>Клиент</Name><Type><v8:Type>cfg:CatalogRef.Клиенты</v8:Type></Type></Properties></Attribute>
<TabularSection><Properties><Name>Товары</Name></Properties><ChildObjects>
<Attribute><Properties><Name>Цена</Name></Properties></Attribute></ChildObjects></TabularSection>
<Form>Карточка</Form>
</ChildObjects></Document>'''))
        self.assertEqual((a.language, a.level, a.issues), ('1c-xml', 4, []))
        self.assertIn(('@file', 'DEFINES', 'document:Заказ', 2), edges(a))
        self.assertIn(('document:Заказ', 'RECORDS_IN', 'register:Остатки', 4), edges(a))
        self.assertIn(('document:Заказ', 'HAS_FIELD', 'field:Заказ.Клиент', 6), edges(a))
        self.assertIn(('field:Заказ.Клиент', 'REFERENCES', 'catalog:Клиенты', 6), edges(a))
        self.assertIn(('section:Заказ.Товары', 'HAS_FIELD', 'field:Заказ.Товары.Цена', 8), edges(a))
        self.assertIn(('document:Заказ', 'HAS_FORM', 'form:Заказ.Карточка', 9), edges(a))
        self.assertTrue(all(f.analyzer == 'metadata:1c' and f.status == 'DECLARED' for f in a.facts))

    def test_form_links_descriptor_layout_and_bsl(self):
        base = 'Documents/Заказ/Forms/Карточка'
        meta = analyze(base + '.xml', xml('<Form><Properties><Name>Карточка</Name></Properties></Form>'))
        layout = analyze(base + '/Ext/Form.xml', '''<Form xmlns="http://v8.1c.ru/8.3/xcf/logform">
<Events><Event name="OnOpen">ПриОткрытии</Event></Events>
<Attributes><Attribute name="Объект" id="1"/></Attributes>
<Commands><Command name="Сохранить"><Action>Записать</Action></Command></Commands></Form>''')
        module = analyze(base + '/Ext/Form/Module.bsl', 'Процедура ПриОткрытии()\nКонецПроцедуры')
        form = 'form:Заказ.Карточка'
        self.assertIn(('@file', 'DEFINES', form, 2), edges(meta))
        self.assertIn(('@file', 'BELONGS_TO', form, 1), edges(module))
        self.assertIn((form, 'CALLS', 'symbol:ПриОткрытии', 2), edges(layout))
        self.assertIn((form, 'HAS_FIELD', 'field:Заказ.Карточка.Объект', 3), edges(layout))
        self.assertIn((form, 'CALLS', 'symbol:Записать', 4), edges(layout))

    def test_register_types_and_fields(self):
        for tag in ('InformationRegister', 'AccumulationRegister', 'AccountingRegister', 'CalculationRegister'):
            with self.subTest(tag=tag):
                a = analyze('r.xml', xml(f'''<{tag}><Properties><Name>Итоги</Name></Properties><ChildObjects>
<Dimension><Properties><Name>Товар</Name></Properties></Dimension>
<Resource><Properties><Name>Сумма</Name></Properties></Resource>
</ChildObjects></{tag}>'''))
                self.assertIn(('@file', 'DEFINES', 'register:Итоги', 2), edges(a))
                self.assertIn(('register:Итоги', 'HAS_FIELD', 'field:Итоги.Товар', 3), edges(a))
                self.assertIn(('register:Итоги', 'HAS_FIELD', 'field:Итоги.Сумма', 4), edges(a))

    def test_isolated_form_and_recorder(self):
        layout = analyze('Form.xml', '''<Form xmlns="http://v8.1c.ru/8.3/xcf/logform">
<Attributes><Attribute name="Текст"/></Attributes></Form>''')
        self.assertIn(('@file', 'HAS_FIELD', 'field:Текст', 2), edges(layout))
        a = analyze('r.xml', xml('''<AccumulationRegister><Properties><Name>Stock</Name>
<Recorders><xr:Item>Document.Sale</xr:Item></Recorders></Properties></AccumulationRegister>'''))
        self.assertIn(('register:Stock', 'RECORDED_BY', 'document:Sale', 3), edges(a))
        self.assertFalse(any(f.relation == 'WRITES' for f in a.facts))

    def test_hooks_and_job(self):
        a = analyze('s.XML', xml('''<EventSubscription><Properties><Name>Проверка</Name>
<Source><v8:Type>cfg:DocumentObject.Заказ</v8:Type><v8:Type>cfg:CatalogObject.Товары</v8:Type></Source>
<Event>BeforeWrite</Event><Handler>CommonModule.События.Проверить</Handler>
</Properties></EventSubscription>'''))
        source = 'subscription:Проверка'
        self.assertIn((source, 'SUBSCRIBES_TO', 'document:Заказ', 3), edges(a))
        self.assertIn((source, 'SUBSCRIBES_TO', 'catalog:Товары', 3), edges(a))
        self.assertIn((source, 'ON', 'event:BeforeWrite', 4), edges(a))
        self.assertIn((source, 'USES', 'module:События', 4), edges(a))
        self.assertIn((source, 'CALLS', 'symbol:Проверить', 4), edges(a))
        job = analyze('j.xml', xml('''<ScheduledJob><Properties><Name>Обмен</Name>
<MethodName>CommonModule.Сервис.Выгрузить</MethodName></Properties></ScheduledJob>'''))
        self.assertIn(('job:Обмен', 'CALLS', 'symbol:Выгрузить', 3), edges(job))
        self.assertIn(('job:Обмен', 'USES', 'module:Сервис', 3), edges(job))

    def test_adopted_object_and_typed_reference(self):
        uid = '11111111-2222-3333-4444-555555555555'
        a = analyze('m.xml', xml(f'''<CommonModule uuid="{uid}"><Properties><Name>Функции</Name>
<ObjectBelonging>Adopted</ObjectBelonging>
<ExtendedConfigurationObject>CommonModule.База</ExtendedConfigurationObject>
</Properties></CommonModule>'''))
        self.assertIn(('module:Функции', 'HAS_UUID', 'uuid:' + uid, 2), edges(a))
        self.assertIn(('@file', 'EXTENDS', 'module:Функции', 3), edges(a))
        self.assertIn(('module:Функции', 'EXTENDS', 'module:База', 4), edges(a))
        b = analyze('ext.xml', xml(f'''<Document><Properties><Name>Новый</Name>
<ExtendedConfigurationObject>{uid}</ExtendedConfigurationObject></Properties></Document>'''))
        self.assertIn(('document:Новый', 'EXTENDS', 'uuid:' + uid, 3), edges(b))

    def test_non_1c_xml(self):
        for s in ('<Document><Name>Foreign</Name></Document>', '<Form/>', '<unrelated>',
                  '<MetaDataObject><Other/></MetaDataObject>',
                  '<MetaDataObject xmlns="urn:not-1c"><Document><Properties><Name>A</Name></Properties></Document></MetaDataObject>',
                  '<data><!-- <MetaDataObject> --></data>'):
            self.assertIsNone(provider('Documents/Name/Forms/Form/Ext/Form.xml', s))
        a = analyze('m.xml', '<MetaDataObject><Document><Properties><Name>A</Name></Properties></Document></MetaDataObject>')
        self.assertIn(('@file', 'DEFINES', 'document:A', 1), edges(a))

    def test_xml_untrusted_no_io_no_payloads(self):
        inputs = ['<!DOCTYPE MetaDataObject [<!ENTITY x SYSTEM "file:///untrusted">]>' + xml('<Document>&x;</Document>'),
                  '<!DOCTYPE MetaDataObject>' + xml('<Document/>'), xml('<Document>'),
                  xml('<a>' * 100 + '</a>' * 100), xml('<x/>' * 31_000), xml('x' * 1_000_001)]
        with patch('builtins.open', side_effect=AssertionError('unexpected I/O')):
            for s in inputs:
                a = analyze('m.xml', s)
                self.assertIsInstance(a, Analysis)
                self.assertTrue(a.issues)
                self.assertFalse(a.facts)
                self.assertNotIn('untrusted', repr(a))
        a = analyze('j.xml', xml('''<ScheduledJob><Properties><Name>Загрузка</Name>
<MethodName>Run(x) / untrusted</MethodName><Description>untrusted</Description>
</Properties></ScheduledJob>'''))
        self.assertNotIn('untrusted', repr(a))
        self.assertFalse(any(f.relation == 'CALLS' for f in a.facts))
