"""Offline checks for find_social_help and its postcode coverage report."""

import pytest

from benchmarking.help_coverage import coverage
from src.sparql_client import HELP_FACILITY_PATTERNS, HELP_NEEDS, SparqlClient, load_query
from tests.helpers import LocalSparqlClient, load_graph


def row(name, telephone=None, postal_code="10115"):
    return {
        "service": f"cdf:{name}", "name": name, "category": "Schuldnerberatung",
        "facility_name": "Beratungsstelle", "street": "Weg 1", "postal_code": postal_code,
        "city": "Berlin", "telephone": telephone, "email": None,
    }


class StubClient(SparqlClient):
    """Returns canned rows instead of calling the endpoint; remembers the query it got."""

    def __init__(self, rows):
        super().__init__(endpoint="stub://")
        self.canned, self.seen = rows, []

    def select(self, query_name, /, **params):
        self.seen.append((query_name, params))
        return list(self.canned)


def test_each_need_has_a_facility_pattern():
    assert HELP_FACILITY_PATTERNS.keys() == HELP_NEEDS.keys()


def test_unknown_need_lists_valid_needs():
    result = StubClient([]).find_help("pizza")
    assert "error" in result and result["valid_needs"] == list(HELP_NEEDS)


def test_need_is_case_and_space_insensitive_and_uses_its_terms():
    client = StubClient([row("A")])
    client.find_help("  DEBT ")
    assert client.seen == [("list_help_services_by_terms", {"terms": "schuldner|insolvenz"})]


def test_entries_with_phone_come_first_and_missing_stays_null():
    result = StubClient([row("no-phone"), row("with-phone", "030 123")]).find_help("debt")
    assert [r["service"] for r in result["results"]] == ["with-phone", "no-phone"]
    assert result["results"][1]["telephone"] is None


def test_limit_is_clamped_and_total_is_reported():
    result = StubClient([row(str(i)) for i in range(30)]).find_help("debt", limit=99)
    assert result["total_matches"] == 30 and result["showing"] == 10 == len(result["results"])
    assert StubClient([row("x")]).find_help("debt", limit=0)["showing"] == 1


def test_postal_code_prefix_filters():
    result = StubClient([row("a", postal_code="10997"), row("b", postal_code="12043"),
                         row("c", postal_code=None)]).find_help("debt", postal_code_prefix="10")
    assert [r["service"] for r in result["results"]] == ["a"]


def test_injection_in_need_is_not_a_valid_need():
    client = StubClient([])
    assert "error" in client.find_help('debt" ) } DROP')
    assert client.seen == []  # never reached the query


def test_terms_are_escaped_in_the_query_file():
    query = load_query("list_help_services_by_terms", terms="schuldner|insolvenz")
    assert '"schuldner|insolvenz"' in query


@pytest.mark.parametrize("need,match,unrelated", [
    ("debt", "Schuldner- und Insolvenzberatung", "Insolvenzgericht"),
    ("housing", "Notübernachtung für Frauen", "Betreutes Wohnen"),
    ("family", "Erziehungs- und Familienberatung", "Kindertagesstätte Sonnenblume"),
    ("family", "Ehe-, Familien- und Lebensberatung", "Familienzentrum mit Kindergarten"),
    ("family", "Beratungsstelle für Ehe-, Familien- u. Lebensfragen", "Familien- und Sportfest"),
    ("elderly", "Caritas-Sozialstation", "Tagespflege für Kinder"),
    ("elderly", "Ambulante Pflege Mitte", "Ambulante Beratung"),
    ("elderly", "Hauskrankenpflege", "Krankenhaus"),
    ("addiction", "SUCHTBERATUNGSSTELLE", "Nachfolger gesucht"),
    ("migration", "Jugendmigrationsdienst", "Museum für Migration"),
    ("migration", "Flüchtlings-/Integrationsberatungsstelle", "Integrationskindergarten"),
    ("migration", "Flüchtlings- und Integrationsberatung", "Integrationskurs"),
])
def test_local_name_candidates(need, match, unrelated):
    client = LocalSparqlClient(load_graph(f"""
        cdf:a a schema:PostalAddress ; schema:postalCode "01234" .
        cdf:yes a org:OrganizationalUnit ; schema:name "{match}" ; schema:address cdf:a .
        cdf:no a org:OrganizationalUnit ; schema:name "{unrelated}" ; schema:address cdf:a .
    """))
    result = client.find_help(need, postal_code_prefix=" 012 ")
    assert [r["facility"] for r in result["results"]] == [match]
    assert result["results"][0]["telephone"] is None


def test_facility_description_is_evidence_but_does_not_trigger_a_match():
    client = LocalSparqlClient(load_graph(f"""
        cdf:a a schema:PostalAddress ; schema:postalCode "18437" .
        cdf:office a org:OrganizationalUnit ; schema:name "Caritas-Sozialstation Stralsund" ;
            schema:address cdf:a ; schema:description "Pflege zu Hause, Hauskrankenpflege {'x' * 500}" .
        cdf:other a org:OrganizationalUnit ; schema:name "Beratungsstelle" ;
            schema:address cdf:a ; schema:description "Kontakt zur Schuldnerberatung" .
    """))
    candidate, = client.find_help("elderly", postal_code_prefix="18437")["results"]
    assert candidate["match_source"] == "facility_name"
    assert "Hauskrankenpflege" in candidate["description"]
    assert candidate["description"].endswith("…") and len(candidate["description"]) < 300
    empty = client.find_help("debt", postal_code_prefix="18437")
    assert empty["results"] == [] and "match_source" not in empty


def test_listed_offer_is_need_specific_and_must_be_a_whole_list_item():
    client = LocalSparqlClient(load_graph("""
        cdf:a a schema:PostalAddress ; schema:postalCode "06773" .
        cdf:office a org:OrganizationalUnit ; schema:name "Zentrum" ; schema:address cdf:a ;
            schema:availableService "Nachsorge", "Ambulante Beratung / Sucht- und Drogenberatung" .
        cdf:other a org:OrganizationalUnit ; schema:name "Büro" ; schema:address cdf:a ;
            schema:availableService "Ambulante Beratung / Sucht- und Drogenberatung im Justizvollzug" .
    """))
    candidate, = client.find_help("addiction", postal_code_prefix="06773")["results"]
    assert candidate["facility"] == "Zentrum" and candidate["match_source"] == "available_service"
    assert not client.find_help("family", postal_code_prefix="06773")["results"]


def test_name_search_counts_facilities_with_multiple_addresses_once():
    client = LocalSparqlClient(load_graph("""
        cdf:office a org:OrganizationalUnit ; schema:name "Migrationsberatung" ;
            schema:address cdf:a, cdf:b, cdf:c .
        cdf:a a schema:PostalAddress ; schema:postalCode "01234" ; schema:streetAddress "A" .
        cdf:b a schema:PostalAddress ; schema:postalCode "12681" ; schema:streetAddress "B" .
        cdf:c a schema:PostalAddress ; schema:postalCode "12682" ; schema:streetAddress "C" .
    """))
    result = client.find_help("migration", postal_code_prefix="126")
    assert result["total_matches"] == 1
    candidate, = result["results"]
    assert (candidate["postal_code"], candidate["street"]) in {("12681", "B"), ("12682", "C")}


@pytest.mark.parametrize("prefix", ["", "12A", "123456"])
def test_no_name_search_without_valid_prefix(prefix):
    client = StubClient([])
    assert client.find_help("debt", postal_code_prefix=prefix)["results"] == []
    assert len(client.seen) == 1


def test_coverage_counts_only_empty_postcodes():
    services = [row("a", postal_code="10115 "), row("b", postal_code="10115 "), row("c", postal_code=None)]
    facilities = [row("d", "123"), row("e", postal_code="10116"), row("f", "456", "10117")]
    # The phone in 10115 is unavailable because a structured service already matched.
    assert coverage(services, facilities) == (1, 3, 0, 1)
