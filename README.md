# WhatsApp Expense Tracker

A Python-based expense tracking system that uses WhatsApp (via Twilio) to record and manage expenses, storing data in Excel files.

## Features

- **WhatsApp Integration**: Send expenses via WhatsApp messages
- **Excel Storage**: All data stored in formatted Excel files
- **Smart Parsing**: Supports multiple message formats
- **Reports**: Daily, monthly, and category-wise summaries
- **Auto-Backup**: Automatic backup before each modification
- **Error Handling**: Robust error handling throughout

## Project Structure

```
whatsapp-expense-tracker/
├── app.py                  # Main Flask application with webhook
├── excel_handler.py        # Excel file operations
├── message_parser.py       # Message parsing logic
├── report_generator.py     # Report generation
├── requirements.txt        # Python dependencies
├── .env                    # Environment variables (create from .env.example)
├── expenses.xlsx           # Auto-created Excel file
└── backups/                # Auto-created backup folder
```

## Setup Instructions

### Prerequisites

1. Python 3.8 or higher
2. Twilio account with WhatsApp Business API access
3. ngrok (for local testing)

### Step 1: Clone and Setup

```bash
# Clone the repository
git clone <repository-url>
cd whatsapp-expense-tracker

# Create virtual environment
python -m venv venv

# Activate virtual environment
# Windows:
venv\Scripts\activate
# Linux/Mac:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### Step 2: Configure Environment Variables

1. Copy `.env.example` to `.env`
2. Fill in your Twilio credentials:

```env
TWILIO_ACCOUNT_SID=your_account_sid_here
TWILIO_AUTH_TOKEN=your_auth_token_here
TWILIO_WHATSAPP_NUMBER=whatsapp:+14155238886
EXCEL_FILE_PATH=expenses.xlsx
BACKUP_FOLDER=backups
LOG_LEVEL=INFO
```

### Step 3: Twilio Setup

1. Log in to [Twilio Console](https://console.twilio.com/)
2. Get your Account SID and Auth Token from the dashboard
3. Set up a WhatsApp Sandbox:
   - Go to Messaging → Try it out → Send a WhatsApp message
   - Note the sandbox number (e.g., +14155238886)
   - Configure the webhook URL (see Step 4)

### Step 4: Start the Server

```bash
python app.py
```

### Step 5: Expose Local Server with ngrok

```bash
ngrok http 5000
```

Copy the HTTPS URL (e.g., `https://abc123.ngrok.io`)

### Step 6: Configure Twilio Webhook

1. In Twilio Console, go to Messaging → Sandbox settings
2. Set the "When a message comes in" webhook to:
   ```
   https://your-ngrok-url.ngrok.io/webhook
   ```
3. Set HTTP method to POST

### Step 7: Test

Send a message to your Twilio WhatsApp sandbox number:
- `500` - Record ₹500 expense
- `500 food lunch` - Record with category and description
- `summary` - Get today's summary
- `help` - See all commands

## Usage

The first message gets the question **"What is your final budget?"**. Reply with an amount.

| Message | Meaning |
|---|---|
| `500 food lunch`, `food 500`, `spent 500 on food` | Debit |
| `got 5000 salary`, `+5000`, `credit 2000` | Credit |
| `balance` | Budget left |
| `reset` or `new budget` | Set the budget again |
| `budget 10000` | Optional monthly spending limit |
| `summary`, `monthly`, `category`, `recent` | Reports |
| `delete` | Undo the last entry |
| `export` | Private download link, valid 1 hour |
| `help` | All commands |

## Endpoints

`/webhook` accepts only requests signed by Twilio. `/test`, `/stats`, `/dashboard` and the full
`/download` need `?token=ADMIN_TOKEN`.

## Testing

```bash
python -m pytest test_app.py
```

Run a single server process: file locking does not work across several processes.
On Render's free plan the disk is erased on each redeploy, so data there is not permanent.

## Excel File Structure

The Excel file (`expenses.xlsx`) contains the following columns:

| Column | Description |
|--------|-------------|
| Timestamp | YYYY-MM-DD HH:MM:SS |
| Date | YYYY-MM-DD |
| Month | Month name (e.g., "July") |
| Day | Day of month |
| Time | HH:MM |
| Amount | Expense amount (float) |
| Category | Expense category |
| Description | Optional description |
| User Phone | User's WhatsApp number |

## Error Handling

The system handles various error scenarios:
- Invalid amounts (negative, zero, non-numeric)
- Empty messages
- Missing required fields
- File operation failures
- Twilio API errors

## Backup System

- Automatic backup before each Excel modification
- Backups stored in `backups/` folder
- Keeps last 30 backups automatically
- Backup filename format: `expenses_backup_YYYYMMDD_HHMMSS.xlsx`

## Logging

Logs are written to console with the following levels:
- INFO: General operations
- DEBUG: Detailed debugging information
- WARNING: Potential issues
- ERROR: Errors that need attention

Set `LOG_LEVEL` in `.env` to control verbosity.

## Production Deployment

For production use:

1. Use a production WSGI server (e.g., Gunicorn):
   ```bash
   gunicorn app:app -w 1 --threads 8 -b 0.0.0.0:5000
   ```

2. Deploy to a cloud platform:
   - Heroku
   - AWS EC2
   - Google Cloud Run
   - Azure App Service

3. Configure proper environment variables
4. Set up SSL/HTTPS for webhook security
5. Implement rate limiting if needed

## Contributing

1. Fork the repository
2. Create a feature branch
3. Commit your changes
4. Push to the branch
5. Create a Pull Request

## License

This project is licensed under the MIT License.

## Support

For issues or questions:
- Check the logs for error messages
- Verify Twilio credentials
- Ensure webhook URL is accessible
- Check Excel file permissions
