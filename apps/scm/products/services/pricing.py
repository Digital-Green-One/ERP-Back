from decimal import Decimal, ROUND_HALF_UP

from ..models import Product


MONEY_PLACES = Decimal('0.01')


def money(value):
    return Decimal(value).quantize(MONEY_PLACES, rounding=ROUND_HALF_UP)


class PricingService:
    """Retail / wholesale tiers and loose / pack / carton units."""

    UNIT_TYPES = ('piece', 'pack', 'carton')
    WHOLESALE_TYPES = ('wholesale', 'distributor')

    @staticmethod
    def unit_size(product, unit_type):
        if unit_type == 'carton':
            return max(product.carton_size, 1)
        if unit_type == 'pack':
            return max(product.pack_size, 1)
        return 1

    @staticmethod
    def piece_price(product, pieces, customer_type='retail'):
        """
        Retail price for small quantities; wholesale price for wholesale customers
        or when the quantity reaches the product's wholesale_min_qty.
        e.g. 1 pc = 3.00 (retail), 10 pcs or more = 2.50 each (wholesale)
        """
        if product.wholesale_price > 0:
            if customer_type in PricingService.WHOLESALE_TYPES:
                return product.wholesale_price
            if product.wholesale_min_qty > 0 and Decimal(str(pieces)) >= product.wholesale_min_qty:
                return product.wholesale_price
        return product.retail_price

    @staticmethod
    def unit_price(product, unit_type, quantity, customer_type='retail'):
        """Price for ONE sale unit (one piece, one pack or one carton)."""
        if unit_type == 'carton' and product.carton_price > 0:
            return product.carton_price
        if unit_type == 'pack' and product.pack_price > 0:
            return product.pack_price
        size = PricingService.unit_size(product, unit_type)
        if unit_type in ('pack', 'carton'):
            # A whole pack/carton without its own price is sold at the wholesale rate
            base = product.wholesale_price if product.wholesale_price > 0 else product.retail_price
            return base * size
        return PricingService.piece_price(product, Decimal(str(quantity)) * size, customer_type)

    @staticmethod
    def lookup_barcode(code):
        """Find the product for a scanned code and detect the unit (loose / pack / carton)."""
        if not code:
            return None, None
        active = Product.objects.filter(is_active=True)
        for field, unit_type in (('barcode', 'piece'), ('pack_barcode', 'pack'), ('carton_barcode', 'carton')):
            product = active.filter(**{field: code}).prefetch_related('inventory_records__warehouse').first()
            if product:
                return product, unit_type
        product = active.filter(sku=code).prefetch_related('inventory_records__warehouse').first()
        return (product, 'piece') if product else (None, None)

    @staticmethod
    def calculate_price(product, quantity, customer_type='retail'):
        """
        Returns the best price for a quantity in pieces, splitting into cartons, packs and loose pieces.

        Example: retail_price=25, pack_size=6, pack_price=130, customer buys 7 pcs
          → 1 pack (6) at 130 + 1 loose at 25 = 155
        """
        qty = int(quantity)
        base_price = PricingService.piece_price(product, qty, customer_type)
        cost_per_piece = product.cost_price

        remaining = qty
        breakdown = []
        total = Decimal('0')

        for unit_type, size, price in (
            ('carton', product.carton_size, product.carton_price),
            ('pack', product.pack_size, product.pack_price),
        ):
            if size > 1 and price > 0 and remaining >= size:
                count = remaining // size
                remaining = remaining % size
                subtotal = count * price
                total += subtotal
                breakdown.append({
                    'unit': unit_type,
                    'qty': int(count),
                    'unit_size': size,
                    'price_per_unit': str(price),
                    'subtotal': str(subtotal),
                })

        if remaining > 0:
            loose_total = remaining * base_price
            total += loose_total
            breakdown.append({
                'unit': 'piece',
                'qty': int(remaining),
                'unit_size': 1,
                'price_per_unit': str(base_price),
                'subtotal': str(loose_total),
            })

        cost = money(qty * cost_per_piece)
        total = money(total)
        return {
            'total': str(total),
            'breakdown': breakdown,
            'price_tier': 'wholesale' if base_price == product.wholesale_price and base_price != product.retail_price else 'retail',
            'total_cost': str(cost),
            'per_unit_cost': str(cost_per_piece),
            'profit': str(total - cost),
            'margin_pct': str(round(((total - cost) / total * 100), 2)) if total > 0 else '0',
        }
