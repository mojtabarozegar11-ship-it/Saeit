"""English-only public Starter30 checkout views."""
from __future__ import annotations

from html import escape
import json

from django.conf import settings
from django.core.exceptions import DisallowedHost
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.middleware.csrf import get_token
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods


_MOJPROP_PUBLIC_HOSTS = frozenset({"mojprop.top", "www.mojprop.top"})
_MOJPROP_LEGACY_HOSTS = frozenset({"mojplaywin.com", "www.mojplaywin.com"})


def _redirect_or_reject_non_mojprop_host(request):
    """Route legacy MojPlayWin GET links to MojProp; never process them there."""
    try:
        host = request.get_host().split(":", 1)[0].rstrip(".").lower()
    except DisallowedHost as exc:
        raise Http404 from exc
    if host in _MOJPROP_PUBLIC_HOSTS:
        return None
    if host in _MOJPROP_LEGACY_HOSTS and request.method in {"GET", "HEAD"}:
        return HttpResponseRedirect(
            "https://mojprop.top" + request.get_full_path()
        )
    raise Http404


def _record_funnel_event(request, event_name: str) -> None:
    """Best-effort first-party funnel measurement; never block checkout."""
    try:
        from core.commerce_funnel import record_funnel_event
        record_funnel_event(request, event_name)
    except Exception:
        return


def _funnel_hidden_fields(request) -> str:
    fields = []
    for name in ("utm_source", "utm_medium", "utm_campaign", "utm_content"):
        value = request.GET.get(name, "") or request.POST.get(name, "")
        value = str(value).strip()[:80]
        fields.append(
            f"<input type='hidden' name='{name}' value='{escape(value, quote=True)}'>"
        )
    return "".join(fields)


def _buyer_portal_link() -> str:
    """Only show private learning access when all independent owner holds pass."""
    flags = (
        "MPW_MOJPROP_BUYER_PORTAL_APPROVED",
        "MPW_MOJPROP_BUYER_TRANSACTIONAL_EMAIL_APPROVED",
        "MPW_MOJPROP_BUYER_SHARED_RATE_LIMIT_VERIFIED",
        "MPW_MOJPROP_BUYER_DELIVERY_RECOVERY_VERIFIED",
    )
    if all(getattr(settings, flag, False) is True for flag in flags):
        return ("<p><a href='/mojprop-buyer-portal/'>"
                "Access your verified private Starter30 learning account</a></p>")
    return ""


from .starter30_checkout_email import (
    CheckoutEmailUnavailable,
    consume_checkout_email_code,
    request_checkout_email_code,
)
from .starter30_live import (
    Starter30PaymentRejected,
    Starter30ReleaseClosed,
    invoice_status,
    issue_invoice,
    settle_invoice,
    verify_pre_invoice_configuration,
)
from .starter30_rate_limit import (
    Starter30RateLimitExceeded,
    Starter30RateLimitUnavailable,
    consume_email_code_issue_limits,
    consume_email_code_verify_limits,
    consume_invoice_issue_limits,
    consume_wallet_challenge_limits,
    consume_wallet_verify_limits,
)
from .starter30_wallet_proof import (
    Starter30WalletProofRejected,
    issue_payment_wallet_challenge,
    verify_payment_wallet_challenge,
)


_EMAIL_CHALLENGE_SESSION = "mojprop_starter30_checkout_challenge_v1"
_EMAIL_PROOF_SESSION = "mojprop_starter30_checkout_email_proof_v1"


def _email_forms(request) -> str:
    """Simple guest checkout: syntax-valid email only; no mailbox OTP."""
    return (
        "<p class='ok'>Guest checkout: enter a valid email and accept the terms. "
        "Email is used only for the receipt and recovery; no verification code is required.</p>"
        + _form(request)
    )


def _page(request, title: str, body: str) -> HttpResponse:
    token = escape(get_token(request))
    return HttpResponse(
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{escape(title)} | Moj Prop</title>"
        "<style>body{background:#080d13;color:#f7f3e9;font:16px/1.6 system-ui;max-width:820px;margin:40px auto;padding:0 20px}"
        "main{background:#131c27;border:1px solid #344251;border-radius:16px;padding:28px}"
        "label{display:block;margin:14px 0 6px}input:not([type=checkbox]){width:100%;padding:11px;border-radius:8px;border:1px solid #667;background:#0d141d;color:#fff;box-sizing:border-box}"
        "input[type=checkbox]{width:auto;vertical-align:middle;margin-right:8px;accent-color:#e9c57b}"
        "button{margin-top:18px;padding:12px 18px;border:0;border-radius:24px;background:#e9c57b;font-weight:800}"
        ".warn{background:#352621;padding:14px;border-left:4px solid #f7c3aa}.ok{background:#173b2c;padding:14px;border-left:4px solid #7de2a8}"
        "code{word-break:break-all}</style></head><body><main>"
        + body
        + "</main></body></html>"
    )


def _pre_invoice_information_links() -> str:
    """Buyer-safe alternative to payment; no invoice, email, or wallet required."""
    return (
        "<section aria-label='Read before paying'>"
        "<p>Before requesting an invoice, read the "
        "<a href='/moj-prop/rules/'>complete simulation rules</a> and "
        "<a href='/moj-prop/payment/'>reward and refund disclosures</a>. "
        "Not ready to pay? "
        "<a href='/moj-prop-intake/?format=html&amp;service=blueprint"
        "&amp;package=starter-30-trx'>"
        "Request the written Starter30 terms free of charge</a>. "
        "This request does not issue an invoice, collect TRX, or open an account."
        "</p></section>"
    )


def _closed(request):
    return _page(
        request,
        "Starter30 unavailable",
        "<h1>Starter30 checkout</h1><div class='warn'>Payment is not available at this moment. No transfer should be sent.</div>"
        + _pre_invoice_information_links(),
    )


def _form(request, invoice_ref: str | None = None) -> str:
    token = escape(get_token(request))
    if invoice_ref:
        return (
            "<form method='post' action='/mojprop-starter30-checkout/'>"
            f"<input type='hidden' name='csrfmiddlewaretoken' value='{token}'>"
            "<input type='hidden' name='action' value='settle'>"
            f"<input type='hidden' name='invoice_ref' value='{escape(invoice_ref)}'>"
            + _funnel_hidden_fields(request)
            + "<label for='txid'>TRON transaction ID</label>"
            "<input id='txid' name='txid' required pattern='[A-Fa-f0-9]{64}' autocomplete='off'>"
            "<button type='submit'>Verify 30 TRX payment</button></form>"
        )
    return (
        "<form method='post' action='/mojprop-starter30-checkout/'>"
        f"<input type='hidden' name='csrfmiddlewaretoken' value='{token}'>"
        "<input type='hidden' name='action' value='issue'>"
        + _funnel_hidden_fields(request)
        + "<label for='email'>Email for the isolated simulation identity</label>"
        "<input id='email' name='email' type='email' required autocomplete='email'>"
        "<label for='payer_address'>TRON sending wallet address (Base58)</label>"
        "<input id='payer_address' name='payer_address' required pattern='T[1-9A-HJ-NP-Za-km-z]{33}' autocomplete='off'>"
        "<button type='button' id='connectTronLink'>Connect TronLink</button>"
        "<p>Wallet ownership must be proven with a non-transfer signature before any TRX is sent. The address entered here must be the same wallet used to pay.</p>"
        "<label><input type='checkbox' name='terms' value='yes' required> "
        "I understand this is simulated trading: no customer capital or real broker account is involved. Every profit I earn after a successful pass is paid in full: 100% of my realized profit is transferred after verification under the published payout rules; no profit or pass result is guaranteed.</label>"
        "<p><a href='/moj-prop/rules/'>Full simulation rules</a> · "
        "<a href='/moj-prop/payment/'>Payment, reward and refund disclosures</a></p>"
        "<button type='submit'>Create 30 TRX invoice</button></form>"
        "<script>(function(){const b=document.getElementById('connectTronLink');"
        "b.addEventListener('click',async()=>{try{if(!window.tronLink)throw new Error('Open this page in the TronLink browser or install the TronLink extension.');"
        "await window.tronLink.request({method:'tron_requestAccounts'});"
        "const a=window.tronLink.tronWeb?.defaultAddress?.base58;"
        "if(!a)throw new Error('TronLink did not return an active address.');"
        "document.getElementById('payer_address').value=a;"
        "}catch(e){alert(e.message||'TronLink connection failed.');}});})();</script>"
    )


def _wallet_challenge_page(request, invoice_ref: str, challenge: dict) -> HttpResponse:
    token = json.dumps(get_token(request))
    ticket = json.dumps(challenge["ticket"])
    message = json.dumps(challenge["message"])
    invoice = json.dumps(invoice_ref)
    body = (
        "<h1>Prove sending-wallet ownership</h1>"
        "<p>Review the exact message below. Signing it does not send TRX and does not authorize a transfer.</p>"
        f"<textarea id='walletMessage' readonly rows='14' style='width:100%;box-sizing:border-box'>{escape(challenge['message'])}</textarea>"
        f"<p>Challenge expires: <code>{escape(challenge['expires_at'])}</code></p>"
        "<button type='button' id='signWallet'>Sign with TronLink</button>"
        "<p id='walletStatus' role='status'></p>"
        "<form method='post' action='/mojprop-starter30-checkout/'>"
        f"<input type='hidden' name='csrfmiddlewaretoken' value='{escape(get_token(request))}'>"
        "<input type='hidden' name='action' value='issue_wallet_challenge'>"
        f"<input type='hidden' name='invoice_ref' value='{escape(invoice_ref)}'>"
        "<button type='submit'>Request a fresh challenge</button></form>"
        "<script>(function(){"
        f"const ticket={ticket}, message={message}, invoice={invoice}, csrf={token};"
        "const status=document.getElementById('walletStatus');"
        "document.getElementById('signWallet').addEventListener('click',async()=>{"
        "try{if(!window.tronLink)throw new Error('Open this page in TronLink browser or use the TronLink extension.');"
        "status.textContent='Waiting for wallet signature…';"
        "await window.tronLink.request({method:'tron_requestAccounts'});"
        "const tw=window.tronLink.tronWeb;"
        "if(!tw?.trx?.signMessageV2)throw new Error('TronLink signMessageV2 is unavailable. Update TronLink.');"
        "const signature=await tw.trx.signMessageV2(message);"
        "const body=new URLSearchParams({action:'verify_wallet_proof',invoice_ref:invoice,ticket,message,signature,csrfmiddlewaretoken:csrf});"
        "const response=await fetch('/mojprop-starter30-checkout/',{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body});"
        "document.open();document.write(await response.text());document.close();"
        "}catch(e){status.textContent=e.message||'Wallet signature failed. Request a new challenge if it expired.';}"
        "});})();</script>"
    )
    return _page(request, "Verify sending wallet", body)


@csrf_protect
@require_http_methods(["GET", "HEAD", "POST"])
def starter30_checkout(request):
    host_redirect = _redirect_or_reject_non_mojprop_host(request)
    if host_redirect is not None:
        return host_redirect
    if request.method in {"GET", "HEAD"}:
        try:
            from .starter30_live import release_is_open
            if not release_is_open():
                return _closed(request)
            verify_pre_invoice_configuration()  # no DB write or remote RPC call
            _record_funnel_event(request, "begin_checkout")
            return _page(
                request,
                "Starter30 checkout",
                "<h1>Moj Prop Starter30</h1><p>Exact price: <strong>30 TRX</strong>. "
                "This remains a simulated challenge with a virtual 1,000 USD balance. Every profit earned after a successful pass is paid in full: 100% of the trader's realized profit is transferred after verification under the published payout rules.</p>"
                "<div class='warn'>A sending wallet address and a cryptographic TronLink signature are required. "
                "Do not send TRX until this server confirms wallet ownership and displays the payment form.</div>"
                "<p><strong>Cancellation and refund:</strong> before transaction verification, no payment is credited. "
                "A verified payment that cannot be matched because of a server failure remains in manual review; "
                "if the service cannot be delivered, refund is sent to the verified sending wallet.</p>"
                + _pre_invoice_information_links()
                + _email_forms(request)
            )
        except Exception:
            return _closed(request)
    try:
        action = request.POST.get("action")
        if action == "request_email_code":
            consume_email_code_issue_limits(
                remote_addr=request.META.get("REMOTE_ADDR", ""),
                email=request.POST.get("email", ""),
            )
            ref = request_checkout_email_code(request.POST.get("email", ""))
            request.session.pop(_EMAIL_PROOF_SESSION, None)
            request.session[_EMAIL_CHALLENGE_SESSION] = ref
            return _page(
                request, "Check your email",
                "<h1>Verify your email</h1><p>A one-time code was sent to "
                "the requested address. No invoice or receiving address was "
                "created. Enter the code below to continue.</p>"
                + _email_forms(request),
            )
        if action == "verify_email_code":
            consume_email_code_verify_limits(
                remote_addr=request.META.get("REMOTE_ADDR", "")
            )
            ref = request.session.get(_EMAIL_CHALLENGE_SESSION, "")
            if not ref:
                raise Starter30PaymentRejected("request an email code before checkout")
            proof = consume_checkout_email_code(
                ref, request.POST.get("code", ""),
            )
            request.session.pop(_EMAIL_CHALLENGE_SESSION, None)
            request.session.cycle_key()
            request.session[_EMAIL_PROOF_SESSION] = proof
            return _page(
                request, "Email verified",
                "<h1>Email verified</h1><p>Enter the same verified email "
                "and review the simulated challenge terms before requesting "
                "your 30 TRX invoice.</p>"
                + _email_forms(request),
            )
        if action == "issue":
            consume_invoice_issue_limits(
                remote_addr=request.META.get("REMOTE_ADDR", ""),
                email=request.POST.get("email", ""),
            )
            issued = issue_invoice(
                email=request.POST.get("email", ""),
                payer_address=(request.POST.get("payer_address") or "").strip(),
                terms_accepted=request.POST.get("terms") == "yes",
                email_proof="",
            )
            _record_funnel_event(request, "invoice_created")
            token = escape(get_token(request))
            invoice = escape(issued.invoice_ref)
            return _page(
                request,
                "Starter30 invoice",
                "<h1>Invoice reserved — wallet proof required</h1><div class='ok'>"
                f"<p>Exact amount: <strong>30 TRX</strong></p>"
                f"<p>Invoice: <code>{invoice}</code></p>"
                f"<p>Expires: <code>{escape(issued.expires_at.isoformat())}</code></p></div>"
                "<p><strong>Do not transfer TRX yet.</strong> First sign the server-issued "
                "non-transfer challenge with the exact sending wallet.</p>"
                "<form method='post' action='/mojprop-starter30-checkout/'>"
                f"<input type='hidden' name='csrfmiddlewaretoken' value='{token}'>"
                "<input type='hidden' name='action' value='issue_wallet_challenge'>"
                f"<input type='hidden' name='invoice_ref' value='{invoice}'>"
                "<button type='submit'>Create wallet ownership challenge</button></form>"
            )
        if action == "issue_wallet_challenge":
            invoice_ref = request.POST.get("invoice_ref", "").strip()
            consume_wallet_challenge_limits(
                remote_addr=request.META.get("REMOTE_ADDR", ""), invoice_ref=invoice_ref
            )
            challenge = issue_payment_wallet_challenge(invoice_ref)
            return _wallet_challenge_page(request, invoice_ref, challenge)
        if action == "verify_wallet_proof":
            invoice_ref = request.POST.get("invoice_ref", "").strip()
            consume_wallet_verify_limits(
                remote_addr=request.META.get("REMOTE_ADDR", ""), invoice_ref=invoice_ref
            )
            verified = verify_payment_wallet_challenge(
                invoice_ref=invoice_ref,
                ticket=request.POST.get("ticket", ""),
                message=request.POST.get("message", ""),
                signature=request.POST.get("signature", ""),
            )
            _record_funnel_event(request, "wallet_control_verified")
            return _page(
                request,
                "Wallet verified — payment may proceed",
                "<h1>Wallet ownership verified</h1><div class='ok'>"
                f"<p>Invoice: <code>{escape(verified['invoice_ref'])}</code></p>"
                f"<p>Verified wallet: <code>{escape(verified['wallet'])}</code></p>"
                "<p>Send exactly 30 TRX only from this verified wallet to this owner-approved receive address:</p>"
                f"<p><code>{escape(verified['recipient'])}</code></p>"
                f"<p>Invoice Memo (enter exactly in your wallet before sending): <code>{escape(verified['memo_token'])}</code></p>"
                f"<p>Invoice expires: <code>{escape(verified['expires_at'])}</code></p>"
                "<p>After the transfer is solidified, submit its transaction ID.</p></div>"
                + _form(request, invoice_ref)
            )
        if action == "settle":
            result = settle_invoice(
                invoice_ref=request.POST.get("invoice_ref", ""),
                txid=request.POST.get("txid", ""),
            )
            _record_funnel_event(request, "payment_confirmed")
            # A paid and activated database row is NOT proof that the buyer
            # authenticated or received their learning journal/scorecard.
            # Do not manufacture delivery_success before actual delivery.
            return _page(
                request,
                "Payment confirmed — access status",
                "<h1>Payment confirmed</h1><div class='ok'>"
                f"<p>Simulation record: <code>{escape(result['account_ref'])}</code></p>"
                f"<p>Virtual balance: <strong>USD {escape(result['simulation_balance_usd'])}</strong></p>"
                f"<p>Verified transaction: <code>{escape(result['txid'])}</code></p>"
                "</div><div class='warn'><strong>Important:</strong> payment settlement and account-record creation are confirmed. Private learning materials, journal review and scorecard delivery are separate steps and are not confirmed by this payment receipt. Use the private access link below only if it is displayed; otherwise wait for the operator's delivery confirmation. Do not send a second payment for this invoice.</div>"
                "<p>This is a simulated account only. No customer capital or real broker account was created.</p>"
                + _buyer_portal_link(),
            )
        raise Starter30PaymentRejected("unsupported checkout action")
    except Starter30RateLimitExceeded as error:
        return _page(request, "Checkout rate limit",
            f"<h1>Checkout temporarily limited</h1><div class='warn'>{escape(str(error))}</div>"
            "<p>No invoice or payment was created by this request. Wait and try again.</p>")
    except Starter30RateLimitUnavailable as error:
        return _page(request, "Checkout protection unavailable",
            f"<h1>Checkout temporarily unavailable</h1><div class='warn'>{escape(str(error))}</div>"
            "<p>No invoice was issued. Please try again later.</p>")
    except Starter30WalletProofRejected as error:
        invoice_ref = escape((request.POST.get("invoice_ref") or "").strip())
        if invoice_ref:
            token = escape(get_token(request))
            return _page(
                request,
                "Wallet proof needs a new challenge",
                "<h1>Wallet proof not accepted</h1>"
                f"<div class='warn'>{escape(str(error))}</div>"
                "<p>No TRX was credited. Request a fresh challenge and sign it with the same sending wallet.</p>"
                "<form method='post' action='/mojprop-starter30-checkout/'>"
                f"<input type='hidden' name='csrfmiddlewaretoken' value='{token}'>"
                "<input type='hidden' name='action' value='issue_wallet_challenge'>"
                f"<input type='hidden' name='invoice_ref' value='{invoice_ref}'>"
                "<button type='submit'>Request a fresh wallet challenge</button></form>",
            )
        return _closed(request)
    except (Starter30PaymentRejected, Starter30ReleaseClosed, CheckoutEmailUnavailable, LookupError, ValueError) as error:
        return _page(
            request,
            "Starter30 payment review",
            f"<h1>Payment not credited</h1><div class='warn'>{escape(str(error))}</div>"
            "<p>No simulation account was created, and no payment has been credited. "
            "If checkout email verification failed, request a new code below.</p>"
            + _pre_invoice_information_links()
            + _email_forms(request),
        )


@require_http_methods(["GET", "HEAD"])
def starter30_status(request):
    host_redirect = _redirect_or_reject_non_mojprop_host(request)
    if host_redirect is not None:
        return host_redirect
    invoice_ref = request.GET.get("invoice", "")
    try:
        result = invoice_status(invoice_ref)
    except Exception:
        raise Http404
    return _page(
        request,
        "Starter30 payment status",
        f"<h1>Payment status</h1><p>Invoice: <code>{escape(result['invoice_ref'])}</code></p>"
        f"<p>Status: <strong>{escape(result['status'])}</strong></p>"
        f"<p>Amount: <strong>{result['amount_sun'] / 1000000:g} TRX</strong></p>"
        + (f"<p>Transaction: <code>{escape(result['txid'])}</code></p>" if result["txid"] else ""),
    )