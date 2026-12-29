# Home_Comfort Pg — PG Accommodation Management System

A full-stack **PG Accommodation Management System** built with **Flask**, **PostgreSQL**, **SQLAlchemy**, **Tailwind CSS**, **Chart.js**, and **Jinja2**.

It implements all three role-based panels from the specification with CSRF protection, password hashing, audit logging, simulated online rent checkout with printable receipts, maintenance tracking, and CSV/printable reports.

---

## Features by Panel

### 1. Student / Resident Panel (`/student/...`)
- **Register / Login** with secure password hashing (`werkzeug.security`)
- **Apply for Room** — browse available rooms with filters (type, max rent), apply, and cancel pending requests
- **View Room Details** — assigned room, bed label, monthly rent, security deposit, amenities, roommates, and manager contact info
- **Pay Monthly Rent** — simulated online checkout supporting **UPI**, **Card**, and **Net Banking** with instant transaction reference
- **View Payment History** — full ledger plus print-ready HTML/PDF receipts (`RCP-YYYY-XXXX`)
- **Submit Maintenance Request** — create tickets with category & priority and track manager updates

### 2. PG Manager Panel (`/manager/...`)
- **Login** with role-based access control
- **Manage Room Availability** — add, edit, delete empty rooms, toggle Maintenance mode, live bed occupancy bars
- **Allocate Rooms** — review pending applications (approve & allocate bed + auto-bill, or reject with remarks), direct room allocation, and resident check-out/vacate
- **Track Rent Collection** — one-click idempotent monthly bill generation, offline/cash payment recording, overdue marking with late fees
- **Manage Resident Records** — searchable resident directory with guardian info, college/company, ID proof, and manager notes
- **Maintenance Request Tracking** — filter tickets by status/priority, update status (`Open` → `In Progress` → `Resolved` → `Closed`), and post resolution notes

### 3. Admin Panel (`/admin/...`)
- **Executive Dashboard** — KPIs and interactive Chart.js visualizations
- **Manage PG Managers and Residents** — create new manager/resident accounts, activate/deactivate accounts, reset passwords
- **Monitor Occupancy Reports** — breakdown by room type, block, and unit roster, with **CSV Export** and **Print** support
- **Generate Financial Reports** — monthly filterable ledger, payment channel chart, collection rate, **CSV Export** and **Print** support
- **Maintain System Records** — PG property/billing settings, live database record counts, and full filterable audit trail (`SystemLog`)

---

## Setup Instructions (Windows + PostgreSQL)

### 1. Create the PostgreSQL Database
Open **pgAdmin** or **psql** and run `setup_db.sql`:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -f setup_db.sql
```

Or run `CREATE DATABASE pg_accommodation;` directly inside pgAdmin Query Tool.

### 2. Configure Environment Variables
Copy `.env.example` to `.env` and update your PostgreSQL password if it is different from `postgres`:

```powershell
Copy-Item .env.example .env
```

```env
SECRET_KEY=your-secret-key
FLASK_DEBUG=true
DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/pg_accommodation
```

### 3. Install Dependencies (already installed if `.venv` is present)
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 4. Initialize Tables & Seed Demo Data
```powershell
.\.venv\Scripts\flask.exe --app run.py seed
```

### 5. Run the Server
```powershell
.\.venv\Scripts\python.exe run.py
```

Open **http://127.0.0.1:5000** in your browser.

---

## Demo Login Credentials (Seeded)

| Role | Email | Password |
|------|-------|----------|
| **Admin** | `admin@staynestpg.in` | `admin123` |
| **PG Manager** | `manager@staynestpg.in` | `manager123` |
| **Student / Resident** | `student@staynestpg.in` | `student123` |

*(Additional seeded students include `ananya@staynestpg.in`, `rohan@staynestpg.in`, `sneha@staynestpg.in`, `kabir@staynestpg.in`, `ishita@staynestpg.in`, `devansh@staynestpg.in`, `meera@staynestpg.in` — all with password `student123`.)*

---

## Project Structure

```
Pg_accomodation/
├── app/
│   ├── __init__.py          # App factory, CSRF, Flask-Login, CLI commands
│   ├── config.py            # Environment & PostgreSQL configuration
│   ├── models.py            # SQLAlchemy ORM schema (8 models)
│   ├── decorators.py        # RBAC @role_required, audit log & ID generators
│   ├── seed.py              # Idempotent demo data seeder
│   ├── routes/
│   │   ├── auth.py          # Landing, login, registration, logout
│   │   ├── student.py       # Student/Resident panel routes
│   │   ├── manager.py       # PG Manager panel routes
│   │   └── admin.py         # Admin panel & CSV export routes
│   ├── static/              # Custom CSS (print styles) & JS helpers
│   └── templates/           # Jinja2 + Tailwind CSS templates for all 3 panels
├── run.py
├── requirements.txt
├── .env.example
├── setup_db.sql
└── README.md
```
