from backend.app.ingestion.fetcher import is_bot_check


def test_bot_check_page_is_detected():
    html = "<html><body>www.telegraaf.nl Performing security verification This website uses a security service</body></html>"
    assert is_bot_check(html)


def test_article_page_is_not_a_bot_check():
    assert not is_bot_check("<html>" + "tekst " * 5000 + "Performing security verification</html>")
    assert not is_bot_check("<html><body>Gewoon een artikel</body></html>")
