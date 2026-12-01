# Appointment Calls & WhatsApp

**An appointment communication project for businesses using Maqsam for calls and Karzoun as their Meta BSP for WhatsApp.**

I built this project to bring appointment reminders, customer responses, and staff follow-up into one workspace. It is for businesses that already use **Maqsam** for phone calls and **Karzoun**, their **Meta Business Solution Provider (BSP)**, for WhatsApp messaging, and want to connect those services to their appointment workflow.

Instead of managing each reminder separately, staff can import an appointment report, review who should be contacted, approve recorded calls, and track responses and WhatsApp reminders from the same application.

The current implementation follows a **clinic appointment workflow**, with Arabic and English interfaces, Saudi phone-number handling, and scheduling in **Asia/Riyadh**. Other appointment-based businesses can adapt the report fields, wording, and scheduling rules to their own operations.

## How the services fit together

| Component | Role |
| --- | --- |
| **This application** | Imports appointment reports, manages staff approval, schedules work, and keeps appointment and follow-up history. |
| **Maqsam** | Places appointment reminder calls and returns call events and keypad responses. |
| **Karzoun / WhatsApp** | Sends approved WhatsApp templates through the business's configured Karzoun account and tracks message status. |
| **Local SQLite database** | Stores the installation's settings, appointments, staff accounts, schedules, and activity history. |

Businesses supply their own provider accounts, API credentials, approved WhatsApp templates, and appointment reports.

## Appointment workflow

1. **Import appointments.** Upload a supported `.xls` or `.xlsx` appointment report. Review dates, phone numbers, duplicates, and excluded rows.
2. **Review the contact list.** Filter appointments, select recipients, and choose Arabic or English where appropriate.
3. **Prepare the call.** Generate or upload recordings, listen to the menu and response messages, and approve the call schedule.
4. **Collect a response through Maqsam.** Customers can press **1 to confirm**, **2 to request rescheduling**, or **3 to decline**.
5. **Send eligible WhatsApp reminders through Karzoun.** Use the business's approved templates and saved appointment mappings, with staff testing before automatic sending is enabled.
6. **Follow up and export results.** Review call and message outcomes, record staff notes, and export an Arabic appointment results workbook.

Rescheduling and cancellation responses are recorded as requests. Staff make the actual booking changes in their booking system.

## Features

- **Arabic and English workspace:** language switching, appointment filtering, and bilingual call recordings.
- **Staff approval before calls:** recording review, scheduled calling, configurable call limits, and pause controls.
- **Appointment history:** call attempts, customer responses, staff confirmations, follow-up notes, and related WhatsApp activity.
- **WhatsApp workflows:** appointment reminders, confirmed-appointment messages, manual appointment messages, and configurable follow-up for unanswered calls.
- **Additional scheduling rules:** Friday follow-up calls and Saturday appointment reminders for businesses that need that workflow.
- **Individual staff accounts:** administrator and reception roles, password management, session expiry, and action history.
- **Staff-phone pilot mode:** restrict outbound work to approved test numbers before enabling patient operation.
- **Local deployment:** one Windows workstation, with optional access for staff on a configured private network.

Automatic hourly call retries are currently disabled. Friday follow-up calls are a separate administrator-controlled feature. Reminder eligibility and sending windows follow the application's configured rules.

## What you need

| Requirement | Purpose |
| --- | --- |
| **Windows and Python 3.12** | Run the application and its included launchers. |
| **Internet access** | Install dependencies, generate speech, and reach the provider APIs. |
| **Maqsam account with API access** | Configure the base API URL, access key, and access secret for calls. |
| **Karzoun account connected to the business's WhatsApp service** | Configure the connection, app token, sender integration, and approved message templates. |
| **A public HTTPS address** | Let Maqsam retrieve recordings and deliver callbacks to the application. |
| **Supported appointment reports and approved staff test numbers** | Validate the business's own data and delivery workflow before live use. |

The public HTTPS connection is provided by a separately configured tunnel or reverse proxy. The workstation and application need to stay running for scheduled work.

## Get started on Windows

Download and extract the repository, or clone it:

```powershell
git clone https://github.com/ali-rocc/appointment-calls-whatsapp.git
cd appointment-calls-whatsapp
```

From the project folder, run:

```powershell
.\start.ps1
```

The script creates a local Python environment and installs the locked dependencies. Open **http://127.0.0.1:8787** in your browser.

For manual installation:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

After setup, **Open Appointments.vbs** provides a quiet launcher for daily use.

### First-time configuration

1. **Create your administrator account locally.** There is no preset production password. Add individual staff accounts in Settings.
2. **Set your business's appointment wording.** Configure the clinic/business display name, recording voices, and any doctor pronunciation aliases used by the current clinic workflow.
3. **Connect Maqsam.** Enter your base API URL, access key, access secret, and public HTTPS application address in administrator setup.
4. **Connect Karzoun.** Enter your connection details and app token, select the sender integration, load approved templates, and save their appointment-variable mappings.
5. **Complete a staff-phone pilot.** Keep pilot mode enabled, add your own approved staff numbers, listen to the recordings, and verify call responses and WhatsApp delivery.
6. **Enable live operation after review.** An administrator can switch to patient operation and approve the intended work.

See the [staff pilot checklist](docs/PRODUCTION_PILOT.md) for a practical verification sequence. Test-fixture phone numbers are fabricated parser examples and must never be used for live calls.

### Credentials and recordings

On Windows, provider credentials saved through the interface are encrypted using Windows DPAPI for the current Windows user. Moving to another machine or Windows user requires configuring credentials again.

The `MAQSAM_ACCESS_KEY` and `MAQSAM_ACCESS_SECRET` environment variables override saved Maqsam credentials when both are present. `KARZOUN_APP_TOKEN` can supply the Karzoun token.

Speech generation uses `edge-tts` and Microsoft's online Edge speech service. The selected recording text is sent to that service. Maqsam must be able to retrieve the approved recordings through the configured HTTPS address.

## Deployment and operation

The application runs as one Flask/Waitress process with a local SQLite database and background workers. Its operator interface requires individual sign-in. Public routes are limited to recording links, per-call callbacks, and `/public/health`.

- **Scheduling:** times use Asia/Riyadh. Keep the workstation powered on and the application available during scheduled work.
- **Restart behavior:** ordinary call batches pause for renewed review. Eligible reminder work recovers according to its stored schedule and sending window.
- **Uncertain submissions:** check provider records before another attempt to avoid duplicate contact.
- **Background startup:** `./install-background-task.ps1` registers the worker for the current Windows user. Use the same user that saved the encrypted credentials and keep that user signed in.
- **History cleanup:** `./clean-database.ps1` creates a verified backup before clearing operational history. Configuration and accounts are retained; backups still contain the old records.

### Optional LAN access

Localhost is the default. To enable access from a trusted private network, create the ignored file `data/network.json` using the server's actual private IPv4 address and prefix. Replace this illustrative address with your own:

```json
{"lan": "192.168.1.10/24"}
```

Restart the app and run `./enable-network-firewall.ps1` from an administrator PowerShell to configure the permitted network. Staff then use the server's address on port 8787. Keep a single application process and database. Remove the configuration or set `"lan": null` to return to localhost-only access.

## Privacy and the public release

This repository contains application code, documentation, and synthetic tests. It excludes production credentials, patient records, staff accounts, databases, recordings, logs, and private operational notes. The public history begins with a sanitized source release.

Each installation creates its own runtime files under `data/`. That directory and other runtime artifacts are excluded from Git through an explicit source-file allowlist. Keep operational data and exports in access-controlled storage, and review new files before adding them to the repository.

Examples and tests use generic identities, fabricated phone values, and placeholder credentials. Provider voice identifiers are technical API names. Environment files, machine configuration, backups, and private diagnostic captures are also excluded. Earlier private commit history and personal author metadata were not imported into this release.

## Development and verification

**Stack:** Python, Flask, Waitress, SQLite, JavaScript, HTML/CSS, openpyxl/xlrd, and edge-tts.

The published application passed **585 Python tests** and **136 JavaScript tests**. A separate clean installation verified dependency installation, startup, first-administrator creation, sign-in, and workspace loading on Windows with Python 3.12.

Run the tests from the project folder:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
node --test (Get-ChildItem tests/test_*.mjs).FullName
```

Node.js is needed for the JavaScript tests; it is not required to run the application. Tests use synthetic workbooks, generic identities, and mocked providers. Live delivery must be checked with the business's own accounts and approved staff phones.

| Location | Responsibility |
| --- | --- |
| `app.py` | HTTP application, call submission, and provider callbacks. |
| `appointments.py`, `workflow.py`, `call_scripts.py` | Report parsing, appointment workflow, and recording text. |
| `operator_access.py` | Staff authentication and permissions. |
| `*_whatsapp.py`, `whatsapp_reminders.py`, `karzoun.py` | WhatsApp workflows and Karzoun integration. |
| `static/`, `templates/` | Browser interface. |
| `tests/` | Synthetic regression tests. |
