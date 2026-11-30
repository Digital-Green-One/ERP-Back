import re


def normalize_phone(raw):
    """
    One canonical form per phone number so lookups match however it was typed.
    Bangladesh numbers: '+880 1712-345678', '8801712345678', '1712345678' → '01712345678'.
    Other numbers are reduced to their digits.
    """
    digits = re.sub(r'\D', '', str(raw or ''))
    if digits.startswith('880') and len(digits) == 13:
        return '0' + digits[3:]
    if digits.startswith('1') and len(digits) == 10:
        return '0' + digits
    return digits
