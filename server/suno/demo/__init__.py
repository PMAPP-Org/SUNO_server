"""Demo de portafolio (`seed_portfolio_demo`): una organización de muestra con tres obras.

Es aprovisionamiento offline, como los demás sembradores: busca y borra filas de la organización de
demo sin un contexto de petición (por eso el paquete figura en `ALLOWED` de
`core/tests/test_architecture.py`). Todo lo que tiene servicio se escribe con él y un
`RequestContext` del usuario que corresponde. Los datos son ficticios
(ver `docs/operacion/demo.md`).
"""
