USA Name Bot PRO — Railway deployment

1. Create a private GitHub repository and upload the extracted files, not the ZIP. Never upload your token or existing database.
2. Sign in to Railway with GitHub and create a project from the repository. Dockerfile supplies the start command.
3. Attach a persistent volume to the bot service, mount path /data. Set TELEGRAM_BOT_TOKEN in service Variables, not GitHub. Use one replica.
4. If migrating existing history, stop the local bot, keep the SQLite database (and any WAL/SHM sidecars), and migrate a consistent SQLite backup to /data/name_history.sqlite3 before enabling generation in the cloud. Without migration the cloud starts fresh. Do not delete the original.
5. Stop local polling before cloud deployment. Deploy and inspect logs. Test /start, copy buttons, bulk exports and a redeploy.
6. Keep the existing Windows Split Copy helper on the PC. Do not run Start-Bot.bat while the cloud instance polls.
7. Free credits and verification limits apply; no always-on guarantee. Check usage and back up the database.
