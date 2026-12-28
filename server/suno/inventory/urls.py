from django.urls import path
from django.views.decorators.clickjacking import xframe_options_sameorigin

from suno.inventory.views import (
    inventory_dashboard,
    inventory_item_create,
    inventory_request_action,
    inventory_request_create,
    inventory_request_detail,
)

app_name = "inventory"

urlpatterns = [
    path("", inventory_dashboard, name="dashboard"),
    path(
        "articulos/nuevo/",
        xframe_options_sameorigin(inventory_item_create),
        name="item_create",
    ),
    path(
        "solicitudes/nueva/",
        xframe_options_sameorigin(inventory_request_create),
        name="request_create",
    ),
    path(
        "solicitudes/<uuid:request_id>/",
        xframe_options_sameorigin(inventory_request_detail),
        name="request_detail",
    ),
    path(
        "solicitudes/<uuid:request_id>/<str:action>/",
        inventory_request_action,
        name="request_action",
    ),
]
