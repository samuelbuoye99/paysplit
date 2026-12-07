def naira(kobo: int) -> str:
    """Format an amount in kobo as naira, using integer maths only."""
    sign = "-" if kobo < 0 else ""
    kobo = abs(kobo)
    return f"{sign}₦{kobo // 100:,}.{kobo % 100:02d}"
