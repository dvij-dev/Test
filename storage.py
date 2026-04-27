# ============================================================
# storage.py — Google Sheets integration
# Uses gspread with service account auth
# Writes in batches for efficiency
# ============================================================
import time
from typing import Optional

import gspread
from gspread.exceptions import APIError, SpreadsheetNotFound, WorksheetNotFound

from utils.logger import get_logger
from enrichment import Lead
from config import CREDENTIALS_FILE, SPREADSHEET_NAME, WORKSHEET_NAME

# Import ScoredLead lazily to avoid circular imports
def _get_scored_lead_class():
    try:
        from scorer import ScoredLead
        return ScoredLead
    except ImportError:
        return None

logger = get_logger()

# Batch size for writing — avoid API quota issues
BATCH_SIZE = 50


class SheetsStorage:
    """
    Manages connection and write operations to Google Sheets.
    - Initializes sheet with headers if empty
    - Writes leads in batches
    - Deduplicates by domain before writing
    """

    def __init__(self):
        self.client: Optional[gspread.Client] = None
        self.sheet: Optional[gspread.Worksheet] = None
        self._existing_domains: set[str] = set()

    def connect(self) -> bool:
        """Authenticate and open the target spreadsheet."""
        try:
            self.client = gspread.service_account(filename=CREDENTIALS_FILE)
            spreadsheet = self.client.open(SPREADSHEET_NAME)

            try:
                self.sheet = spreadsheet.worksheet(WORKSHEET_NAME)
                logger.info(f"[Storage] Opened existing worksheet: '{WORKSHEET_NAME}'")
            except WorksheetNotFound:
                self.sheet = spreadsheet.add_worksheet(
                    title=WORKSHEET_NAME, rows=1000, cols=20
                )
                logger.info(f"[Storage] Created new worksheet: '{WORKSHEET_NAME}'")

            self._initialize_headers()
            self._load_existing_domains()
            return True

        except FileNotFoundError:
            logger.error(f"[Storage] Credentials file not found: {CREDENTIALS_FILE}")
        except SpreadsheetNotFound:
            logger.error(f"[Storage] Spreadsheet not found: '{SPREADSHEET_NAME}'. "
                         f"Make sure it's shared with the service account email.")
        except Exception as e:
            logger.error(f"[Storage] Connection error: {e}")

        return False

    def _initialize_headers(self):
        """Add header row if sheet is empty."""
        try:
            first_row = self.sheet.row_values(1)
            if not first_row:
                headers = Lead.sheet_headers()
                self.sheet.insert_row(headers, index=1)
                self._format_headers()
                logger.info("[Storage] Headers initialized")
        except Exception as e:
            logger.warning(f"[Storage] Header init warning: {e}")

    def _format_headers(self):
        """Bold the header row."""
        try:
            self.sheet.format("1:1", {
                "textFormat": {"bold": True},
                "backgroundColor": {"red": 0.2, "green": 0.2, "blue": 0.2},
            })
        except Exception:
            pass  # Formatting is cosmetic — don't fail on it

    def _load_existing_domains(self):
        """Load existing domain column to avoid duplicates."""
        try:
            # Domain is in column 4 (index 3)
            all_values = self.sheet.get_all_values()
            for row in all_values[1:]:  # skip header
                if len(row) >= 4 and row[3]:
                    self._existing_domains.add(row[3].lower())
            logger.info(f"[Storage] Loaded {len(self._existing_domains)} existing domains")
        except Exception as e:
            logger.warning(f"[Storage] Could not load existing domains: {e}")

    def is_duplicate_domain(self, domain: str) -> bool:
        return domain.lower() in self._existing_domains

    def is_duplicate(self, lead) -> bool:
        ScoredLead = _get_scored_lead_class()
        if ScoredLead and isinstance(lead, ScoredLead):
            return self.is_duplicate_domain(lead.lead.domain)
        return self.is_duplicate_domain(lead.domain)

    def write_leads(self, leads: list) -> int:
        """
        Write leads to Google Sheets in batches.
        Accepts both Lead and ScoredLead objects.
        Skips duplicates. Returns count of new leads written.
        """
        # Normalize: extract Lead from ScoredLead if needed
        ScoredLead = _get_scored_lead_class()
        flat_leads = []
        for l in leads:
            if ScoredLead and isinstance(l, ScoredLead):
                flat_leads.append(l)
            else:
                flat_leads.append(l)
        if not self.sheet:
            logger.error("[Storage] Not connected. Call connect() first.")
            return 0

        ScoredLead = _get_scored_lead_class()

        def get_domain(l):
            if ScoredLead and isinstance(l, ScoredLead):
                return l.lead.domain
            return l.domain

        new_leads = [l for l in flat_leads if not self.is_duplicate_domain(get_domain(l))]
        if not new_leads:
            logger.info("[Storage] No new leads to write (all duplicates)")
            return 0

        logger.info(f"[Storage] Writing {len(new_leads)} new leads ({len(leads) - len(new_leads)} skipped as duplicates)")

        written = 0
        for i in range(0, len(new_leads), BATCH_SIZE):
            batch = new_leads[i: i + BATCH_SIZE]
            rows = [lead.to_sheet_row() for lead in batch]

            try:
                self.sheet.append_rows(rows, value_input_option="USER_ENTERED")
                for lead in batch:
                    self._existing_domains.add(get_domain(lead).lower())
                written += len(batch)
                logger.info(f"[Storage] Batch written: {written}/{len(new_leads)}")

                # Respect Google Sheets API quota (100 req/100s)
                if i + BATCH_SIZE < len(new_leads):
                    time.sleep(2)

            except APIError as e:
                logger.error(f"[Storage] API error writing batch: {e}")
                if "429" in str(e) or "quota" in str(e).lower():
                    logger.warning("[Storage] Rate limited — waiting 60s")
                    time.sleep(60)
                    # Retry once
                    try:
                        self.sheet.append_rows(rows, value_input_option="USER_ENTERED")
                        written += len(batch)
                    except Exception as retry_e:
                        logger.error(f"[Storage] Retry failed: {retry_e}")
            except Exception as e:
                logger.error(f"[Storage] Unexpected write error: {e}")

        return written

    def write_single(self, lead: Lead) -> bool:
        """Write a single lead immediately."""
        return self.write_leads([lead]) > 0

    def get_lead_count(self) -> int:
        """Return current number of data rows (excluding header)."""
        try:
            return max(0, len(self.sheet.get_all_values()) - 1)
        except Exception:
            return 0
