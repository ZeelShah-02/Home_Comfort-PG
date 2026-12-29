import csv
import io
from collections import defaultdict
from datetime import datetime, date
from flask import Blueprint, render_template, redirect, url_for, request, flash, abort, Response
from flask_login import login_required, current_user
from app.models import (
    db,
    User,
    ResidentProfile,
    Room,
    RoomApplication,
    Allocation,
    RentPayment,
    MaintenanceRequest,
    SystemLog,
    SystemSetting,
    NotificationLog,
)
from app.decorators import role_required, log_activity
from app.notifications import get_gateway_status, send_email, send_sms

admin_bp = Blueprint("admin", __name__)


@admin_bp.route("/dashboard")
@login_required
@role_required("admin")
def dashboard():
    rooms = Room.query.all()
    total_beds = sum(r.capacity for r in rooms)
    occupied_beds = sum(r.occupied_beds for r in rooms)
    available_beds = sum(r.available_beds for r in rooms)
    maintenance_beds = sum(r.capacity for r in rooms if r.status == "Maintenance")
    occupancy_rate = round((occupied_beds / total_beds) * 100, 1) if total_beds else 0

    managers_count = User.query.filter_by(role="manager").count()
    residents_count = User.query.filter_by(role="student").count()
    open_tickets_count = MaintenanceRequest.query.filter(
        MaintenanceRequest.status.in_(["Open", "In Progress"])
    ).count()

    payments = RentPayment.query.order_by(RentPayment.billing_month.asc()).all()
    total_collected = sum(p.total_amount for p in payments if p.status == "Paid")
    total_dues = sum(p.total_amount for p in payments if p.status in ("Pending", "Overdue"))

    # Monthly trend data for Chart.js
    monthly_collected = defaultdict(float)
    monthly_pending = defaultdict(float)
    for p in payments:
        if p.status == "Paid":
            monthly_collected[p.billing_month] += p.total_amount
        else:
            monthly_pending[p.billing_month] += p.total_amount
    months_sorted = sorted(set(list(monthly_collected.keys()) + list(monthly_pending.keys())))

    month_labels = []
    collected_series = []
    pending_series = []
    for m in months_sorted:
        try:
            month_labels.append(datetime.strptime(m, "%Y-%m").strftime("%b %Y"))
        except ValueError:
            month_labels.append(m)
        collected_series.append(round(monthly_collected[m], 2))
        pending_series.append(round(monthly_pending[m], 2))

    recent_logs = SystemLog.query.order_by(SystemLog.created_at.desc()).limit(6).all()
    return render_template(
        "admin/dashboard.html",
        active_nav="dashboard",
        total_rooms=len(rooms),
        total_beds=total_beds,
        occupied_beds=occupied_beds,
        available_beds=available_beds,
        maintenance_beds=maintenance_beds,
        occupancy_rate=occupancy_rate,
        managers_count=managers_count,
        residents_count=residents_count,
        open_tickets_count=open_tickets_count,
        total_collected=total_collected,
        total_dues=total_dues,
        month_labels=month_labels,
        collected_series=collected_series,
        pending_series=pending_series,
        recent_logs=recent_logs,
    )


# --- MANAGE PG MANAGERS & RESIDENTS ---
@admin_bp.route("/users", methods=["GET", "POST"])
@login_required
@role_required("admin")
def users():
    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        phone = (request.form.get("phone") or "").strip()
        role = (request.form.get("role") or "manager").strip()
        password = request.form.get("password") or ""

        if role not in ("manager", "student"):
            role = "manager"

        if not full_name or not email or not phone or len(password) < 6:
            flash("Name, email, phone, and a password (6+ chars) are required.", "error")
            return redirect(url_for("admin.users"))

        if User.query.filter_by(email=email).first():
            flash(f"An account with email {email} already exists.", "warning")
            return redirect(url_for("admin.users"))

        u = User(full_name=full_name, email=email, phone=phone, role=role, is_active_account=True)
        u.set_password(password)
        db.session.add(u)
        db.session.flush()
        if role == "student":
            db.session.add(ResidentProfile(user_id=u.id))

        log_activity("User Created", "User", u.id, f"Admin created {role} account: {email}")
        db.session.commit()
        flash(f"Created {role.title()} account for {full_name}.", "success")
        return redirect(url_for("admin.users"))

    role_filter = (request.args.get("role") or "").strip()
    q = (request.args.get("q") or "").strip().lower()

    query = User.query.order_by(User.role.asc(), User.full_name.asc())
    if role_filter in ("admin", "manager", "student"):
        query = query.filter_by(role=role_filter)
    user_list = query.all()
    if q:
        user_list = [u for u in user_list if q in u.full_name.lower() or q in u.email.lower() or q in u.phone.lower()]

    return render_template(
        "admin/users.html",
        active_nav="users",
        users=user_list,
        role_filter=role_filter,
        q=q,
    )


@admin_bp.route("/users/<int:user_id>/toggle-status", methods=["POST"])
@login_required
@role_required("admin")
def toggle_user_status(user_id):
    u = db.session.get(User, user_id)
    if not u:
        abort(404)
    if u.id == current_user.id:
        flash("You cannot deactivate your own admin account.", "warning")
        return redirect(url_for("admin.users"))

    u.is_active_account = not u.is_active_account
    state = "Activated" if u.is_active_account else "Deactivated"
    log_activity(f"Account {state}", "User", u.id, f"{state} account for {u.email} ({u.role})")
    db.session.commit()
    flash(f"{u.full_name}'s account has been {state.lower()}.", "success")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/reset-password", methods=["POST"])
@login_required
@role_required("admin")
def reset_password(user_id):
    u = db.session.get(User, user_id)
    if not u:
        abort(404)
    new_password = request.form.get("new_password") or ""
    if len(new_password) < 6:
        flash("New password must be at least 6 characters long.", "error")
        return redirect(url_for("admin.users"))

    u.set_password(new_password)
    log_activity("Password Reset", "User", u.id, f"Admin reset password for {u.email}")
    db.session.commit()
    flash(f"Password updated for {u.full_name}.", "success")
    return redirect(url_for("admin.users"))


# --- OCCUPANCY REPORTS ---
@admin_bp.route("/reports/occupancy")
@login_required
@role_required("admin")
def occupancy_report():
    rooms = Room.query.order_by(Room.block.asc(), Room.floor.asc(), Room.room_number.asc()).all()
    total_beds = sum(r.capacity for r in rooms)
    occupied_beds = sum(r.occupied_beds for r in rooms)
    available_beds = sum(r.available_beds for r in rooms)
    maintenance_beds = sum(r.capacity for r in rooms if r.status == "Maintenance")
    occupancy_rate = round((occupied_beds / total_beds) * 100, 1) if total_beds else 0

    by_type = defaultdict(lambda: {"rooms": 0, "capacity": 0, "occupied": 0, "available": 0})
    for r in rooms:
        d = by_type[r.room_type]
        d["rooms"] += 1
        d["capacity"] += r.capacity
        d["occupied"] += r.occupied_beds
        d["available"] += r.available_beds

    by_block = defaultdict(lambda: {"rooms": 0, "capacity": 0, "occupied": 0, "available": 0})
    for r in rooms:
        d = by_block[r.block]
        d["rooms"] += 1
        d["capacity"] += r.capacity
        d["occupied"] += r.occupied_beds
        d["available"] += r.available_beds

    return render_template(
        "admin/occupancy_report.html",
        active_nav="occupancy",
        rooms=rooms,
        total_beds=total_beds,
        occupied_beds=occupied_beds,
        available_beds=available_beds,
        maintenance_beds=maintenance_beds,
        occupancy_rate=occupancy_rate,
        by_type=dict(by_type),
        by_block=dict(by_block),
        generated_at=datetime.utcnow(),
    )


@admin_bp.route("/reports/occupancy/export")
@login_required
@role_required("admin")
def export_occupancy_csv():
    rooms = Room.query.order_by(Room.block.asc(), Room.floor.asc(), Room.room_number.asc()).all()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Room Number", "Block", "Floor", "Type", "Capacity", "Occupied Beds", "Available Beds", "Occupancy %", "Monthly Rent (INR)", "Status"])
    for r in rooms:
        writer.writerow([r.room_number, r.block, r.floor, r.room_type, r.capacity, r.occupied_beds, r.available_beds, r.occupancy_pct, float(r.monthly_rent), r.status])

    log_activity("Occupancy Report Exported", "Report", "occupancy_csv", "Downloaded CSV occupancy report")
    db.session.commit()
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=staynest_occupancy_{date.today().isoformat()}.csv"},
    )


# --- FINANCIAL REPORTS ---
@admin_bp.route("/reports/financial")
@login_required
@role_required("admin")
def financial_report():
    month_filter = (request.args.get("month") or "").strip()
    query = RentPayment.query.order_by(RentPayment.billing_month.desc(), RentPayment.id.desc())
    if month_filter:
        query = query.filter_by(billing_month=month_filter)
    payments = query.all()

    months = [
        m[0] for m in db.session.query(RentPayment.billing_month).distinct().order_by(RentPayment.billing_month.desc()).all()
    ]

    total_billed = sum(p.total_amount for p in payments)
    total_collected = sum(p.total_amount for p in payments if p.status == "Paid")
    total_pending = sum(p.total_amount for p in payments if p.status == "Pending")
    total_overdue = sum(p.total_amount for p in payments if p.status == "Overdue")
    total_late_fees = sum(float(p.late_fee or 0) for p in payments)
    collection_rate = round((total_collected / total_billed) * 100, 1) if total_billed else 0

    method_totals = defaultdict(float)
    for p in payments:
        if p.status == "Paid":
            method_totals[p.payment_method or "Other"] += p.total_amount

    monthly_agg = defaultdict(lambda: {"billed": 0.0, "collected": 0.0, "outstanding": 0.0})
    for p in payments:
        d = monthly_agg[p.billing_month]
        d["billed"] += p.total_amount
        if p.status == "Paid":
            d["collected"] += p.total_amount
        else:
            d["outstanding"] += p.total_amount

    sorted_months = sorted(monthly_agg.keys())
    return render_template(
        "admin/financial_report.html",
        active_nav="financial",
        payments=payments,
        months=months,
        month_filter=month_filter,
        total_billed=total_billed,
        total_collected=total_collected,
        total_pending=total_pending,
        total_overdue=total_overdue,
        total_late_fees=total_late_fees,
        collection_rate=collection_rate,
        method_labels=list(method_totals.keys()),
        method_values=[round(v, 2) for v in method_totals.values()],
        trend_labels=sorted_months,
        trend_collected=[round(monthly_agg[m]["collected"], 2) for m in sorted_months],
        trend_outstanding=[round(monthly_agg[m]["outstanding"], 2) for m in sorted_months],
        generated_at=datetime.utcnow(),
    )


@admin_bp.route("/reports/financial/export")
@login_required
@role_required("admin")
def export_financial_csv():
    month_filter = (request.args.get("month") or "").strip()
    query = RentPayment.query.order_by(RentPayment.billing_month.desc(), RentPayment.id.desc())
    if month_filter:
        query = query.filter_by(billing_month=month_filter)
    payments = query.all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Receipt #", "Resident", "Room", "Billing Month", "Due Date", "Base Rent", "Late Fee", "Total", "Status", "Method", "Transaction Ref", "Paid At"])
    for p in payments:
        writer.writerow([
            p.receipt_number,
            p.student.full_name,
            p.allocation.room.room_number if p.allocation and p.allocation.room else "",
            p.billing_month,
            p.due_date.isoformat(),
            float(p.amount),
            float(p.late_fee or 0),
            p.total_amount,
            p.status,
            p.payment_method or "",
            p.transaction_ref or "",
            p.paid_at.strftime("%Y-%m-%d %H:%M") if p.paid_at else "",
        ])

    log_activity("Financial Report Exported", "Report", "financial_csv", f"Downloaded CSV financial report ({month_filter or 'all'})")
    db.session.commit()
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=staynest_financial_{month_filter or 'all'}_{date.today().isoformat()}.csv"},
    )


# --- MAINTAIN SYSTEM RECORDS ---
@admin_bp.route("/records", methods=["GET", "POST"])
@login_required
@role_required("admin")
def system_records():
    if request.method == "POST":
        keys = ["pg_name", "pg_tagline", "pg_address", "pg_phone", "pg_email", "due_day", "late_fee"]
        for key in keys:
            val = (request.form.get(key) or "").strip()
            if not val:
                continue
            setting = SystemSetting.query.filter_by(key=key).first()
            if setting:
                setting.value = val
            else:
                db.session.add(SystemSetting(key=key, value=val, label=key.replace("_", " ").title()))

        log_activity("System Settings Updated", "SystemSetting", "global", "Updated PG profile and billing defaults")
        db.session.commit()
        flash("System settings saved successfully.", "success")
        return redirect(url_for("admin.system_records"))

    role_filter = (request.args.get("role") or "").strip()
    q = (request.args.get("q") or "").strip().lower()
    logs = SystemLog.query.order_by(SystemLog.created_at.desc()).limit(200).all()
    if role_filter:
        logs = [l for l in logs if l.actor_role == role_filter]
    if q:
        logs = [
            l for l in logs
            if q in (l.action or "").lower()
            or q in (l.details or "").lower()
            or q in (l.actor_email or "").lower()
        ]

    record_counts = {
        "Users": User.query.count(),
        "Rooms": Room.query.count(),
        "Applications": RoomApplication.query.count(),
        "Allocations": Allocation.query.count(),
        "Rent Payments": RentPayment.query.count(),
        "Maintenance Tickets": MaintenanceRequest.query.count(),
        "Notifications": NotificationLog.query.count(),
        "Audit Logs": SystemLog.query.count(),
    }
    settings = {s.key: s.value for s in SystemSetting.query.all()}
    return render_template(
        "admin/system_records.html",
        active_nav="records",
        logs=logs,
        record_counts=record_counts,
        settings=settings,
        role_filter=role_filter,
        q=q,
    )


# --- EMAIL & SMS CONFIRMATION NOTIFICATIONS ---
@admin_bp.route("/notifications")
@login_required
@role_required("admin", "manager")
def notifications():
    channel_filter = (request.args.get("channel") or "").strip().lower()
    status_filter = (request.args.get("status") or "").strip()

    query = NotificationLog.query.order_by(NotificationLog.created_at.desc())
    if channel_filter in ("email", "sms"):
        query = query.filter_by(channel=channel_filter)
    if status_filter in ("Sent", "Simulated", "Failed"):
        query = query.filter_by(status=status_filter)
    logs = query.limit(200).all()

    stats = {
        "total": NotificationLog.query.count(),
        "email": NotificationLog.query.filter_by(channel="email").count(),
        "sms": NotificationLog.query.filter_by(channel="sms").count(),
        "failed": NotificationLog.query.filter_by(status="Failed").count(),
    }
    return render_template(
        "admin/notifications.html",
        active_nav="notifications",
        logs=logs,
        stats=stats,
        gateway=get_gateway_status(),
        channel_filter=channel_filter,
        status_filter=status_filter,
    )


@admin_bp.route("/notifications/test", methods=["POST"])
@login_required
@role_required("admin")
def test_notification():
    email_to = (request.form.get("test_email") or current_user.email).strip()
    phone_to = (request.form.get("test_phone") or current_user.phone).strip()

    class _Target:
        id = current_user.id
        email = email_to
        phone = phone_to

    target = _Target()
    e_log = send_email(
        target,
        "test_confirmation",
        "Home_Comfort Pg — Test Email Confirmation",
        f"This is a test confirmation email sent from Home_Comfort Pg to {email_to}.",
    )
    s_log = send_sms(
        target,
        "test_confirmation",
        f"Home_Comfort Pg: Test SMS confirmation delivered to {phone_to}.",
    )
    log_activity(
        "Test Notification Sent",
        "NotificationLog",
        "test",
        f"Email={e_log.status} ({email_to}), SMS={s_log.status} ({phone_to})",
    )
    db.session.commit()
    flash(
        f"Test complete — Email: {e_log.status} ({email_to}), SMS: {s_log.status} ({phone_to}).",
        "success" if "Failed" not in (e_log.status, s_log.status) else "warning",
    )
    return redirect(url_for("admin.notifications"))
