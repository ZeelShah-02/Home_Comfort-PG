from flask import Blueprint, render_template, redirect, url_for, request, flash
from flask_login import login_user, logout_user, login_required, current_user
from app.models import db, User, ResidentProfile, Room
from app.decorators import log_activity

auth_bp = Blueprint("auth", __name__)


def _redirect_by_role(user):
    if user.role == "admin":
        return redirect(url_for("admin.dashboard"))
    if user.role == "manager":
        return redirect(url_for("manager.dashboard"))
    return redirect(url_for("student.dashboard"))


@auth_bp.route("/")
def index():
    if current_user.is_authenticated:
        return _redirect_by_role(current_user)
    rooms = Room.query.order_by(Room.room_number.asc()).all()
    available_rooms = [r for r in rooms if r.available_beds > 0][:6]
    total_beds = sum(r.capacity for r in rooms)
    available_beds = sum(r.available_beds for r in rooms)
    min_rent = min((float(r.monthly_rent) for r in rooms), default=0)
    return render_template(
        "auth/landing.html",
        available_rooms=available_rooms,
        total_rooms=len(rooms),
        total_beds=total_beds,
        available_beds=available_beds,
        min_rent=min_rent,
    )


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return _redirect_by_role(current_user)

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        remember = bool(request.form.get("remember"))

        if not email or not password:
            flash("Please enter both email and password.", "error")
            return redirect(url_for("auth.login", email=email))

        user = User.query.filter_by(email=email).first()
        if not user or not user.check_password(password):
            flash("Invalid email or password. Please sign in again or use Forgot Password.", "error")
            return redirect(url_for("auth.login", email=email))

        if not user.is_active_account:
            flash("Your account is currently deactivated. Contact the administrator.", "error")
            return redirect(url_for("auth.login", email=email))

        login_user(user, remember=remember)
        log_activity("User Logged In", "User", user.id, f"{user.email} signed in", actor=user)
        db.session.commit()

        flash(f"Welcome back, {user.full_name}!", "success")
        next_page = request.args.get("next")
        if next_page and next_page.startswith("/") and not next_page.startswith("//"):
            return redirect(next_page)
        return _redirect_by_role(user)

    return render_template("auth/login.html", email=(request.args.get("email") or "").strip())


def _digits_only(value: str) -> str:
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else digits


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if current_user.is_authenticated:
        return _redirect_by_role(current_user)

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        phone = (request.form.get("phone") or "").strip()
        new_password = request.form.get("new_password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if not email or not phone or not new_password or not confirm_password:
            flash("All fields are required to reset your password.", "error")
            return render_template("auth/forgot_password.html", email=email, phone=phone)

        if len(new_password) < 6:
            flash("New password must be at least 6 characters long.", "error")
            return render_template("auth/forgot_password.html", email=email, phone=phone)

        if new_password != confirm_password:
            flash("New passwords do not match.", "error")
            return render_template("auth/forgot_password.html", email=email, phone=phone)

        user = User.query.filter_by(email=email).first()
        if not user or _digits_only(user.phone) != _digits_only(phone):
            flash("No matching account found for that email and phone number.", "error")
            return render_template("auth/forgot_password.html", email=email, phone=phone)

        user.set_password(new_password)
        log_activity(
            "Password Reset (Self-Service)",
            "User",
            user.id,
            f"Password reset via email + phone verification for {user.email}",
            actor=user,
        )
        db.session.commit()
        flash("Your password has been updated! Please sign in with your new password.", "success")
        return redirect(url_for("auth.login", email=user.email))

    return render_template("auth/forgot_password.html", email=(request.args.get("email") or "").strip())


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return _redirect_by_role(current_user)

    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        phone = (request.form.get("phone") or "").strip()
        college_or_company = (request.form.get("college_or_company") or "").strip()
        guardian_name = (request.form.get("guardian_name") or "").strip()
        guardian_phone = (request.form.get("guardian_phone") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        form_data = {
            "full_name": full_name,
            "email": email,
            "phone": phone,
            "college_or_company": college_or_company,
            "guardian_name": guardian_name,
            "guardian_phone": guardian_phone,
        }

        if not full_name or not email or not phone or not password:
            flash("Full name, email, phone, and password are required.", "error")
            return render_template("auth/register.html", form=form_data)

        if len(password) < 6:
            flash("Password must be at least 6 characters long.", "error")
            return render_template("auth/register.html", form=form_data)

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("auth/register.html", form=form_data)

        if User.query.filter_by(email=email).first():
            flash("An account with this email already exists. Please log in.", "warning")
            return render_template("auth/register.html", form=form_data)

        user = User(
            full_name=full_name,
            email=email,
            phone=phone,
            role="student",
            is_active_account=True,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.flush()

        profile = ResidentProfile(
            user_id=user.id,
            college_or_company=college_or_company or None,
            guardian_name=guardian_name or None,
            guardian_phone=guardian_phone or None,
        )
        db.session.add(profile)
        log_activity("Resident Registered", "User", user.id, f"New student account: {user.email}", actor=user)
        db.session.commit()

        login_user(user)
        flash("Account created successfully! You can now apply for a room.", "success")
        return redirect(url_for("student.dashboard"))

    return render_template("auth/register.html", form={})


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    log_activity("User Logged Out", "User", current_user.id, f"{current_user.email} signed out")
    db.session.commit()
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/find-pg")
def find_pg():
    query = (request.args.get("q") or "").strip()
    pg_type = (request.args.get("type") or "PG accommodation").strip()
    return render_template(
        "shared/find_pg.html",
        active_nav="find_pg",
        initial_query=query,
        initial_type=pg_type,
    )
