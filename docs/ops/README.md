中文版：[README.zh.md](README.zh.md)

# WenQuest Ops - Operations Runbook

For the IT department or managed service provider (MSP) that installs and runs WenQuest Ops for a business.
Everything runs on one Linux server with Docker. WenQuest Ops talks to ERPNext only through its REST API;
ERPNext runs from its official, unmodified images.

## What gets installed

| Service | Purpose | Reachable from outside |
| --- | --- | --- |
| caddy | HTTPS entry point for both addresses, automatic certificates | yes, ports 80 and 443 |
| hub | WenQuest Ops (web and API) | through Caddy |
| db | PostgreSQL for WenQuest Ops | no |
| erp-* | ERPNext v16: web, workers, scheduler, websocket | ERPNext web through Caddy |
| erp-db, erp-redis-* | MariaDB and Redis for ERPNext | no |

### Which package (ADR-0039)

`install.sh --modules` chooses what is installed; asked in a terminal the first time when not given, and kept in `.env`
(`WQO_INSTALL`):

| `--modules` | What runs | Notes |
| --- | --- | --- |
| `quality` | caddy, db, hub: WenQuest Quality with PLM | No ERPNext: items, suppliers and customers are kept in WenQuest Ops (**Master data** page, or paste many from a spreadsheet). 2 GB memory and 10 GB disk are enough; one DNS name, or `--domain localhost --tls-internal` on one PC. |
| `erp` | everything in the table above: WenQuest ERP with PLM | The quality pages are not shown. |
| `quality,erp` | everything (the default; installations made before this option) | Both on one server. |

Backup, restore, upgrade and status leave ERPNext out when it is not installed.

### Windows (ADR-0034 34b)

On Windows 10 (2004 or later), Windows 11 or Windows Server 2022+, copy `deploy/` to the PC and run in PowerShell:

```powershell
.\install.ps1 -CheckOnly                                   # what is missing, with the steps to fix it
.\install.ps1 -Modules quality -Company C:\wenquest\company.yaml   # this PC only: https://localhost
```

It checks WSL 2 with a Linux distribution and Docker Desktop (running, integrated with that distribution, enough memory)
and prints the steps for anything missing in English or Chinese (`-Lang en|zh`); it never changes Windows settings.
When all is there it copies this folder into the distribution (`~/wenquest-ops`) and runs `install.sh` there, so every
other command in this runbook is run in that distribution (`wsl`, then `cd ~/wenquest-ops`).

## Requirements

- Ubuntu 22.04 or 24.04 (other Linux with Docker works), 4 CPU cores, 8 GB memory (16 GB recommended),
  40 GB free disk (100 GB recommended), plus room for the document library: about the size of the company's
  document folders, twice that while backups are kept (see "Document library" below)
- Docker Engine with the compose plugin: `curl -fsSL https://get.docker.com | sh`
- Two DNS names pointing at the server, e.g. `ops.example.com` and `erp.ops.example.com`,
  with ports 80 and 443 open; or use `--tls-internal` on an intranet
- The company manifest `company.yaml` (see below)
- A registry token for the private WenQuest Ops image (provided with your subscription)

## 1. Describe the business

Start from the Excel template, fill it in, and convert it:

```bash
pip install wenquest-ops              # or use the hub image: docker run --rm ... python -m wqops.company
python -m wqops.company template company.xlsx
# fill in company.xlsx: Company, Sites, Warehouses, Departments, People, Modules
python -m wqops.company import company.xlsx company.yaml
python -m wqops.company check company.yaml
```

Errors name the sheet, row and column. The template is filled with a fictional demo company;
replace every row with the real business.

## 2. Install

Copy the `deploy/` directory to the server (for example to `/opt/wenquest-ops`) and run:

```bash
cd /opt/wenquest-ops
./install.sh --company company.yaml --domain ops.example.com --email it@example.com \
             --registry-token <token>
```

The first run takes 15-25 minutes (images, the ERPNext site, the setup wizard). It:

1. checks memory, disk and Docker;
2. writes `.env` with generated passwords and keys (mode 600; keep it and the backups safe);
3. checks the company manifest and stores it in `company/company.yaml`;
4. creates the ERPNext site and runs its setup wizard with the company, country, currency, time zone and fiscal year;
5. creates an API key for WenQuest Ops, then the warehouses, departments and addresses in ERPNext;
6. starts WenQuest Ops and Caddy, takes a first backup and prints the status.

Running `install.sh` again is safe: finished steps are skipped.

The ERPNext administrator is `Administrator`; the password is `ERP_ADMIN_PASSWORD` in `.env`.

### Sign-in

The people in `company.yaml` can sign in, with the roles it gives them. People removed from the manifest are
deactivated at the next upgrade (`./upgrade.sh --company company.yaml`) or hub restart. Someone allowed to manage users
can also **add colleagues on the People page** (name, email, roles, department) and remove them there again; the
manifest does not remove people added that way (ADR-0025).

- The first owner in the manifest gets a password during installation: set `WQO_OWNER_PASSWORD` before running
  `install.sh`, or type it when asked.
- The owner sets passwords for everyone else on the People page of the workspace (or from the server as below);
  anyone can change their own under My account (click your name).
- From the server: `echo 'password' | docker compose -p wqo exec -T hub python -m wqops.hub.accounts set-password email`
- Five wrong passwords lock an account for 10 minutes. Sign-in events are recorded.

### Microsoft 365 and Google sign-in (optional)

People can sign in with their work account instead of a password. Only people in `company.yaml` get in, and the
email from Microsoft or Google must match theirs. Register WenQuest Ops with the identity provider, add the values
to `.env`, then run `docker compose -p wqo up -d hub`.

Redirect URI to register: `https://<your domain>/auth/oidc/microsoft/callback` (or `.../google/callback`).

| Provider | Where to register | `.env` lines |
| --- | --- | --- |
| Microsoft 365 (Entra ID) | Entra admin center, App registrations, New registration: single tenant, web redirect URI as above; then Certificates & secrets, New client secret | `WQO_OIDC_MICROSOFT_TENANT=<Directory (tenant) ID>`, `WQO_OIDC_MICROSOFT_CLIENT_ID=<Application (client) ID>`, `WQO_OIDC_MICROSOFT_CLIENT_SECRET=<secret value>` |
| Google Workspace | Google Cloud console, APIs & Services, Credentials, OAuth client ID (Web application), authorized redirect URI as above | `WQO_OIDC_GOOGLE_CLIENT_ID=...`, `WQO_OIDC_GOOGLE_CLIENT_SECRET=...`, optionally `WQO_OIDC_GOOGLE_DOMAIN=example.com` to accept only your domain |

### Opening ERPNext

People open ERPNext from WenQuest Ops and choose **Login with WenQuest Ops** on the ERPNext sign-in page; they are not
asked for a second password. Their ERPNext account and standard roles are created or updated from their WenQuest Ops
roles each time (for example Warehouse becomes Stock User, Quality becomes Quality Manager and Stock User). People
deactivated in WenQuest Ops can no longer get in this way. The Administrator account keeps its own password.

Microsoft sign-in accepts only accounts of the one tenant you configure. Client secrets expire: put the renewal date
in your calendar.

## 3. Daily operation

| Task | Command |
| --- | --- |
| Status (exit code 1 when something is wrong) | `./status.sh` |
| Back up now | `./backup.sh` |
| Restore | `./restore.sh backups/wqo-<time>.tar.gz` |
| Upgrade | `./upgrade.sh [tag] [--company company.yaml]` |
| Logs | `docker compose -p wqo logs -f hub` |
| Pull ERPNext changes now | `docker compose -p wqo exec hub python -m wqops.hub.sync run` |
| Sync status | `docker compose -p wqo exec hub python -m wqops.hub.sync status` |
| Load the fictional demo business (demo manifest only, once) | `docker compose -p wqo exec hub python -m wqops.demo.load` |
| Add the sample quality records to a demo loaded before they existed (demo manifest only; parts that already have records are skipped) | `docker compose -p wqo exec hub python -m wqops.demo.quality` |
| Rebuild the ops hub objects from the event log | `docker compose -p wqo exec hub python -m wqops.hub.ont.project --rebuild` |

### Backup

`backup.sh` writes `backups/wqo-<time>.tar.gz` with the WenQuest Ops database, the document library files, the
ERPNext database and files (when ERPNext is installed), `.env` and the company manifest. `install.sh` schedules it
every night at 02:30 (`/etc/cron.d/wenquest-ops-backup-<project>` when run as root, else the user's crontab; log in
`backups/backup.log`). Backups older than 14 days are deleted, the newest is always kept: change the days with
`install.sh --keep-days N` (or `WQO_KEEP_DAYS` in `.env`); `WQO_KEEP` still limits the number of files.

Put `WQO_BACKUP_COPY_TO=/mnt/offsite` in `.env` to copy each backup, and the document files, to a second location (a
mounted share or bucket). The backup says so and fails when that place is missing, and `status.sh` fails when it holds
none from the last two days. Nothing is deleted there. A backup contains passwords: store it like one.

### Restore

`restore.sh --list` shows the backups. `restore.sh 2026-12-10` restores the newest backup of that day, `restore.sh
latest` the newest of all, or give the file. It asks for confirmation (or pass `--yes`), then restores the
WenQuest Ops database, the document library files and ERPNext. The configuration inside the backup is unpacked into
`backups/restore-<time>/` for comparison and is not copied over the current `.env`.

### Move to another server

For example from the WenQuest server to the company's own. Checked in CI on a clean machine with a new address
and a library of 371 files, 695 MB: afterwards every file is there and unchanged.

1. New server: install as in chapter 2, with the same modules, the same `company.yaml` and the new address. The new
   version must be the same as the old one or newer.
2. Old server: tell people to stop, then `./backup.sh`. Take the new `backups/wqo-<time>.tar.gz` **and** the whole
   folder `backups/files` (the archive only lists the document files; each file is kept once in that folder).
3. Put both into `backups/` on the new server, keeping the names, and run `./restore.sh backups/wqo-<time>.tar.gz`.
4. People sign in at the new address with their old passwords; the password typed at the new installation no longer
   counts. Compare the number of documents and open a few.
5. What is in `.env` does not come along: the AI key, Microsoft or Google sign-in, outgoing mail. Set it again.
   Programs that send files or readings need the new address; their tokens stay valid.
6. Only then stop the old installation. Keep its last backup until the new server has made its own.

### Upgrade

`upgrade.sh [tag]` backs up first, pulls the new image and restarts; the hub migrates its database when it starts.
If the new version is not healthy within 5 minutes (`WQO_UPGRADE_WAIT` checks, 5 s apart), it goes back by itself:
the previous image, the company manifest, and the database and files from the backup taken just before; it then
says that the upgrade failed. With `--company` it checks the new manifest first (nothing changes if it has errors)
and then creates new warehouses, departments and addresses. The company name, currency and time zone are fixed at
installation.

### ERPNext sync

WenQuest Ops reads ERPNext every 5 minutes (`WQO_SYNC_SECONDS` in `.env`; `0` turns it off): items, warehouses,
customers, suppliers, the stock ledger, sales orders, delivery notes, purchase orders, purchase receipts and quality
inspections, plus deletions. Each change is kept as an event. Only changes since the last run are fetched; an
interrupted run continues where it stopped. The first run after installation may take a few minutes on a large
ERPNext. People with "Change platform settings" can start a run at once (`POST /api/sync/run`);
`GET /api/sync/status` shows what has been read and the last run, including its error if it failed.
After each run the ops hub turns the new events into objects and links (items, orders, receipts, stock levels, ...);
the ontology that defines them is in `wqops/ontology/`.

### AI assistant

The assistant answers questions about orders, stock, suppliers and quality using only the hub's own tools, with the
permissions of the person asking. To use Claude, put the company's Anthropic API key in `.env` as
`WQO_ANTHROPIC_API_KEY` (optionally `WQO_AI_MODEL`) and restart the hub (`docker compose -p wqo up -d hub`).
To use DeepSeek instead, set `WQO_AI_PROVIDER=deepseek` and `WQO_DEEPSEEK_API_KEY`. A deployment in China sets
`WQO_DEPLOYMENT=cn`: the hub then uses only DeepSeek (a model filed for use in China) and sends nothing to Anthropic,
even when an Anthropic key is present; asking for another provider there stops the hub with a clear message
(ADR-0023). The model answers in the language of the person asking (the company's language for documents it drafts).
Without a key a built-in rule engine answers common questions. Every run (question, tools used, answer, number
check, token use) is kept and visible to people with "Configure the AI assistant" (`GET /api/ai/runs?everyone=true`).

### Quality records and signatures

Closing a nonconformance report, approving a disposition that needs approval, completing an 8D and closing a
corrective action are signed: the person re-enters their own WenQuest Ops password. People who sign in only with
Microsoft or Google set a password first (`POST /api/users/password`, or the owner sets one). Signatures and the
quality history cannot be changed or deleted, also not in the database (a trigger rejects it). Disposition types
(for example "Use as is (concession)", which needs approval by another person) are maintained by people who can
change platform settings (`POST /api/quality/dispositions`).

### Document library

People with "Upload documents" drop files, whole folders or zip files on the Documents page (PDF, Word, Excel,
CSV, text and images; at most 50 MB a file and 2,000 files an import). The files are kept on this server in the
`hub-files` volume, once per identical content, and are included in every backup. Text is taken locally; scanned
pages and images are read with Tesseract OCR (English) inside the hub image. Nothing is sent anywhere until someone
chooses "Classify with AI": then the text of each file (for long files the start, the headings and the end) goes to
the company's own model, and the page shows the number of files and an estimate of the tokens first. Without a key
the rules classify the files, with limited accuracy. Every proposal waits for a person; procedures, work
instructions and forms become effective only when someone other than the uploader, confirmer and submitter approves
them with their password.

Capacity: plan disk for the document folders the company will import, plus the same again for each backup kept
(backups are compressed, but PDFs and images hardly shrink). Classifying with the model costs roughly 1 token per 4
characters of text read plus about 1,500 tokens a file.

### Pilot companies on one server (ADR-0025)

From the demo installation, `./tenant.sh new <id> --name "Company" --contact "Owner" --email owner@company.com
--result sign-in.json` installs another company next to it (`../qms-tenants/<id>`, compose project `qms-<id>`,
addresses `<id>.<domain>` and `<id>.<ERPNext domain>`), with only the owner in its manifest and a random first
password written to the result file (send it to the owner, then delete the file). It is refused when less than
1.5 GB of memory is free. `./tenant.sh list` shows them, `stop <id>` / `start <id>` pause one (records kept),
`upgrade-all` upgrades them one after another after the demo. Each gets a daily backup at 04:15 or a little later.

**A second demo company** (ADR-0026 26f): `./tenant.sh demo sewing --company company-sewing.yaml` installs the sewing
machine factory next to the demo (蓝湾缝纫机械（演示）, `sewing.<domain>`), loads its demo data, takes the clean
snapshot and resets it every night at 05:10 with `demo-reset.sh`; trial accounts (ADR-0027) open there too, as
engineering and quality, with the same first password as in the demo. The China deployment runs the command every time
with `--data-version` (a fingerprint of the files the sewing demo data is made from): skipped while it is the version
loaded; when it changed, the company is installed again from nothing (`demo-reinstall.sh out`, install, load, snapshot,
`demo-reinstall.sh in`; about 20 minutes, WenQuest round 132), keeping its trial accounts and the owner's password.

### Automatic deployment to the US server (ADR-0025, 25b)

`.github/workflows/deploy-us.yml` deploys every new image to the US server (the same version as China). Once, the
project lead: makes a key for the user deploy on the server (`ssh-keygen -t ed25519 -N "" -f ~/.ssh/wqo-deploy`,
then append `~/.ssh/wqo-deploy.pub` to `~/.ssh/authorized_keys`), adds the repository secrets `US_DEPLOY_HOST` and
`US_DEPLOY_SSH_KEY` (the private key), and runs the workflow by hand. The installation made by hand in October is
upgraded in place; if its folder does not belong to deploy, `sudo chown -R deploy: <folder>` as the error says.

### Packages and releases (ADR-0039)

`bundles.yaml` lists the packages (Quality + ERP, Quality + CAD, Quality, ERP) and the version of each module in them;
`python tools/bundles.py check` keeps it in step with the code. A release is the manual workflow **Release a package
(test version)**: a GitHub pre-release with `wenquest-ops-<package>-<version>.tar.gz` (this `deploy/` folder with the
hub version pinned in `.release`) and notes in English and Chinese. Releases are at least 7 days apart and made only
when the project lead asks; the download page is updated only after he says it goes live.

### Monitoring

- `https://<domain>/api/health` returns 200 with `{"ok": true, ...}` when the database, ERPNext and the company
  manifest are fine, and 503 with the failing check otherwise. Point your RMM or uptime monitor at it.
- `status.sh` exits with 1 when a check fails; it also shows free disk and the newest backup.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Certificate errors | DNS names point at the server; ports 80/443 open; `docker compose -p wqo logs caddy` |
| `/api/health` says `erpnext: error` | `docker compose -p wqo ps`; ERPNext needs a few minutes after a restart |
| `/api/health` says `database: error` | `docker compose -p wqo logs db`; free disk |
| Setup wizard fails | country, currency and time zone in `company.yaml` must be valid ERPNext values |
| Sync status shows an error | the error names the ERPNext call; check `WQO_ERP_API_KEY`/`SECRET` in `.env` and `/api/health` |
| Out of memory | ERPNext needs 8 GB at least; check `free -h` |

## Security notes

- Only Caddy is reachable from outside; databases and Redis stay on internal Docker networks.
- `.env`, `company/` and `backups/` hold passwords and business data: keep them on this server, mode 600.
- WenQuest Ops never writes to ERPNext without a person confirming it (ADR-0001, ADR-0002).
