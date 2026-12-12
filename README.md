# Hisaab: WhatsApp Expense Tracker

Track money by sending a WhatsApp message. Hisaab records debits and credits, keeps your budget up to date, and answers in **English, Hindi or Hinglish**, with AI reports and saving suggestions.

`Python` · `Flask` · `Twilio WhatsApp` · `Google Gemini` · `pandas` · `Excel storage`

```
You:     maine aaj khane pe do sau rupaye kharch kiye
Hisaab:  ✅ Debit Recorded!
         💰 Amount: ₹200.00
         📂 Category: Food
         🏦 Budget baaki: ₹19,800.00
```

## Contents

- [Features](#features)
- [Architecture](#architecture)
- [Project structure](#project-structure)
- [Getting started](#getting-started)
- [Commands](#commands)
- [Configuration](#configuration)
- [HTTP endpoints](#http-endpoints)
- [Data storage](#data-storage)
- [Security and privacy](#security-and-privacy)
- [Testing](#testing)
- [Deployment](#deployment)
- [Troubleshooting](#troubleshooting)
- [Limitations](#limitations)

## Features

| Area | What you get |
|---|---|
| Money | Debits, credits, a running budget, past-dated entries, edit and undo |
| Planning | Monthly budget, category limits with warnings, savings targets |
| Tracking | Recurring entries, money lent and borrowed, optional bank labels |
| Reports | Today, week, month, any date range, search, bar chart, Excel export |
| Automation | Daily and monthly reports |
| AI | Natural-language messages, voice notes, receipt photos, analysis and tips |
| Languages | English, Hindi (Devanagari) and Hinglish |

Categories, limits, targets and recurring entries are created by what you type. None are preset.

The bot's first question is **"What is your final budget?"**. Debits reduce that amount and credits add to it.

## Architecture

```mermaid
flowchart LR
    U([You on WhatsApp]) <--> T[Twilio WhatsApp API]
    T -- "signed webhook (HTTPS)" --> N[ngrok or host]
    N --> A[app.py<br/>Flask]
    A --> L[ai_language.py]
    L <--> G[(Google Gemini)]
    A --> P[message_parser.py]
    A --> F[features.py]
    A --> R[report_generator.py]
    A --> AI[ai_analyzer.py]
    AI <--> G
    F --> E[excel_handler.py]
    R --> E
    AI --> E
    E <--> D[(expenses.xlsx<br/>JSON files<br/>backups)]
    A -- "reply" --> T
```

### How a message is handled

```mermaid
sequenceDiagram
    participant U as User
    participant T as Twilio
    participant A as Flask app
    participant G as Gemini
    participant S as Storage
    U->>T: WhatsApp message
    T->>A: POST /webhook
    A->>A: Verify signature and allowed number
    A-->>T: 200 OK (when AI is on)
    A->>A: Block OTPs, PINs, card numbers
    opt Not an exact command
        A->>G: Turn message into one command
        G-->>A: Command and language
    end
    A->>S: Validate and run the command
    S-->>A: Result
    opt Reply language is not English
        A->>G: Translate reply
        G-->>A: Translation
    end
    A->>T: Send reply
    T->>U: WhatsApp reply
```

### Design choices

- **The AI never writes data directly.** It only turns a message into a command, which is parsed and validated like a typed one.
- **Translations are checked.** If any number changes, the English reply is sent instead.
- **Works without AI.** With no Gemini key, the English commands still work.
- **Safe file writes.** Access is locked, files are swapped in only after a complete write, and a damaged workbook is restored from backup.

## Project structure

```
├── app.py               Flask app, webhook, security, scheduler
├── message_parser.py    Reads commands, debits and credits
├── features.py          Limits, edits, date reports, loans, targets, recurring, charts
├── excel_handler.py     Storage, balances, backups
├── report_generator.py  Summaries and confirmations
├── ai_analyzer.py       Spending analysis and suggestions
├── ai_language.py       Multilingual understanding, voice, receipts, translation
├── test_app.py          Automated tests
├── requirements.txt     Dependencies
├── .env.example         Settings template
└── render.yaml          Render deployment settings
```

## Getting started

### You need

- Python 3.12 or later
- A [Twilio](https://console.twilio.com/) account with the WhatsApp sandbox
- [ngrok](https://ngrok.com/) to run it from your own computer
- A [Gemini API key](https://aistudio.google.com/apikey) for the AI features (optional)

### 1. Install

```bash
git clone https://github.com/<your-username>/hisaab-whatsapp-bot.git
cd hisaab-whatsapp-bot
python -m venv venv
venv\Scripts\activate          # Linux or macOS: source venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure

```bash
copy .env.example .env         # Linux or macOS: cp .env.example .env
```

Fill in your Twilio Account SID and Auth Token, your Gemini key, a long random `ADMIN_TOKEN`, and your own number in `ALLOWED_NUMBERS`. `TWILIO_WHATSAPP_NUMBER` is the **sandbox number** the bot sends from, not your number.

### 3. Run

```bash
python app.py                  # terminal 1
ngrok http 5000                # terminal 2
```

### 4. Connect WhatsApp

1. In the Twilio Console, open **Messaging → Try it out → Send a WhatsApp message**.
2. In **Sandbox settings**, set "When a message comes in" to `https://<your-ngrok-address>/webhook`, method `POST`.
3. From your phone, send the `join <your-code>` message shown there to the sandbox number.
4. Send `hi`.

Use the Account SID and Auth Token of the **same Twilio account** whose sandbox you joined.

## Commands

### Money

| Message | Action |
|---|---|
| `500 food lunch`, `food 500`, `spent 500 on food` | Debit |
| `got 5000 salary`, `+5000`, `credit 2000` | Credit |
| `yesterday 200 auto` | Past entry |
| `edit 450`, `edit category travel` | Change the last entry |
| `delete` | Undo the last debit or credit |

### Budget and planning

| Message | Action |
|---|---|
| `balance` | Budget left |
| `reset` or `new budget` | Set the budget again |
| `budget 10000`, `budget` | Monthly spending limit |
| `limit food 5000`, `limits` | Category limits (`limit food 0` removes one) |
| `target 80000 laptop`, `saved 5000 laptop`, `targets` | Savings targets |
| `every 5 10000 rent`, `recurring`, `stop recurring 1` | Monthly repeats |
| `lent 500 rahul`, `borrowed 300 amit`, `loans` | Lent and borrowed |
| `returned 500 rahul`, `repaid 300 amit` | Settle up |
| `account hdfc 20000`, `500 food hdfc`, `accounts` | Bank labels (nicknames only) |

### Reports and AI

| Message | Action |
|---|---|
| `summary`, `monthly`, `category`, `recent` | Standard reports |
| `report last week`, `report march`, `report 01-03 15-03` | Any period |
| `search coffee` | Find entries |
| `chart` | Spending chart |
| `export` | Private Excel link, valid for 1 hour |
| `daily report on`, `monthly report on` | Automatic reports |
| `analyze`, `savings`, `predict`, `goal save 50000` | AI insights |
| `language hindi`, `language hinglish`, `language english` | Reply language |
| `help` | All commands |

With AI on you can also write freely (`kal auto mein 80 diye`), ask questions, or send a voice note or receipt photo.

## Configuration

| Variable | Purpose |
|---|---|
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` | Twilio login and signature check |
| `TWILIO_WHATSAPP_NUMBER` | Sender, for example `whatsapp:+14155238886` |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | AI features |
| `ALLOWED_NUMBERS` | Comma-separated numbers that may use the bot. **Empty means anyone** |
| `ADMIN_TOKEN` | Protects the admin endpoints |
| `PUBLIC_URL` | Public address for links. Detected from the request if empty |
| `SKIP_VALIDATION` | Keep `false`. `true` turns off the Twilio signature check |
| `EXCEL_FILE_PATH`, `BACKUP_FOLDER` | Storage locations |
| `HOST`, `PORT`, `LOG_LEVEL` | Server settings |

## HTTP endpoints

| Endpoint | Method | Access |
|---|---|---|
| `/` | GET | Public health check |
| `/webhook` | POST | Requests signed by Twilio |
| `/chart` | GET | Signed link, expires in 1 hour |
| `/download` | GET | Signed link (your rows) or admin token (all rows) |
| `/stats`, `/dashboard` | GET | Admin token |
| `/test` | POST | Admin token. Simulates core commands without WhatsApp |

```bash
curl -X POST http://localhost:5000/test \
  -H "X-Admin-Token: $ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"from": "whatsapp:+910000000000", "body": "500 food lunch"}'
```

## Data storage

`expenses.xlsx` holds one row per entry:

| Column | Meaning |
|---|---|
| Timestamp | When it was recorded |
| Date, Month, Day, Time | When it happened |
| Amount, Category, Description | The entry |
| User Phone | Who sent it |
| Type | `expense` or `income` |
| Account | Optional bank label |

Balances, limits, loans, targets, recurring entries and preferences are kept in JSON files. The last 30 workbook backups are kept in `backups/`. All of these are created automatically and excluded from Git.

## Security and privacy

**Built in**

- Twilio signature check on every webhook request
- Optional allow-list of phone numbers
- Token or signed, expiring links for everything that shows data
- Messages that look like OTPs, PINs, passwords, card or account numbers are refused
- Message text is not written to the logs by the webhook

**Know before you use it**

- The workbook and JSON files are **not encrypted**. Protect the machine they are on.
- Messages pass through WhatsApp and Twilio.
- With AI on, messages, voice notes, receipts and spending summaries are sent to Google Gemini.
- Never commit `.env` or data files. If a key leaks, revoke it and create a new one.

The app does not connect to any bank.

## Testing

```bash
python -m pytest test_app.py
```

The tests use a temporary folder and send no WhatsApp messages. Gemini is replaced by a stand-in, so they need no API key.

## Deployment

`render.yaml` is included for [Render](https://render.com/). Add the secrets in the Render dashboard, then point the Twilio webhook at `https://<your-service>/webhook`.

- Run **one process only**. File locking does not work across processes.
- Start with `python app.py`. The scheduler for automatic reports only starts this way.
- Without a persistent disk, **data is erased** on each redeploy or restart.

## Troubleshooting

| Problem | Check |
|---|---|
| No reply at all | App and ngrok running; webhook URL ends in `/webhook` |
| `403 Invalid Twilio request signature` | Auth Token belongs to the same account as the sandbox |
| Error `63015` | Send the `join` message again (the sandbox expires after 72 hours) |
| Error `63031` | `TWILIO_WHATSAPP_NUMBER` must not be your own number |
| AI replies missing | `GEMINI_API_KEY` is valid and `GEMINI_MODEL` is set |

## Limitations

- Built for personal use; Excel storage does not suit many users.
- The Twilio sandbox is for testing. Production needs an approved WhatsApp sender.
- WhatsApp delivers automatic reports only if you messaged in the last 24 hours.
- Command names and bank labels are fixed in the code.
- Voice notes and receipt photos have not yet been verified against the live Gemini API.

## License

MIT
