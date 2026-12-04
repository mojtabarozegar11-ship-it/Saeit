"""Host-independent public sample pages for Moj Prop's commercial catalog."""
from __future__ import annotations

from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import render


SAMPLE_TEMPLATES = {
    "prop-blueprint": "moj-prop-v4/samples/prop-blueprint/index.html",
    "gold-market-brief": "moj-prop-v4/samples/gold-market-brief/index.html",
    "educational-signal": "moj-prop-v4/samples/educational-signal/index.html",
    "commercial-gate-audit": "moj-prop-v4/samples/commercial-gate-audit/index.html",
}


def mojprop_sample(request: HttpRequest, slug: str) -> HttpResponse:
    """Render only an explicitly catalogued sample; unknown slugs remain 404."""
    template_name = SAMPLE_TEMPLATES.get(slug)
    if template_name is None:
        raise Http404("Moj Prop sample not found")
    return render(request, template_name)
