"""Constants for the hledger integration."""

from datetime import timedelta

DOMAIN = "hledger"

# Config entry data
CONF_URL = "url"
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_VERIFY_SSL = "verify_ssl"
CONF_NAME = "name"
CONF_PERSON = "person"
CONF_COMMODITY = "commodity"
CONF_CURRENCY = "currency"

# Config entry options
CONF_ACCOUNTS = "accounts"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_EXPENSE_PREFIX = "expense_prefix"
CONF_UPCOMING_DAYS = "upcoming_days"
CONF_OVERDUE_DAYS = "overdue_days"
CONF_HIDE_TAGS = "hide_tags"
CONF_ONLY_ACCOUNTS = "only_accounts"
CONF_REAL_ONLY = "real_only"
CONF_NAME_TAG = "name_tag"
CONF_COST_MODE = "cost_mode"
CONF_COST_ACCOUNT = "cost_account"

COST_MODES = ("expenses", "outflow")
DEFAULT_COST_MODE = "expenses"

DEFAULT_SCAN_INTERVAL = 300  # seconds
MIN_SCAN_INTERVAL = 30
MAX_SCAN_INTERVAL = 86400
DEFAULT_EXPENSE_PREFIX = "expenses"
DEFAULT_UPCOMING_DAYS = 7
MAX_UPCOMING_DAYS = 365
DEFAULT_OVERDUE_DAYS = 30
MAX_OVERDUE_DAYS = 3650

ITEM_CEILING = 1000
WRITE_PROBE_INTERVAL = timedelta(hours=1)
REQUEST_TIMEOUT = 30  # seconds

# The hledger.balance action
SERVICE_BALANCE = "balance"
CARD_URL = "/hledger_static/hledger-budget-card.js"
