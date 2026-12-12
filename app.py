"""
WhatsApp Expense Tracker - Main Application
Flask application that handles incoming WhatsApp messages via Twilio webhook.
"""

import io
import os
import re
import hmac
import time
import hashlib
import functools
import logging
from datetime import datetime
import threading
from concurrent.futures import ThreadPoolExecutor

import requests
from urllib.parse import urlencode
from typing import Optional

from flask import Flask, request, jsonify, send_file
from twilio.rest import Client
from twilio.base.exceptions import TwilioRestException
from twilio.request_validator import RequestValidator
from dotenv import load_dotenv
from werkzeug.middleware.proxy_fix import ProxyFix
import pytz

from excel_handler import ExcelHandler
from message_parser import MessageParser, CommandType, normalize
from report_generator import ReportGenerator
from ai_analyzer import AIAnalyzer, reply_language, model_replied, extra_context
from ai_language import LanguageAI, LANGUAGES
from features import Features, PERIOD

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(
    level=getattr(logging, os.getenv("LOG_LEVEL", "INFO")),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Initialize Flask app
app = Flask(__name__)
# ngrok and Render terminate HTTPS; trust their headers so signatures match
app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

# Configuration
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN")
TWILIO_WHATSAPP_NUMBER = os.getenv("TWILIO_WHATSAPP_NUMBER", "whatsapp:+14155238886")
EXCEL_FILE_PATH = os.getenv("EXCEL_FILE_PATH", "expenses.xlsx")
BACKUP_FOLDER = os.getenv("BACKUP_FOLDER", "backups")

# Validate required config
if not TWILIO_ACCOUNT_SID or not TWILIO_AUTH_TOKEN:
    logger.warning("TWILIO_ACCOUNT_SID or TWILIO_AUTH_TOKEN not set. WhatsApp sending disabled.")
    twilio_client = None
else:
    twilio_client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)

# Initialize request validator for webhook security
validator = RequestValidator(TWILIO_AUTH_TOKEN) if TWILIO_AUTH_TOKEN else None

# Initialize modules
excel_handler = ExcelHandler(EXCEL_FILE_PATH, BACKUP_FOLDER)
message_parser = MessageParser()
report_generator = ReportGenerator(excel_handler)
ai_analyzer = AIAnalyzer(excel_handler)
language_ai = LanguageAI(ai_analyzer)
features = Features(excel_handler, message_parser)
worker = ThreadPoolExecutor(max_workers=1)

# Timezone
tz = pytz.timezone("Asia/Kolkata")


def send_whatsapp_message(to: str, body: str, media_url: str = None) -> bool:
    """Send a WhatsApp message using Twilio."""
    try:
        if not twilio_client:
            logger.error("Twilio client not initialized. Check TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN.")
            return False

        message = twilio_client.messages.create(
            from_=TWILIO_WHATSAPP_NUMBER,
            body=body[:1600],  # WhatsApp limit through Twilio
            to=to,
            **({"media_url": [media_url]} if media_url else {}),
        )
        logger.info(f"Message sent to {to}: {message.sid}")
        return True

    except TwilioRestException as e:
        logger.error(f"Twilio error sending message: {e}")
        return False
    except Exception as e:
        logger.error(f"Error sending message: {e}")
        return False


def validate_twilio_request() -> bool:
    """Accept only requests signed by Twilio (unless SKIP_VALIDATION=true)."""
    if os.getenv("SKIP_VALIDATION", "false").lower() == "true":
        return True
    if not validator:
        return False
    signature = request.headers.get("X-Twilio-Signature", "")
    return validator.validate(request.url, request.form.to_dict(), signature)


def is_allowed(phone: str) -> bool:
    """If ALLOWED_NUMBERS is set, only those numbers may use the tracker."""
    allowed = [n.strip() for n in os.getenv("ALLOWED_NUMBERS", "").split(",") if n.strip()]
    return not allowed or phone.replace("whatsapp:", "") in allowed


# Secrets and account or card numbers are never stored, logged or sent to the AI
SENSITIVE = re.compile(
    r"\b(otp|cvv|password|upi\s*pin|atm\s*pin)\b|\d{9,}|\b\d{4}[ -]\d{4}[ -]\d{4}\b", re.I)
SENSITIVE_REPLY = (
    "🔒 *Not saved.* That looks like an OTP, PIN, password, card or account number.\n"
    "Never send these. Delete your message from this chat."
)


# Typed exactly like this, a message needs no AI to be understood
PLAIN = re.compile(r"\+?\s*(?:₹|rs\.?)?\s*[\d,]+(?:\.\d+)?\s*(?:k|lakh)?", re.I)


# English commands typed in their exact form are never sent to the AI to interpret
STRICT = re.compile(
    r"(?:(?:set\s*balance|setbal|balance|(?:set\s+)?budget|final budget|new budget|edit)\s+[\d,.]+"
    r"|(?:account|bank)\s+[a-z]+\s+[\d,.]+|limit\s+[a-z]+\s+[\d,.]+|limits|loans|targets|recurring|accounts"
    r"|chart|report|stop recurring \d+|(?:daily|monthly) report (?:on|off))", re.I)


def signed_url(path: str, phone: str, base: str, **extra) -> str:
    expires = int(time.time()) + 3600
    query = urlencode({"phone": phone, "expires": expires, "sig": sign(phone, expires), **extra})
    return f"{base.rstrip('/')}{path}?{query}"


def signed_request_phone() -> Optional[str]:
    phone = request.args.get("phone", "")
    expires = request.args.get("expires", type=int, default=0)
    sig = sign(phone, expires)
    ok = phone and sig and expires > time.time() and hmac.compare_digest(
        sig.encode(), request.args.get("sig", "").encode())
    return phone if ok else None


def respond(message: str, phone: str, base_url: str, media=None):
    """Full handling of one message. Returns (reply text, image URL or None)."""
    message = message.strip()
    if SENSITIVE.search(message):
        return SENSITIVE_REPLY, None
    prefs = features.load("prefs", phone, {})
    language = prefs.get("language", "english")
    command, heard = message, ""

    chosen = re.fullmatch(r"(?:language|lang|bhasha)\s+(\w+)", message.lower())
    exact = any(message.lower() in words for words in message_parser.EXACT.values())
    if not chosen and (media or (message and not exact and not PLAIN.fullmatch(message)
                               and not STRICT.fullmatch(message))):
        understood = language_ai.understand(message, features.categories(phone), media)
        if understood:
            command, heard = understood["command"], understood["heard"]
            language = understood["language"] or language
            if SENSITIVE.search(heard):
                return SENSITIVE_REPLY, None
            chosen = re.fullmatch(r"language\s+(\w+)", command.lower())
            if command.lower() == "ask":
                command = heard or message
        elif media:
            return "🎤 I can't read voice notes or photos right now. Please type it.", None

    if chosen:
        if chosen.group(1) not in LANGUAGES:
            return "Choose `language english`, `language hindi` or `language hinglish`.", None
        language = chosen.group(1)
    if language != prefs.get("language", "english"):
        features.save("prefs", phone, {**prefs, "language": language})
    reply_language.set(LANGUAGES[language])
    model_replied.set(False)
    extra_context.set("\n".join([features.show_limits(phone), features.show_loans(phone),
                                 features.show_targets(phone), features.report(phone, "last month")]))

    reply, image = None, None
    if chosen:
        reply = f"✅ Language: {language.title()}"
    else:
        parsed = message_parser.parse_message(command)
        kind = parsed["type"]
        reply = budget_question(kind, command, phone)
        if reply is None:
            added = features.run_recurring(phone)
            chart = re.fullmatch(rf"chart(?:\s+({PERIOD}))?", command.lower())
            if chart:
                phrase = chart.group(1) or "month"
                if features.chart_png(phone, phrase):
                    image = signed_url("/chart", phone, base_url, period=phrase)
                    reply = "📊 Your spending chart"
                else:
                    reply = "📊 Nothing to chart for that period."
            else:
                reply = features.handle(command, phone)
            if reply is None:
                reply = process_command(kind, parsed, command, phone)
                if kind == CommandType.EXPENSE and parsed.get("category"):
                    reply += features.limit_warning(phone, parsed["category"].title())
            if added:
                reply += "\n\n🔁 Added automatically: " + ", ".join(added)

    if not model_replied.get():
        reply = language_ai.translate(reply, language)
    if media and heard:
        reply = f"👂 {heard[:200]}\n\n{reply}"
    return reply, image


def process_text(message: str, phone: str, base_url: str):
    try:
        reply, image = respond(message, phone, base_url)
    except Exception as e:
        logger.error(f"Error processing message: {e}")
        reply, image = "❌ Something went wrong. Please try again.", None
    send_whatsapp_message(phone, reply, image)


def process_media(url: str, mime: str, caption: str, phone: str, base_url: str):
    """Voice note or receipt photo. Runs in the background so Twilio is not kept waiting."""
    try:
        if not url.startswith("https://api.twilio.com/") or not mime.startswith(("audio/", "image/")):
            send_whatsapp_message(phone, "Send a voice note or a photo of a receipt.")
            return
        download = requests.get(url, auth=(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN), timeout=30)
        download.raise_for_status()
        if len(download.content) > 10_000_000:
            send_whatsapp_message(phone, "That file is too large.")
            return
        reply, image = respond(caption, phone, base_url, media=(download.content, mime))
        send_whatsapp_message(phone, reply, image)
    except Exception as e:
        logger.error(f"Error processing media: {e}")
        send_whatsapp_message(phone, "❌ I couldn't read that. Please type it.")


def scheduler():
    """Recurring entries and automatic reports, checked every few minutes."""
    while True:
        try:
            now = datetime.now(tz)
            for phone in list(excel_handler._load_json("recurring.json")):
                if is_allowed(phone):
                    features.run_recurring(phone)
            for phone, report in features.due_reports(now):
                if is_allowed(phone):
                    language = features.load("prefs", phone, {}).get("language", "english")
                    send_whatsapp_message(phone, language_ai.translate(report, language))
        except Exception as e:
            logger.error(f"Scheduler error: {e}")
        time.sleep(300)


def is_admin() -> bool:
    token = os.getenv("ADMIN_TOKEN", "")
    given = request.args.get("token") or request.headers.get("X-Admin-Token", "")
    return bool(token) and hmac.compare_digest(token.encode(), given.encode())


def admin_only(view):
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if not is_admin():
            return jsonify({"error": "Admin token required"}), 403
        return view(*args, **kwargs)
    return wrapper


def sign(phone: str, expires: int) -> str:
    key = (os.getenv("ADMIN_TOKEN") or TWILIO_AUTH_TOKEN or "").encode()
    return hmac.new(key, f"{phone}|{expires}".encode(), hashlib.sha256).hexdigest() if key else ""


@app.route("/", methods=["GET"])
def home():
    """Home endpoint for health checks."""
    return jsonify({
        "status": "running",
        "service": "WhatsApp Expense Tracker",
        "version": "2.0 (Twilio)",
        "timestamp": datetime.now(tz).isoformat(),
    })


@app.route("/webhook", methods=["POST"])
def webhook():
    """Handle incoming WhatsApp messages from Twilio."""
    try:
        # Validate Twilio request
        if not validate_twilio_request():
            logger.warning("Invalid Twilio request signature")
            return jsonify({"error": "Invalid request"}), 403

        # Extract message data
        from_number = request.form.get("From", "")
        message_body = request.form.get("Body", "").strip()

        logger.info(f"Received message from ...{from_number[-4:]}")

        if not from_number:
            return jsonify({"error": "Missing sender"}), 400

        if not is_allowed(from_number):
            logger.warning(f"Ignored message from a number not allowed: ...{from_number[-4:]}")
            return jsonify({"status": "ignored"}), 200

        base_url = os.getenv("PUBLIC_URL") or request.host_url
        if request.form.get("NumMedia", "0") != "0":
            worker.submit(process_media, request.form.get("MediaUrl0", ""),
                                request.form.get("MediaContentType0", ""),
                                message_body, from_number, base_url)
        elif language_ai.enabled:
            worker.submit(process_text, message_body, from_number, base_url)
        else:
            process_text(message_body, from_number, base_url)

        return jsonify({"status": "success"}), 200

    except Exception as e:
        logger.error(f"Error processing webhook: {e}")
        # Send error message to user
        try:
            from_number = request.form.get("From", "")
            if from_number:
                send_whatsapp_message(
                    from_number,
                    "❌ An error occurred while processing your message. Please try again."
                )
        except Exception:
            pass
        return jsonify({"error": "Internal server error"}), 500


ASK_BUDGET = (
    "👋 *What is your final budget?*\n\n"
    "Send just the amount, for example `50000`.\n"
    "Debits will reduce it and credits will add to it."
)


def budget_question(msg_type, message: str, phone: str) -> Optional[str]:
    """Ask for the budget before anything else. Returns None once it is set."""
    if msg_type == CommandType.RESET:
        excel_handler.set_awaiting_budget(phone)
        return ASK_BUDGET
    waiting = excel_handler.is_awaiting_budget(phone)
    if msg_type == CommandType.SET_BALANCE or (excel_handler.get_balance(phone) is not None and not waiting):
        return None

    answer = re.fullmatch(r"(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d{1,2})?)\s*(k|lakh)?", normalize(message).lower())
    if waiting and answer:
        return save_budget(phone, float(answer.group(1)) * {"k": 1000, "lakh": 100000, None: 1}[answer.group(2)])
    if msg_type == CommandType.HELP and message.strip().lower() not in ("hi", "hello"):
        return None
    excel_handler.set_awaiting_budget(phone)
    return ASK_BUDGET


def save_budget(phone: str, amount: float) -> str:
    excel_handler.set_balance(phone, amount)  # also clears the waiting flag
    return (
        f"✅ *Budget set: ₹{amount:,.2f}*\n\n"
        "➖ Debit: `500 food lunch`\n"
        "➕ Credit: `got 5000 salary`\n"
        "Send `balance` to see what is left, or `help` for everything."
    )


def process_command(msg_type: CommandType, parsed: dict, message_body: str, phone: str) -> str:
    """Process command and return response."""
    try:
        if SENSITIVE.search(message_body):
            return SENSITIVE_REPLY
        question = budget_question(msg_type, message_body, phone)
        if question:
            return question
        if msg_type == CommandType.EXPENSE:
            return handle_expense(parsed, phone)
        elif msg_type == CommandType.INCOME:
            return handle_income(parsed, phone)
        elif msg_type == CommandType.SUMMARY:
            return handle_summary(phone)
        elif msg_type == CommandType.MONTHLY:
            return handle_monthly(phone)
        elif msg_type == CommandType.CATEGORY:
            return handle_category(phone)
        elif msg_type == CommandType.RECENT:
            return handle_recent(phone)
        elif msg_type == CommandType.DELETE:
            return handle_delete(phone)
        elif msg_type == CommandType.EXPORT:
            return handle_export(phone)
        elif msg_type == CommandType.BUDGET:
            return handle_budget(message_body, phone)
        elif msg_type == CommandType.BALANCE:
            return handle_check_balance(phone)
        elif msg_type == CommandType.SET_BALANCE:
            return handle_set_balance(parsed, phone)
        elif msg_type == CommandType.ANALYZE:
            return handle_analyze(phone)
        elif msg_type == CommandType.SAVINGS:
            return handle_savings(phone)
        elif msg_type == CommandType.PREDICT:
            return handle_predict(phone)
        elif msg_type == CommandType.GOAL:
            return handle_goal(message_body, phone)
        elif msg_type == CommandType.AI_CHAT:
            return handle_ai_chat(message_body, phone)
        elif msg_type == CommandType.ACCOUNTS:
            return handle_accounts(phone)
        elif msg_type == CommandType.SET_ACCOUNT:
            excel_handler.set_account(phone, parsed["account"], parsed["amount"])
            return f"✅ {parsed['account'].upper()} balance set: ₹{parsed['amount']:,.2f}"
        elif msg_type == CommandType.HELP:
            return handle_help()
        else:
            return message_parser.get_error_message("general")
    except Exception as e:
        logger.error(f"Error in process_command: {e}")
        return "❌ Error processing command. Please try again."


@app.route("/test", methods=["POST"])
@admin_only
def test_webhook():
    """Test endpoint for simulating incoming messages."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "No JSON data provided"}), 400

        from_number = data.get("from", "whatsapp:+1234567890")
        message_body = data.get("body", "")


        # Parse the message
        parsed = message_parser.parse_message(message_body)
        msg_type = parsed.get("type")

        # Process command
        response = process_command(msg_type, parsed, message_body, from_number)

        return jsonify({
            "status": "success",
            "from": from_number,
            "message": message_body,
            "parsed": {
                "type": msg_type.value if msg_type else "unknown",
                "amount": parsed.get("amount"),
                "category": parsed.get("category"),
                "description": parsed.get("description"),
            },
            "response": response,
        }), 200

    except Exception as e:
        logger.error(f"Error in test endpoint: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/stats", methods=["GET"])
@admin_only
def get_stats():
    """Get system statistics."""
    try:
        total_expenses = excel_handler.get_expense_count()
        today_total = excel_handler.get_today_total()
        monthly_total = excel_handler.get_monthly_total()

        return jsonify({
            "status": "success",
            "stats": {
                "total_expenses": total_expenses,
                "today_total": today_total,
                "monthly_total": monthly_total,
                "excel_file": EXCEL_FILE_PATH,
                "backup_folder": BACKUP_FOLDER,
            }
        }), 200

    except Exception as e:
        logger.error(f"Error getting stats: {e}")
        return jsonify({"error": str(e)}), 500


@app.route("/chart", methods=["GET"])
def chart_image():
    phone = signed_request_phone()
    png = phone and features.chart_png(phone, request.args.get("period", "month"))
    if not png:
        return jsonify({"error": "Link is invalid or expired"}), 403
    return send_file(io.BytesIO(png), mimetype="image/png")


@app.route("/download", methods=["GET"])
def download_excel():
    """Admin: the whole file. Users: only their own rows, via a signed link."""
    phone = request.args.get("phone", "")
    expires = request.args.get("expires", type=int, default=0)
    sig = sign(phone, expires)
    name = f"expenses_{datetime.now():%Y%m%d}.xlsx"
    if phone and sig and expires > time.time() and hmac.compare_digest(sig.encode(), request.args.get("sig", "").encode()):
        return send_file(io.BytesIO(excel_handler.export_user(phone)), as_attachment=True, download_name=name)
    if is_admin():
        return send_file(os.path.abspath(EXCEL_FILE_PATH), as_attachment=True, download_name=name)
    return jsonify({"error": "Link is invalid or expired"}), 403


@app.route("/dashboard", methods=["GET"])
@admin_only
def dashboard():
    """Simple web dashboard."""
    total = excel_handler.get_expense_count()
    today = excel_handler.get_today_total()
    monthly = excel_handler.get_monthly_total()
    
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <title>Expense Tracker Dashboard</title>
        <style>
            body {{ font-family: Arial, sans-serif; max-width: 800px; margin: 50px auto; padding: 20px; }}
            .card {{ background: #f5f5f5; padding: 20px; border-radius: 10px; margin: 10px 0; }}
            .stat {{ font-size: 24px; font-weight: bold; color: #333; }}
            a {{ color: #4CAF50; text-decoration: none; }}
            h1 {{ color: #333; }}
        </style>
    </head>
    <body>
        <h1>WhatsApp Expense Tracker</h1>
        <div class="card">
            <p>Total Expenses: <span class="stat">{total}</span></p>
            <p>Today: <span class="stat">₹{today:,.2f}</span></p>
            <p>This Month: <span class="stat">₹{monthly:,.2f}</span></p>
        </div>
        <div class="card">
            <p><a href="/download?token={request.args.get('token', '')}">Download Excel</a></p>
            <p><a href="/stats?token={request.args.get('token', '')}">View Stats (JSON)</a></p>
        </div>
    </body>
    </html>
    """


# ==================== COMMAND HANDLERS ====================

def handle_accounts(phone: str) -> str:
    accounts = excel_handler.get_accounts(phone)
    if not accounts:
        return "🏦 No accounts yet. Send `account hdfc 20000` to add one."
    lines = [f"• {name.upper()}: ₹{value:,.2f}" for name, value in accounts.items()]
    total = sum(accounts.values())
    return "🏦 *Your accounts*\n\n" + "\n".join(lines) + f"\n\n*Total:* ₹{total:,.2f}"


def handle_expense(parsed: dict, phone: str, kind: str = "expense") -> str:
    """Record a debit (or a credit)."""
    amount = parsed.get("amount")
    if amount is None or amount <= 0:
        return message_parser.get_error_message("invalid_amount")
    add = excel_handler.add_income if kind == "income" else excel_handler.add_expense
    category, description = parsed["category"], parsed["description"]
    account = parsed.get("account", "")
    if not add(amount=amount, category=category, description=description, phone=phone, account=account):
        return "❌ Failed to record. Please try again."
    text = report_generator.get_expense_confirmation(amount, category, description, phone, kind)
    balances = excel_handler.get_accounts(phone)
    if account in balances:
        text += f"\n💳 *{account.upper()}:* ₹{balances[account]:,.2f}"
    elif account:
        text += f"\n💳 Tagged {account.upper()}"
    return text


def handle_income(parsed: dict, phone: str) -> str:
    return handle_expense(parsed, phone, "income")


def handle_summary(phone: str) -> str:
    """Handle daily summary request."""
    return report_generator.get_daily_summary(phone)


def handle_monthly(phone: str) -> str:
    """Handle monthly summary request."""
    return report_generator.get_monthly_summary(phone)


def handle_category(phone: str) -> str:
    """Handle category report request."""
    return report_generator.get_category_report(phone)


def handle_recent(phone: str) -> str:
    """Handle recent expenses request."""
    return report_generator.get_recent_expenses_report(phone)


def handle_delete(phone: str) -> str:
    """Undo the user's latest entry."""
    recent = excel_handler.get_recent_expenses(phone, limit=1)
    if not excel_handler.delete_last_expense(phone):
        return "❌ Nothing to delete."
    text = report_generator.get_delete_confirmation(recent[0])
    left = excel_handler.get_balance(phone)
    return text if left is None else f"{text}\n🏦 *Budget left:* ₹{left:,.2f}"


def handle_help() -> str:
    """Handle help command."""
    return message_parser.get_help_message()


def handle_export(phone: str) -> str:
    """Send a private download link for this user's rows."""
    count = excel_handler.get_expense_count(phone)
    if not count:
        return "📊 Nothing to export yet."
    expires = int(time.time()) + 3600
    base = os.getenv("PUBLIC_URL") or request.host_url
    query = urlencode({"phone": phone, "expires": expires, "sig": sign(phone, expires)})
    return (f"📊 *Excel Export*\n\nTotal records: {count}\n\n"
            f"Download (valid 1 hour):\n{base.rstrip('/')}/download?{query}")


def handle_budget(message: str, phone: str) -> str:
    """Handle budget command."""
    try:
        message = message.strip().lower()
        # Remove "set" prefix if present
        if message.startswith("set "):
            message = message[4:]
        
        parts = message.split()
        
        # Just "budget" - show status
        if len(parts) == 1:
            monthly_total = excel_handler.get_monthly_total(phone)
            budget = excel_handler.get_budget(phone)
            
            if budget:
                remaining = budget - monthly_total
                percentage = (monthly_total / budget) * 100
                bar = "█" * int(percentage / 10) + "░" * (10 - int(percentage / 10))
                
                report = f"💰 *Budget Status*\n\n"
                report += f"Monthly Budget: ₹{budget:,.2f}\n"
                report += f"Spent: ₹{monthly_total:,.2f} ({percentage:.1f}%)\n"
                report += f"Remaining: ₹{remaining:,.2f}\n\n"
                report += f"Progress: {bar}\n\n"
                
                if remaining < 0:
                    report += "⚠️ *Over budget!*"
                elif percentage > 80:
                    report += "⚠️ *Warning: 80%+ spent!*"
                else:
                    report += "✅ *On track*"
                
                return report
            else:
                return (
                    "💰 *No Budget Set*\n\n"
                    "Set a monthly budget:\n"
                    "`budget 10000` - Set ₹10,000 budget\n\n"
                    f"Current month spending: ₹{monthly_total:,.2f}"
                )
        
        # "budget 36000" or "budget 36,000" - set budget
        else:
            # Get the last part (amount), remove commas and currency symbols
            amount_str = parts[-1].replace(",", "").replace("₹", "").replace("$", "")
            
            try:
                budget_amount = float(amount_str)
                if budget_amount <= 0:
                    return "❌ Please enter a valid budget amount."
                
                excel_handler.set_budget(phone, budget_amount)
                return f"✅ *Budget Set!*\n\nMonthly budget: ₹{budget_amount:,.2f}"
            except ValueError:
                return "❌ Invalid amount. Use: `budget 10000`"
        
    except Exception as e:
        logger.error(f"Error handling budget: {e}")
        return "❌ Error processing budget. Please try again."


def handle_check_balance(phone: str) -> str:
    """Budget left, with this month's debits and credits."""
    left = excel_handler.get_balance(phone)
    spent = excel_handler.get_monthly_total(phone)
    credit = excel_handler.get_monthly_total(phone, "income")
    report = (f"🏦 *Budget left:* ₹{left:,.2f}\n\n"
              f"📅 *This month*\n➖ Debit: ₹{spent:,.2f}\n➕ Credit: ₹{credit:,.2f}\n"
              f"📆 Spent today: ₹{excel_handler.get_today_total(phone):,.2f}")
    if left < 0:
        report += "\n\n⚠️ *You are over budget!*"
    return report


def handle_set_balance(parsed: dict, phone: str) -> str:
    amount = parsed.get("amount")
    if amount is None:
        return "❌ Use: `set balance 50000`"
    return save_budget(phone, amount)


def handle_analyze(phone: str) -> str:
    """Handle AI spending analysis request."""
    return ai_analyzer.analyze_spending(phone)


def handle_savings(phone: str) -> str:
    """Handle savings tips request."""
    return ai_analyzer.get_savings_tips(phone)


def handle_predict(phone: str) -> str:
    """Handle month-end prediction request."""
    return ai_analyzer.predict_month_end(phone)


def handle_goal(message: str, phone: str) -> str:
    """Handle financial goal request."""
    goal = message.strip()[4:].strip()
    if not goal:
        return (
            "🎯 *Financial Goal*\n\n"
            "Set a goal:\n"
            "`goal save 50000 for emergency fund`\n"
            "`goal buy laptop 80000`\n"
            "`goal reduce food spending`"
        )
    return ai_analyzer.set_financial_goal(phone, goal)


def handle_ai_chat(message: str, phone: str) -> str:
    """Handle general AI chat."""
    return ai_analyzer.chat(phone, message)


if __name__ == "__main__":
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", 5000))

    logger.info(f"Starting WhatsApp Expense Tracker on {host}:{port}")
    threading.Thread(target=scheduler, daemon=True).start()
    app.run(host=host, port=port, debug=False, threaded=True)
