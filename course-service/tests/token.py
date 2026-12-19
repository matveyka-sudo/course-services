import argparse
from datetime import UTC, datetime, timedelta

import jwt

from src.core.config import get_settings
from src.web.schemas.users import Role, User


def issue_token(user: User) -> str:
    auth = get_settings().auth
    secret = auth.secret.get_secret_value()
    if not secret:
        raise ValueError("Set AUTH__SECRET")
    claims = {
        "sub": str(user.id),
        "role": user.role,
        "exp": datetime.now(UTC) + timedelta(hours=1),
    }
    if auth.issuer:
        claims["iss"] = auth.issuer
    if auth.audience:
        claims["aud"] = auth.audience
    return jwt.encode(claims, secret, algorithm="HS256")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("role", choices=list(Role))
    parser.add_argument("id", type=int)
    args = parser.parse_args()
    print(issue_token(User(id=args.id, role=args.role)))


if __name__ == "__main__":
    main()
