# 🎱 Snooker Manager

A desktop application for running a snooker club: customer ledger (khata), live century scoreboard, financial reports and a permission-protected AI assistant powered by Google Gemini.

Built with **Python, PyQt5 and SQLite** by **Mesam Raza**.

<!-- Add screenshots here, for example: ![Ledger](screenshots/ledger.png) -->

## Contents

- [Features](#features)
- [Tech stack](#tech-stack)
- [Installation](#installation)
- [How to use](#how-to-use)
- [AI Agent setup](#ai-agent-setup)
- [Data and backups](#data-and-backups)
- [Building an executable](#building-an-executable)
- [Code overview](#code-overview)
- [Database schema](#database-schema)
- [Security and privacy](#security-and-privacy)
- [Known limitations](#known-limitations)

## Features

### Ledger
- Add, edit, delete and search customers by name or phone
- Sort customers by name or by highest debt
- Add games, record payments and add other charges (tea, drinks, etc.)
- Edit or delete ledger entries
- Running balance per customer, including advance payments

### Century
- Run several century games at once (different tables), with 2 or more players each
- Ball buttons (1 to 7) for quick scoring, plus custom points for fouls
- Undo recent scores
- Time-based billing from an hourly rate, editable before finishing
- Billing options: loser pays, split equally, or record only
- Add players mid-game, cancel a game, and view game history

### Reports
- Filter by Today, Yesterday, This Week, This Month or All
- Charges, payments and total outstanding debt
- Top 10 borrowers
- Export customer balances to CSV
- Manual database backup

### AI Agent
- Manage the club in plain language (English or Roman Urdu)
- Look up balances and ledgers, record payments, run century games, create reports and export CSV files
- Asks for your permission before changing data, exporting or creating a backup

### Settings
- Club name, default century target and hourly rate
- Game types and per-game rates
- Gemini model and API key

## Tech stack

| Part | Technology |
|---|---|
| Language | Python 3.10 or newer |
| GUI | PyQt5 |
| Database | SQLite |
| AI agent | LangChain + Google Gemini |

## Installation

```bash
git clone https://github.com/YOUR-USERNAME/YOUR-REPO.git
cd YOUR-REPO

python -m venv venv
source venv/bin/activate        # Linux / macOS
venv\Scripts\activate           # Windows

pip install PyQt5
pip install langchain langchain-google-genai python-dotenv   # only for the AI Agent

python snookermng_gemini.py
```

The app works without the AI libraries; only the **AI Agent** tab needs them.

## How to use

1. Open **Settings** and set your club name, game rates and century rate.
2. In **Ledger**, add a customer, then use **Add Game**, **Receive Payment** or **Other Charges**.
3. In **Century**, click **New Century**, select the players and score with the ball buttons. Click **Finish** to bill the game.
4. In **Reports**, check earnings and debts.

Default values on first run:

| Setting | Default |
|---|---|
| Snooker Frame | Rs 200 |
| Pool Frame | Rs 150 |
| Century rate | Rs 400 per hour |
| Century target | 100 |

## AI Agent setup

1. Create an API key in [Google AI Studio](https://aistudio.google.com/apikey).
2. In the app, open **Settings → AI Agent (Gemini)**, paste the key and click **Save AI Settings**.

Alternatively, create a `.env` file next to the program:

```env
GOOGLE_API_KEY=your_key_here
# GEMINI_MODEL=model_name   (optional)
```

A key saved in Settings takes priority over `.env`. The model can be changed in Settings.

Example prompts:

- `Who owes the most money?`
- `Record a payment of 300 for Bilal`
- `Aaj ki report dikhao`
- `Export this month's ledger to CSV`

## Data and backups

These files are created next to the program (or next to the executable):

| File / folder | Contents |
|---|---|
| `snooker_data.db` | All customers, ledger entries, games and settings |
| `backups/` | Database backups and CSV files exported by the agent |
| `ai_settings.json` | Selected model and API key |

A backup is made automatically once a day, when the app starts. Only the newest 30 backup database files are kept (by file name order).

To move your data to another PC, close the app and copy `snooker_data.db`.

## Building an executable

PyInstaller builds for the operating system it runs on: build on Windows for an `.exe`, and on Linux for a Linux binary.

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name SnookerManager --collect-all langchain --collect-all langchain_google_genai snookermng_gemini.py
```

The output is in the `dist/` folder. Keep it in a folder where the app has write permission (not `Program Files`).

## Code overview

The application is a single file:

| Section | Purpose |
|---|---|
| Helper functions | Money and date formatting, time-based charge, input validation |
| `Database` | All SQL and business rules, shared by the GUI and the agent |
| `SnookerAgentToolkit` | LangChain tools with permission prompts |
| Dialogs | Add Game, New Century, Finish, History |
| Tabs | `KhataTab`, `CenturyTab`, `ReportTab`, `AgentTab`, `SettingsTab` |
| `PermissionBridge`, `AgentWorkerThread` | Run the agent in the background and show permission dialogs safely |
| `MainWindow` | Puts the tabs together and triggers the daily backup |

## Database schema

| Table | Contents |
|---|---|
| `customers` | Name (unique, case-insensitive) and phone |
| `ledger` | Charges (positive) and payments (negative) |
| `game_types` | Game names and rates |
| `settings` | Club settings |
| `century_games` | Table, target, rate, status and times |
| `century_players` | Players in each game |
| `century_events` | Every score entry |

Balances and scores are calculated from the entries, not stored separately.

## Security and privacy

- **Never commit** your database, backups, CSV exports or API key. Add this `.gitignore`:

```gitignore
snooker_data.db
*.db
backups/
*.csv
ai_settings.json
ai_settings.json.tmp
.env
venv/
build/
dist/
*.spec
__pycache__/
```

- The API key is stored as plain text in `ai_settings.json`.
- When you use the AI Agent, your messages and the data its tools read (such as customer names, phone numbers and balances) are sent to Google's Gemini API. Reading data does not ask for permission.
- The app has no login or password, so anyone with access to the PC can open it.

## Known limitations

- Designed for one computer; there is no network or cloud sync.
- In "loser pays" mode, players tied for the lowest score share the bill, including when all scores are equal.
- Split amounts are rounded to 2 decimals, so the total can differ slightly (100 / 3 = 33.33 each).
- The currency is fixed to `Rs` (change `CURRENCY` in the code).

## Author

**Mesam Raza**
