"""
Payroll: salary structures → a month's payslips (from HR attendance and leave) → approval → payment.

Monthly pay  = (basic + allowances) × share of the month employed − unpaid days × day rate
Daily wage   = (days worked + paid leave days) × daily rate + allowances
Piece rate   = pieces produced × rate per product (feature payroll.piece_rate) + allowances
Then advance recovery and any manual lines (bonus, fine …). Approval publishes payroll.run_approved,
payment goes through PaymentService (type salary): this module never calls accounting.
"""

from .base import CENT, money
from .payroll import month_bounds, PayrollService, ZERO
from .advance import AdvanceService
