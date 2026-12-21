def final_price(amount: int) -> int:
    if amount <= 0:
        raise ValueError("amount must be positive")
    if amount >= 5000:
        return amount * 95 // 100
    return amount
