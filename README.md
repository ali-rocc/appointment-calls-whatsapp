# Maqsam Call Automator

An Arabic-first appointment reminder application with an English interface, Maqsam calls, Karzoun WhatsApp templates, and a local staff workspace. Built with Python, Flask, Waitress, SQLite, and browser JavaScript.

This repository contains application source and synthetic tests. Configure your own providers, clinic details, staff accounts, and approved test numbers after installation. See [publication privacy](docs/PUBLICATION_PRIVACY.md) for what is excluded.

## Features

- Import appointment reports from `.xls` or `.xlsx`, review eligibility, and filter appointments before approving calls.
- Generate Arabic or English recordings, listen before approval, and collect keypad responses for confirmation, rescheduling, or cancellation requests.
- Schedule approved calls and manage follow-up, appointment history, and Arabic Excel exports.
- Send approved WhatsApp templates, including configured appointment-day reminders and Saturday appointment workflows.
- Manage individual staff accounts, administrator permissions, pilot phone allowlists, and session expiry.
- Run on one workstation, with optional access from a configured private network.

The application records patient responses; staff still make any booking changes in the booking system. Automatic hourly call retries are disabled. Friday follow-up calls are a separate administrator-controlled feature.

## Run on Windows

Use Python 3.12. From the cloned repository, run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
.\.venv\Scripts\python.exe app.py
```

Open `http://127.0.0.1:8787`. Alternatively, `./start.ps1` creates the virtual environment and installs the locked dependencies. After setup, **Open Appointments.vbs** launches the app quietly and opens the local interface.

On first use, create an administrator account locally. There is no preset production password. Add staff accounts through Settings and configure your own clinic name and doctor pronunciation aliases.

## Provider setup

In administrator setup, enter your Maqsam base API URL, access key, and access secret. On Windows, credentials entered in the interface are encrypted using Windows DPAPI for the current Windows user. The `MAQSAM_ACCESS_KEY` and `MAQSAM_ACCESS_SECRET` environment variables override saved Maqsam credentials when both are present.

For WhatsApp, configure your own Karzoun connection, token, sender integration, approved templates, and variable mappings. Preview the configured message and complete a staff-phone delivery check before enabling automatic reminders.

Uploaded audio and callbacks require a stable public HTTPS address forwarding to the application. Configure your own tunnel or reverse proxy separately. Public routes are restricted to `/media/<id>.mp3`, `/hooks/<call-id>/<token>`, and `/public/health`. Staff controls require local or explicitly configured LAN access and individual sign-in.

The application generates speech using `edge-tts` and Microsoft's online Edge speech service. Generation sends the selected script to that service and requires internet access. Calls and messages use the configured provider accounts.

## Daily operation

1. Keep staff-phone pilot mode enabled and add only your own approved test numbers.
2. Upload an appointment report, review exclusions, and select the intended appointments.
3. Prepare audio and listen to the main menu and response recordings.
4. Approve the call date and time. Staff use the administrator's configured call time; administrators can select another time or start immediately.
5. Review call outcomes, record follow-up, and export results as needed.

Schedules use Asia/Riyadh. The workstation and application must remain running for background work. Ordinary call batches pause after restart for renewed review. Uncertain submissions require reconciliation with provider logs before another attempt.

See the [staff pilot checklist](docs/PRODUCTION_PILOT.md) before enabling patient operation.

## Optional LAN access

Localhost is the default. To enable a trusted private network, create the ignored file `data/network.json` with the server's actual private IPv4 address and prefix. This example is illustrative and must be replaced for your installation:

```json
{"lan": "192.168.1.10/24"}
```

Restart the app and use `./enable-network-firewall.ps1` from an administrator PowerShell to configure the permitted network. Staff use the configured server address on port 8787. Keep a single application process and database. Remove the network configuration or set `"lan": null` to return to localhost-only access.

## Storage and maintenance

Runtime files are created in `data/`: the SQLite database, encrypted credentials, settings, recordings, reports, and backups. They are excluded from Git. Keep that directory and any exports in access-controlled storage.

`./install-background-task.ps1` registers the background worker for the current Windows user. Use the same user that saved the encrypted credentials, and keep that user signed in for scheduled operation.

`./clean-database.ps1` clears operational history after creating a verified backup and checking for active work. It retains configuration and accounts. Backups retain the old records; cleanup is not permanent data erasure.

## Tests

Tests use generated workbooks, placeholder identities, fabricated phone values, and mocked providers. Phone values are parser fixtures and must never be used for live calls. Private sample workbooks and tests dependent on them are excluded.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
node --test (Get-ChildItem tests/test_*.mjs).FullName
```

The Python suite covers imports, accounts, calls, recordings, scheduling, reminders, exports, and failure handling. The JavaScript suite checks interface behavior. Mocked tests do not establish live provider delivery.

## Repository layout

- `app.py`: HTTP application, provider callbacks, and call submission.
- `appointments.py`, `workflow.py`, and `call_scripts.py`: report parsing, appointment workflow, and recording text.
- `operator_access.py`: staff authentication and permissions.
- `*_whatsapp.py`, `whatsapp_reminders.py`, and `karzoun.py`: WhatsApp workflows and provider integration.
- `static/` and `templates/`: browser interface.
- `tests/`: synthetic regression tests.

The `.gitignore` is an explicit source-file allowlist. Review new files before adding them to it; do not force-add runtime data, credentials, recordings, reports, or local configuration.
