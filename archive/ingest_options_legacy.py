import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yfinance as yf
from dotenv import load_dotenv
from google.cloud import bigquery


ROOT_DIR = Path(__file__).resolve().parents[1]
BRONZE_DIR = ROOT_DIR / "data" / "bronze"
DEFAULT_TICKERS = "SPY"


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set")
    return value


def apply_proxy() -> None:
    """Yahoo blocks this network directly; route requests through the local proxy if configured."""
    proxy = os.getenv("PROXY_URL")
    if not proxy:
        print("No PROXY_URL set - going direct")
        return
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        os.environ[name] = proxy
    print(f"Routing requests through {proxy}")


def resolve_credentials_path() -> None:
    """Make GOOGLE_APPLICATION_CREDENTIALS absolute so the run does not depend on cwd."""
    raw = require_env("GOOGLE_APPLICATION_CREDENTIALS")
    path = Path(raw)
    if not path.is_absolute():
        path = ROOT_DIR / path
    if not path.exists():
        raise RuntimeError(f"Service account key not found at {path}")
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(path)


def fetch_option_chains(symbol: str, ingested_at: pd.Timestamp) -> pd.DataFrame:
    ticker = yf.Ticker(symbol)
    history = ticker.history(period="1d")
    if history.empty or pd.isna(history["Close"].iloc[-1]):
        raise RuntimeError(f"Could not retrieve an underlying price for {symbol}")
    underlying_price = float(history["Close"].iloc[-1])

    frames = []
    for expiration in ticker.options[:4]:
        chains = ticker.option_chain(expiration)
        for option_type, options in (
            ("call", chains.calls),
            ("put", chains.puts),
        ):
            options = options.copy()
            options["volume"] = (
                pd.to_numeric(options["volume"], errors="coerce")
                .fillna(0)
                .astype("int64")
            )
            options["openInterest"] = (
                pd.to_numeric(options["openInterest"], errors="coerce")
                .fillna(0)
                .astype("int64")
            )
            options["optionType"] = option_type
            options["expirationDate"] = pd.to_datetime(expiration).date()
            options["underlyingSymbol"] = symbol
            options["underlyingPrice"] = underlying_price
            options["ingestedAt"] = ingested_at
            frames.append(options)

    if not frames:
        raise RuntimeError(f"No option expiration dates were returned for {symbol}")
    return pd.concat(frames, ignore_index=True)


def write_bronze_parquet(frame: pd.DataFrame, ingestion_date: str) -> None:
    """Local stand-in for the S3 bronze layer: hive-style partitioning, one file per ticker/day."""
    for symbol, ticker_options in frame.groupby("underlyingSymbol"):
        target_dir = BRONZE_DIR / f"ticker={symbol}" / f"date={ingestion_date}"
        target_dir.mkdir(parents=True, exist_ok=True)
        out_path = target_dir / "data.parquet"
        ticker_options.to_parquet(out_path, index=False)
        print(f"Wrote {len(ticker_options):,} rows -> {out_path}")


def load_to_bigquery(frame: pd.DataFrame, project_id: str) -> None:
    client = bigquery.Client(project=project_id)
    job_config = bigquery.LoadJobConfig(
        autodetect=True,
        write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
    )
    table_id = f"{project_id}.options_raw.raw_option_chains"
    client.load_table_from_dataframe(frame, table_id, job_config=job_config).result()
    print(f"Loaded {len(frame):,} rows -> {table_id}")


def main() -> None:
    load_dotenv(ROOT_DIR / ".env")
    apply_proxy()
    resolve_credentials_path()
    project_id = require_env("GCP_PROJECT_ID")

    symbols = sys.argv[1].split(",") if len(sys.argv) > 1 else DEFAULT_TICKERS.split(",")
    symbols = [s.strip().upper() for s in symbols if s.strip()]

    ingested_at = pd.Timestamp.now(tz="UTC")
    ingestion_date = datetime.now(timezone.utc).date().isoformat()

    print(f"Fetching option chains for {', '.join(symbols)}")
    frame = pd.concat(
        [fetch_option_chains(symbol, ingested_at) for symbol in symbols],
        ignore_index=True,
    )
    print(f"Fetched {len(frame):,} contracts across {frame['expirationDate'].nunique()} expirations")

    write_bronze_parquet(frame, ingestion_date)
    load_to_bigquery(frame, project_id)


if __name__ == "__main__":
    main()
