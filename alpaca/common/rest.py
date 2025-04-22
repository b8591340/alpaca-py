from collections import defaultdict
from collections.abc import Callable
import time
import base64
from abc import ABC
from typing import Any, Dict, List, Optional, Type, Union, Tuple, Iterator

from pydantic import BaseModel
import httpx
import asyncio
from itertools import chain
import logging

from alpaca.common.constants import (
    DEFAULT_RETRY_ATTEMPTS,
    DEFAULT_RETRY_WAIT_SECONDS,
    DEFAULT_RETRY_EXCEPTION_CODES,
)

from alpaca import __version__
from alpaca.common.exceptions import APIError, RetryException
from alpaca.common.types import RawData, HTTPResult, Credentials
from .enums import PaginationType, BaseURL


class AsyncRESTClient(ABC):
    """Async REST client using httpx.AsyncClient"""

    def __init__(
        self,
        base_url: Union[BaseURL, str],
        api_key: Optional[str] = None,
        secret_key: Optional[str] = None,
        oauth_token: Optional[str] = None,
        use_basic_auth: bool = False,
        api_version: str = "v2",
        sandbox: bool = False,
        raw_data: bool = False,
        retry_attempts: Optional[int] = None,
        retry_wait_seconds: Optional[int] = None,
        retry_exception_codes: Optional[List[int]] = None,
    ) -> None:
        self._base_url = str(base_url)
        self._api_key, self._secret_key, self._oauth_token = self._validate_credentials(
            api_key=api_key, secret_key=secret_key, oauth_token=oauth_token
        )
        self._use_basic_auth = use_basic_auth
        self._api_version = api_version
        self._sandbox = sandbox
        self._raw_data = raw_data
        self._retry_attempts = retry_attempts or DEFAULT_RETRY_ATTEMPTS
        self._retry_wait_seconds = retry_wait_seconds or DEFAULT_RETRY_WAIT_SECONDS
        self._retry_exception_codes = (
            retry_exception_codes or DEFAULT_RETRY_EXCEPTION_CODES
        )
        self._client = httpx.AsyncClient(base_url=self._base_url, timeout=30.0)

    @staticmethod
    def _validate_credentials(
        api_key: Optional[str] = None,
        secret_key: Optional[str] = None,
        oauth_token: Optional[str] = None,
    ) -> Credentials:
        if not oauth_token and not api_key:
            raise ValueError("You must supply a method of authentication")
        if oauth_token and (api_key or secret_key):
            raise ValueError(
                "Either an oauth_token or an api_key may be supplied, but not both"
            )
        if not oauth_token and not (api_key and secret_key):
            raise ValueError(
                "A corresponding secret_key must be supplied with the api_key"
            )
        return api_key, secret_key, oauth_token

    def _get_auth_headers(self) -> dict:
        headers: dict = {}
        if self._oauth_token:
            headers["Authorization"] = "Bearer " + self._oauth_token
        elif self._use_basic_auth:
            api_key_secret = f"{self._api_key}:{self._secret_key}".encode("utf-8")
            encoded = base64.b64encode(api_key_secret).decode("utf-8")
            headers["Authorization"] = "Basic " + encoded
        else:
            headers["APCA-API-KEY-ID"] = self._api_key  # type: ignore
            headers["APCA-API-SECRET-KEY"] = self._secret_key  # type: ignore
        return headers

    def _get_default_headers(self) -> dict:
        headers = self._get_auth_headers()
        headers["User-Agent"] = "APCA-PY/" + __version__
        return headers

    async def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        # Ensure redirects are disabled for parity with RESTClient
        kwargs["follow_redirects"] = False
        # Attach default auth headers for parity with RESTClient
        kwargs["headers"] = self._get_default_headers()
        # Prepend API version to path for parity with RESTClient
        url = f"/{self._api_version}{url}"
        for attempt in range(self._retry_attempts):
            try:
                resp = await self._client.request(method, url, **kwargs)
                resp.raise_for_status()
                return resp  # Return the full response object
            except httpx.HTTPStatusError as e:
                if e.response.status_code in self._retry_exception_codes:
                    await asyncio.sleep(self._retry_wait_seconds)
                    continue
                raise APIError(str(e))
            except httpx.RequestError as e:
                raise APIError(str(e))
        raise RetryException(f"Failed after {self._retry_attempts} attempts")

    async def get(
        self, url: str, params: Optional[dict] = None, **kwargs
    ) -> HTTPResult:
        """Performs a single asynchronous GET request.

        Args:
            url (str): The full API endpoint URL.
            params (Optional[dict]): Query parameters to send. Defaults to None.
            **kwargs: Additional keyword arguments passed to httpx.AsyncClient.request.

        Returns:
            HTTPResult: The response object.
        """
        # Pass params explicitly to _request via kwargs
        kwargs["params"] = params
        resp = await self._request("GET", url, **kwargs)
        # Return empty dict for empty responses, matching RESTClient
        if not resp.content:
            return {}
        return resp.json()

    async def post(self, url: str, json: Optional[dict] = None, **kwargs) -> HTTPResult:
        """Performs a single asynchronous POST request.

        Args:
            url (str): The full API endpoint URL.
            json (Optional[dict]): The JSON payload to send. Defaults to None.
            **kwargs: Additional keyword arguments passed to httpx.AsyncClient.request.

        Returns:
            HTTPResult: The response object.
        """
        kwargs["json"] = json
        resp = await self._request("POST", url, **kwargs)
        # Return empty dict for empty responses, matching RESTClient
        if not resp.content:
            return {}
        return resp.json()

    async def put(self, url: str, json: Optional[dict] = None, **kwargs) -> HTTPResult:
        """Performs a single asynchronous PUT request.

        Args:
            url (str): The full API endpoint URL.
            json (Optional[dict]): The JSON payload to send. Defaults to None.
            **kwargs: Additional keyword arguments passed to httpx.AsyncClient.request.

        Returns:
            HTTPResult: The response object.
        """
        kwargs["json"] = json
        resp = await self._request("PUT", url, **kwargs)
        # Return empty dict for empty responses, matching RESTClient
        if not resp.content:
            return {}
        return resp.json()

    async def patch(
        self, url: str, json: Optional[dict] = None, **kwargs
    ) -> HTTPResult:
        """Performs a single asynchronous PATCH request.

        Args:
            url (str): The full API endpoint URL.
            json (Optional[dict]): The JSON payload to send. Defaults to None.
            **kwargs: Additional keyword arguments passed to httpx.AsyncClient.request.

        Returns:
            HTTPResult: The response object.
        """
        kwargs["json"] = json
        resp = await self._request("PATCH", url, **kwargs)
        # Return empty dict for empty responses, matching RESTClient
        if not resp.content:
            return {}
        return resp.json()

    async def delete(
        self, url: str, params: Optional[dict] = None, **kwargs
    ) -> HTTPResult:
        """Performs a single asynchronous DELETE request.

        Args:
            url (str): The full API endpoint URL.
            params (Optional[dict]): Query parameters to send. Defaults to None.
            **kwargs: Additional keyword arguments passed to httpx.AsyncClient.request.

        Returns:
            HTTPResult: The response object.
        """
        kwargs["params"] = params
        resp = await self._request("DELETE", url, **kwargs)
        # Return empty dict for empty responses, matching RESTClient
        if not resp.content:
            return {}
        return resp.json()

    async def _aget_marketdata(
        self,
        path: str,
        params: Optional[dict] = None,
        limit: Optional[int] = None,
        page_limit: int = 10000,
    ) -> Dict[str, List[Any]]:
        """Asynchronously gets market data for a given path with pagination, handling multiple keys.

        Args:
            path (str): The API path relative to the base URL.
            params (Optional[dict]): Initial query parameters. Defaults to None.
            limit (Optional[int]): The maximum number of data items across all relevant keys to return. Defaults to None (no limit).
            page_limit (int): The maximum number of items per page request. Defaults to 10000.

        Returns:
            Dict[str, List[Any]]: A dictionary where keys are inferred market data keys (e.g., 'bars', 'trades')
                                  and values are the aggregated lists of data items.
        """
        params = params or {}
        total_data_map = defaultdict(list)
        page_token = params.get("page_token")  # Allow initial page_token pass-through
        total_items = 0
        processed_first_page = False
        potential_data_keys = [
            "bars",
            "trades",
            "quotes",
            "snapshots",
            "orderbooks",
            "auctions",
            "corporate_actions",
        ]
        active_data_keys = []

        while True:
            request_limit = page_limit
            if limit is not None:
                request_limit = min(limit - total_items, page_limit)
                if request_limit <= 0:
                    break

            current_params = params.copy()
            current_params["limit"] = request_limit
            if page_token:
                current_params["page_token"] = page_token

            resp = await self.get(path, params=current_params)

            if not processed_first_page:
                active_data_keys = [
                    k
                    for k in potential_data_keys
                    if k in resp and isinstance(resp[k], list)
                ]
                if not active_data_keys:
                    logging.warning(
                        f"No known market data keys found in response for {path}. Response keys: {list(resp.keys())}"
                    )
                    list_keys = [k for k, v in resp.items() if isinstance(v, list)]
                    if len(list_keys) == 1:
                        active_data_keys = list_keys
                        logging.info(f"Using inferred data key: {active_data_keys[0]}")
                    elif not resp.get("next_page_token"):
                        logging.warning(
                            f"Could not determine primary data key and no next page token for {path}. Returning raw first page."
                        )
                        return {}
                    else:
                        logging.error(
                            f"Ambiguous response structure for {path}. Multiple list keys found: {list_keys}. Cannot determine primary data."
                        )
                        return {}
                processed_first_page = True

            page_item_count = 0
            for key in active_data_keys:
                current_page_data = resp.get(key, [])
                if isinstance(current_page_data, list):
                    total_data_map[key].extend(current_page_data)
                    page_item_count += len(current_page_data)

            if page_item_count == 0 and resp.get("next_page_token") is None:
                break

            if len(active_data_keys) == 1:
                total_items = len(total_data_map[active_data_keys[0]])
            else:
                total_items = sum(len(v) for v in total_data_map.values())

            if limit is not None and total_items >= limit:
                items_to_remove = total_items - limit
                keys_to_trim = reversed(active_data_keys)
                for key in keys_to_trim:
                    key_list = total_data_map[key]
                    remove_from_key = min(items_to_remove, len(key_list))
                    if remove_from_key > 0:
                        total_data_map[key] = key_list[:-remove_from_key]
                        items_to_remove -= remove_from_key
                    if items_to_remove <= 0:
                        break
                break

            page_token = resp.get("next_page_token")
            if not page_token:
                break

        return dict(total_data_map)

    async def aclose(self):
        await self._client.aclose()
