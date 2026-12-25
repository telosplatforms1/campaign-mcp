"""Read account and campaign totals via the existing Microsoft Advertising grant."""
from datetime import date

from . import credential_context, oauth
from .ads_mcp import AdsMCP, AdsMCPError

SCOPE = "https://ads.microsoft.com/msads.manage"
client = AdsMCP("microsoft", "Microsoft Advertising", "https://partner.api.bingads.microsoft.com/ext/mcp/vnext",
                (SCOPE,), (), client_id_env="MICROSOFT_ADS_CLIENT_ID")


async def _fetch(grant, name, args):
    async with client._session(grant) as session:
        # These two documented Microsoft entity reads are the only allowed operations.
        tools = await client._tools(session)
        tool = next((item for item in tools if item.name == name), None)
        if tool is None or (tool.annotations and tool.annotations.readOnlyHint is False):
            raise AdsMCPError("Microsoft Advertising entity reporting unavailable.")
        result = await session.call_tool(tool.name, args)
        return result.model_dump(mode="json", by_alias=True, exclude_none=True)


def microsoft_ads_report(customer_id: int | None = None, account_id: int | None = None,
                         day: date | None = None, next_page_token: str | None = None) -> dict:
    """Read Microsoft Advertising accounts or campaigns. Supply customer_id and account_id for campaigns.
    Optionally include a single performance day (YYYY-MM-DD). Follow NextPageToken until absent.
    """
    grant = credential_context.request_grant("microsoft")
    if grant is None or SCOPE not in grant.scopes:
        raise oauth.GrantUnavailable("signed_out", "Microsoft Advertising reporting requires Telos.")
    if account_id is not None and customer_id is None:
        raise ValueError("Supply the account's customer ID.")
    request = {"PageSize": 100}
    if customer_id is not None:
        request["CustomerId"] = customer_id
    if account_id is not None:
        request["AccountId"] = account_id
    if day is not None:
        request["PerformanceDateRange"] = {"StartDate": day.isoformat(), "EndDate": day.isoformat()}
    args = {"request": request}
    if next_page_token:
        args["nextPageToken"] = next_page_token
    return client._run(_fetch(grant, "get_accounts" if account_id is None else "get_campaigns", args))
