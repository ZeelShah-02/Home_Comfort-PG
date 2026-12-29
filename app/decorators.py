from functools import wraps
from flask import abort, redirect, url_for, flash
from flask_login import current_user
from app.models import db, SystemLog


def role_required(*roles):
    """Restrict access to authenticated users holding one of the given roles."""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated:
                flash("Please log in to access this page.", "warning")
                return redirect(url_for("auth.login"))
            if not current_user.is_active_account:
                flash("Your account has been deactivated. Please contact the administrator.", "error")
                return redirect(url_for("auth.login"))
            if current_user.role not in roles:
                abort(403)
            return f(*args, **kwargs)
        return decorated_function
    return decorator


def log_activity(action: str, entity_type: str = None, entity_id=None, details: str = None, actor=None):
    """Append an audit trail entry to SystemLog."""
    user = actor if actor is not None else (current_user if current_user.is_authenticated else None)
    entry = SystemLog(
        actor_id=user.id if user else None,
        actor_email=user.email if user else "system",
        actor_role=user.role if user else "system",
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        details=details,
    )
    db.session.add(entry)


def get_setting(key: str, default: str = "") -> str:
    from app.models import SystemSetting
    row = SystemSetting.query.filter_by(key=key).first()
    return row.value if row else default


def generate_receipt_number() -> str:
    from datetime import datetime
    from app.models import RentPayment
    year = datetime.utcnow().year
    prefix = f"RCP-{year}-"
    last = (
        RentPayment.query.filter(RentPayment.receipt_number.like(f"{prefix}%"))
        .order_by(RentPayment.id.desc())
        .first()
    )
    if last and last.receipt_number.startswith(prefix):
        try:
            seq = int(last.receipt_number.replace(prefix, "")) + 1
        except ValueError:
            seq = RentPayment.query.count() + 1
    else:
        seq = 1
    return f"{prefix}{seq:04d}"


def generate_ticket_number() -> str:
    from app.models import MaintenanceRequest
    last = MaintenanceRequest.query.order_by(MaintenanceRequest.id.desc()).first()
    seq = (last.id + 1001) if last else 1001
    while MaintenanceRequest.query.filter_by(ticket_number=f"MNT-{seq}").first():
        seq += 1
    return f"MNT-{seq}"
