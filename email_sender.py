"""
Driver Settlement Software - Outgoing email with PDF attachments.

Supports 3 delivery methods:

  1. GMAIL_SCRIPT_URL (Recommended for 100% Free with Google Account)
     A free Google Apps Script web app running in your Gmail account.
     Sends directly from your actual Gmail inbox over HTTPS (never blocked by Render).

  2. BREVO_API_KEY
     Sends via Brevo HTTPS API.

  3. SMTP_PASSWORD
     Standard SMTP (e.g. Gmail App Password). Note: Render Free blocks SMTP ports (465/587).
"""

import base64
import json
import os
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr

BREVO_ENDPOINT = "https://api.brevo.com/v3/smtp/email"
TIMEOUT_SECONDS = 30


class EmailNotConfigured(Exception):
    """Raised when the required email environment variables are missing."""


class EmailSendError(Exception):
    """Raised when the email provider rejects or cannot deliver the message."""


def _sender_address() -> str:
    addr = (os.getenv("EMAIL_FROM") or os.getenv("SMTP_USER") or "info@saraexpress.com").strip().strip('"\'')
    return addr


def email_configured() -> bool:
    has_method = bool(
        os.getenv("GMAIL_SCRIPT_URL") or
        os.getenv("GOOGLE_APPS_SCRIPT_URL") or
        os.getenv("BREVO_API_KEY") or
        os.getenv("SMTP_PASSWORD")
    )
    return has_method


def send_pdf_email(to_addr: str, to_name: str, subject: str, body: str,
                   pdf_bytes: bytes, filename: str,
                   from_name: str = "", reply_to: str = "") -> str:
    """Send one email with a single PDF attachment. Returns the method used."""
    display_name = (os.getenv("EMAIL_FROM_NAME") or from_name or "").strip().strip('"\'')
    reply_to = (reply_to or "").strip().strip('"\'')

    # 1. Native Google Apps Script Web App (Sends directly from Gmail account over HTTPS)
    script_url = (os.getenv("GMAIL_SCRIPT_URL") or os.getenv("GOOGLE_APPS_SCRIPT_URL") or "").strip().strip('"\'')
    if script_url:
        _send_via_google_script(script_url, to_addr, to_name, subject, body, pdf_bytes, filename, display_name)
        return "gmail_script"

    sender = _sender_address()
    if not sender:
        raise EmailNotConfigured("EMAIL_FROM is not set.")

    if reply_to.lower() == sender.lower():
        reply_to = ""

    # 2. Brevo API
    brevo_key = (os.getenv("BREVO_API_KEY") or "").strip().strip('"\'')
    if brevo_key:
        _send_via_brevo(brevo_key, sender, display_name, to_addr, to_name,
                        subject, body, pdf_bytes, filename, reply_to)
        return "brevo"

    # 3. Direct SMTP
    smtp_password = (os.getenv("SMTP_PASSWORD") or "").replace(" ", "").strip().strip('"\'')
    if smtp_password:
        _send_via_smtp(sender, smtp_password, display_name, to_addr, to_name,
                       subject, body, pdf_bytes, filename, reply_to)
        return "smtp"

    raise EmailNotConfigured("Set GMAIL_SCRIPT_URL, BREVO_API_KEY, or SMTP_PASSWORD in your environment.")


def _send_via_google_script(script_url, to_addr, to_name, subject, body, pdf_bytes, filename, from_name=""):
    payload = {
        "to": to_addr,
        "to_name": to_name,
        "subject": subject,
        "body": body,
        "filename": filename,
        "from_name": from_name,
        "pdf_base64": base64.b64encode(pdf_bytes).decode("ascii")
    }

    try:
        import httpx
        resp = httpx.post(script_url, json=payload, follow_redirects=True, timeout=TIMEOUT_SECONDS)
        if resp.status_code in (200, 201, 302):
            try:
                data = resp.json()
                if data.get("status") == "error":
                    raise EmailSendError(f"Google Script error: {data.get('message', 'Failed to send')}")
            except Exception as parse_err:
                if isinstance(parse_err, EmailSendError):
                    raise
            return
        raise EmailSendError(f"Google Script returned HTTP {resp.status_code}")
    except ImportError:
        pass
    except Exception as exc:
        if isinstance(exc, EmailSendError):
            raise

    req_data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        script_url,
        data=req_data,
        method="POST",
        headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            content = resp.read().decode("utf-8")
            try:
                data = json.loads(content)
                if data.get("status") == "error":
                    raise EmailSendError(f"Google Script error: {data.get('message', 'Failed to send')}")
            except Exception as json_e:
                if isinstance(json_e, EmailSendError):
                    raise
    except urllib.error.HTTPError as exc:
        raise EmailSendError(f"Google Script HTTP Error {exc.code}")
    except Exception as exc:
        if isinstance(exc, EmailSendError):
            raise
        raise EmailSendError(f"Failed to reach Google Apps Script: {exc}")


def _send_via_brevo(api_key, sender, display_name, to_addr, to_name,
                    subject, body, pdf_bytes, filename, reply_to):
    payload = {
        "sender": {"email": sender, **({"name": display_name} if display_name else {})},
        "to": [{"email": to_addr, **({"name": to_name} if to_name else {})}],
        "subject": subject,
        "textContent": body,
        "attachment": [{
            "name": filename,
            "content": base64.b64encode(pdf_bytes).decode("ascii"),
        }],
    }
    if reply_to:
        payload["replyTo"] = {"email": reply_to}

    request = urllib.request.Request(
        BREVO_ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            if response.status not in (200, 201, 202):
                raise EmailSendError(f"Brevo returned HTTP {response.status}.")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("message", "")
        except Exception:
            pass
        raise EmailSendError(f"Brevo rejected the email (HTTP {exc.code}). {detail}".strip())
    except urllib.error.URLError as exc:
        raise EmailSendError(f"Could not reach Brevo: {exc.reason}")


def _send_via_smtp(sender, password, display_name, to_addr, to_name,
                   subject, body, pdf_bytes, filename, reply_to):
    host = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
    port = int(os.getenv("SMTP_PORT", "465"))
    login = (os.getenv("SMTP_USER") or sender).strip()

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((display_name, sender)) if display_name else sender
    msg["To"] = formataddr((to_name, to_addr)) if to_name else to_addr
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(body)
    msg.add_attachment(pdf_bytes, maintype="application", subtype="pdf", filename=filename)

    context = ssl.create_default_context()
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=context, timeout=TIMEOUT_SECONDS) as server:
                server.login(login, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=TIMEOUT_SECONDS) as server:
                server.starttls(context=context)
                server.login(login, password)
                server.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise EmailSendError("The email login was rejected. Check EMAIL_FROM and the App Password.")
    except (OSError, smtplib.SMTPException) as exc:
        raise EmailSendError(
            f"Could not connect to the email server ({type(exc).__name__}). "
            "If this app runs on Render's free plan, outgoing SMTP may be blocked - use GMAIL_SCRIPT_URL or BREVO_API_KEY instead."
        )
