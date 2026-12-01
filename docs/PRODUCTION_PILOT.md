# Staff pilot checklist

Use this checklist with your own approved staff phones before enabling patient operation. Keep results and provider references in a private operational record outside the repository.

## Configure

1. Start the app locally and create the first administrator with a unique password.
2. Create individual staff accounts. Verify required password changes and the staff/administrator permissions.
3. Keep **Staff-phone pilot** enabled and configure actual staff-owned phone numbers. Do not copy test-fixture phone numbers into a live provider request.
4. Configure Maqsam and Karzoun, your own clinic names, and any doctor pronunciation aliases.
5. Verify the public HTTPS address serves approved recordings and callbacks while rejecting staff routes.

## Check calls

1. Import a synthetic report containing only approved staff phones and fictional appointment details.
2. Check report dates, exclusions, selections, and language choices.
3. Generate and listen to the main and closing recordings.
4. Verify that preparing audio, previewing, signing in, and saving settings do not place calls.
5. Approve a staff test and verify keypad confirmation, rescheduling requests, and cancellation requests.
6. Check no-answer and invalid-key outcomes, scheduled execution, pause behavior, and reconciliation of uncertain submissions.

Staff calls use the administrator's saved default time, initially 1 PM. Administrators can choose another time or Start now. All scheduling uses Asia/Riyadh.

## Check WhatsApp

1. Load your approved template and save its mappings.
2. Preview the exact appointment values and verify a staff message on the receiving phone.
3. Distinguish accepted submissions from delivered/read messages.
4. Verify the configured reminder window and cutoff, cancellation handling, and restart recovery.
5. If enabled, verify Friday calls and both Friday and Saturday reminder behavior using separate staff test appointments.
6. Verify changed template content requires renewed review and verification before automatic sending.

Ordinary appointment-day reminders are due at noon, with automatic catch-up strictly before 5 PM on the sending day. Saturday workflows have additional rules; review the configured behavior in the application before enabling them.

## Check operation and recovery

- Confirm staff cannot access administrator settings and disabled accounts cannot continue using existing sessions.
- Confirm public and forwarded requests cannot access operator routes.
- Review appointment history and exported results for correct permissions and scope.
- Verify backup and restoration in an isolated copy with mocked providers.
- Verify background startup under the Windows user that saved the encrypted credentials.
- Confirm the workstation stays powered on, signed in, and connected during scheduled work.

After staff acceptance, an administrator can enable patient operation and approve a small supervised batch. To stop additional work, pause batches and disable automatic sending. Already submitted calls and messages can finish. Preserve uncertain submissions until provider records establish their outcome.
