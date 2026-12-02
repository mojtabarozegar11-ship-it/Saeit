from pathlib import Path


def test_mojprop_passenger_entrypoint_isolated_from_shared_virtualenvs():
    source = (
        Path(__file__).resolve().parents[1] / "mojprop_passenger_wsgi.py"
    ).read_text(encoding="utf-8")

    assert "config.wsgi import application" in source
    assert 'os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"' in source
    assert '"mojprop.top"' in source
    assert '"www.mojprop.top"' in source
    assert "virtualenv" not in source.lower()
    assert "Saeit-staging" not in source
    assert 'os.path.join(os.path.expanduser("~"), "virtualenv"' not in source
