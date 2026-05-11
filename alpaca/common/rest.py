import asyncio
import base64
from abc import ABC
from collections import defaultdict
from datetime import datetime, timezone
from itertools import chain
from typing import Any, Dict, Iterator, List, Optional, Type, Union

import httpx
from pydantic import BaseModel

from alpaca import __version__
from alpaca.common.constants import (
    DEFAULT_RETRY_ATTEMPTS,
    DEFAULT_RETRY_EXCEPTION_CODES,
    DEFAULT_RETRY_WAIT_SECONDS,
)
from alpaca.common.exceptions import APIError, RetryException
from alpaca.common.types import Credentials, HTTPResult, RawData

from .constants import PageItem
from .enums import BaseURL, PaginationType


class RESTClient(ABC):
    """Abstract base class for REST clients"""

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
        """Abstract base class for REST clients. Handles submitting HTTP requests to
        Alpaca API endpoints.

        Args:
            base_url (Union[BaseURL, str]): The base url to target requests to. Should be an instance of BaseURL, but
              allows for raw str if you need to override
            api_key (Optional[str]): The api key string for authentication.
            secret_key (Optional[str]): The corresponding secret key string for the api key.
            oauth_token (Optional[str]): The oauth token if authenticating via OAuth.
            use_basic_auth (bool): Whether API requests should use basic authorization headers.
            api_version (Optional[str]): The API version for the endpoints.
            sandbox (bool): False if the live API should be used.
            raw_data (bool): Whether API responses should be wrapped in data models or returned raw.
            retry_attempts (Optional[int]): The number of times to retry a request that returns a RetryException.
            retry_wait_seconds (Optional[int]): The number of seconds to wait between requests before retrying.
            retry_exception_codes (Optional[List[int]]): The API exception codes to retry a request on.
        """

        self._api_key, self._secret_key, self._oauth_token = self._validate_credentials(
            api_key=api_key, secret_key=secret_key, oauth_token=oauth_token
        )
        self._api_version: str = api_version
        self._base_url: Union[BaseURL, str] = base_url
        self._sandbox: bool = sandbox
        self._use_basic_auth: bool = use_basic_auth
        self._use_raw_data: bool = raw_data
        self._session: httpx.AsyncClient = httpx.AsyncClient()

        # setting up request retry configurations
        self._retry: int = DEFAULT_RETRY_ATTEMPTS
        self._retry_wait: int = DEFAULT_RETRY_WAIT_SECONDS
        self._retry_codes: List[int] = DEFAULT_RETRY_EXCEPTION_CODES

        if retry_attempts and retry_attempts > 0:
            self._retry = retry_attempts

        if retry_wait_seconds and retry_wait_seconds > 0:
            self._retry_wait = retry_wait_seconds

        if retry_exception_codes:
            self._retry_codes = retry_exception_codes

    async def _request(
        self,
        method: str,
        path: str,
        data: Optional[Union[dict, str, list[dict]]] = None,
        base_url: Optional[Union[BaseURL, str]] = None,
        api_version: Optional[str] = None,
    ) -> HTTPResult:
        """Prepares and submits HTTP requests to given API endpoint and returns response.
        Handles retrying if 429 (Rate Limit) error arises.

        Args:
            method (str): The API endpoint HTTP method
            path (str): The API endpoint path
            data (Optional[Union[dict, str]]): Either the payload in json format, query params urlencoded, or a dict
             of values to be converted to appropriate format based on `method`. Defaults to None.
            base_url (Optional[Union[BaseURL, str]]): The base URL of the API. Defaults to None.
            api_version (Optional[str]): The API version. Defaults to None.

        Returns:
            HTTPResult: The response from the API
        """
        base_url = base_url or self._base_url
        version = api_version if api_version else self._api_version
        url: str = base_url + "/" + version + path

        headers = self._get_default_headers()

        opts = {
            "headers": headers,
            # httpx default follow_redirects=False mimics original requests allow_redirects=False
            "follow_redirects": False,
        }

        if method.upper() in ["GET", "DELETE"]:
            opts["params"] = data
        else:
            opts["json"] = data

        retry = self._retry

        while retry >= 0:
            try:
                # await the async call
                return await self._one_request(method, url, opts, retry)
            except RetryException:
                # use asyncio.sleep instead of time.sleep
                await asyncio.sleep(self._retry_wait)
                retry -= 1
                continue
        # If loop finishes without returning, raise an exception. Match original implicit behavior fail state.
        raise RetryException("Retry limit exceeded without success")

    def _get_default_headers(self) -> dict:
        """
        Returns a dict with some default headers set; ie AUTH headers and such that should be useful on all requests
        Extracted for cases when using the default request functions are insufficient

        Returns:
            dict: The resulting dict of headers
        """
        headers = self._get_auth_headers()

        headers["User-Agent"] = "APCA-PY/" + __version__

        return headers

    def _get_auth_headers(self) -> dict:
        """
        Get the auth headers for a request. Meant to be overridden in clients that don't use this format for requests,
        ie: BrokerClient

        Returns:
            dict: A dict containing the expected auth headers
        """

        headers = {}

        if self._oauth_token:
            headers["Authorization"] = "Bearer " + self._oauth_token
        elif self._use_basic_auth:
            api_key_secret = "{key}:{secret}".format(
                key=self._api_key, secret=self._secret_key
            ).encode("utf-8")
            encoded_api_key_secret = base64.b64encode(api_key_secret).decode("utf-8")
            headers["Authorization"] = "Basic " + encoded_api_key_secret
        else:
            headers["APCA-API-KEY-ID"] = self._api_key
            headers["APCA-API-SECRET-KEY"] = self._secret_key

        return headers

    async def _one_request(
        self, method: str, url: str, opts: dict, retry: int
    ) -> HTTPResult:
        """Perform one request, possibly raising RetryException in the case
        the response is 429. Otherwise, if error text contain "code" string,
        then it decodes to json object and returns APIError.
        Returns the body json in the 200 status.

        Args:
            method (str): The HTTP method - GET, POST, etc
            url (str): The API endpoint URL
            opts (dict): Contains optional parameters including headers and parameters
            retry (int): The number of times to retry in case of RetryException

        Raises:
            RetryException: Raised if request produces error code in self._retry_codes and retry limit has not been reached
            APIError: Raised if API returns an error

        Returns:
            HTTPResult: The response data
        """
        # Use await for the async request
        response = await self._session.request(method, url, **opts)

        try:
            # raise_for_status works similarly in httpx
            response.raise_for_status()
        # Catch httpx.HTTPStatusError instead of requests.exceptions.HTTPError
        except httpx.HTTPStatusError as http_error:
            # retry logic remains the same, checking status code
            if response.status_code in self._retry_codes and retry > 0:
                raise RetryException()

            # raise API error for all other errors
            # Access response text similarly
            error = response.text

            # Pass the original httpx.HTTPStatusError
            raise APIError(error, http_error)

        # Match original behavior: return None if response text is empty
        if response.text != "":
            # httpx response.json() also parses JSON
            return response.json()
        # Implicitly return None if response.text == "" which matches original code's behavior
        # for successful status codes with empty bodies.

    async def get(
        self, path: str, data: Optional[Union[dict, str]] = None, **kwargs
    ) -> HTTPResult:
        """Performs a single GET request

        Args:
            path (str): The API endpoint path
            data (Union[dict, str], optional): Query parameters to send, either
            as a str urlencoded, or a dict of values to be converted. Defaults to None.

        Returns:
            dict: The response
        """
        # Use await for the async call
        return await self._request("GET", path, data, **kwargs)

    async def post(
        self, path: str, data: Optional[Union[dict, List[dict]]] = None
    ) -> HTTPResult:
        """Performs a single POST request

        Args:
            path (str): The API endpoint path
            data (Optional[Union[dict, List[dict]]): The json payload as a dict of values to be converted.
             Defaults to None.

        Returns:
            dict: The response
        """
        # Use await for the async call
        return await self._request("POST", path, data)

    async def put(self, path: str, data: Optional[dict] = None) -> HTTPResult:
        """Performs a single PUT request

        Args:
            path (str): The API endpoint path
            data (Optional[dict]): The json payload as a dict of values to be converted.
             Defaults to None.

        Returns:
            dict: The response
        """
        # Use await for the async call
        return await self._request("PUT", path, data)

    async def patch(self, path: str, data: Optional[dict] = None) -> HTTPResult:
        """Performs a single PATCH request

        Args:
            path (str): The API endpoint path
            data (Optional[dict]): The json payload as a dict of values to be converted.
             Defaults to None.

        Returns:
            dict: The response
        """
        # Use await for the async call
        return await self._request("PATCH", path, data)

    async def delete(self, path, data: Optional[Union[dict, str]] = None) -> HTTPResult:
        """Performs a single DELETE request

        Args:
            path (str): The API endpoint path
            data (Union[dict, str], optional): The payload if any. Defaults to None.

        Returns:
            dict: The response
        """
        # Use await for the async call
        return await self._request("DELETE", path, data)

    def response_wrapper(
        self, model: Type[BaseModel], raw_data: RawData, **kwargs
    ) -> Union[BaseModel, RawData]:
        """To allow the user to get raw response from the api, we wrap all
        functions with this method, checking if the user has set raw_data
        bool. if they didn't, we wrap the response with a BaseModel object.

        Args:
            model (Type[BaseModel]): Class that response will be wrapped in
            raw_data (RawData): The raw data from API in dictionary
            kwargs : Any constructor parameters necessary for the base model

        Returns:
            Union[BaseModel, RawData]: either raw or parsed data
        """
        if self._use_raw_data:
            return raw_data
        else:
            # Original instantiation logic preserved
            return model(raw_data=raw_data, **kwargs)

    @staticmethod
    def _validate_pagination(
        max_items_limit: Optional[int], handle_pagination: Optional[PaginationType]
    ) -> PaginationType:
        """
        Private method for validating the max_items_limit and handle_pagination arguments, returning the resolved
        PaginationType.
        """
        if handle_pagination is None:
            handle_pagination = PaginationType.FULL

        if handle_pagination != PaginationType.FULL and max_items_limit is not None:
            raise ValueError(
                "max_items_limit can only be specified for PaginationType.FULL"
            )
        return handle_pagination

    @staticmethod
    def _return_paginated_result(
        iterator: Iterator[PageItem], handle_pagination: PaginationType
    ) -> Union[List[PageItem], Iterator[List[PageItem]]]:
        """
        Private method for converting an iterator that yields results to the proper pagination type result.
        """
        if handle_pagination == PaginationType.NONE:
            # user wants no pagination, so just do a single page
            return next(iterator)
        elif handle_pagination == PaginationType.FULL:
            # the iterator returns "pages", so we use chain to flatten them all into 1 list
            return list(chain.from_iterable(iterator))
        elif handle_pagination == PaginationType.ITERATOR:
            return iterator
        else:
            raise ValueError(f"Invalid pagination type: {handle_pagination}.")

    @staticmethod
    def _validate_credentials(
        api_key: Optional[str] = None,
        secret_key: Optional[str] = None,
        oauth_token: Optional[str] = None,
    ) -> Credentials:
        """Gathers API credentials from parameters and environment variables, and validates them.
        Args:
            api_key (Optional[str]): The API key for authentication. Defaults to None.
            secret_key (Optional[str]): The secret key for authentication. Defaults to None.
            oauth_token (Optional[str]): The oauth token if authenticating via OAuth. Defaults to None.
        Raises:
             ValueError: If the combination of keys and tokens provided are not valid.
        Returns:
            Credentials: The set of validated authentication keys
        """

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

    async def _get_marketdata(
        self,
        path: str,
        params: Dict[str, Any],
        page_limit: int = 10_000,
        no_sub_key: bool = False,
    ) -> Dict[str, List[Any]]:
        d = defaultdict(list)
        limit = params.get("limit")
        total_items = 0
        page_token = params.get("page_token")

        if (end := params.get("end")) is not None:
            end = datetime.fromisoformat(end)

            if end.astimezone(timezone.utc) > datetime.now(timezone.utc):
                raise ValueError("The `end` date cannot be in the future.")

            start = params.get("start")
            if start is None:
                raise ValueError("You must specify a `start` date.")  # fmt: skip

            else:
                start = datetime.fromisoformat(start)
                if start.astimezone(timezone.utc) > datetime.now(timezone.utc):
                    raise ValueError("The `start` date cannot be in the future.")  # fmt: skip

                if start.astimezone(timezone.utc) > end.astimezone(timezone.utc):
                    raise ValueError("The `end` date cannot be before the `start` date.")  # fmt: skip

                if start.timetz != end.timetz:
                    raise ValueError("The `start` and `end` dates must be in the same timezone.")  # fmt: skip

        while True:
            actual_limit = None

            # adjusts the limit parameter value if it is over the page_limit
            if limit:
                # actual_limit is the adjusted total number of items to query per request
                actual_limit = min(int(limit) - total_items, page_limit)
                if actual_limit < 1:
                    break

            if actual_limit is None:
                params["limit"] = page_limit
            else:
                params["limit"] = actual_limit
            if page_token is not None:
                params["page_token"] = page_token

            response = await self.get(path=path, data=params)

            for k, v in _get_marketdata_entries(response, no_sub_key).items():
                # print(len(d[k]))
                if isinstance(v, list):
                    d[k].extend(v)
                else:
                    d[k] = v

            # if we've sent a request with a limit, increment count
            if actual_limit:
                total_items = sum([len(items) for items in d.values()])

            page_token = response.get("next_page_token", None)  # type: ignore
            if page_token is None:
                break

        return dict(d)


# This function doesn't perform I/O and is unchanged as requested.
def _get_marketdata_entries(response: HTTPResult, no_sub_key: bool) -> RawData:
    if no_sub_key:
        return response

    data_keys = {
        "bar",
        "bars",
        "corporate_actions",
        "news",
        "orderbook",
        "orderbooks",
        "quote",
        "quotes",
        "snapshot",
        "snapshots",
        "trade",
        "trades",
    }
    # Original check used 'in'. Intersection is equivalent for dict keys.
    selected_keys = data_keys.intersection(response)
    # Neither of these should ever happen!
    if selected_keys is None or len(selected_keys) < 1:
        raise ValueError("The data in response does not match any known keys.")
    if len(selected_keys) > 1:
        raise ValueError("The data in response matches multiple known keys.")
    selected_key = selected_keys.pop()
    # Original logic for returning data structure preserved:
    if selected_key == "news":
        return {"news": response[selected_key]}
    return response[selected_key]
