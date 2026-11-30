"""
The general ledger's two doors:
- ChartService: which account to use for a purpose (receivable, a money account, an expense category …)
- JournalService: the only place journal entries are written — balanced, never twice, never in a closed period
"""

from .chart import ChartService, DEFAULT_CODES, MONEY_TYPES
from .journal import CENT, JournalService, money, ZERO
