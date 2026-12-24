"""Original fictional examples. Labels and routing outcomes come from inference."""

EXAMPLES = {
    "mortgage_01": (
        "Escrow payment increase",
        "My mortgage servicer increased my monthly mortgage payment after an escrow "
        "review. I sent proof that my property taxes were paid, but the new mortgage "
        "statement still shows the same escrow shortage. I need a corrected statement.",
    ),
    "account_01": (
        "Closed checking account",
        "My bank closed my checking account without notice. My direct deposit went "
        "into the account the day before it closed. The bank has not mailed me a "
        "check for the remaining balance in my checking account.",
    ),
    "card_01": (
        "Duplicate card charge",
        "My credit card statement lists the same purchase twice. I disputed the "
        "duplicate charge with my credit card issuer. The merchant issued a refund "
        "but my credit card balance still includes both charges.",
    ),
    "report_01": (
        "Unfamiliar credit inquiry",
        "I disputed an unauthorized hard inquiry on my credit report with the "
        "credit reporting agency. My updated credit report still shows the inquiry "
        "even though I never applied for that account.",
    ),
    "collection_01": (
        "Repeated collection calls",
        "A debt collector keeps calling me at work to collect a debt I do not owe. "
        "I mailed the collection agency a debt validation letter but the debt "
        "collector continues calling without validating the debt.",
    ),
    "transfer_01": (
        "Missing money transfer",
        "I sent money overseas using a money transfer service. The recipient never "
        "received the funds. The money transfer company says the wire transfer was "
        "completed and refuses to refund the transfer fee.",
    ),
    "student_01": (
        "Student loan payment plan",
        "My federal student loan servicer has not processed my income driven "
        "repayment application. My student loans are still in forbearance and "
        "my qualifying payments for public service loan forgiveness are missing.",
    ),
    "vehicle_01": (
        "Car title after payoff",
        "I paid off my auto loan last month. The auto finance company has not "
        "released the lien on my vehicle or sent the car title. The dealership "
        "says the vehicle loan still shows a balance.",
    ),
    "dispute_01": (
        "Card on a credit report",
        "I found a credit card I never opened on my credit report. My bank closed "
        "the account but the balance remains on my report.",
    ),
    "mixed_01": (
        "Closure and collection call",
        "The bank closed my checking account. A few days later a collector called "
        "about a credit card I never opened. I cannot tell if the two are connected.",
    ),
    "unclear_01": (
        "No reply from support",
        "I called twice about the problem and was told someone would get back to me. "
        "I am still waiting for an explanation of what happened.",
    ),
}
