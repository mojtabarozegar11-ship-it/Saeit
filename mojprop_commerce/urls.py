"""MojProp tenant-commerce public URL routes."""
from django.urls import path

from .views import public_catalog

app_name = "mojprop_commerce"

urlpatterns = [
    path("catalog/", public_catalog, name="catalog"),
]
