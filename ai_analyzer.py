"""
AI Analyzer Module for WhatsApp Expense Tracker
Uses Google Gemini AI to analyze expenses and provide financial insights.
"""

import os
import calendar
import logging
import contextvars
from datetime import datetime
from typing import Optional, Dict, List, Any

import pytz
from google import genai

from excel_handler import ExcelHandler

logger = logging.getLogger(__name__)

# Set per message: the language to answer in, and whether the model wrote the reply
reply_language = contextvars.ContextVar("reply_language", default="English")
model_replied = contextvars.ContextVar("model_replied", default=False)
extra_context = contextvars.ContextVar("extra_context", default="")


class AIAnalyzer:
    """AI-powered expense analyzer using Google Gemini."""

    def __init__(self, excel_handler: ExcelHandler):
        """
        Initialize the AI Analyzer.

        Args:
            excel_handler: ExcelHandler instance for data access
        """
        self.excel_handler = excel_handler
        self.tz = pytz.timezone("Asia/Kolkata")

        # Configure Gemini
        api_key = os.getenv("GEMINI_API_KEY")
        model_name = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

        if api_key:
            self.client = genai.Client(api_key=api_key)
            self.model_name = model_name
            self.enabled = True
            logger.info(f"Gemini AI initialized with model: {model_name}")
        else:
            self.client = None
            self.enabled = False
            logger.warning("GEMINI_API_KEY not set. AI features disabled.")

    def _generate(self, prompt: str) -> str:
        """Generate content using Gemini."""
        response = self.client.models.generate_content(
            model=self.model_name,
            contents=f"{prompt}\n\n{extra_context.get()}\nAnswer in {reply_language.get()}.",
        )
        model_replied.set(True)
        return response.text

    def _get_expense_context(self, phone: str, days: int = 30) -> str:
        """
        Build expense context string for AI analysis.

        Args:
            phone: User's phone number
            days: Number of days to include

        Returns:
            Formatted expense context string
        """
        try:
            # Get expense data
            category_summary = self.excel_handler.get_category_summary(phone, days=days)
            monthly_total = self.excel_handler.get_monthly_total(phone)
            today_total = self.excel_handler.get_today_total(phone)
            recent_expenses = self.excel_handler.get_recent_expenses(phone, limit=10)

            # Get budget
            budget = self.excel_handler.get_budget(phone)

            context = f"=== EXPENSE DATA (Last {days} days) ===\n"
            context += f"Today's Total: ₹{today_total:,.2f}\n"
            context += f"Monthly Total: ₹{monthly_total:,.2f}\n"

            if budget:
                context += f"Monthly Budget: ₹{budget:,.2f}\n"
                context += f"Budget Used: {(monthly_total/budget)*100:.1f}%\n"
                context += f"Remaining: ₹{budget - monthly_total:,.2f}\n"

            left = self.excel_handler.get_balance(phone)
            if left is not None:
                context += f"Budget left overall: ₹{left:,.2f}\n"
            context += f"Credited this month: ₹{self.excel_handler.get_monthly_total(phone, 'income'):,.2f}\n"

            context += "\nCategory Breakdown:\n"
            for category, amount in category_summary.items():
                percentage = (amount / monthly_total * 100) if monthly_total > 0 else 0
                context += f"- {category}: ₹{amount:,.2f} ({percentage:.1f}%)\n"

            context += "\nRecent Transactions:\n"
            for exp in recent_expenses[-5:]:
                context += f"- {'credit' if exp['Type'] == 'income' else 'debit'} ₹{exp.get('Amount', 0):,.2f} | {exp.get('Category', 'N/A')} | {exp.get('Description', 'N/A')}\n"

            return context

        except Exception as e:
            logger.error(f"Error building expense context: {e}")
            return "No expense data available."

    def analyze_spending(self, phone: str) -> str:
        """
        Analyze spending patterns and provide insights.

        Args:
            phone: User's phone number

        Returns:
            AI-generated analysis
        """
        if not self.enabled:
            return "AI features require Gemini API key. Set GEMINI_API_KEY in .env"

        try:
            context = self._get_expense_context(phone, days=30)

            prompt = f"""You are a friendly financial advisor AI. Analyze this expense data and provide insights.

{context}

Provide a concise analysis with:
1. Top 3 spending categories
2. Unusual or high spending patterns
3. One specific tip to save money this month

Keep response under 150 words. Use emojis. Be encouraging."""

            return self._generate(prompt)

        except Exception as e:
            logger.error(f"Error analyzing spending: {e}")
            return "Error analyzing expenses. Please try again."

    def get_savings_tips(self, phone: str) -> str:
        """
        Get personalized savings tips based on spending.

        Args:
            phone: User's phone number

        Returns:
            AI-generated savings tips
        """
        if not self.enabled:
            return "AI features require Gemini API key."

        try:
            context = self._get_expense_context(phone, days=30)

            prompt = f"""You are a savings expert. Based on this expense data, give 3 practical savings tips.

{context}

Rules:
- Be specific to their spending patterns
- Give actionable advice (e.g., "Switch to X to save ₹Y")
- Include estimated savings amount for each tip
- Keep under 150 words
- Use emojis"""

            return self._generate(prompt)

        except Exception as e:
            logger.error(f"Error getting savings tips: {e}")
            return "Error generating tips. Please try again."

    def set_financial_goal(self, phone: str, goal: str) -> str:
        """
        Help set and track a financial goal.

        Args:
            phone: User's phone number
            goal: Goal description (e.g., "save 50000 for emergency fund")

        Returns:
            AI response with goal plan
        """
        if not self.enabled:
            return "AI features require Gemini API key."

        try:
            context = self._get_expense_context(phone, days=30)

            prompt = f"""You are a financial goal planner. Create a plan to achieve this goal.

GOAL: {goal}

Current spending context:
{context}

Provide:
1. Monthly savings needed
2. Which expenses to reduce
3. Timeline to achieve goal
4. One motivational tip

Keep under 150 words. Use emojis."""

            return self._generate(prompt)

        except Exception as e:
            logger.error(f"Error setting goal: {e}")
            return "Error creating goal plan. Please try again."

    def predict_month_end(self, phone: str) -> str:
        """
        Predict month-end expenses based on current spending.

        Args:
            phone: User's phone number

        Returns:
            AI prediction
        """
        if not self.enabled:
            return "AI features require Gemini API key."

        try:
            now = datetime.now(self.tz)
            days_in_month = calendar.monthrange(now.year, now.month)[1]
            day_of_month = now.day
            days_remaining = days_in_month - day_of_month

            monthly_total = self.excel_handler.get_monthly_total(phone)
            daily_avg = monthly_total / day_of_month if day_of_month > 0 else 0

            context = self._get_expense_context(phone, days=day_of_month)

            prompt = f"""Predict month-end expenses and give advice.

Day {day_of_month} of {days_in_month}
Current total: ₹{monthly_total:,.2f}
Daily average: ₹{daily_avg:,.2f}
Days remaining: {days_remaining}
Projected total: ₹{daily_avg * days_in_month:,.2f}

{context}

Provide:
1. Projected month-end total
2. If they'll stay within budget (if set)
3. Quick tip to reduce final total

Keep under 100 words. Use emojis."""

            return self._generate(prompt)

        except Exception as e:
            logger.error(f"Error predicting: {e}")
            return "Error generating prediction. Please try again."

    def chat(self, phone: str, message: str) -> str:
        """
        General chat about finances.

        Args:
            phone: User's phone number
            message: User's message/question

        Returns:
            AI response
        """
        if not self.enabled:
            return "AI features require Gemini API key."

        try:
            context = self._get_expense_context(phone, days=30)

            prompt = f"""You are a friendly financial advisor chatbot. Answer the user's question about their finances.

User's expense context:
{context}

User's question: {message}

Provide a helpful, concise answer. Use emojis. Keep under 150 words."""

            return self._generate(prompt)

        except Exception as e:
            logger.error(f"Error in chat: {e}")
            return "Error processing your question. Please try again."
