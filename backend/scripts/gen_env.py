import pathlib

here = pathlib.Path(__file__).resolve().parent.parent
priv = (here / "jwt_private.pem").read_text().strip()
pub = (here / "jwt_public.pem").read_text().strip()
priv_escaped = priv.replace("\n", "\\n")
pub_escaped = pub.replace("\n", "\\n")

lines = [
    "DEBUG=true",
    "DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/ajo_auth",
    "DATABASE_URL_SYNC=postgresql://postgres:postgres@localhost:5432/ajo_auth",
    "REDIS_URL=redis://localhost:6379/0",
    f"JWT_PRIVATE_KEY={priv_escaped}",
    f"JWT_PUBLIC_KEY={pub_escaped}",
    'CORS_ORIGINS=["http://localhost:3000"]',
    "LOG_LEVEL=DEBUG",
]
(here / ".env").write_text("\n".join(lines) + "\n")
print(".env written")
