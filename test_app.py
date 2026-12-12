"""
Automated tests. Run:  python -m pytest test_app.py
Uses a temporary folder and sends no WhatsApp messages; your data is not touched.
"""

import concurrent.futures
import os
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# Set before importing app: blank credentials, and data files in a temp folder
os.environ.update(TWILIO_ACCOUNT_SID="", TWILIO_AUTH_TOKEN="", GEMINI_API_KEY="",
                  ADMIN_TOKEN="test-token", ALLOWED_NUMBERS="", SKIP_VALIDATION="true", PUBLIC_URL="",
                  EXCEL_FILE_PATH="expenses.xlsx", BACKUP_FOLDER="backups")
_old = os.getcwd()
os.chdir(tempfile.mkdtemp())
DATA = os.getcwd()
import app as tracker  # noqa: E402
os.chdir(_old)

U, V = "whatsapp:+910000000001", "whatsapp:+910000000002"


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.chdir(DATA)
    for name in ("expenses.xlsx", "balances.json", "budgets.json", "accounts.json", "limits.json",
                 "recurring.json", "loans.json", "targets.json", "prefs.json"):
        if os.path.exists(name):
            os.remove(name)
    for name in os.listdir("backups"):
        os.remove(os.path.join("backups", name))
    tracker.excel_handler.initialize_excel()


def say(text, who=U):
    with tracker.app.test_request_context("/webhook", method="POST"):
        parsed = tracker.message_parser.parse_message(text)
        return tracker.process_command(parsed["type"], parsed, text, who)


def left(who=U):
    return tracker.excel_handler.get_balance(who)


def test_budget_is_asked_first():
    for first in ("hi", "500", "summary"):
        assert "final budget" in say(first, who=f"whatsapp:{first}")
    say("hi")
    assert "final budget" in say("food")
    assert "Budget set: ₹50,000.00" in say("50,000")
    assert left() == 50000 and tracker.excel_handler.get_expense_count() == 0


def test_new_budget_asks_again():
    say("set balance 100")
    assert "final budget" in say("new budget")
    say("2k")
    assert left() == 2000
    assert "final budget" in say("reset")
    say("3000")
    assert left() == 3000


@pytest.mark.parametrize("text,kind,amount,category,description", [
    ("500", "expense", 500, "General", ""),
    ("500 food lunch", "expense", 500, "Food", "lunch"),
    ("₹500 food", "expense", 500, "Food", ""),
    ("rs 500 food", "expense", 500, "Food", ""),
    ("1,500 rent", "expense", 1500, "Rent", ""),
    ("food 500", "expense", 500, "Food", ""),
    ("spent 500 on food", "expense", 500, "Food", ""),
    ("debit 200 tea", "expense", 200, "Tea", ""),
    ("500 forgot wallet", "expense", 500, "Forgot", "wallet"),
    ("300 credit card bill", "expense", 300, "Credit", "card bill"),
    ("got 5000 salary", "income", 5000, "Salary", "salary"),
    ("Got 5000 Salary", "income", 5000, "Salary", "Salary"),
    ("+2000", "income", 2000, "Income", ""),
    ("credit 2000", "income", 2000, "Income", ""),
    ("5000 salary", "income", 5000, "Salary", "salary"),
    ("salary 5000", "income", 5000, "Salary", "salary"),
])
def test_parsing(text, kind, amount, category, description):
    p = tracker.message_parser.parse_message(text)
    assert (p["type"].value, p["amount"], p["category"], p["description"]) == (
        kind, amount, category, description)


@pytest.mark.parametrize("text,kind", [
    ("savings", "savings"), ("tips", "savings"), ("balance", "balance"),
    ("how much is my salary this month", "ai_chat"),
    ("what did i spend on 2 july", "ai_chat"),
    ("budgeting tips please", "ai_chat"),
    ("0", "unknown"), ("99999999", "unknown"),
])
def test_commands(text, kind):
    assert tracker.message_parser.parse_message(text)["type"].value == kind


def test_debit_credit_and_delete():
    say("set balance 10000")
    assert "Credit Recorded" in say("got 5000 salary")
    assert "Debit Recorded" in say("400 food")
    assert left() == 14600
    assert "Total Spent:* ₹400.00" in say("summary")
    assert "Credited:* ₹5,000.00" in say("monthly")
    say("delete")
    assert left() == 15000
    say("delete")
    assert left() == 10000


def test_zero_and_over_budget():
    say("set balance 100")
    say("100 food")
    assert "Budget left:* ₹0.00" in say("balance")
    assert "over budget" in say("1 tea")


def test_users_are_separate():
    say("set balance 100000", V)
    say("set balance 100")
    say("9000 rent", V)
    assert "Spent today:* ₹10.00" in say("10 tea")
    assert "nan" not in say("recent")


def test_old_rows_do_not_change_budget_on_delete():
    say("set balance 1000")
    tracker.excel_handler._save_json("balances.json", {
        U: {"amount": 500, "last_updated": "2999-01-01 00:00:00"}})
    tracker.excel_handler.add_expense(50, "Old", "", U)
    tracker.excel_handler._save_json("balances.json", {
        U: {"amount": 500, "set_at": "2999-01-01 00:00:00"}})
    say("delete")
    assert left() == 500


def test_simultaneous_messages():
    say("set balance 1000")
    with concurrent.futures.ThreadPoolExecutor(10) as pool:
        replies = list(pool.map(lambda _: say("10 tea"), range(20)))
    assert all("Debit Recorded" in r for r in replies)
    assert tracker.excel_handler.get_expense_count() == 20
    assert left() == 800


def test_damaged_file_is_restored():
    say("set balance 1000")
    say("10 tea")
    say("20 tea")  # the backup made here holds the first entry
    with open("expenses.xlsx", "wb") as fh:
        fh.write(b"junk")
    tracker.excel_handler.initialize_excel()
    assert tracker.excel_handler.get_expense_count() == 1
    assert any(".corrupt-" in n for n in os.listdir("."))


def test_private_endpoints():
    c = tracker.app.test_client()
    for path in ("/stats", "/dashboard", "/download", "/download?token=wrong"):
        assert c.get(path).status_code == 403
    assert c.post("/test", json={"body": "1"}).status_code == 403
    assert c.get("/stats?token=test-token").status_code == 200
    assert c.get("/download?token=test-token").status_code == 200


def test_export_link():
    say("set balance 1000")
    say("10 tea")
    link = say("export").split("\n")[-1].replace("http://localhost", "")
    c = tracker.app.test_client()
    assert c.get(link).status_code == 200
    assert c.get(link.replace("000001", "000002")).status_code == 403


def test_unsigned_webhook_is_rejected(monkeypatch):
    monkeypatch.setenv("SKIP_VALIDATION", "false")
    r = tracker.app.test_client().post("/webhook", data={"From": U, "Body": "delete"})
    assert r.status_code == 403


def test_bank_accounts():
    say("set balance 10000")
    say("account hdfc 20000")
    say("account sbi 1000")
    assert "HDFC:* ₹19,500.00" in say("500 food hdfc")
    assert "SBI:* ₹6,000.00" in say("got 5000 salary sbi")
    say("100 tea")
    assert "Total:* ₹25,500.00" in say("accounts")
    say("delete")
    say("delete")
    assert "SBI: ₹1,000.00" in say("accounts")
    assert left() == 9500


@pytest.mark.parametrize("text", [
    "otp is 123456", "my cvv 123", "500 card 4111 1111 1111 1111", "account 123456789012"])
def test_sensitive_text_is_not_saved(text):
    say("set balance 1000")
    assert "Not saved" in say(text)
    assert tracker.excel_handler.get_expense_count() == 0


def test_unknown_number_is_ignored(monkeypatch):
    monkeypatch.setenv("ALLOWED_NUMBERS", "+910000000001")
    sent = []
    monkeypatch.setattr(tracker, "send_whatsapp_message", lambda to, body: sent.append(to))
    c = tracker.app.test_client()
    c.post("/webhook", data={"From": V, "Body": "hi"})
    c.post("/webhook", data={"From": U, "Body": "hi"})
    assert sent == [U]


def ask(text, who=U):
    return tracker.respond(text, who, "https://example.test")


def tell(text):
    return ask(text)[0]


def test_limits_warn_and_edit():
    tell("set balance 10000")
    tell("limit food 1000")
    assert "Food is at 90%" in tell("900 food")
    assert "limit crossed" in tell("200 food")
    assert "₹200.00 → ₹50.00" in tell("edit 50")
    assert left() == 9050
    tell("edit category travel")
    assert "Travel" in tell("recent")


def test_past_entry_report_and_search():
    tell("set balance 1000")
    assert "Recorded for" in tell("yesterday 200 auto")
    assert "Debit: ₹200.00" in tell("report yesterday")
    assert "Nothing recorded" in tell("report today")
    assert "Debit: ₹200.00" in tell("yesterday")
    assert "1 entries, spent ₹200.00" in tell("search auto")
    assert "does not exist" in tell("report 31-02")
    assert left() == 800


def test_recurring_runs_once():
    tell("set balance 20000")
    day = tracker.features.today().day
    tell(f"every {day} 10000 rent")
    tell("balance")
    assert left() == 10000
    assert "rent" in tell("recurring")
    tell("stop recurring 1")
    assert "No recurring" in tell("recurring")


def test_loans_and_targets():
    tell("set balance 1000")
    assert "Rahul owes you ₹500.00" in tell("lent 500 rahul")
    assert "Settled" in tell("returned 500 rahul")
    assert "You owe Amit ₹300.00" in tell("borrowed 300 amit")
    assert left() == 1300
    tell("target 80000 laptop")
    assert "25%" in tell("saved 20000 laptop")


def test_chart_link_is_private():
    tell("set balance 1000")
    assert "Nothing to chart" in tell("chart")
    tell("100 food")
    link = ask("chart")[1].replace("https://example.test", "")
    client = tracker.app.test_client()
    response = client.get(link)
    assert response.status_code == 200 and response.data.startswith(b"\x89PNG")
    assert client.get(link.replace("000001", "000002")).status_code == 403


def test_reports_are_sent_once():
    tell("set balance 100")
    tell("daily report on")
    now = tracker.features.excel.get_current_timestamp().replace(hour=22)
    assert len(tracker.features.due_reports(now)) == 1
    assert tracker.features.due_reports(now) == []


class FakeModel:
    """Stands in for Gemini so the AI paths can be tested without a key."""
    enabled = True

    def __init__(self, command, language):
        self.command, self.language = command, language

    def understand(self, message, categories, media=None):
        return {"command": self.command, "language": self.language, "heard": "heard words"}

    def translate(self, reply, language):
        return f"[{language}] {reply}"


def test_hinglish_message_is_understood(monkeypatch):
    tell("set balance 1000")
    monkeypatch.setattr(tracker, "language_ai", FakeModel("200 food", "hinglish"))
    reply = tell("maine khane pe do sau kharch kiye")
    assert reply.startswith("[hinglish]") and "Debit Recorded" in reply
    assert left() == 800


def test_voice_note_is_recorded(monkeypatch):
    tell("set balance 1000")
    monkeypatch.setattr(tracker, "language_ai", FakeModel("150 auto", "hindi"))
    reply, _ = tracker.respond("", U, "https://example.test", media=(b"x", "audio/ogg"))
    assert "heard words" in reply and left() == 850


def test_translation_never_changes_numbers():
    real = tracker.LanguageAI(tracker.ai_analyzer)
    real._json = lambda contents: {"text": "बचा हुआ ₹999"}
    tracker.ai_analyzer.enabled = True
    try:
        assert real.translate("Left ₹500", "hindi") == "Left ₹500"
    finally:
        tracker.ai_analyzer.enabled = False


@pytest.mark.parametrize("text", ["set balance 20000", "budget 500", "limit food 100", "loans"])
def test_exact_commands_skip_the_ai(monkeypatch, text):
    tell("set balance 100")
    monkeypatch.setattr(tracker, "language_ai", FakeModel("reset", "english"))
    assert "final budget" not in tell(text)
