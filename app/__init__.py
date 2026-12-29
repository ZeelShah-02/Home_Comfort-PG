from datetime import datetime
from flask import Flask, render_template, redirect, url_for
from flask_login import LoginManager, current_user
from flask_wtf.csrf import CSRFProtect
from app.config import Config
from app.models import db, User, SystemSetting

csrf = CSRFProtect()
login_manager = LoginManager()


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Please sign in to continue."
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    # Register blueprints
    from app.routes.auth import auth_bp
    from app.routes.student import student_bp
    from app.routes.manager import manager_bp
    from app.routes.admin import admin_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(student_bp, url_prefix="/student")
    app.register_blueprint(manager_bp, url_prefix="/manager")
    app.register_blueprint(admin_bp, url_prefix="/admin")

    # Template helpers & globals
    @app.context_processor
    def inject_globals():
        pg_info = {
            "pg_name": "Home_Comfort Pg",
            "pg_tagline": "Modern Paying Guest & Hostel Management",
            "pg_address": "42 Sunrise Residency Road, Koramangala, Bengaluru 560034",
            "pg_phone": "+91 98765 43210",
            "pg_email": "support@staynestpg.in",
            "due_day": "5",
            "late_fee": "250",
        }
        try:
            settings = SystemSetting.query.all()
            for s in settings:
                pg_info[s.key] = s.value
        except Exception:
            pass
        return {
            "pg_info": pg_info,
            "current_year": datetime.utcnow().year,
        }

    @app.template_filter("inr")
    def format_inr(value):
        try:
            num = float(value or 0)
            return f"₹{num:,.0f}" if num == int(num) else f"₹{num:,.2f}"
        except (TypeError, ValueError):
            return "₹0"

    @app.template_filter("status_badge")
    def status_badge(status):
        mapping = {
            "Available": "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
            "Occupied": "bg-indigo-50 text-indigo-700 ring-indigo-600/20",
            "Maintenance": "bg-amber-50 text-amber-700 ring-amber-600/20",
            "Active": "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
            "Vacated": "bg-slate-100 text-slate-600 ring-slate-500/20",
            "Paid": "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
            "Pending": "bg-amber-50 text-amber-700 ring-amber-600/20",
            "Overdue": "bg-rose-50 text-rose-700 ring-rose-600/20",
            "Approved": "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
            "Rejected": "bg-rose-50 text-rose-700 ring-rose-600/20",
            "Cancelled": "bg-slate-100 text-slate-600 ring-slate-500/20",
            "Open": "bg-sky-50 text-sky-700 ring-sky-600/20",
            "In Progress": "bg-amber-50 text-amber-700 ring-amber-600/20",
            "Resolved": "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
            "Closed": "bg-slate-100 text-slate-600 ring-slate-500/20",
            "Low": "bg-slate-100 text-slate-600 ring-slate-500/20",
            "Medium": "bg-sky-50 text-sky-700 ring-sky-600/20",
            "High": "bg-amber-50 text-amber-700 ring-amber-600/20",
            "Urgent": "bg-rose-50 text-rose-700 ring-rose-600/20",
            "Sent": "bg-emerald-50 text-emerald-700 ring-emerald-600/20",
            "Simulated": "bg-indigo-50 text-indigo-700 ring-indigo-600/20",
            "Failed": "bg-rose-50 text-rose-700 ring-rose-600/20",
        }
        return mapping.get(status, "bg-slate-100 text-slate-600 ring-slate-500/20")

    # Error handlers
    @app.errorhandler(403)
    def forbidden(e):
        return render_template(
            "shared/error.html",
            code=403,
            title="Access Denied",
            message="You do not have permission to view this page with your current role.",
        ), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template(
            "shared/error.html",
            code=404,
            title="Page Not Found",
            message="The page or record you are looking for does not exist.",
        ), 404

    @app.errorhandler(500)
    def server_error(e):
        db.session.rollback()
        return render_template(
            "shared/error.html",
            code=500,
            title="Something Went Wrong",
            message="An unexpected server error occurred. Please try again shortly.",
        ), 500

    # CLI commands
    @app.cli.command("init-db")
    def init_db_command():
        """Create all database tables."""
        db.create_all()
        print("Database tables created successfully.")

    @app.cli.command("seed")
    def seed_command():
        """Create tables and populate realistic demo data."""
        from app.seed import seed_database
        db.create_all()
        seed_database()
        print("Demo data seeded successfully.")

    @app.route("/dashboard")
    def dashboard_redirect():
        if not current_user.is_authenticated:
            return redirect(url_for("auth.login"))
        if current_user.role == "admin":
            return redirect(url_for("admin.dashboard"))
        if current_user.role == "manager":
            return redirect(url_for("manager.dashboard"))
        return redirect(url_for("student.dashboard"))

    return app
