"""La fila de pestañas de un módulo de obra (ADR-0060).

```
{% module_tabs %}…botones…{% endmodule_tabs %}
{% module_tabs "contracts" active="contracts" %}…{% endmodule_tabs %}
```

Pinta **una sola fila**: las pestañas del módulo (las vistas) que abren en la obra para la
persona, con las mismas comprobaciones del menú (`core/menu.py`), y a la derecha los botones de
acción que van entre las dos etiquetas (Nuevo, Importar, Exportar…), cada uno con la comprobación
de siempre en la plantilla. Las acciones nunca son pestañas. El módulo y la pestaña activa salen
de la ruta resuelta si no se dan. Un módulo de una sola vista (Flujo de caja) no pinta
pestañas, solo los botones; los demás pintan las que abren, aunque sea una (lleva a la portada
del módulo desde sus páginas de detalle). Usa el `project` del contexto, que la vista ya validó.
Solo pinta enlaces.
"""

from __future__ import annotations

from typing import Any

from django import template
from django.template.base import FilterExpression, NodeList, Parser, Token
from django.template.context import Context

from suno.core.context import web_request_context
from suno.core.menu import MODULE_OF, MODULES_BY_KEY, Module, active_tool_key, module_tabs

register = template.Library()

TEMPLATE = "suno/_module_tabs.html"


class ModuleTabsNode(template.Node):
    def __init__(
        self,
        module: FilterExpression | None,
        active: FilterExpression | None,
        nodelist: NodeList,
    ) -> None:
        self.module = module
        self.active = active
        self.nodelist = nodelist

    def render(self, context: Context) -> str:
        request = context.get("request")
        project = context.get("project")
        routed = active_tool_key(request) if request is not None else ""
        active = str(self.active.resolve(context)) if self.active is not None else routed
        module: Module | None
        if self.module is not None:
            key = str(self.module.resolve(context))
            if key not in MODULES_BY_KEY:
                raise template.TemplateSyntaxError(f"Módulo desconocido: {key!r}")
            module = MODULES_BY_KEY[key]
        else:
            module = MODULE_OF.get(routed)
        tabs: tuple[Any, ...] = ()
        if module is not None and project is not None and request is not None:
            tabs = module_tabs(web_request_context(request), project, module)
        # Ya es una cadena segura (salida de la plantilla, escapada); `strip()` la volvería texto.
        rendered = self.nodelist.render(context)
        actions = rendered if rendered.strip() else ""
        if module is None or len(module.tabs) < 2:
            tabs = ()  # Flujo de caja: una sola vista, sin pestañas.
        if not tabs and not actions:
            return ""
        return context.template.engine.get_template(TEMPLATE).render(
            context.new(
                {
                    "module": module,
                    "tabs": tabs,
                    "active": active,
                    "actions": actions,
                }
            )
        )


@register.tag("module_tabs")
def do_module_tabs(parser: Parser, token: Token) -> ModuleTabsNode:
    bits = token.split_contents()[1:]
    module = None
    active = None
    for bit in bits:
        if bit.startswith("active="):
            active = parser.compile_filter(bit.removeprefix("active="))
        elif module is None:
            module = parser.compile_filter(bit)
        else:
            raise template.TemplateSyntaxError("module_tabs: «módulo» y «active=» como mucho.")
    nodelist = parser.parse(("endmodule_tabs",))
    parser.delete_first_token()
    return ModuleTabsNode(module, active, nodelist)
