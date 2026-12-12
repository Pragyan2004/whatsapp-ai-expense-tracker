"""
Report Generator Module for WhatsApp Expense Tracker
Generates formatted reports for daily, monthly, and category-wise expense summaries.
"""

import logging
from datetime import datetime
from typing import Optional, Dict, List, Any

import pytz

from excel_handler import ExcelHandler

logger = logging.getLogger(__name__)


class ReportGenerator:
    """Generates formatted expense reports."""

    def __init__(self, excel_handler: ExcelHandler):
        """
        Initialize the ReportGenerator.

        Args:
            excel_handler: ExcelHandler instance for data access
        """
        self.excel_handler = excel_handler
        self.tz = pytz.timezone("Asia/Kolkata")

    def get_daily_summary(self, phone: Optional[str] = None) -> str:
        """
        Generate daily expense summary.

        Args:
            phone: Optional phone number to filter by

        Returns:
            Formatted daily summary string
        """
        try:
            total = self.excel_handler.get_today_total(phone)
            now = datetime.now(self.tz)
            date_str = now.strftime("%Y-%m-%d")

            # Get category breakdown for today
            category_summary = self.excel_handler.get_category_summary(phone, days=0)

            # Get recent expenses
            recent = self.excel_handler.get_recent_expenses(phone or "", limit=5)

            report = f"📊 *Daily Expense Summary*\n"
            report += f"📅 Date: {date_str}\n\n"

            credit = self.excel_handler.get_today_total(phone, "income")
            if credit:
                report += f"➕ *Credited:* ₹{credit:,.2f}\n"

            if total > 0:
                report += f"💰 *Total Spent:* ₹{total:,.2f}\n"

                # Add category breakdown if available
                if category_summary:
                    report += "\n📂 *Category Breakdown:*\n"
                    for category, amount in list(category_summary.items())[:5]:
                        percentage = (amount / total) * 100
                        report += f"• {category}: ₹{amount:,.2f} ({percentage:.0f}%)\n"

                # Add recent expenses
                if recent:
                    report += "\n📝 *Recent Entries:*\n"
                    for expense in recent[-3:]:
                        report += (
                            f"• {'+' if expense['Type'] == 'income' else '-'}₹{expense.get('Amount', 0):,.2f} - "
                            f"{expense.get('Category', 'N/A')} "
                            f"({expense.get('Time', 'N/A')})\n"
                        )
            else:
                report += "✅ No expenses recorded today.\n"

            return report

        except Exception as e:
            logger.error(f"Error generating daily summary: {e}")
            return "❌ Error generating daily summary. Please try again."

    def get_monthly_summary(self, phone: Optional[str] = None) -> str:
        """
        Generate monthly expense summary.

        Args:
            phone: Optional phone number to filter by

        Returns:
            Formatted monthly summary string
        """
        try:
            total = self.excel_handler.get_monthly_total(phone)
            now = datetime.now(self.tz)
            month_str = now.strftime("%B %Y")

            # Get category breakdown for the month
            category_summary = self.excel_handler.get_category_summary(phone, since=now.strftime("%Y-%m-01"))

            report = f"📊 *Monthly Expense Summary*\n"
            report += f"📅 Month: {month_str}\n\n"

            credit = self.excel_handler.get_monthly_total(phone, "income")
            if credit:
                report += f"➕ *Credited:* ₹{credit:,.2f}\n"

            if total > 0:
                report += f"💰 *Total Spent:* ₹{total:,.2f}\n"
                report += f"📈 *Daily Average:* ₹{total / now.day:,.2f}\n"

                # Add category breakdown
                if category_summary:
                    report += "\n📂 *Category Breakdown:*\n"
                    for category, amount in list(category_summary.items())[:7]:
                        percentage = (amount / total) * 100
                        bar = self._create_progress_bar(percentage)
                        report += f"• {category}: ₹{amount:,.2f} {bar}\n"

                # Get expense count
                count = self.excel_handler.get_expense_count(phone)
                report += f"\n📊 *Total Transactions:* {count}\n"
            else:
                report += "✅ No expenses recorded this month.\n"

            return report

        except Exception as e:
            logger.error(f"Error generating monthly summary: {e}")
            return "❌ Error generating monthly summary. Please try again."

    def get_category_report(self, phone: Optional[str] = None) -> str:
        """
        Generate category-wise expense breakdown.

        Args:
            phone: Optional phone number to filter by

        Returns:
            Formatted category report string
        """
        try:
            category_summary = self.excel_handler.get_category_summary(phone, days=30)
            total = sum(category_summary.values())

            report = f"📂 *Category-wise Spending*\n"
            report += f"📅 Last 30 Days\n\n"

            if total > 0:
                report += f"💰 *Total:* ₹{total:,.2f}\n\n"

                # Add detailed breakdown
                for category, amount in category_summary.items():
                    percentage = (amount / total) * 100
                    bar = self._create_progress_bar(percentage)
                    report += f"*{category}*\n"
                    report += f"  ₹{amount:,.2f} ({percentage:.1f}%)\n"
                    report += f"  {bar}\n\n"

                # Add top spending category
                if category_summary:
                    top_category = list(category_summary.keys())[0]
                    report += f"🏆 *Top Category:* {top_category}\n"
            else:
                report += "✅ No expenses recorded in the last 30 days.\n"

            return report

        except Exception as e:
            logger.error(f"Error generating category report: {e}")
            return "❌ Error generating category report. Please try again."

    def get_recent_expenses_report(self, phone: str) -> str:
        """Last 5 entries, debits and credits."""
        recent = self.excel_handler.get_recent_expenses(phone, limit=5)
        if not recent:
            return "📝 *Recent Entries*\n\n✅ Nothing recorded yet."
        report = "📝 *Recent Entries*\n\n"
        for i, e in enumerate(reversed(recent), 1):
            sign = "+" if e["Type"] == "income" else "-"
            report += f"{i}. {sign}₹{e['Amount']:,.2f} - {e['Category']}\n"
            report += f"   📅 {e['Date']} at {e['Time']}\n"
            if e["Description"]:
                report += f"   📝 {e['Description']}\n"
        return report

    def get_expense_confirmation(self, amount: float, category: str, description: str = "",
                                 phone: str = "", kind: str = "expense") -> str:
        """Confirmation for a recorded debit or credit."""
        now = datetime.now(self.tz)
        title = "Credit" if kind == "income" else "Debit"
        text = f"✅ *{title} Recorded!*\n\n"
        text += f"💰 Amount: ₹{amount:,.2f}\n📂 Category: {category}\n"
        if description:
            text += f"📝 Description: {description}\n"
        text += f"📅 {now:%Y-%m-%d %H:%M}\n"
        text += f"\n📊 *Spent today:* ₹{self.excel_handler.get_today_total(phone):,.2f}"
        left = self.excel_handler.get_balance(phone)
        if left is not None:
            text += f"\n🏦 *Budget left:* ₹{left:,.2f}"
            if left < 0:
                text += "\n⚠️ *You are over budget!*"
        return text

    def get_delete_confirmation(self, deleted: Optional[Dict] = None) -> str:
        if not deleted:
            return "🗑️ *Last Entry Deleted*"
        kind = "credit" if deleted["Type"] == "income" else "debit"
        return (f"🗑️ *Last Entry Deleted*\n\n"
                f"Removed {kind}: ₹{deleted['Amount']:,.2f} - {deleted['Category']}")

    def _create_progress_bar(self, percentage: float, length: int = 10) -> str:
        """
        Create a visual progress bar.

        Args:
            percentage: Percentage value (0-100)
            length: Length of the bar

        Returns:
            Progress bar string using Unicode characters
        """
        filled = int(length * percentage / 100)
        empty = length - filled
        bar = "█" * filled + "░" * empty
        return bar

    def format_currency(self, amount: float) -> str:
        """
        Format amount as Indian Rupee currency.

        Args:
            amount: Amount to format

        Returns:
            Formatted currency string
        """
        return f"₹{amount:,.2f}"

    def get_welcome_message(self) -> str:
        """
        Get the welcome message for new users.

        Returns:
            Welcome message string
        """
        return """👋 *Welcome to WhatsApp Expense Tracker!*

I help you track your expenses easily via WhatsApp.

*Quick Start:*
• Send any amount to record an expense
• Example: `500 food lunch`

*Commands:*
• `help` - See all commands
• `summary` - Today's expenses
• `monthly` - Monthly report

Send any amount to get started! 💰"""
