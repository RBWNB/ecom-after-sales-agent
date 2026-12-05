"""Run the canonical Compose's standalone MySQL mode with an explicitly selected MySQL dotenv."""
import argparse
from compose_config import mysql_compose

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True)
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    mysql_compose(args.env_file, *args.arguments)
