import uuid
from datetime import datetime, date
from flask import Blueprint, render_template, redirect, url_for, request, flash, abort
from flask_login import login_required, current_user
from app.models import (
    db,
    Room,
    RoomApplication,
    Allocation,
    RentPayment,
    MaintenanceRequest,
    ResidentProfile,
    User,
    NotificationLog,
)
from app.decorators import role_required, log_activity
from app.notifications import send_booking_submitted_confirmation, summarize_delivery

student_bp = Blueprint("student", __name__)


@student_bp.route("/dashboard")
@login_required
@role_required("student")
def dashboard():
    alloc = current_user.active_allocation
    payments = (
        RentPayment.query.filter_by(student_id=current_user.id)
        .order_by(RentPayment.billing_month.desc(), RentPayment.id.desc())
        .all()
    )
    due_payments = [p for p in payments if p.status in ("Pending", "Overdue")]
    paid_total = sum(p.total_amount for p in payments if p.status == "Paid")
    due_total = sum(p.total_amount for p in due_payments)
    next_due = sorted(due_payments, key=lambda x: x.due_date)[0] if due_payments else None

    open_tickets = MaintenanceRequest.query.filter(
        MaintenanceRequest.student_id == current_user.id,
        MaintenanceRequest.status.in_(["Open", "In Progress"]),
    ).count()

    recent_applications = (
        RoomApplication.query.filter_by(student_id=current_user.id)
        .order_by(RoomApplication.created_at.desc())
        .limit(3)
        .all()
    )
    recent_tickets = (
        MaintenanceRequest.query.filter_by(student_id=current_user.id)
        .order_by(MaintenanceRequest.created_at.desc())
        .limit(4)
        .all()
    )
    return render_template(
        "student/dashboard.html",
        active_nav="dashboard",
        alloc=alloc,
        paid_total=paid_total,
        due_total=due_total,
        due_count=len(due_payments),
        next_due=next_due,
        open_tickets=open_tickets,
        recent_payments=payments[:5],
        recent_applications=recent_applications,
        recent_tickets=recent_tickets,
    )


@student_bp.route("/apply", methods=["GET", "POST"])
@login_required
@role_required("student")
def apply_room():
    active_alloc = current_user.active_allocation

    if request.method == "POST":
        if active_alloc:
            flash("You already have an active room allocation. Contact the PG manager to request a room transfer.", "warning")
            return redirect(url_for("student.room_details"))

        existing_pending = RoomApplication.query.filter_by(
            student_id=current_user.id, status="Pending"
        ).first()
        if existing_pending:
            flash("You already have a pending room application. Cancel it first to submit a new request.", "warning")
            return redirect(url_for("student.apply_room"))

        room_id_raw = request.form.get("room_id") or ""
        preferred_room_type = (request.form.get("preferred_room_type") or "Double").strip()
        move_in_raw = request.form.get("move_in_date") or ""
        duration_raw = request.form.get("duration_months") or "6"
        notes = (request.form.get("notes") or "").strip()

        room = None
        if room_id_raw:
            try:
                room = db.session.get(Room, int(room_id_raw))
            except ValueError:
                room = None
            if room and room.available_beds <= 0:
                flash(f"Room {room.room_number} is currently unavailable. Please choose another room.", "error")
                return redirect(url_for("student.apply_room"))
            if room:
                preferred_room_type = room.room_type

        try:
            move_in_date = datetime.strptime(move_in_raw, "%Y-%m-%d").date() if move_in_raw else date.today()
        except ValueError:
            move_in_date = date.today()

        try:
            duration_months = max(1, min(36, int(duration_raw)))
        except ValueError:
            duration_months = 6

        application = RoomApplication(
            student_id=current_user.id,
            room_id=room.id if room else None,
            preferred_room_type=preferred_room_type,
            move_in_date=move_in_date,
            duration_months=duration_months,
            notes=notes or None,
            status="Pending",
        )
        db.session.add(application)
        db.session.flush()
        delivery = send_booking_submitted_confirmation(application)
        log_activity(
            "Room Application Submitted",
            "RoomApplication",
            application.id,
            f"Applied for {f'Room {room.room_number}' if room else preferred_room_type} ({duration_months} mo); confirmation sent (email={delivery['email'].status}, sms={delivery['sms'].status})",
        )
        db.session.commit()
        flash(
            f"Room booking request {delivery['ref']} submitted! "
            + summarize_delivery(delivery, current_user),
            "success",
        )
        return redirect(url_for("student.apply_room"))

    room_type_filter = (request.args.get("room_type") or "").strip()
    max_rent_raw = (request.args.get("max_rent") or "").strip()

    query = Room.query.order_by(Room.room_number.asc())
    if room_type_filter:
        query = query.filter_by(room_type=room_type_filter)
    rooms = query.all()
    if max_rent_raw:
        try:
            max_rent = float(max_rent_raw)
            rooms = [r for r in rooms if float(r.monthly_rent) <= max_rent]
        except ValueError:
            pass

    applications = (
        RoomApplication.query.filter_by(student_id=current_user.id)
        .order_by(RoomApplication.created_at.desc())
        .all()
    )
    has_pending = any(a.status == "Pending" for a in applications)
    return render_template(
        "student/apply.html",
        active_nav="apply",
        rooms=rooms,
        applications=applications,
        active_alloc=active_alloc,
        has_pending=has_pending,
        room_type_filter=room_type_filter,
        max_rent_filter=max_rent_raw,
        today_str=date.today().isoformat(),
    )


@student_bp.route("/applications/<int:app_id>/cancel", methods=["POST"])
@login_required
@role_required("student")
def cancel_application(app_id):
    application = db.session.get(RoomApplication, app_id)
    if not application or application.student_id != current_user.id:
        abort(404)
    if application.status != "Pending":
        flash("Only pending applications can be cancelled.", "warning")
        return redirect(url_for("student.apply_room"))

    application.status = "Cancelled"
    log_activity("Room Application Cancelled", "RoomApplication", application.id, "Cancelled by student")
    db.session.commit()
    flash("Room application cancelled.", "info")
    return redirect(url_for("student.apply_room"))


@student_bp.route("/room")
@login_required
@role_required("student")
def room_details():
    alloc = current_user.active_allocation
    roommates = []
    past_allocations = (
        Allocation.query.filter_by(student_id=current_user.id, status="Vacated")
        .order_by(Allocation.check_out_date.desc())
        .all()
    )
    if alloc:
        roommates = (
            Allocation.query.filter(
                Allocation.room_id == alloc.room_id,
                Allocation.status == "Active",
                Allocation.student_id != current_user.id,
            )
            .all()
        )
    managers = User.query.filter_by(role="manager", is_active_account=True).all()
    return render_template(
        "student/room.html",
        active_nav="room",
        alloc=alloc,
        roommates=roommates,
        past_allocations=past_allocations,
        managers=managers,
    )


@student_bp.route("/payments")
@login_required
@role_required("student")
def payments():
    status_filter = (request.args.get("status") or "").strip()
    query = RentPayment.query.filter_by(student_id=current_user.id).order_by(
        RentPayment.billing_month.desc(), RentPayment.id.desc()
    )
    all_payments = query.all()
    filtered = [p for p in all_payments if p.status == status_filter] if status_filter else all_payments

    paid_total = sum(p.total_amount for p in all_payments if p.status == "Paid")
    pending_total = sum(p.total_amount for p in all_payments if p.status == "Pending")
    overdue_total = sum(p.total_amount for p in all_payments if p.status == "Overdue")
    return render_template(
        "student/payments.html",
        active_nav="payments",
        payments=filtered,
        status_filter=status_filter,
        paid_total=paid_total,
        pending_total=pending_total,
        overdue_total=overdue_total,
    )


@student_bp.route("/payments/<int:payment_id>/pay", methods=["GET", "POST"])
@login_required
@role_required("student")
def checkout_payment(payment_id):
    payment = db.session.get(RentPayment, payment_id)
    if not payment or payment.student_id != current_user.id:
        abort(404)
    if payment.status == "Paid":
        flash("This rent bill has already been paid.", "info")
        return redirect(url_for("student.view_receipt", payment_id=payment.id))

    if request.method == "POST":
        method = (request.form.get("payment_method") or "UPI").strip()
        if method not in ("UPI", "Card", "Net Banking"):
            method = "UPI"

        # Simulated validation
        if method == "UPI":
            upi_id = (request.form.get("upi_id") or "").strip()
            if not upi_id or "@" not in upi_id:
                flash("Please enter a valid UPI ID (e.g., name@upi).", "error")
                return render_template("student/checkout.html", active_nav="payments", payment=payment)
        elif method == "Card":
            card_number = (request.form.get("card_number") or "").replace(" ", "")
            card_name = (request.form.get("card_name") or "").strip()
            card_expiry = (request.form.get("card_expiry") or "").strip()
            card_cvv = (request.form.get("card_cvv") or "").strip()
            if len(card_number) < 12 or not card_name or not card_expiry or len(card_cvv) < 3:
                flash("Please fill in all simulated card details properly.", "error")
                return render_template("student/checkout.html", active_nav="payments", payment=payment)
        elif method == "Net Banking":
            bank_name = (request.form.get("bank_name") or "").strip()
            if not bank_name:
                flash("Please select a bank to simulate Net Banking checkout.", "error")
                return render_template("student/checkout.html", active_nav="payments", payment=payment)

        tx_ref = f"SIM-{payment.billing_month.replace('-', '')}-{uuid.uuid4().hex[:8].upper()}"
        payment.status = "Paid"
        payment.payment_method = method
        payment.transaction_ref = tx_ref
        payment.paid_at = datetime.utcnow()
        payment.notes = f"Paid online via simulated {method} checkout."

        log_activity(
            "Rent Paid Online",
            "RentPayment",
            payment.receipt_number,
            f"{current_user.full_name} paid ₹{payment.total_amount:,.2f} for {payment.billing_month} via {method} ({tx_ref})",
        )
        db.session.commit()
        flash(f"Payment successful! Transaction Ref: {tx_ref}", "success")
        return redirect(url_for("student.view_receipt", payment_id=payment.id))

    return render_template("student/checkout.html", active_nav="payments", payment=payment)


@student_bp.route("/receipt/<int:payment_id>")
@login_required
@role_required("student", "manager", "admin")
def view_receipt(payment_id):
    payment = db.session.get(RentPayment, payment_id)
    if not payment:
        abort(404)
    if current_user.role == "student" and payment.student_id != current_user.id:
        abort(403)
    return render_template("shared/receipt.html", payment=payment)


@student_bp.route("/maintenance", methods=["GET", "POST"])
@login_required
@role_required("student")
def maintenance():
    alloc = current_user.active_allocation
    if request.method == "POST":
        from app.decorators import generate_ticket_number

        category = (request.form.get("category") or "Other").strip()
        priority = (request.form.get("priority") or "Medium").strip()
        title = (request.form.get("title") or "").strip()
        description = (request.form.get("description") or "").strip()

        if not title or not description:
            flash("Please provide both a title and description for your request.", "error")
            return redirect(url_for("student.maintenance"))

        if priority not in ("Low", "Medium", "High", "Urgent"):
            priority = "Medium"

        ticket = MaintenanceRequest(
            ticket_number=generate_ticket_number(),
            student_id=current_user.id,
            room_id=alloc.room_id if alloc else None,
            category=category,
            priority=priority,
            title=title,
            description=description,
            status="Open",
        )
        db.session.add(ticket)
        db.session.flush()
        log_activity(
            "Maintenance Ticket Created",
            "MaintenanceRequest",
            ticket.ticket_number,
            f"{category} ({priority}): {title}",
        )
        db.session.commit()
        flash(f"Maintenance request {ticket.ticket_number} submitted successfully!", "success")
        return redirect(url_for("student.maintenance"))

    tickets = (
        MaintenanceRequest.query.filter_by(student_id=current_user.id)
        .order_by(MaintenanceRequest.created_at.desc())
        .all()
    )
    return render_template(
        "student/maintenance.html",
        active_nav="maintenance",
        tickets=tickets,
        alloc=alloc,
    )


@student_bp.route("/profile", methods=["GET", "POST"])
@login_required
@role_required("student")
def profile():
    prof = current_user.profile
    if not prof:
        prof = ResidentProfile(user_id=current_user.id)
        db.session.add(prof)
        db.session.commit()

    if request.method == "POST":
        current_user.full_name = (request.form.get("full_name") or current_user.full_name).strip()
        current_user.phone = (request.form.get("phone") or current_user.phone).strip()
        prof.guardian_name = (request.form.get("guardian_name") or "").strip() or None
        prof.guardian_phone = (request.form.get("guardian_phone") or "").strip() or None
        prof.college_or_company = (request.form.get("college_or_company") or "").strip() or None
        prof.emergency_address = (request.form.get("emergency_address") or "").strip() or None
        prof.id_proof_type = (request.form.get("id_proof_type") or "").strip() or None
        prof.id_proof_number = (request.form.get("id_proof_number") or "").strip() or None

        log_activity("Profile Updated", "User", current_user.id, "Resident updated personal details")
        db.session.commit()
        flash("Your profile has been updated.", "success")
        return redirect(url_for("student.profile"))

    return render_template("student/profile.html", active_nav="profile", profile=prof)


@student_bp.route("/notifications")
@login_required
@role_required("student")
def notifications():
    logs = (
        NotificationLog.query.filter_by(user_id=current_user.id)
        .order_by(NotificationLog.created_at.desc())
        .all()
    )
    return render_template(
        "student/notifications.html",
        active_nav="notifications",
        logs=logs,
    )
