import ssl

from database import _asyncpg_connect_args, _ensure_asyncpg_url


def test_neon_url_uses_verified_tls():
    url = _ensure_asyncpg_url(
        "postgresql://user:p%40ss@ep-example.eu-central-1.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )
    assert url.drivername == "postgresql+asyncpg"
    assert url.password == "p@ss"
    assert not url.query
    context = _asyncpg_connect_args(url)["ssl"]
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname


def test_local_url_preserves_driver_options():
    url = _ensure_asyncpg_url("postgresql+asyncpg://localhost/loldb?ssl=disable")
    assert url.query == {"ssl": "disable"}
    assert _asyncpg_connect_args(url) == {}
