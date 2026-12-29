from datetime import datetime, date
from flask import Blueprint, render_template, redirect, url_for, request, flash, abort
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
)
from app.decorators import role_required, log_activity, generate_receipt_number, get_setting
from app.notifications import (
    send_booking_confirmed_notification,
    send_booking_rejected_notification,
    summarize_delivery,
)

manager_bp = Blueprint("manager", __name__)


def _next_bed_label(room: Room) -> str:
    used = {a.bed_label for a in room.active_allocations}
    for letter in ("A", "B", "C", "D", "E", "F"):
        label = f"Bed {letter}"
        if label not in used:
            return label
    return f"Bed {len(used) + 1}"


def _ensure_month_bill(allocation: Allocation, billing_month: str = None):
    if not billing_month:
        billing_month = date.today().strftime("%Y-%m")
    existing = RentPayment.query.filter_by(
        allocation_id=allocation.id, billing_month=billing_month
    ).first()
    if existing:
        return None
    try:
        due_day = max(1, min(28, int(get_setting("due_day", "5"))))
    except ValueError:
        due_day = 5
    y, m = map(int, billing_month.split("-"))
    due = date(y, m, due_day)
    status = "Overdue" if due < date.today() else "Pending"
    payment = RentPayment(
        receipt_number=generate_receipt_number(),
        student_id=allocation.student_id,
        allocation_id=allocation.id,
        billing_month=billing_month,
        due_date=due,
        amount=allocation.monthly_rent,
        late_fee=0,
        status=status,
        recorded_by_id=current_user.id,
    )
    db.session.add(payment)
    db.session.flush()
    return payment


@manager_bp.route("/dashboard")
@login_required
@role_required("manager", "admin")
def dashboard():
    rooms = Room.query.all()
    total_beds = sum(r.capacity for r in rooms)
    occupied_beds = sum(r.occupied_beds for r in rooms)
    available_beds = sum(r.available_beds for r in rooms)
    occupancy_rate = round((occupied_beds / total_beds) * 100, 1) if total_beds else 0

    pending_apps = (
        RoomApplication.query.filter_by(status="Pending")
        .order_by(RoomApplication.created_at.desc())
        .all()
    )
    current_month = date.today().strftime("%Y-%m")
    month_payments = RentPayment.query.filter_by(billing_month=current_month).all()
    collected_month = sum(p.total_amount for p in month_payments if p.status == "Paid")
    pending_all = RentPayment.query.filter(RentPayment.status.in_(["Pending", "Overdue"])).all()
    dues_total = sum(p.total_amount for p in pending_all)

    open_tickets = (
        MaintenanceRequest.query.filter(MaintenanceRequest.status.in_(["Open", "In Progress"]))
        .order_by(MaintenanceRequest.created_at.desc())
        .all()
    )
    return render_template(
        "manager/dashboard.html",
        active_nav="dashboard",
        total_rooms=len(rooms),
        total_beds=total_beds,
        occupied_beds=occupied_beds,
        available_beds=available_beds,
        occupancy_rate=occupancy_rate,
        pending_apps=pending_apps[:5],
        pending_apps_count=len(pending_apps),
        collected_month=collected_month,
        dues_total=dues_total,
        dues_count=len(pending_all),
        open_tickets=open_tickets[:5],
        open_tickets_count=len(open_tickets),
        current_month=current_month,
    )


# --- ROOM AVAILABILITY MANAGEMENT ---
@manager_bp.route("/rooms", methods=["GET", "POST"])
@login_required
@role_required("manager", "admin")
def rooms():
    if request.method == "POST":
        room_number = (request.form.get("room_number") or "").strip().upper()
        block = (request.form.get("block") or "Block A").strip()
        room_type = (request.form.get("room_type") or "Double").strip()
        amenities = (request.form.get("amenities") or "Wi-Fi,Attached Bath,Wardrobe").strip()
        description = (request.form.get("description") or "").strip()
        status = (request.form.get("status") or "Available").strip()

        try:
            floor = int(request.form.get("floor") or 1)
            capacity = max(1, min(10, int(request.form.get("capacity") or 2)))
            monthly_rent = float(request.form.get("monthly_rent") or 0)
            security_deposit = float(request.form.get("security_deposit") or 0)
        except ValueError:
            flash("Floor, capacity, rent, and deposit must be valid numbers.", "error")
            return redirect(url_for("manager.rooms"))

        if not room_number or monthly_rent <= 0:
            flash("Room number and a positive monthly rent are required.", "error")
            return redirect(url_for("manager.rooms"))

        if Room.query.filter_by(room_number=room_number).first():
            flash(f"Room {room_number} already exists.", "warning")
            return redirect(url_for("manager.rooms"))

        rm = Room(
            room_number=room_number,
            block=block,
            floor=floor,
            room_type=room_type,
            capacity=capacity,
            monthly_rent=monthly_rent,
            security_deposit=security_deposit,
            amenities=amenities,
            status=status if status in ("Available", "Maintenance") else "Available",
            description=description or None,
        )
        db.session.add(rm)
        db.session.flush()
        log_activity("Room Created", "Room", rm.room_number, f"{rm.room_type} ({rm.capacity} beds) at ₹{monthly_rent:,.0f}/mo")
        db.session.commit()
        flash(f"Room {room_number} added successfully!", "success")
        return redirect(url_for("manager.rooms"))

    status_filter = (request.args.get("status") or "").strip()
    type_filter = (request.args.get("room_type") or "").strip()
    query = Room.query.order_by(Room.room_number.asc())
    if status_filter:
        query = query.filter_by(status=status_filter)
    if type_filter:
        query = query.filter_by(room_type=type_filter)
    room_list = query.all()
    return render_template(
        "manager/rooms.html",
        active_nav="rooms",
        rooms=room_list,
        status_filter=status_filter,
        type_filter=type_filter,
    )


@manager_bp.route("/rooms/<int:room_id>/edit", methods=["POST"])
@login_required
@role_required("manager", "admin")
def edit_room(room_id):
    rm = db.session.get(Room, room_id)
    if not rm:
        abort(404)

    try:
        new_cap = max(1, min(10, int(request.form.get("capacity") or rm.capacity)))
        new_rent = float(request.form.get("monthly_rent") or rm.monthly_rent)
        new_dep = float(request.form.get("security_deposit") or rm.security_deposit)
        new_floor = int(request.form.get("floor") or rm.floor)
    except ValueError:
        flash("Invalid numeric values provided.", "error")
        return redirect(url_for("manager.rooms"))

    if new_cap < rm.occupied_beds:
        flash(f"Cannot reduce capacity below current active occupants ({rm.occupied_beds}).", "error")
        return redirect(url_for("manager.rooms"))

    rm.block = (request.form.get("block") or rm.block).strip()
    rm.floor = new_floor
    rm.room_type = (request.form.get("room_type") or rm.room_type).strip()
    rm.capacity = new_cap
    rm.monthly_rent = new_rent
    rm.security_deposit = new_dep
    rm.amenities = (request.form.get("amenities") or rm.amenities).strip()
    rm.description = (request.form.get("description") or "").strip() or None

    requested_status = (request.form.get("status") or rm.status).strip()
    if requested_status == "Maintenance":
        rm.status = "Maintenance"
    else:
        rm.status = "Available"
        rm.sync_status()

    log_activity("Room Updated", "Room", rm.room_number, f"Updated status={rm.status}, rent=₹{new_rent:,.0f}, cap={new_cap}")
    db.session.commit()
    flash(f"Room {rm.room_number} updated.", "success")
    return redirect(url_for("manager.rooms"))


@manager_bp.route("/rooms/<int:room_id>/delete", methods=["POST"])
@login_required
@role_required("manager", "admin")
def delete_room(room_id):
    rm = db.session.get(Room, room_id)
    if not rm:
        abort(404)
    if rm.occupied_beds > 0:
        flash(f"Cannot delete Room {rm.room_number} while residents are actively allocated.", "error")
        return redirect(url_for("manager.rooms"))
    if rm.allocations.count() > 0:
        flash(f"Room {rm.room_number} has historical allocation records. Set it to Maintenance instead.", "warning")
        return redirect(url_for("manager.rooms"))

    rnum = rm.room_number
    db.session.delete(rm)
    log_activity("Room Deleted", "Room", rnum, f"Deleted empty room {rnum}")
    db.session.commit()
    flash(f"Room {rnum} removed.", "info")
    return redirect(url_for("manager.rooms"))


# --- APPLICATIONS & ROOM ALLOCATIONS ---
@manager_bp.route("/applications")
@login_required
@role_required("manager", "admin")
def applications():
    status_filter = (request.args.get("status") or "").strip()
    query = RoomApplication.query.order_by(RoomApplication.created_at.desc())
    if status_filter:
        query = query.filter_by(status=status_filter)
    app_list = query.all()
    available_rooms = [r for r in Room.query.order_by(Room.room_number.asc()).all() if r.available_beds > 0]
    return render_template(
        "manager/applications.html",
        active_nav="applications",
        applications=app_list,
        available_rooms=available_rooms,
        status_filter=status_filter,
    )


@manager_bp.route("/applications/<int:app_id>/approve", methods=["POST"])
@login_required
@role_required("manager", "admin")
def approve_application(app_id):
    application = db.session.get(RoomApplication, app_id)
    if not application:
        abort(404)
    if application.status != "Pending":
        flash("This application has already been processed.", "warning")
        return redirect(url_for("manager.applications"))

    if application.student.active_allocation:
        flash(f"{application.student.full_name} already has an active room allocation.", "warning")
        return redirect(url_for("manager.applications"))

    room_id_raw = request.form.get("room_id")
    if not room_id_raw:
        flash("Please select an available room to allocate.", "error")
        return redirect(url_for("manager.applications"))

    room = db.session.get(Room, int(room_id_raw))
    if not room or room.available_beds <= 0:
        flash("Selected room has no available beds.", "error")
        return redirect(url_for("manager.applications"))

    bed_label = (request.form.get("bed_label") or "").strip() or _next_bed_label(room)
    remarks = (request.form.get("manager_remarks") or "").strip()
    generate_bill = bool(request.form.get("generate_bill"))

    alloc = Allocation(
        student_id=application.student_id,
        room_id=room.id,
        bed_label=bed_label,
        monthly_rent=room.monthly_rent,
        security_deposit=room.security_deposit,
        check_in_date=application.move_in_date or date.today(),
        status="Active",
        allocated_by_id=current_user.id,
    )
    db.session.add(alloc)
    db.session.flush()
    room.sync_status()

    application.status = "Approved"
    application.room_id = room.id
    application.reviewed_by_id = current_user.id
    application.reviewed_at = datetime.utcnow()
    application.manager_remarks = remarks or f"Allocated Room {room.room_number} ({bed_label})."

    if generate_bill:
        _ensure_month_bill(alloc)

    delivery = send_booking_confirmed_notification(alloc, application=application)
    log_activity(
        "Application Approved & Room Allocated",
        "Allocation",
        alloc.id,
        f"{application.student.full_name} → Room {room.room_number} ({bed_label}); confirmation email={delivery['email'].status}, sms={delivery['sms'].status}",
    )
    db.session.commit()
    flash(
        f"Approved and allocated Room {room.room_number} ({bed_label}) to {application.student.full_name}. "
        + summarize_delivery(delivery, application.student),
        "success",
    )
    return redirect(url_for("manager.applications"))


@manager_bp.route("/applications/<int:app_id>/reject", methods=["POST"])
@login_required
@role_required("manager", "admin")
def reject_application(app_id):
    application = db.session.get(RoomApplication, app_id)
    if not application:
        abort(404)
    if application.status != "Pending":
        flash("Only pending applications can be rejected.", "warning")
        return redirect(url_for("manager.applications"))

    remarks = (request.form.get("manager_remarks") or "No matching beds available at this time.").strip()
    application.status = "Rejected"
    application.reviewed_by_id = current_user.id
    application.reviewed_at = datetime.utcnow()
    application.manager_remarks = remarks

    delivery = send_booking_rejected_notification(application)
    log_activity(
        "Room Application Rejected",
        "RoomApplication",
        application.id,
        f"Rejected {application.student.full_name}: {remarks}; update email={delivery['email'].status}, sms={delivery['sms'].status}",
    )
    db.session.commit()
    flash(
        f"Application from {application.student.full_name} marked as rejected. "
        + summarize_delivery(delivery, application.student),
        "info",
    )
    return redirect(url_for("manager.applications"))


@manager_bp.route("/allocations", methods=["GET", "POST"])
@login_required
@role_required("manager", "admin")
def allocations():
    if request.method == "POST":
        student_id_raw = request.form.get("student_id")
        room_id_raw = request.form.get("room_id")
        bed_label = (request.form.get("bed_label") or "").strip()
        check_in_raw = request.form.get("check_in_date") or ""
        generate_bill = bool(request.form.get("generate_bill"))

        if not student_id_raw or not room_id_raw:
            flash("Please select both a student and an available room.", "error")
            return redirect(url_for("manager.allocations"))

        student = db.session.get(User, int(student_id_raw))
        room = db.session.get(Room, int(room_id_raw))
        if not student or student.role != "student":
            flash("Selected student account not found.", "error")
            return redirect(url_for("manager.allocations"))
        if student.active_allocation:
            flash(f"{student.full_name} is already allocated to Room {student.active_allocation.room.room_number}.", "warning")
            return redirect(url_for("manager.allocations"))
        if not room or room.available_beds <= 0:
            flash("Selected room has no available beds.", "error")
            return redirect(url_for("manager.allocations"))

        try:
            check_in_date = datetime.strptime(check_in_raw, "%Y-%m-%d").date() if check_in_raw else date.today()
        except ValueError:
            check_in_date = date.today()

        bed = bed_label or _next_bed_label(room)
        alloc = Allocation(
            student_id=student.id,
            room_id=room.id,
            bed_label=bed,
            monthly_rent=room.monthly_rent,
            security_deposit=room.security_deposit,
            check_in_date=check_in_date,
            status="Active",
            allocated_by_id=current_user.id,
        )
        db.session.add(alloc)
        db.session.flush()
        room.sync_status()

        # Auto-approve any pending application from this student
        for pending in RoomApplication.query.filter_by(student_id=student.id, status="Pending").all():
            pending.status = "Approved"
            pending.room_id = room.id
            pending.reviewed_by_id = current_user.id
            pending.reviewed_at = datetime.utcnow()
            pending.manager_remarks = f"Directly allocated Room {room.room_number} ({bed})."

        if generate_bill:
            _ensure_month_bill(alloc)

        delivery = send_booking_confirmed_notification(alloc)
        log_activity(
            "Room Allocated",
            "Allocation",
            alloc.id,
            f"{student.full_name} → Room {room.room_number} ({bed}); confirmation email={delivery['email'].status}, sms={delivery['sms'].status}",
        )
        db.session.commit()
        flash(
            f"Allocated Room {room.room_number} ({bed}) to {student.full_name}. "
            + summarize_delivery(delivery, student),
            "success",
        )
        return redirect(url_for("manager.allocations"))

    all_allocs = Allocation.query.order_by(Allocation.status.asc(), Allocation.created_at.desc()).all()
    unallocated_students = [
        s for s in User.query.filter_by(role="student", is_active_account=True).order_by(User.full_name.asc()).all()
        if not s.active_allocation
    ]
    available_rooms = [r for r in Room.query.order_by(Room.room_number.asc()).all() if r.available_beds > 0]
    return render_template(
        "manager/allocations.html",
        active_nav="allocations",
        allocations=all_allocs,
        unallocated_students=unallocated_students,
        available_rooms=available_rooms,
        today_str=date.today().isoformat(),
    )


@manager_bp.route("/allocations/<int:alloc_id>/vacate", methods=["POST"])
@login_required
@role_required("manager", "admin")
def vacate_allocation(alloc_id):
    alloc = db.session.get(Allocation, alloc_id)
    if not alloc:
        abort(404)
    if alloc.status != "Active":
        flash("Allocation is already marked as vacated.", "info")
        return redirect(url_for("manager.allocations"))

    alloc.status = "Vacated"
    alloc.check_out_date = date.today()
    db.session.flush()
    alloc.room.sync_status()

    log_activity(
        "Resident Vacated",
        "Allocation",
        alloc.id,
        f"{alloc.student.full_name} vacated Room {alloc.room.room_number} ({alloc.bed_label})",
    )
    db.session.commit()
    flash(f"{alloc.student.full_name} has checked out from Room {alloc.room.room_number}. Bed is now available.", "success")
    return redirect(url_for("manager.allocations"))


# --- RENT COLLECTION TRACKING ---
@manager_bp.route("/rent")
@login_required
@role_required("manager", "admin")
def rent_collection():
    month_filter = (request.args.get("month") or "").strip()
    status_filter = (request.args.get("status") or "").strip()

    query = RentPayment.query.order_by(RentPayment.billing_month.desc(), RentPayment.id.desc())
    if month_filter:
        query = query.filter_by(billing_month=month_filter)
    if status_filter:
        query = query.filter_by(status=status_filter)
    payments = query.all()

    months = [
        m[0] for m in db.session.query(RentPayment.billing_month).distinct().order_by(RentPayment.billing_month.desc()).all()
    ]
    current_month = date.today().strftime("%Y-%m")
    if current_month not in months:
        months.insert(0, current_month)

    total_billed = sum(p.total_amount for p in payments)
    total_paid = sum(p.total_amount for p in payments if p.status == "Paid")
    total_pending = sum(p.total_amount for p in payments if p.status == "Pending")
    total_overdue = sum(p.total_amount for p in payments if p.status == "Overdue")
    return render_template(
        "manager/rent.html",
        active_nav="rent",
        payments=payments,
        months=months,
        month_filter=month_filter,
        status_filter=status_filter,
        current_month=current_month,
        total_billed=total_billed,
        total_paid=total_paid,
        total_pending=total_pending,
        total_overdue=total_overdue,
    )


@manager_bp.route("/rent/generate", methods=["POST"])
@login_required
@role_required("manager", "admin")
def generate_monthly_rent():
    billing_month = (request.form.get("billing_month") or date.today().strftime("%Y-%m")).strip()
    active_allocs = Allocation.query.filter_by(status="Active").all()
    created_count = 0
    for alloc in active_allocs:
        if _ensure_month_bill(alloc, billing_month):
            created_count += 1

    log_activity(
        "Monthly Rent Generated",
        "RentPayment",
        billing_month,
        f"Generated {created_count} bill(s) for {billing_month}",
    )
    db.session.commit()
    if created_count:
        flash(f"Generated {created_count} rent bill(s) for {billing_month}.", "success")
    else:
        flash(f"All active residents already have rent bills for {billing_month}.", "info")
    return redirect(url_for("manager.rent_collection", month=billing_month))


@manager_bp.route("/rent/<int:payment_id>/mark-paid", methods=["POST"])
@login_required
@role_required("manager", "admin")
def mark_rent_paid(payment_id):
    payment = db.session.get(RentPayment, payment_id)
    if not payment:
        abort(404)
    if payment.status == "Paid":
        flash("Payment is already marked as Paid.", "info")
        return redirect(url_for("manager.rent_collection"))

    method = (request.form.get("payment_method") or "Cash").strip()
    ref = (request.form.get("transaction_ref") or f"MGR-{payment.id}-{date.today().strftime('%Y%m%d')}").strip()
    notes = (request.form.get("notes") or "Recorded by PG manager.").strip()

    payment.status = "Paid"
    payment.payment_method = method
    payment.transaction_ref = ref
    payment.paid_at = datetime.utcnow()
    payment.recorded_by_id = current_user.id
    payment.notes = notes

    log_activity(
        "Rent Recorded as Paid",
        "RentPayment",
        payment.receipt_number,
        f"Recorded ₹{payment.total_amount:,.2f} for {payment.student.full_name} ({method})",
    )
    db.session.commit()
    flash(f"Marked {payment.receipt_number} as Paid ({method}).", "success")
    return redirect(url_for("manager.rent_collection"))


@manager_bp.route("/rent/<int:payment_id>/mark-overdue", methods=["POST"])
@login_required
@role_required("manager", "admin")
def mark_rent_overdue(payment_id):
    payment = db.session.get(RentPayment, payment_id)
    if not payment:
        abort(404)
    if payment.status == "Paid":
        flash("Cannot mark a paid bill as overdue.", "warning")
        return redirect(url_for("manager.rent_collection"))

    try:
        default_late = float(get_setting("late_fee", "250"))
    except ValueError:
        default_late = 250.0
    payment.status = "Overdue"
    if float(payment.late_fee or 0) == 0:
        payment.late_fee = default_late

    log_activity(
        "Rent Marked Overdue",
        "RentPayment",
        payment.receipt_number,
        f"Applied late fee ₹{float(payment.late_fee):,.2f} for {payment.student.full_name}",
    )
    db.session.commit()
    flash(f"Marked {payment.receipt_number} as Overdue with late fee ₹{float(payment.late_fee):,.0f}.", "warning")
    return redirect(url_for("manager.rent_collection"))


# --- RESIDENT RECORDS MANAGEMENT ---
@manager_bp.route("/residents")
@login_required
@role_required("manager", "admin")
def residents():
    q = (request.args.get("q") or "").strip().lower()
    users = User.query.filter_by(role="student").order_by(User.full_name.asc()).all()
    if q:
        users = [
            u for u in users
            if q in u.full_name.lower()
            or q in u.email.lower()
            or q in u.phone.lower()
            or (u.active_allocation and q in u.active_allocation.room.room_number.lower())
        ]
    return render_template("manager/residents.html", active_nav="residents", residents=users, q=q)


@manager_bp.route("/residents/<int:user_id>/update", methods=["POST"])
@login_required
@role_required("manager", "admin")
def update_resident(user_id):
    resident = db.session.get(User, user_id)
    if not resident or resident.role != "student":
        abort(404)
    prof = resident.profile
    if not prof:
        prof = ResidentProfile(user_id=resident.id)
        db.session.add(prof)

    resident.full_name = (request.form.get("full_name") or resident.full_name).strip()
    resident.phone = (request.form.get("phone") or resident.phone).strip()
    prof.guardian_name = (request.form.get("guardian_name") or "").strip() or None
    prof.guardian_phone = (request.form.get("guardian_phone") or "").strip() or None
    prof.college_or_company = (request.form.get("college_or_company") or "").strip() or None
    prof.id_proof_type = (request.form.get("id_proof_type") or "").strip() or None
    prof.id_proof_number = (request.form.get("id_proof_number") or "").strip() or None
    prof.notes = (request.form.get("notes") or "").strip() or None

    log_activity("Resident Record Updated", "User", resident.id, f"Updated record for {resident.full_name}")
    db.session.commit()
    flash(f"Updated resident record for {resident.full_name}.", "success")
    return redirect(url_for("manager.residents"))


# --- MAINTENANCE REQUEST TRACKING ---
@manager_bp.route("/maintenance")
@login_required
@role_required("manager", "admin")
def maintenance():
    status_filter = (request.args.get("status") or "").strip()
    priority_filter = (request.args.get("priority") or "").strip()

    query = MaintenanceRequest.query.order_by(MaintenanceRequest.created_at.desc())
    if status_filter:
        query = query.filter_by(status=status_filter)
    if priority_filter:
        query = query.filter_by(priority=priority_filter)
    tickets = query.all()

    counts = {
        "Open": MaintenanceRequest.query.filter_by(status="Open").count(),
        "In Progress": MaintenanceRequest.query.filter_by(status="In Progress").count(),
        "Resolved": MaintenanceRequest.query.filter_by(status="Resolved").count(),
        "Closed": MaintenanceRequest.query.filter_by(status="Closed").count(),
    }
    return render_template(
        "manager/maintenance.html",
        active_nav="maintenance",
        tickets=tickets,
        counts=counts,
        status_filter=status_filter,
        priority_filter=priority_filter,
    )


@manager_bp.route("/maintenance/<int:ticket_id>/update", methods=["POST"])
@login_required
@role_required("manager", "admin")
def update_maintenance(ticket_id):
    ticket = db.session.get(MaintenanceRequest, ticket_id)
    if not ticket:
        abort(404)

    new_status = (request.form.get("status") or ticket.status).strip()
    resolution_notes = (request.form.get("resolution_notes") or "").strip()

    if new_status not in ("Open", "In Progress", "Resolved", "Closed"):
        new_status = ticket.status

    ticket.status = new_status
    ticket.assigned_manager_id = current_user.id
    ticket.resolution_notes = resolution_notes or ticket.resolution_notes
    ticket.updated_at = datetime.utcnow()
    if new_status in ("Resolved", "Closed") and not ticket.resolved_at:
        ticket.resolved_at = datetime.utcnow()

    log_activity(
        "Maintenance Ticket Updated",
        "MaintenanceRequest",
        ticket.ticket_number,
        f"Status → {new_status} ({ticket.title})",
    )
    db.session.commit()
    flash(f"Ticket {ticket.ticket_number} updated to {new_status}.", "success")
    return redirect(url_for("manager.maintenance"))
