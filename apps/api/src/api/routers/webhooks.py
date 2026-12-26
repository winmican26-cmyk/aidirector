"""Stripe webhook receiver."""

from __future__ import annotations
import logging
import stripe
from stripe import SignatureVerificationError as _StripeSignatureVerificationError
from fastapi import APIRouter, HTTPException, Request, status
from api.config import get_settings
log = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])

@router.post("/stripe", status_code=status.HTTP_200_OK)
async def stripe_webhook(request: Request) -> dict[str, str]:
    """Verify Stripe-Signature header then handle subscription/invoice events."""
    settings = get_settings()
    webhook_secret = settings.stripe_webhook_secret
    if not webhook_secret:
        log.error("stripe_webhook: STRIPE_WEBHOOK_SECRET not set — rejecting")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Webhook secret not configured")

    payload = await request.body()
    sig_header = request.headers.get("stripe-signature", "")

    try:
        event = stripe.Webhook.construct_event(payload, sig_header, webhook_secret)
    except _StripeSignatureVerificationError as exc:
        log.warning("stripe_webhook: signature verification failed — %s", exc)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid Stripe signature")
    except Exception as exc:
        log.warning("stripe_webhook: payload parse error — %s", exc)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid payload")

    event_type: str = event["type"]
    data = event["data"]["object"]
    log.info("stripe_webhook: received %s", event_type)

    if event_type == "invoice.payment_succeeded":
        _handle_payment_succeeded(data)
    elif event_type == "invoice.payment_failed":
        _handle_payment_failed(data)
    elif event_type == "customer.subscription.deleted":
        _handle_subscription_deleted(data)
    elif event_type == "customer.subscription.updated":
        _handle_subscription_updated(data)

    return {"received": "true"}


def _handle_payment_succeeded(invoice: dict) -> None:
    customer_id = invoice.get("customer", "")
    amount = invoice.get("amount_paid", 0)
    log.info("stripe_webhook: payment succeeded customer=%s amount=%s", customer_id, amount)


def _handle_payment_failed(invoice: dict) -> None:
    customer_id = invoice.get("customer", "")
    log.warning("stripe_webhook: payment FAILED customer=%s", customer_id)


def _handle_subscription_deleted(sub: dict) -> None:
    """Downgrade tenant to Starter on subscription deletion."""
    customer_id = sub.get("customer", "")
    log.warning(
        "stripe_webhook: subscription deleted customer=%s — downgrading tenant", customer_id
    )
    _update_tenant_plan(customer_id, "starter")


def _handle_subscription_updated(sub: dict) -> None:
    """Sync tenant plan with the Stripe subscription's price ID."""
    customer_id = sub.get("customer", "")
    status = sub.get("status", "")
    if status != "active":
        return  # only sync active subscriptions

    items = sub.get("items", {}).get("data", [])
    if not items:
        return

    price_id = items[0].get("price", {}).get("id", "")
    plan = _price_to_plan(price_id)
    log.info("stripe_webhook: subscription updated customer=%s plan=%s", customer_id, plan)
    _update_tenant_plan(customer_id, plan)


def _price_to_plan(price_id: str) -> str:
    from api.config import get_settings

    s = get_settings()
    if s.stripe_price_pro and price_id == s.stripe_price_pro:
        return "pro"
    if s.stripe_price_studio and price_id == s.stripe_price_studio:
        return "studio"
    return "starter"


def _update_tenant_plan(customer_id: str, plan: str) -> None:
    """Persist a plan change to the Tenant row, identified by stripe_customer_id."""
    try:
        from sqlalchemy import select
        from api.db import get_db
        from api.models.tenancy import Tenant

        db_gen = get_db()
        db = next(db_gen)
        try:
            tenant = db.execute(
                select(Tenant).where(Tenant.stripe_customer_id == customer_id)
            ).scalar_one_or_none()
            if tenant is None:
                log.warning("stripe_webhook: no tenant found for customer %s", customer_id)
                return
            tenant.plan = plan
            db.commit()
            log.info("stripe_webhook: tenant %s plan updated to %s", tenant.id, plan)
        except Exception:
            db.rollback()
            raise
        finally:
            try:
                next(db_gen)
            except StopIteration:
                pass
    except Exception as exc:
        log.error(
            "stripe_webhook: failed to update tenant plan for customer %s: %s", customer_id, exc
        )
