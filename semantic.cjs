// Только виртуальная файловая система снимка. Не грузим tsconfig, плагины или код проекта.
const ts = require('typescript');
const {files, path, symbol, line, column, offset} = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const norm = file => file.replace(/^\//, '');
const all = new Map(Object.entries(files));
const options = {noLib: true, noEmit: true, types: [], target: ts.ScriptTarget.Latest,
  jsx: ts.JsxEmit.Preserve, module: ts.ModuleKind.ESNext, moduleResolution: ts.ModuleResolutionKind.Bundler};
const host = {
  getCompilationSettings: () => options,
  getScriptFileNames: () => [...all.keys()].map(x => '/'+x),
  getScriptVersion: () => '1',
  getScriptSnapshot: file => all.has(norm(file)) ? ts.ScriptSnapshot.fromString(all.get(norm(file))) : undefined,
  getCurrentDirectory: () => '/', getDefaultLibFileName: () => '/lib.d.ts',
  fileExists: file => all.has(norm(file)), readFile: file => all.get(norm(file)),
  readDirectory: () => [], useCaseSensitiveFileNames: () => true,
};
const service = ts.createLanguageService(host);
const program = service.getProgram();
const source = program.getSourceFile('/'+path);
const row = (src,pos) => src.getLineAndCharacterOfPosition(pos).line+1;
const points = [];
function walk(node) {
  if (ts.isIdentifier(node) && node.text===symbol && row(source,node.getStart())===line)
    if (!column || source.getLineAndCharacterOfPosition(node.getStart()).character+1===column)
      points.push(node.getStart());
  ts.forEachChild(node, walk);
}
walk(source);
const records = new Map();
if (points.length===1) {
  for (const ref of service.getReferencesAtPosition('/'+path,points[0]) || []) {
    const src = program.getSourceFile(ref.fileName);
    if (!src || !all.has(norm(ref.fileName))) continue;
    const start = ref.textSpan.start;
    const item = {path:norm(ref.fileName),line:row(src,start),
      column:src.getLineAndCharacterOfPosition(start).character+1,
      length:ref.textSpan.length,write:!!ref.isWriteAccess};
    const key = JSON.stringify([item.path,start,item.length]);
    if (!records.has(key) || item.write) records.set(key,item);
  }
}
const sorted = [...records.values()].sort((a,b) => a.path===b.path ?
  a.line-b.line || a.column-b.column : a.path<b.path ? -1 : 1);
console.log(JSON.stringify({engine:'typescript '+ts.version, matches:points.length,
  total:records.size, references:sorted.slice(offset,offset+30),
  next_offset:offset+30<sorted.length ? offset+30 : null,
  syntax_errors:service.getSyntacticDiagnostics('/'+path).length}));
service.dispose();
