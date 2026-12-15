# Google Sheets setup for Hostinger

1. Enable Google Sheets API in the investment-challenger Google Cloud project.
2. Share spreadsheet 1wh4t0umOrDWIqKNVZilT-LM09DOkyoorCTkFLMPRXwY with investment-challenger@investment-challenger.iam.gserviceaccount.com as Editor.
3. Create a JSON key for the service account in Google Cloud IAM. Handle it as a secret.
4. In Hostinger Node.js dashboard → Environment variables set IC_GOOGLE_SPREADSHEET_ID to the spreadsheet ID above. Set IC_GOOGLE_CREDENTIALS_FILE to an absolute path outside public web and build directories, for example /home/u121226486/ic-data/google-service-account.json.
5. Upload the JSON file to that protected location with SFTP or SSH. Restrict its permissions to the app account, for example chmod 600. Keep the existing IC_SUBMISSIONS_DB on persistent storage, backed up outside the application build. Alternatively set IC_GOOGLE_SERVICE_ACCOUNT_JSON to the complete one-line JSON in Hostinger environment variables. Do not put keys in GitHub or the ZIP.
6. Redeploy this ZIP. Complete a separate test workbook as a new browser participant. Confirm that the six tabs appear and that BEFORE, AFTER, feedback and snapshots are recorded. Review participant/session IDs, order and all ten assessment rows.
7. For a simulated outage, temporarily revoke service-account access and submit a test assessment. It remains queued locally and the app reports a storage problem. Restore access and resubmit to deliver the original saved answers.

Each participant is identified by a random browser-local ID. Different browsers have different IDs and clearing browser data creates a new one. The workbook name is used as the case name. Case order is the order of uploads by that browser. Existing sessions created before integration receive a session-specific pseudonym.

A retry delivers the first locally queued submission for that stage, even if the screen was subsequently edited. A successful response means Sheets accepted all rows. SQLite also remains the local backup and must be retained across redeployments. Run a single application process against this local SQLite database. Google credentials are necessary for production submissions.
