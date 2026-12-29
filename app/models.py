from datetime import datetime, date
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False, index=True)
    phone = db.Column(db.String(20), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="student", index=True)  # student, manager, admin
    is_active_account = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    profile = db.relationship(
        "ResidentProfile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    applications = db.relationship(
        "RoomApplication",
        foreign_keys="RoomApplication.student_id",
        back_populates="student",
        cascade="all, delete-orphan",
    )
    allocations = db.relationship(
        "Allocation",
        foreign_keys="Allocation.student_id",
        back_populates="student",
        cascade="all, delete-orphan",
    )
    payments = db.relationship(
        "RentPayment",
        foreign_keys="RentPayment.student_id",
        back_populates="student",
        cascade="all, delete-orphan",
    )
    maintenance_requests = db.relationship(
        "MaintenanceRequest",
        foreign_keys="MaintenanceRequest.student_id",
        back_populates="student",
        cascade="all, delete-orphan",
    )

    @property
    def is_active(self):
        return self.is_active_account

    @property
    def role_label(self):
        labels = {
            "student": "Student / Resident",
            "manager": "PG Manager",
            "admin": "Administrator",
        }
        return labels.get(self.role, self.role.title())

    @property
    def initials(self):
        parts = [p for p in self.full_name.strip().split() if p]
        if not parts:
            return "U"
        if len(parts) == 1:
            return parts[0][0].upper()
        return (parts[0][0] + parts[-1][0]).upper()

    @property
    def active_allocation(self):
        for alloc in self.allocations:
            if alloc.status == "Active":
                return alloc
        return None

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<User {self.email} ({self.role})>"


class ResidentProfile(db.Model):
    __tablename__ = "resident_profiles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    guardian_name = db.Column(db.String(120), nullable=True)
    guardian_phone = db.Column(db.String(20), nullable=True)
    college_or_company = db.Column(db.String(160), nullable=True)
    emergency_address = db.Column(db.Text, nullable=True)
    id_proof_type = db.Column(db.String(50), nullable=True)  # Aadhaar, Passport, Driving License, College ID
    id_proof_number = db.Column(db.String(80), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = db.relationship("User", back_populates="profile")


class Room(db.Model):
    __tablename__ = "rooms"

    id = db.Column(db.Integer, primary_key=True)
    room_number = db.Column(db.String(20), unique=True, nullable=False, index=True)
    block = db.Column(db.String(20), nullable=False, default="Block A")
    floor = db.Column(db.Integer, nullable=False, default=1)
    room_type = db.Column(db.String(30), nullable=False, default="Double")  # Single, Double, Triple, Dorm
    capacity = db.Column(db.Integer, nullable=False, default=2)
    monthly_rent = db.Column(db.Numeric(10, 2), nullable=False)
    security_deposit = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    amenities = db.Column(db.String(300), nullable=False, default="Wi-Fi,Attached Bath,Wardrobe")
    status = db.Column(db.String(20), nullable=False, default="Available")  # Available, Occupied, Maintenance
    description = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    allocations = db.relationship("Allocation", back_populates="room", lazy="dynamic")
    applications = db.relationship("RoomApplication", back_populates="room", lazy="dynamic")
    maintenance_requests = db.relationship("MaintenanceRequest", back_populates="room", lazy="dynamic")

    @property
    def active_allocations(self):
        return self.allocations.filter_by(status="Active").all()

    @property
    def occupied_beds(self) -> int:
        return self.allocations.filter_by(status="Active").count()

    @property
    def available_beds(self) -> int:
        if self.status == "Maintenance":
            return 0
        return max(self.capacity - self.occupied_beds, 0)

    @property
    def occupancy_pct(self) -> int:
        if not self.capacity:
            return 0
        return min(int(round((self.occupied_beds / self.capacity) * 100)), 100)

    @property
    def amenities_list(self):
        if not self.amenities:
            return []
        return [item.strip() for item in self.amenities.split(",") if item.strip()]

    def sync_status(self):
        if self.status == "Maintenance":
            return
        if self.occupied_beds >= self.capacity:
            self.status = "Occupied"
        else:
            self.status = "Available"

    def __repr__(self):
        return f"<Room {self.room_number} ({self.room_type})>"


class RoomApplication(db.Model):
    __tablename__ = "room_applications"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id", ondelete="SET NULL"), nullable=True)
    preferred_room_type = db.Column(db.String(30), nullable=False, default="Double")
    move_in_date = db.Column(db.Date, nullable=False, default=date.today)
    duration_months = db.Column(db.Integer, nullable=False, default=6)
    notes = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="Pending", index=True)  # Pending, Approved, Rejected, Cancelled
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at = db.Column(db.DateTime, nullable=True)
    manager_remarks = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    student = db.relationship("User", foreign_keys=[student_id], back_populates="applications")
    room = db.relationship("Room", back_populates="applications")
    reviewed_by = db.relationship("User", foreign_keys=[reviewed_by_id])


class Allocation(db.Model):
    __tablename__ = "allocations"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id", ondelete="RESTRICT"), nullable=False, index=True)
    bed_label = db.Column(db.String(30), nullable=False, default="Bed A")
    monthly_rent = db.Column(db.Numeric(10, 2), nullable=False)
    security_deposit = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    check_in_date = db.Column(db.Date, nullable=False, default=date.today)
    check_out_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="Active", index=True)  # Active, Vacated
    allocated_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    student = db.relationship("User", foreign_keys=[student_id], back_populates="allocations")
    room = db.relationship("Room", back_populates="allocations")
    allocated_by = db.relationship("User", foreign_keys=[allocated_by_id])
    payments = db.relationship("RentPayment", back_populates="allocation", cascade="all, delete-orphan")


class RentPayment(db.Model):
    __tablename__ = "rent_payments"
    __table_args__ = (
        db.UniqueConstraint("allocation_id", "billing_month", name="uq_allocation_billing_month"),
    )

    id = db.Column(db.Integer, primary_key=True)
    receipt_number = db.Column(db.String(40), unique=True, nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    allocation_id = db.Column(db.Integer, db.ForeignKey("allocations.id", ondelete="CASCADE"), nullable=False, index=True)
    billing_month = db.Column(db.String(7), nullable=False, index=True)  # YYYY-MM
    due_date = db.Column(db.Date, nullable=False)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    late_fee = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    status = db.Column(db.String(20), nullable=False, default="Pending", index=True)  # Pending, Paid, Overdue
    payment_method = db.Column(db.String(30), nullable=True)  # UPI, Card, Net Banking, Cash
    transaction_ref = db.Column(db.String(80), nullable=True)
    paid_at = db.Column(db.DateTime, nullable=True)
    recorded_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    student = db.relationship("User", foreign_keys=[student_id], back_populates="payments")
    allocation = db.relationship("Allocation", back_populates="payments")
    recorded_by = db.relationship("User", foreign_keys=[recorded_by_id])

    @property
    def total_amount(self):
        return float(self.amount or 0) + float(self.late_fee or 0)

    @property
    def billing_month_label(self):
        try:
            dt = datetime.strptime(self.billing_month, "%Y-%m")
            return dt.strftime("%B %Y")
        except ValueError:
            return self.billing_month

    @property
    def is_past_due(self):
        return self.status != "Paid" and self.due_date < date.today()


class MaintenanceRequest(db.Model):
    __tablename__ = "maintenance_requests"

    id = db.Column(db.Integer, primary_key=True)
    ticket_number = db.Column(db.String(30), unique=True, nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    room_id = db.Column(db.Integer, db.ForeignKey("rooms.id", ondelete="SET NULL"), nullable=True)
    category = db.Column(db.String(40), nullable=False, default="Other")
    priority = db.Column(db.String(20), nullable=False, default="Medium")  # Low, Medium, High, Urgent
    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="Open", index=True)  # Open, In Progress, Resolved, Closed
    assigned_manager_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolution_notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    resolved_at = db.Column(db.DateTime, nullable=True)

    student = db.relationship("User", foreign_keys=[student_id], back_populates="maintenance_requests")
    room = db.relationship("Room", back_populates="maintenance_requests")
    assigned_manager = db.relationship("User", foreign_keys=[assigned_manager_id])


class SystemLog(db.Model):
    __tablename__ = "system_logs"

    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_email = db.Column(db.String(150), nullable=False, default="system")
    actor_role = db.Column(db.String(20), nullable=False, default="system")
    action = db.Column(db.String(80), nullable=False, index=True)
    entity_type = db.Column(db.String(50), nullable=True)
    entity_id = db.Column(db.String(50), nullable=True)
    details = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)

    actor = db.relationship("User", foreign_keys=[actor_id])


class SystemSetting(db.Model):
    __tablename__ = "system_settings"

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(80), unique=True, nullable=False, index=True)
    value = db.Column(db.Text, nullable=False, default="")
    label = db.Column(db.String(120), nullable=False, default="")
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class NotificationLog(db.Model):
    __tablename__ = "notification_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    channel = db.Column(db.String(10), nullable=False, index=True)  # email, sms
    recipient = db.Column(db.String(150), nullable=False)
    event_type = db.Column(db.String(60), nullable=False, index=True)  # booking_submitted, booking_confirmed, booking_rejected
    subject = db.Column(db.String(200), nullable=True)
    message_text = db.Column(db.Text, nullable=False)
    message_html = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="Simulated", index=True)  # Sent, Simulated, Failed
    provider_ref = db.Column(db.String(120), nullable=True)
    error_message = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)

    user = db.relationship("User", foreign_keys=[user_id])

