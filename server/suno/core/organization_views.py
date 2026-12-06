"""Página "Organización" (costos, pieza 7b, ⚑D2): la configuración que vale para todas las
obras. Hoy, solo "Días de pago". Acceso: `can_manage_organization` (403 sin él)."""

from __future__ import annotations

from typing import cast

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from suno.core.context import Principal, RequestContext, resolve_request_context
from suno.core.models import AppUser
from suno.core.models.tenancy import MAX_PAYMENT_DAYS
from suno.core.navigation import platform_navigation
from suno.core.organization_services import set_payment_days
from suno.core.policies import can_manage_organization
from suno.core.scoping import get_organization


class PaymentDaysForm(forms.Form):
    payment_days = forms.IntegerField(
        label="Días de pago",
        min_value=0,
        max_value=MAX_PAYMENT_DAYS,
        # La ayuda de la plantilla (`payment-days-help`) se lee con el campo.
        widget=forms.NumberInput(attrs={"aria-describedby": "payment-days-help"}),
    )


def _ctx(request: HttpRequest) -> RequestContext:
    user = cast(AppUser, request.user)
    ctx = resolve_request_context(Principal(user_id=user.pk, org_id=user.org_id))
    if not can_manage_organization(ctx, ctx.org_id):
        raise PermissionDenied
    return ctx


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def settings_page(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    organization = get_organization(ctx)
    form = PaymentDaysForm(
        request.POST or None, initial={"payment_days": organization.payment_days}
    )
    if request.method == "POST" and form.is_valid():
        set_payment_days(ctx, form.cleaned_data["payment_days"])
        messages.success(request, "Días de pago guardados.")
        return redirect("organization:settings")
    return render(
        request,
        "suno/organization/settings.html",
        {
            "organization": organization,
            "navigation": platform_navigation(ctx),
            "sidebar_active": "organization",
            "form": form,
        },
    )
