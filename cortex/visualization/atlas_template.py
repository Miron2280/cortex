"""Встроенный шаблон без внешних ресурсов и интерпретации данных как HTML."""
from cortex.visualization.atlas_graph import GRAPH
from cortex.visualization.atlas_views import VIEWS
from cortex.visualization.atlas_css import CSS

PAGE = r"""<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Cortex · Карта проекта</title><style>@@CSS@@
</style><header><b><i>⟫</i> Cortex</b><span id="repo"></span><span id="stamp"></span></header><nav></nav><main></main>
<script type="application/json" id="model">@@PAYLOAD@@</script><script>@@JS@@
</script></html>""".replace('@@CSS@@',CSS).replace('@@JS@@',GRAPH+'\n'+VIEWS)
