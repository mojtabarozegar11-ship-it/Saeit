"""Dedicated routing for the new Starter30 commerce-to-simulation identity link."""

from django.core.exceptions import ImproperlyConfigured

MOJPROP_DB_ALIAS = "mojprop"
STARTER30_LINK_LABEL = "mojprop_commerce.starter30simulationlink"


def _label(model_or_instance):
    meta = getattr(model_or_instance, "_meta", None)
    return (getattr(meta, "label_lower", "") or "").lower()


class Starter30SimulationLinkRouter:
    """Keep the new cross-system identity adapter on the dedicated tenant DB."""

    @staticmethod
    def _require_tenant_alias():
        from django.conf import settings
        if MOJPROP_DB_ALIAS not in settings.DATABASES:
            raise ImproperlyConfigured(
                "Starter30 identity mapping unavailable: dedicated MojProp database is not configured."
            )

    def db_for_read(self, model, **hints):
        if _label(model) == STARTER30_LINK_LABEL:
            self._require_tenant_alias()
            return MOJPROP_DB_ALIAS
        return None

    def db_for_write(self, model, **hints):
        return self.db_for_read(model, **hints)

    def allow_relation(self, obj1, obj2, **hints):
        left, right = _label(obj1), _label(obj2)
        if STARTER30_LINK_LABEL in (left, right):
            return left.startswith("mojprop_commerce.") and right.startswith("mojprop_commerce.")
        return None

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        label = (
            f"{app_label}.{model_name}".lower()
            if app_label and model_name
            else _label(hints.get("model"))
        )
        if label == STARTER30_LINK_LABEL:
            return db == MOJPROP_DB_ALIAS
        return None
