from datetime import date
from decimal import Decimal
import unittest
from unittest.mock import patch

from src.free_float_sources import oam_treasury as oam

START = date(2026, 11, 19)
END = date(2026, 12, 3)


class OAMTests(unittest.TestCase):
    def test_exact_balance_ignores_earlier_trade_counts(self):
        message = """
        Under the programme the company purchased 200,000 shares.
        It may acquire up to 2,000,000 treasury shares.
        Following the above transactions the issuer holds a total of 2,905,759
        treasury shares, corresponding to 11.62% of total share capital.
        """
        self.assertEqual(oam.parse_totals(message), {(2905759, Decimal("11.62"))})

    def test_danish_source_and_explicit_zero(self):
        self.assertEqual(oam.parse_totals(
            "Herefter ejer selskabet i alt 58.514.292 stk. egne aktier, svarende til 4,16 % af kapitalen."
        ), {(58514292, Decimal("4.16"))})
        self.assertEqual(oam.parse_totals("Selskabet ejer i alt 0 egne aktier."), {(0, None)})

    def test_dsv_nominal_per_share_does_not_replace_the_count(self):
        wording = ("After the disclosed transactions, DSV A/S holds a total of "
                   "2,147,710 shares of a nominal value of DKK 1 in DSV A/S, "
                   "corresponding to 0.89% of the total number of issued shares.")
        self.assertEqual(oam.parse_totals(wording, "DK-58233528"),
                         {(2147710, Decimal("0.89"))})
        self.assertEqual(oam.parse_totals(wording, "DK-1"), set())
        nominal_only = "DSV A/S holds a total of DKK 2,147,710 in nominal value in its own shares."
        self.assertEqual(oam.parse_totals(nominal_only, "DK-58233528"), set())

    def test_only_deltas_dont_produce_balance(self):
        self.assertEqual(oam.parse_totals("Total: 104,000 shares acquired in the period."), set())

    def test_disagreeing_figures_are_not_selected(self):
        self.assertEqual(oam.consolidate({(20, None), (21, None)})[0], "CONFLICTING_TOTALS")
        self.assertEqual(oam.consolidate({(20, Decimal("1.2")), (20, Decimal("2.1"))})[0],
                         "CONFLICTING_TOTALS")
        self.assertEqual(oam.consolidate({(20, None), (20, Decimal("1.2"))}),
                         ("CANDIDATE", 20, Decimal("1.2")))

    def test_late_registration_is_preserved_and_window_sent(self):
        # The publication date, not registration date, controls the filter.
        msg = {"id":"123", "PublicationDateColumn":"20-11-2026 12:00:00",
               "RegistrationDateColumn":"25-11-2026 13:00:00"}
        def response(path, payload):
            self.assertEqual(path, "/api/esap/search")
            self.assertEqual(payload["filters"][-1]["min"], "2026-11-19")
            return {"paging":{"page":payload["page"],"totalPages":2,"totalCount":1},
                    "data":{"rows":[msg]}}
        self.assertEqual(oam.search_rows({"DK-1":("T",)}, START, END, response), [msg])

    def test_zero_search_results(self):
        self.assertEqual(oam.search_rows({"DK-1":("T",)}, START, END, lambda *_: {
            "paging":{"page":1,"totalPages":0,"totalCount":0}, "data":{"rows":[]}}), [])

    def test_incomplete_pagination_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            oam.search_rows({"DK-1":("T",)}, START, END, lambda *_: {
                "paging":{"page":1,"totalPages":1,"totalCount":2},
                "data":{"rows":[{"id":"123"}]}})

    def test_conflicting_page_duplicates_fail_closed(self):
        def response(_, payload):
            p = payload["page"]
            return {"paging":{"page":p,"totalPages":2,"totalCount":2},
                    "data":{"rows":[{"id":"1","title":str(p)}]}}
        with self.assertRaisesRegex(ValueError, "Conflicting metadata"):
            oam.search_rows({"DK-1":("T",)}, START, END, response)

    def test_multiple_share_classes_are_not_imputed(self):
        row = {"id":"123", "IssuerColumn":"Test", "HeadlineColumn":"Test",
               "PublicationDateColumn":"25-11-2026 13:00:00",
               "RegistrationDateColumn":"25-11-2026 13:00:00"}
        keys = {("Udsteder", "CVR-nr."): "DK-1", ("Indberetning", "Type"): "Egne aktier"}
        with patch.object(oam, "details", return_value=(keys, ["https://example.test/never.pdf"])), \
                patch.object(oam, "pdf_text") as reader:
            self.assertEqual(oam.inspect(row, {"DK-1":("A","B")})["status"], "SHARE_CLASS_REVIEW")
            reader.assert_not_called()

    def test_single_listed_class_is_not_necessarily_single_issuer_class(self):
        row = {"id":"123", "IssuerColumn":"Novo Nordisk", "HeadlineColumn":"Repurchase",
               "PublicationDateColumn":"25-11-2026 13:00:00",
               "RegistrationDateColumn":"25-11-2026 13:00:00"}
        issuers, policy = oam.load_issuer_policy(oam.ROOT / "config/oam_treasury_pilot.csv")
        keys = {("Udsteder", "CVR-nr."): "DK-24256790", ("Indberetning", "Type"): "Egne aktier"}
        with patch.object(oam, "details", return_value=(keys, [oam.BASE + "/filing.pdf"])), \
                patch.object(oam, "document_text") as reader:
            result = oam.inspect(row, issuers, policy)
            self.assertEqual(result["status"], "SHARE_CLASS_REVIEW")
            self.assertEqual(result["tickers"], ["NOVO B"])
            self.assertIsNone(result["total_shares_held"])
            reader.assert_not_called()

    def test_historical_playback_excludes_late_registration_until_available(self):
        rows = [{"RegistrationDateColumn": f"{d:02d}-12-2026 12:00:00"} for d in (2, 3, 4)]
        self.assertEqual(oam.rows_available_as_of(rows, END), rows[:2])

    def test_newer_unknown_is_not_replaced_by_old_candidate(self):
        old = {"issuer_id":"DK-1", "oam_id":"1", "published_local":"22-11-2026 12:00:00",
               "status":"CANDIDATE", "total_shares_held":20}
        new = {"issuer_id":"DK-1", "oam_id":"2", "published_local":"25-11-2026 12:00:00",
               "status":"CONFLICTING_TOTALS"}
        first, second = oam.summarize({"DK-1":("A",), "DK-2":("B",)}, [old, new])
        self.assertEqual(first["status"], "CONFLICTING_TOTALS")
        self.assertIsNone(first["candidate_shares"])
        self.assertEqual(second["status"], "NO_NEW_MATCH_KEEP_BASELINE")

    def test_url_credentials_and_external_hosts_rejected(self):
        for url in ["http://api.finanstilsynet.dk/example", "https://evil.test/",
                    "https://api.finanstilsynet.dk@evil.test/", "https://name@api.finanstilsynet.dk/"]:
            with self.assertRaises(ValueError):
                oam.safe_url(url)

    def test_pdf_accepts_real_oam_multipart_header_but_not_html(self):
        pdf = b"%PDF-1.6 test"
        self.assertEqual(oam.pdf_payload(pdf), pdf)
        wrapper = b'Content-Disposition: form-data; name="a.pdf"\r\nContent-Type: application/pdf\r\n\r\n'
        self.assertEqual(oam.pdf_payload(wrapper + pdf), pdf)
        with self.assertRaises(ValueError):
            oam.pdf_payload(b"<html>not a PDF</html>" + pdf)

    def test_html_report_fragment_and_wrapped_pdf_are_both_candidates(self):
        html = (b'<p>Issuer holds a total of <strong>2,863,592</strong> treasury shares'
                b' corresponding to 11.45%.</p>')
        wrapper = b'Content-Disposition: form-data; name="a.html"\r\nContent-Type: text/html\r\n\r\n'
        pdf_url = oam.BASE + "/filing.pdf"
        html_url = oam.BASE + "/filing.html?public=true"
        row = {"id": "123", "IssuerColumn": "Test", "HeadlineColumn": "Test",
               "PublicationDateColumn": "25-11-2026 13:00:00",
               "RegistrationDateColumn": "25-11-2026 13:00:00"}
        keys = {("Udsteder", "CVR-nr."): "DK-1", ("Indberetning", "Type"): "Egne aktier"}
        with patch.object(oam, "details", return_value=(keys, [html_url, pdf_url])), \
                patch.object(oam, "get_bytes", return_value=wrapper + html), \
                patch.object(oam, "pdf_text", return_value="Issuer holds a total of 2,863,592 treasury shares."):
            result = oam.inspect(row, {"DK-1": ("TEST",)})
        self.assertEqual((result["status"], result["total_shares_held"], result["reported_pct"]),
                         ("CANDIDATE", 2863592, "11.45"))
        self.assertEqual(result["used_documents"], [html_url, pdf_url])

    def test_html_scripts_and_head_are_not_scanned(self):
        raw = (b'<html><head><title>Issuer holds a total of 30 own shares</title></head>'
               b'<body><script>Issuer holds a total of 40 own shares</script>'
               b'<template>Issuer holds a total of 60 own shares</template>'
               b'<p>Issuer holds a total of 50 own shares.</p></body></html>')
        self.assertEqual(oam.parse_totals(oam.html_payload_text(raw)), {(50, None)})

    def test_wrong_mime_and_non_html_are_not_parsed(self):
        for raw in [b'%PDF-1.6',
                    b'Content-Disposition: form-data\r\nContent-Type: application/pdf\r\n\r\n<p>A</p>']:
            with self.assertRaises(ValueError):
                oam.html_payload_text(raw)

    def test_details_accepts_html_and_pdf_without_fetching_external_content(self):
        html, pdf = oam.BASE + "/doc.HTML?x=1", oam.BASE + "/doc.pdf"
        payload = {"sections": [{"heading": "Indberetning", "elements": [
            {"key": {"name": "Meddelelses-ID"}, "value": {"type": "text", "value": "123"}},
            *[{"key": {"name": "Dokument(er)"}, "value": {"type": "link", "url": url}}
              for url in (html, pdf, oam.BASE + "/unsupported.docx")],
        ]}]}
        with patch.object(oam, "api", return_value=payload):
            _, links = oam.details("123")
        self.assertEqual(links, [html, pdf])

    def test_impossible_pct_is_rejected(self):
        with self.assertRaises(ValueError):
            oam.parse_totals("It holds a total of 500 own shares corresponding to 101%.")


if __name__ == "__main__":
    unittest.main()
