from unittest.mock import Mock

import httplib2
import pytest
from googleapiclient.errors import HttpError

from app.integrations.base import GSCQuotaExceededError
from app.integrations.google_search_console.client import fetch_all_search_analytics


def test_failed_second_page_never_returns_partial_rows():
    client = Mock()
    endpoint = client.searchanalytics.return_value
    endpoint.query.return_value.execute.side_effect = [
        {"responseAggregationType": "byProperty", "rows": [{"keys": ["query"], "clicks": 3, "impressions": 20}] * 25_000},
        HttpError(httplib2.Response({"status": "403"}), b'{"error":{"errors":[{"reason":"dailyLimitExceeded"}]}}'),
    ]

    with pytest.raises(GSCQuotaExceededError):
        fetch_all_search_analytics(client, "sc-domain:example.com", "2025-01-01",
                                   "2025-01-01", ["query"])

    assert [call.kwargs["body"]["startRow"] for call in endpoint.query.call_args_list] == [0, 25_000]
    body = endpoint.query.call_args.kwargs["body"]
    assert body["dataState"] == "final"
    assert body["aggregationType"] == "byProperty"
