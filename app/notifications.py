"""Email (SMTP) and SMS (Twilio) confirmation notification service for Home_Comfort Pg.

Works out of the box in Demo/Preview mode when SMTP/Twilio credentials are not set:
every confirmation is recorded in the `notification_logs` table and printed to the
server console so students, managers, and admins can inspect it immediately.
When SMTP_HOST / TWILIO_* env vars are configured, real emails and SMS are delivered.
"""

import base64
import json
import smtplib
import urllib.error
import urllib.parse
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html import escape

from flask import current_app
from app.decorators import get_setting
from app.models import db, NotificationLog


def normalize_phone(phone: str, default_country_code: str = "+91") -> str:
    """Best-effort E.164 formatter for SMS delivery (defaults 10-digit numbers to +91)."""
    if not phone:
        return ""
    cleaned = "".join(ch for ch in str(phone).strip() if ch.isdigit() or ch == "+")
    if cleaned.startswith("+"):
        return cleaned
    if len(cleaned) == 10:
        return f"{default_country_code}{cleaned}"
    if len(cleaned) == 11 and cleaned.startswith("0"):
        return f"{default_country_code}{cleaned[1:]}"
    return f"+{cleaned}" if cleaned else ""


def get_gateway_status() -> dict:
    """Return safe, non-secret status of configured Email and SMS gateways."""
    cfg = current_app.config
    email_configured = bool(cfg.get("SMTP_HOST") and cfg.get("SMTP_FROM_EMAIL"))
    sms_configured = bool(
        cfg.get("TWILIO_ACCOUNT_SID")
        and cfg.get("TWILIO_AUTH_TOKEN")
        and cfg.get("TWILIO_FROM_NUMBER")
    )
    return {
        "email_configured": email_configured,
        "email_mode": "Live SMTP" if email_configured else "Demo / Preview",
        "email_host": cfg.get("SMTP_HOST") or "Not configured",
        "email_from": cfg.get("SMTP_FROM_EMAIL") or "Not configured",
        "sms_configured": sms_configured,
        "sms_mode": "Live Twilio SMS" if sms_configured else "Demo / Preview",
        "sms_from": cfg.get("TWILIO_FROM_NUMBER") or "Not configured",
    }


def _wrap_email_html(pg_name: str, badge: str, heading: str, body_html: str, pg_address: str, pg_phone: str, pg_email: str) -> str:
    return f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:24px;background:#faf7fa;font-family:Inter,Segoe UI,Arial,sans-serif;color:#3e2d47;">
  <div style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #e3d8e7;border-radius:16px;overflow:hidden;">
    <div style="background:linear-gradient(135deg,#22102b 0%,#642180 65%,#be7264 100%);color:#ffffff;padding:24px 28px;">
      <p style="margin:0 0 6px;font-size:11px;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:#f2d0c9;">{escape(pg_name)} &bull; {escape(badge)}</p>
      <h1 style="margin:0;font-size:20px;font-weight:800;line-height:1.3;">{escape(heading)}</h1>
    </div>
    <div style="padding:28px;font-size:14px;line-height:1.6;">
      {body_html}
    </div>
    <div style="background:#faf7fa;border-top:1px solid #e3d8e7;padding:16px 28px;font-size:12px;color:#715d7a;">
      <strong style="color:#3e2d47;">{escape(pg_name)}</strong><br/>
      {escape(pg_address)}<br/>
      {escape(pg_phone)} &middot; {escape(pg_email)}
    </div>
  </div>
</body>
</html>"""


def send_email(user, event_type: str, subject: str, text_body: str, html_body: str = None) -> NotificationLog:
    """Send an email via SMTP when configured, else log in Demo/Preview mode."""
    cfg = current_app.config
    recipient = (user.email or "").strip()
    host = cfg.get("SMTP_HOST")
    port = int(cfg.get("SMTP_PORT", 587) or 587)
    username = cfg.get("SMTP_USERNAME")
    password = cfg.get("SMTP_PASSWORD")
    from_email = cfg.get("SMTP_FROM_EMAIL") or username
    use_tls = cfg.get("SMTP_USE_TLS", True)

    status = "Simulated"
    provider_ref = None
    error_message = None

    if host and from_email:
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = from_email
            msg["To"] = recipient
            msg.attach(MIMEText(text_body, "plain", "utf-8"))
            if html_body:
                msg.attach(MIMEText(html_body, "html", "utf-8"))

            if port == 465:
                with smtplib.SMTP_SSL(host, port, timeout=10) as server:
                    if username and password:
                        server.login(username, password)
                    server.sendmail(from_email, [recipient], msg.as_string())
            else:
                with smtplib.SMTP(host, port, timeout=10) as server:
                    server.ehlo()
                    if use_tls:
                        server.starttls()
                        server.ehlo()
                    if username and password:
                        server.login(username, password)
                    server.sendmail(from_email, [recipient], msg.as_string())

            status = "Sent"
            provider_ref = f"smtp:{host}"
        except Exception as exc:
            status = "Failed"
            error_message = str(exc)
            current_app.logger.warning("Email send failed for %s: %s", recipient, exc)
    else:
        print(f"\n[DEMO EMAIL] To: {recipient} | Subject: {subject}\n{text_body}\n")

    entry = NotificationLog(
        user_id=user.id,
        channel="email",
        recipient=recipient,
        event_type=event_type,
        subject=subject,
        message_text=text_body,
        message_html=html_body,
        status=status,
        provider_ref=provider_ref,
        error_message=error_message,
    )
    db.session.add(entry)
    return entry


def send_sms(user, event_type: str, message_text: str) -> NotificationLog:
    """Send an SMS via Twilio REST API when configured, else log in Demo/Preview mode."""
    cfg = current_app.config
    recipient = normalize_phone(user.phone)
    sid = cfg.get("TWILIO_ACCOUNT_SID")
    token = cfg.get("TWILIO_AUTH_TOKEN")
    from_number = cfg.get("TWILIO_FROM_NUMBER")

    status = "Simulated"
    provider_ref = None
    error_message = None

    if sid and token and from_number:
        try:
            url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
            payload = urllib.parse.urlencode(
                {"To": recipient, "From": from_number, "Body": message_text}
            ).encode("utf-8")
            auth_bytes = f"{sid}:{token}".encode("utf-8")
            headers = {
                "Authorization": "Basic " + base64.b64encode(auth_bytes).decode("ascii"),
                "Content-Type": "application/x-www-form-urlencoded",
            }
            req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                provider_ref = data.get("sid")
                status = "Sent"
        except urllib.error.HTTPError as exc:
            status = "Failed"
            try:
                error_message = exc.read().decode("utf-8")[:500]
            except Exception:
                error_message = str(exc)
            current_app.logger.warning("Twilio SMS failed for %s: %s", recipient, error_message)
        except Exception as exc:
            status = "Failed"
            error_message = str(exc)
            current_app.logger.warning("Twilio SMS failed for %s: %s", recipient, exc)
    else:
        print(f"\n[DEMO SMS] To: {recipient}\n{message_text}\n")

    entry = NotificationLog(
        user_id=user.id,
        channel="sms",
        recipient=recipient or (user.phone or ""),
        event_type=event_type,
        subject=None,
        message_text=message_text,
        message_html=None,
        status=status,
        provider_ref=provider_ref,
        error_message=error_message,
    )
    db.session.add(entry)
    return entry


def _pg_contact():
    return (
        get_setting("pg_name", "Home_Comfort Pg"),
        get_setting("pg_address", "42 Sunrise Residency Road, Koramangala, Bengaluru 560034"),
        get_setting("pg_phone", "+91 98765 43210"),
        get_setting("pg_email", "support@staynestpg.in"),
    )


def send_booking_submitted_confirmation(application) -> dict:
    """Send Email + SMS when a student submits a room booking application."""
    student = application.student
    pg_name, pg_address, pg_phone, pg_email = _pg_contact()
    room_desc = (
        f"Room {application.room.room_number} ({application.room.room_type}, {application.room.block})"
        if application.room
        else f"{application.preferred_room_type} Sharing Room"
    )
    rent_line = f"₹{float(application.room.monthly_rent):,.0f}/month" if application.room else "As per allocated room"
    move_in = application.move_in_date.strftime("%d %b %Y")
    booking_ref = f"BK-{application.id:04d}"

    subject = f"{pg_name}: Room Booking Request Received ({booking_ref})"
    text_body = (
        f"Hi {student.full_name},\n\n"
        f"Thank you for booking with {pg_name}! We have received your room booking request.\n\n"
        f"Booking Ref: {booking_ref}\n"
        f"Room Requested: {room_desc}\n"
        f"Estimated Rent: {rent_line}\n"
        f"Preferred Move-in: {move_in}\n"
        f"Duration: {application.duration_months} month(s)\n"
        f"Status: Pending Manager Approval\n\n"
        f"You will receive another email and SMS as soon as the PG Manager confirms your bed allocation.\n\n"
        f"Regards,\n{pg_name}\n{pg_phone} | {pg_email}"
    )
    html_body = _wrap_email_html(
        pg_name,
        "Booking Received",
        f"Booking Request Confirmed ({booking_ref})",
        f"""
        <p style="margin:0 0 12px;">Hi <strong>{escape(student.full_name)}</strong>,</p>
        <p style="margin:0 0 16px;">We have received your room booking request at <strong>{escape(pg_name)}</strong>. Our PG manager will review and confirm your bed shortly.</p>
        <table style="width:100%;border-collapse:collapse;background:#f8fafc;border-radius:12px;margin:0 0 16px;">
          <tr><td style="padding:10px 14px;color:#64748b;border-bottom:1px solid #e2e8f0;">Booking Reference</td><td style="padding:10px 14px;font-weight:700;text-align:right;border-bottom:1px solid #e2e8f0;">{escape(booking_ref)}</td></tr>
          <tr><td style="padding:10px 14px;color:#64748b;border-bottom:1px solid #e2e8f0;">Room Requested</td><td style="padding:10px 14px;font-weight:600;text-align:right;border-bottom:1px solid #e2e8f0;">{escape(room_desc)}</td></tr>
          <tr><td style="padding:10px 14px;color:#64748b;border-bottom:1px solid #e2e8f0;">Estimated Rent</td><td style="padding:10px 14px;font-weight:600;text-align:right;border-bottom:1px solid #e2e8f0;">{escape(rent_line)}</td></tr>
          <tr><td style="padding:10px 14px;color:#64748b;border-bottom:1px solid #e2e8f0;">Move-in Date</td><td style="padding:10px 14px;font-weight:600;text-align:right;border-bottom:1px solid #e2e8f0;">{escape(move_in)}</td></tr>
          <tr><td style="padding:10px 14px;color:#64748b;">Status</td><td style="padding:10px 14px;font-weight:700;color:#d97706;text-align:right;">Pending Manager Approval</td></tr>
        </table>
        <p style="margin:0;color:#475569;">We'll notify both your email and phone once your room is allocated.</p>
        """,
        pg_address, pg_phone, pg_email,
    )
    sms_text = (
        f"{pg_name}: Booking request {booking_ref} received for {room_desc}. "
        f"Move-in: {move_in} ({application.duration_months} mo). "
        f"Status: Pending approval. Support: {pg_phone}"
    )

    email_log = send_email(student, "booking_submitted", subject, text_body, html_body)
    sms_log = send_sms(student, "booking_submitted", sms_text)
    return {"email": email_log, "sms": sms_log, "ref": booking_ref}


def send_booking_confirmed_notification(allocation, application=None) -> dict:
    """Send Email + SMS when a student's room booking is approved and allocated."""
    student = allocation.student
    room = allocation.room
    pg_name, pg_address, pg_phone, pg_email = _pg_contact()
    check_in = allocation.check_in_date.strftime("%d %b %Y")
    rent = f"₹{float(allocation.monthly_rent):,.0f}/month"
    deposit = f"₹{float(allocation.security_deposit):,.0f}"
    booking_ref = f"BK-{application.id:04d}" if application else f"AL-{allocation.id:04d}"

    subject = f"{pg_name}: Room {room.room_number} Confirmed & Allocated ({booking_ref})"
    text_body = (
        f"Hi {student.full_name},\n\n"
        f"Great news! Your room booking at {pg_name} is CONFIRMED.\n\n"
        f"Reference: {booking_ref}\n"
        f"Room: Room {room.room_number} ({room.room_type}) — {allocation.bed_label}\n"
        f"Location: {room.block}, Floor {room.floor}\n"
        f"Monthly Rent: {rent}\n"
        f"Security Deposit: {deposit}\n"
        f"Check-in Date: {check_in}\n"
        f"Address: {pg_address}\n\n"
        f"Please log in to your Resident Portal to view room details, roommates, and rent bills.\n\n"
        f"Welcome to {pg_name}!\n{pg_phone} | {pg_email}"
    )
    html_body = _wrap_email_html(
        pg_name,
        "Allocation Confirmed",
        f"Welcome! Room {room.room_number} ({allocation.bed_label}) is Yours",
        f"""
        <p style="margin:0 0 12px;">Hi <strong>{escape(student.full_name)}</strong>,</p>
        <p style="margin:0 0 16px;">Your room booking at <strong>{escape(pg_name)}</strong> has been <strong style="color:#059669;">confirmed and allocated</strong>.</p>
        <table style="width:100%;border-collapse:collapse;background:#f0fdf4;border:1px solid #bbf7d0;border-radius:12px;margin:0 0 16px;">
          <tr><td style="padding:10px 14px;color:#475569;border-bottom:1px solid #dcfce7;">Reference</td><td style="padding:10px 14px;font-weight:700;text-align:right;border-bottom:1px solid #dcfce7;">{escape(booking_ref)}</td></tr>
          <tr><td style="padding:10px 14px;color:#475569;border-bottom:1px solid #dcfce7;">Room &amp; Bed</td><td style="padding:10px 14px;font-weight:700;text-align:right;border-bottom:1px solid #dcfce7;">Room {escape(room.room_number)} &middot; {escape(allocation.bed_label)}</td></tr>
          <tr><td style="padding:10px 14px;color:#475569;border-bottom:1px solid #dcfce7;">Block / Floor</td><td style="padding:10px 14px;font-weight:600;text-align:right;border-bottom:1px solid #dcfce7;">{escape(room.block)}, Floor {room.floor} ({escape(room.room_type)})</td></tr>
          <tr><td style="padding:10px 14px;color:#475569;border-bottom:1px solid #dcfce7;">Monthly Rent</td><td style="padding:10px 14px;font-weight:700;text-align:right;border-bottom:1px solid #dcfce7;">{escape(rent)}</td></tr>
          <tr><td style="padding:10px 14px;color:#475569;border-bottom:1px solid #dcfce7;">Security Deposit</td><td style="padding:10px 14px;font-weight:600;text-align:right;border-bottom:1px solid #dcfce7;">{escape(deposit)}</td></tr>
          <tr><td style="padding:10px 14px;color:#475569;">Check-in Date</td><td style="padding:10px 14px;font-weight:700;color:#059669;text-align:right;">{escape(check_in)}</td></tr>
        </table>
        <p style="margin:0;color:#475569;">Log in to your Student Portal to view your room details, amenities, roommates, and rent receipts.</p>
        """,
        pg_address, pg_phone, pg_email,
    )
    sms_text = (
        f"{pg_name} CONFIRMED ({booking_ref}): Room {room.room_number} ({allocation.bed_label}, {room.block}, Floor {room.floor}). "
        f"Rent: {rent}. Check-in: {check_in}. Contact: {pg_phone}"
    )

    email_log = send_email(student, "booking_confirmed", subject, text_body, html_body)
    sms_log = send_sms(student, "booking_confirmed", sms_text)
    return {"email": email_log, "sms": sms_log, "ref": booking_ref}


def send_booking_rejected_notification(application) -> dict:
    """Send Email + SMS when a student's room booking application is rejected."""
    student = application.student
    pg_name, pg_address, pg_phone, pg_email = _pg_contact()
    booking_ref = f"BK-{application.id:04d}"
    remarks = application.manager_remarks or "No matching beds available at this time."

    subject = f"{pg_name}: Update on Room Booking Request ({booking_ref})"
    text_body = (
        f"Hi {student.full_name},\n\n"
        f"We are unable to approve your room booking request ({booking_ref}) at this time.\n"
        f"Manager Remarks: {remarks}\n\n"
        f"Please log in to browse other available rooms or call {pg_phone} for assistance.\n\n"
        f"Regards,\n{pg_name}"
    )
    html_body = _wrap_email_html(
        pg_name,
        "Booking Update",
        f"Update on Your Request ({booking_ref})",
        f"""
        <p style="margin:0 0 12px;">Hi <strong>{escape(student.full_name)}</strong>,</p>
        <p style="margin:0 0 14px;">Unfortunately, your room booking request (<strong>{escape(booking_ref)}</strong>) could not be approved at this time.</p>
        <div style="background:#fff1f2;border:1px solid #fecdd3;border-radius:12px;padding:12px 14px;margin:0 0 16px;color:#9f1239;">
          <strong>Manager Remarks:</strong> {escape(remarks)}
        </div>
        <p style="margin:0;color:#475569;">Please log in to view other available rooms and submit a new application anytime.</p>
        """,
        pg_address, pg_phone, pg_email,
    )
    sms_text = f"{pg_name}: Booking {booking_ref} could not be approved. Note: {remarks[:100]}. Contact: {pg_phone}"

    email_log = send_email(student, "booking_rejected", subject, text_body, html_body)
    sms_log = send_sms(student, "booking_rejected", sms_text)
    return {"email": email_log, "sms": sms_log, "ref": booking_ref}


def summarize_delivery(result: dict, student) -> str:
    """Format a concise flash message summarizing email + SMS confirmation status."""
    e_status = result["email"].status
    s_status = result["sms"].status
    if e_status == "Sent" and s_status == "Sent":
        return f"Confirmation sent to {student.email} and SMS to {student.phone}."
    if e_status == "Simulated" and s_status == "Simulated":
        return f"Confirmation queued (Demo Mode) for {student.email} and {student.phone} — view it in Notifications."
    return f"Confirmation processed: Email={e_status} ({student.email}), SMS={s_status} ({student.phone})."
