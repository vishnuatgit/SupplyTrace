# Tag names that can hold the transaction ID and the amount, most specific first.
ID_TAGS = ("TransactionID", "InvoiceID", "DocumentID", "ID")
AMOUNT_TAGS = ("PayableAmount", "TotalAmount", "InvoiceAmount", "Amount", "Total")

# A bare <ID> only counts this close to the root (counted in path segments), and not
# inside a line, payment, party or account element, so the ID of one of those (e.g.
# InvoiceLine.ID, PayeeFinancialAccount.ID) is never mistaken for the transaction ID.
MAX_GENERIC_ID_DEPTH = 3
NON_INVOICE_ID_PARENTS = {"SUPPLIER", "SELLER", "BUYER", "CUSTOMER", "ITEM", "DELIVERY"}
NON_INVOICE_ID_SUFFIXES = ("LINE", "PARTY", "ACCOUNT", "MEANS", "TERMS")


def generic_id_counts(parts: list[str]) -> bool:
    """
    Whether a bare <ID> at this path (its segments, in any case) may be the
    transaction ID: close to the root, and not inside a line, payment, party or account.
    """
    if len(parts) > MAX_GENERIC_ID_DEPTH:
        return False
    parent = parts[-2].upper() if len(parts) > 1 else ""
    return parent not in NON_INVOICE_ID_PARENTS and not parent.endswith(NON_INVOICE_ID_SUFFIXES)


def _uppercase_keys(raw_data: dict) -> dict:
    """The document's flattened keys, uppercased, with stripped values (meta keys left out)."""
    return {
        str(key).strip().upper(): value.strip() if value else ""
        for key, value in raw_data.items()
        if key != "_source_file"
    }


def _first_key(data: dict, tags: tuple, restrict_generic_id: bool = False) -> str | None:
    """
    The first key whose last segment is one of `tags` and whose value is not empty.
    Earlier tags win over later ones. With restrict_generic_id, a bare ID only
    counts where generic_id_counts() allows it.
    """
    for tag in (t.upper() for t in tags):
        for key, value in data.items():
            parts = key.split(".")
            if parts[-1] != tag or not value:
                continue
            if restrict_generic_id and tag == "ID" and not generic_id_counts(parts):
                continue
            return key
    return None


def _field_sources(data: dict) -> dict:
    return {
        "ID": _first_key(data, ID_TAGS, restrict_generic_id=True),
        "AMOUNT": _first_key(data, AMOUNT_TAGS),
    }


class XMLParser:
    """
    Standardizes parsed XML data into a consistent, uppercase-keyed format.
    Intelligently maps deeply nested enterprise keys to standard pipeline keys.
    """

    @staticmethod
    def field_sources(raw_data: dict) -> dict:
        """
        The flattened key (uppercased) that the ID and the AMOUNT are taken
        from, or None when the document has no usable value for that field.
        """
        return _field_sources(_uppercase_keys(raw_data or {}))

    @staticmethod
    def standardize(raw_data: dict) -> dict:
        """
        Takes flat dictionary output from XMLLoader (using dot-notation for nested tags).
        Converts keys to uppercase and extracts standard 'ID' and 'AMOUNT' fields
        regardless of their nesting depth or naming conventions.
        """
        if not raw_data:
            return {}

        standardized_data = {}
        # Keep meta tags untouched
        if "_source_file" in raw_data:
            standardized_data["_source_file"] = raw_data["_source_file"]

        # Every document key, uppercased
        data = _uppercase_keys(raw_data)
        standardized_data.update(data)

        # Map ID and AMOUNT. Specific tags win over generic ones (see ID_TAGS).
        sources = _field_sources(data)
        standardized_data["ID"] = data[sources["ID"]] if sources["ID"] else ""
        standardized_data["AMOUNT"] = data[sources["AMOUNT"]] if sources["AMOUNT"] else ""

        return standardized_data
