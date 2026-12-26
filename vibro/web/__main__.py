"""python -m vibro.web [--host 127.0.0.1] [--port 8050]"""

import argparse

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description="Console de surveillance vibratoire")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8050)
    args = parser.parse_args()
    uvicorn.run("vibro.web.app:app", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
