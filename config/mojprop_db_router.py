"""Fail-closed routing for the root-runtime MOJ PROP simulation app."""

MOJPROP_DB_ALIAS = "mojprop"

MOJPROP_COMMERCE_MODEL_LABELS = frozenset({
    "mojprop_commerce.buyer",
    "mojprop_commerce.catalogproduct",
    "mojprop_commerce.lead",
    "mojprop_commerce.quote",
    "mojprop_commerce.order",
    "mojprop_commerce.orderline",
    "mojprop_commerce.invoice",
    "mojprop_commerce.chainreceipt",
    "mojprop_commerce.ledgerentry",
    "mojprop_commerce.walletchallenge",
    "mojprop_commerce.entitlement",
    "mojprop_commerce.outboxevent",
    "mojprop_commerce.inboxevent",
    "mojprop_commerce.signalplan",
    "mojprop_commerce.signalsubscription",
    "mojprop_commerce.researchissue",
    "mojprop_commerce.signaldeliveryreceipt",
})

LEGACY_SIMULATION_MODEL_LABELS = frozenset({
    "prop_firm.propsimulationidentity",
    "prop_firm.propsimulationinvoiceowner",
    "prop_firm.propsimulationaccount",
    "prop_firm.propsimulationloginchallenge",
    "prop_firm.propsimulationevent",
    "prop_firm.propsimulationpayment",
    "prop_firm.propsimulationpayoutcommitment",
    "prop_firm.propsimulationstagetransition",
})

ISOLATED_MODEL_LABELS = LEGACY_SIMULATION_MODEL_LABELS | MOJPROP_COMMERCE_MODEL_LABELS


def _label_for_model(model_or_instance):
    meta = getattr(model_or_instance, "_meta", None)
    return (getattr(meta, "label_lower", "") or "").lower()


def _is_isolated(model_or_instance):
    return _label_for_model(model_or_instance) in ISOLATED_MODEL_LABELS


class MojPropDatabaseRouter:
    """Isolate new MojProp commerce while preserving legacy opt-in semantics."""

    def _alias_configured(self):
        from django.conf import settings
        return MOJPROP_DB_ALIAS in settings.DATABASES

    def _legacy_alias_enabled(self):
        """Keep the eight historical simulation models opt-in.

        Test settings may define a tenant SQLite alias so new commerce models
        can be exercised, but that must not silently migrate legacy simulation
        tables away from the default database.
        """
        from django.conf import settings
        return (
            self._alias_configured()
            and getattr(settings, "MPW_MOJPROP_DB_ALIAS_ENABLED", False) is True
        )

    def db_for_read(self, model, **hints):
        label = _label_for_model(model)
        if label in MOJPROP_COMMERCE_MODEL_LABELS:
            return MOJPROP_DB_ALIAS
        if label in LEGACY_SIMULATION_MODEL_LABELS and self._legacy_alias_enabled():
            return MOJPROP_DB_ALIAS
        return None

    def db_for_write(self, model, **hints):
        return self.db_for_read(model, **hints)

    def allow_relation(self, obj1, obj2, **hints):
        left = _label_for_model(obj1)
        right = _label_for_model(obj2)
        if left in MOJPROP_COMMERCE_MODEL_LABELS or right in MOJPROP_COMMERCE_MODEL_LABELS:
            return left in MOJPROP_COMMERCE_MODEL_LABELS and right in MOJPROP_COMMERCE_MODEL_LABELS
        if self._legacy_alias_enabled() and (left in LEGACY_SIMULATION_MODEL_LABELS or right in LEGACY_SIMULATION_MODEL_LABELS):
            return left in LEGACY_SIMULATION_MODEL_LABELS and right in LEGACY_SIMULATION_MODEL_LABELS
        return None

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        label = f"{app_label}.{model_name}".lower() if app_label and model_name else _label_for_model(hints.get("model"))
        if db == MOJPROP_DB_ALIAS:
            if label in MOJPROP_COMMERCE_MODEL_LABELS:
                return True
            if label in LEGACY_SIMULATION_MODEL_LABELS:
                return self._legacy_alias_enabled()
            return False
        if label in MOJPROP_COMMERCE_MODEL_LABELS:
            return False
        if label in LEGACY_SIMULATION_MODEL_LABELS and self._legacy_alias_enabled():
            return False
        return None
