"""Prints a new key pair for connecting sources from the site (docs/decisions/0016).

The public line goes in the API's backend/.env.prod, the private line only in the worker's
backend/.env.sync. Run: python -m tessera.dev.connect_keys
"""

from tessera.connectors.sealed import new_key_pair


def main() -> None:
    public, private = new_key_pair()
    print(f'TESSERA_CONNECT_PUBLIC_KEY="{public}"')
    print(f'TESSERA_CONNECT_PRIVATE_KEY="{private}"')


if __name__ == "__main__":
    main()
