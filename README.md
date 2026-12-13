# Najjar Dent

[![Tests on main](https://github.com/Alinajjar9/Najjars_Dent/actions/workflows/tests.yml/badge.svg?branch=main&event=push)](https://github.com/Alinajjar9/Najjars_Dent/actions/workflows/tests.yml)

A local PySide6 desktop app for monthly dental lab worksheets. Each sheet belongs to one doctor and one calendar month.

## Run

Install Python 3.14 and `uv`, then run this command from the project directory.

```bash
uv run najjars-dent
```

## Windows package

Open the [latest GitHub release](https://github.com/Alinajjar9/Najjars_Dent/releases/latest) and download `NajjarDent.exe` under **Assets**. Run it directly on Windows x64. The single executable includes Python, Qt and the app assets.

Each push to `main`, including a merged pull request, advances the patch version from `0.2.0` through `0.2.9`, then rolls over to `0.3.0`. A push that already sets a new version uses that version. **Package Windows** runs the Windows tests and startup check, publishes the EXE, and verifies its checksum before deleting older Windows releases. Git tags are kept. GitHub Actions needs permission to push version commits to `main` and manage tags and releases.

To publish the current version, choose **Actions → Package Windows → Run workflow** on `main` with **Publish the Windows EXE to GitHub Releases** checked. Each version tag identifies one commit. For a test build, clear the checkbox and download the EXE from the run's **Artifacts** section.

To build locally on Windows with `uv`, run this from the project directory. The executable is written to `dist/NajjarDent.exe`.

```powershell
uv run --locked --group packaging pyinstaller --noconfirm --clean NajjarDent.spec
```

## Use the ledger

1. On **Doctors**, select a doctor and choose **Open doctor**, or choose **Add doctor**. **Archive doctor** hides a doctor after you type the exact name. To bring back all their months and history, choose **Archived doctors**, select the name and click **Restore doctor**.
   To remove an archived doctor, select **Archived doctors → Delete permanently** and type the name again exactly as shown. This deletes their worksheets, entries, history, notes, payments and pending drafts, then compacts the database to reclaim space. You can reuse the name for a new, empty record. Existing backups, separately retained draft copies and exported PDFs may still contain the old data.
2. Select a year, then click a month to open its worksheet. A check mark means the worksheet is saved.
   To mark payment status manually, use the dropdown arrow on the month or right-click the tile. Choose red for **Not paid yet**, yellow for **Partially paid**, green for **Fully paid**, or **Clear color**. Each color belongs to one doctor and month. Choosing a color leaves the worksheet and payments unchanged, and recording a payment leaves the color unchanged.
3. **Add entry** opens the same six fields on every sheet. Enter the patient, work type, number of teeth, net price, entry date and exit date. You can mix Hebrew and English, write several lines of work, and enter a tooth count like `1 + 1`. Both dates are optional and use `DD/MM/YYYY`. Older worksheets show the original date as the entry date.
4. Double-click an entry to edit it, or select it and choose **Edit** or **Remove**.
5. **Add note** saves a message for that month. **Edit note** lets you change it or clear it. It appears before the totals in the PDF.
6. **Add payment** records an amount, payment type in your own words, and date. Choose **Edit** beside a payment to change or remove it. Each payment reduces the total including VAT. An overpayment appears as credit on that sheet.
7. **History** lets you preview earlier entries, notes and payments. **Restore version** saves the selected worksheet as a new version. You can still open the version it replaced.
8. **Save PDF** exports the current worksheet with net total, VAT, total including VAT, each payment and the remaining balance.

## Settings

Open the gear in the header. **Dark mode** changes immediately and stays selected even if you cancel. Choose **Save settings** to apply the other preferences.

- **PDF language** selects English, Hebrew or both for the headings and month. Entered text stays in its original language.
- **Black-and-white PDFs** uses high-contrast text, dark grid lines and a grayscale logo for future PDF exports only. It starts off.
- **On screen** and **In PDFs** adjust text sizes independently from 0.5× to 2×.
- **VAT for all sheets** starts at 18% on a new installation. Select **Edit rate**, enter a positive percentage, save and confirm. The current rate applies to every month, history preview and new export. Previously exported PDF files stay unchanged.
- **Check size** measures the local database file, including history. Hover over the result for the exact number of bytes. Exported PDFs are separate.

## Protect your data

Open **Settings → Backups…** to see when the app last backed up the ledger. **Open folder** shows your local backups in the file manager. **Save a copy…** creates a separate, dated backup in a folder you choose.

**Set up a second drive.** Under **Automatic backups**, select **Choose folder…** and choose a private folder on a separate encrypted drive. Najjar Dent creates its own folder there and starts copying when you close the Backups window. Hover over the displayed location for the full path. This option starts off. **Turn off** stops future copies and leaves existing files in place.

The ledger, drafts, backups and PDFs contain private data. The app does not encrypt these files. Copies on the same drive can all be lost together. If the second drive is unavailable, the app continues local backups, warns you and retries. Reconnect the drive and check that its latest backup updates.

### What gets saved

- On Linux the ledger normally lives at `~/.local/share/Najjar Dent/ledger.sqlite3`. One app window can open the ledger at a time. Each changed worksheet save creates a compressed version in SQLite. Older JSON versions are still readable.
- As you type, the form saves a local draft in `drafts/` about every 0.4 seconds. Reopen the same month after an interruption to resume it. A sudden shutdown can still lose the last keystrokes. If the worksheet changed, use **Show Details** to review your text and keep a separate copy before continuing.
- For a ledger with doctors, Najjar Dent checks for changes every five seconds and again on exit. It verifies the backup before replacing `backups/latest.sqlite3` and keeps the first backup from each of the last seven backup days. A configured second drive gets the same rotation. The app keeps manual, pre-upgrade and pre-restore copies separately.
- A ledger backup includes active and archived doctors, month colors, all worksheets, history, notes and payments. Preferences, drafts and exported PDFs live separately. Check the VAT rate in Settings after moving to another computer, since the current rate applies to every month.

### Recover the whole ledger

For a single mistake, use the worksheet’s **History** or **Archived doctors** first. A whole-ledger restore changes every doctor and month.

1. Open **Settings → Backups… → Restore from file…**. If the app detects a damaged ledger or a missing ledger with local recovery files, it offers recovery at startup.
2. Choose a trusted `.sqlite3` backup and type `RESTORE`. The app checks the backup before importing it. It keeps an existing populated ledger in `backups/before-restore-*.sqlite3`. To reverse the restore, repeat these steps with that copy.
3. Check your doctors and most recent worksheets. Startup recovery preserves a damaged original as `backups/damaged-*.original`. If recovery reports journal files, keep the whole folder together and get help before moving any files.

## Code map

The package lives in `src/najjars_dent/`.

- `app.py` starts Qt and opens the database.
- `models.py` defines the six columns, records, money calculations and date formats.
- `ledger.py` reads and writes doctors, sheets and versions in SQLite.
- `storage.py` validates data and reads old and new snapshot formats. `backups.py` handles verified copies and recovery.
- `ui/main_window.py` connects the screens and handles saves. The forms live in `ui/dialogs.py` and `ui/monthly.py`.
- `ui/editors.py` and `ui/drafts.py` handle unfinished work. `ui/backups.py` runs background backups and provides the recovery controls.
- `preferences.py` stores settings between sessions.
- `pdf.py` draws the report and handles page breaks. The logos and stylesheet live in `assets/`.

## Tests

GitHub runs the suite on each branch push and when a pull request opens, reopens or receives new commits. Open **Checks → Test Python 3.14** on a PR or **Actions → Tests** in the repository to see the result. The run summary lists failures and skipped tests. Choose **Run workflow** to test a branch manually.

Run `uv run python -m unittest discover -s tests -v`. The tests use temporary databases and settings. The color rendering test uses Poppler’s `pdftoppm` when available.
