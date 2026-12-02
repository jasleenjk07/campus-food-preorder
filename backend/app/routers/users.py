from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.auth.deps import get_current_user #JWT verification logic
from app.schemas import UserPublic, VendorPublic
from app import models

router = APIRouter(tags=["Users"])

@router.get("/me")
def get_current_user_details(current_user = Depends(get_current_user)):

    if current_user.role == "VENDOR":
        return VendorPublic.from_orm(current_user)

    return UserPublic.from_orm(current_user)


@router.delete(
    "/me",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    responses={
        401: {"description": "Missing, invalid, or expired bearer token"},
        409: {"description": "Account has an active order that must finish first"},
    },
    summary="Delete the authenticated account",
    description=(
        "Permanently removes the authenticated account and its profile, cart, "
        "notifications, and preferences. Historical orders are retained for "
        "business records with the account association anonymized. Vendor menu "
        "items and historical order details are retained without vendor ownership. "
        "Deletion is blocked while any associated order is PLACED, PAID, or PREPARING. "
        "Deleting the user row also makes all of that user's JWTs unusable."
    ),
)
def delete_my_account(
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Delete personal data while retaining anonymized order records."""
    active_order = db.query(models.Order.id).filter(
        (models.Order.user_id == current_user.id)
        | (models.Order.vendor_id == current_user.id),
        models.Order.status.in_(("PLACED", "PAID", "PREPARING")),
    ).first()
    if active_order:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Account deletion is blocked while you have an active order. Try again after it is completed or cancelled.",
        )

    try:
        db.query(models.CartItem).filter(
            models.CartItem.user_id == current_user.id
        ).delete(synchronize_session=False)
        db.query(models.Notification).filter(
            models.Notification.user_id == current_user.id
        ).delete(synchronize_session=False)
        db.query(models.NotificationPreference).filter(
            models.NotificationPreference.user_id == current_user.id
        ).delete(synchronize_session=False)

        # Orders are retained for required business records, but no longer identify
        # this account. Snapshot item and payment details remain available.
        db.query(models.Order).filter(
            models.Order.user_id == current_user.id
        ).update({models.Order.user_id: None}, synchronize_session=False)
        db.query(models.Order).filter(
            models.Order.vendor_id == current_user.id
        ).update({models.Order.vendor_id: None}, synchronize_session=False)

        # Keep the menu and order item snapshots, but detach them from the vendor.
        db.query(models.FoodItem).filter(
            models.FoodItem.vendor_id == current_user.id
        ).update({models.FoodItem.vendor_id: None}, synchronize_session=False)

        db.delete(current_user)
        db.commit()
    except Exception:
        db.rollback()
        raise

    return Response(status_code=status.HTTP_204_NO_CONTENT)
