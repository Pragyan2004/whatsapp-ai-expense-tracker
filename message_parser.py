"""
Message Parser Module for WhatsApp Expense Tracker
Handles parsing of incoming WhatsApp messages to extract expense data and commands.
"""

import re
import logging
from typing import Optional, Tuple, Dict, Any
from enum import Enum

logger = logging.getLogger(__name__)


class CommandType(Enum):
    """Enumeration of supported command types."""
    EXPENSE = "expense"
    INCOME = "income"
    SUMMARY = "summary"
    MONTHLY = "monthly"
    CATEGORY = "category"
    RECENT = "recent"
    DELETE = "delete"
    EXPORT = "export"
    BUDGET = "budget"
    BALANCE = "balance"
    SET_BALANCE = "set_balance"
    ANALYZE = "analyze"
    SAVINGS = "savings"
    PREDICT = "predict"
    GOAL = "goal"
    AI_CHAT = "ai_chat"
    HELP = "help"
    RESET = "reset"
    ACCOUNTS = "accounts"
    SET_ACCOUNT = "set_account"
    UNKNOWN = "unknown"


# Predefined categories with common keywords
CATEGORY_KEYWORDS = {
    "Food": ["food", "lunch", "dinner", "breakfast", "meal", "snack", "tea", "coffee", "restaurant", "cafe"],
    "Transport": ["transport", "taxi", "uber", "ola", "bus", "metro", "fuel", "petrol", "diesel", "auto", "ride"],
    "Shopping": ["shopping", "clothes", "shirt", "pants", "shoes", "market", "store", "mall"],
    "Bills": ["bill", "electricity", "water", "gas", "phone", "mobile", "internet", "wifi", "recharge"],
    "Entertainment": ["movie", "game", "fun", "party", "netflix", "spotify", "entertainment", "show"],
    "Health": ["medicine", "doctor", "hospital", "health", "pharmacy", "gym", "medical"],
    "Education": ["book", "course", "education", "tuition", "school", "college", "learning"],
    "Grocery": ["grocery", "vegetable", "fruit", "milk", "bread", "rice", "dal"],
    "Rent": ["rent", "house", "flat", "apartment"],
    "Other": ["other", "misc", "miscellaneous"],
}


AMOUNT = r"(?:₹|\$|rs\.?|inr)?\s*(\d+(?:\.\d{1,2})?)(?:\s*(?:rs|inr|/-))?"
DEBIT_VERBS = {"spent", "spend", "paid", "pay", "debit", "debited", "bought"}
CREDIT_VERBS = {"got", "received", "income", "earned", "salary", "credit", "credited",
                "deposited", "deposit", "refund"}
# Words that mean "money in" when they follow the amount ("5000 salary")
CREDIT_AFTER = CREDIT_VERBS - {"got", "deposit"}
QUESTION_WORDS = {"how", "what", "why", "when", "where", "which", "who", "can", "could",
                  "should", "do", "does", "did", "am", "is", "are", "will", "would",
                  "show", "tell", "give"}
MAX_AMOUNT = 10000000  # 1 crore
# Bank nicknames recognised in a message. Never account or card numbers.
ACCOUNTS = ("hdfc", "sbi", "icici", "axis", "kotak", "pnb", "canara", "idfc",
            "indusind", "paytm", "cash")


def normalize(message: str) -> str:
    """Trim and drop thousands separators (1,500 -> 1500, 1,00,000 -> 100000)."""
    return re.sub(r"(?<=\d),(?=\d)", "", (message or "").strip())


class MessageParser:
    """Parses incoming WhatsApp messages for expense tracking."""

    EXACT = {
        CommandType.SUMMARY: ["summary", "total", "today", "daily", "today total"],
        CommandType.MONTHLY: ["monthly", "month", "this month"],
        CommandType.CATEGORY: ["category", "categories", "breakdown"],
        CommandType.RECENT: ["recent", "last", "history"],
        CommandType.DELETE: ["delete", "undo", "remove"],
        CommandType.EXPORT: ["export", "excel", "sheet", "download", "file"],
        CommandType.BALANCE: ["balance", "bal", "bank", "wallet", "money"],
        CommandType.ANALYZE: ["analyze", "analysis", "insights"],
        CommandType.SAVINGS: ["savings", "save", "tips", "save money"],
        CommandType.PREDICT: ["predict", "prediction", "forecast", "month end"],
        CommandType.RESET: ["reset", "start", "restart", "new budget", "reset budget", "final budget"],
        CommandType.ACCOUNTS: ["accounts", "banks", "my accounts"],
        CommandType.HELP: ["help", "commands", "?", "hi", "hello"],
    }

    def parse_message(self, message: str) -> Dict[str, Any]:
        """Parse a message into {type, amount, category, description}."""
        text = normalize(message)
        lower = text.lower()
        if not lower:
            return {"type": CommandType.UNKNOWN}

        for command, words in self.EXACT.items():
            if lower in words:
                return {"type": command}

        # "set balance 500", "setbal 500", "balance 500", "final budget 500"
        m = re.match(rf"^(?:set\s*balance|setbal|balance|final budget|new budget)\s*{AMOUNT}$", lower)
        if m:
            return {"type": CommandType.SET_BALANCE, "amount": float(m.group(1))}
        if re.match(r"^(?:set\s*balance|setbal)\b", lower):
            return {"type": CommandType.SET_BALANCE}
        # monthly spending limit: "budget" or "budget 10000"
        if re.match(rf"^(?:set\s+)?budget(?:\s+{AMOUNT})?$", lower):
            return {"type": CommandType.BUDGET}
        if re.match(r"^goal\b", lower):
            return {"type": CommandType.GOAL}

        # opening balance of one account: "account hdfc 20000"
        m = re.match(rf"^(?:set\s+)?(?:account|bank)\s+([a-z]+)\s+{AMOUNT}$", lower)
        if m and m.group(1) in ACCOUNTS:
            return {"type": CommandType.SET_ACCOUNT, "account": m.group(1),
                    "amount": float(m.group(2))}

        # take the account name out, then parse the rest as usual
        words = text.split()
        account = next((w.lower() for w in words if w.lower() in ACCOUNTS), "")
        if account:
            words.remove(next(w for w in words if w.lower() == account))
        parsed = self._parse_transaction(" ".join(words)) if words else None
        if parsed:
            parsed["account"] = account
            return parsed

        if len(lower.split()) > 1 and not lower[0].isdigit():
            return {"type": CommandType.AI_CHAT}
        return {"type": CommandType.UNKNOWN}

    def _parse_transaction(self, text: str) -> Optional[Dict[str, Any]]:
        """Parse a debit or credit. Returns None if the message is not one."""
        lower = text.lower()
        if lower.endswith("?") or lower.split()[0] in QUESTION_WORDS:
            return None

        kind = None
        if text[0] in "+-":
            kind = CommandType.INCOME if text[0] == "+" else CommandType.EXPENSE
            text = text[1:].strip()
            if not text:
                return None

        first, _, others = text.partition(" ")
        verb = first.lower()
        source = ""
        if verb in DEBIT_VERBS | CREDIT_VERBS and others:
            kind = kind or (CommandType.INCOME if verb in CREDIT_VERBS else CommandType.EXPENSE)
            if verb in ("salary", "refund"):
                source = verb
            text = others.strip()

        m = re.match(rf"^{AMOUNT}(?:\s+(.*))?$", text, re.I)
        if m:
            amount, rest = m.group(1), (m.group(2) or "")
        else:
            # amount at the end: "food 500", "got salary 5000"
            m = re.match(rf"^(\D+?)\s+{AMOUNT}$", text, re.I)
            if not m or len(m.group(1).split()) > 3:
                return None
            rest, amount = m.group(1), m.group(2)

        amount = self._parse_amount(amount)
        if amount is None:
            return None

        words = f"{source} {rest}".split()
        if words and words[0].lower() in ("on", "for", "from", "as"):
            words = words[1:]
        lowered = [w.lower() for w in words]

        if kind is None:
            is_credit = any(
                w in CREDIT_AFTER and not (w == "credit" and lowered[i + 1:i + 2] == ["card"])
                for i, w in enumerate(lowered)
            )
            kind = CommandType.INCOME if is_credit else CommandType.EXPENSE

        if kind == CommandType.INCOME:
            found = [w for w in lowered if w in ("salary", "refund")]
            category = found[0].title() if found else "Income"
            description = " ".join(words)
        else:
            category = words[0].title() if words else "General"
            description = " ".join(words[1:])
        return {"type": kind, "amount": amount, "category": category, "description": description}

    def _parse_amount(self, amount_str: str) -> Optional[float]:
        try:
            amount = round(float(amount_str), 2)
        except (ValueError, TypeError):
            return None
        return amount if 0 < amount <= MAX_AMOUNT else None

    def get_help_message(self) -> str:
        """Help text listing all commands."""
        return """📱 *Expense Tracker - Help*

*Money out (debit):*
• `500` or `500 food lunch`
• `food 500`, `spent 500 on food`, `debit 500 rent`

*Money in (credit):*
• `+5000` or `got 5000 salary`
• `credit 2000`, `received 2000`, `5000 salary`

*Your budget:*
• `balance` - Budget left
• `reset` or `new budget` - Change your budget
• `set balance 50000` - Set it directly
• `budget 10000` - Optional monthly spending limit
• `budget` - Check the monthly limit

*Bank accounts:*
• `500 food hdfc`, `+5000 sbi` - Tag an entry
• `account hdfc 20000` - Set that account's balance
• `accounts` - See all balances

*Reports:*
• `summary` - Today
• `monthly` - This month
• `category` - By category
• `recent` - Last 5 entries
• `export` - Download Excel
• `delete` - Undo last entry

*More:*
• `limit food 5000`, `limits`
• `edit 450`, `edit category travel`
• `yesterday 200 auto`
• `report last week`, `report march`
• `search coffee`
• `every 5 10000 rent`, `recurring`
• `lent 500 rahul`, `borrowed 300 amit`, `loans`
• `target 80000 laptop`, `saved 5000 laptop`
• `chart`
• `daily report on`, `monthly report on`
• `language hindi` / `hinglish` / `english`
• Send a voice note or receipt photo

*AI:*
• `analyze`, `savings`, `predict`
• `goal save 50000`
• Or just ask a question"""

    def get_error_message(self, error_type: str = "general") -> str:
        return ("❌ I didn't understand that.\\n"
                "Debit: `500 food lunch`\\nCredit: `got 5000 salary`\\nSend `help` for more.")
