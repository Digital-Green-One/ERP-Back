"""
Automatic barcodes for products.

Generated codes are EAN-13 numbers in the GS1 "restricted circulation" range (prefix 20–29), which is
reserved for in-store use — so they can never clash with a manufacturer's real retail barcode.
Every code is unique across the piece, pack and carton barcode of every product.
"""
import secrets

from django.db.models import Q

PREFIX = '20'
BARCODE_FIELDS = ('barcode', 'pack_barcode', 'carton_barcode')


def ean13_check_digit(first12: str) -> str:
    """Standard EAN-13 check digit: weights 1,3,1,3… over the first 12 digits."""
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(first12))
    return str((10 - total % 10) % 10)


def is_valid_ean13(code: str) -> bool:
    return len(code) == 13 and code.isdigit() and ean13_check_digit(code[:12]) == code[12]


def code_in_use(model, code, exclude_pk=None):
    qs = model.objects.filter(Q(barcode=code) | Q(pack_barcode=code) | Q(carton_barcode=code))
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs.exists()


def generate_unique_code(model, exclude_pk=None, reserved=()):
    """A fresh EAN-13 that no product uses (and that isn't in `reserved`)."""
    for _ in range(100):
        body = PREFIX + f'{secrets.randbelow(10 ** 10):010d}'
        code = body + ean13_check_digit(body)
        if code not in reserved and not code_in_use(model, code, exclude_pk):
            return code
    raise RuntimeError('Could not generate a unique barcode — try again.')


def fill_missing_barcodes(product):
    """
    Give the product a piece barcode, and a pack / carton barcode when it is sold in packs / cartons,
    wherever one is missing. Returns the names of the fields it set.
    """
    model = type(product)
    wanted = {
        'barcode': True,
        'pack_barcode': (product.pack_size or 1) > 1,
        'carton_barcode': (product.carton_size or 1) > 1,
    }
    changed = []
    for field in BARCODE_FIELDS:
        if wanted[field] and not (getattr(product, field) or '').strip():
            taken_here = {getattr(product, f) for f in BARCODE_FIELDS if getattr(product, f)}
            setattr(product, field, generate_unique_code(model, product.pk, reserved=taken_here))
            changed.append(field)
    return changed
