"""
Limits, edits, date reports, search, recurring entries, loans, savings targets,
charts and report preferences. Everything is created by the user; nothing is preset.
"""

import calendar
import io
import re
from datetime import date, datetime, timedelta

from excel_handler import _LOCK
from message_parser import CommandType, normalize

NUM = r"(?:₹|rs\.?\s*)?(\d+(?:\.\d{1,2})?)"
MONTHS = {name.lower(): i for i, name in enumerate(calendar.month_name) if name}
DATE = r"\d{1,2}-\d{1,2}(?:-\d{4})?"
PERIOD = rf"today|yesterday|week|last week|month|last month|{'|'.join(MONTHS)}|{DATE}(?:\s+(?:to\s+)?{DATE})?"


def money(value: float) -> str:
    return f"₹{value:,.2f}"


class Features:
    def __init__(self, excel, parser):
        self.excel = excel
        self.parser = parser

    # ---------- small per-user JSON stores ----------
    def load(self, name: str, phone: str, default):
        with _LOCK:
            return self.excel._load_json(f"{name}.json").get(phone, default)

    def save(self, name: str, phone: str, value):
        with _LOCK:
            data = self.excel._load_json(f"{name}.json")
            data[phone] = value
            self.excel._save_json(f"{name}.json", data)

    def today(self) -> date:
        return self.excel.get_current_timestamp().date()

    def rows(self, phone, start: date, end: date):
        with _LOCK:
            df = self.excel._user_rows(phone, None)
        return df[(df["Date"] >= start.isoformat()) & (df["Date"] <= end.isoformat())]

    def categories(self, phone):
        with _LOCK:
            df = self.excel._user_rows(phone, "expense")
        return list(df["Category"].value_counts().head(20).index)

    # ---------- dates ----------
    def parse_date(self, text: str):
        if text == "today":
            return self.today()
        if text == "yesterday":
            return self.today() - timedelta(days=1)
        parts = [int(p) for p in text.split("-")]
        year = parts[2] if len(parts) == 3 else self.today().year
        try:
            day = date(year, parts[1], parts[0])
        except ValueError:
            return None
        # "31-12" typed in January means last December
        return day.replace(year=year - 1) if len(parts) == 2 and day > self.today() else day

    def period(self, text: str):
        """(start, end, label) for a period phrase, or None."""
        today = self.today()
        text = text or "month"
        if text == "week":
            return today - timedelta(days=6), today, "Last 7 days"
        if text == "last week":
            end = today - timedelta(days=today.weekday() + 1)
            return end - timedelta(days=6), end, "Last week"
        if text in ("month", "last month") or text in MONTHS:
            if text == "month":
                year, month = today.year, today.month
            elif text == "last month":
                prev = today.replace(day=1) - timedelta(days=1)
                year, month = prev.year, prev.month
            else:
                month = MONTHS[text]
                year = today.year if month <= today.month else today.year - 1
            last = calendar.monthrange(year, month)[1]
            return date(year, month, 1), date(year, month, last), f"{calendar.month_name[month]} {year}"
        parts = [p for p in re.split(r"\s+(?:to\s+)?", text) if p != "to"]
        days = [self.parse_date(p) for p in parts]
        if None in days:
            return None
        start, end = min(days), max(days)
        return start, end, f"{start:%d %b %Y}" + ("" if start == end else f" to {end:%d %b %Y}")

    # ---------- dispatch ----------
    def handle(self, message: str, phone: str):
        """Return a reply, or None if this is not one of these features."""
        text = " ".join(normalize(message).lower().split())
        routes = [
            (rf"limit (.+?) {NUM}", self.set_limit),
            (r"limits?", self.show_limits),
            (rf"edit category (.+)", self.edit_category),
            (rf"edit {NUM}", self.edit_amount),
            (rf"(?:report )?({PERIOD})", self.report),
            (r"report", self.report),
            (r"(?:search|find) (.+)", self.search),
            (rf"every (\d{{1,2}}) (.+)", self.add_recurring),
            (r"recurring", self.show_recurring),
            (r"stop recurring (\d+)", self.stop_recurring),
            (rf"(lent|borrowed|returned|repaid) {NUM} (.+)", self.loan),
            (r"loans|udhaar|udhar", self.show_loans),
            (rf"target {NUM} (.+)", self.set_target),
            (rf"saved {NUM} (.+)", self.add_saved),
            (r"targets", self.show_targets),
            (r"(daily|monthly) report (on|off)", self.subscribe),
            (rf"(yesterday|{DATE}) (.+)", self.past_entry),
        ]
        # "month" and "today" alone keep their original summaries
        if text in ("month", "today"):
            return None
        for pattern, action in routes:
            match = re.fullmatch(pattern, text)
            if match:
                return action(phone, *match.groups())
        return None

    # ---------- category limits ----------
    def set_limit(self, phone, category, amount):
        limits = self.load("limits", phone, {})
        name, amount = category.title(), float(amount)
        if amount:
            limits[name] = amount
        else:
            limits.pop(name, None)
        self.save("limits", phone, limits)
        return f"✅ Monthly limit for {name}: {money(amount)}" if amount else f"✅ Limit removed: {name}"

    def spent_this_month(self, phone):
        start, end, _ = self.period("month")
        df = self.rows(phone, start, end)
        return df[df["Type"] == "expense"].groupby("Category")["Amount"].sum().to_dict()

    def show_limits(self, phone):
        limits = self.load("limits", phone, {})
        if not limits:
            return "No category limits yet. Send `limit food 5000`."
        spent = self.spent_this_month(phone)
        lines = [f"• {n}: {money(spent.get(n, 0))} of {money(v)} ({spent.get(n, 0) / v * 100:.0f}%)"
                 for n, v in limits.items()]
        return "🎯 *Category limits this month*\n\n" + "\n".join(lines)

    def limit_warning(self, phone, category) -> str:
        limit = self.load("limits", phone, {}).get(category)
        if not limit:
            return ""
        spent = self.spent_this_month(phone).get(category, 0)
        if spent > limit:
            return f"\n\n🚨 *{category} limit crossed:* {money(spent)} of {money(limit)}"
        if spent >= 0.8 * limit:
            return f"\n\n⚠️ *{category} is at {spent / limit * 100:.0f}%* of {money(limit)}"
        return ""

    # ---------- edit ----------
    def edit_amount(self, phone, amount):
        amount = float(amount)
        if not 0 < amount <= 10000000:
            return "❌ Invalid amount."
        row = self.excel.edit_last(phone, amount=amount)
        if row is None:
            return "❌ Nothing to edit."
        left = self.excel.get_balance(phone)
        tail = "" if left is None else f"\n🏦 *Budget left:* {money(left)}"
        return f"✏️ {row['Category']}: {money(row['Amount'])} → {money(amount)}{tail}"

    def edit_category(self, phone, category):
        row = self.excel.edit_last(phone, category=category.title())
        if row is None:
            return "❌ Nothing to edit."
        return f"✏️ Category: {row['Category']} → {category.title()}"

    # ---------- reports ----------
    def report(self, phone, phrase="month"):
        span = self.period(phrase)
        if not span:
            return "❌ That date does not exist."
        start, end, label = span
        df = self.rows(phone, start, end)
        if df.empty:
            return f"📊 *{label}*\n\nNothing recorded."
        debit = df[df["Type"] == "expense"]
        text = (f"📊 *{label}*\n\n➖ Debit: {money(debit['Amount'].sum())}\n"
                f"➕ Credit: {money(df[df['Type'] == 'income']['Amount'].sum())}\n")
        totals = debit.groupby("Category")["Amount"].sum().sort_values(ascending=False)
        if len(totals):
            text += "\n" + "\n".join(f"• {n}: {money(v)}" for n, v in totals.head(10).items())
        return text

    def search(self, phone, word):
        with _LOCK:
            df = self.excel._user_rows(phone, None)
        hit = df[df["Category"].str.lower().str.contains(word, regex=False)
                 | df["Description"].str.lower().str.contains(word, regex=False)]
        if hit.empty:
            return f"🔍 Nothing found for '{word}'."
        lines = [f"• {r['Date']} {'+' if r['Type'] == 'income' else '-'}{money(r['Amount'])} "
                 f"{r['Category']} {r['Description']}".rstrip() for _, r in hit.tail(8).iterrows()]
        spent = hit[hit["Type"] == "expense"]["Amount"].sum()
        return (f"🔍 *{word}*: {len(hit)} entries, spent {money(spent)}\n\n" + "\n".join(lines))

    # ---------- past and recurring entries ----------
    def record(self, phone, parsed, on: date = None):
        add = self.excel.add_income if parsed["type"] == CommandType.INCOME else self.excel.add_expense
        return add(amount=parsed["amount"], category=parsed["category"],
                   description=parsed["description"], phone=phone,
                   account=parsed.get("account", ""), on=on)

    def transaction(self, text):
        parsed = self.parser.parse_message(text)
        return parsed if parsed["type"] in (CommandType.EXPENSE, CommandType.INCOME) else None

    def past_entry(self, phone, day_text, rest):
        day, parsed = self.parse_date(day_text), self.transaction(rest)
        if not parsed:
            return None
        if not day or day > self.today():
            return "❌ Use a valid past date."
        if not self.record(phone, parsed, on=day):
            return "❌ Failed to record. Please try again."
        sign = "+" if parsed["type"] == CommandType.INCOME else "-"
        return (f"✅ Recorded for {day:%d %b %Y}: {sign}{money(parsed['amount'])} {parsed['category']}"
                + self.limit_warning(phone, parsed["category"].title()))

    def add_recurring(self, phone, day, rest):
        day = int(day)
        if not 1 <= day <= 31 or not self.transaction(rest):
            return "❌ Use: `every 5 10000 rent`"
        items = self.load("recurring", phone, [])
        today = self.today()
        # If this month's day has already passed, start next month
        last = today.strftime("%Y-%m") if today.day > day else ""
        items.append({"day": day, "text": rest, "last": last})
        self.save("recurring", phone, items)
        self.run_recurring(phone)
        return f"🔁 Will record `{rest}` on day {day} of every month."

    def run_recurring(self, phone):
        """Record anything due this month. Returns descriptions of what was added."""
        with _LOCK:
            items = self.load("recurring", phone, [])
            today, done = self.today(), []
            month = today.strftime("%Y-%m")
            last_day = calendar.monthrange(today.year, today.month)[1]
            for item in items:
                parsed = self.transaction(item["text"])
                if parsed and item["last"] != month and today.day >= min(item["day"], last_day):
                    if self.record(phone, parsed):
                        item["last"] = month
                        done.append(item["text"])
            if done:
                self.save("recurring", phone, items)
            return done

    def show_recurring(self, phone):
        items = self.load("recurring", phone, [])
        if not items:
            return "No recurring entries. Send `every 5 10000 rent`."
        return "🔁 *Recurring*\n\n" + "\n".join(
            f"{i}. Day {x['day']}: {x['text']}" for i, x in enumerate(items, 1)
        ) + "\n\nSend `stop recurring 1` to remove one."

    def stop_recurring(self, phone, number):
        items = self.load("recurring", phone, [])
        if not 1 <= int(number) <= len(items):
            return "❌ No such number. Send `recurring`."
        removed = items.pop(int(number) - 1)
        self.save("recurring", phone, items)
        return f"✅ Stopped: {removed['text']}"

    # ---------- money lent and borrowed ----------
    def loan(self, phone, action, amount, person):
        amount, name = float(amount), person.title()
        # positive balance: they owe you
        change = {"lent": amount, "returned": -amount, "borrowed": -amount, "repaid": amount}[action]
        with _LOCK:
            loans = self.load("loans", phone, {})
            loans[name] = round(loans.get(name, 0) + change, 2)
            if not loans[name]:
                del loans[name]
            self.save("loans", phone, loans)
            self.excel._adjust_balance(phone, -change)
        owed = loans.get(name, 0)
        status = (f"{name} owes you {money(owed)}" if owed > 0 else
                  f"You owe {name} {money(-owed)}" if owed < 0 else f"Settled with {name}")
        return f"🤝 Noted. {status}."

    def show_loans(self, phone):
        loans = self.load("loans", phone, {})
        if not loans:
            return "🤝 Nothing lent or borrowed."
        return "🤝 *Lent and borrowed*\n\n" + "\n".join(
            f"• {n} owes you {money(v)}" if v > 0 else f"• You owe {n} {money(-v)}"
            for n, v in loans.items())

    # ---------- savings targets ----------
    def set_target(self, phone, amount, name):
        targets = self.load("targets", phone, {})
        targets[name.title()] = {"goal": float(amount), "saved": 0}
        self.save("targets", phone, targets)
        return f"🎯 Target set: {name.title()} {money(float(amount))}. Add with `saved 2000 {name}`."

    def add_saved(self, phone, amount, name):
        targets = self.load("targets", phone, {})
        item = targets.get(name.title())
        if not item or not item["goal"]:
            return f"❌ No target '{name}'. Send `target 50000 {name}` first."
        item["saved"] += float(amount)
        self.save("targets", phone, targets)
        return self.show_targets(phone)

    def show_targets(self, phone):
        targets = self.load("targets", phone, {})
        if not targets:
            return "No targets yet. Send `target 80000 laptop`."
        lines = []
        for name, t in targets.items():
            percent = min(t["saved"] / t["goal"] * 100, 100)
            bar = "█" * int(percent / 10) + "░" * (10 - int(percent / 10))
            lines.append(f"• {name}: {money(t['saved'])} of {money(t['goal'])}\n  {bar} {percent:.0f}%")
        return "🎯 *Savings targets*\n\n" + "\n".join(lines)

    # ---------- automatic reports ----------
    def subscribe(self, phone, kind, state):
        prefs = self.load("prefs", phone, {})
        prefs[kind] = state == "on"
        self.save("prefs", phone, prefs)
        if state == "off":
            return f"✅ {kind.title()} report turned off."
        when = "every night at 9 pm" if kind == "daily" else "on the 1st of each month"
        return (f"✅ {kind.title()} report on: {when}.\n"
                "WhatsApp only delivers it if you messaged in the last 24 hours.")

    def due_reports(self, now: datetime):
        """[(phone, report text)] that should be sent now; marks them as sent."""
        with _LOCK:
            everyone = self.excel._load_json("prefs.json")
        due = []
        for phone, prefs in everyone.items():
            checks = [("daily", now.hour >= 21, now.strftime("%Y-%m-%d"), "today"),
                      ("monthly", now.day == 1 and now.hour >= 9, now.strftime("%Y-%m"), "last month")]
            for kind, ready, stamp, phrase in checks:
                if prefs.get(kind) and ready and prefs.get(f"{kind}_sent") != stamp:
                    fresh = self.load("prefs", phone, {})
                    fresh[f"{kind}_sent"] = stamp
                    self.save("prefs", phone, fresh)
                    due.append((phone, self.report(phone, phrase)))
        return due

    # ---------- chart ----------
    def chart_png(self, phone, phrase: str):
        """A bar chart of spending by category, or None if there is nothing to show."""
        span = self.period(phrase)
        if not span:
            return None
        df = self.rows(phone, span[0], span[1])
        totals = df[df["Type"] == "expense"].groupby("Category")["Amount"].sum().sort_values()
        if totals.empty:
            return None
        from matplotlib.figure import Figure  # no global state, safe across threads
        figure = Figure(figsize=(7, max(3, 0.5 * len(totals) + 1.5)), dpi=130)
        axes = figure.subplots()
        bars = axes.barh(list(totals.index), list(totals.values), color="#4472C4")
        axes.bar_label(bars, labels=[f"{v:,.0f}" for v in totals.values], padding=3)
        axes.set_title(f"Spending by category (INR) - {span[2]}")
        axes.spines[["top", "right"]].set_visible(False)
        axes.margins(x=0.15)
        figure.tight_layout()
        out = io.BytesIO()
        figure.savefig(out, format="png")
        return out.getvalue()
