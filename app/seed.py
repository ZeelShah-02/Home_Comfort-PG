from datetime import datetime, date, timedelta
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
)


def _month_str(offset_months: int = 0) -> str:
    today = date.today().replace(day=1)
    y = today.year
    m = today.month + offset_months
    while m <= 0:
        m += 12
        y -= 1
    while m > 12:
        m -= 12
        y += 1
    return f"{y:04d}-{m:02d}"


def _due_date_for(month_str: str, due_day: int = 5) -> date:
    y, m = map(int, month_str.split("-"))
    return date(y, m, due_day)


def seed_database():
    """Idempotently populate realistic demo data for Home_Comfort Pg."""
    # 1. System Settings
    default_settings = [
        ("pg_name", "Home_Comfort Pg", "PG / Hostel Name"),
        ("pg_tagline", "Modern Paying Guest & Hostel Management", "Tagline"),
        ("pg_address", "42 Sunrise Residency Road, Koramangala, Bengaluru 560034", "Property Address"),
        ("pg_phone", "+91 98765 43210", "Contact Phone"),
        ("pg_email", "support@staynestpg.in", "Support Email"),
        ("due_day", "5", "Monthly Rent Due Day (1-28)"),
        ("late_fee", "250", "Default Late Fee (INR)"),
    ]
    for key, val, label in default_settings:
        if not SystemSetting.query.filter_by(key=key).first():
            db.session.add(SystemSetting(key=key, value=val, label=label))
    db.session.commit()

    # Skip heavy seeding if already populated
    if User.query.filter_by(email="admin@staynestpg.in").first():
        return

    # 2. Users (Admin, Managers, Students/Residents)
    admin = User(
        full_name="Zeel Shah",
        email="admin@staynestpg.in",
        phone="8780887713",
        role="admin",
    )
    admin.set_password("admin123")

    manager1 = User(
        full_name="Meera Shah",
        email="manager@staynestpg.in",
        phone="7043242078",
        role="manager",
    )
    manager1.set_password("manager123")

    manager2 = User(
        full_name="Vikram Desai",
        email="vikram.manager@staynestpg.in",
        phone="9876500003",
        role="manager",
    )
    manager2.set_password("manager123")

    db.session.add_all([admin, manager1, manager2])
    db.session.flush()

    student_specs = [
        ("Aarav Mehta", "student@staynestpg.in", "9820112233", "Ramesh Mehta", "9820100001", "IIT Bengaluru", "Aadhaar", "XXXX-XXXX-4512"),
        ("Ananya Verma", "ananya@staynestpg.in", "9820112244", "Suresh Verma", "9820100002", "Christ University", "College ID", "CU-2025-114"),
        ("Rohan Kulkarni", "rohan@staynestpg.in", "9820112255", "Prakash Kulkarni", "9820100003", "Infosys Ltd", "Aadhaar", "XXXX-XXXX-7831"),
        ("Sneha Patel", "sneha@staynestpg.in", "9820112266", "Mahesh Patel", "9820100004", "NMIMS Bengaluru", "Passport", "M7623412"),
        ("Kabir Joshi", "kabir@staynestpg.in", "9820112277", "Deepak Joshi", "9820100005", "Wipro Technologies", "Driving License", "KA01-20220045"),
        ("Ishita Rao", "ishita@staynestpg.in", "9820112288", "Mohan Rao", "9820100006", "St. Joseph's University", "Aadhaar", "XXXX-XXXX-3190"),
        ("Devansh Gupta", "devansh@staynestpg.in", "9820112299", "Anil Gupta", "9820100007", "PES University", "College ID", "PES-2026-089"),
        ("Meera Iyer", "meera@staynestpg.in", "9820112300", "Subramanian Iyer", "9820100008", "TCS Digital", "Aadhaar", "XXXX-XXXX-9012"),
    ]

    students = []
    for name, email, phone, g_name, g_phone, org, id_type, id_num in student_specs:
        u = User(full_name=name, email=email, phone=phone, role="student")
        u.set_password("student123")
        db.session.add(u)
        db.session.flush()
        db.session.add(
            ResidentProfile(
                user_id=u.id,
                guardian_name=g_name,
                guardian_phone=g_phone,
                college_or_company=org,
                emergency_address="Mumbai / Pune / Hyderabad (On file)",
                id_proof_type=id_type,
                id_proof_number=id_num,
                notes="Verified documents on onboarding.",
            )
        )
        students.append(u)

    # 3. Rooms
    room_specs = [
        ("101", "Block A", 1, "Single", 1, 12500, 25000, "AC,Wi-Fi,Attached Bath,Study Desk,Wardrobe,Balcony", "Available", "Quiet corner single room with private balcony and morning sunlight."),
        ("102", "Block A", 1, "Double", 2, 8500, 17000, "AC,Wi-Fi,Attached Bath,Study Desk,Wardrobe", "Available", "Spacious twin-sharing room close to dining hall."),
        ("103", "Block A", 1, "Double", 2, 7500, 15000, "Wi-Fi,Attached Bath,Wardrobe,Ceiling Fan,Geyser", "Available", "Well-ventilated non-AC double sharing room."),
        ("201", "Block A", 2, "Triple", 3, 6200, 12000, "Wi-Fi,Common Bath,Wardrobe,Study Desk,Geyser", "Available", "Budget-friendly triple sharing ideal for students."),
        ("202", "Block A", 2, "Single", 1, 13000, 26000, "AC,Wi-Fi,Attached Bath,Mini Fridge,Balcony", "Available", "Premium single suite on the second floor."),
        ("203", "Block B", 2, "Double", 2, 9000, 18000, "AC,Wi-Fi,Attached Bath,Study Desk,Wardrobe,Power Backup", "Available", "Modern twin suite in Block B with inverter backup."),
        ("301", "Block B", 3, "Triple", 3, 6500, 13000, "Wi-Fi,Attached Bath,Wardrobe,Geyser,Laundry Access", "Available", "Bright third-floor triple sharing room with city view."),
        ("302", "Block B", 3, "Double", 2, 8200, 16000, "AC,Wi-Fi,Attached Bath,Study Desk,Wardrobe", "Maintenance", "Temporarily undergoing AC compressor servicing."),
    ]
    rooms = {}
    for rnum, block, floor, rtype, cap, rent, dep, amen, status, desc in room_specs:
        r = Room(
            room_number=rnum,
            block=block,
            floor=floor,
            room_type=rtype,
            capacity=cap,
            monthly_rent=rent,
            security_deposit=dep,
            amenities=amen,
            status=status,
            description=desc,
        )
        db.session.add(r)
        db.session.flush()
        rooms[rnum] = r

    # 4. Allocations (6 active residents; 2 students pending/browsing)
    alloc_specs = [
        (students[0], rooms["101"], "Bed A", date.today() - timedelta(days=120)),  # Aarav in Single 101 (full)
        (students[1], rooms["102"], "Bed A", date.today() - timedelta(days=95)),   # Ananya in Double 102
        (students[2], rooms["102"], "Bed B", date.today() - timedelta(days=80)),   # Rohan in Double 102 (full)
        (students[3], rooms["103"], "Bed A", date.today() - timedelta(days=70)),   # Sneha in Double 103 (1 bed free)
        (students[4], rooms["201"], "Bed A", date.today() - timedelta(days=60)),   # Kabir in Triple 201 (2 beds free)
        (students[5], rooms["203"], "Bed A", date.today() - timedelta(days=45)),   # Ishita in Double 203 (1 bed free)
    ]
    allocs = []
    for stu, rm, bed, cin in alloc_specs:
        a = Allocation(
            student_id=stu.id,
            room_id=rm.id,
            bed_label=bed,
            monthly_rent=rm.monthly_rent,
            security_deposit=rm.security_deposit,
            check_in_date=cin,
            status="Active",
            allocated_by_id=manager1.id,
        )
        db.session.add(a)
        db.session.flush()
        rm.sync_status()
        allocs.append(a)

    # 5. Room Applications (2 pending from unallocated students + 1 historical approved)
    db.session.add_all([
        RoomApplication(
            student_id=students[6].id,
            room_id=rooms["201"].id,
            preferred_room_type="Triple",
            move_in_date=date.today() + timedelta(days=5),
            duration_months=12,
            notes="Looking for a quiet study-friendly bed for my final year.",
            status="Pending",
        ),
        RoomApplication(
            student_id=students[7].id,
            room_id=rooms["202"].id,
            preferred_room_type="Single",
            move_in_date=date.today() + timedelta(days=10),
            duration_months=6,
            notes="Working hybrid at TCS; prefer AC single room with strong Wi-Fi.",
            status="Pending",
        ),
        RoomApplication(
            student_id=students[0].id,
            room_id=rooms["101"].id,
            preferred_room_type="Single",
            move_in_date=date.today() - timedelta(days=120),
            duration_months=12,
            notes="Single room with balcony preferred.",
            status="Approved",
            reviewed_by_id=manager1.id,
            reviewed_at=datetime.utcnow() - timedelta(days=121),
            manager_remarks="Approved and allocated Room 101 Bed A.",
        ),
    ])

    # 6. Rent Payments across last 3 months + current month
    months = [_month_str(-3), _month_str(-2), _month_str(-1), _month_str(0)]
    methods = ["UPI", "Card", "Net Banking", "Cash"]
    seq = 1
    year = date.today().year
    for m_idx, m_str in enumerate(months):
        due = _due_date_for(m_str, 5)
        for a_idx, alloc in enumerate(allocs):
            rcp = f"RCP-{year}-{seq:04d}"
            seq += 1
            if m_idx < 2:
                # Older months fully paid
                status = "Paid"
                method = methods[(a_idx + m_idx) % len(methods)]
                paid_at = datetime(due.year, due.month, min(due.day + a_idx % 3, 25), 11, 15)
                tx = f"TXN-{m_str.replace('-', '')}-{1000 + seq}"
                late = 0
            elif m_idx == 2:
                # Previous month: 1 overdue, rest paid
                if a_idx == 4:
                    status = "Overdue"
                    method = None
                    paid_at = None
                    tx = None
                    late = 250
                else:
                    status = "Paid"
                    method = methods[(a_idx + 1) % len(methods)]
                    paid_at = datetime(due.year, due.month, min(due.day, 25), 15, 30)
                    tx = f"TXN-{m_str.replace('-', '')}-{1000 + seq}"
                    late = 0
            else:
                # Current month: Aarav & Ananya paid, Rohan/Sneha/Ishita pending, Kabir overdue
                if a_idx in (1, 3):
                    status = "Paid"
                    method = "UPI" if a_idx == 1 else "Card"
                    paid_at = datetime.utcnow() - timedelta(days=2)
                    tx = f"TXN-{m_str.replace('-', '')}-{1000 + seq}"
                    late = 0
                elif a_idx == 0:
                    status = "Pending"
                    method = None
                    paid_at = None
                    tx = None
                    late = 0
                elif a_idx == 4:
                    status = "Overdue"
                    method = None
                    paid_at = None
                    tx = None
                    late = 250
                else:
                    status = "Pending"
                    method = None
                    paid_at = None
                    tx = None
                    late = 0

            db.session.add(
                RentPayment(
                    receipt_number=rcp,
                    student_id=alloc.student_id,
                    allocation_id=alloc.id,
                    billing_month=m_str,
                    due_date=due,
                    amount=alloc.monthly_rent,
                    late_fee=late,
                    status=status,
                    payment_method=method,
                    transaction_ref=tx,
                    paid_at=paid_at,
                    recorded_by_id=manager1.id if method == "Cash" else None,
                    notes="Seeded monthly rent record",
                )
            )

    # 7. Maintenance Requests
    db.session.add_all([
        MaintenanceRequest(
            ticket_number="MNT-1001",
            student_id=students[0].id,
            room_id=rooms["101"].id,
            category="Wi-Fi / Internet",
            priority="Medium",
            title="Slow Wi-Fi signal near balcony desk",
            description="Connection drops frequently in the evenings between 8 PM and 10 PM.",
            status="In Progress",
            assigned_manager_id=manager1.id,
            resolution_notes="ISP technician scheduled to install a floor repeater tomorrow.",
        ),
        MaintenanceRequest(
            ticket_number="MNT-1002",
            student_id=students[1].id,
            room_id=rooms["102"].id,
            category="Plumbing",
            priority="High",
            title="Bathroom tap dripping continuously",
            description="Hot water mixer tap in the attached bath is leaking.",
            status="Open",
            assigned_manager_id=manager1.id,
        ),
        MaintenanceRequest(
            ticket_number="MNT-1003",
            student_id=students[3].id,
            room_id=rooms["103"].id,
            category="Electrical",
            priority="Low",
            title="Study lamp socket loose",
            description="The right-side wall socket near Bed A needs tightening.",
            status="Resolved",
            assigned_manager_id=manager2.id,
            resolution_notes="Electrician replaced the socket plate and tested load.",
            resolved_at=datetime.utcnow() - timedelta(days=3),
        ),
        MaintenanceRequest(
            ticket_number="MNT-1004",
            student_id=students[5].id,
            room_id=rooms["203"].id,
            category="AC / Appliance",
            priority="Urgent",
            title="AC cooling drop during afternoon",
            description="Air conditioner blows normal air even when set to 20°C.",
            status="Open",
            assigned_manager_id=manager1.id,
        ),
    ])

    # 8. Initial Audit Logs
    db.session.add_all([
        SystemLog(
            actor_id=admin.id,
            actor_email=admin.email,
            actor_role="admin",
            action="System Initialized",
            entity_type="System",
            entity_id="init",
            details="Initialized Home_Comfort Pg rooms, accounts, settings, and baseline records.",
            created_at=datetime.utcnow() - timedelta(days=125),
        ),
        SystemLog(
            actor_id=manager1.id,
            actor_email=manager1.email,
            actor_role="manager",
            action="Room Allocated",
            entity_type="Allocation",
            entity_id="1",
            details="Allocated Room 101 (Bed A) to Aarav Mehta.",
            created_at=datetime.utcnow() - timedelta(days=120),
        ),
        SystemLog(
            actor_id=students[1].id,
            actor_email=students[1].email,
            actor_role="student",
            action="Rent Paid Online",
            entity_type="RentPayment",
            entity_id="current",
            details="Ananya Verma paid monthly rent via simulated UPI checkout.",
            created_at=datetime.utcnow() - timedelta(days=2),
        ),
    ])

    db.session.commit()
