
from django.contrib import admin
from django.views.generic import TemplateView
from django.urls import include, path
from django.views.generic import RedirectView
from command_center.views import dashboard as staff_dashboard

from core.views import home, platform_page, taniya_studio
from core.mojplaywin_views import venture
from core.commerce_views import store_home, auctions_home
from core.crown_checkout import crown_cosmetic_checkout
from core.mpw_legacy_guest_checkout_redirect import legacy_guest_checkout
from core.mojplaywin_product_detail import brand_product_detail
from core.seo_views import site_search, robots_txt, sitemap_xml, persian_author_profile, indexnow_key
from core.weather_views import weather
from core.academy_views import (
    academy, education, education_course_detail, education_enroll,
    education_lesson, education_lesson_complete, education_bookmark,
    education_assessment, education_assessment_submit, education_dashboard,
    education_certificate, education_issue_certificate,
    education_private_asset_download,
)
from core.services_views import services
from core.mojtaba_bot_portal import mojtaba_bot_portal
from core.zomorod_public_views import agriculture_index, agriculture_guide, zomorod_hero_image
from core.company_content_views import company_gallery, company_content_feed, company_portal_home
from core.faremah_views import faremah_home
from core.knowledge_views import knowledge_article_detail, knowledge_book_detail, knowledge_domain_detail
from prop_firm.starter30_views import starter30_checkout, starter30_status
from services.mpw_trx_public_pages import support_page, terms_page, privacy_page, cookies_page


def _host_aware_home(request):
    """Keep the new English Moj Prop domain on its own product surface."""
    host = request.get_host().split(":")[0].lower()
    if host in {"mojprop.top", "www.mojprop.top"}:
        return TemplateView.as_view(
            template_name="moj-prop-v4/mojprop-top-commercial.html",
            extra_context={"canonical_url": "https://mojprop.top/"},
        )(request)
    return services(request)

def _host_aware_mojprop_page(request):
    """Serve the canonical MojProp commercial catalog on its legacy path too.

    Some cPanel/vhost configurations still redirect the domain root to
    /moj-prop/. Keep the legacy MojPlayWin page on its own hosts, but never
    expose its stale prelaunch catalog as the MojProp.top storefront.
    """
    host = request.get_host().split(":")[0].rstrip(".").lower()
    if host in {"mojprop.top", "www.mojprop.top"}:
        return TemplateView.as_view(
            template_name="moj-prop-v4/mojprop-top-commercial.html",
            extra_context={"canonical_url": "https://mojprop.top/"},
        )(request)
    return TemplateView.as_view(
        template_name="moj-prop-v4/index.html",
    )(request)


urlpatterns = [
    path("", _host_aware_home, name="home"),
    path("mojtaba.bot.ai/", mojtaba_bot_portal, name="mojtaba_bot_portal"),
    path("authors/mojtaba-rozegar/", persian_author_profile, name="mojtaba_roozegar_author_profile"),
    path("ghanadi/", TemplateView.as_view(template_name="core/ghanadi.html"), name="ghanadi"),
    path("faremah/", faremah_home, name="faremah_home"),
    path("agriculture/", agriculture_index, name="agriculture"),
    path("agriculture/assets/zomorod-olive-v1/<str:filename>.webp", zomorod_hero_image, name="agriculture_hero_asset"),
    path("agriculture/<slug:slug>/", agriculture_guide, name="agriculture_guide"),
    path("amozeshgah/assets/zomorod-education-v1/<str:filename>.webp", zomorod_hero_image, name="education_hero_asset"),
    path("static/site/heroes/<str:filename>.webp", zomorod_hero_image, name="site_hero_image"),
    path("industry/", lambda request: platform_page(request, "industry"), name="industry"),
    path("guides/agriculture/", RedirectView.as_view(pattern_name="agriculture", permanent=True), name="guide_agriculture_legacy"),
    path("guides/industry/", RedirectView.as_view(pattern_name="industry", permanent=True), name="guide_industry_legacy"),
    path("guides/research/", RedirectView.as_view(pattern_name="research", permanent=True), name="guide_research_legacy"),
    path("vehicles/", lambda request: platform_page(request, "vehicles"), name="vehicles"),
    path("gold/", lambda request: platform_page(request, "gold"), name="gold"),
    path("marketing/", lambda request: platform_page(request, "marketing"), name="marketing"),
    path("chain-stores/", lambda request: platform_page(request, "chain-stores"), name="chain_stores"),
    path("ventures/<slug:slug>/", venture, name="mojplaywin_venture"),
    path("research/", lambda request: platform_page(request, "research"), name="research"),
    path("knowledge/", lambda request: platform_page(request, "knowledge"), name="knowledge"),
    path("knowledge/article/<slug:slug>/", knowledge_article_detail, name="knowledge_article_detail"),
    path("knowledge/book/<slug:slug>/", knowledge_book_detail, name="knowledge_book_detail"),
    path("knowledge/domain/<slug:slug>/", knowledge_domain_detail, name="knowledge_domain_detail"),
    path("market/", lambda request: platform_page(request, "market"), name="market"),
    path("economy/", lambda request: platform_page(request, "economy"), name="economy"),
    path("studio/", lambda request: platform_page(request, "studio"), name="studio"),
    path("taniya/", taniya_studio, name="taniya_studio"),
    path("agents/", lambda request: platform_page(request, "agents"), name="agents"),
    path("search/", site_search, name="site_search"),
    path("robots.txt", robots_txt, name="robots_txt"),
    path("<str:key>.txt", indexnow_key, name="indexnow_key"),
    path("sitemap.xml", sitemap_xml, name="sitemap_xml"),
    path("store/", store_home, name="store"),
    path("store/product/<int:product_id>/", brand_product_detail, name="store_product_detail"),
    path("store/product/<int:product_id>/checkout/", legacy_guest_checkout, name="mpw_legacy_guest_checkout_redirect"),
    path("store/crown/<int:product_id>/checkout/", crown_cosmetic_checkout, name="crown_cosmetic_checkout"),
    path("auctions/", auctions_home, name="auctions"),
    path("company-gallery/", company_gallery, name="company_gallery"),
    path("company-content/<slug:slug>/", company_content_feed, name="company_content_feed"),
    path("company/office/login/", RedirectView.as_view(url="/admin/login/?next=/staff/command-center/", permanent=False), name="company_office_login"),
    # Keep the company-office entry point private: unauthenticated visitors must
    # go through the staff login instead of being silently sent to a public page.
    path("company/office/", RedirectView.as_view(url="/company/office/login/", permanent=False), name="company_office_fallback"),
    path("company/", lambda request: company_portal_home(request) if request.method == "POST" else platform_page(request, "company"), name="company"),
    path("company/<slug:slug>/", lambda request, slug: platform_page(request, "company"), name="company_detail"),
    path("about/", RedirectView.as_view(pattern_name="company", permanent=True), name="about"),
    path("contact/", RedirectView.as_view(url="/ask-master/index.php?service=1", permanent=False), name="contact"),
    path("support/", support_page, name="mpw_support"),
    path("terms/", terms_page, name="mpw_terms"),
    path("privacy/", privacy_page, name="mpw_privacy"),
    path("cookies/", cookies_page, name="mpw_cookies"),
    path("weather/", weather, name="weather"),
    # Canonical education platform under the requested company path.
    path("amozeshgah/", education, name="education"),
    path("amozeshgah/dashboard/", education_dashboard, name="education_dashboard"),
    path("amozeshgah/certificate/<str:code>/", education_certificate, name="education_certificate"),
    path("amozeshgah/private-asset/<int:asset_id>/download/", education_private_asset_download, name="education_private_asset_download"),
    path("amozeshgah/course/<slug:slug>/", education_course_detail, name="education_course_detail"),
    path("amozeshgah/course/<slug:slug>/enroll/", education_enroll, name="education_enroll"),
    path("amozeshgah/course/<slug:slug>/lesson/<int:lesson_id>/", education_lesson, name="education_lesson"),
    path("amozeshgah/course/<slug:slug>/lesson/<int:lesson_id>/complete/", education_lesson_complete, name="education_lesson_complete"),
    path("amozeshgah/course/<slug:slug>/lesson/<int:lesson_id>/bookmark/", education_bookmark, name="education_bookmark"),
    path("amozeshgah/course/<slug:slug>/assessment/<int:assessment_id>/", education_assessment, name="education_assessment"),
    path("amozeshgah/course/<slug:slug>/assessment/<int:assessment_id>/submit/", education_assessment_submit, name="education_assessment_submit"),
    path("amozeshgah/course/<slug:slug>/certificate/issue/", education_issue_certificate, name="education_issue_certificate"),
    # Keep the previous public paths available for bookmarks and older links.
    path("education/", education, name="education_legacy"),
    path("education/dashboard/", education_dashboard, name="education_dashboard_legacy"),
    path("education/certificate/<str:code>/", education_certificate, name="education_certificate_legacy"),
    path("education/course/<slug:slug>/", education_course_detail, name="education_course_detail_legacy"),
    path("education/course/<slug:slug>/enroll/", education_enroll, name="education_enroll_legacy"),
    path("education/course/<slug:slug>/lesson/<int:lesson_id>/", education_lesson, name="education_lesson_legacy"),
    path("education/course/<slug:slug>/lesson/<int:lesson_id>/complete/", education_lesson_complete, name="education_lesson_complete_legacy"),
    path("education/course/<slug:slug>/lesson/<int:lesson_id>/bookmark/", education_bookmark, name="education_bookmark_legacy"),
    path("education/course/<slug:slug>/assessment/<int:assessment_id>/", education_assessment, name="education_assessment_legacy"),
    path("education/course/<slug:slug>/assessment/<int:assessment_id>/submit/", education_assessment_submit, name="education_assessment_submit_legacy"),
    path("education/course/<slug:slug>/certificate/issue/", education_issue_certificate, name="education_issue_certificate_legacy"),
    path("academy/", academy, name="academy"),
    path("services/", services, name="services"),
    path("staff/command-center/", include("command_center.urls")),
    path("staff/", staff_dashboard, name="staff_management"),
    path("farnaz/", include("farnaz.urls")),
    path("admin/", admin.site.urls),
    path("api/", include("core.urls")),
]

from functools import partial
from core.financial_brand_pages import BRANDS, financial_brand_page

# Prepend these distinct service routes so existing brand roots and app includes
# continue to resolve normally while the new finance subpages take precedence.
_finance_routes = []
for _brand_slug, _fa, _en, _ar in BRANDS:
    _finance_routes.extend([
        path(f"{_brand_slug}/market-signals/", partial(financial_brand_page, brand=_brand_slug, locale="host", page_type="signals"), name=f"finance_{_brand_slug}_signals"),
        path(f"{_brand_slug}/digital-products/", partial(financial_brand_page, brand=_brand_slug, locale="host", page_type="store"), name=f"finance_{_brand_slug}_store"),
        path(f"{_brand_slug}/game/", partial(financial_brand_page, brand=_brand_slug, locale="host", page_type="game"), name=f"game_{_brand_slug}"),
        path(f"ar/{_brand_slug}/market-signals/", partial(financial_brand_page, brand=_brand_slug, locale="ar", page_type="signals"), name=f"finance_ar_{_brand_slug}_signals"),
        path(f"ar/{_brand_slug}/digital-products/", partial(financial_brand_page, brand=_brand_slug, locale="ar", page_type="store"), name=f"finance_ar_{_brand_slug}_store"),
    ])
urlpatterns = _finance_routes + urlpatterns

from core.newsletter_views import newsletter_home, newsletter_archive, newsletter_detail
urlpatterns += [path("newsletter/", newsletter_home, name="newsletter"), path("newsletter/archive/", newsletter_archive, name="newsletter_archive"), path("newsletter/<slug:slug>/", newsletter_detail, name="newsletter_detail")]

from core.blog_views import blog_home, blog_page
urlpatterns += [path("blog/", blog_home, name="blog"), path("blog/<path:slug>/", blog_page, name="blog_page")]


# Moj Prop public request intake is deliberately separate from payment and order APIs.
from core.mojprop_views import mojprop_intake, mojprop_receipt_status
from core.mojprop_quote_views import customer_quote
from core.signal_free_views import signal_free_subscribe, signal_free_confirm, signal_free_unsubscribe
# The public /moj-prop/ directory is served as a static product surface by Apache.
# Keep the intake API at a root-level WSGI path so GET and POST reach Passenger.
urlpatterns += [
    path("moj-prop/", _host_aware_mojprop_page, name="mojprop_home"),
    path("moj-prop/starter-30-trx/", TemplateView.as_view(template_name="moj-prop-v4/starter-30-trx/index.html"), name="mojprop_starter30_public"),
    path("mojprop-starter30-checkout/", starter30_checkout, name="mojprop_starter30_checkout"),
    path("mojprop-starter30-status/", starter30_status, name="mojprop_starter30_status"),
    path("moj-prop-intake/", mojprop_intake, name="mojprop_intake"),
    path("moj-prop-status/", mojprop_receipt_status, name="mojprop_receipt_status"),
    path("moj-prop-quote/<str:token>/", customer_quote, name="mojprop_quote_public"),
    path("moj-prop/intake/", mojprop_intake, name="mojprop_intake_legacy"),
    # Root-level WSGI paths avoid Apache's static /moj-prop/ directory.
    path("moj-signal-free-subscribe/", signal_free_subscribe, name="moj_signal_free_subscribe"),
    path("moj-signal-free-confirm/<str:token>/", signal_free_confirm, name="moj_signal_free_confirm"),
    path("moj-signal-free-unsubscribe/<str:token>/", signal_free_unsubscribe, name="moj_signal_free_unsubscribe"),
]

# Explicit merchant URLs; handlers retain host, ownership and release checks.
urlpatterns += [path("", include("config.mpw_commerce_urls"))]

# MojProp private report delivery is host-bound and remains fail-closed.
from mpw_commerce.mojprop_downloads import download_mojprop_paid_item
from mpw_commerce.mojprop_checkout_views import (
    mojprop_create_order, mojprop_wallet_challenge,
    mojprop_wallet_signature, mojprop_issue_invoice,
)
urlpatterns += [
    path("mojprop-commerce/orders/", mojprop_create_order, name="mojprop_commerce_order"),
    path("mojprop-commerce/wallet-challenge/", mojprop_wallet_challenge, name="mojprop_commerce_wallet_challenge"),
    path("mojprop-commerce/wallet-signature/", mojprop_wallet_signature, name="mojprop_commerce_wallet_signature"),
    path("mojprop-commerce/invoice/", mojprop_issue_invoice, name="mojprop_commerce_invoice"),
    path("mojprop-commerce/download/<int:item_id>/", download_mojprop_paid_item,
         name="mojprop_commerce_download"),
]

from django.conf import settings as _mojprop_settings

# A source merge cannot expose the paid learner portal. All four independent
# owner-verified production gates must be set explicitly; none defaults on.
if all(
    getattr(_mojprop_settings, flag, False) is True
    for flag in (
        "MPW_MOJPROP_BUYER_PORTAL_APPROVED",
        "MPW_MOJPROP_BUYER_TRANSACTIONAL_EMAIL_APPROVED",
        "MPW_MOJPROP_BUYER_SHARED_RATE_LIMIT_VERIFIED",
        "MPW_MOJPROP_BUYER_DELIVERY_RECOVERY_VERIFIED",
    )
):
    from prop_firm.customer_portal_views import buyer_portal

    urlpatterns += [
        path("mojprop-buyer-portal/", buyer_portal, name="mojprop_buyer_portal"),
    ]

if getattr(_mojprop_settings, "MPW_MOJPROP_STAGING_IDENTITY_ROUTE_ENABLED", False):
    from prop_firm.staging_identity_views import (
        staging_identity_activate,
        staging_identity_challenge,
        staging_identity_consume,
        staging_identity_register,
    )
    from prop_firm.staging_commerce_views import staging_commerce_preview

    urlpatterns += [
        path(
            "internal/mojprop/staging/identity/register/",
            staging_identity_register,
            name="mojprop_staging_identity_register",
        ),
        path(
            "internal/mojprop/staging/identity/activate/",
            staging_identity_activate,
            name="mojprop_staging_identity_activate",
        ),
        path(
            "internal/mojprop/staging/identity/challenge/",
            staging_identity_challenge,
            name="mojprop_staging_identity_challenge",
        ),
        path(
            "internal/mojprop/staging/identity/consume/",
            staging_identity_consume,
            name="mojprop_staging_identity_consume",
        ),
        path(
            "internal/mojprop/staging/commerce/preview/",
            staging_commerce_preview,
            name="mojprop_staging_commerce_preview",
        ),
    ]
