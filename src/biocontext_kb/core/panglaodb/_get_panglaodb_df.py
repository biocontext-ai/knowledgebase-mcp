import logging
from functools import cache
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)


@cache
def get_panglaodb_df() -> pd.DataFrame | None:
    """Load the PanglaoDB dataset into a pandas DataFrame.

    The file is read once per process and the same DataFrame is returned on every call,
    so callers must not modify it in place.

    Returns:
        pd.DataFrame | None: The loaded DataFrame or None if loading fails.
    """
    # Construct the path to the TSV file
    panglao_db_path = Path(__file__).parent / "data" / "PanglaoDB_markers_27_Mar_2020.tsv"

    # Load the database into a pandas DataFrame
    try:
        panglao_db_df = pd.read_csv(panglao_db_path, sep="\t", header=0)
        # Replace empty strings and other potential non-values with NaN for consistency
        panglao_db_df = panglao_db_df.replace("", pd.NA)
        return panglao_db_df
    except FileNotFoundError:
        # Log instead of print: stdout carries the MCP protocol in stdio mode.
        logger.error(f"PanglaoDB file not found at {panglao_db_path}")
        return None
    except Exception as e:
        logger.error(f"Error loading PanglaoDB file: {e}")
        return None
