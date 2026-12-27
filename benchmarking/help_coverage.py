"""Count exact postcode searches with a result or a recorded phone, without calling a model.

Run python -m benchmarking.help_coverage from the repository root. Two read-only
queries per need replace thousands of individual requests to the live directory.
"""

from src.sparql_client import HELP_NEEDS, SparqlClient, present


def coverage(services, facilities):
    """Facility matches can fill an empty postcode, never supplement a service hit."""
    # find_help uses startswith, so even a stored trailing space matches five digits.
    covered, phones = set(), set()
    for row in services:
        code = (row["postal_code"] or "")[:5]
        if len(code) == 5 and code.isascii() and code.isdigit():
            covered.add(code)
            if present(row["telephone"]):
                phones.add(code)
    added = {r["postal_code"] for r in facilities} - covered
    added_phones = {r["postal_code"] for r in facilities if present(r["telephone"])} & added
    return len(covered), len(covered | added), len(phones), len(phones | added_phones)


def main():
    client = SparqlClient()
    print("need,service_postcodes,combined_postcodes,service_with_phone,combined_with_phone")
    counts = []
    for need, terms in HELP_NEEDS.items():
        services = client.select("list_help_services_by_terms", terms="|".join(terms))
        facilities = client.help_facilities(need, prefix="")
        counts.append(coverage(services, facilities))
        print(need, *counts[-1], sep=",")
    print("total", *map(sum, zip(*counts)), sep=",")


if __name__ == "__main__":
    main()
