"""Páginas de la conexión con Microsoft (correspondencia C3, spec 2 y 6).

El regreso (`callback`) llega como una navegación `GET` desde otro sitio: la cookie de sesión es
`SameSite=Lax`, así que viene. La dirección trae el código y el `state`, por eso:

- siempre termina en una redirección a una dirección limpia (el código no queda en el historial);
- no usa `login_required`: pondría la dirección completa, con el código, en `?next=`;
- responde con `Referrer-Policy: no-referrer` y `Cache-Control: no-store`. Caddy respeta esa
  cabecera y quita el código y el `state` de su log (`infra/Caddyfile`).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.utils.cache import add_never_cache_headers
from django.views.decorators.http import require_GET, require_POST

from suno.core.context import RequestContext
from suno.core.models import MailOAuthFlow, MailOAuthResult
from suno.core.scoping import scoped_qs

from .common import CorrespondenceRejected
from .mail_views import _account, _manager
from .ms_connect import admin_link, complete_connection, start_connection
from .org_views import _ctx, _page


@dataclass(frozen=True)
class _Text:
    title: str
    body: str
    #: Con el enlace de aprobación para el administrador.
    admin: bool = False


#: Lo único que se lee del regreso. `error_description` no: ni se muestra ni se guarda.
PARAMS = ("code", "state", "error")
EXPIRED = _Text(
    "La conexión venció",
    "Pasaron más de 10 minutos, ya se había usado o se abrió en otra sesión. Vuelve a la lista y "
    "pulsa «Conectar con Microsoft» otra vez.",
)
TEXTS: dict[str, _Text] = {
    str(MailOAuthResult.CONNECTED): _Text(
        "Cuenta conectada", "SUNO leerá el correo en la próxima corrida, en unos minutos."
    ),
    str(MailOAuthResult.WRONG_ACCOUNT): _Text(
        "Iniciaste sesión con otra cuenta",
        "La cuenta de Microsoft no es la que escribiste en SUNO. Conéctala otra vez y elige la "
        "correcta. Si la dirección es un alias de una cuenta personal, escribe la principal. Si "
        "es un buzón compartido, márcalo en la cuenta.",
    ),
    str(MailOAuthResult.NO_MAILBOX): _Text(
        "No se pudo leer el buzón",
        "La cuenta inició sesión, pero Microsoft no deja leer ese buzón. Si es compartido, pide "
        "al administrador acceso completo para la persona que lo conecta y comprueba que la "
        "dirección sea la principal. Si es propio, comprueba que tenga correo de Outlook.",
    ),
    str(MailOAuthResult.ADMIN): _Text(
        "Falta la aprobación del administrador",
        "En tu empresa, un administrador de Microsoft 365 debe aprobar SUNO una vez. Envíale este "
        "enlace y, cuando lo apruebe, conecta la cuenta otra vez.",
        admin=True,
    ),
    str(MailOAuthResult.CANCELLED): _Text(
        "No se conectó la cuenta",
        "El acceso no se aprobó en Microsoft. Si Microsoft te dijo que hace falta un "
        "administrador, envíale este enlace y, cuando lo apruebe, conecta la cuenta otra vez.",
        admin=True,
    ),
    str(MailOAuthResult.CHANGED): _Text(
        "La cuenta cambió mientras la conectabas",
        "Alguien cambió la dirección o el tipo de buzón. Revísala y conéctala otra vez.",
    ),
    str(MailOAuthResult.FORBIDDEN): _Text(
        "Ya no puedes conectar cuentas", "Tu acceso en SUNO cambió mientras conectabas la cuenta."
    ),
    str(MailOAuthResult.UNAVAILABLE): _Text(
        "La conexión con Microsoft no está disponible",
        "No es un problema de tu cuenta. Inténtalo más tarde y, si sigue igual, avisa a quien "
        "opera SUNO.",
    ),
    str(MailOAuthResult.FAILED): _Text(
        "No se pudo conectar la cuenta",
        "Microsoft respondió algo que SUNO no pudo comprobar. La cuenta quedó como estaba: "
        "inténtalo otra vez.",
    ),
}


def _private(response: HttpResponse) -> HttpResponse:
    add_never_cache_headers(response)
    response["Referrer-Policy"] = "no-referrer"
    return response


@login_required(login_url="platform_login")
@require_POST
def connect(request: HttpRequest, account_id: UUID) -> HttpResponse:
    ctx = _manager(request)
    account = _account(ctx, account_id)
    try:
        url = start_connection(ctx, account.pk, request.session.session_key or "")
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
        return redirect("correspondence_org:accounts")
    # La arma `ms_identity.authorize_url` con un servidor fijo: nada viene de la petición.
    return _private(HttpResponseRedirect(url))


def _return_context(request: HttpRequest) -> RequestContext | None:
    """`None` sin sesión o sin la sección: la página limpia pide entrar o contesta 404, sin el
    código en la dirección."""
    if not request.user.is_authenticated:
        return None
    try:
        return _ctx(request)
    except Http404:
        return None


@require_GET
def callback(request: HttpRequest) -> HttpResponse:
    ctx = _return_context(request)
    flow: MailOAuthFlow | None = None
    if ctx is not None:
        params = {name: request.GET[name] for name in PARAMS if name in request.GET}
        flow = complete_connection(ctx, params, request.session.session_key or "")
    if flow is None:
        return _private(redirect("correspondence_org:ms_expired"))
    return _private(redirect("correspondence_org:ms_result", flow.pk))


@login_required(login_url="platform_login")
@require_GET
def expired(request: HttpRequest) -> HttpResponse:
    return _result(request, _manager(request), EXPIRED, ok=False)


@login_required(login_url="platform_login")
@require_GET
def result(request: HttpRequest, flow_id: UUID) -> HttpResponse:
    # Sin exigir el rol de gestor (revisión de C3): «Ya no puedes conectar cuentas» es para quien
    # lo perdió mientras conectaba. Cada uno ve solo sus conexiones; los botones de gestor no
    # salen si no lo es.
    ctx = _ctx(request)
    flow = (
        scoped_qs(ctx, MailOAuthFlow)
        .select_related("account")
        .filter(pk=flow_id, user_id=ctx.user_id)
        .exclude(result="")
        .first()
    )
    if flow is None:
        raise Http404
    text = TEXTS[flow.result]
    return _result(
        request, ctx, text, ok=flow.result == MailOAuthResult.CONNECTED, flow=flow,
        admin_url=admin_link(flow.account) if text.admin else "",
    )  # fmt: skip


def _result(
    request: HttpRequest, ctx: RequestContext, text: _Text, **context: object
) -> HttpResponse:
    return _private(_page(request, ctx, "suno/correspondence/ms_result.html", text=text, **context))


@require_GET
def admin_done(request: HttpRequest) -> HttpResponse:
    """Adonde Microsoft devuelve al administrador. Quien llega puede no tener cuenta en SUNO: es
    una página informativa, que **no comprueba, vincula ni cambia nada** (Microsoft advierte que
    estos parámetros los puede inventar cualquiera)."""
    approved = "error" not in request.GET
    return _private(
        render(request, "suno/correspondence/ms_admin_done.html", {"approved": approved})
    )
