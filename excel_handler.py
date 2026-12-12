"""
Excel Handler Module for WhatsApp Expense Tracker
Manages all Excel file operations including creating, reading, and writing expense data.
"""

import io
import os
import glob
import json
import shutil
import threading
import functools
import logging
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

import pandas as pd
import pytz
from openpyxl import load_workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from openpyxl.utils import get_column_letter

logger = logging.getLogger(__name__)

# Define columns for the expense sheet
COLUMNS = [
    "Timestamp",
    "Date",
    "Month",
    "Day",
    "Time",
    "Amount",
    "Category",
    "Description",
    "User Phone",
    "Type",  # "expense" or "income"
    "Account",  # bank nickname, may be empty
]


# One lock for all file access, so simultaneous messages cannot corrupt data.
# This protects a single process only: run one server process.
_LOCK = threading.RLock()


def locked(method):
    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        with _LOCK:
            return method(*args, **kwargs)
    return wrapper


class ExcelHandler:
    """Handles all Excel file operations for expense tracking."""

    def __init__(self, file_path: str = "expenses.xlsx", backup_folder: str = "backups"):
        """
        Initialize the ExcelHandler.

        Args:
            file_path: Path to the Excel file
            backup_folder: Path to the backup folder
        """
        self.file_path = file_path
        self.backup_folder = backup_folder
        self.budget_file = "budgets.json"
        self.balance_file = "balances.json"
        self.account_file = "accounts.json"
        self.tz = pytz.timezone("Asia/Kolkata")  # Indian timezone for ₹ currency
        self._ensure_backup_folder()
        self.initialize_excel()

    def _ensure_backup_folder(self):
        """Create backup folder if it doesn't exist."""
        if not os.path.exists(self.backup_folder):
            os.makedirs(self.backup_folder)
            logger.info(f"Created backup folder: {self.backup_folder}")

    @locked
    def initialize_excel(self):
        """Create the Excel file if missing; never silently discard a damaged one."""
        if os.path.exists(self.file_path):
            try:
                df = pd.read_excel(self.file_path, sheet_name="Expenses")
                if set(COLUMNS) - set(df.columns):
                    self._save(df.reindex(columns=COLUMNS))
                return
            except PermissionError as e:
                logger.error(f"Close '{self.file_path}' in other programs: {e}")
                return
            except Exception as e:
                kept = f"{self.file_path}.corrupt-{datetime.now():%Y%m%d_%H%M%S}"
                os.replace(self.file_path, kept)
                logger.error(f"Excel file unreadable ({e}). Kept a copy at {kept}")
                pattern = os.path.join(self.backup_folder, "expenses_backup_*.xlsx")
                for backup in sorted(glob.glob(pattern), reverse=True):
                    try:
                        pd.read_excel(backup, sheet_name="Expenses")
                    except Exception:
                        continue
                    shutil.copy2(backup, self.file_path)
                    logger.warning(f"Restored from backup {backup}")
                    return
        self._save(pd.DataFrame(columns=COLUMNS))

    def _save(self, df):
        """Write to a temporary file, then swap it in, so a crash cannot truncate data."""
        tmp = self.file_path + ".tmp.xlsx"
        df.to_excel(tmp, index=False, sheet_name="Expenses")
        self._format_workbook(tmp)
        os.replace(tmp, self.file_path)

    def _read(self):
        """All rows. Rows written before the Type column existed count as debits."""
        df = pd.read_excel(self.file_path, sheet_name="Expenses").reindex(columns=COLUMNS)
        df["Type"] = df["Type"].astype(object).fillna("expense")
        for col in ("Description", "Category", "Date", "Month", "User Phone", "Account"):
            df[col] = df[col].astype(object).fillna("").astype(str)
        return df

    def _load_json(self, path):
        if not os.path.exists(path):
            return {}
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def _save_json(self, path, data):
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(path + ".tmp", path)

    def _format_workbook(self, path):
        """Apply formatting to the Excel workbook for better readability."""
        try:
            wb = load_workbook(path)
            ws = wb["Expenses"]

            # Define styles
            header_font = Font(bold=True, color="FFFFFF", size=11)
            header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
            header_alignment = Alignment(horizontal="center", vertical="center")
            thin_border = Border(
                left=Side(style="thin"),
                right=Side(style="thin"),
                top=Side(style="thin"),
                bottom=Side(style="thin"),
            )

            # Format headers
            for col_idx, column in enumerate(COLUMNS, 1):
                cell = ws.cell(row=1, column=col_idx)
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = header_alignment
                cell.border = thin_border

            # Set column widths
            column_widths = {
                "A": 20,  # Timestamp
                "B": 12,  # Date
                "C": 15,  # Month
                "D": 6,   # Day
                "E": 8,   # Time
                "F": 12,  # Amount
                "G": 15,  # Category
                "H": 25,  # Description
                "I": 18,  # User Phone
            }
            for col_letter, width in column_widths.items():
                ws.column_dimensions[col_letter].width = width

            # Format amount column as number
            for row in range(2, ws.max_row + 1):
                ws.cell(row=row, column=6).number_format = "#,##0.00"
                for col in range(1, len(COLUMNS) + 1):
                    ws.cell(row=row, column=col).border = thin_border

            wb.save(path)
            logger.debug("Applied formatting to Excel workbook")
        except Exception as e:
            logger.error(f"Error formatting workbook: {e}")

    def get_current_timestamp(self) -> datetime:
        """Get current timestamp in the configured timezone."""
        return datetime.now(self.tz)

    def format_timestamp(self, dt: Optional[datetime] = None) -> Dict[str, str]:
        """
        Format a datetime object into various string formats.

        Args:
            dt: Datetime object to format (defaults to current time)

        Returns:
            Dictionary with formatted date/time strings
        """
        if dt is None:
            dt = self.get_current_timestamp()

        return {
            "timestamp": dt.strftime("%Y-%m-%d %H:%M:%S"),
            "date": dt.strftime("%Y-%m-%d"),
            "month": dt.strftime("%B"),
            "day": dt.strftime("%d"),
            "time": dt.strftime("%H:%M"),
        }

    @locked
    def _add(self, kind, amount, category, description, phone, account="", on=None) -> bool:
        try:
            self._create_backup()
            df = self._read()
            t = self.format_timestamp()
            if on:  # Date is when it happened; Timestamp stays when it was recorded
                t.update(date=on.isoformat(), month=on.strftime("%B"), day=on.strftime("%d"))
            row = [t["timestamp"], t["date"], t["month"], t["day"], t["time"],
                   amount, category.title(), description, phone, kind, account]
            new = pd.DataFrame([row], columns=COLUMNS)
            self._save(new if df.empty else pd.concat([df, new], ignore_index=True))
            self._adjust_balance(phone, amount if kind == "income" else -amount)
            return True
        except Exception as e:
            logger.error(f"Error adding {kind}: {e}")
            return False

    def add_expense(self, amount: float, category: str = "General",
                    description: str = "", phone: str = "",
                    account: str = "", on=None) -> bool:
        """Record a debit."""
        return self._add("expense", amount, category, description, phone, account, on)

    def add_income(self, amount: float, category: str = "Income",
                   description: str = "", phone: str = "",
                    account: str = "", on=None) -> bool:
        """Record a credit."""
        return self._add("income", amount, category, description, phone, account, on)

    def _adjust_balance(self, phone: str, change: float):
        balances = self._load_json(self.balance_file)
        data = balances.get(phone, {})
        if "amount" not in data:
            return  # budget not set yet
        data.setdefault("set_at", data.get("last_updated", ""))
        data["amount"] = round(data["amount"] + change, 2)
        data["last_updated"] = self.format_timestamp()["timestamp"]
        self._save_json(self.balance_file, balances)

    def _user_rows(self, phone: Optional[str], kind: Optional[str] = "expense"):
        df = self._read()
        if phone:
            df = df[df["User Phone"] == phone]
        return df[df["Type"] == kind] if kind else df

    @locked
    def get_today_total(self, phone: Optional[str] = None, kind: str = "expense") -> float:
        try:
            df = self._user_rows(phone, kind)
            today = self.get_current_timestamp().strftime("%Y-%m-%d")
            return float(df.loc[df["Date"] == today, "Amount"].sum())
        except Exception as e:
            logger.error(f"Error getting today's total: {e}")
            return 0.0

    @locked
    def get_monthly_total(self, phone: Optional[str] = None, kind: str = "expense") -> float:
        try:
            df = self._user_rows(phone, kind)
            month = self.get_current_timestamp().strftime("%Y-%m")
            return float(df.loc[df["Date"].str.startswith(month), "Amount"].sum())
        except Exception as e:
            logger.error(f"Error getting monthly total: {e}")
            return 0.0

    @locked
    def get_category_summary(self, phone: Optional[str] = None, days: int = 30,
                             since: Optional[str] = None) -> Dict[str, float]:
        """Debit totals by category, since a date or over the last `days` days."""
        try:
            df = self._user_rows(phone)
            since = since or (self.get_current_timestamp() - timedelta(days=days)).strftime("%Y-%m-%d")
            totals = df[df["Date"] >= since].groupby("Category")["Amount"].sum().to_dict()
            return dict(sorted(totals.items(), key=lambda x: x[1], reverse=True))
        except Exception as e:
            logger.error(f"Error getting category summary: {e}")
            return {}

    @locked
    def get_recent_expenses(self, phone: str, limit: int = 5) -> List[Dict[str, Any]]:
        """Latest entries of one user, debits and credits."""
        try:
            df = self._read()
            return df[df["User Phone"] == phone].tail(limit).to_dict("records")
        except Exception as e:
            logger.error(f"Error getting recent entries: {e}")
            return []

    @locked
    def delete_last_expense(self, phone: str) -> bool:
        """Delete the user's latest entry and reverse its effect on the budget left."""
        try:
            df = self._read()
            mine = df[df["User Phone"] == phone]
            if mine.empty:
                return False
            self._create_backup()
            row = mine.iloc[-1]
            data = self._load_json(self.balance_file).get(phone, {})
            self._save(df.drop(mine.index[-1]))
            # Entries older than the current budget were never counted against it
            if str(row["Timestamp"]) >= data.get("set_at", data.get("last_updated", "")):
                amount = float(row["Amount"])
                self._adjust_balance(phone, -amount if row["Type"] == "income" else amount)
            return True
        except Exception as e:
            logger.error(f"Error deleting last entry: {e}")
            return False

    @locked
    def edit_last(self, phone: str, amount: float = None, category: str = None):
        """Change the user's latest entry. Returns the old row, or None."""
        df = self._read()
        mine = df[df["User Phone"] == phone]
        if mine.empty:
            return None
        self._create_backup()
        index, old = mine.index[-1], mine.iloc[-1].to_dict()
        if category:
            df.loc[index, "Category"] = category
        if amount is not None:
            df["Amount"] = df["Amount"].astype(float)
            df.loc[index, "Amount"] = amount
        self._save(df)
        data = self._load_json(self.balance_file).get(phone, {})
        counted = str(old["Timestamp"]) >= data.get("set_at", data.get("last_updated", ""))
        if amount is not None and counted:
            change = amount - float(old["Amount"])
            self._adjust_balance(phone, change if old["Type"] == "income" else -change)
        return old

    @locked
    def export_user(self, phone: str) -> bytes:
        """An Excel file containing only this user's rows."""
        buf = io.BytesIO()
        df = self._read()
        df[df["User Phone"] == phone].to_excel(buf, index=False, sheet_name="Expenses")
        return buf.getvalue()

    def _create_backup(self):
        """Create a backup of the Excel file before modifications."""
        try:
            if os.path.exists(self.file_path):
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                backup_name = f"expenses_backup_{timestamp}.xlsx"
                backup_path = os.path.join(self.backup_folder, backup_name)
                shutil.copy2(self.file_path, backup_path)
                logger.debug(f"Created backup: {backup_path}")

                # Clean up old backups (keep last 30)
                self._cleanup_old_backups()

        except Exception as e:
            logger.error(f"Error creating backup: {e}")

    def _cleanup_old_backups(self, keep_count: int = 30):
        """Remove old backup files, keeping only the most recent ones."""
        try:
            backups = sorted(
                [
                    f
                    for f in os.listdir(self.backup_folder)
                    if f.startswith("expenses_backup_") and f.endswith(".xlsx")
                ]
            )

            if len(backups) > keep_count:
                for backup in backups[: len(backups) - keep_count]:
                    os.remove(os.path.join(self.backup_folder, backup))
                    logger.debug(f"Removed old backup: {backup}")

        except Exception as e:
            logger.error(f"Error cleaning up backups: {e}")

    @locked
    def get_expense_count(self, phone: Optional[str] = None) -> int:
        try:
            return len(self._user_rows(phone, None))
        except Exception as e:
            logger.error(f"Error getting entry count: {e}")
            return 0

    @locked
    def get_budget(self, phone: str) -> Optional[float]:
        """Monthly spending limit, or None."""
        return self._load_json(self.budget_file).get(phone)

    @locked
    def set_budget(self, phone: str, amount: float) -> bool:
        budgets = self._load_json(self.budget_file)
        budgets[phone] = amount
        self._save_json(self.budget_file, budgets)
        return True

    @locked
    def get_balance(self, phone: str) -> Optional[float]:
        """Budget left, or None if the user has not set one."""
        return self._load_json(self.balance_file).get(phone, {}).get("amount")

    @locked
    def set_balance(self, phone: str, amount: float) -> bool:
        balances = self._load_json(self.balance_file)
        now = self.format_timestamp()["timestamp"]
        balances[phone] = {"amount": amount, "set_at": now, "last_updated": now}
        self._save_json(self.balance_file, balances)
        return True

    @locked
    def set_awaiting_budget(self, phone: str):
        balances = self._load_json(self.balance_file)
        balances.setdefault(phone, {})["awaiting"] = True
        self._save_json(self.balance_file, balances)

    @locked
    def is_awaiting_budget(self, phone: str) -> bool:
        return bool(self._load_json(self.balance_file).get(phone, {}).get("awaiting"))

    @locked
    def set_account(self, phone: str, account: str, amount: float):
        data = self._load_json(self.account_file)
        data.setdefault(phone, {})[account] = {
            "opening": amount, "set_at": self.format_timestamp()["timestamp"]}
        self._save_json(self.account_file, data)

    @locked
    def get_accounts(self, phone: str) -> Dict[str, float]:
        """Balance of each account: opening amount plus entries made since it was set."""
        rows = self._user_rows(phone, None)
        result = {}
        for name, info in self._load_json(self.account_file).get(phone, {}).items():
            mine = rows[(rows["Account"] == name) & (rows["Timestamp"].astype(str) >= info["set_at"])]
            sign = mine["Type"].map({"income": 1, "expense": -1})
            result[name] = round(info["opening"] + float((mine["Amount"] * sign).sum()), 2)
        return result
